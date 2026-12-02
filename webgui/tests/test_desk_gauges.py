"""The Desk strip's four gauges: where each needle points, what each hover
says, and that the drawing survives the sanitizer ``ui.html`` runs it through.

They replaced the two score cards and the Bias / Momentum / Regime word tiles
on 2026-11-30, by request, from a reference image.
"""
import re

import pytest

from pages import desk_gauges as DG
from pages import gauge3d as G
from shared import console_read as CR
from test_flow_panels import _dompurify_allowlist


def _allowlist():
    """``test_flow_panels``' allow-list, plus the names DOMPurify lists in
    camelCase. That helper reads only all-lowercase runs, which misses the SVG
    filter list (``feDropShadow`` and its siblings). The same rule applies:
    a run containing ``script`` is a DENY list and is skipped. Checked in the
    browser 2026-11-30: ``feDropShadow`` is still in the DOM after ``ui.html``.
    """
    import pathlib

    from nicegui import ui
    src = (pathlib.Path(ui.__file__).parent / "static" / "dompurify.mjs")         .read_text(encoding="utf-8", errors="replace")
    names = set(_dompurify_allowlist())
    for run in re.findall(r'(?:"[a-zA-Z][a-zA-Z0-9-]*",){9,}"[a-zA-Z][a-zA-Z0-9-]*"',
                          src):
        tokens = {t.lower() for t in re.findall(r'"([a-zA-Z][a-zA-Z0-9-]*)"', run)}
        if "script" in tokens:
            continue
        names |= tokens
    assert "fedropshadow" in names and "script" not in names
    assert not ({"foreignobject", "use", "animate"} & names)
    return names


def _arcs(day, week=None, month=None):
    return [{"caption": c, "value": v}
            for c, v in (("DAY", day), ("WEEK", week), ("MONTH", month))]


# --- positions (shared.console_read) ------------------------------------------

def test_the_sentiment_needle_sits_in_the_segment_its_word_names():
    """Five EQUAL segments over unequal bands (0-3, 3-5, 5-7, 7-9, 9-10)."""
    assert CR.band_position(0) == 0.0
    assert CR.band_position(1.5) == pytest.approx(0.1)       # mid Bearish
    assert CR.band_position(3) == pytest.approx(0.2)
    assert CR.band_position(4.75) == pytest.approx(0.375)    # 7/8 through
    assert CR.band_position(5) == pytest.approx(0.4)
    assert CR.band_position(6) == pytest.approx(0.5)
    assert CR.band_position(9.5) == pytest.approx(0.9)       # mid Bullish
    assert CR.band_position(10) == 1.0
    assert CR.band_position(12) == 1.0 and CR.band_position(-1) == 0.0


def test_the_momentum_needle_follows_the_change_through_its_bands():
    flat, fast = 0.5, 1.5
    assert CR.momentum_position(0, flat, fast) == pytest.approx(0.5)
    assert CR.momentum_position(1.24, flat, fast) == pytest.approx(0.748)
    assert CR.momentum_position(-1.0, flat, fast) == pytest.approx(0.3)
    assert CR.momentum_position(9, flat, fast) == 1.0        # pinned at the end
    assert CR.momentum_position(-9, flat, fast) == 0.0
    # ... and it lands in the segment the service's own word names.
    for roc in (-4, -1.6, -1.49, -0.6, -0.49, 0, 0.49, 0.5, 1.49, 1.5, 4):
        word = CR.momentum_word(roc, flat, fast)
        seg = min(int(CR.momentum_position(roc, flat, fast) * 5), 4)
        assert CR.MOMENTUM_WORDS[seg] == word, roc
    # A change exactly on a cut-off puts the needle exactly on the line
    # between the two segments.
    assert CR.momentum_position(-1.5, flat, fast) == pytest.approx(0.2)
    assert CR.momentum_position(-0.5, flat, fast) == pytest.approx(0.4)
    assert CR.momentum_position(0.5, flat, fast) == pytest.approx(0.6)
    assert CR.momentum_position(1.5, flat, fast) == pytest.approx(0.8)


def test_the_trend_needle_is_the_score_over_five_equal_bands():
    assert CR.trend_position(58) == pytest.approx(0.58)
    assert CR.trend_position(0) == 0.0 and CR.trend_position(100) == 1.0


def test_a_regime_points_at_the_middle_of_its_own_segment():
    """Stressed is the LEFT end, like the bad end of the other three gauges."""
    assert [DG.regime_needle(k) for k in CR.REGIME_ORDER] == pytest.approx(
        [0.9, 0.7, 0.5, 0.3, 0.1])       # balanced ... crisis
    assert DG.regime_needle("Whipsaw") is None     # a word is not a key
    assert DG.regime_needle(None) is None
    # The needle lands on the segment that carries the regime's own label.
    for key in CR.REGIME_ORDER:
        seg = int(DG.regime_needle(key) * 5)
        assert DG.REGIME_SEGMENTS[seg][0] == CR.REGIME_LABELS[key]


@pytest.mark.parametrize("absent", [None, "", "x", float("nan"), float("inf")])
def test_no_reading_is_no_position_never_an_end_of_the_dial(absent):
    assert CR.band_position(absent) is None
    assert CR.trend_position(absent) is None
    assert CR.momentum_position(absent, 0.5, 1.5) is None


# --- the four gauges' facts ----------------------------------------------------

def test_the_four_gauges_in_their_order_with_five_segments_each():
    assert DG.ORDER == ("sentiment", "trend", "momentum", "regime")
    for key in DG.ORDER:
        assert len(DG.SEGMENTS[key]) == 5
        assert all(tone in G.TONES for _label, tone in DG.SEGMENTS[key])
    assert [s[0] for s in DG.SENTIMENT_SEGMENTS] == [
        "Bearish", "Leans Bearish", "Neutral", "Leans Bullish", "Bullish"]
    assert [s[0] for s in DG.TREND_SEGMENTS] == [
        "Strong Down", "Down", "Flat", "Up", "Strong Up"]
    assert [s[0] for s in DG.MOMENTUM_SEGMENTS] == [
        "Falling Fast", "Falling", "Flat", "Rising", "Rising Fast"]


def test_every_gauge_runs_red_to_green_left_to_right():
    """The four must read alike. Regime ran green to red for a few hours."""
    assert DG.REGIME_SEGMENTS == (
        ("Stressed", "red"), ("Whipsaw", "orange"), ("Breakout", "yellow"),
        ("Trending", "lime"), ("Balanced", "green"))
    for key in DG.ORDER:
        assert [tone for _l, tone in DG.SEGMENTS[key]] == list(G.BAD_TO_GOOD)


def test_sentiment_needle_is_the_day_and_the_markers_are_week_and_month():
    f = DG.sentiment_gauge(_arcs(47.5, 52.0, 46.0), "LEANS BEARISH 4.75",
                           "The sentence.")
    assert f["needle"] == pytest.approx(0.375)
    assert dict(f["marks"]) == pytest.approx({"W": 0.42, "M": 0.36})
    assert f["tip"] == ("Leans Bearish 4.75. Day 48 · Week 52 · Month 46. "
                        "The sentence.")
    assert f["meta"] == ""


def test_a_missing_week_or_month_drops_its_marker_only():
    f = DG.sentiment_gauge(_arcs(47.5, None, 46.0), "LEANS BEARISH 4.75")
    assert f["needle"] is not None
    assert dict(f["marks"])["W"] is None
    assert "Week" not in f["tip"] and "Month 46" in f["tip"]
    svg = DG.svg(f)
    assert ">M</text>" in svg and ">W</text>" not in svg


def test_trend_carries_the_flight_word_in_its_hover_and_the_close_note():
    f = DG.trend_gauge(_arcs(58, 52, 43), "STALLING", "Nose still up.",
                       close="AT MON CLOSE")
    assert f["needle"] == pytest.approx(0.58)
    assert dict(f["marks"]) == pytest.approx({"W": 0.52, "M": 0.43})
    assert f["tip"] == "Stalling. Day 58 · Week 52 · Month 43. Nose still up."
    assert f["meta"] == "AT MON CLOSE"


def test_momentum_uses_the_services_position_and_falls_back_to_the_word():
    derived = {"momentum": "Rising", "momentum_pos": 0.748,
               "velocity": {"values": {"roc_3d": 1.24}}}
    f = DG.momentum_gauge(derived, "It is improving.")
    assert f["needle"] == pytest.approx(0.748)
    assert f["tip"] == "Rising. 3-session change +1.24. It is improving."
    # A payload from before the service published the position: the middle of
    # the word's own segment.
    old = DG.momentum_gauge({"momentum": "Rising"})
    assert old["needle"] == pytest.approx(0.7)


def test_regime_points_at_the_committed_regime_and_names_the_direction():
    reg = {"word": "Rallying", "line": "▲ Rallying", "tip": "Follow it.",
           "committed_label": "trending", "unclear": False}
    f = DG.regime_gauge(reg)
    assert f["needle"] == pytest.approx(0.7)       # Trending, fourth segment
    assert f["tip"] == "▲ Rallying. Follow it."


@pytest.mark.parametrize("facts", [
    DG.sentiment_gauge(None), DG.sentiment_gauge(_arcs(None)),
    DG.trend_gauge([]), DG.trend_gauge(_arcs(float("nan"))),
    DG.momentum_gauge(None), DG.momentum_gauge({"momentum": None}),
    DG.momentum_gauge({"momentum_pos": 0.5}),            # a position, no word
    DG.regime_gauge(None),
    # The service's unclear shell: no commit (compute._unclear_shell).
    DG.regime_gauge({"word": "Unclear", "line": "Unclear", "unclear": True,
                     "committed_label": ""}),
])
def test_no_reading_draws_no_needle(facts):
    """A needle parked at an end would read as the most extreme value."""
    assert facts["needle"] is None
    svg = DG.svg(facts)
    assert "-needle)" not in svg                     # no needle path drawn
    assert 'opacity="0.35"' in svg                   # the dial is dimmed


def test_a_weak_sample_keeps_the_committed_regime_needle():
    """Prod, 2026-12-02 09:26 CT: the service committed Balanced but this
    bar's confidence was 0.15, so ``unclear`` was True. ``unclear`` withholds
    the CONFIDENCE, never the committed regime (``console_regime.regime_name``):
    the hysteresis exists so a weak sample does not blank a regime in force.
    The gauge hid its needle while its hover said "Balanced"."""
    from pages import desk
    reg = desk.regime_display({
        "unclear": True, "label": "Balanced",
        "committed_label": "mean_reversion", "confidence": 0.15,
        "direction": 0})
    f = DG.regime_gauge(reg)
    assert f["needle"] == pytest.approx(0.9)       # Balanced, fifth segment
    assert f["tip"].startswith("Balanced")
    assert "-needle)" in DG.svg(f)


def test_an_unclear_regime_still_says_so_in_its_hover():
    f = DG.regime_gauge({"word": "Unclear", "line": "Unclear", "unclear": True,
                         "tip": "Wait for one to form."})
    assert f["tip"] == "Unclear. Wait for one to form."
    assert DG.sentiment_gauge(None)["tip"] == DG.NO_READING


# --- the drawing ----------------------------------------------------------------

def _all():
    return [DG.svg(DG.sentiment_gauge(_arcs(47.5, 52, 46), "LEANS BEARISH 4.75")),
            DG.svg(DG.trend_gauge(_arcs(58, 52, 43), "STALLING")),
            DG.svg(DG.momentum_gauge({"momentum": "Rising", "momentum_pos": 0.7})),
            DG.svg(DG.regime_gauge({"line": "Whipsaw",
                                    "committed_label": "choppy"})),
            DG.svg(DG.regime_gauge(None))]


def test_every_tag_and_attribute_survives_the_sanitizer():
    """``ui.html`` runs DOMPurify; a stripped gradient or filter would leave a
    flat or invisible gauge with no error anywhere."""
    allow = _allowlist()
    for svg in _all():
        tags = set(re.findall(r"<([a-zA-Z][\w-]*)", svg))
        attrs = set(re.findall(r'([a-zA-Z][\w-]*)="', svg))
        stripped = sorted(n for n in tags | attrs if n.lower() not in allow)
        assert not stripped, f"DOMPurify would strip: {stripped}"
        # Non-vacuity: the 3D parts really are in what was checked.
        assert {"radialGradient", "linearGradient", "filter", "feDropShadow",
                "tspan", "transform"} <= tags | attrs
        assert "dominant-baseline" not in svg


def test_all_four_gauges_are_the_same_size():
    boxes = {re.search(r'viewBox="([^"]+)"', svg).group(1) for svg in _all()}
    assert boxes == {f"0 0 {G.VIEW_W} {G.VIEW_H}"}


def test_each_gauge_has_its_own_gradient_ids():
    """Four gauges share one page; a shared id would paint every dial from the
    first one's gradients."""
    ids = [set(re.findall(r'id="([^"]+)"', svg)) for svg in _all()[:4]]
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            assert not (a & b)
    for svg in _all():
        defined = set(re.findall(r'id="([^"]+)"', svg))
        used = set(re.findall(r"url\(#([^)]+)\)", svg))
        assert used <= defined, used - defined


def test_the_needle_angle_follows_the_position():
    def tip_x(pos):
        svg = G.gauge_svg("t", DG.SENTIMENT_SEGMENTS, pos)
        path = re.search(r'<g filter="url\(#t-shadow\)"><path d="M [\d.]+ '
                         r'[\d.]+ L ([\d.]+) ([\d.]+)', svg)
        return float(path.group(1)), float(path.group(2))
    left, mid, right = tip_x(0.0), tip_x(0.5), tip_x(1.0)
    assert left[0] < mid[0] < right[0]
    assert mid[0] == pytest.approx(G.CX) and mid[1] < left[1]   # straight up


def test_a_two_word_label_stacks_and_text_is_escaped():
    assert G.label_lines("Leans Bearish") == ["Leans", "Bearish"]
    assert G.label_lines("Neutral") == ["Neutral"]
    svg = G.gauge_svg("x", [("A<b>", "red")], 0.5, title='T"1')
    assert "A&lt;b&gt;" in svg and "<b>" not in svg and "T&quot;1" in svg


@pytest.mark.parametrize("bad", [True, "0.5", None, float("nan")])
def test_a_position_that_is_not_a_number_is_no_needle(bad):
    assert G.fraction(bad) is None
    assert G.fraction(1.7) == 1.0 and G.fraction(-0.2) == 0.0
