"""Bias says where the score is; Momentum says which way it has moved.

History of the tile beside Bias, all on 2026-11-30: one tile, "SIGNAL",
captioned "STRENGTH & MOMENTUM", showed only the score's band ("Bearish" for a
4.66 that had risen 3.66 points in five sessions). It was split into STRENGTH
and MOMENTUM, and then Strength was dropped: it was the same five bands as
Bias in other words, so the two could never disagree. Bias took five words of
its own (Bullish, Leans Bullish, Neutral, Leans Bearish, Bearish).
"""
import bus_client
from pages import sentiment as S
from shared import console_read as CR
from test_sentiment import _render_card, _snap


def _labels(card):
    from nicegui import ui
    return [e.text for e in card.descendants() if isinstance(e, ui.label)]


def _rows(bias="Leans Bearish", size="0.85x", **kw):
    latest = {"composite": {"total_score": "4.66", "aggregate_confidence": 0.9}}
    t = S.tiles(latest, 5.5, (size, bias), **kw)
    return {r["key"]: r for r in S.signal_tile_rows(t, 5.5)}


# --- the Momentum word (shared.console_read) ----------------------------------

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


# --- the Bias words ------------------------------------------------------------

def test_the_five_bias_words_and_their_tones():
    for word, tone in (("Bullish", "pos"), ("Leans Bullish", "pos"),
                       ("Neutral", "warn"),
                       ("Leans Bearish", "neg"), ("Bearish", "neg")):
        row = _rows(bias=word)["bias"]
        assert (row["value"], row["tone"]) == (word, tone)
        assert row["tip"] == S.band_word_picture("bias", word) != ""


# --- the tiles -----------------------------------------------------------------

def test_there_is_no_strength_tile():
    rows = _rows(momentum="Rising", roc_3d=1.15)
    assert list(rows) == ["bias", "momentum", "yesterday", "change"]
    assert not any(r["label"] in ("SIGNAL", "STRENGTH") for r in rows.values())


def test_bias_and_momentum_each_state_their_number():
    rows = _rows(momentum="Rising", roc_3d=1.15)
    assert rows["bias"]["label"] == "BIAS"
    assert rows["bias"]["descriptor"] == "POSITION SIZE 0.85x"
    assert rows["momentum"]["label"] == "MOMENTUM"
    assert rows["momentum"]["value"] == "Rising"
    assert rows["momentum"]["descriptor"] == "3-SESSION CHANGE +1.15"
    assert rows["momentum"]["tip"] == S.band_word_picture("momentum", "Rising")


def test_the_two_can_disagree_which_is_the_point():
    """A low score that is climbing: red beside green."""
    rows = _rows(momentum="Rising Fast", roc_3d=3.66)
    assert (rows["bias"]["tone"], rows["momentum"]["tone"]) == ("neg", "pos")


def test_no_momentum_reading_is_a_dash_at_the_flat_tone():
    rows = _rows()
    assert rows["momentum"]["value"] == "—"
    assert rows["momentum"]["tone"] == "flat"
    assert rows["momentum"]["descriptor"] == "3-SESSION CHANGE"
    assert rows["momentum"]["tip"] == ""


def test_bias_and_momentum_take_a_row_each():
    """"Leans Bearish" and "Falling Fast" do not fit half the card."""
    wide = [d["key"] for d in S.SIGNAL_TILE_DEFS if d.get("wide")]
    assert wide == ["bias", "momentum"]
    assert len(S.SIGNAL_TILE_DEFS) == 4


def _publish(**derived):
    bus_client.reset()
    base = {"size": "0.85x", "bias": "Leans Bearish", "prev_total": 5.5}
    base.update(derived)
    bus_client.bus().cache_set("cache:sentiment:composite", {
        "live": _snap("2026-11-30", 4.66),
        "composite_at": "2026-11-30T20:58:09+00:00", "proxy_up": True,
        "derived": base})


def test_the_page_draws_bias_and_momentum_and_no_strength():
    _publish(momentum="Rising",
             velocity={"values": {"roc_3d": 1.15, "roc_5d": 3.66, "z_20d": 0.8}})
    labels = _labels(_render_card())
    # Momentum is a gauge since 2026-12-10, its word a pill under it; Bias is
    # the Sentiment gauge's own pill, and its size sits in that card.
    for text in ("RISING", "3-SESSION CHANGE +1.15", "POSITION SIZE", "0.85x",
                 "3 READS · LIVE"):
        assert text in labels, text
    for gone in ("STRENGTH", "SIGNAL", "STRENGTH & MOMENTUM", "SCORE LEVEL",
                 "BIAS"):
        assert gone not in labels, gone


def test_a_payload_from_before_the_momentum_word_shows_a_dash():
    _publish()
    labels = _labels(_render_card())
    # No word: the gauge draws no needle and no pill; Yesterday and Change read.
    assert "2 READS · LIVE" in labels
    assert not [t for t in labels if t in ("RISING", "FLAT", "FALLING")]


def test_a_payload_still_carrying_the_old_strength_word_does_not_draw_it():
    """The cache can hold a pre-promote payload with ``derived.signal``."""
    _publish(signal="Strong Bear", bias="Cautious")
    labels = _labels(_render_card())
    assert "Strong Bear" not in labels
