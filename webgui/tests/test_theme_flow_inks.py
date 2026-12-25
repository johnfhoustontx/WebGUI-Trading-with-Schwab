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


# ── the Flow Alerts grid cells ───────────────────────────────────────────────
import re  # noqa: E402

from pages.options import flow_parts as parts  # noqa: E402

PAIRS = [(a, b) for a in ("#0000FF", "#FF0000", "#800080", "#800000", "#00ff88", "#ffffff")
         for b in ("#0000FF", "#FF0000", "#800080", "#800000", "#000000")] + [(None, None)]
MIXES = [(c, h, p) for c in range(5) for h in range(3) for p in range(5) if c + h + p]


def _inks(pair):
    return theme.flow_inks({"gamma": {"call": pair[0], "put": pair[1]}} if pair[0] else None)


def _fills(tone):
    return set(re.findall(r"#[0-9a-f]{6}", tone["background"]))


@pytest.mark.parametrize("pair", PAIRS)
def test_every_cell_number_reads(pair):
    for mix in MIXES:
        tone = parts.cell_tone(*mix, inks=_inks(pair))
        fills = _fills(tone)
        assert len(fills) <= sum(1 for n in mix if n) and fills
        assert tone["ink"] in ("#000000", "#ffffff")
        for fill in fills:
            assert theme.contrast_ratio(tone["ink"], fill) >= 4.5, (pair, mix, tone)


def test_a_split_cell_drops_a_strength_when_neither_ink_reads():
    inks = _inks(("#ffffff", "#0000FF"))
    split = _fills(parts.cell_tone(3, 0, 3, inks=inks))
    assert not split & _fills(parts.cell_tone(6, 0, 0, inks=inks))
    assert not split & _fills(parts.cell_tone(0, 0, 6, inks=inks))


def test_three_strengths_from_the_count():
    looks = [parts.cell_tone(n, 0, 0)["background"] for n in (1, 2, 3, 9)]
    assert len(set(looks)) == 3 and looks[2] == looks[3]


def test_a_split_is_in_proportion_calls_hedging_puts():
    back = parts.cell_tone(1, 1, 2)["background"]
    assert back.startswith("linear-gradient(90deg,")
    assert re.findall(r"([\d.]+)%", back) == ["25", "25", "50", "50"]


def test_calls_mark_the_top_and_puts_the_bottom():
    call, put = (parts.cell_tone(*m)["shadow"] for m in ((1, 0, 0), (0, 0, 1)))
    assert call.startswith("inset 0 2px") and put.startswith("inset 0 -2px")
    assert parts.cell_tone(1, 0, 1)["shadow"] == f"{call},{put}"
    assert parts.cell_tone(0, 1, 0)["shadow"] == ""


SHARE = {"bought": .25, "sold": .35, "unlabelled": .4, "volume": 100}


def test_the_estimate_bar_is_not_green_or_red():
    bar = parts.estimate_bar(SHARE)
    for literal in (theme.POS_HEX, theme.NEG_HEX, theme.FLOW_INKS["call_fill"],
                    theme.FLOW_INKS["put_fill"]):
        assert literal.lower() not in bar.lower()


def test_unknown_is_always_said():
    assert ('aria-label="Estimate: bought 25.0%, sold 35.0%, unknown 40.0%"'
            in parts.estimate_bar(SHARE))
    none = {"bought": .5, "sold": .5, "unlabelled": 0.0, "volume": 1}
    assert "unknown 0.0%" in parts.estimate_bar(none)
    assert parts.estimate_bar(None) == ""
