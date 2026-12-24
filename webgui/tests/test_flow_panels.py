"""Tests for what the flow panels share (``flow_panels``), and the home of the
DOMPurify allow-list every panel's own tests check against: a stripped tag or
attribute changes NOTHING server-side, so the emitted string stays correct and the
panel still renders — just wrong.
"""
import re

from pages.options import flow_panels as fp

_T0 = 1_755_264_600          # a fixed collection boundary


#############################################
# PRIMITIVES
#############################################

def test_num_rejects_bools_and_non_finite():
    # True is an int in Python; unguarded it would plot as a premium of 1.0.
    assert fp._num(True) is None and fp._num(False) is None
    assert fp._num(float("nan")) is None
    assert fp._num(float("inf")) is None
    assert fp._num("2") is None
    assert fp._num(2) == 2.0


def test_scale_maps_endpoints_and_midpoint():
    assert fp._scale(0, 0, 10, 100, 200) == 100
    assert fp._scale(10, 0, 10, 100, 200) == 200
    assert fp._scale(5, 0, 10, 100, 200) == 150


def test_scale_pins_a_degenerate_range_to_the_midpoint():
    """A flat series is a real reading (nothing traded all session), so it must
    plot as a flat line halfway up rather than divide by zero."""
    assert fp._scale(7, 7, 7, 100, 200) == 150


def test_path_needs_two_points():
    assert fp._path([]) == ""
    assert fp._path([(1.0, 2.0)]) == ""
    assert fp._path([(1.0, 2.0), (3.0, 4.0)]) == "M 1.0 2.0 L 3.0 4.0"


def test_id_strips_anything_illegal_in_a_dom_id():
    assert fp._id('a"b<c') == "abc"
    assert fp._id("") == "fx"
    assert fp._id(None) == "fx"


def test_esc_escapes_markup():
    assert fp._esc('<b>&"') == "&lt;b&gt;&amp;&quot;"


#############################################
# FORMATTING
#############################################


def test_fmt_time_degrades_to_an_em_dash():
    for bad in (None, float("nan"), "x", 1e30):
        assert fp.fmt_time(bad) == "—"


def test_fmt_time_is_central_not_host_local():
    """Every other time on this page is CT; a cursor reading in another zone
    would be read as the same clock."""
    # 1755264600 == 2025-08-15 08:30 CT.
    assert fp.fmt_time(1_755_264_600) == "08:30"


#############################################
# DIVERGENCE — series
#############################################


#############################################
# RIBBON
#############################################

def test_ribbon_is_one_call_led_run_when_call_stays_on_top():
    # Pixel y grows DOWNWARD, so call-led means y_call < y_put.
    pos, neg = fp.ribbon_segments([0.0, 1.0, 2.0], [10.0, 10.0, 10.0],
                                  [20.0, 20.0, 20.0])
    assert len(pos) == 1 and neg == []
    assert pos[0].endswith(" Z")


def test_ribbon_is_one_put_led_run_when_put_stays_on_top():
    pos, neg = fp.ribbon_segments([0.0, 1.0], [20.0, 20.0], [10.0, 10.0])
    assert pos == [] and len(neg) == 1


def test_ribbon_splits_at_the_crossing():
    """The crossover IS the read this panel exists for, so the two fills must
    meet in a point rather than overlapping a sample either side of it."""
    pos, neg = fp.ribbon_segments([0.0, 10.0], [0.0, 20.0], [20.0, 0.0])
    assert len(pos) == 1 and len(neg) == 1
    # Both runs terminate on the same interpolated midpoint (x=5, y=10).
    assert "5.0 10.0" in pos[0] and "5.0 10.0" in neg[0]


def test_ribbon_crossing_is_interpolated_not_snapped_to_a_sample():
    pos, neg = fp.ribbon_segments([0.0, 10.0], [0.0, 12.0], [9.0, 0.0])
    joint = re.findall(r"(\d+\.\d) (\d+\.\d)", pos[0] + neg[0])
    xs = {float(x) for x, _ in joint}
    assert xs - {0.0, 10.0}, "expected an interpolated crossing x"


def test_ribbon_is_empty_below_two_points():
    assert fp.ribbon_segments([], [], []) == ([], [])
    assert fp.ribbon_segments([1.0], [1.0], [2.0]) == ([], [])


#############################################
# LADDER ALIGNMENT
#############################################

def test_align_ladder_matches_on_timestamp():
    times = [1, 2, 3]
    lad = [{"ts": 2, "rows": [[100.0, 1.0, 2.0]]}]
    assert fp.align_ladder(times, lad) == [None, [[100.0, 1.0, 2.0]], None]


def test_align_ladder_does_not_carry_forward():
    """A carried ladder would render as a live reading at a time it was never
    taken."""
    assert fp.align_ladder([1, 2], [{"ts": 1, "rows": [[1.0, 1.0, 1.0]]}]) \
        == [[[1.0, 1.0, 1.0]], None]


def test_align_ladder_is_total_over_junk():
    assert fp.align_ladder([1], None) == [None]
    assert fp.align_ladder([1], ["x", {"ts": None}, {}]) == [None]


#############################################
# DECLUTTER
#############################################

def test_declutter_leaves_well_separated_labels_alone():
    assert fp.declutter([10.0, 100.0, 200.0], min_gap=15.0) == [10.0, 100.0, 200.0]


def test_declutter_pushes_overlapping_labels_apart():
    out = fp.declutter([100.0, 102.0, 104.0], min_gap=15.0)
    gaps = [b - a for a, b in zip(sorted(out), sorted(out)[1:])]
    assert all(g >= 15.0 - 1e-9 for g in gaps)


def test_declutter_preserves_order():
    """A label that swapped past its neighbour would point at the wrong line —
    worse than one sitting slightly off its own."""
    ys = [100.0, 101.0, 102.0, 103.0]
    out = fp.declutter(ys, min_gap=20.0)
    assert sorted(range(len(ys)), key=lambda i: ys[i]) == \
        sorted(range(len(out)), key=lambda i: out[i])


def test_declutter_pulls_the_block_up_when_it_overflows_the_bottom():
    out = fp.declutter([480.0, 482.0, 484.0], min_gap=20.0, lo=48.0, hi=500.0)
    assert max(out) <= 500.0 + 1e-9


def test_declutter_is_empty_for_no_labels():
    assert fp.declutter([]) == []


#############################################
# SANITIZER GUARD
#############################################

def _dompurify_allowlist():
    """The tag/attribute names DOMPurify will keep, read out of the copy NiceGUI
    actually ships. Mirrors test_rings.py — see that module for the full
    reasoning, including why runs containing ``script`` are dropped (they are
    DENY lists, and unioning them in would bless the names it strips)."""
    import pathlib

    from nicegui import ui
    src = (pathlib.Path(ui.__file__).parent / "static" / "dompurify.mjs") \
        .read_text(encoding="utf-8", errors="replace")
    names = set()
    for run in re.findall(r'(?:"[a-z][a-z0-9-]*",){19,}"[a-z][a-z0-9-]*"', src):
        tokens = set(re.findall(r'"([a-z][a-z0-9-]*)"', run))
        if "script" in tokens:
            continue
        names |= tokens
    assert len(names) > 300, "allowlist extraction found too little — bundle changed?"
    assert not ({"script", "foreignobject", "use", "animate"} & names)
    return names


#############################################
# THE OPERATOR'S CALL AND PUT COLOURS
#############################################
# Asked for by the user 2026-10-11: the panels follow the Dealer Positioning
# colours chosen in Settings -> Appearance.

_SHIPPED_RGB = {"call": "128,0,128", "put": "128,0,0", "ice": "190,248,255"}
_SHIPPED_HEX = ("#800080", "#800000", "#bef8ff", "#bf54bf", "#bf5454")


def test_no_call_or_put_colour_is_written_into_a_module():
    """Every one is derived from the palette, or the next literal would stay
    purple beside panels the operator made green."""
    import pathlib

    from pages.options import flow_parts, flow_replay, flow_view, net_prem_model, net_prem_panel
    for module in (fp, flow_parts, flow_replay, flow_view, net_prem_model, net_prem_panel):
        code = "\n".join(line for line in pathlib.Path(module.__file__)
                         .read_text(encoding="utf-8").splitlines()
                         if not line.lstrip().startswith("#")).lower()
        for name, rgb in _SHIPPED_RGB.items():
            assert rgb not in code, f"{module.__name__}: a literal {name} colour ({rgb})"
        for literal in ("#35c8ff", "#ff4d8d", "#2a76e0", "#96247a") + _SHIPPED_HEX:
            assert literal not in code, f"{module.__name__}: {literal}"


def test_the_panels_wear_the_chosen_colours(monkeypatch):
    """The colours are READ: load the modules again under a chosen pair and the
    shipped inks are nowhere in what either panel emits."""
    import importlib

    from pages.options import flow_parts, flow_view, net_prem_panel, theme
    modules = (flow_parts, flow_view, net_prem_panel)
    shipped = set(theme.FLOW_INKS.values())
    chosen = theme.flow_inks({**theme.THEME, "gamma": {
        **theme.THEME["gamma"], "call": "#00ff88", "put": "#ff6a00"}})
    assert not shipped & set(chosen.values())
    rows = [{"ts": _T0 + i * 60, "spot": 775.0, "call_prem": (i + 9) * 1e6,
             "put_prem": 12e6} for i in range(20)]
    points = {s: [(r["ts"], r["call_prem"], r["put_prem"]) for r in rows] for s in ("SPY", "QQQ")}

    def drawn():
        html, data = flow_view.panel(
            rows, [{"ts": r["ts"], "rows": [[775.0, 3e6, 2e6]]} for r in rows], "SPY", 0,
            now=_T0, uid="a")
        html2, data2 = net_prem_panel.panel(
            points, selected=["SPY"], group="all", mode="skew", baskets=(),
            groups=[{"key": "k", "label": "K", "symbols": ["SPY", "QQQ"]}], colours={},
            flow_symbols=[], spot="SPY", state="ready", now=_T0, uid="b")
        return html + flow_view.script("a", data) + html2 + net_prem_panel.script("b", data2)

    assert all(ink in drawn() for ink in shipped)
    try:
        monkeypatch.setattr(theme, "FLOW_INKS", chosen)
        for m in modules:
            importlib.reload(m)
        out = drawn()
        assert all(ink in out for ink in chosen.values())
        assert not [ink for ink in shipped if ink in out]
    finally:
        monkeypatch.undo()
        for m in modules:
            importlib.reload(m)
