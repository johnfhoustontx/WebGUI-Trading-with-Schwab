"""Tests for the Net Premium fragment and its script: what is drawn, what is said,
what a control may send, and that DOMPurify keeps all of it."""
import datetime as dt
import json
import math
import re
from zoneinfo import ZoneInfo

import pytest

from pages.options import flow_parts as parts
from pages.options import flow_replay as replay
from pages.options import gamma
from pages.options import net_prem_model as m
from pages.options import net_prem_panel as p
from pages.options.theme import FLOW_COLORS, FLOW_INKS

from test_flow_panels import _dompurify_allowlist

CT = ZoneInfo("America/Chicago")
FULL, HALF = dt.date(2026, 12, 23), dt.date(2026, 12, 24)
GROUPS = [dict(g) for g in gamma.NET_PREM_GROUPS]
KNOWN = gamma.net_prem_symbols()
COLOURS = gamma.NET_PREM_COLORS


def at(hh, mm=0, day=FULL):
    return int(dt.datetime.combine(day, dt.time(hh, mm), CT).timestamp())


def line(skews, start=None, total=100e6):
    """One reading a minute with these skews."""
    t0 = at(8, 31) if start is None else start
    return [(t0 + i * 60, total * (1 + s / 100) / 2, total * (1 - s / 100) / 2)
            for i, s in enumerate(skews)]


def session(symbols=None, n=60):
    return {s: line([20 + 10 * math.sin(i / 9 + k) for i in range(n)], total=(k + 1) * 1e6)
            for k, s in enumerate(symbols or KNOWN)}


def draw(points, selected, ghosts=(), mode="skew", spot=None):
    return p.chart(points, selected, ghosts, COLOURS, mode, spot, "np")


def panel(points, **over):
    kw = dict(selected=["$SPX", "QQQ"], group="all", mode="skew", groups=GROUPS,
              baskets=("BIG10",), colours=COLOURS, flow_symbols=KNOWN, spot="$SPX",
              state="ready", now=at(9, 31), uid="np")
    return p.panel(points, **(kw | over))


def node(html, node_id):
    """The opening tag carrying this id."""
    found = re.search(rf'<[^>]*\bid="{re.escape(node_id)}"[^>]*>', html)
    return found and found.group(0)


def words(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


# ── the chart ────────────────────────────────────────────────────────────────
def test_scale_ignores_faint_lines():
    points = {"SPY": line([10, 20, 15]), "XLC": line([99, 99, -99])}
    alone = draw({"SPY": points["SPY"]}, ["SPY"])[1]
    both = draw(points, ["SPY"], ["XLC"])[1]
    assert (both["lo"], both["hi"]) == (alone["lo"], alone["hi"]) == (0, 25)
    # ... and is clipped, by the nested box, instead of leaving the plot.
    svg = draw(points, ["SPY"], ["XLC"])[0]
    assert 'overflow="hidden"' in svg


def test_a_gap_is_not_bridged():
    a, b = line([10] * 5), line([10] * 5, start=at(8, 41))
    svg, _geom = draw({"SPY": a + b, "QQQ": line([5] * 15)}, ["SPY", "QQQ"])
    d = re.search(r'id="np-l0" d="([^"]*)"', svg).group(1)
    assert d.count("M") == 2


def test_trace_steps_add_back_up_to_the_points():
    xs, ys = [56, 57.55, 59.1, 60.65], [12.34, 300.1, 299.96, 12]
    d = parts.trace(xs, ys)
    x0, y0, steps = re.fullmatch(r"M([\d.]+) ([\d.]+)l(.*)", d).groups()
    nums = [float(v) for v in re.findall(r"-?(?:\d+\.\d+|\.\d+|\d+)", steps)]
    assert float(x0) + sum(nums[0::2]) == pytest.approx(60.65, abs=0.051)
    assert float(y0) + sum(nums[1::2]) == pytest.approx(12, abs=0.051)
    assert parts.trace([1, 2, 3], [None, 5, None]) == ""


def test_each_line_wears_its_fixed_colour_at_any_selection():
    points = session()
    for chosen in (["QQQ"], ["$SPX", "QQQ"], KNOWN[:11]):
        svg, geom = draw(points, chosen)
        i = [ln["s"] for ln in geom["lines"]].index("QQQ")
        assert f'stroke="{COLOURS["QQQ"]}"' in node(svg, f"np-l{i}")


@pytest.mark.parametrize("day,last,label", [
    (HALF, at(12, 54, HALF), "Closed 12:00"), (FULL, at(15, 19), "Closed 15:00"),
    (HALF, at(11, 59, HALF), None), (FULL, at(12, 54), None)])
def test_close_is_shaded_only_when_data_runs_past_it(day, last, label):
    n = (last - at(8, 31, day)) // 60 + 1
    svg, _geom = draw({"SPY": line([10] * n, start=at(8, 31, day))}, ["SPY"])
    assert ("Closed" in svg) == bool(label) == (parts.SHADE in svg)
    if label:
        assert label in svg


def test_end_labels_keep_order_and_do_not_overlap():
    points = {s: line([k * 0.4] * 20) for k, s in enumerate(KNOWN[:11])}
    svg, geom = draw(points, KNOWN[:11])
    ys = [float(re.search(r"translate\(0 ([\d.]+)\)", node(svg, f"np-e{i}")).group(1))
          for i in range(11)]
    # The highest value is the topmost label.
    assert ys == sorted(ys, reverse=True)
    assert min(a - b for a, b in zip(ys, ys[1:])) >= p.LABEL_GAP - 0.11
    assert all(p.PLOT[1] <= y <= p.PLOT[3] for y in ys)
    assert len(geom["lines"]) == 11


def test_no_plotted_symbol_still_draws_the_field():
    svg, geom = draw(session(["SPY", "QQQ"]), [], ["SPY", "QQQ"])
    assert node(svg, "np-g1") and not node(svg, "np-l0")
    assert p.NOTHING_PLOTTED in svg and geom["n"] == 60


def test_only_the_spotlit_line_is_heavy_and_filled():
    svg, _geom = draw(session(["SPY", "QQQ"]), ["SPY", "QQQ"], spot="QQQ")
    assert 'stroke-width="1.5"' in node(svg, "np-l0")
    assert 'stroke-width="3"' in node(svg, "np-l1")
    assert re.search(r'd="M', node(svg, "np-aup"))
    unlit, _geom = draw(session(["SPY"]), ["SPY"], spot=None)
    assert 'd=""' in node(unlit, "np-aup") and 'd=""' in node(unlit, "np-adn")


def test_the_area_stops_at_zero_on_both_sides():
    # Pixels: 100 is zero, so 60 is above it and 140 below.
    up, down = p.area([0, 10, 20, 30], [60, 60, 140, 140], 100)
    assert up.count("M") == down.count("M") == 1
    # Both meet the crossing exactly, half way between the two readings.
    assert up == "M0 60l10 0 5 40V100.0H0.0Z"
    assert down == "M15 100l5 40 10 0V100.0H15.0Z"


def test_a_gap_breaks_the_area():
    up, down = p.area([0, 10, 20, 30, 40], [60, 60, None, 60, 60], 100)
    assert up.count("Z") == 2 and down == ""


def test_a_flat_line_on_zero_has_no_area():
    assert p.area([0, 10], [100, 100], 100) == ("", "")


def test_a_ring_for_each_side_change_and_a_label_on_one():
    turn = [20] * 60 + [-20] * 60
    points = {"SPY": line(turn), "QQQ": line(turn), "IWM": line([20] * 120)}
    svg, geom = draw(points, ["SPY", "QQQ", "IWM"], spot="QQQ")
    assert node(svg, "np-o0") and node(svg, "np-o1") and not node(svg, "np-o2")
    assert re.findall(r"\w+ first (?:put|call)-led \d\d:\d\d", svg) == [
        "QQQ first put-led 09:31"]
    assert "display:none" not in node(svg, "np-ring")
    # Dollars and skew change side at the same reading.
    assert draw(points, ["SPY", "QQQ", "IWM"], mode="dollars")[1]["rings"] == geom["rings"]


def test_the_ring_label_is_hidden_when_the_spotlit_symbol_has_no_ring():
    points = {"SPY": line([20] * 60 + [-20] * 60), "IWM": line([20] * 120)}
    svg, _geom = draw(points, ["SPY", "IWM"], spot="IWM")
    assert "display:none" in node(svg, "np-ring")


def test_no_text_is_under_12():
    html, _payload = panel(session(n=120), group="indices")
    sizes = [float(v) for v in re.findall(r'font-size="([\d.]+)"', html)]
    sizes += [float(v) for v in re.findall(r"font-size:([\d.]+)px", html)]
    sizes += [float(v) for v in re.findall(r"font:[^;]*?([\d.]+)px", html)]
    assert len(sizes) > 20 and min(sizes) >= 12


# ── the board ────────────────────────────────────────────────────────────────
def test_every_published_symbol_has_one_board_row():
    html, _payload = panel(session())
    for i in range(len(KNOWN)):
        assert len(re.findall(rf'id="np-t{i}"', html)) == 1


def test_a_symbol_without_data_has_no_button():
    points = session()
    del points["XLRE"]
    html, payload = panel(points)
    i = payload["syms"].index("XLRE")
    assert node(html, f"np-t{i}") and not node(html, f"np-r{i}")
    assert "No data" in html


def test_the_board_filter_shows_one_group():
    html, payload = panel(session(), group="sectors")
    shown = {payload["syms"][int(i)] for i in re.findall(r'id="np-t(\d+)"', html)}
    assert shown == set(gamma.net_prem_group_symbols("sectors"))
    # The faint lines follow the filter; the plotted ones do not.
    assert set(payload["ghosts"]) <= shown
    assert [ln["s"] for ln in payload["lines"]] == ["$SPX", "QQQ"]


def test_plot_this_group_only_with_a_group():
    assert "Plot this group" not in panel(session())[0]
    assert "Plot this group" in panel(session(), group="megacaps")[0]


def test_an_unknown_group_shows_the_whole_board():
    html, _payload = panel(session(), group="no such group")
    assert len(re.findall(r'id="np-t\d+"', html)) == len(KNOWN)


def test_the_limit_is_stated_and_disables_the_rest():
    chosen = KNOWN[:m.MAX_PLOTTED]
    html, _payload = panel(session(), selected=chosen)
    assert f"{m.MAX_PLOTTED} plotted, the maximum" in html
    assert "disabled" not in node(html, "np-r0")
    assert "disabled" in node(html, f"np-r{m.MAX_PLOTTED}")
    few, _payload = panel(session(), selected=chosen[:-1])
    assert f"{m.MAX_PLOTTED - 1} plotted<" in few and "disabled" not in few


def test_board_bars_grow_left_for_puts_and_right_for_calls():
    html, payload = panel({"SPY": line([-40] * 12), "QQQ": line([40] * 12)})
    spy, qqq = (node(html, f"np-b{payload['syms'].index(s)}") for s in ("SPY", "QQQ"))
    assert "left:30.0%;width:20.0%" in spy and FLOW_INKS["put_fill"] in spy
    assert "left:50.0%;width:20.0%" in qqq and FLOW_INKS["call_fill"] in qqq


# ── words ────────────────────────────────────────────────────────────────────
def test_flow_link_names_the_largest_symbol_on_offer():
    points = {"$SPX": line([10] * 12, total=9e9), "QQQ": line([10] * 12, total=2e9),
              "SPY": line([10] * 12, total=1e9)}
    html, payload = panel(points, selected=["$SPX", "QQQ", "SPY"],
                          flow_symbols=["SPY", "QQQ"])
    assert payload["flow"] == "QQQ" and "Open QQQ flow" in html


def test_no_flow_link_when_none_is_on_offer():
    html, payload = panel(session(), flow_symbols=["NVDA"])
    assert payload["flow"] is None and not node(html, "np-flow")


@pytest.mark.parametrize("points,state", [
    (session(), "ready"), ({}, "ready"), ({}, "never"), ({}, "loading")])
def test_the_caveat_is_always_on_screen(points, state):
    assert parts.esc(parts.CAVEAT) in panel(points, state=state)[0]


@pytest.mark.parametrize("points", [session(), {}])
def test_never_says_traded_or_buying(points):
    text = words(panel(points)[0]).replace(parts.CAVEAT, "").lower()
    assert "premium" in text or "calls" in text
    assert not re.search(r"\b(traded|bought|sold|buying)\b", text)


def test_three_empty_states_read_differently():
    seen = {state: words(panel({}, state=state)[0]) for state in p.EMPTY}
    assert len(set(seen.values())) == 3
    assert "Loading" in seen["loading"] and "published" not in seen["loading"]
    assert "not been published" in seen["never"]
    # The board and the scale are there in each.
    for state in p.EMPTY:
        html, payload = panel({}, state=state)
        assert node(html, "np-m-dollars") and node(html, "np-f1") and payload["n"] == 0


def test_the_headline_leaves_the_basket_out():
    html, _payload = panel({"BIG10": line([10] * 12), "SPY": line([10] * 12),
                            "QQQ": line([-10] * 12)})
    assert "Calls lead in 1 of 2 symbols" in html and "Put-led: QQQ." in html


def test_figures_are_never_the_raw_call_or_put_colour():
    html, payload = panel(session())
    everything = (html + json.dumps(payload)).lower()
    for side in ("call", "put"):
        raw = FLOW_COLORS[side].lower()
        if raw != FLOW_INKS[f"{side}_fill"].lower():
            assert raw not in everything
    assert FLOW_INKS["call_fill"].lower() in everything


def test_after_the_close_the_feed_is_not_live():
    points = {"SPY": line([10] * 264, start=at(8, 31, HALF))}
    html, _payload = panel(points, now=at(12, 54, HALF))
    assert "Closed 12:00" in html and "fx-pulse" not in html


# ── size, safety ─────────────────────────────────────────────────────────────
@pytest.mark.parametrize("mode", ["skew", "dollars"])
def test_fragment_and_payload_stay_under_250_kb(mode):
    points = {s: [(at(8, 0) + i * 60, 1e6 * (k + 1) * (3 + i / 7.3 + math.sin(i / 9 + k)),
                   1e6 * (k + 1) * (4 + i / 11.7 + math.cos(i / 13 + k)))
                  for i in range(440)] for k, s in enumerate(KNOWN[:27])}
    html, payload = panel(points, selected=KNOWN[:m.MAX_PLOTTED], mode=mode)
    assert payload["f"]["board"][0] and len(payload["lines"]) == m.MAX_PLOTTED
    assert len(html.encode()) + len(p.script("np", payload).encode()) < 250_000


def test_no_replay_button_below_ten_readings():
    assert node(panel(session(n=10))[0], "np-play")
    html, payload = panel(session(n=9))
    assert not node(html, "np-play") and "f" not in payload


def test_nothing_in_the_fragment_is_a_live_region():
    html, _payload = panel(session())
    assert "aria-live" not in html
    assert not re.search(r'role="(status|alert|log|timer)"', html)


@pytest.mark.parametrize("build", [
    lambda: panel(session(n=120), group="indices")[0],
    lambda: panel({"SPY": line([20] * 264, start=at(8, 31, HALF))},
                  now=at(12, 54, HALF))[0],
    lambda: panel(session(), selected=KNOWN[:11])[0],
    lambda: panel(session(), selected=[])[0],
    lambda: panel({}, state="loading")[0]])
def test_emits_nothing_dompurify_strips(build):
    allow = _dompurify_allowlist()
    out = build()
    tags = set(re.findall(r"<([a-zA-Z][\w-]*)", out))
    attrs = {a for a in re.findall(r'\s([a-zA-Z][\w-]*)="', out)
             if not a.startswith("aria-")}           # kept by ALLOW_ARIA_ATTR
    assert not sorted(n for n in tags | attrs if n.lower() not in allow)
    assert not re.search(r"\s(?:data-|on)[\w-]+=", out)
    assert {"button", "table", "th", "style"} <= tags | attrs


# ── the script ───────────────────────────────────────────────────────────────
def data_of(js):
    return json.loads(re.search(r"D=(\{.*\});\n", js).group(1))


def test_script_has_no_placeholders_left():
    _html, payload = panel(session())
    js = p.script("np", payload)
    assert not re.findall(r"__[A-Z_]+__", js)
    for event in (p.PICK_EVENT, p.GROUP_EVENT, p.DO_EVENT, p.FLOW_EVENT,
                  replay.REPLAY_EVENT):
        assert json.dumps(event) in js


@pytest.mark.parametrize("points,over", [(session(), {"selected": []}),
                                         ({}, {"state": "loading"})])
def test_script_is_emitted_with_nothing_plotted(points, over):
    _html, payload = panel(points, **over)
    js = p.script("np", payload)
    assert p.PICK_EVENT in js and data_of(js)["syms"] == KNOWN


def test_script_data_is_json():
    _html, payload = panel(session())
    got = data_of(p.script("np", payload))
    assert got == json.loads(json.dumps(payload))
    assert got["lines"][0]["v"][-1] == payload["lines"][0]["v"][-1]


def test_a_symbol_cannot_break_out_of_the_script():
    bad = '</script>"\'\\ __PICK__ __DATA__'
    groups = [{"key": "g", "label": bad, "symbols": [bad]}]
    html, payload = panel({bad: line([10] * 12)}, groups=groups, selected=[bad], spot=bad)
    js = p.script("np", payload)
    assert "</script" not in js and data_of(js)["syms"] == [bad]
    assert "</script" not in html


def test_reduced_motion_has_its_own_branch():
    js = p.script("np", panel(session())[1])
    assert "prefers-reduced-motion: reduce" in js
    assert f"D.span/{replay.REDUCED_STEP_MIN}" in js


def test_replay_sends_on_and_off_only():
    js = p.script("np", panel(session())[1])
    sent = re.findall(rf'tell\("{replay.REPLAY_EVENT}",(.*?)\)', js)
    assert set(sent) == {"'on'", "'off'"}
    # Every other event goes out through send(), which stops the replay first.
    assert len(re.findall(r"\bemitEvent\(", js)) == 1
    assert "function send(ev,v){ stop(); tell(ev,v); }" in js
    assert set(re.findall(r"\btell\((\w+),", js)) == {"ev"}


def test_the_last_replay_step_is_the_panels_own_latest():
    points = session()
    _html, payload = panel(points)
    last = m.latest(points)
    assert payload["f"]["at"][-1] == payload["n"] - 1
    for sym, steps in zip(payload["syms"], payload["f"]["board"]):
        assert steps is None or steps[-1] == [last[sym]["skew"], last[sym]["net"]]


def test_the_chart_opens_on_the_latest_reading_on_a_phone():
    """Under its minimum width the chart scrolls sideways. The script puts it at its right
    end, where the latest reading and the line names are, after every repaint."""
    html, payload = panel(session())
    js = p.script("np", payload)
    assert 'overflow-x:auto' in node(html, "np-side")
    assert js.index("side=g('side')") < js.index("\n  place(); refocus(); resume();")
    assert f"x*side.scrollWidth/{p.VB[0]}-" in js


def test_a_replay_survives_a_repaint_that_was_already_on_its_way():
    """Measured in the harness: a repaint sent just before the click replaced the
    chart 300 ms into the replay and ended it. The new fragment carries on, and
    the old one then says nothing, or its "off" would end the hold."""
    js = p.script("np", panel(session())[1])
    assert "runs[id]={t0:t0,root:root,of:D.of}" in js
    assert "if(runs[id]&&runs[id].root===root) tell(" in js
    assert f"performance.now()-last.t0<{replay.CATCH_SEC}*1000" in js
    assert not re.search(r"__[A-Z_]+__", js)


def test_a_repaint_puts_the_latest_reading_back_before_it_binds_again():
    """An identical fragment keeps the nodes a replay was moving. Without this the
    next script took the replay's headline for the latest one: "Puts lead in 17 of
    26" over a session that calls led."""
    js = p.script("np", panel(session())[1])
    assert js.index("root.__fxHome();") < js.index("root.cloneNode(true)")
    assert "root.__fxHome=function(){ if(run) halt(); else if(g('hit')) out(); };" in js
    assert "function halt(){ cancelAnimationFrame(run.raf); run=null; words(false); rest(); }" in js


def test_a_replay_carries_on_only_in_the_panel_it_was_started_in():
    js = p.script("np", panel(session())[1])
    assert "if(other!==id) delete runs[other];" in js
    assert "last.of===D.of" in js


def test_pages_on_one_process_share_a_build():
    held, made, a, b = parts.LastFew(2), [], {"x": 1}, {"x": 1}

    def build():
        made.append(1)
        return object()

    first = held.get(a, "k", build)
    assert held.get(a, "k", build) is first
    assert held.get(b, "k", build) is not first      # equal, but another payload
    assert held.get(a, "other", build) is not first
    held.get({}, "k", build)
    assert len(made) == 4 and len(held._held) == 2


def test_pages_with_the_same_picks_share_a_panel_and_others_do_not():
    payload = {"series": {"$SPX": line([10] * 30), "SPY": line([-5] * 30)}}

    def page(sel):
        return {"sel": sel, "group": "all", "mode": "skew", "spot": None, "read": True, "note": ""}

    one = gamma.np_fragment(page(["SPY"]), payload, (), "np")
    two = gamma.np_fragment(page(["SPY"]), payload, (), "np")
    other = gamma.np_fragment(page(["$SPX"]), payload, (), "np")
    assert one[1]["lines"][0]["s"] == two[1]["lines"][0]["s"] and one[0] == two[0]
    assert other[0] != one[0] and other[1] is not one[1]
    later = {"series": {"SPY": line([-60] * 30)}}
    assert gamma.np_fragment(page(["SPY"]), later, (), "np")[0] != one[0]
