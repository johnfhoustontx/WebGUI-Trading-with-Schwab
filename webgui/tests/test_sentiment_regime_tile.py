"""The Regime tile on /sentiment (2026-12-10): the Desk's five slabs, with the
Regime Share block collapsed under them.

Design: docs/plans/2026-12-10-sentiment-dial-tiles-design.md. What only this
page can get wrong is persistence: the console's cards are rebuilt on every
version bump, but the tile and its expander are mounted ONCE, so a repaint must
neither replay the sweep nor close what the operator opened.
"""
import time

import bus_client
from pages import console_page as CP
from pages import regime_strip as RS
from test_sentiment import _label_texts, _render_card, _seed_cache

STRESSED = {"label": "Stressed", "committed_label": "crisis",
            "confidence": 0.39, "as_of": "2026-12-09T14:56:00-06:00"}


def _points(lead="crisis"):
    now = int(time.time())
    return [{"ts": now - (3 - i) * 300,
             "memberships": {lead: 0.6, "trending": 0.3, "mean_reversion": 0.1}}
            for i in range(4)]


def _ctx(regime=None, points=None):
    return {"regime": regime or {}, "regime_points": points or [],
            "regime_close": ""}


def _mount():
    from nicegui import ui
    with ui.card():
        handle = CP.render()
    return handle


def _tooltips(card):
    from nicegui import ui
    return [e.text for e in card.descendants() if isinstance(e, ui.tooltip)]


def test_the_tiles_hover_is_the_strips_own_sentence():
    bus_client.reset()
    _seed_cache()
    bus_client.bus().cache_set("cache:sentiment:regime", STRESSED)
    want = RS.regime_strip(RS.display(STRESSED))["tip"]
    assert want != RS.NO_READING
    assert want in _tooltips(_render_card())


def test_a_regime_published_before_the_composite_still_lights():
    """The old cold branch handed the console an empty context, so a regime the
    service had published read as no regime until the composite arrived."""
    bus_client.reset()
    bus_client.bus().cache_set("cache:sentiment:regime", STRESSED)
    assert RS.regime_strip(RS.display(STRESSED))["tip"] in _tooltips(
        _render_card())


def test_the_regime_share_starts_collapsed_and_holds_the_block():
    bus_client.reset()
    h = _mount()
    CP.apply(h, _ctx(STRESSED, _points()))
    exp = h.regime["expansion"]
    assert exp.value is False
    texts = [e.text for e in h.regime["body"].descendants()
             if hasattr(e, "text")]
    for title in ("REGIME SHARE", "LEAD", "TIGHTEST TODAY", "DIAGNOSTIC TAGS"):
        assert title in texts, title


def test_a_repaint_keeps_the_expander_open_and_does_not_replay_the_sweep():
    bus_client.reset()
    h = _mount()
    CP.apply(h, _ctx(STRESSED, _points()))
    strip = h.regime["strip"]
    assert strip["lit"] == "crisis" and strip["painted"]
    h.regime["expansion"].value = True
    strip["queue"].clear()                      # the first sweep has run
    CP.apply(h, _ctx(STRESSED, _points()))      # the 2-minute repaint
    assert h.regime["expansion"].value is True
    assert h.regime["strip"] is strip and strip["queue"] == []
    CP.apply(h, _ctx({"label": "Whipsaw", "committed_label": "choppy"},
                     _points("choppy")))        # a changed commit sweeps again
    assert strip["lit"] == "choppy" and strip["queue"]


def test_clicking_the_slabs_toggles_the_expander():
    bus_client.reset()
    h = _mount()
    CP.apply(h, _ctx(STRESSED, _points()))
    h.regime["toggle"]()
    assert h.regime["expansion"].value is True
    h.regime["toggle"]()
    assert h.regime["expansion"].value is False


def test_the_regime_close_note_sits_on_the_tile():
    bus_client.reset()
    h = _mount()
    CP.apply(h, dict(_ctx(STRESSED, _points()),
                     regime_close="AS OF WED 14:56 CT"))
    assert h.regime["meta"].text == "AS OF WED 14:56 CT"
    CP.apply(h, _ctx(STRESSED, _points()))
    assert h.regime["meta"].text == ""


def test_an_empty_cache_dims_every_slab_and_waits():
    bus_client.reset()
    card = _render_card()
    assert RS.NO_READING in _tooltips(card)
    assert any("Waiting for regime" in (t or "") for t in _label_texts(card))
