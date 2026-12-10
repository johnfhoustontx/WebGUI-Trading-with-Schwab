"""The Desk's Regime tile: five lit panels, which one is lit, and the sweep.

It replaced the Regime needle gauge on 2026-12-02, by request, from a reference
animation in which each panel lights up in turn. The operator chose "sweep,
then settle": the highlight runs across all five, then stays on the committed
regime.
"""
import pytest

from pages import regime_strip as RS
from shared import console_read as CR
from shared import regime_slabs as SL


def test_five_panels_one_per_regime_in_the_references_order():
    assert RS.ORDER == ("mean_reversion", "choppy", "trending", "breakout",
                        "crisis")
    assert set(RS.ORDER) == set(CR.REGIME_ORDER)
    assert [CR.REGIME_LABELS[k] for k in RS.ORDER] == [
        "Balanced", "Whipsaw", "Trending", "Breakout", "Stressed"]
    for table in (RS.ICONS, RS._LIT, RS._DIM, RS._GLOW, RS._FLOOR, RS._TEXT_DIM):
        assert set(table) == set(RS.ORDER)


def test_each_panel_says_what_the_tape_does_in_it():
    """By request (2026-12-02): Stressed read DORMANT in the reference, which
    is the console's word for ANY regime at nothing, and its own gloss was VOL
    EXPANSION, beside Breakout's RANGE EXPANSION. It is FORCED SELLING."""
    assert [RS.note(k) for k in RS.ORDER] == [
        "TWO-SIDED FLOW", "CHOP · NO EDGE", "DIRECTIONAL PERSIST",
        "RANGE EXPANSION", "FORCED SELLING"]
    assert CR.ZERO_NOTE not in [RS.note(k) for k in RS.ORDER]


def test_the_committed_regime_is_lit_and_the_direction_is_in_the_hover():
    f = RS.regime_strip({"word": "Rallying", "line": "▲ Rallying",
                         "tip": "Follow it.", "committed_label": "trending",
                         "unclear": False})
    assert f == {"lit": "trending", "tip": "▲ Rallying. Follow it.",
                 "tone": RS.UP}


@pytest.mark.parametrize("word, tone", [
    ("Rallying", "up"), ("Firming", "up"),
    ("Retreating", "down"), ("Softening", "down"),
    ("Trending", "mixed"),
])
def test_the_trending_slab_takes_its_directions_colour(word, tone):
    """By request (2026-12-08): the lit Trending slab is green when the trend
    is up and red when it is down. The rising-line picture was the same in a
    selloff, so a down trend read as an up one at a glance. A trend with no
    named direction ("Trending · mixed") is neutral, also by request: once the
    colour carries the direction, a green slab would claim an up trend the
    service refused to name."""
    f = RS.regime_strip({"word": word, "line": word,
                         "committed_label": "trending"})
    assert f["tone"] == tone


def test_only_the_trending_slab_has_a_direction_colour():
    """Breakdown is the Breakout slab's down word; it keeps Breakout's gold."""
    f = RS.regime_strip({"word": "Breakdown", "line": "Breakdown",
                         "committed_label": "breakout"})
    assert f["tone"] == RS.UP
    assert RS._tones("breakout", RS.DOWN) == RS._tones("breakout", RS.UP)


def test_the_down_slab_is_the_themes_loss_red():
    """Profit / loss and up / down take the ONE semantic pair (audit UI-02),
    so Settings -> Appearance moves this red with every other one."""
    import colorsys
    import re
    from pages.options import theme
    r, g, b = theme.NEG_RGB
    lit, glow, floor, icon = RS._tones("trending", RS.DOWN)
    # The face keeps the red's hue, at the green face's three lightnesses
    # (the text-tuned red itself read pink as a face).
    neg_hue = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)[0]
    stops = re.findall(r"(from|via|to)-\[rgb\((\d+),(\d+),(\d+)\)\]", lit)
    assert [s[0] for s in stops] == ["from", "via", "to"]
    for (_stop, *rgb), want in zip(stops, SL.FACE_LIGHTNESS):
        h, light, _s = colorsys.rgb_to_hls(*(int(v) / 255 for v in rgb))
        assert abs(light - want) < 0.01
        assert min(abs(h - neg_hue), 1 - abs(h - neg_hue)) < 0.01
    assert f"rgba({r},{g},{b},0.95)" in glow
    assert f"rgba({r},{g},{b},0.55)" in floor
    assert icon == "trending_down"
    up = RS._tones("trending", RS.UP)
    assert RS._tones("trending", "junk") == up
    assert up == (RS._LIT["trending"], RS._GLOW["trending"],
                  RS._FLOOR["trending"], "trending_up")


def test_the_mixed_slab_is_the_themes_neutral_with_a_flat_line():
    """Neutral is the theme's ``[semantic] neutral`` ("flat / no signal"),
    shaded like the red: its hue at the green face's three lightnesses."""
    import colorsys
    import re
    from pages.options import theme
    r, g, b = theme.hex_rgb(theme.NEUTRAL_HEX)
    lit, glow, floor, icon = RS._tones("trending", RS.MIXED)
    want_hue = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)[0]
    stops = re.findall(r"(from|via|to)-\[rgb\((\d+),(\d+),(\d+)\)\]", lit)
    assert [s[0] for s in stops] == ["from", "via", "to"]
    for (_stop, *rgb), want in zip(stops, SL.FACE_LIGHTNESS):
        h, light, _s = colorsys.rgb_to_hls(*(int(v) / 255 for v in rgb))
        assert abs(light - want) < 0.01
        assert min(abs(h - want_hue), 1 - abs(h - want_hue)) < 0.01
    assert f"rgba({r},{g},{b}," in glow and f"rgba({r},{g},{b}," in floor
    assert icon == "trending_flat"
    # Distinct from both directions, and only the Trending slab has it.
    assert lit not in (RS._tones("trending", RS.UP)[0],
                       RS._tones("trending", RS.DOWN)[0])
    assert RS._tones("choppy", RS.MIXED) == RS._tones("choppy", RS.UP)


def test_a_mixed_trend_from_the_desks_own_display_is_neutral():
    from pages import desk
    reg = desk.regime_display({"label": "Trending",
                               "committed_label": "trending",
                               "confidence": 0.6, "direction": 0})
    assert RS.regime_strip(reg)["tone"] == RS.MIXED


def test_a_down_trend_from_the_desks_own_display_is_red():
    from pages import desk
    reg = desk.regime_display({"label": "Softening",
                               "committed_label": "trending",
                               "confidence": 0.6, "direction": -1})
    assert RS.regime_strip(reg)["tone"] == RS.DOWN


def test_a_weak_sample_keeps_the_committed_regime_lit():
    """Prod, 2026-12-02 09:26 CT: the service committed Balanced but this
    bar's confidence was 0.15, so ``unclear`` was True. ``unclear`` withholds
    the CONFIDENCE, never the committed regime (``console_regime.regime_name``)."""
    from pages import desk
    reg = desk.regime_display({
        "unclear": True, "label": "Balanced",
        "committed_label": "mean_reversion", "confidence": 0.15,
        "direction": 0})
    f = RS.regime_strip(reg)
    assert f["lit"] == "mean_reversion"
    assert f["tip"].startswith("Balanced")


@pytest.mark.parametrize("reg", [
    None, {}, "junk",
    # The service's unclear shell: no commit (compute._unclear_shell).
    {"word": "Unclear", "line": "Unclear", "unclear": True,
     "committed_label": ""},
    {"line": "Whipsaw", "committed_label": "Whipsaw"},   # a word is not a key
])
def test_no_commit_lights_nothing(reg):
    assert RS.regime_strip(reg)["lit"] is None


def test_an_unclear_regime_still_says_so_in_its_hover():
    f = RS.regime_strip({"word": "Unclear", "line": "Unclear", "unclear": True,
                         "tip": "Wait for one to form."})
    assert f["tip"] == "Unclear. Wait for one to form."
    assert RS.regime_strip(None)["tip"] == RS.NO_READING


def test_the_sweep_visits_every_panel_then_settles():
    assert RS.sweep("breakout") == list(RS.ORDER) + ["breakout"]
    assert RS.sweep(None) == list(RS.ORDER) + [None]
    assert RS.sweep("nonsense")[-1] is None


def test_every_tone_is_a_fixed_class_never_built_at_runtime():
    """CLAUDE.md: a data-driven colour maps a finite state to a FIXED class.
    Since 2026-12-10 the classes are built ONCE at import from
    ``shared.regime_slabs`` (which the pushed image draws from too): every
    colour in them must be one of that module's constants, never a reading."""
    import inspect
    import re
    src = inspect.getsource(SL)
    for table in (RS._LIT, RS._DIM, RS._GLOW, RS._FLOOR, RS._TEXT_DIM):
        for classes in table.values():
            for hexv in re.findall(r"#[0-9a-f]{6}", classes):
                assert f'"{hexv}"' in src, hexv
            for rgba in re.findall(r"rgba\((\d+),(\d+),(\d+),([\d.]+)\)",
                                   classes):
                r, g, b, a = rgba
                assert f"({r}, {g}, {b}, {a})" in src, rgba


class _Words:
    def __init__(self):
        self.text = ""


class _Timer:
    def __init__(self):
        self.on = False

    def activate(self):
        self.on = True


def _handle():
    return {"slabs": {}, "tip": _Words(), "lit": None, "shown": None,
            "queue": [], "painted": False, "timer": _Timer(), "tone": RS.UP}


class _Part:
    """A stand-in element: its class set and, for the icon, its name."""
    def __init__(self, classes=""):
        self.cls = set(classes.split())
        self.name = ""

    def classes(self, add=None, remove=None):
        self.cls -= set((remove or "").split())
        self.cls |= set((add or "").split())
        return self


def _slabs():
    return {k: (_Part(), _Part(), _Part(), (_Part(), _Part(), _Part()))
            for k in RS.ORDER}


def test_a_turn_in_direction_recolours_the_lit_slab_without_a_sweep():
    """Firming to Softening keeps the committed regime: no sweep, but the lit
    slab must turn red at once, not at the next change of regime."""
    h = _handle()
    h["slabs"] = _slabs()
    RS.paint(h, {"lit": "trending", "tip": "Firming.", "tone": RS.UP})
    RS._light(h, "trending")
    slab, lit, floor, (icon, _n, _g) = h["slabs"]["trending"]
    assert RS._LIT["trending"].split()[0] in lit.cls
    assert icon.name == "trending_up"

    h["queue"], h["timer"].on = [], False
    RS.paint(h, {"lit": "trending", "tip": "Softening.", "tone": RS.DOWN})
    assert not h["timer"].on and h["queue"] == []
    down_lit, down_glow, down_floor, _i = RS._tones("trending", RS.DOWN)
    assert set(down_lit.split()) <= lit.cls
    assert not set(RS._LIT["trending"].split()) & lit.cls
    assert set(down_glow.split()) <= slab.cls
    assert set(down_floor.split()) <= floor.cls
    assert icon.name == "trending_down"
    assert "opacity-100" in lit.cls

    # Back up: green again, and the red is gone.
    RS.paint(h, {"lit": "trending", "tip": "Firming.", "tone": RS.UP})
    assert not set(down_lit.split()) & lit.cls
    assert icon.name == "trending_up"


def test_a_dim_trending_slab_wears_its_own_picture():
    h = _handle()
    h["slabs"] = _slabs()
    h["tone"] = RS.DOWN
    RS._light(h, "trending")
    RS._light(h, "crisis")
    _s, lit, _f, (icon, _n, _g) = h["slabs"]["trending"]
    assert "opacity-0" in lit.cls
    assert icon.name == "trending_up"


def test_a_first_paint_and_a_changed_commit_sweep_and_a_repeat_does_not():
    h = _handle()
    RS.paint(h, {"lit": "trending", "tip": "Rallying."})
    assert h["timer"].on and h["queue"] == RS.sweep("trending")
    assert h["tip"].text == "Rallying."

    # The 30 s repaint with the same commit: the hover only, no new sweep.
    h["queue"], h["timer"].on = [], False
    RS.paint(h, {"lit": "trending", "tip": "Rallying still."})
    assert not h["timer"].on and h["queue"] == []
    assert h["tip"].text == "Rallying still."

    # The commit moves: the highlight runs across again and lands on it.
    RS.paint(h, {"lit": "crisis", "tip": "Diving."})
    assert h["timer"].on and h["queue"][-1] == "crisis"


def test_a_first_paint_with_no_reading_still_sweeps_and_settles_on_nothing():
    h = _handle()
    RS.paint(h, {"lit": None, "tip": RS.NO_READING})
    assert h["timer"].on and h["queue"][-1] is None


def test_display_is_the_one_regime_display():
    """The Desk and /sentiment both draw this tile, so the dict it reads is
    derived ONCE, here, and the Desk's name is that function."""
    from pages import desk
    assert desk.regime_display is RS.display
    d = RS.display({"label": "Softening", "committed_label": "trending",
                    "confidence": 0.6, "direction": -1})
    assert d["word"] == "Softening" and d["committed_label"] == "trending"
    assert d["line"].startswith(d["arrow"]) and d["arrow"]
    assert RS.regime_strip(d)["tone"] == RS.DOWN


def test_display_of_nothing_reads_unclear_and_lights_nothing():
    for view in (None, {}, "junk"):
        d = RS.display(view)
        assert d["word"] == "Unclear" and d["committed_label"] == ""
        assert RS.regime_strip(d)["lit"] is None
