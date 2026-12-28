"""The Symbol Snapshot's four drawn graphics."""
import re
import xml.etree.ElementTree as ET

import pytest

from pages import snapshot_svg as sv
from pages.options.theme import NEG_HEX, POS_HEX

LEVELS = {"put_wall": 380.0, "flip": 388.5, "spot": 393.52, "call_wall": 400.0}


def _stage(levels=None, bars=None):
    return {"levels": dict(LEVELS if levels is None else levels),
            "bars": bars if bars is not None else [
                {"label": "Expected move (day)", "value": "±$9.80",
                 "lo": 383.72, "hi": 403.32, "kind": "move"},
                {"label": "Swing, score 78", "value": "Iron condor 360.00/420.00",
                 "lo": 360.0, "hi": 420.0, "kind": "signal"}]}


def _parse(svg):
    assert not re.search(r"nan|infinity|\binf\b", svg, re.I)
    root = ET.fromstring(svg)
    assert root.tag.endswith("svg") and root.get("viewBox")
    return root


def _panes(svg):
    return re.findall(r'data-level="(\w+)"', svg)


def _pane_x(svg, level):
    return float(re.search(rf'data-level="{level}" data-x="([-\d.]+)"', svg).group(1))


def test_stage_draws_four_panes_left_to_right_by_price():
    svg = sv.stage_svg(_stage())
    _parse(svg)
    assert _panes(svg) == ["put_wall", "flip", "spot", "call_wall"]
    xs = [_pane_x(svg, k) for k in _panes(svg)]
    assert xs == sorted(xs) and len(set(xs)) == 4
    assert "$380.00" in svg and "Gamma flip" in svg and "Last" in svg


def test_stage_with_only_a_price():
    svg = sv.stage_svg(_stage({"put_wall": None, "flip": None, "spot": 393.52,
                               "call_wall": None}, bars=[]))
    _parse(svg)
    assert _panes(svg) == ["spot"]


def test_stage_with_nothing_at_all_still_draws_a_floor():
    svg = sv.stage_svg({"levels": {}, "bars": []})
    _parse(svg)
    assert _panes(svg) == []


def test_walls_out_of_order_are_both_drawn():
    svg = sv.stage_svg(_stage({"put_wall": 410.0, "flip": 388.5, "spot": 393.52,
                               "call_wall": 380.0}))
    _parse(svg)
    assert set(_panes(svg)) == {"put_wall", "flip", "spot", "call_wall"}
    assert _pane_x(svg, "call_wall") < _pane_x(svg, "put_wall")


def test_every_level_equal_does_not_divide_by_zero():
    same = dict.fromkeys(LEVELS, 100.0)
    _parse(sv.stage_svg(_stage(same, bars=[])))


def test_a_bar_with_no_width_is_still_visible():
    svg = sv.stage_svg(_stage(bars=[{"label": "Swing", "value": "Long call 395.00",
                                     "lo": 395.0, "hi": 395.0, "kind": "signal"}]))
    _parse(svg)
    x0, x1 = map(float, re.search(r'data-bar="0" data-x0="([-\d.]+)" data-x1="([-\d.]+)"',
                                  svg).groups())
    assert x1 - x0 > 1.0


def test_non_finite_levels_and_bars_are_left_out():
    svg = sv.stage_svg(_stage({"put_wall": float("nan"), "flip": float("inf"),
                               "spot": 393.52, "call_wall": None},
                              bars=[{"label": "x", "value": "y", "lo": float("nan"),
                                     "hi": 400.0, "kind": "move"}]))
    _parse(svg)
    assert _panes(svg) == ["spot"] and "data-bar" not in svg


def test_stage_text_is_escaped():
    svg = sv.stage_svg(_stage(bars=[{"label": "A & B <x>", "value": "\"q\"",
                                     "lo": 390.0, "hi": 395.0, "kind": "signal"}]))
    _parse(svg)
    assert "A &amp; B &lt;x&gt;" in svg


def _left(kind, amounts):
    return {"kind": kind, "bars": [
        {"label": f"L{i}", "value": f"{a:+.2f}", "amount": a,
         "current": i == len(amounts) - 1} for i, a in enumerate(amounts)]}


def test_revenue_bars_one_per_row_with_the_current_one_marked():
    svg = sv.bars_svg(_left("revenue", [53.8e9, 81.4e9, 96.7e9, 103.5e9]))
    _parse(svg)
    assert svg.count("data-bar=") == 4
    assert svg.count('data-current="1"') == 1


def test_performance_bars_fall_below_the_line_in_the_negative_colour():
    svg = sv.bars_svg(_left("performance", [2.5, -4.0]))
    _parse(svg)
    up = re.search(r'data-bar="0" data-y="([\d.]+)" data-h="([\d.]+)"', svg)
    down = re.search(r'data-bar="1" data-y="([\d.]+)" data-h="([\d.]+)"', svg)
    base = float(up.group(1)) + float(up.group(2))
    assert float(down.group(1)) == pytest.approx(base)       # hangs from the line
    assert float(down.group(2)) > float(up.group(2))
    assert NEG_HEX in svg and POS_HEX in svg


def test_bars_with_nothing_to_draw():
    for left in ({"kind": "none", "bars": []},
                 _left("revenue", [0.0, 0.0]),
                 _left("performance", [float("nan")])):
        _parse(sv.bars_svg(left))


def test_gauge():
    svg = sv.gauge_svg(62.0)
    _parse(svg)
    assert ">62<" in svg and "Vol rank" in svg
    assert sv.gauge_svg(250.0).count('data-fill="100.00"') == 1
    assert sv.gauge_svg(-5.0).count('data-fill="0.00"') == 1


def test_gauge_without_a_reading():
    for rank in (None, float("nan")):
        svg = sv.gauge_svg(rank)
        _parse(svg)
        assert "No reading" in svg and "data-fill" not in svg


def test_spheres():
    assert sv.spheres_svg(5, 2).count("<circle") == 7
    capped = sv.spheres_svg(40, 0)
    assert capped.count("<circle") == 10
    mixed = sv.spheres_svg(30, 1)
    assert mixed.count("<circle") == 10 and mixed.count('data-side="put"') == 1
    assert sv.spheres_svg(0, 0).count("<circle") == 0
    for svg in (capped, mixed, sv.spheres_svg(0, 0), sv.spheres_svg(5, 2)):
        _parse(svg)


def _label_boxes(svg):
    """``(x, y)`` of each level label, in document order."""
    return [(float(x), float(y)) for x, y in re.findall(
        r'<text x="([-\d.]+)" y="([-\d.]+)" fill="[^"]+" text-anchor="middle"><tspan', svg)]


def test_close_levels_do_not_share_a_label_line():
    svg = sv.stage_svg(_stage({"put_wall": 392.0, "flip": 392.5, "spot": 393.0,
                               "call_wall": 393.5}, bars=[]))
    boxes = _label_boxes(svg)
    assert len(boxes) == 4
    for i, (x1, y1) in enumerate(boxes):
        for x2, y2 in boxes[i + 1:]:
            assert abs(y1 - y2) >= 17 or abs(x1 - x2) >= 150
    assert min(y for _, y in boxes) > 12          # nothing is cut off at the top


def test_no_level_stands_under_the_title():
    # A signal far above the levels would otherwise push every pane to the left.
    svg = sv.stage_svg(_stage(bars=[{"label": "Swing", "value": "Call credit spread",
                                     "lo": 600.0, "hi": 605.0, "kind": "signal"}]))
    assert min(x for x, _ in _label_boxes(svg)) > 450.0   # the title ends at 374


def test_a_shade_is_the_theme_colour_mixed_never_a_second_colour():
    assert sv.shade("#808080", 0.5) == "#c0c0c0"
    assert sv.shade("#808080", -0.5) == "#404040"
    assert sv.shade("#336699", 0) == "#336699"
    assert sv.shade("nonsense", 0.5) == "nonsense"
