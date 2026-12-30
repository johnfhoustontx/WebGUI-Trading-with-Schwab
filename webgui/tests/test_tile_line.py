"""The price line on a Symbol page tile (pages/tile_line.py)."""
import re

from pages import tile_line as tl
from pages.options.theme import NEG_HEX, POS_HEX
from test_desk_gauges import _allowlist

LINE = {"close": 154.5, "left": [150.0, 159.0, 154.5],
        "right": [[0.0, 155.0], [0.5, 155.32]]}


def _of(phase, line=LINE, ends="8:30"):
    return tl.Lines({"phase": phase, "ends": ends, "lines": {"SPCX": line}}).of("SPCX")


def test_before_the_open_the_captions_name_the_close_and_the_opening_time():
    got = _of("pre")
    assert (got["closed"], got["phase"], got["end"]) == (
        "Closed at 154.50", "Pre-market", "8:30")
    assert POS_HEX in got["svg"] and NEG_HEX not in got["svg"]


def test_the_session_is_called_today():
    assert _of("session", ends="15:00")["phase"] == "Today"


def test_after_the_close_the_end_caption_is_the_post_market_move():
    got = _of("post")
    assert (got["phase"], got["end"], got["end_tone"]) == ("Post-market", "+0.53%", "pos")
    assert _of("post", dict(LINE, right=[]))["end"] == ""


def test_below_the_close_the_line_is_red():
    got = _of("pre", dict(LINE, right=[[0.0, 155.0], [0.4, 150.0]]))
    assert NEG_HEX in got["svg"] and POS_HEX not in got["svg"]


def test_no_line_is_an_empty_panel_and_no_captions():
    for view in (None, {}, "x", {"phase": "pre", "lines": []},
                 {"phase": "pre", "lines": {"SPCX": {"close": None}}},
                 {"phase": "odd", "lines": {"SPCX": LINE}}):
        got = tl.Lines(view).of("SPCX")
        assert got["closed"] == got["phase"] == got["end"] == ""
        assert "<path" not in got["svg"] and "<rect" in got["svg"]


def test_everything_stays_inside_the_drawing():
    svg = _of("pre", {"close": 5.0, "left": [1.0, 900.0, float("nan")],
                      "right": [[0.0, 2.0], [1.0, 1000.0], [3.0, 9.0], "x"]})["svg"]
    for d in re.findall(r' d="M([^"]+)"', svg):
        for x, y in (pair.split() for pair in d.replace("L", "").split("  ")
                     for pair in re.findall(r"[\d.]+ [\d.]+", pair)):
            assert 0 <= float(x) <= tl.WIDTH and 0 <= float(y) <= tl.HEIGHT
    assert "nan" not in svg


def test_a_flat_day_and_a_single_point_draw():
    svg = _of("session", {"close": 5.0, "left": [5.0, 5.0], "right": [[0.0, 5.0]]})["svg"]
    assert "<circle" in svg and "nan" not in svg


def test_the_page_keeps_every_tag_and_attribute():
    allow = _allowlist()
    svg = _of("pre")["svg"]
    names = set(re.findall(r"<([a-zA-Z]+)", svg)) | set(re.findall(r'([a-zA-Z-]+)="', svg))
    assert not [n for n in names if n.lower() not in allow and not n.startswith("aria-")]


def test_two_tiles_never_share_an_id_and_every_reference_resolves():
    """An SVG id is the page's, not the drawing's: a shared one would paint a
    falling stock with the first tile's green."""
    view = {"phase": "pre", "ends": "8:30", "lines": {
        "$SPX": LINE, "/ES": dict(LINE, right=[[0.0, 155.0], [0.4, 150.0]])}}
    lines, seen = tl.Lines(view), set()
    for symbol in ("$SPX", "/ES"):
        svg = lines.of(symbol)["svg"]
        ids = re.findall(r'\sid="([^"]+)"', svg)
        assert len(ids) == len(set(ids)) == 4 and not seen & set(ids)
        assert set(re.findall(r"url\(#([^)]+)\)", svg)) == set(ids)
        assert all(re.fullmatch(r"[a-z0-9-]+", i) for i in ids)
        seen |= set(ids)


def test_the_fill_closes_on_the_rule_above_and_below_the_close():
    for right in ([[0.0, 155.0], [0.5, 156.0]], [[0.0, 152.0], [0.5, 151.0]]):
        svg = _of("pre", dict(LINE, right=right))["svg"]
        base = re.search(r'd="M0 ([\d.]+) L320', svg).group(1)
        areas = re.findall(r'd="M([^"]+) Z"', svg)
        assert len(areas) == 2
        for area in areas:
            ends = area.split(" L")
            assert ends[0].split()[1] == ends[-1].split()[1] == base


def test_before_the_first_price_of_the_stretch_there_is_no_dot():
    svg = _of("pre", dict(LINE, right=[]))["svg"]
    assert "<circle" not in svg and "-now" not in svg and "-dot" not in svg
