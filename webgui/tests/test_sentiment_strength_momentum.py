"""Strength and Momentum are two tiles.

Until 2026-11-30 one tile, "SIGNAL", captioned "STRENGTH & MOMENTUM", showed
only the score's band: "Bearish" for a 4.66 that had risen 3.66 points in five
sessions. Strength is where the score is; Momentum is which way it has moved.
"""
import bus_client
from pages import sentiment as S
from shared import console_read as CR
from test_sentiment import _render_card, _snap


def _labels(card):
    from nicegui import ui
    return [e.text for e in card.descendants() if isinstance(e, ui.label)]


def _rows(**kw):
    latest = {"composite": {"total_score": "4.66", "aggregate_confidence": 0.9}}
    t = S.tiles(latest, 5.5, ("0.85x", "Cautious", "Bearish"), **kw)
    return {r["key"]: r for r in S.signal_tile_rows(t, 5.5)}


# --- the word (shared.console_read) -------------------------------------------

def test_the_momentum_word_reads_the_three_session_change():
    assert CR.momentum_word(1.15, 0.5, 1.5) == "Rising"
    assert CR.momentum_word(1.5, 0.5, 1.5) == "Rising Fast"
    assert CR.momentum_word(0.49, 0.5, 1.5) == "Flat"
    assert CR.momentum_word(-0.49, 0.5, 1.5) == "Flat"
    assert CR.momentum_word(-0.5, 0.5, 1.5) == "Falling"
    assert CR.momentum_word(-2.0, 0.5, 1.5) == "Falling Fast"


def test_no_history_is_no_word_and_never_flat():
    """Flat is a reading. Too little history, or a NaN, is not one."""
    for absent in (None, float("nan"), "", "x"):
        assert CR.momentum_word(absent, 0.5, 1.5) is None


def test_every_momentum_word_has_a_tone_and_a_hover():
    words = {CR.momentum_word(v, 0.5, 1.5) for v in (-2, -1, 0, 1, 2)}
    assert words == {"Falling Fast", "Falling", "Flat", "Rising", "Rising Fast"}
    for w in words:
        assert w.lower() in CR.MOMENTUM_TONE
        assert S.band_word_picture("momentum", w).strip(), w
    assert CR.momentum_tone("Rising") == "pos"
    assert CR.momentum_tone("Falling Fast") == "neg"
    assert CR.momentum_tone("Flat") == "warn"
    assert CR.momentum_tone("—") == "flat" and CR.momentum_tone(None) == "flat"


# --- the two tiles -------------------------------------------------------------

def test_strength_and_momentum_are_separate_tiles_with_their_own_numbers():
    rows = _rows(momentum="Rising", roc_3d=1.15)
    assert rows["signal"]["label"] == "STRENGTH"
    assert rows["signal"]["value"] == "Bearish"
    assert rows["signal"]["descriptor"] == "SCORE 4.66 OF 10"
    assert rows["signal"]["tone"] == "neg"
    assert rows["momentum"]["label"] == "MOMENTUM"
    assert rows["momentum"]["value"] == "Rising"
    assert rows["momentum"]["descriptor"] == "3-SESSION CHANGE +1.15"
    assert rows["momentum"]["tone"] == "pos"
    assert rows["momentum"]["tip"] == S.band_word_picture("momentum", "Rising")


def test_the_two_can_disagree_which_is_the_point():
    rows = _rows(momentum="Rising Fast", roc_3d=3.66)
    assert (rows["signal"]["tone"], rows["momentum"]["tone"]) == ("neg", "pos")


def test_no_momentum_reading_is_a_dash_at_the_flat_tone():
    rows = _rows()
    assert rows["momentum"]["value"] == "—"
    assert rows["momentum"]["tone"] == "flat"
    assert rows["momentum"]["descriptor"] == "3-SESSION CHANGE"
    assert rows["momentum"]["tip"] == ""


def test_bias_takes_the_first_row_to_itself():
    wide = [d["key"] for d in S.SIGNAL_TILE_DEFS if d.get("wide")]
    assert wide == ["bias"]
    assert len(S.SIGNAL_TILE_DEFS) == 5


def test_the_page_draws_both_tiles():
    bus_client.reset()
    bus_client.bus().cache_set("cache:sentiment:composite", {
        "live": _snap("2026-11-30", 4.66),
        "composite_at": "2026-11-30T20:58:09+00:00", "proxy_up": True,
        "derived": {"size": "0.85x", "bias": "Cautious", "signal": "Bearish",
                    "prev_total": 5.5, "momentum": "Rising",
                    "velocity": {"values": {"roc_3d": 1.15, "roc_5d": 3.66,
                                            "z_20d": 0.8}}}})
    labels = _labels(_render_card())
    for text in ("STRENGTH", "Bearish", "SCORE 4.66 OF 10",
                 "MOMENTUM", "Rising", "3-SESSION CHANGE +1.15",
                 "5 READS · LIVE"):
        assert text in labels, text
    assert "STRENGTH & MOMENTUM" not in labels
    assert "SIGNAL" not in labels


def test_a_payload_from_before_the_word_existed_shows_a_dash():
    bus_client.reset()
    bus_client.bus().cache_set("cache:sentiment:composite", {
        "live": _snap("2026-11-30", 4.66),
        "composite_at": "2026-11-30T20:58:09+00:00", "proxy_up": True,
        "derived": {"size": "0.85x", "bias": "Cautious", "signal": "Bearish",
                    "prev_total": 5.5}})
    labels = _labels(_render_card())
    assert "MOMENTUM" in labels and "4 READS · LIVE" in labels
