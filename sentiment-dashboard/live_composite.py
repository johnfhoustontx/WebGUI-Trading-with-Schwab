"""Live intraday sentiment composite + bridge payload.

Shared by the GEX collector (headless 5-min publish) and the webgui Sentiment
page. Reuses the pure scoring modules with CURRENT quotes (the live analog of
history_backfill._score_one_day). No tk imports.
"""
from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import composite_config
from shared.numeric import parsed_finite as _parsed_finite
from scoring import WEIGHTS
from scoring import composite as scoring_composite
from scoring import vix as _vix
from scoring import put_call as _pc
from scoring import breadth as _breadth
from scoring import rotation as _rotation
from scoring import sector_perf as _sector

logger = logging.getLogger(__name__)


def _pmap(fn, items, workers=6):
    # Concurrent, order-preserving map for the I/O-bound per-sector proxy fan-out
    # (the proxy rate-limiter only spaces calls, so concurrency overlaps them).
    items = list(items)
    if not items:
        return []
    with ThreadPoolExecutor(max_workers=min(workers, len(items))) as ex:
        return list(ex.map(fn, items))


# Component display order + back-compat: which keys go in the bridge.
_BRIDGE_COMPONENTS = ("vix_complex", "put_call", "breadth", "rotation", "sector_perf")

_VIX_SYMS = ["$VIX1D", "$VIX9D"]
# ⚠ Schwab carries the advance / decline counters and nothing else breadth
# wants. Measured 2026-11-27: /quotes answers invalidSymbols and /pricehistory
# empty for $NYHGH, $NYLOW and $SPXA50R and every alternate spelling
# ($NYHGH.X, $NEWH, $NYLOW.X, $NEWL, $NYA50R, $MMFI). They were asked for on
# every refresh since June and never answered, so new highs / lows read 0 and %
# above the 50-day average was always absent. New highs / lows are now handed in
# (``compute_live(highs_lows=...)``) from the market service's view; % above the
# 50-day average has no source and stays absent.
_BREADTH = {"advn": ["$ADVN"], "decn": ["$DECN"]}


def _safe_float(v, default=0.0):
    """``v`` as a float, or ``default`` when it is no reading: NaN, the
    infinities and a bool take the default as a missing value does. A ``True``
    total was bridged to regime_filter as strong_bearish (2026-11-28)."""
    out = _parsed_finite(v)
    return default if out is None else out


def cap_weighted_pcr(pcr, weights):
    """Cap-weighted RAW cross-sector Put/Call ratio (NOT the 1-10 put_call score).

    Only sectors that have BOTH a pcr and a non-zero cap weight contribute.
    Higher = more puts = more downside hedging. Returns None when no usable
    sector is present.
    """
    pw = [(pcr[e], weights.get(e, 0.0)) for e in pcr if weights.get(e)]
    if not pw:
        return None
    return sum(r * w for r, w in pw) / sum(w for _, w in pw)


def composite_reading(composite):
    """The composite total when one was actually READ, else None.

    ``composite`` is a snapshot's ``composite`` block. Absent means any of:
    no block, a total that is missing / unparseable / non-finite, a total at or
    below zero (the components score 1-10, so no scorer can produce it - it is
    what ``scoring.composite.blend`` returns with nothing to weigh), or an
    aggregate confidence of zero. A snapshot that carries no confidence field
    at all (the backfill's) is trusted on its total.

    This is the ONE test for "is there a composite", and every consumer of the
    band and the regime word goes through it: ``signal_band`` and the bridge's
    regime ladder are both TOTAL over the reals, so without it a dead data feed
    falls out of their last branch as "Strong Bear / Short / 0.70x" and
    ``strong_bearish`` - a failure that reads as the most confident bearish
    call in the vocabulary (audit AC-40).
    """
    comp = composite if isinstance(composite, dict) else {}
    # A bool is no total: ``float(True)`` is 1.0, which read as Strong Bear.
    total = _parsed_finite(comp.get("total_score"))
    if total is None or total <= 0:
        return None
    conf = comp.get("aggregate_confidence")
    if conf is not None:
        try:
            conf = float(conf)
        except (TypeError, ValueError):
            conf = None
        if conf is not None and not conf > 0:      # zero, negative or NaN
            return None
    return total


_NO_VELOCITY = {"roc_3d": None, "roc_5d": None, "z_20d": None, "regime_break": False}


def bias_band(total):
    """(size_modifier, bias) - the Bias word every screen shows, and the
    position size that goes with it.

    Five words since 2026-11-30 (Bullish / Leans Bullish / Neutral / Leans
    Bearish / Bearish), one per band. Before that the screens showed
    ``signal_band``'s two vocabularies side by side, Bias (Long / Neutral /
    Cautious / Short) and Signal (Strong Bull ... Strong Bear): the same five
    bands said twice. The cut-offs and sizes are ``signal_band``'s
    (tests/test_bias_band.py holds the two together), and the hover sentences
    in webgui/pages/sentiment.py restate them
    (shared/tests/test_cross_tier_mirrors.py)."""
    if total >= 9:
        return "1.25x", "Bullish"
    if total >= 7:
        return "1.10x", "Leans Bullish"
    if total >= 5:
        return "1.00x", "Neutral"
    if total >= 3:
        return "0.85x", "Leans Bearish"
    return "0.70x", "Bearish"


def signal_band(total):
    """(size_modifier, bias, signal) — mirrors source _update_position_modifier.

    The BRIDGE's vocabulary and nothing else since 2026-11-30:
    ``regime_filter`` reads the bridge's ``bias`` as a vote ("long" / "short"),
    and bridge fields are never renamed. The screens show ``bias_band``."""
    if total >= 9:
        return "1.25x", "Long", "Strong Bull"
    if total >= 7:
        return "1.10x", "Long", "Bullish"
    if total >= 5:
        return "1.00x", "Neutral", "Neutral"
    if total >= 3:
        return "0.85x", "Cautious", "Bearish"
    return "0.70x", "Short", "Strong Bear"


def build_bridge_payload(snapshot, history_scores, spy_closes, generated_at,
                         sector=None, trend=None):
    """Faithful bridge dict (mirrors source _build_bridge_payload), built from a
    live (or backfill) snapshot. `history_scores` = prior composite totals (for
    rolling avgs + velocity). `trend` = optional dict
    {state,label,description,raw_state,spy_close,sma_50,sma_200,sma_200_slope_pct,
    drawdown_pct,confidence}. `sector` = optional dict with quotes/dual for
    sector_breakdown + rotation_detail."""
    comp = snapshot.get("composite") or {}
    total = _safe_float(comp.get("total_score"))
    cs = snapshot.get("component_scores") or {}
    cc = snapshot.get("component_confidence") or {}
    scores = [s for s in (list(history_scores) + [total]) if s and s > 0]
    a5 = sum(scores[-5:]) / max(1, len(scores[-5:])) if scores else 0
    a20 = sum(scores[-20:]) / max(1, len(scores[-20:])) if scores else 0
    # ⚠ No reading is "unknown", never the bottom rung. The scanner's regime
    # filter reads ``composite_score`` and ``bias`` as a sentiment VOTE; None and
    # "unknown" cast none, where 0.0 and "short" cast a bear vote that can block
    # put credit spreads. Velocity is withheld for the same reason: a manufactured
    # zero against a real history reads as a regime break of several sigma.
    reading = composite_reading(comp)
    if reading is None:
        regime, bias, modifier, signal = "unknown", "unknown", None, None
        vel = dict(_NO_VELOCITY)
    else:
        regime = ("strong_bullish" if total >= 8 else "bullish" if total >= 6.5
                  else "neutral" if total >= 5 else "bearish" if total >= 3.5
                  else "strong_bearish")
        modifier, bias, signal = signal_band(total)
        vel = scoring_composite.velocity(list(history_scores), total)
    momentum = ("rising" if a5 > a20 + 0.3 else "falling" if a5 < a20 - 0.3 else "stable")
    div = scoring_composite.divergence([
        (k, _safe_float(cs.get(k))) for k in _BRIDGE_COMPONENTS
        if _safe_float(cs.get(k)) > 0 and _safe_float(cc.get(k)) > 0])
    vix_c = _safe_float(cs.get("vix_complex"))
    sec_s = _safe_float(cs.get("sector_perf"))
    payload = {
        "source": "WebGUI-Sentiment",
        "generated_at": generated_at,
        "date": snapshot.get("date"),
        "composite_score": (None if reading is None else round(total, 2)),
        "regime": regime,
        "bias": bias.lower(),
        "position_size_modifier": modifier,
        "contrarian_signal": signal,
        "momentum": momentum,
        "rolling_averages": {"5d": round(a5, 2), "20d": round(a20, 2)},
        "component_scores": {
            "vix_complex": vix_c, "vix": vix_c, "vix_term": vix_c,
            "vix1d": _safe_float(cs.get("vix1d")), "term_slope": _safe_float(cs.get("term_slope")),
            "put_call": _safe_float(cs.get("put_call")),
            "breadth": _safe_float(cs.get("breadth")),
            "flow": 0.0,
            "rotation": _safe_float(cs.get("rotation")),
            "sector": sec_s, "sector_perf": sec_s,
            "credit_pulse": _safe_float(cs.get("credit_pulse")),
        },
        "component_confidence": {k: round(_safe_float(v), 3) for k, v in cc.items()},
        "aggregate_confidence": round(
            sum(WEIGHTS[k] * _safe_float(cc.get(k)) for k in WEIGHTS), 3),
        "weights": dict(WEIGHTS),
        "velocity": {
            "roc_3d": (round(vel["roc_3d"], 2) if vel.get("roc_3d") is not None else None),
            "roc_5d": (round(vel["roc_5d"], 2) if vel.get("roc_5d") is not None else None),
            "z_20d": (round(vel["z_20d"], 2) if vel.get("z_20d") is not None else None),
            "regime_break": bool(vel.get("regime_break")),
        },
        "divergence_flag": div or None,
    }
    if trend:
        payload["trend_regime"] = {
            "state": trend.get("state"), "label": trend.get("label"),
            "description": trend.get("description"), "raw_state": trend.get("raw_state"),
            "spy_close": trend.get("spy_close"), "sma_50": trend.get("sma_50"),
            "sma_200": trend.get("sma_200"), "sma_200_slope_pct": trend.get("sma_200_slope_pct"),
            "drawdown_pct": trend.get("drawdown_pct"), "confidence": trend.get("confidence"),
            "trend_score": trend.get("trend_score"),
            "sub_scores": trend.get("sub_scores"),
        }
    if sector:
        bd = []
        for r in sector.get("sector_data", []):
            if r.get("kind") != "sector" or not r.get("etf"):
                continue
            pct = ((sector.get("quotes") or {}).get(r["etf"]) or {}).get("change_pct")
            if pct is not None:
                bd.append({"sector": r.get("sector"), "etf": r["etf"], "day_pct": round(float(pct), 4)})
        if bd:
            payload["sector_breakdown"] = bd
        dual = sector.get("dual") or {}
        if dual:
            payload["rotation_detail"] = {
                "method": "dual_momentum_v1",
                "crash_active": bool(dual.get("crash_active", False)),
                "cyc_avg_rank": dual.get("cyc_avg_rank"), "def_avg_rank": dual.get("def_avg_rank"),
                "rank_spread": dual.get("rank_spread"), "top_etf": dual.get("top_etf"),
                "ranks": dual.get("ranks", {}), "returns_63d": dual.get("returns", {}),
            }
    return payload


def _breadth_ratio(advn, decn):
    """Advance/decline ratio, or None when there is no reading.

    ⚠ ABSENT and ZERO are different facts here, and conflating them fabricated
    the most bullish possible breadth: the old
    ``(advn / decn) if (advn and decn) else (inf if advn else None)`` handed
    ``inf`` to ``breadth.score`` — which maps inf to score 10 — whenever $DECN
    was simply MISSING from the batched quote (a per-symbol failure the batch
    can produce), indistinguishable from a genuine no-decliners tape. ``inf`` is
    now reserved for ``decn == 0`` with advancers present; a missing symbol on
    either side reads None. ``advn == 0`` with decliners is a real, extreme
    bearish tape (ratio 0.0), not an absence (fixed 2026-08-20).
    """
    if advn is None or decn is None:
        return None
    if decn == 0:
        return float("inf") if advn > 0 else None
    return advn / decn


def _live_counts(advn, decn, min_issues):
    """``(advn, decn)``, or ``(None, None)`` when the counters are not running.

    Before the open Schwab reads $ADVN 4 and $DECN 0 (measured 2026-10-29,
    05:50 CT). ``_breadth_ratio`` rightly maps "no decliners" to infinity, so
    those two numbers scored as the most bullish breadth possible. A live NYSE
    session counts about 3,000 issues; fewer than ``min_issues`` between the two
    is no reading.
    """
    present = [v for v in (advn, decn) if v is not None]
    if present and sum(present) < min_issues:
        return None, None
    return advn, decn


def _paired_with(qd, ref, max_skew_min):
    """``qd``'s last, or None when it printed too long before ``ref`` did.

    $VIX1D and $VIX9D are ratios against $VIX, and outside regular hours $VIX
    keeps printing while they stop at 15:15 CT: this morning's VIX over
    yesterday's VIX1D scored 10, "calm". A quote with no trade time on either
    side is not refused (absence skips the check).
    """
    t = qd.get("trade_time") if isinstance(qd, dict) else None
    t_ref = ref.get("trade_time") if isinstance(ref, dict) else None
    if (isinstance(t, (int, float)) and isinstance(t_ref, (int, float))
            and t_ref - t > max_skew_min * 60_000):
        return None
    return _last(qd)


def _last(qd):
    if not isinstance(qd, dict):
        return None
    for k in ("last", "lastPrice", "mark"):
        if qd.get(k) is not None:
            return _safe_float(qd.get(k))
    return None


def first_reading(quotes, group):
    """The first usable last price among ``_BREADTH[group]``'s symbols in
    ``quotes`` (a get_quotes mapping), or None. The live composite and the
    service's intraday trend read A/D through this one function."""
    for sym in _BREADTH[group]:
        v = _last(quotes.get(sym))
        if v is not None:
            return v
    return None


# Sector P/C TTL cache (see compute_live's P/C block for the why).
PCR_TTL_SEC = 900  # 15 min — the P/C is a slow-moving cumulative volume ratio
_PCR_CACHE = {"ts": 0.0, "pcr": None}


# Daily history, kept for the local day (audit API-01, 2026-12-05). A daily
# series with no endDate ends at the PREVIOUS session's close (root CLAUDE.md),
# so it cannot change during the day; refetching $VIX and the 11 sector ETFs
# every 120 s refresh was 2,748 requests a day. A failed fetch (None) is not
# kept, so the next refresh tries again.
_DAILY_MEMO = {}


def _daily_history(schwab, symbol, months):
    from datetime import date
    today = date.today().isoformat()
    key = (symbol, months)
    hit = _DAILY_MEMO.get(key)
    if hit is not None and hit[0] == today:
        return hit[1]
    df = schwab.get_daily_history(symbol, months=months)
    if df is not None:
        _DAILY_MEMO[key] = (today, df)
    return df


def reset_daily_memo():
    """Drop the kept daily history so the next compute_live refetches (test helper)."""
    _DAILY_MEMO.clear()


def reset_pcr_cache():
    """Drop the cached sector P/C so the next compute_live refetches (test helper)."""
    _PCR_CACHE.update(ts=0.0, pcr=None)


from scoring.put_call import pcr_from_chain as _pcr_from_chain  # noqa: E402

def compute_live(schwab, sector_data, prior_vix1d=0.0, prior_sector_trends=None,
                 highs_lows=None):
    """Compute the live intraday composite snapshot (backfill-snapshot shaped).

    ``highs_lows`` is today's ``(new_highs, new_lows)``, or None for no reading:
    the caller reads them (``services/sentiment_svc/new_highs_input.py``), since
    Schwab has none."""
    sectors = [r["etf"] for r in sector_data if r.get("kind") == "sector" and r.get("etf")]
    sp_weights = {r["etf"]: r.get("sp_weight", 0.0)
                  for r in sector_data if r.get("kind") == "sector" and r.get("etf")}

    # --- quotes: ONE batch (audit API-02, 2026-12-05) ---
    # Was six calls a refresh ($VIX alone, $VIX1D + $VIX9D, breadth, sectors,
    # $IRX): 1,374 requests a day where 229 do. Each reader below takes its
    # symbols out of the one mapping, so a symbol Schwab refuses is absent to
    # its own reader only.
    syms = ["$VIX", *_VIX_SYMS, *(s for v in _BREADTH.values() for s in v),
            *sectors, "$IRX"]
    try:
        allq = schwab.get_quotes(list(dict.fromkeys(syms))) or {}
    except Exception:
        allq = {}
    vix_q = {"$VIX": allq.get("$VIX") or {}}
    vq = bq = sector_q = allq
    irx = _last(allq.get("$IRX"))

    vix = _last(vix_q.get("$VIX")) or 0.0
    # VIX 10d MA
    vix_ma = 0.0
    try:
        df = _daily_history(schwab, "$VIX", 1)
        if df is not None:
            cl = [float(c) for c in df["close"].tolist()][-10:]
            vix_ma = sum(cl) / len(cl) if cl else 0.0
    except Exception:
        pass
    skew = composite_config.vix_max_skew_min()
    v1d = _paired_with(vq.get("$VIX1D"), vix_q.get("$VIX"), skew) or 0.0
    v9d = _paired_with(vq.get("$VIX9D"), vix_q.get("$VIX"), skew) or 0.0
    term = _vix.score_term(vix, vix_ma)
    v1d_r = _vix.score_vix1d(v1d, vix, _safe_float(prior_vix1d))
    slope = _vix.score_term_slope(v9d, vix)
    vix_complex = _vix.score_complex(term, v1d_r, slope)

    # --- breadth ---
    advn, decn = _live_counts(first_reading(bq, "advn"), first_reading(bq, "decn"),
                              composite_config.min_breadth_issues())
    highs, lows = highs_lows if highs_lows else (None, None)
    ratio = _breadth_ratio(advn, decn)
    net = ((advn or 0) - (decn or 0)) if (advn is not None or decn is not None) else None
    br = _breadth.score(pct_above_50="", nyse_ad="Neutral", new_highs=highs,
                        new_lows=lows, breadth_ratio=ratio, breadth_numeric=net)

    # --- sector quotes -> last_quotes (day%) ---
    last_quotes = {}
    for etf in sectors:
        pct = (sector_q.get(etf) or {}).get("change_pct")
        if pct is not None:
            last_quotes[etf] = {"change_pct": pct}

    # --- per-sector P/C from /chains -> put_call (fetched concurrently) ---
    # TTL-cached: the composite refreshes every 120 s but the cap-weighted P/C is
    # a slow-moving cumulative VOLUME ratio — refetching 11 NTM chains per refresh
    # was ~3,300 Schwab calls/day for a value that barely moves in 15 minutes.
    # An empty result (off-hours: no volume) is NOT cached, so the first refresh
    # after the open picks up real volume immediately.
    from datetime import date, timedelta
    now_mono = time.monotonic()
    if (_PCR_CACHE["pcr"] is not None
            and now_mono - _PCR_CACHE["ts"] < PCR_TTL_SEC):
        pcr = dict(_PCR_CACHE["pcr"])
    else:
        today_iso = date.today().isoformat()
        to_iso = (date.today() + timedelta(days=30)).isoformat()

        def _chain(etf):
            try:
                chain = schwab._request("/chains", params={
                    "symbol": etf, "contractType": "ALL", "range": "NTM",
                    "strikeCount": 50, "fromDate": today_iso, "toDate": to_iso})
            except Exception:
                chain = None
            return etf, _pcr_from_chain(chain)

        pcr = {etf: v for etf, v in _pmap(_chain, sectors) if v is not None}
        if pcr:  # cache only a usable (non-empty) result
            _PCR_CACHE["pcr"] = dict(pcr)
            _PCR_CACHE["ts"] = now_mono
    pc_res = _pc.score_sector_weighted(pcr, sp_weights)
    # Additive: RAW cap-weighted cross-sector Put/Call ratio (options-flow
    # direction). Higher = more downside hedging. None when no usable sector.
    sector_pcr = cap_weighted_pcr(pcr, sp_weights)

    # --- sector close history -> dual momentum (rotation) + sector_perf ---
    def _hist(etf):
        try:
            return etf, _daily_history(schwab, etf, 12)
        except Exception:
            return etf, None

    closes = {}
    for etf, df in _pmap(_hist, sectors):
        if df is not None:
            cl = [float(c) for c in df["close"].tolist()]
            if len(cl) >= 64:
                closes[etf] = cl
    dual = _rotation.compute_dual_momentum(
        closes, sp_weights, (irx / 10.0) if irx else None, lookback_days=63)
    rot_score = float(dual.get("score", 0) or 0)
    rot_conf = float(dual.get("confidence", 0.0) or 0.0)
    sec_score = _sector.sectors_score(sector_data, last_quotes)
    n_sec = sum(1 for e in sectors if e in last_quotes)
    sec_conf = (n_sec / 11.0) ** 0.5 if n_sec else 0.0
    if sec_score is None:
        # No sector data: the component is absent (0 on this scale) and carries
        # no weight. A real crash day is 1.0, never this.
        sec_score, sec_conf = 0.0, 0.0

    scores = {"vix_complex": float(vix_complex.score), "put_call": float(pc_res.score),
              "breadth": float(br.score), "rotation": rot_score, "sector_perf": float(sec_score)}
    confs = {"vix_complex": float(vix_complex.confidence), "put_call": float(pc_res.confidence),
             "breadth": float(br.confidence), "rotation": rot_conf, "sector_perf": sec_conf}
    composite, agg = scoring_composite.blend(scores, confs, WEIGHTS)
    # No band without a reading: with every fetch failed the blend is 0.0 at
    # zero confidence, and ``signal_band(0.0)`` is "0.70x / Short".
    # No number either (audit AC-60). The total is published as None rather
    # than "0.00": every screen that formats it would otherwise draw a real
    # reading at the bottom of the scale for what is an outage.
    if composite_reading({"total_score": composite, "aggregate_confidence": agg}) is None:
        modifier, bias, total_text = None, None, None
    else:
        modifier, bias = bias_band(composite)
        total_text = f"{composite:.2f}"
    return {
        "date": date.today().isoformat(),
        "source": "live",
        "composite": {"total_score": total_text, "bias": bias,
                      "size_modifier": modifier, "aggregate_confidence": round(agg, 3)},
        "component_scores": {**scores, "credit_pulse": 0.0},
        "component_confidence": {**{k: round(v, 3) for k, v in confs.items()}, "credit_pulse": 0.0},
        "volatility": {"interpretation":
                       f"T{int(term.score)}-1D{int(v1d_r.score)}-S{int(slope.score)}"},
        "options": {"pc_equity": "", "interpretation": pc_res.interp},
        "sector_pcr": sector_pcr,
        "breadth": {"interpretation": br.interp},
        "rotation": {"interpretation": dual.get("interp", "")},
        "_sector_runtime": {"sector_data": sector_data, "quotes": last_quotes, "dual": dual, "closes": closes},
        "_vix1d": v1d,
    }


def _resolve_proxy_client():
    import sys, pathlib
    root = pathlib.Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    from repo_paths import SCHWAB_PROXY, PROXY_URL
    if str(SCHWAB_PROXY) not in sys.path:
        sys.path.insert(0, str(SCHWAB_PROXY))
    from proxy_client import SchwabProxyClient
    return SchwabProxyClient(PROXY_URL)


def publish_bridge(schwab=None):
    """Compute the live composite and write shared/sentiment_bridge.json.
    Self-contained + defensive; returns the payload or None on failure."""
    try:
        import sectors_ref
        from scoring import trend_regime as _tr
        import bridge
        if schwab is None:
            schwab = _resolve_proxy_client()
        sd = sectors_ref.load_sectors_data()
        snap = compute_live(schwab, sd)
        sector_rt = snap.pop("_sector_runtime", None)
        # trend regime from SPY 12mo
        spy_closes = []
        try:
            df = schwab.get_daily_history("SPY", months=12)
            spy_closes = [float(c) for c in df["close"].tolist()] if df is not None else []
        except Exception:
            pass
        trend = None
        if spy_closes:
            r = _tr.classify(spy_closes)
            trend = {"state": r.state, "label": r.label, "description": r.description,
                     "raw_state": r.state, "spy_close": round(r.spy_close, 4),
                     "sma_50": round(r.sma_50, 4), "sma_200": round(r.sma_200, 4),
                     "sma_200_slope_pct": round(r.sma_200_slope_pct, 4),
                     "drawdown_pct": round(r.drawdown_pct, 4), "confidence": round(r.confidence, 3)}
        gen = datetime.now(timezone.utc).isoformat()
        payload = build_bridge_payload(snap, history_scores=[], spy_closes=spy_closes,
                                       generated_at=gen, sector=sector_rt, trend=trend)
        bridge.write_bridge(payload)
        logger.info("sentiment bridge published: score=%s regime=%s",
                    payload.get("composite_score"), payload.get("regime"))
        return payload
    except Exception:
        logger.exception("publish_bridge failed")
        return None
