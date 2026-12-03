"""The Desk's Regime tile: five lit panels, which one is lit, and the sweep.

It replaced the Regime needle gauge on 2026-12-02, by request, from a reference
animation in which each panel lights up in turn. The operator chose "sweep,
then settle": the highlight runs across all five, then stays on the committed
regime.
"""
import pytest

from pages import regime_strip as RS
from shared import console_read as CR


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
    assert f == {"lit": "trending", "tip": "▲ Rallying. Follow it."}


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
    """CLAUDE.md: a data-driven colour maps a finite state to a FIXED class."""
    import inspect
    src = inspect.getsource(RS)
    for table in (RS._LIT, RS._DIM, RS._GLOW, RS._FLOOR, RS._TEXT_DIM):
        for classes in table.values():
            for c in classes.split():
                assert c in src, c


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
            "queue": [], "painted": False, "timer": _Timer()}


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
