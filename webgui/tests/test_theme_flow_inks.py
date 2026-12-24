"""The Flow panels' readable call and put colours, and their flat grounds.

The operator chooses the call and put colours in Settings, Appearance; these two
panels used to print figures in them raw, and a pure blue on navy is close to
invisible. ``theme.readable`` keeps the hue and lightens it until it passes.
"""
import colorsys

import pytest

from pages.options import theme

GROUNDS = ("#0A0D14", "#0D111A")
OPERATOR = ("#0000FF", "#FF0000", "#800080", "#800000", "#000000")


def test_a_colour_that_passes_is_returned_untouched():
    for colour in ("#E8ECF4", "#4C9AFF", "#f0693f"):
        assert theme.readable(colour, "#0A0D14", 4.5) == colour


@pytest.mark.parametrize("colour", OPERATOR)
@pytest.mark.parametrize("ratio", (3.0, 4.5))
@pytest.mark.parametrize("ground", GROUNDS)
def test_every_operator_pair_becomes_readable(colour, ratio, ground):
    got = theme.readable(colour, ground, ratio)
    assert theme.hex6(got), got
    assert theme.contrast_ratio(got, ground) >= ratio


@pytest.mark.parametrize("colour", ("#0000FF", "#FF0000", "#800080", "#800000"))
def test_hue_is_kept(colour):
    def hue(c):
        return colorsys.rgb_to_hls(*(v / 255 for v in theme.hex_rgb(c)))[0] * 360
    gap = abs(hue(theme.readable(colour, "#0D111A", 4.5)) - hue(colour))
    assert min(gap, 360 - gap) <= 3


@pytest.mark.parametrize("junk", (None, "red", "#12", 7, "", {}))
def test_junk_never_raises(junk):
    assert theme.contrast_ratio(theme.readable(junk, "#0A0D14", 4.5), "#0A0D14") >= 4.5
    assert theme.hex6(theme.readable("#0000FF", junk, 4.5))


def test_inks_follow_a_chosen_gamma_colour():
    chosen = {"gamma": {"call": "#00ff88", "put": "#0000ff"}}
    inks = theme.flow_inks(chosen)
    assert inks["call_fill"] == inks["call_ink"] == "#00ff88"
    assert inks["put_ink"] != "#0000ff"
    board = theme.flow_colors(chosen)["ground_board"]
    for key, ratio in (("call_fill", 3.0), ("put_fill", 3.0),
                       ("call_ink", 4.5), ("put_ink", 4.5)):
        assert theme.contrast_ratio(inks[key], board) >= ratio
    assert set(theme.flow_inks(None)) == {"call_fill", "put_fill", "call_ink", "put_ink"}


def test_text_inks_clear_4_5():
    c = theme.flow_colors(None)
    for ink in ("ink", "ink_2", "ink_3"):
        for ground in ("ground", "ground_board"):
            assert theme.contrast_ratio(c[ink], c[ground]) >= 4.5, (ink, ground)
