"""shared/console_read.desk_strip: the Desk's strip as words, for the reports.

The market reports are written by a model from a snapshot their collector
takes. On 2026-12-03 the midday report printed the 0-10 composite as "4.27 of
100", gave the trend score with no word, and never named Momentum, while the
Desk showed Leans Bearish, Up and a Momentum word. The collector now quotes
``desk_strip``; these tests pin what it says. The parity with the Desk's own
gauges is pinned on the page side, in webgui/tests/test_desk_strip_parity.py.
"""
import json
import math

import pytest

from shared import console_read as cr

NAN, INF = float("nan"), float("inf")


def _composite(total=4.27, bias="Leans Bearish", trend=None, trend_7d=None,
               trend_30d=None, momentum="Rising", roc=0.41):
    derived = {"momentum": momentum,
               "velocity": {"values": {"roc_3d": roc}}}
    if trend is not None:
        derived["trend"] = trend
    if trend_7d is not None:
        derived["trend_7d"] = trend_7d
    if trend_30d is not None:
        derived["trend_30d_ago"] = trend_30d
    return {"live": {"composite": {"total_score": total, "bias": bias}},
            "derived": derived}


def _snaps(*totals):
    return {"snaps": [{"date": f"2026-11-{i + 1:02d}",
                       "composite": {"total_score": t, "bias": "Neutral"}}
                      for i, t in enumerate(totals)]}


def test_the_midday_case_reads_as_the_desk_drew_it():
    """The 2026-12-03 midday numbers: 4.27 is Leans Bearish ON A 0-10 SCALE,
    and a trend whose needle reads 61 is in the Up band."""
    out = cr.desk_strip(
        _composite(trend={"score": 60.25, "smoothed_score": 61.0,
                          "state": "bullish", "confidence": 0.7}),
        _snaps(5, 6, 4, 5, 6, 3),
        {"label": "Firming", "committed_label": "trending"})
    assert out["sentiment"] == {
        "word": "Leans Bearish", "score": 4.27, "scale": "0-10",
        "band": "Leans Bearish", "week": 4.8, "month": 4.83}
    assert out["trend"]["score"] == 61.0      # the needle's smoothed score
    assert out["trend"]["scale"] == "0-100"
    assert out["trend"]["word"] == "Up"
    assert out["trend"]["state_word"] == "Climbing"
    assert out["momentum"] == {"word": "Rising", "change_3_sessions": 0.41}
    assert out["regime"] == {"lit": "Trending", "lit_key": "trending",
                             "name": "Firming"}


def test_the_raw_score_is_read_only_when_there_is_no_smoothed_one():
    out = cr.desk_strip(_composite(trend={"score": 38.0, "confidence": 0.5}),
                        {}, {})
    assert out["trend"]["score"] == 38.0
    assert out["trend"]["word"] == "Down"


def test_a_zero_confidence_trend_is_no_reading_not_a_neutral_50():
    """The service's failure path publishes score 50 at confidence 0."""
    out = cr.desk_strip(_composite(trend={"score": 50.0, "confidence": 0.0,
                                          "state": "neutral"}), {}, {})
    assert out["trend"]["score"] is None
    assert out["trend"]["word"] is None


@pytest.mark.parametrize("bad", [None, NAN, INF, "n/a", True])
def test_a_composite_with_no_reading_has_no_score_and_no_band(bad):
    out = cr.desk_strip(_composite(total=bad), {}, {})
    assert out["sentiment"]["score"] is None
    assert out["sentiment"]["band"] is None


def test_a_zero_composite_is_a_real_bearish_reading():
    out = cr.desk_strip(_composite(total=0.0, bias="Bearish"), {}, {})
    assert out["sentiment"]["score"] == 0.0
    assert out["sentiment"]["band"] == "Bearish"


def test_with_no_live_composite_the_newest_session_is_named():
    comp = _composite()
    comp["live"] = None
    out = cr.desk_strip(comp, _snaps(6.2, 7.5), {})
    assert out["sentiment"]["score"] == 7.5
    assert out["sentiment"]["band"] == "Leans Bullish"


def test_unscored_sessions_stay_out_of_the_week_and_month():
    out = cr.desk_strip(_composite(), _snaps(0, NAN, 6.0, 4.0), {})
    assert out["sentiment"]["week"] == 5.0
    assert out["sentiment"]["month"] == 5.0


def test_the_week_is_the_last_five_scored_sessions():
    out = cr.desk_strip(_composite(), _snaps(1, 9, 9, 9, 9, 9), {})
    assert out["sentiment"]["week"] == 9.0
    assert out["sentiment"]["month"] == round(46 / 6, 2)


def test_a_regime_with_no_rendered_label_uses_the_committed_word():
    out = cr.desk_strip(_composite(), {}, {"committed_label": "choppy"})
    assert out["regime"] == {"lit": "Whipsaw", "lit_key": "choppy",
                             "name": "Whipsaw"}


def test_an_uncommitted_regime_lights_nothing():
    out = cr.desk_strip(_composite(), {}, {"label": "Unclear"})
    assert out["regime"]["lit"] is None
    assert out["regime"]["name"] == "Unclear"


@pytest.mark.parametrize("payload", [None, "junk", [], {}])
def test_missing_payloads_read_as_no_reading_and_never_raise(payload):
    out = cr.desk_strip(payload, payload, payload)
    assert out["sentiment"]["score"] is None
    assert out["sentiment"]["word"] is None
    assert out["trend"]["score"] is None
    assert out["momentum"]["word"] is None
    assert out["regime"]["lit"] is None
    assert out["regime"]["name"] is None


def test_the_result_is_plain_json():
    """The collector writes it into the report's snapshot file."""
    out = cr.desk_strip(
        _composite(trend={"score": 70.0, "confidence": 0.6},
                   trend_7d={"score": 55.0, "confidence": 0.6}),
        _snaps(5, 6), {"label": "Firming", "committed_label": "trending"})
    assert json.loads(json.dumps(out, allow_nan=False)) == out


@pytest.mark.parametrize("pos, word", [(0.0, "Strong Down"), (0.19, "Strong Down"),
                                       (0.2, "Down"), (0.5, "Flat"),
                                       (0.99, "Strong Up"), (1.0, "Strong Up")])
def test_segment_word_follows_the_five_equal_segments(pos, word):
    assert cr.segment_word(pos, cr.TREND_GAUGE_WORDS) == word


def test_segment_word_of_no_position_is_none():
    assert cr.segment_word(None, cr.TREND_GAUGE_WORDS) is None
    assert cr.segment_word(math.nan, cr.TREND_GAUGE_WORDS) is None
