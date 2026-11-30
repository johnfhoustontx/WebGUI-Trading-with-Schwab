"""Tests for the NiceGUI-free sentiment compute module.

These call real engine code, so we test the safe/defensive paths by
monkeypatching the proxy accessor so nothing requires a live proxy.
"""
import sys

import pandas as pd
import pytest

from services import _proxy
from services.sentiment_svc import compute
from scoring import intraday_trend


def test_load_live_returns_none_on_client_error(monkeypatch):
    """load_live swallows engine errors and returns None (defensive).

    We make sectors_ref.load_sectors_data raise so the exception escapes into
    load_live's try/except (compute_live itself tolerates a broken client and
    returns a zeroed snapshot, so patching the client alone won't trip it)."""
    import sectors_ref

    def _raise(*a, **k):
        raise RuntimeError("sectors error")

    monkeypatch.setattr(sectors_ref, "load_sectors_data", _raise)
    assert compute.load_live() is None


def test_proxy_up_false_when_health_raises(monkeypatch):
    """proxy_up returns False when the health check raises (defensive)."""
    def _raise(*a, **k):
        raise RuntimeError("unreachable")

    monkeypatch.setattr(_proxy, "health", _raise)
    assert compute.proxy_up() is False


def _snap(date, total, **scores):
    base = {"vix_complex": 5.0, "put_call": 5.0, "breadth": 5.0,
            "rotation": 5.0, "sector_perf": 5.0, "credit_pulse": 5.0}
    base.update(scores)
    return {
        "date": date,
        "composite": {"total_score": f"{total:.2f}", "bias": "Neutral",
                      "size_modifier": "1.00x", "aggregate_confidence": 0.8},
        "component_scores": base,
        "component_confidence": {k: 0.9 for k in base},
    }


def test_derive_composite_extras_shape_and_values():
    """derive_composite_extras returns the full derived payload with real
    scoring-computed weights/band/velocity/divergence/trend."""
    snaps = [_snap(f"2026-05-{d:02d}", 5.0 + (d % 3) * 0.2) for d in range(1, 21)]
    live = _snap("2026-06-01", 8.0, vix_complex=9.0, sector_perf=2.0)
    spy = [100.0 + i * 0.5 for i in range(260)]
    out = compute.derive_composite_extras(live, snaps, spy)

    assert set(out) == {"weights", "size", "bias", "signal", "velocity",
                        "divergence", "divergence_detail", "trend", "trend_7d",
                        "trend_30d_ago", "prev_total", "sector_value",
                        "momentum"}     # prev_total: AC-48
    # weights = sentiment v4.3 WEIGHTS (credit_pulse excluded, sums to 1.0).
    assert abs(sum(out["weights"].values()) - 1.0) < 1e-9
    assert "credit_pulse" not in out["weights"]
    assert out["weights"]["sector_perf"] == 0.25
    # band labels populated (signal_band over total 8.0).
    assert out["size"] and out["bias"] and out["signal"]
    # velocity text built from the prior series (full backfill since live).
    assert "3d ROC" in out["velocity"]["text"] and "20d Z" in out["velocity"]["text"]
    # ... and the SAME numbers published raw, so a renderer never parses prose.
    vals = out["velocity"]["values"]
    assert set(vals) == {"roc_3d", "roc_5d", "z_20d"}
    assert f"{vals['roc_3d']:+.2f}" in out["velocity"]["text"]
    assert f"{vals['z_20d']:+.2f}" in out["velocity"]["text"]
    # vix 9 vs sector_perf 2 -> >=4 spread -> a divergence label.
    assert "DIVERGENCE" in out["divergence"]
    # ... and its structured twin names the same two components.
    det = out["divergence_detail"]
    assert det["high"]["name"] in out["divergence"]
    assert det["low"]["name"] in out["divergence"]
    assert det["high"]["score"] == 9.0 and det["low"]["score"] == 2.0
    # trend defaults to the neutral directional dict when none is threaded in.
    tr = out["trend"]
    assert tr is not None
    assert tr["state"] in _TREND_STATES
    assert {"label", "description", "raw_state", "score", "smoothed_score",
            "confidence", "sub_scores"} <= set(tr)


def test_derive_composite_extras_defensive_no_spy():
    """No trend threaded in -> neutral placeholder; minimal snaps ->
    velocity dashes, no crash."""
    out = compute.derive_composite_extras(None, [], [])
    assert out["trend"]["state"] == "neutral"
    assert out["trend_30d_ago"]["state"] == "neutral"
    assert out["divergence"] == ""
    assert out["velocity"]["flag"] == ""
    assert isinstance(out["weights"], dict)
    # The three value keys are ALWAYS present, so a renderer never has to tell
    # "key missing" from "value None" — only None means "not enough history".
    assert out["velocity"]["values"] == {"roc_3d": None, "roc_5d": None,
                                         "z_20d": None}
    assert out["divergence_detail"] is None


def test_an_unusable_composite_total_publishes_no_band_at_all():
    """Absence must not render as the BOTTOM band.

    ``signal_band`` is a TOTAL function over the reals — ``>=9 / >=7 / >=5 /
    >=3 / else`` — with no absence branch, so a manufactured 0.0
    (``_safe_float``'s default) and a NaN (which fails every ``>=``) BOTH fall
    out of its last return as ``('0.70x', 'Short', 'Strong Bear')``: the most
    bearish word in the vocabulary at the smallest position size, and nothing
    downstream can tell it from a measured one.

    Two of these shapes genuinely reach production. ``live=None`` with an empty
    backfill is the service starting before the proxy is warm — ``load_live``
    swallows every exception and ``_load_snapshots_cached`` degrades to
    ``([], [])`` — and ``handlers._composite_gate`` skips it precisely because
    there is no snapshot to validate. NaN passes that gate too, since
    ``float(nan)`` does not raise. The remaining three abort the refresh at the
    gate today, and are pinned here so a future loosening of it cannot quietly
    reopen this path.

    ``None`` is the shape, not ``""``: all three renderers of these words — the
    Desk strip, the Market Regime Console and the pushed market snapshot —
    already dash on it, two of them by testing ``size is not None``, and an
    empty-string triple is a TRUTHY tuple that would render blank instead.
    """
    unusable = [
        (None, []),                                        # no live, no backfill
        (None, [{"composite": {}}]),                       # snapshot carries no score
        (None, [{"composite": {"total_score": None}}]),
        (None, [{"composite": {"total_score": float("nan")}}]),
        (None, [{"composite": {"total_score": "n/a"}}]),
    ]
    for live, snaps in unusable:
        out = compute.derive_composite_extras(live, snaps, [])
        assert (out["size"], out["bias"], out["signal"]) == (None, None, None), snaps


def test_a_genuinely_bearish_composite_still_bands_strong_bear():
    """The guard above must reject ABSENCE, not low scores. 1.00 is a real
    reading and the bottom band is the correct answer for it — this is what
    stops the fix from being 'publish None whenever the news is bad'."""
    out = compute.derive_composite_extras(None, [_snap("2026-06-01", 1.0)], [])
    assert (out["size"], out["bias"], out["signal"]) == ("0.70x", "Short",
                                                        "Strong Bear")


def test_a_raising_signal_band_publishes_the_same_absence_shape(monkeypatch):
    """One function, one way of saying "no band".

    The guard's fallback used to be ``("—", "", "")``, which is a THIRD shape:
    a non-None ``size`` opens the populated branch in both
    ``sentiment.tiles`` and ``market_snapshot`` (each gated on
    ``size is not None``), which then render an em-dash modifier beside two
    blank words. Absence is ``None`` here for the same reason it is ``None``
    above."""
    def _raise(_total):
        raise RuntimeError("band engine drift")

    monkeypatch.setattr(compute, "signal_band", _raise)
    out = compute.derive_composite_extras(None, [_snap("2026-06-01", 8.0)], [])
    assert (out["size"], out["bias"], out["signal"]) == (None, None, None)


def test_divergence_detail_stays_none_when_the_engine_does_not_fire():
    """The >=4-point rule is the ENGINE's to own. The structured pair only ever
    names the components of a divergence the engine already declared — it must
    never re-decide, or the two can disagree."""
    snaps = [_snap(f"2026-05-{d:02d}", 5.0) for d in range(1, 21)]
    flat = _snap("2026-06-01", 5.0)          # every component 5.0 -> 0 spread
    out = compute.derive_composite_extras(flat, snaps, [])
    assert out["divergence"] == ""
    assert out["divergence_detail"] is None


def test_evidence_detail_marks_choppy_and_crisis_lines_as_adverse():
    """Severity follows the SOURCE REGIME, not the wording."""
    class _Scores:
        evidence = ["ADX 36 rising", "11 EMA whipsaws", "VIX1D spike 40%"]
        evidence_detail = [{"text": "ADX 36 rising", "regime": "trending"},
                           {"text": "11 EMA whipsaws", "regime": "choppy"},
                           {"text": "VIX1D spike 40%", "regime": "crisis"}]

    out = compute.evidence_detail(_Scores())
    assert [d["severity"] for d in out] == ["info", "warn", "warn"]
    assert [d["text"] for d in out] == _Scores.evidence


def test_evidence_detail_falls_back_to_the_flat_list():
    """A scores object predating the engine field still yields usable chips
    rather than an empty tags card."""
    class _Old:
        evidence = ["EMA flat", "Band-hug 50%"]

    out = compute.evidence_detail(_Old())
    assert [d["text"] for d in out] == ["EMA flat", "Band-hug 50%"]
    assert all(d["severity"] == "info" and d["regime"] == "" for d in out)


@pytest.mark.parametrize("scores", [None, object(), "x"])
def test_evidence_detail_never_raises(scores):
    assert compute.evidence_detail(scores) == []


def test_evidence_detail_skips_malformed_entries():
    class _Junk:
        evidence = []
        evidence_detail = [None, "x", {"text": "ok", "regime": "choppy"}]

    out = compute.evidence_detail(_Junk())
    assert out == [{"text": "ok", "regime": "choppy", "severity": "warn"}]


def test_build_trend_dict_none_on_empty():
    assert compute.build_trend_dict([]) is None
    assert compute.build_trend_dict(None) is None


def test_bridge_trend_merges_intraday_over_daily(monkeypatch):
    """``_bridge_trend`` overlays the intraday model's directional state +
    trend_score/sub_scores onto the daily classify dict's structural sma_*."""
    monkeypatch.setattr(compute, "build_trend_dict",
                        lambda spy: {"state": "range", "sma_50": 480.0,
                                     "sma_200": 450.0, "spy_close": 500.0,
                                     "confidence": 0.4})
    intraday = {"state": "bullish", "label": "Bullish", "description": "x",
                "raw_state": "bullish", "confidence": 0.9,
                "smoothed_score": 84.0, "sub_scores": {"price": 88}}
    merged = compute._bridge_trend(intraday, spy=[1.0, 2.0])
    assert merged["state"] == "bullish"
    assert merged["trend_score"] == 84.0
    assert merged["sub_scores"] == {"price": 88}
    assert merged["confidence"] == 0.9
    # structural fields preserved from the daily dict
    assert merged["sma_50"] == 480.0
    assert merged["spy_close"] == 500.0


def test_bridge_trend_falls_back_to_daily_when_no_intraday(monkeypatch):
    """No intraday state (cold start): keep the daily dict's structural
    back-compat fields, but the published ``state`` is OVERRIDDEN to the new-vocab
    NEUTRAL — never the daily dict's OLD-vocab band (which regime_filter, rekeyed
    to the five-state vocabulary, would fail-open on)."""
    daily = {"state": "range", "sma_50": 480.0, "drawdown": -0.03,
             "spy_close": 500.0, "confidence": 0.4}
    monkeypatch.setattr(compute, "build_trend_dict", lambda spy: dict(daily))

    for intraday in (None, {"confidence": 0.9}):  # absent / present-but-no-state
        out = compute._bridge_trend(intraday, spy=[1.0])
        # published state is the RECOGNIZED new-vocab neutral, not old-vocab.
        assert out["state"] == "neutral"
        assert out["state"] not in {"range", "bull_trend", "pullback_in_bull",
                                    "bear_rally", "bear_trend"}
        assert out["label"] == "Neutral"
        assert out["raw_state"] == "neutral"
        assert out["confidence"] == 0.0
        # structural back-compat fields still sourced from the daily dict.
        assert out["sma_50"] == 480.0
        assert out["drawdown"] == -0.03
        assert out["spy_close"] == 500.0

    # no daily dict at all -> None (nothing to publish, no old-vocab leak).
    monkeypatch.setattr(compute, "build_trend_dict", lambda spy: None)
    assert compute._bridge_trend(None, spy=[]) is None


def test_derive_sector_summary_values():
    sd = [
        {"kind": "sector", "sector": "Tech", "etf": "XLK",
         "sp_weight": 30.0, "name": "Tech"},
        {"kind": "sector", "sector": "Energy", "etf": "XLE",
         "sp_weight": 5.0, "name": "Energy"},
    ]
    quotes = {"XLK": {"change_pct": 1.0}, "XLE": {"change_pct": -0.5}}
    out = compute.derive_sector_summary({"sector_data": sd, "quotes": quotes})
    assert set(out) == {"wpct", "score"}
    assert out["wpct"] is not None
    assert isinstance(out["score"], float)


def test_derive_sector_summary_defensive():
    out = compute.derive_sector_summary(None)
    assert out == {"wpct": None, "score": 0.0}


def test_derive_composite_extras_includes_trend_30d_ago():
    snaps = [{"composite": {"total_score": "6.00"}}]
    out = compute.derive_composite_extras(live=None, snaps=snaps, spy=[])
    assert "trend" in out and "trend_30d_ago" in out
    t30 = out["trend_30d_ago"]
    assert t30 is not None and t30.get("state") in _TREND_STATES
    # neutral placeholder shape (directional, not the daily build_trend_dict).
    assert "sub_scores" in t30


def test_derive_composite_extras_trend_30d_passes_through():
    t30 = {"state": "bull_trend", "score": 90.0, "marker": "verbatim30"}
    out = compute.derive_composite_extras(live=None, snaps=[], spy=[],
                                          trend_30d=t30)
    assert out["trend_30d_ago"] == t30


def test_derive_composite_extras_includes_trend_7d():
    """The Week horizon degrades to the same neutral placeholder the Month one
    does, so the ring always sees a fully-shaped payload."""
    out = compute.derive_composite_extras(live=None, snaps=[], spy=[])
    t7 = out["trend_7d"]
    assert t7 is not None and t7.get("state") in _TREND_STATES
    assert t7.get("score") == 50.0
    assert "sub_scores" in t7


def test_derive_composite_extras_keeps_trend_7d_and_30d_distinct():
    """Both structural horizons pass through VERBATIM and land on their OWN key
    — a swap of the two arguments must be visible (the Week and Month arcs are
    otherwise near-identical numbers, so a weak assertion would not notice)."""
    t7 = {"state": "bull_trend", "score": 71.0, "marker": "verbatim7"}
    t30 = {"state": "bear_trend", "score": 22.0, "marker": "verbatim30"}
    out = compute.derive_composite_extras(live=None, snaps=[], spy=[],
                                          trend=None, trend_30d=t30, trend_7d=t7)
    assert out["trend_7d"] == t7
    assert out["trend_30d_ago"] == t30


# --- intraday trend (Phase 3) -------------------------------------------------

_TREND_STATES = {"bullish", "lack_of_bullishness", "neutral",
                 "lack_of_bearishness", "bearish"}


def _bars(n, start, step, vol=1_000_000):
    """A synthetic OHLCV DataFrame of ``n`` rising (step>0) / falling bars."""
    closes = [start + i * step for i in range(n)]
    return pd.DataFrame({
        "open": closes,
        "high": [c + abs(step) for c in closes],
        "low": [c - abs(step) for c in closes],
        "close": closes,
        "volume": [vol] * n,
        "datetime": pd.date_range("2026-06-01", periods=n, freq="5min"),
    })


class _FakeBullSchwab:
    """Canned bullish market: rising bars, advn>decn, low/falling VIX, green
    cyclical sectors. Every method returns data (no failures)."""

    def get_intraday_history(self, symbol, minutes=15, days=1):
        if symbol == "SPY":
            return _bars(120, 500.0, 0.5)
        return _bars(120, 100.0, 0.2)

    def get_daily_history(self, symbol, months=12):
        if symbol == "$VIX":
            # last close lower than prior -> falling VIX
            return _bars(60, 20.0, -0.05)
        return _bars(260, 400.0, 0.6)

    def get_quote(self, symbol):
        if symbol == "$VIX":
            return {"last": 14.0}
        return {"last": 1.0}

    def get_quotes(self, symbols):
        out = {}
        for s in symbols:
            if s in ("$ADVN",):
                out[s] = {"last": 2400.0}
            elif s in ("$DECN",):
                out[s] = {"last": 600.0}
            elif s.startswith("$NY") or s in ("$NEWH", "$NEWL", "$SPXA50R", "$MMFI"):
                # Schwab answers none of these (measured 2026-11-27): this fake
                # used to, and so pinned a breadth path prod never ran.
                continue
            elif s in ("$VIX1D",):
                out[s] = {"last": 13.0}
            elif s in ("$VIX9D",):
                out[s] = {"last": 15.0}
            else:
                # sector / industry ETFs -> green day move
                out[s] = {"last": 100.0, "change_pct": 1.2}
        return out


class _FakeDeadSchwab:
    """Every method raises or returns None (proxy down / no data)."""

    def get_intraday_history(self, *a, **k):
        raise RuntimeError("dead")

    def get_daily_history(self, *a, **k):
        return None

    def get_quote(self, *a, **k):
        raise RuntimeError("dead")

    def get_quotes(self, *a, **k):
        return None


def test_compute_intraday_trend_shape_and_bull():
    # Bullish DIRECTION (rising tape) + POSITIVE aggression (falling put fear /
    # falling put demand) -> the ``bullish`` state.
    out = compute.compute_intraday_trend(
        _FakeBullSchwab(),
        flow_skew={"SPY": {"rr_delta": -3.0}},
        sector_pc_delta=-0.2)
    for k in ("score", "smoothed_score", "state", "label", "description",
              "sub_scores", "sub_confidence", "confidence",
              "aggression", "aggression_confidence", "evidence"):
        assert k in out, f"missing key {k}"
    assert 0.0 <= out["score"] <= 100.0
    assert out["score"] > 60.0
    assert out["aggression"] > 0.0          # positive aggression from the inputs
    assert out["state"] == "bullish"
    assert set(out["sub_scores"]) == {"price", "breadth", "sector", "vix"}
    assert set(out["sub_confidence"]) == {"price", "breadth", "sector", "vix"}
    # The 45% price input must actually contribute — a DataFrame in a boolean
    # `or` used to raise "truth value ambiguous", silently zeroing this block.
    assert out["sub_confidence"]["price"] > 0.0
    assert out["sub_scores"]["price"] > 50.0   # rising tape -> bullish price score
    # evidence carries the direction + aggression readouts.
    assert any("direction" in e for e in out["evidence"])
    assert any("aggression" in e for e in out["evidence"])


def test_compute_intraday_trend_bull_direction_negative_aggression():
    """A bullish DIRECTION with NEGATIVE aggression (rising put fear via a
    positive rr_delta + rising sector put demand) flips to lack_of_bullishness —
    the aggression axis, not direction alone, decides the state."""
    out = compute.compute_intraday_trend(
        _FakeBullSchwab(),
        flow_skew={"SPY": {"rr_delta": 3.0}},
        sector_pc_delta=0.2)
    assert out["score"] > 60.0              # direction still bullish
    assert out["aggression"] < 0.0          # but aggression is negative
    assert out["state"] == "lack_of_bullishness"
    # both put-skew + sector P/C evidence lines present.
    assert any("put-skew" in e for e in out["evidence"])
    assert any("sector P/C" in e for e in out["evidence"])


def test_compute_intraday_trend_graceful_without_flow_inputs():
    """Missing flow_skew + None sector_pc_delta still classifies (effort-only /
    neutral aggression) without crashing — a valid new-vocab state."""
    out = compute.compute_intraday_trend(_FakeBullSchwab())  # no flow inputs
    assert out["state"] in _TREND_STATES
    assert {"aggression", "aggression_confidence", "evidence"} <= set(out)
    # no put-skew / sector-P&C evidence when those inputs are absent.
    assert not any("put-skew" in e for e in out["evidence"])
    assert not any("sector P/C" in e for e in out["evidence"])


def test_compute_intraday_trend_defensive_no_data():
    out = compute.compute_intraday_trend(_FakeDeadSchwab())
    assert out["score"] == 50.0
    assert out["confidence"] == 0.0
    assert out["state"] == "neutral"
    assert out["aggression"] == 0.0
    assert set(out["sub_scores"]) == {"price", "breadth", "sector", "vix"}


def test_compute_intraday_trend_hysteresis_threads_state():
    """A single divergent read does NOT flip a prior committed new-vocab state
    (2-day hysteresis): commit_state needs HYSTERESIS_DAYS matching raws to flip."""
    out = compute.compute_intraday_trend(
        _FakeBullSchwab(), prior_history=["neutral"], prior_committed="neutral",
        flow_skew={"SPY": {"rr_delta": -3.0}}, sector_pc_delta=-0.2)
    # committed state stays 'neutral' on the first divergent read.
    assert out["state"] == "neutral"
    # raw_state reflects the fresh (bullish) classification.
    assert out["raw_state"] == "bullish"
    # the rolling history was advanced by commit_state.
    assert out["state_history"] and out["state_history"][-1] == out["raw_state"]


def test_compute_intraday_trend_migration_guard_old_vocab_prior():
    """A stale OLD-vocab prior_committed ('range') is treated as a cold start —
    the new-vocab state is adopted immediately (no 2-read transient)."""
    out = compute.compute_intraday_trend(
        _FakeBullSchwab(), prior_history=["range"], prior_committed="range",
        flow_skew={"SPY": {"rr_delta": -3.0}}, sector_pc_delta=-0.2)
    assert out["state"] in _TREND_STATES
    assert out["state"] != "range"
    # cold start -> committed == raw (adopted immediately, not held at 'range').
    assert out["state"] == out["raw_state"] == "bullish"


# --- micro-structure refinements: session / rejection / profile ---------------

def _wick_bars(n, start, step, wick, tail, vol=1_000_000):
    """A rising DAILY OHLCV frame with big UPPER wicks + tiny lower tails —
    exhaustion/rejection near the highs (bearish for aggression)."""
    closes = [start + i * step for i in range(n)]
    return pd.DataFrame({
        "open": closes,
        "high": [c + wick for c in closes],   # long upper wick
        "low": [c - tail for c in closes],     # tiny lower tail
        "close": closes,
        "volume": [vol] * n,
        "datetime": pd.date_range("2026-06-01", periods=n, freq="D"),
    })


class _FakeExhaustedRallySchwab(_FakeBullSchwab):
    """Rising intraday tape (bullish DIRECTION) but the DAILY SPY frame prints
    big upper wicks near the highs -> rejection/exhaustion (negative aggression)."""

    def get_daily_history(self, symbol, months=12):
        if symbol == "$VIX":
            return _bars(60, 20.0, -0.05)
        return _wick_bars(60, 400.0, 0.6, wick=3.0, tail=0.2)


def test_session_structure_nudges_price_direction_up(monkeypatch):
    """A strongly-bullish session structure (above VWAP + OR break) blends INTO
    the price sub-score, lifting the direction vs the same read with no session."""
    ss = compute.session_structure_mod
    # control: session forced to zero confidence -> no blend, price untouched.
    monkeypatch.setattr(ss, "score_session_structure",
                        lambda *a, **k: ss.SessionStructure(0.0, 0.0))
    base = compute.compute_intraday_trend(_FakeBullSchwab())
    # treatment: a max-bullish structure blends in and raises the price sub-score.
    monkeypatch.setattr(ss, "score_session_structure",
                        lambda *a, **k: ss.SessionStructure(1.0, 1.0))
    boosted = compute.compute_intraday_trend(_FakeBullSchwab())
    assert boosted["sub_scores"]["price"] > base["sub_scores"]["price"]
    # the session readout appears only when it carries confidence.
    assert any("session" in e for e in boosted["evidence"])
    assert not any("session" in e for e in base["evidence"])


def test_rejection_pushes_aggression_more_negative(monkeypatch):
    """Big daily upper wicks (rejection) drag the aggression axis MORE negative;
    a bullish direction + negative aggression -> lack_of_bullishness."""
    sch = _FakeExhaustedRallySchwab()
    real = compute.compute_intraday_trend(sch)          # real rejection reading
    rd = compute.rejection_mod
    monkeypatch.setattr(rd, "score_rejection_defense",
                        lambda *a, **k: rd.RejectionDefense(0.0, 0.0))
    base = compute.compute_intraday_trend(sch)          # rejection dropped out
    assert real["score"] > 60.0                         # direction still bullish
    assert real["aggression"] < base["aggression"]      # rejection dragged it down
    assert real["aggression"] < 0.0
    assert real["state"] == "lack_of_bullishness"
    assert any("rejection/defense" in e for e in real["evidence"])
    assert not any("rejection/defense" in e for e in base["evidence"])


def test_balanced_profile_dampens_aggression(monkeypatch):
    """A strongly-balanced single-HVN profile shrinks |aggression| toward 0
    (rotational balance -> more likely Neutral)."""
    ps = compute.profile_mod
    sch = _FakeBullSchwab()
    kwargs = dict(flow_skew={"SPY": {"rr_delta": -1.0}})   # mild positive aggression
    # control: no balance (strength 0) -> no damping.
    monkeypatch.setattr(ps, "classify_profile_shape",
                        lambda *a, **k: ps.ProfileShape("trend", 0.0, 0.0))
    base = compute.compute_intraday_trend(sch, **kwargs)
    # treatment: a max-balanced session -> heavy damping (factor 1-0.5*1=0.5).
    monkeypatch.setattr(ps, "classify_profile_shape",
                        lambda *a, **k: ps.ProfileShape("balance", 1.0, 1.0))
    damped = compute.compute_intraday_trend(sch, **kwargs)
    assert abs(damped["aggression"]) < abs(base["aggression"])
    assert any("profile balance" in e for e in damped["evidence"])
    assert any("profile trend" in e for e in base["evidence"])   # shape still logged


def test_order_flow_makes_aggression_more_positive():
    """Streamed positive SPY aggressor ratio lifts the aggression axis (NO sign
    flip — net buying is aligned) and logs an order-flow evidence line; a mirror
    negative ratio drags it down. Same schwab fixture, only order_flow differs."""
    sch = _FakeBullSchwab()
    base = compute.compute_intraday_trend(sch)  # no order_flow
    hi = compute.compute_intraday_trend(
        sch, order_flow={"SPY": {"aggressor_ratio": 0.8, "n": 50}})
    lo = compute.compute_intraday_trend(
        sch, order_flow={"SPY": {"aggressor_ratio": -0.8, "n": 50}})
    assert hi["aggression"] > base["aggression"]   # positive flow lifts aggression
    assert hi["aggression"] > lo["aggression"]     # monotonic in the ratio
    assert any("order-flow" in e for e in hi["evidence"])
    assert not any("order-flow" in e for e in base["evidence"])


def test_order_flow_missing_or_malformed_drops_out():
    """None / no-SPY / ratio-None order_flow all drop the component out; the
    classifier still runs and produces a valid state (graceful degradation)."""
    sch = _FakeBullSchwab()
    for of in (None, {}, {"QQQ": {"aggressor_ratio": 0.9, "n": 40}},
               {"SPY": {"aggressor_ratio": None, "n": 0}},
               {"SPY": "not-a-dict"}):
        out = compute.compute_intraday_trend(sch, order_flow=of)
        assert out["state"] in _TREND_STATES
        assert not any("order-flow" in e for e in out["evidence"])


def test_option_flow_pushes_aggression_negative():
    """A put-buying OPTION-flow signal (signal<0) drags the aggression axis MORE
    NEGATIVE; against a bullish direction it flips toward lack_of_bullishness, and
    logs an option-flow evidence line. Same schwab fixture, only order_flow differs."""
    sch = _FakeBullSchwab()
    base = compute.compute_intraday_trend(sch)  # no option flow
    bear = compute.compute_intraday_trend(
        sch, order_flow={"options": {"signal": -0.7, "n": 40}})
    assert bear["aggression"] < base["aggression"]       # put-buying → more negative
    assert bear["state"] == "lack_of_bullishness"        # bullish dir, negative aggression
    assert any("option-flow" in e for e in bear["evidence"])
    assert not any("option-flow" in e for e in base["evidence"])


def test_option_flow_call_buying_more_positive():
    """A call-buying OPTION-flow signal (signal>0) lifts the aggression axis (NO flip)."""
    sch = _FakeBullSchwab()
    base = compute.compute_intraday_trend(sch)
    bull = compute.compute_intraday_trend(
        sch, order_flow={"options": {"signal": 0.7, "n": 40}})
    assert bull["aggression"] > base["aggression"]


def test_option_flow_missing_drops_out():
    """Missing / malformed ``options`` drops the option-flow component out; the
    classifier still runs and produces a valid state."""
    sch = _FakeBullSchwab()
    for of in (None, {}, {"SPY": {"aggressor_ratio": 0.5, "n": 10}},
               {"options": {"signal": None, "n": 0}},
               {"options": "not-a-dict"}):
        out = compute.compute_intraday_trend(sch, order_flow=of)
        assert out["state"] in _TREND_STATES
        assert not any("option-flow" in e for e in out["evidence"])


def test_micro_signals_drop_out_on_no_data():
    """No frames (proxy down) -> session/rejection/profile all drop out; the
    classifier still returns a valid neutral state (graceful)."""
    out = compute.compute_intraday_trend(_FakeDeadSchwab())
    assert out["state"] == "neutral"
    assert not any("session" in e for e in out["evidence"])
    assert not any("rejection/defense" in e for e in out["evidence"])
    assert not any("profile" in e for e in out["evidence"])


# --- 30-day structural trend (Phase 3) ----------------------------------------

def test_compute_30d_trend_from_daily():
    spy = _bars(260, 400.0, 0.6)  # steadily rising daily closes
    months = {"XLK": 4.0, "XLF": 3.0, "XLY": 2.5, "XLP": -0.5, "XLU": -1.0}
    out = compute.compute_30d_trend(spy, months)
    for k in ("score", "state", "label", "description", "confidence",
              "sub_scores"):
        assert k in out
    assert out["score"] > 60.0
    assert out["state"] in {"bull_trend", "pullback_in_bull", "range"}
    assert set(out["sub_scores"]) == {"price", "sector"}


def test_compute_30d_trend_insufficient_data():
    out = compute.compute_30d_trend(None, {})
    assert out["score"] == 50.0
    assert out["state"] == "range"


def test_compute_30d_trend_self_fetch_cached_hourly(monkeypatch):
    """The self-fetching (no-args) path — the one the 15-min trend recompute
    calls — must NOT refetch ~12 histories every 15 min for a ~daily-changing
    structural gauge: the result is TTL-cached ~1 hour."""
    calls = {"spy": 0, "sectors": 0}

    def fake_daily(schwab, symbol, months):
        calls["spy"] += 1
        return _bars(260, 400.0, 0.6)

    def fake_sectors():
        calls["sectors"] += 1
        return {"XLK": 4.0, "XLF": 3.0, "XLP": -0.5}

    monkeypatch.setattr(compute, "_safe_daily", fake_daily)
    monkeypatch.setattr(compute, "_fetch_sector_month_pcts", fake_sectors)
    compute.reset_trend_30d_cache()

    first = compute.compute_30d_trend()
    assert calls == {"spy": 1, "sectors": 1}   # cold: fetched
    second = compute.compute_30d_trend()
    assert calls == {"spy": 1, "sectors": 1}   # within TTL: no refetch
    assert second == first                      # same cached result

    compute._TREND_30D_CACHE["ts"] -= compute.TREND_30D_TTL_SEC + 1
    compute.compute_30d_trend()
    assert calls == {"spy": 2, "sectors": 2}   # TTL expired: refetched


def test_compute_30d_trend_explicit_args_bypass_cache(monkeypatch):
    """Passing explicit data (the offline/test path) neither reads nor pollutes
    the self-fetch cache."""
    monkeypatch.setattr(
        compute, "_safe_daily",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not fetch")))
    compute.reset_trend_30d_cache()
    spy = _bars(260, 400.0, 0.6)
    out = compute.compute_30d_trend(spy, {"XLK": 4.0})
    assert out["score"] > 50.0
    assert compute._TREND_30D_CACHE["result"] is None  # cache untouched


# --- 7-day structural trend (the Week arc) ------------------------------------

def test_compute_7d_trend_shape():
    spy = _bars(260, 400.0, 0.6)
    weeks = {"XLK": 2.0, "XLF": 1.5, "XLY": 1.2, "XLP": -0.3, "XLU": -0.5}
    out = compute.compute_7d_trend(spy, weeks)
    for k in ("score", "state", "label", "description", "confidence",
              "sub_scores"):
        assert k in out
    assert out["score"] > 60.0
    assert set(out["sub_scores"]) == {"price", "sector"}


def test_compute_7d_trend_neutral_without_data():
    out = compute.compute_7d_trend(None, {})
    assert out["score"] == 50.0
    assert out["state"] == "range"


def test_compute_7d_trend_tracks_sector_breadth():
    """Broad green sectors must score above broad red ones, SPY held fixed."""
    spy = _bars(260, 400.0, 0.6)
    green = {"XLK": 2.0, "XLF": 1.5, "XLY": 1.2, "XLI": 0.8, "XLP": 0.3}
    red = {"XLK": -2.0, "XLF": -1.5, "XLY": -1.2, "XLI": -0.8, "XLP": -0.3}
    up = compute.compute_7d_trend(spy, green)
    down = compute.compute_7d_trend(spy, red)
    assert up["sub_scores"]["sector"] > 50.0 > down["sub_scores"]["sector"]
    assert up["score"] > down["score"]


def test_compute_7d_trend_never_raises_on_junk():
    spy = _bars(260, 400.0, 0.6)
    for pcts in ({"XLK": "wat"}, {"XLK": None}, {None: 1.0}, "not-a-dict", []):
        out = compute.compute_7d_trend(spy, pcts)
        assert out["score"] == out["score"]          # not NaN
        assert 0.0 <= out["score"] <= 100.0
    for frame in (None, "not-a-frame", 42):
        out = compute.compute_7d_trend(frame, {"XLK": 1.0})
        assert 0.0 <= out["score"] <= 100.0


def test_compute_7d_trend_self_fetch_cached(monkeypatch):
    """The self-fetching path (what the 15-min recompute calls) is TTL-cached."""
    calls = {"spy": 0, "sectors": 0}

    def fake_daily(schwab, symbol, months):
        calls["spy"] += 1
        return _bars(260, 400.0, 0.6)

    def fake_weeks():
        calls["sectors"] += 1
        return {"XLK": 2.0, "XLF": 1.5, "XLP": -0.3}

    monkeypatch.setattr(compute, "_safe_daily", fake_daily)
    monkeypatch.setattr(compute, "_fetch_sector_week_pcts", fake_weeks)
    compute.reset_trend_7d_cache()

    first = compute.compute_7d_trend()
    assert calls == {"spy": 1, "sectors": 1}
    second = compute.compute_7d_trend()
    assert calls == {"spy": 1, "sectors": 1}          # within TTL: no refetch
    assert second == first

    compute._TREND_7D_CACHE["ts"] -= compute.TREND_7D_TTL_SEC + 1
    compute.compute_7d_trend()
    assert calls == {"spy": 2, "sectors": 2}          # TTL expired: refetched


def test_compute_7d_trend_explicit_args_bypass_cache(monkeypatch):
    monkeypatch.setattr(
        compute, "_safe_daily",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not fetch")))
    compute.reset_trend_7d_cache()
    out = compute.compute_7d_trend(_bars(260, 400.0, 0.6), {"XLK": 2.0})
    assert out["score"] > 50.0
    assert compute._TREND_7D_CACHE["result"] is None


def test_week_and_month_gauges_read_their_own_horizon(monkeypatch):
    """The two structural gauges must read DIFFERENT columns of the shared sector
    fetch. Feed a tape that is green over the week and red over the month: the
    Week arc has to come out bullish and the Month arc bearish. Swapping the two
    horizons in either function flips both and fails here."""
    monkeypatch.setattr(compute, "_safe_daily",
                        lambda *a, **k: _bars(260, 400.0, 0.6))

    import sectors_ref
    monkeypatch.setattr(sectors_ref, "load_sectors_data",
                        lambda *a, **k: [{"kind": "sector", "etf": e}
                                         for e in ("XLK", "XLF", "XLY", "XLP")])
    monkeypatch.setattr(
        compute, "_fetch_closes",
        lambda etfs, months: ({}, {e: {"day3_pct": 0.0, "week_pct": 2.0,
                                       "month_pct": -2.0} for e in etfs}))
    compute.reset_sector_pcts_cache()
    compute.reset_trend_7d_cache()
    compute.reset_trend_30d_cache()

    week = compute.compute_7d_trend()
    month = compute.compute_30d_trend()
    assert week["sub_scores"]["sector"] > 50.0
    assert month["sub_scores"]["sector"] < 50.0


def test_week_horizon_uses_a_tighter_cyc_def_scale():
    """A week's cyclical-vs-defensive spread is smaller than a month's, so the
    same spread must read as STRONGER leadership at the weekly horizon."""
    spy = _bars(260, 400.0, 0.6)
    pcts = {"XLK": 1.0, "XLY": 1.0, "XLP": 0.0, "XLU": 0.0}
    week = compute.compute_7d_trend(spy, pcts)
    month = compute.compute_30d_trend(spy, pcts)
    assert week["sub_scores"]["sector"] > month["sub_scores"]["sector"]


def test_non_finite_sector_pct_is_treated_as_missing():
    """A NaN %-move must NOT read as a real value. ``intraday_trend._clamp`` is
    ``max(lo, min(hi, v))``, which returns the HIGH bound for NaN — so an
    unguarded NaN renders as MAXIMUM cyclical leadership at full confidence.
    Dropping it (lowering n_total, and so the sub-score's confidence) is what a
    missing sector should do. Applies to both structural horizons."""
    nan = float("nan")
    spy = _bars(260, 400.0, 0.6)
    with_nan = {"XLK": nan, "XLF": 1.5, "XLY": 1.2, "XLP": -0.3}
    without = {"XLF": 1.5, "XLY": 1.2, "XLP": -0.3}
    assert compute.compute_7d_trend(spy, with_nan) == \
        compute.compute_7d_trend(spy, without)
    assert compute.compute_30d_trend(spy, with_nan) == \
        compute.compute_30d_trend(spy, without)


# --- non-finite PRICE indicators (the same _clamp trap, other sub-score) ------
#
# ``intraday_trend._clamp`` is ``max(lo, min(hi, v))`` and ``min(hi, nan)``
# returns ``hi``, so an unguarded NaN indicator clamps to the HIGH bound. Before
# ``compute._finite_score_price`` the all-NaN read scored 92.50 at confidence 1.0
# through ``compute_intraday_trend`` (the live Day gauge) and 82.50 at the
# unchanged 0.333 through ``_structural_trend``. Deleting that guard turns every
# test in this block red.

def test_all_non_finite_price_indicators_score_neutral_not_maximum():
    """The measured regression, pinned at both call sites' argument shapes."""
    nan = float("nan")
    # compute_intraday_trend's shape: vwap_pct is LIVE, 3 timeframes. Was 92.50/1.0.
    live = compute._finite_score_price(nan, nan, nan, nan, nan, n_timeframes=3)
    assert live.score == 50.0
    assert live.confidence == 0.0
    # _structural_trend's shape: no VWAP at a daily horizon, one timeframe of
    # one. Was 82.50/0.333 before the guard. (Until 2026-10-04 this shape passed
    # a literal 0.0 for VWAP, and that invented reading kept a sliver of
    # confidence alive here - audit AC-50.)
    struct = compute._finite_score_price(nan, None, nan, nan, nan, n_timeframes=1,
                                         expected_timeframes=1, has_vwap=False)
    assert struct.score == 50.0
    assert struct.confidence == 0.0


def test_infinite_and_junk_price_indicators_also_degrade():
    """+-inf and non-numeric junk are 'no reading' too — and must never raise."""
    inf = float("inf")
    for bad in (inf, -inf, None, "n/a", object()):
        sub = compute._finite_score_price(bad, bad, bad, bad, bad, n_timeframes=3)
        assert (sub.score, sub.confidence) == (50.0, 0.0), bad


def test_one_non_finite_price_indicator_costs_only_its_own_weight():
    """A partial outage degrades proportionally: the missing term contributes
    nothing to the direction and its weight is withheld from the confidence,
    while the surviving indicators still read normally."""
    nan = float("nan")
    good = compute._finite_score_price(25.0, 0.4, 0.1, 55.0, 20.0, n_timeframes=3)
    # VWAP carries 20% of the direction weight.
    no_vwap = compute._finite_score_price(25.0, nan, 0.1, 55.0, 20.0, n_timeframes=3)
    assert no_vwap.confidence == round(good.confidence * 0.8, 3)
    # ... and it must land BELOW the reading that clamps VWAP to its high bound.
    assert no_vwap.score < intraday_trend.score_price(
        25.0, nan, 0.1, 55.0, 20.0, n_timeframes=3).score
    # ADX is a MAGNITUDE scaler, not a direction term: a missing one floors the
    # needle's travel (toward 50) but leaves the confidence alone.
    no_adx = compute._finite_score_price(25.0, 0.4, 0.1, 55.0, nan, n_timeframes=3)
    assert no_adx.confidence == good.confidence
    assert 50.0 < no_adx.score < good.score


def test_finite_price_indicators_pass_through_unchanged():
    """Finite input must be bit-identical to the unguarded scorer — the guard is
    a filter on missing data, not a change to the model."""
    import itertools
    grid = (-1000.0, -50.0, -0.0, 0.0, 1.0, 40.0, 50.0, 100.0)
    for args in itertools.product(grid, repeat=4):
        for adx in (0.0, 12.0, 40.0, 100.0):
            full = args + (adx,)
            assert (compute._finite_score_price(*full, n_timeframes=3)
                    == intraday_trend.score_price(*full, n_timeframes=3))


def test_structural_trend_with_non_finite_indicators_is_neutral(monkeypatch):
    """End-to-end at the second call site: an all-NaN indicator read must drop
    the price sub-score out of the blend, not push it to 82.50."""
    nan = float("nan")
    monkeypatch.setattr(compute.technical, "calculate_ema_alignment",
                        lambda *a, **k: {"alignment_percentage": nan})
    monkeypatch.setattr(compute.technical, "macd_histogram_series",
                        lambda *a, **k: pd.Series([nan]))
    monkeypatch.setattr(compute.technical, "calculate_rsi", lambda *a, **k: nan)
    monkeypatch.setattr(compute.technical, "calculate_adx", lambda *a, **k: nan)
    out = compute._structural_trend(_bars(260, 400.0, 0.6),
                                    {"XLK": 1.0, "XLP": -0.5}, 1.0)
    assert out["sub_scores"]["price"] == 50.0


def test_live_day_gauge_with_non_finite_indicators_is_not_bullish(monkeypatch):
    """End-to-end at the exposed call site: the live Market Trend gauge must read
    the outage as missing data, not as a near-maximum bullish tape."""
    nan = float("nan")
    monkeypatch.setattr(compute.technical, "calculate_ema_alignment",
                        lambda *a, **k: {"alignment_percentage": nan})
    monkeypatch.setattr(compute.technical, "calculate_vwap", lambda *a, **k: nan)
    monkeypatch.setattr(compute.technical, "macd_histogram_series",
                        lambda *a, **k: pd.Series([nan]))
    monkeypatch.setattr(compute.technical, "calculate_rsi", lambda *a, **k: nan)
    monkeypatch.setattr(compute.technical, "calculate_adx", lambda *a, **k: nan)
    out = compute.compute_intraday_trend(_FakeBullSchwab())
    # Confidence 0 is the load-bearing assertion: it drops the 45%-weighted price
    # input out of ``blend_trend`` entirely. Pre-fix this read 1.0.
    assert out["sub_confidence"]["price"] == 0.0
    # The sub-score is 59.9 rather than a flat 50 because step 1b still blends in
    # SESSION STRUCTURE (a separate, genuinely-available reading) at 20%. What
    # matters is that it is nowhere near the 93.9 the clamped NaNs produced here.
    assert out["sub_scores"]["price"] < 70.0


def test_as_finite_is_the_one_filter_behind_both_guards():
    """``_finite_pcts`` (sector) and ``_finite_score_price`` (price) share
    ``_as_finite``, so the two cannot drift apart."""
    assert compute._as_finite(2.5) == 2.5
    assert compute._as_finite("2.5") == 2.5
    assert compute._as_finite(3) == 3.0
    for bad in (float("nan"), float("inf"), float("-inf"), None, "x", object()):
        assert compute._as_finite(bad) is None, bad
    assert compute._finite_pcts({"A": float("nan"), "B": 1.0}) == {"B": 1.0}

# --- shared sector %-move fetch (one fan-out serves both horizons) ------------

def _stub_sector_fetch(monkeypatch, calls):
    """Stub the workbook + the per-ETF history fan-out (no proxy), recording each
    fan-out in ``calls`` so a test can prove how many actually happened."""
    import sectors_ref

    monkeypatch.setattr(sectors_ref, "load_sectors_data",
                        lambda *a, **k: [{"kind": "sector", "etf": "XLK"},
                                         {"kind": "sector", "etf": "XLP"},
                                         {"kind": "industry", "etf": "SMH"}])

    def fake_closes(etfs, months):
        etfs = list(etfs)
        calls.append(etfs)
        return {}, {e: {"day3_pct": 0.1, "week_pct": 1.0 + i,
                        "month_pct": 10.0 + i}
                    for i, e in enumerate(etfs)}

    monkeypatch.setattr(compute, "_fetch_closes", fake_closes)


def test_fetch_sector_pcts_both_horizons_from_one_fetch(monkeypatch):
    """``_fetch_closes`` already derives week AND month %-moves from the same
    frames, so the weekly gauge must cost no extra Schwab calls."""
    calls = []
    _stub_sector_fetch(monkeypatch, calls)
    compute.reset_sector_pcts_cache()

    out = compute._fetch_sector_pcts()

    assert len(calls) == 1                       # ONE fan-out, both horizons
    assert calls[0] == ["XLK", "XLP"]            # sector rows only
    assert out["week"] == {"XLK": 1.0, "XLP": 2.0}
    assert out["month"] == {"XLK": 10.0, "XLP": 11.0}


def test_fetch_sector_pcts_cached(monkeypatch):
    calls = []
    _stub_sector_fetch(monkeypatch, calls)
    compute.reset_sector_pcts_cache()

    compute._fetch_sector_pcts()
    compute._fetch_sector_pcts()
    assert len(calls) == 1                       # within TTL: no refetch

    compute._SECTOR_PCTS_CACHE["ts"] -= compute.SECTOR_PCTS_TTL_SEC + 1
    compute._fetch_sector_pcts()
    assert len(calls) == 2                       # TTL expired: refetched


def test_both_horizon_delegates_share_one_fetch(monkeypatch):
    """The whole point of the refactor: the week and month gauges read the same
    cached fan-out instead of pulling ~11 histories each."""
    calls = []
    _stub_sector_fetch(monkeypatch, calls)
    compute.reset_sector_pcts_cache()

    assert compute._fetch_sector_month_pcts() == {"XLK": 10.0, "XLP": 11.0}
    assert compute._fetch_sector_week_pcts() == {"XLK": 1.0, "XLP": 2.0}
    assert len(calls) == 1


def test_fetch_sector_pcts_degrades_on_failure(monkeypatch):
    import sectors_ref

    def _raise(*a, **k):
        raise RuntimeError("workbook gone")

    monkeypatch.setattr(sectors_ref, "load_sectors_data", _raise)
    compute.reset_sector_pcts_cache()

    assert compute._fetch_sector_pcts() == {"week": {}, "month": {}}
    assert compute._fetch_sector_month_pcts() == {}
    assert compute._fetch_sector_week_pcts() == {}


def test_fetch_sector_pcts_empty_result_not_cached(monkeypatch):
    """A proxy blip returning nothing must not poison the TTL window for an hour
    (same rule as live_composite's P/C cache and ``_fetch_spy_5m``)."""
    calls = []
    _stub_sector_fetch(monkeypatch, calls)

    def empty_closes(etfs, months):
        calls.append(list(etfs))
        return {}, {}

    monkeypatch.setattr(compute, "_fetch_closes", empty_closes)
    compute.reset_sector_pcts_cache()

    assert compute._fetch_sector_pcts() == {"week": {}, "month": {}}
    compute._fetch_sector_pcts()
    assert len(calls) == 2                       # retried, not served from cache


def test_fetch_sector_pcts_returns_copies(monkeypatch):
    """Callers get their own dicts — mutating a result can't corrupt the cache.

    Both paths are covered deliberately: the MISS path builds the dicts, but the
    HIT path is what a caller gets 59 minutes out of 60, and a mutation there
    would poison every remaining read in the TTL window."""
    calls = []
    _stub_sector_fetch(monkeypatch, calls)
    compute.reset_sector_pcts_cache()

    first = compute._fetch_sector_pcts()          # miss path
    first["week"]["XLK"] = 999.0
    first["month"].clear()

    second = compute._fetch_sector_pcts()         # hit path
    assert second["week"]["XLK"] == 1.0
    assert second["month"] == {"XLK": 10.0, "XLP": 11.0}
    second["week"]["XLK"] = -999.0
    second["month"].clear()

    third = compute._fetch_sector_pcts()
    assert third["week"]["XLK"] == 1.0
    assert third["month"] == {"XLK": 10.0, "XLP": 11.0}
    assert len(calls) == 1                        # all three served by one fetch


def test_sector_and_trend_ttls_are_pinned():
    """The cadences are the spec, not an accident: the sector fan-out is hourly
    (daily bars change ~daily) and the week gauge recomputes twice as often as
    the month because a weekly horizon moves faster."""
    assert compute.SECTOR_PCTS_TTL_SEC == 3600
    assert compute.TREND_7D_TTL_SEC == 1800
    assert compute.TREND_30D_TTL_SEC == 3600


def test_derive_composite_extras_passes_through_trend():
    trend = {"state": "bull_trend", "score": 88.0, "marker": "verbatim"}
    out = compute.derive_composite_extras(None, [], [], trend=trend)
    assert out["trend"] == trend


def test_sector_pc_delta_reads_store(monkeypatch):
    """compute.sector_pc_delta opens the store and returns the 5-day delta."""
    import datetime as dt
    from services.sentiment_svc import sector_pcr_history_db as db
    conn = db.connect(":memory:")
    base = dt.date(2026, 6, 16)
    for i in range(6):
        db.record(conn, (base + dt.timedelta(days=i)).isoformat(), 0.50 + i * 0.02)
    monkeypatch.setattr(db, "connect", lambda *a, **k: conn)
    assert abs(compute.sector_pc_delta() - 0.10) < 1e-9   # 0.60 - 0.50


def test_sector_pc_delta_none_on_empty_store(monkeypatch):
    from services.sentiment_svc import sector_pcr_history_db as db
    conn = db.connect(":memory:")
    monkeypatch.setattr(db, "connect", lambda *a, **k: conn)
    assert compute.sector_pc_delta() is None


def test_sector_pc_delta_closes_its_connection(monkeypatch):
    """sector_pc_delta opens a fresh connection every 15-min trend recompute — it
    must CLOSE it, or the service leaks ~26 SQLite handles/day."""
    from services.sentiment_svc import sector_pcr_history_db as db

    class _SpyConn:
        closed = False

        def close(self):
            _SpyConn.closed = True

    monkeypatch.setattr(db, "connect", lambda *a, **k: _SpyConn())
    monkeypatch.setattr(db, "sector_pc_delta", lambda conn: 0.1)
    assert compute.sector_pc_delta() == 0.1
    assert _SpyConn.closed is True


def test_sector_pc_delta_defensive_on_error(monkeypatch):
    """A store-open failure degrades to None, never raises."""
    from services.sentiment_svc import sector_pcr_history_db as db

    def _boom(*a, **k):
        raise RuntimeError("db gone")

    monkeypatch.setattr(db, "connect", _boom)
    assert compute.sector_pc_delta() is None


def test_compute_imports_clean():
    """compute imports without pulling in nicegui or the webgui UI tier."""
    import services.sentiment_svc.compute as c  # noqa: F401
    # The module must not expose a NiceGUI `ui` handle (the page's render does).
    assert not hasattr(compute, "ui")
    # And it must not import nicegui at module scope.
    assert "nicegui" not in compute.__dict__


# ── A dead data feed, driven from the PRODUCER (audit AC-40) ─────────────────
# The absence tests above feed ``derive_composite_extras`` shapes that the
# producer does not emit when every fetch fails. What it emits is the STRING
# "0.00" at aggregate confidence 0.0 - finite, so the old ``_as_finite`` guard
# let it through and it banded as "Strong Bear / Short / 0.70x". These build the
# snapshot with the real ``compute_live`` over a client that fails every call.

class _DeadClient:
    def __getattr__(self, name):
        def _boom(*a, **k):
            raise ConnectionError("proxy down")
        return _boom


_SECTORS = [{"kind": "sector", "etf": e, "sector": e, "sp_weight": 9.0}
            for e in ("XLK", "XLF", "XLE", "XLV", "XLY", "XLP", "XLI", "XLB",
                      "XLU", "XLRE", "XLC")]


def _dead_live():
    import live_composite
    live_composite.reset_pcr_cache()
    return live_composite.compute_live(_DeadClient(), _SECTORS)


def test_a_dead_feed_snapshot_carries_no_total():
    """With every fetch failing there is no composite, and the snapshot says so:
    ``total_score`` is None. It was the string "0.00", which every screen that
    formats the number drew as a real reading at the bottom of the scale - the
    band words were fixed by AC-40, the NUMBER by this (audit AC-60)."""
    live = _dead_live()
    assert live["composite"]["total_score"] is None
    assert live["composite"]["aggregate_confidence"] == 0.0


def test_a_dead_feed_publishes_no_band():
    snaps = [_snap(f"2026-05-{d:02d}", 6.0) for d in range(1, 21)]
    out = compute.derive_composite_extras(_dead_live(), snaps, [])
    assert (out["size"], out["bias"], out["signal"]) == (None, None, None)


def test_a_dead_feed_reports_no_velocity_and_no_regime_break():
    # Twenty sessions near 6.0 and then a manufactured zero is a "regime break"
    # of many sigma - for an outage.
    snaps = [_snap(f"2026-05-{d:02d}", 6.0 + (d % 3) * 0.1) for d in range(1, 21)]
    out = compute.derive_composite_extras(_dead_live(), snaps, [])
    assert out["velocity"]["flag"] == ""
    assert out["velocity"]["values"] == {"roc_3d": None, "roc_5d": None, "z_20d": None}


def test_zero_confidence_alone_is_no_reading():
    live = _snap("2026-06-01", 4.2)
    live["composite"]["aggregate_confidence"] = 0.0
    out = compute.derive_composite_extras(live, [], [])
    assert (out["size"], out["bias"], out["signal"]) == (None, None, None)


# ── The Day gauge reads TODAY's session, and weights the daily frame (AC-41/42) ─

def _sessions_15m(day_moves, bars_per_day=26, start=500.0):
    """A 15-minute SPY frame of consecutive sessions. ``day_moves`` is each
    session's open-to-close move as a fraction; within a session the price
    walks that move in equal steps. Stamps are naive UTC, as the proxy client
    returns them: 13:30-20:00 UTC is one 08:30-15:00 CT session."""
    rows, price = [], start
    days = pd.bdate_range("2026-06-01", periods=len(day_moves))
    for day, move in zip(days, day_moves):
        step = price * move / bars_per_day
        for i in range(bars_per_day):
            o, c = price + i * step, price + (i + 1) * step
            rows.append({"open": o, "high": max(o, c) + 0.01, "low": min(o, c) - 0.01,
                         "close": c, "volume": 1_000_000,
                         "datetime": day + pd.Timedelta(hours=13, minutes=30 + 15 * i)})
        price += price * move
    return pd.DataFrame(rows)


class _OneBadDaySchwab(_FakeBullSchwab):
    """Nine sessions up 1% each, then TODAY down 3% from its open."""

    def __init__(self, frame):
        self._frame = frame

    def get_intraday_history(self, symbol, minutes=15, days=1):
        if symbol == "SPY":
            return self._frame
        return _bars(120, 100.0, 0.2)


def _session_evidence(out):
    (line,) = [e for e in out["evidence"] if e.startswith("session ")]
    return float(line.split()[1])


def test_session_structure_reads_todays_session_not_the_ten_day_frame():
    """The audit's reproduction: a -3% day after nine up days scored +1.00,
    because the "session" VWAP and opening range were taken over all ten days -
    today's price is far above the first day's opening range and above a
    ten-day VWAP. Today's own session is below both."""
    frame = _sessions_15m([0.01] * 9 + [-0.03])
    out = compute.compute_intraday_trend(_OneBadDaySchwab(frame))
    assert _session_evidence(out) < 0


def test_session_structure_is_handed_one_sessions_bars(monkeypatch):
    seen = {}
    real = compute.session_structure_mod.score_session_structure

    def _spy(rows, *a, **k):
        seen["n"] = len(rows)
        return real(rows, *a, **k)

    monkeypatch.setattr(compute.session_structure_mod, "score_session_structure", _spy)
    compute.compute_intraday_trend(_OneBadDaySchwab(_sessions_15m([0.01] * 10)))
    assert seen["n"] == 26


def test_profile_shape_is_handed_one_sessions_bars(monkeypatch):
    seen = {}
    real = compute.profile_mod.classify_profile_shape

    def _spy(rows, *a, **k):
        seen["n"] = len(rows)
        return real(rows, *a, **k)

    monkeypatch.setattr(compute.profile_mod, "classify_profile_shape", _spy)
    compute.compute_intraday_trend(_OneBadDaySchwab(_sessions_15m([0.01] * 10)))
    assert seen["n"] == 26


def test_a_session_with_fewer_than_six_bars_contributes_nothing(monkeypatch):
    """Five 15-minute bars is 75 minutes: no opening range, no profile. Neither
    scorer may be run on it - and it must not fall back to the ten-day frame."""
    called = []
    monkeypatch.setattr(compute.session_structure_mod, "score_session_structure",
                        lambda rows, *a, **k: called.append(("session", len(rows)))
                        or compute.session_structure_mod.SessionStructure(0.0, 0.0))
    monkeypatch.setattr(compute.profile_mod, "classify_profile_shape",
                        lambda rows, *a, **k: called.append(("profile", len(rows))))
    frame = _sessions_15m([0.01] * 9 + [-0.03])
    frame = frame.iloc[:9 * 26 + 5].reset_index(drop=True)   # today: 5 bars so far
    out = compute.compute_intraday_trend(_OneBadDaySchwab(frame))
    assert called == []
    assert not any(e.startswith("session ") for e in out["evidence"])
    assert not any(e.startswith("profile ") for e in out["evidence"])


def test_the_daily_frame_reaches_ema_alignment_under_a_weighted_key(monkeypatch):
    """The weight table is keyed 'daily' (3.0). The Day gauge passed its daily
    frame as '1day', which the table did not know, so it was weighted 1.0 - the
    same as the 5-minute frame."""
    from shared.analysis_lib import config as lib_config
    seen = {}
    real = compute.technical.calculate_ema_alignment

    def _spy(frames, price):
        seen["keys"] = set(frames)
        return real(frames, price)

    monkeypatch.setattr(compute.technical, "calculate_ema_alignment", _spy)
    compute.compute_intraday_trend(_FakeBullSchwab())
    assert "daily" in seen["keys"]
    assert seen["keys"] <= set(lib_config.TIMEFRAME_WEIGHTS)


def test_the_structural_trend_passes_a_weighted_key_too(monkeypatch):
    from shared.analysis_lib import config as lib_config
    seen = {}
    real = compute.technical.calculate_ema_alignment

    def _spy(frames, price):
        seen["keys"] = set(frames)
        return real(frames, price)

    monkeypatch.setattr(compute.technical, "calculate_ema_alignment", _spy)
    compute._structural_trend(_bars(260, 400.0, 0.6), {"XLK": 1.0}, 1.0)
    assert seen["keys"] <= set(lib_config.TIMEFRAME_WEIGHTS)


# --- AC-50: the Week and Month gauges' price score is a full reading ----------
#
# The structural path has ONE timeframe (daily) and no VWAP. It called the
# intraday scorer with ``n_timeframes=1`` of an assumed three and a literal 0.0
# for VWAP, so by construction the price sub-score carried one-third confidence
# (0.45 x 0.333 = 0.15 in the blend against the sector's 0.20, where the
# intended weights are 0.45 against 0.20) and could never leave 10..90.

def test_structural_price_carries_full_confidence_on_a_full_daily_read():
    out = compute._structural_trend(_bars(260, 400.0, 0.6), {}, 1.0)
    # No sector data, so the blend's confidence is the price term's own:
    # weight 0.45 at confidence 1.0. It was 0.45 x 0.333 = 0.15.
    assert out["confidence"] == 0.45


def test_structural_price_outweighs_the_sector_as_the_weights_say():
    """Price up hard, every sector down: with the intended 0.45 / 0.20 weights
    the blend sits on the price side of 50. At one-third confidence the sector
    term outweighed it."""
    spy = _bars(260, 400.0, 0.6)
    red = {etf: -1.0 for etf in ("XLK", "XLY", "XLF", "XLI", "XLB", "XLE", "XLC",
                                 "XLP", "XLU", "XLV", "XLRE")}
    out = compute._structural_trend(spy, red, 1.0)
    price, sector = out["sub_scores"]["price"], out["sub_scores"]["sector"]
    assert price > 50.0 > sector
    expected = round((0.45 * price + 0.20 * sector) / 0.65, 2)
    assert out["score"] == expected


def test_structural_price_can_reach_the_end_of_the_scale(monkeypatch):
    """Alignment, MACD, RSI and ADX all at their bullish extreme is 100. With
    the invented neutral VWAP it stopped at 90."""
    monkeypatch.setattr(compute.technical, "calculate_ema_alignment",
                        lambda *a, **k: {"alignment_percentage": 100.0})
    monkeypatch.setattr(compute.technical, "macd_histogram_series",
                        lambda *a, **k: pd.Series([1.0]))
    monkeypatch.setattr(compute.technical, "calculate_rsi", lambda *a, **k: 75.0)
    monkeypatch.setattr(compute.technical, "calculate_adx", lambda *a, **k: 45.0)
    out = compute._structural_trend(_bars(260, 400.0, 0.6), {}, 1.0)
    assert out["sub_scores"]["price"] == 100.0


def test_a_missing_structural_indicator_still_costs_its_share(monkeypatch):
    """The NaN guard keeps working on the three-term shape: a missing RSI is
    0.15 of the 0.80 of direction weight this horizon has."""
    monkeypatch.setattr(compute.technical, "calculate_rsi",
                        lambda *a, **k: float("nan"))
    out = compute._structural_trend(_bars(260, 400.0, 0.6), {}, 1.0)
    assert out["confidence"] == round(0.45 * round(0.65 / 0.80, 3), 3)


def test_the_day_gauge_shape_is_untouched():
    """Three timeframes and a live VWAP: the same call as before."""
    for args in ((25.0, 0.4, 0.1, 55.0, 20.0), (-60.0, -0.3, -0.2, 41.0, 33.0)):
        assert (compute._finite_score_price(*args, n_timeframes=3)
                == intraday_trend.score_price(*args, n_timeframes=3))


# --- AC-48: velocity differences like with like --------------------------------
#
# The live composite and the stored history are scored by different methods (the
# history has no put/call reading at all and scores rotation differently).
# Measured on five sessions: the live reading at the close sat 0.60 points on
# average, and up to 1.09, from the history's score for the SAME day. Velocity
# and the regime-break flag differenced one against the other.

def test_live_velocity_is_measured_against_live_closes_not_the_backfill():
    snaps = [_snap(f"2026-05-{d:02d}", 3.0) for d in range(1, 21)]     # backfill: 3.0
    live = _snap("2026-06-01", 6.0)
    closes = [5.8, 5.9, 6.1, 6.0, 5.9, 6.0]                            # live method
    out = compute.derive_composite_extras(live, snaps, [], live_closes=closes)
    vals = out["velocity"]["values"]
    assert vals["roc_3d"] == pytest.approx(6.0 - 6.0)
    assert vals["roc_5d"] == pytest.approx(6.0 - 5.9)
    assert out["velocity"]["flag"] == ""            # against the backfill: a break
    assert out["prev_total"] == 6.0


def test_the_backfill_alone_would_have_called_that_a_regime_break():
    """The control: the same live reading against the 3.0 backfill history."""
    snaps = [_snap(f"2026-05-{d:02d}", 3.0 + (d % 2) * 0.1) for d in range(1, 21)]
    out = compute.derive_composite_extras(_snap("2026-06-01", 6.0), snaps, [])
    assert "REGIME BREAK" in out["velocity"]["flag"]


def test_with_no_live_history_the_velocity_is_absent_not_borrowed():
    snaps = [_snap(f"2026-05-{d:02d}", 3.0) for d in range(1, 21)]
    out = compute.derive_composite_extras(_snap("2026-06-01", 6.0), snaps, [],
                                          live_closes=[])
    assert out["velocity"]["values"] == {"roc_3d": None, "roc_5d": None,
                                         "z_20d": None}
    assert out["velocity"]["flag"] == ""
    assert out["prev_total"] is None


def test_a_stored_day_shown_without_a_live_reading_keeps_its_own_history():
    """No live composite: today is the newest stored day, and stored against
    stored is already like for like."""
    snaps = [_snap(f"2026-05-{d:02d}", 4.0 + d * 0.1) for d in range(1, 11)]
    out = compute.derive_composite_extras(None, snaps, [], live_closes=[9.0, 9.0, 9.0])
    assert out["prev_total"] == pytest.approx(4.9)
    assert out["velocity"]["values"]["roc_3d"] == pytest.approx(5.0 - 4.7)


def test_unusable_live_closes_are_dropped():
    out = compute.derive_composite_extras(
        _snap("2026-06-01", 6.0), [], [],
        live_closes=[5.0, None, float("nan"), 0.0, "x", 5.5, 5.6])
    assert out["prev_total"] == 5.6
    assert out["velocity"]["values"]["roc_3d"] == pytest.approx(6.0 - 5.0)


def test_the_bridge_rolls_its_history_over_live_closes_when_live(monkeypatch):
    seen = {}

    def _fake_build(latest, prior, spy, at, sector=None, trend=None):
        seen["prior"] = list(prior)
        return {}

    import bridge
    monkeypatch.setattr(compute, "build_bridge_payload", _fake_build)
    monkeypatch.setattr(bridge, "write_bridge", lambda payload: None)
    snaps = [_snap(f"2026-05-{d:02d}", 3.0) for d in range(1, 6)]
    compute.build_and_write_bridge(snaps, [], _snap("2026-06-01", 6.0), None,
                                   live_closes=[5.8, 5.9])
    assert seen["prior"] == [5.8, 5.9]
    compute.build_and_write_bridge(snaps, [], None, None, live_closes=[5.8, 5.9])
    assert seen["prior"] == [3.0] * 5



# ── Breadth's new highs / lows (2026-11-27) ──────────────────────────────────
# Schwab has no $NYHGH / $NYLOW / $SPXA50R; the counts are handed in from the
# market service's view by the handler.
_DEAD_SYMBOLS = {"$NYHGH", "$NYHGH.X", "$NEWH", "$NYLOW", "$NYLOW.X", "$NEWL",
                 "$SPXA50R", "$NYA50R", "$MMFI"}


class _AskedBullSchwab(_FakeBullSchwab):
    def __init__(self):
        self.asked = set()

    def get_quotes(self, symbols):
        self.asked.update(symbols)
        return super().get_quotes(symbols)


def test_the_trend_asks_schwab_for_no_breadth_symbol_it_does_not_carry():
    sch = _AskedBullSchwab()
    compute.compute_intraday_trend(sch)
    assert "$ADVN" in sch.asked
    assert not sch.asked & _DEAD_SYMBOLS


def test_the_trend_scores_new_highs_and_lows_handed_in():
    without = compute.compute_intraday_trend(_FakeBullSchwab())
    with_hl = compute.compute_intraday_trend(_FakeBullSchwab(), highs_lows=(300.0, 40.0))
    assert without["sub_confidence"]["breadth"] == pytest.approx(0.4)    # net A/D alone
    assert with_hl["sub_confidence"]["breadth"] == pytest.approx(0.6)
    # net A/D (2400-600)/3000 = 0.6 -> 80; with (300-40)/340 at weight 0.2 -> 82.75
    assert without["sub_scores"]["breadth"] == pytest.approx(80.0)
    assert with_hl["sub_scores"]["breadth"] == pytest.approx(82.75)


def test_load_live_hands_the_counts_to_the_composite(monkeypatch):
    seen = {}

    def _live(schwab, sd, **kw):
        seen.update(kw)
        return {"ok": True}

    monkeypatch.setattr(compute, "compute_live", _live)
    assert compute.load_live(highs_lows=(90.0, 10.0)) == {"ok": True}
    assert seen["highs_lows"] == (90.0, 10.0)
    compute.load_live()
    assert seen["highs_lows"] is None
