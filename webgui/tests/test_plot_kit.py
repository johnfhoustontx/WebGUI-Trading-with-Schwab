"""The Plotly kit (``pages/plot_kit.py``): the one place a Plotly chart is made.

Design: docs/plans/2026-12-24-plotly-charts-design.md.
"""
import pathlib

import pytest

from pages import plot_kit

WEBGUI = pathlib.Path(__file__).resolve().parents[1]


def test_split_by_sign_adds_the_crossing_to_both_pieces():
    above, below = plot_kit.split_by_sign([0, 1, 2], [1, -1, 1])
    assert above == ([0, 0.5, None, 1.5, 2], [1, 0, None, 0, 1])
    assert below == ([0.5, 1, 1.5], [0, -1, 0])


def test_split_by_sign_ends_a_run_at_a_gap():
    above, below = plot_kit.split_by_sign([0, 1, 2], [1, None, 2])
    assert above == ([0, None, 2], [1, None, 2])
    assert below == ([], [])


def test_split_by_sign_of_nothing_is_two_empty_pieces():
    assert plot_kit.split_by_sign([], []) == (([], []), ([], []))


def test_split_by_bands_cuts_at_each_bound():
    low, mid, high = plot_kit.split_by_bands([0, 1], [2, 8], [4.0, 6.0])
    assert low[0] == pytest.approx([0, 1 / 3]) and low[1] == [2, 4.0]
    assert mid[0] == pytest.approx([1 / 3, 2 / 3]) and mid[1] == [4.0, 6.0]
    assert high[0] == pytest.approx([2 / 3, 1]) and high[1] == [6.0, 8]


def test_split_by_bands_keeps_a_line_inside_one_band_whole():
    low, high = plot_kit.split_by_bands([0, 1, 2], [1, 2, 3], [5.0])
    assert low == ([0, 1, 2], [1, 2, 3])
    assert high == ([], [])


def test_level_line_spans_the_plot_and_labels_at_the_right():
    shape, note = plot_kit.level_line(6900.0, "#abc", text="Gamma flip 6,900.00")
    assert (shape["xref"], shape["x0"], shape["x1"]) == ("paper", 0, 1)
    assert shape["y0"] == shape["y1"] == 6900.0
    assert shape["line"] == {"color": "#abc", "width": 1, "dash": "dash"}
    assert note["text"] == "Gamma flip 6,900.00"
    assert note["xanchor"] == "right" and note["y"] == 6900.0
    assert plot_kit.level_line(1.0, "#abc")[1] is None


def test_a_level_line_on_the_x_axis_runs_top_to_bottom():
    shape, _ = plot_kit.level_line(5, "#abc", axis="x", dash=plot_kit.SOLID)
    assert (shape["yref"], shape["y0"], shape["y1"]) == ("paper", 0, 1)
    assert shape["x0"] == shape["x1"] == 5 and shape["line"]["dash"] == "solid"


def _placed(values, axis_range, plot_px=100):
    """``{value: pixels above the plot's bottom}`` after the labels are spaced."""
    lo, hi = axis_range
    notes = [plot_kit.level_line(v, "#abc", text=str(v))[1] for v in values]
    out = plot_kit.space_labels(notes, axis_range, plot_px)
    assert [n["y"] for n in out] == values            # each still belongs to its level
    return {n["y"]: (n["y"] - lo) / (hi - lo) * plot_px + n.get("yshift", 0) for n in out}


def test_labels_with_room_stay_on_their_lines():
    assert _placed([20.0, 50.0, 80.0], (0, 100)) == {20.0: 20, 50.0: 50, 80.0: 80}


@pytest.mark.parametrize("values", [
    [50.0, 52.0, 51.0],                               # close, given out of order
    [50.0, 50.0 + 1e-9, 50.0 + 2e-9],                 # on one level
    [97.0, 98.0, 99.0],                               # against the top
    [0.0, 1.0, 2.0, 60.0],                            # against the bottom, one apart
])
def test_close_labels_are_a_line_apart_in_level_order_and_inside_the_plot(values):
    placed = _placed(values, (0, 100))
    ys = [placed[v] for v in sorted(values)]
    assert all(b - a >= plot_kit.LABEL_PX - 0.2 for a, b in zip(ys, ys[1:]))
    assert ys[0] >= 0 and ys[-1] <= 100 - plot_kit.LABEL_PX


def test_two_close_labels_move_equally():
    placed = _placed([50.0, 51.0], (0, 100))
    assert 50.0 - placed[50.0] == pytest.approx(placed[51.0] - 51.0, abs=0.2)


def test_a_level_off_the_axis_pushes_no_label():
    """Plotly draws no label for a level outside the range."""
    notes = [plot_kit.level_line(v, "#abc", text="x")[1] for v in (99.0, 101.0, 50.0)]
    out = plot_kit.space_labels(notes, (0, 100), 1000)
    assert not any("yshift" in n for n in (out[1], out[2]))


def test_spacing_labels_needs_a_real_axis_and_changes_nothing_given():
    notes = [plot_kit.level_line(v, "#abc", text="x")[1] for v in (1.0, 1.1)]
    before = [dict(n) for n in notes]
    assert plot_kit.space_labels(notes, None, 100) == before
    assert plot_kit.space_labels(notes, (5, 5), 100) == before
    assert plot_kit.space_labels([], (0, 1), 100) == []
    plot_kit.space_labels(notes, (0, 100), 100)
    assert notes == before


def test_layout_is_dark_and_has_no_legend_unless_asked():
    lay = plot_kit.layout(300)
    assert lay["height"] == 300
    assert lay["paper_bgcolor"] == lay["plot_bgcolor"] == plot_kit.CLEAR
    assert lay["showlegend"] is False
    assert plot_kit.layout(300, legend=True)["showlegend"] is True
    assert plot_kit.layout(300, margin={"l": 1})["margin"] == {"l": 1}


def test_empty_is_a_drawable_figure_with_no_traces():
    fig = plot_kit.empty(120)
    assert fig["data"] == [] and fig["layout"]["height"] == 120


def test_set_figure_does_not_write_into_the_figure_it_is_handed():
    fig = {"data": [], "layout": {"height": 10}}
    sent = {}

    class Element:
        def update_figure(self, figure):
            sent.update(figure)

    plot_kit.set_figure(Element(), fig)
    assert fig == {"data": [], "layout": {"height": 10}}
    assert sent["config"] is plot_kit.CONFIG
    assert sent["data"] is fig["data"] and sent["layout"] is fig["layout"]


def test_the_config_hides_the_mode_bar_and_the_cloud_button():
    assert plot_kit.CONFIG == {"displayModeBar": False, "showSendToCloud": False}


def test_only_the_kit_creates_the_plotly_element():
    """A page that makes its own Plotly element makes its own config, and
    NiceGUI rebuilds a plot whenever its config changes."""
    offenders = []
    for path in sorted(WEBGUI.rglob("*.py")):
        rel = path.relative_to(WEBGUI).as_posix()
        if rel == "pages/plot_kit.py" or "/tests/" in f"/{rel}" or rel.startswith("tests/"):
            continue
        src = path.read_text(encoding="utf-8")
        if "ui.plotly(" in src or "elements.plotly" in src:
            offenders.append(rel)
    assert offenders == []


def test_the_text_uses_the_apps_own_font_never_inherit():
    """Plotly's stylesheet gives its own text Open Sans, so ``inherit`` would
    take that, not the page's font."""
    from pages.options.theme import THEME
    family = plot_kit.layout(100)["font"]["family"]
    assert family == THEME["typography"]["family"] or "Roboto" in family
    assert family != "inherit"


def test_a_hidden_chart_says_nothing_when_its_box_resizes():
    """NiceGUI resizes every chart when its box changes, and Plotly rejects a
    resize of a hidden one: an error in the console for each hide. The guard
    swallows that one message and no other, and a page carries it once."""
    from nicegui import context, ui
    with ui.column():
        plot_kit.chart(height=10)
        plot_kit.chart(height=10)
    body = context.client._body_html
    assert body.count("Resize must be passed a displayed") == 1
    assert "preventDefault" in body
