"""The Desk's strip and ``shared.console_read.desk_strip`` say the same thing.

The market reports quote ``desk_strip`` (their collector calls it on the box);
the Desk draws its gauges through ``pages.sentiment``'s arcs, its own pill
words and ``regime_display``. If the two ever part, a report names a reading
the Desk is not showing, which is the bug fixed on 2026-12-03. This runs one
battery of payloads through both and compares every word and needle.
"""
import math

import pytest

from pages import desk as d
from shared import desk_gauges as DG
from pages import regime_strip as RS
from pages import sentiment as S
from shared import console_read as cr

NAN, INF = float("nan"), float("inf")


def _trend(score, smoothed=None, state="bullish", confidence=0.6):
    t = {"score": score, "state": state, "confidence": confidence}
    if smoothed is not None:
        t["smoothed_score"] = smoothed
    return t


def _snaps(*totals):
    return [{"date": f"2026-11-{i + 1:02d}",
             "composite": {"total_score": t, "bias": "Neutral"}}
            for i, t in enumerate(totals)]


CASES = [
    # (live composite, snaps, derived, regime)
    ({"composite": {"total_score": 4.27, "bias": "Leans Bearish"}},
     _snaps(5, 6, 4, 5, 6, 3),
     {"trend": _trend(60.25, 61.0), "trend_7d": _trend(55.0, state="neutral"),
      "trend_30d_ago": _trend(40.0, state="bear_rally"), "momentum": "Rising"},
     {"label": "Firming", "committed_label": "trending"}),
    ({"composite": {"total_score": 9.6, "bias": "Bullish"}}, _snaps(8, 9),
     {"trend": _trend(95.0, state="bullish"), "momentum": "Rising Fast"},
     {"label": "Rallying", "committed_label": "trending"}),
    ({"composite": {"total_score": 0.0, "bias": "Bearish"}}, [],
     {"trend": _trend(5.0, state="bearish"), "momentum": "Falling Fast"},
     {"committed_label": "crisis"}),
    (None, _snaps(6.2, 7.5),
     {"trend": _trend(50.0, confidence=0.0), "momentum": "Flat"},
     {"label": "Unclear"}),
    ({"composite": {"total_score": NAN, "bias": "Neutral"}}, _snaps(0, INF, 5),
     {"trend": _trend("n/a", state="lack_of_bearishness")},
     {"label": "Whipsaw", "committed_label": "choppy", "unclear": True}),
    ({"composite": {"total_score": "3.0", "bias": "Leans Bearish"}}, _snaps(3),
     {"trend": _trend(20.0, state="lack_of_bullishness"), "momentum": "Falling"},
     {"committed_label": "mean_reversion"}),
]


def _close(a, b):
    if a is None or b is None:
        return a is b
    return math.isclose(a, b, abs_tol=1e-9)


@pytest.mark.parametrize("live, snaps, derived, regime", CASES)
def test_every_word_and_needle_matches(live, snaps, derived, regime):
    strip = cr.desk_strip({"live": live, "derived": derived},
                          {"snaps": snaps}, regime)

    # Sentiment: the needle (Day) and the W / M markers, and the pill word.
    arcs = S.sentiment_arcs(live, snaps)
    s = strip["sentiment"]
    for arc, mine in zip(arcs, (s["score"], s["week"], s["month"])):
        assert _close(None if arc["value"] is None else arc["value"] / 10, mine)
    pill = d.sentiment_pill_text(live, snaps)
    if s["word"]:
        assert pill.startswith(s["word"].upper())
    else:
        assert pill == ""
    gauge = DG.sentiment_gauge(arcs, pill)
    assert cr.segment_word(gauge["needle"], cr.BIAS_WORDS) == s["band"]

    # Trend: the needle and markers, the band it sits in, and the flight word.
    t = strip["trend"]
    tarcs = S.trend_arcs(derived)
    for arc, mine in zip(tarcs, (t["score"], t["week"], t["month"])):
        assert _close(arc["value"], mine)
    tg = DG.trend_gauge(tarcs, d.trend_pill_text(derived))
    assert cr.segment_word(tg["needle"], cr.TREND_GAUGE_WORDS) == t["word"]
    assert d.trend_pill_text(derived) == (t["state_word"] or "").upper()

    # Momentum: the gauge's word.
    m = DG.momentum_gauge(derived)
    assert (m["tip"].split(".")[0] if derived.get("momentum") else None) == \
        strip["momentum"]["word"]

    # Regime: the lit slab and the word in its hover.
    shown = d.regime_display(regime)
    assert shown["word"] == strip["regime"]["name"]
    assert RS.regime_strip(shown)["lit"] == strip["regime"]["lit_key"]


def test_the_battery_reaches_every_band():
    """A parity test over a narrow battery proves little: make sure the cases
    land in both ends of both gauges."""
    bands, trends = set(), set()
    for live, snaps, derived, regime in CASES:
        strip = cr.desk_strip({"live": live, "derived": derived},
                              {"snaps": snaps}, regime)
        bands.add(strip["sentiment"]["band"])
        trends.add(strip["trend"]["word"])
    assert {"Bearish", "Bullish", "Leans Bearish", None} <= bands
    assert {"Strong Down", "Strong Up", "Up", None} <= trends
