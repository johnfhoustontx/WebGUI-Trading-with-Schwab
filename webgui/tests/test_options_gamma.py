"""Tests for the Gamma page pure figure/transform builders + Tier-3 wiring.

The engine work (live chain fetch + GammaEngine compute + history grids + the
Explain/Analyze text) moved to ``services/options_svc/compute`` — see that
service's tests. The page now reads a cached snapshot from the Redis bus and
drives refresh/explain/analyze via commands, so it must import NO engine / proxy
code. The pure figure/transform builders below stay unchanged + unit-tested.
"""
import ast
import contextlib
import inspect
import json
import pathlib

import pytest

import bus_client
from pages.options import gamma, gamma_plot

GEX = {"spot": 450.0, "gex": {
    448.0: {"call": 100.0, "put": -40.0, "net": 60.0},
    450.0: {"call": 200.0, "put": -250.0, "net": -50.0},
    452.0: {"call": 30.0, "put": -10.0, "net": 20.0},
}, "strike_count": 3}


def test_bars_from_gex_filters_band_and_sorts():
    b = gamma.bars_from_gex(GEX, 450.0)
    assert b["strikes"] == [448.0, 450.0, 452.0]
    assert b["nets"] == [60.0, -50.0, 20.0]
    assert b["colors"][1] != b["colors"][0]


def test_strikes_around_fixed_count_each_side():
    # A FIXED count each side (not a ±% band) → consistent bar/cell size all day.
    strikes = [float(s) for s in range(100, 201, 5)]   # 100,105,...,200 (21 strikes)
    w = gamma.strikes_around(strikes, 150.0, n_side=3)
    assert w == [135.0, 140.0, 145.0, 150.0, 155.0, 160.0, 165.0]  # 3 ≤spot + 3 >spot
    # Lower-priced / sparse names just get what exists (smaller window, no error).
    assert gamma.strikes_around([10.0, 12.5, 15.0], 12.5, n_side=20) == [10.0, 12.5, 15.0]


def test_bars_from_gex_limits_to_n_side_window():
    big = {"spot": 150.0, "gex": {float(s): {"net": 1.0} for s in range(100, 201, 5)}}
    b = gamma.bars_from_gex(big, 150.0, n_side=2)
    assert b["strikes"] == [140.0, 145.0, 150.0, 155.0, 160.0]   # 2 each side + spot


def test_bar_yrange_empty_falls_back_to_spot_band():
    assert gamma.bar_yrange([], 450.0) == [450.0 * 0.98, 450.0 * 1.02]


# ── spot=None resilience (regression: weekend/off-hours snapshots can have
#    spot=None → the near-spot band math must not raise NoneType*float) ─────────
def test_bars_from_gex_none_spot_returns_empty():
    b = gamma.bars_from_gex(GEX, None)
    assert b == {"strikes": [], "nets": [], "colors": [], "hovers": [],
                 "projected": []}


def test_bar_yrange_none_spot_does_not_raise():
    assert isinstance(gamma.bar_yrange([], None), list)
    assert isinstance(gamma.bar_yrange([450.0], None), list)   # single strike, span 0


def test_render_no_crash_when_spot_missing():
    """Regression: a cached gamma snapshot with spot=None (e.g. market closed /
    sparse off-hours chain) must not 500 the page — the near-spot band math is
    skipped and a message is shown instead."""
    from nicegui import ui

    bus_client.reset()
    snap = {"symbol": "$SPX", "spot": None, "dte": 0,
            "views": {"GEX": {"data": {"spot": None, "strike_count": 0, "gex": {}},
                              "summary": {}, "walls": [], "flip": None, "history": []}},
            "term": {}}
    bus_client.bus().cache_set("cache:options:gamma", snap)
    with ui.card():
        gamma.render()  # must not raise


def test_heatmap_matrix_from_history():
    rows = [("09:30", 450, None, None, None, 0, {448.0: 5, 450.0: -3}),
            ("09:35", 450, None, None, None, 0, {448.0: 7, 450.0: -1})]
    m = gamma.heatmap_matrix(rows)
    assert m["x"] == ["09:30", "09:35"]
    assert 448.0 in m["y"] and 450.0 in m["y"]
    assert len(m["z"]) == len(m["y"]) and len(m["z"][0]) == 2


def test_heatmap_matrix_empty():
    assert gamma.heatmap_matrix([])["z"] == []


def test_heatmap_matrix_includes_spots():
    rows = [("09:30", 450.0, None, None, None, 0, {449.0: {"net": 5}}),
            ("09:35", 451.5, None, None, None, 0, {449.0: {"net": 7}})]
    assert gamma.heatmap_matrix(rows)["spots"] == [450.0, 451.5]


def test_strike_step_uses_median_gap_not_min():
    # Mixed spacing (fine strikes near money among coarser ones): the row height
    # must be the MEDIAN gap (2.5) so cells fill the panel, NOT the min (1.0)
    # which leaves thin rows + dead space (the QCOM/SPCX bug).
    strikes = [100.0, 101.0, 102.0, 104.5, 107.0, 109.5, 112.0]  # gaps: 1,1,2.5,2.5,2.5,2.5
    assert gamma._strike_step(strikes) == 2.5
    assert gamma._strike_step([100.0, 105.0, 110.0]) == 5.0       # uniform → that gap
    assert gamma._strike_step([100.0]) == 1.0                     # no gaps → fallback


def test_uniform_strike_grid_leaves_an_even_ladder_alone():
    """The common case ($SPX/SPY/QQQ/IWM/AMD all quote one spacing): no resampling,
    and the SAME objects back so an even chain pays nothing for the check."""
    strikes = [100.0, 105.0, 110.0, 115.0]
    z = [[1.0], [2.0], [3.0], [4.0]]
    out_s, out_z = gamma.uniform_strike_grid(strikes, z)
    assert out_s is strikes and out_z is z


def test_uniform_strike_grid_fills_a_mixed_ladder():
    """$NDX's shape: 5-wide near the money among 10-wide. The gap must be filled to
    the FINEST spacing, real strikes must survive untouched, and the inserted row
    must be the linear midpoint of its neighbours."""
    strikes = [100.0, 105.0, 110.0, 120.0]      # 5, 5, then a 10 gap
    z = [[10.0], [20.0], [30.0], [50.0]]
    out_s, out_z = gamma.uniform_strike_grid(strikes, z)
    assert out_s == [100.0, 105.0, 110.0, 115.0, 120.0]
    assert [r[0] for r in out_z] == [10.0, 20.0, 30.0, 40.0, 50.0]


def test_uniform_strike_grid_keeps_genuine_holes_as_holes():
    """An inserted row bracketed by a missing sample stays None — the fill smooths
    the LADDER, it must not invent data across a real gap in the series."""
    strikes = [100.0, 105.0, 115.0]
    z = [[1.0, 1.0], [2.0, None], [3.0, 3.0]]
    out_s, out_z = gamma.uniform_strike_grid(strikes, z)
    assert out_s == [100.0, 105.0, 110.0, 115.0]
    assert out_z[2][0] == pytest.approx(2.5)   # interpolated where both sides exist
    assert out_z[2][1] is None                 # neighbour missing → still missing


def test_uniform_strike_grid_refuses_to_explode_the_row_count():
    """One stray odd strike among round ones must not resample the window into
    thousands of rows — past the cap the ladder is left alone."""
    strikes = [0.0, 0.5] + [float(i) for i in range(100, 1000, 100)]
    z = [[1.0] for _ in strikes]
    out_s, out_z = gamma.uniform_strike_grid(strikes, z)
    assert out_s is strikes and out_z is z


def test_union_range_includes_values_with_padding():
    # Spot path 470..510 falls outside a [498, 512] strike window; the unioned
    # range must cover the full path so the heatmap price line isn't clipped.
    lo, hi = gamma.union_range([498.0, 512.0], [505.0, 470.0, 509.0])
    assert lo <= 470.0 and hi >= 512.0


def test_union_range_noop_without_values():
    assert gamma.union_range([498.0, 512.0], []) == [498.0, 512.0]
    assert gamma.union_range([498.0, 512.0], [None, "x"]) == [498.0, 512.0]


def test_heatmap_matrix_extracts_net_from_cell_dicts():
    # gex_history grids map strike -> {call, put, net}; z must be the net number.
    rows = [("09:30", 450, None, None, None, 0,
             {740.0: {"call": 1, "put": -3, "net": -2},
              9999.0: {"call": 0, "put": 0, "net": 0}})]
    m = gamma.heatmap_matrix(rows)
    assert 740.0 in m["y"]
    assert 9999.0 not in m["y"]          # all-zero-net strike filtered out
    assert m["z"][0][0] == -2            # net extracted, not the dict


def test_heatmap_matrix_formats_epoch_ts():
    rows = [(1718370600, 450, None, None, None, 0, {448.0: 5})]
    x = gamma.heatmap_matrix(rows)["x"][0]
    assert isinstance(x, str) and ":" in x


def test_summary_text_keeps_net_and_flip_drops_spot_and_strikes():
    txt = gamma.summary_text({"spot": 450.0, "flip": 449.5, "net_total": 1234.0,
                              "strike_count": 3}, "GEX")
    assert "GEX" in txt and "449.5" in txt and "1,234" in txt   # flip + net kept
    assert "spot" not in txt and "strikes" not in txt           # low-value, dropped
    assert "450.00" not in txt                                  # spot value gone


def test_dex_hedge_suffix_variants():
    s = gamma.dex_hedge_suffix({"net_delta_0dte": 10, "projected_net_delta_close": 5,
                                "hedge_pressure": -5})
    assert "Net Δ 10" in s and "hedge -5" in s
    assert gamma.dex_hedge_suffix({"hedge_pressure": None}) == "hedge n/a (nearest expiry not 0-DTE)"
    assert gamma.dex_hedge_suffix(None).startswith("hedge n/a")


# ── Tier-3 wiring (Task 2.6d) ────────────────────────────────────────────────
def test_refloat_keys_casts_string_keys_to_float():
    out = gamma._refloat_keys({"448.0": {"net": 1}, "450.0": {"net": -2}})
    assert set(out) == {448.0, 450.0}
    assert all(isinstance(k, float) for k in out)
    assert out[448.0] == {"net": 1}


def test_refloat_keys_idempotent_and_tolerant():
    # Already-float keys pass through; non-castable keys are kept as-is.
    assert gamma._refloat_keys({450.0: 1}) == {450.0: 1}
    assert gamma._refloat_keys({"x": 1}) == {"x": 1}
    assert gamma._refloat_keys(None) == {}


def test_json_roundtrip_then_refloat_reproduces_bars():
    """A JSON round-trip stringifies float keys; re-floating restores correct bars.

    Proves the page's normalization keeps the pure ``bars_from_gex`` builder
    working over a Redis-stored (JSON) snapshot."""
    data = {"spot": 450.0, "gex": {
        448.0: {"call": 100.0, "put": -40.0, "net": 60.0},
        450.0: {"call": 200.0, "put": -250.0, "net": -50.0},
        452.0: {"call": 30.0, "put": -10.0, "net": 20.0},
    }}
    reloaded = json.loads(json.dumps(data))           # float keys -> strings
    assert all(isinstance(k, str) for k in reloaded["gex"])  # confirm stringified
    fixed = {"spot": reloaded["spot"], "gex": gamma._refloat_keys(reloaded["gex"])}
    b = gamma.bars_from_gex(fixed, 450.0)
    assert b["strikes"] == [448.0, 450.0, 452.0]      # numeric, sorted, in range
    assert b["nets"] == [60.0, -50.0, 20.0]


# ── labels, strike ranges and the line marks ──────────────────────────────────
def test_view_label_renames_gex_and_dex():
    assert gamma._view_label("GEX") == "Gamma"
    assert gamma._view_label("DEX") == "Delta"
    assert gamma._view_label("Charm") == "Charm"
    assert gamma._view_label("Open Interest") == "Open Interest"


def test_line_annotations_label_spot_flip_and_call_put_walls():
    anns = gamma.line_annotations(450.0, 449.0, [455.0, 445.0])
    texts = [a["text"] for a in anns]
    assert any(t.startswith("Spot") for t in texts)
    assert any("Gamma flip" in t for t in texts)
    assert any("Call wall" in t for t in texts)   # 455 >= spot
    assert any("Put wall" in t for t in texts)    # 445 < spot


def test_darker_returns_a_darker_hex():
    assert gamma._darker("#66bb6a") != "#66bb6a"
    assert gamma._darker("#66bb6a").startswith("#") and len(gamma._darker("#66bb6a")) == 7


def test_heat_colorscale_runs_maroon_and_purple_with_transparent_zero():
    # Diverging scale: zero (stop 0.50) fades to transparent so the wash behind
    # shows through; put-heavy (negative) ends in maroon, call-heavy (positive)
    # in purple, each through its low colour next to zero (2026-10-28).
    mid = next(s for s in gamma.HEAT_STOPS if s[0] == 0.50)
    assert mid[1] in ("rgba(0,0,0,0.0)", "rgba(0,0,0,0)")
    assert "128,0,0," in gamma.HEAT_STOPS[0][1]           # most-negative → maroon
    assert "128,0,128," in gamma.HEAT_STOPS[-1][1]        # most-positive → purple
    assert any("191,84,84," in s[1] for s in gamma.HEAT_STOPS)    # put low
    assert any("191,84,191," in s[1] for s in gamma.HEAT_STOPS)   # call low


# ── the colours are the operator's (Settings -> Appearance) ──────────────────
# Asked for by the user 2026-10-11. ``palette`` is every colour the page derives
# from the four an operator can choose; the module's constants are its output
# for the running theme, resolved once at import like the rest of the theme.

_CHOSEN = {"put": "#ff6a00", "put_low": "#5a2200",
           "call": "#00ff88", "call_low": "#0a4020"}


def test_palette_at_the_shipped_colours():
    from pages.options import theme
    pal = gamma.palette(theme.gamma_colors(theme._DEFAULTS))
    assert (pal["pos"], pal["neg"]) == ("#800080", "#800000")
    assert pal["stops"][0] == [0.00, "rgba(128,0,0,0.98)"]
    assert pal["stops"][-1] == [1.00, "rgba(128,0,128,0.98)"]
    # The well's ground is each main colour, mostly see-through.
    assert pal["well_valley"] == "rgba(128,0,128,0.26)"
    assert pal["well_hill"] == "rgba(128,0,0,0.26)"


def test_palette_follows_every_chosen_colour():
    pal = gamma.palette(_CHOSEN)
    assert (pal["pos"], pal["neg"]) == ("#00ff88", "#ff6a00")
    ramp = " ".join(colour for _pos, colour in pal["stops"])
    for rgb in ("255,106,0", "90,34,0", "10,64,32", "0,255,136"):
        assert rgb in ramp
    # Everything drawn in "the call colour" or "the put colour" moves with it.
    assert pal["well_valley"].startswith("rgba(0,255,136,")
    assert pal["well_hill"].startswith("rgba(255,106,0,")
    for key in ("contour_above", "ridge_above"):
        assert pal[key] != gamma.palette(
            dict(_CHOSEN, call="#800080"))[key], f"{key} ignores the call colour"
    for key in ("contour_below", "ridge_below"):
        assert pal[key] != gamma.palette(
            dict(_CHOSEN, put="#800000"))[key], f"{key} ignores the put colour"


def test_a_contour_is_a_pale_tint_and_a_ridge_fill_a_dark_one():
    """Whatever colour is chosen: a line that reads over its own colour, and a
    fill dark enough for the bright ridge line to stand on."""
    def rgb(colour):
        return [int(v) for v in colour[5:-1].split(",")[:3]]
    pal = gamma.palette(_CHOSEN)
    assert all(a >= b for a, b in zip(rgb(pal["contour_above"]), (0, 255, 136)))
    assert all(a <= b for a, b in zip(rgb(pal["ridge_above"]), (0, 255, 136)))
    assert all(a >= b for a, b in zip(rgb(pal["contour_below"]), (255, 106, 0)))
    assert all(a <= b for a, b in zip(rgb(pal["ridge_below"]), (255, 106, 0)))


def _channels(colour):
    return [int(colour[i:i + 2], 16) for i in (1, 3, 5)]


def test_the_wash_behind_the_heat_map_follows_the_low_colours():
    """Seen in the harness 2026-10-11: with green calls the plot still had a
    blue cast at the top. The wash is a dark tint of each side's low colour,
    for the shipped colours too: the plasma lows' hand-tuned wash went with
    them on 2026-10-28."""
    from pages.options import theme
    shipped = gamma.palette(theme.gamma_colors(None))["wash"]
    assert shipped == [[0.00, "#3a2140"], [0.46, "#311e38"],
                       [0.62, "#311e22"], [1.00, "#382025"]]
    assert not hasattr(gamma, "_WASH_SHIPPED")
    wash = gamma.palette(_CHOSEN)["wash"]
    assert [pos for pos, _c in wash] == [0.00, 0.46, 0.62, 1.00]
    top, bottom = _channels(wash[0][1]), _channels(wash[-1][1])
    assert top[1] > top[0] and top[1] > top[2]             # call side: green
    assert bottom[0] > bottom[1] and bottom[0] > bottom[2]  # put side: orange
    assert max(top + bottom) < 90, "a wash is dim, or quiet strikes read as data"


def test_the_page_reads_its_colours_from_the_theme(monkeypatch):
    """The value is READ, not merely equal: change the theme, load the module
    again, and every constant moves. Loaded back afterwards, so the rest of the
    suite sees the shipped colours."""
    import copy
    import importlib

    from pages.options import theme
    chosen = copy.deepcopy(theme._DEFAULTS)
    chosen["gamma"].update(_CHOSEN)
    try:
        monkeypatch.setattr(theme, "THEME", chosen)
        importlib.reload(gamma)
        assert (gamma.POS_COLOR, gamma.NEG_COLOR) == ("#00ff88", "#ff6a00")
        assert gamma.CALL_WALL_COLOR == "#00ff88" and gamma.PUT_WALL_COLOR == "#ff6a00"
        assert gamma.HEDGE_BUY_COLOR == "#00ff88" and gamma.HEDGE_SELL_COLOR == "#ff6a00"
        assert gamma.HEAT_STOPS == gamma.palette(_CHOSEN)["stops"]
        assert gamma.WELL_VALLEY_FILL.startswith("rgba(0,255,136,")
        assert gamma.RIDGE_BELOW_FILL == gamma.palette(_CHOSEN)["ridge_below"]
        assert gamma.CONTOUR_ABOVE_COLOR == gamma.palette(_CHOSEN)["contour_above"]
        assert gamma._wash_background()["stops"] == gamma.palette(_CHOSEN)["wash"]
        # The bars wear the MAIN colours (the user, 2026-11-14).
        assert set(gamma.bars_from_gex(SIDED, 100.0)["colors"]) <= {"#00ff88", "#ff6a00"}
        assert (gamma.BAR_POS_COLOR, gamma.BAR_NEG_COLOR) == ("#00ff88", "#ff6a00")
    finally:
        monkeypatch.undo()
        importlib.reload(gamma)
    assert (gamma.POS_COLOR, gamma.NEG_COLOR) == ("#800080", "#800000")


def test_heat_colorscale_stops_are_ordered_and_symmetric_about_zero():
    pos = [s[0] for s in gamma.HEAT_STOPS]
    assert pos == sorted(pos)                             # Highcharts requires ascending
    assert pos[0] == 0.0 and pos[-1] == 1.0
    # Symmetric: every stop has a mirror the same distance the other side of 0.50,
    # so a net of +x and -x are equally saturated.
    assert {round(1.0 - p, 6) for p in pos} == {round(p, 6) for p in pos}


def test_heat_colorscale_saves_the_main_colours_for_the_extremes():
    # The design shapes colour position by pow(a, 1.7), so most of the field
    # grades through the low colours and only the cores reach the main ones.
    # Mirror that by keeping the main colours out past 0.85 / under 0.15.
    main_pos = [s[0] for s in gamma.HEAT_STOPS
                if "128,0,128," in s[1] or "128,0,0," in s[1]]
    assert main_pos and all(p >= 0.85 or p <= 0.15 for p in main_pos)


def test_wash_background_is_a_vertical_call_to_put_gradient():
    wash = gamma._wash_background()
    lg = wash["linearGradient"]
    # Vertical: same x, top-to-bottom y.
    assert lg["x1"] == lg["x2"] and lg["y1"] == 0 and lg["y2"] == 1
    stops = wash["stops"]
    top, bottom = _channels(stops[0][1]), _channels(stops[-1][1])
    assert top[2] > top[1]                    # call side (purple) at the top
    assert bottom[0] > bottom[2]              # put side (maroon) at the bottom
    assert [s[0] for s in stops] == sorted(s[0] for s in stops)


def test_spot_line_is_off_white():
    assert gamma.PRICE_LINE.lower() in ("#f5f5f5", "#ffffff", "#fafafa")


def test_robust_zmax_ignores_none_and_returns_positive():
    z = [[None, 5], [-3, None], [200, 1]]
    zmax = gamma._robust_zmax(z)
    assert zmax is not None and zmax > 0
    assert gamma._robust_zmax([[None], []]) is None


def test_render_callable():
    assert callable(gamma.render)


def test_render_view_updates_in_place_not_clear():
    """Regression: the flicker fix means _render_view must NOT tear down the
    Plotly elements every repaint. It should update figures in place and must not
    call chart_box.clear()/heatmap_box.clear() (which rebuilt the canvas)."""
    src = inspect.getsource(gamma.render)
    assert src.count("plot_kit.set_figure(") == 3    # redrawn in place, no teardown
    assert "chart_box.clear()" not in src   # never tear down the whole panel/messages
    assert "heatmap_box.clear()" not in src
    assert "_STRIKE_HEAT_SPLIT" in src   # the configured strike/heatmap split is wired
    # The fixed-window y-range is wired. Since 2026-10-09 render reaches it through
    # heat_yrange (one range for both panels, in either frame), so both links of
    # that chain are checked: render calls heat_yrange, and heat_yrange is built
    # on bar_yrange.
    assert "heat_yrange(" in src
    assert "bar_yrange" in inspect.getsource(gamma.heat_yrange)


def test_big_gamma_snapshot_read_is_off_loop():
    """Perf regression (P5): the ~14 MB cache:options:gamma snapshot must be read
    OFF the event loop via run.io_bound — in the version-gated repaint AND the
    initial page-build read — while the cheap :ver probes stay ON the loop.

    Guards: the version compare is still done from read_versions/read_version (the
    tiny :ver counters, never wrapped), the big payload GET+parse goes through
    run.io_bound, and an in-flight ("fetching") guard prevents a slow read from
    stacking across the 2 s poll ticks."""
    src = inspect.getsource(gamma.render)
    # The big-payload read is moved off-loop. (``_snap_view`` is the view name
    # resolved once at page build — the shared key, or a pinned symbol's own
    # published one; see snapshot_view.)
    # (``read_shared``: one parse per version for every tab, audit PF-07.)
    # Timed since 2026-11-15 (gamma_timing): the read itself is unchanged.
    flat = " ".join(src.split())
    assert 'run.io_bound( clock.timed("snap", bus_client.read_shared), _snap_view)' in flat
    # The cheap version probes are NOT wrapped (still a plain synchronous call).
    # The literal list moved out to the pure ``polled_views`` when the pinned
    # screens stopped probing keys they draw nothing from; the property this
    # test is about — plain synchronous call, never run.io_bound — is unchanged.
    assert "read_versions(_poll_views)" in src
    assert "run.io_bound(bus_client.read_versions" not in src
    # The repaint/poll became async + are guarded against a dead client.
    assert "async def _maybe_repaint" in src
    assert "async def _poll" in src
    assert "@guard_async" in src
    # Re-entrancy: a poll must not fire a second big read while one is in flight.
    assert 'state.get("fetching")' in src
    # Version-gating preserved: only fetch when the version actually changed.
    assert 'version == seen["gamma"]' in src


def test_render_syncs_symbol_and_guards_foreign_snapshots():
    """Regression: the dropdown must sync to the cached snapshot's symbol on build,
    and a repaint must ignore a snapshot whose symbol != the selected one — so a
    refresh (or the service's $SPX startup publish) can't revert the displayed
    symbol."""
    src = inspect.getsource(gamma.render)
    assert "_set_symbol" in src                       # dropdown synced to cache symbol
    assert "on_value_change(lambda e: _on_symbol_change" in src   # select → refresh
    # repaint guard: snapshot symbol must match the current dropdown
    assert 'snap.get("symbol")' in src and "_current_symbol()" in src


def test_page_imports_no_engine_or_proxy():
    """Regression: the Tier-3 page must not pull in engine / proxy code."""
    for attr in ("proxy", "gamma_tool", "gex_history_db", "html_render",
                 "regime_filter", "OPTIONS_SCANNER", "sys"):
        assert not hasattr(gamma, attr), f"gamma.py still references {attr}"
    src = inspect.getsource(gamma)
    for forbidden in ("gamma_tool", "gex_history_db", "html_render",
                      "regime_filter", "import proxy", "OPTIONS_SCANNER"):
        assert forbidden not in src, f"gamma.py must not reference {forbidden!r}"


def test_render_graceful_empty_cache():
    """render() must paint without crashing when the bus cache is empty (service
    cold) — the Tier-3 graceful-empty path."""
    from nicegui import ui

    bus_client.reset()  # fresh empty fakeredis cache (no service writes)
    assert bus_client.read("options:gamma") is None  # confirm empty
    with ui.card():
        gamma.render()  # must not raise


def test_symbol_options_default_present_and_first():
    out = gamma.symbol_options({"symbols": ["SPY", "$SPX", "NVDA"]})
    assert out[0] == "$SPX"          # $SPX always first
    assert out == ["$SPX", "SPY", "NVDA"]


def test_symbol_options_cold_fallback():
    assert gamma.symbol_options(None) == ["$SPX", "SPY", "QQQ"]
    assert gamma.symbol_options({}) == ["$SPX", "SPY", "QQQ"]


def test_symbol_options_injects_missing_default():
    out = gamma.symbol_options({"symbols": ["SPY", "QQQ"]})
    assert out[0] == "$SPX"
    assert "SPY" in out and "QQQ" in out


# ── Phase 3c: dynamic colors palette-mapped + panel flex as runtime arbitrary class ──
def test_status_color_class_maps_collector_states():
    from pages.options import gamma as g
    assert g.status_color_class("green") == "text-[green]"
    assert g.status_color_class("red") == "text-[red]"
    assert g.status_color_class("gray") == "text-[gray]"
    assert g.status_color_class("#c48b00") == "text-[#c48b00]"
    assert g.status_color_class("") == "text-[#666666]"     # fallback (also the compute default)


def test_flex_class_builds_arbitrary_value():
    from pages.options import gamma as g
    assert g.flex_class(0.5) == "flex-[0.5_1_0%]"
    assert g.flex_class(1) == "flex-[1_1_0%]"
    assert g.flex_class(0, grow2=0, basis="0px") == "flex-[0_0_0px]"


def test_the_panels_are_created_at_the_split_they_are_shown_at():
    """The heatmap is created once and never rebuilt, so its width is whatever
    its column was when it mounted. The columns were created 50/50 and moved to
    the 40/60 split on the first paint, and that move relied on a reflow that
    did not always land: the heatmap stayed half the row wide, short of the
    right edge, until the window was resized (2026-10-22). Created at the split
    itself, the first paint changes no width and there is nothing to catch."""
    from pages.options import gamma as g
    bar_w, heat_w = g._STRIKE_HEAT_SPLIT
    assert g._INIT_FLEX == {"chart": g.flex_class(bar_w), "heat": g.flex_class(heat_w)}
    src = inspect.getsource(g.render)
    assert 'ui.column().classes(f"min-w-0 {_INIT_FLEX[\'chart\']}")' in src
    assert 'ui.column().classes(f"min-w-0 {_INIT_FLEX[\'heat\']}")' in src
    assert "flex_cur = dict(_INIT_FLEX)" in src


def test_history_dates_distinct_newest_first():
    from pages.options import gamma as g
    payload = {"briefings": [
        {"date": "2026-07-08", "slot": "close"},
        {"date": "2026-07-08", "slot": "open"},
        {"date": "2026-07-02", "slot": "adhoc-1842"},
    ]}
    assert g.history_dates(payload) == ["2026-07-08", "2026-07-02"]  # distinct, order kept
    assert g.history_dates(None) == []
    assert g.history_dates({"briefings": []}) == []


def test_flow_summary_text_variants():
    from pages.options import gamma as g
    assert "No flow data" in g.flow_summary_text([])
    assert "not collected yet" in g.flow_summary_text(
        [{"ts": 1, "spot": 1, "call_prem": None, "put_prem": None}])
    s = g.flow_summary_text(
        [{"ts": 1, "spot": 1, "call_vol": 10, "put_vol": 5, "call_prem": 3.0e6, "put_prem": 1.0e6}])
    assert "$3.00M" in s and "$1.00M" in s and "$+2.00M" in s


def test_strike_heat_split_constant():
    """The shipped split is 25/75 (60% before 2026-10-25): the heatmap takes
    three quarters of the row, the bars the rest."""
    assert gamma._STRIKE_HEAT_SPLIT == (0.25, 0.75)


def test_the_strike_heat_split_is_read_from_the_config(monkeypatch):
    """``[layout] heat_share`` sets the split. Read at import, so the proof
    reloads the page module with the accessor patched, then loads it back."""
    import importlib

    from shared import gamma_heat_config
    try:
        monkeypatch.setattr(gamma_heat_config, "heat_share", lambda: 0.6)
        importlib.reload(gamma)
        assert gamma._STRIKE_HEAT_SPLIT == (0.4, 0.6)
        assert gamma._INIT_FLEX == {"chart": "flex-[0.4_1_0%]",
                                    "heat": "flex-[0.6_1_0%]"}
    finally:
        monkeypatch.undo()
        importlib.reload(gamma)
    assert gamma._STRIKE_HEAT_SPLIT == (0.25, 0.75)


def test_status_strip_text_combines_sources():
    s = gamma.status_strip_text({"last_scan": "1:00 PM", "next_scan": "1:01 PM"},
                                "spot 5,400.00", 75)
    assert "Last scan 1:00 PM" in s
    assert "Next scan 1:01 PM" in s
    assert "Next refresh 1:15" in s
    assert "spot 5,400.00" in s


def test_status_strip_text_defensive():
    s = gamma.status_strip_text(None, "", 0)
    assert "Last scan —" in s and "Next scan —" in s and "Next refresh 0:00" in s


def test_status_strip_text_leads_with_the_named_session():
    """E3: Cboe's vocabulary (GTH/Regular/Curb/Closed), so sparse 07:00 data has
    a visible explanation instead of looking like a broken collector."""
    s = gamma.status_strip_text({"session": "GTH", "last_scan": "3:20 PM",
                                 "next_scan": "8:00 AM"}, "", None)
    assert s.startswith("Session GTH")
    assert "Last scan 3:20 PM" in s


def test_status_strip_text_omits_an_unknown_session():
    """A payload cached before the field existed (or a degraded view, which
    reports "") must not render a bogus 'Session —'."""
    for st in ({"last_scan": "1:00 PM"}, {"session": "", "last_scan": "1:00 PM"}):
        s = gamma.status_strip_text(st, "", None)
        assert "Session" not in s
        assert s.startswith("Last scan 1:00 PM")
# --- Call/Put wall lines extended across the heatmap ---


def test_walls_are_coloured_by_side_and_match_the_field():
    # The design colour-codes each wall to its side, so a wall line reads as the
    # same thing as the cells it sits among: call-heavy cyan, put-heavy magenta.
    by_value = {pl["value"]: pl
                for pl in gamma.wall_plot_lines(450.0, [455.0, 445.0])}
    assert by_value[455.0]["color"] == gamma.CALL_WALL_COLOR
    assert by_value[445.0]["color"] == gamma.PUT_WALL_COLOR
    assert gamma.CALL_WALL_COLOR != gamma.PUT_WALL_COLOR
    # Wall colours ARE the bar colours — one instrument, read two ways.
    assert (gamma.CALL_WALL_COLOR, gamma.PUT_WALL_COLOR) == (gamma.POS_COLOR,
                                                             gamma.NEG_COLOR)
    # ...and the bar panel labels them the same way.
    anns = {a["value"]: a["color"] for a in gamma.line_annotations(450.0, None,
                                                                   [455.0, 445.0])}
    assert anns[455.0] == gamma.CALL_WALL_COLOR
    assert anns[445.0] == gamma.PUT_WALL_COLOR


def test_the_four_level_colours_stay_mutually_distinct():
    # Sided walls (cyan/magenta), gamma flip, projected flip. FLIP_COLOR moved off
    # #42a5f5 precisely because it collided with the call ramp's #2a76e0 — so this
    # also guards it from drifting back into the palette.
    levels = {gamma.CALL_WALL_COLOR, gamma.PUT_WALL_COLOR, gamma.FLIP_COLOR,
              gamma.PROJ_FLIP_COLOR}
    assert len(levels) == 4
    ramp = " ".join(s[1] for s in gamma.HEAT_STOPS)
    for c in (gamma.FLIP_COLOR, gamma.PROJ_FLIP_COLOR):
        r, g, b = (int(c.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
        assert f"{r},{g},{b}" not in ramp


def test_bars_wear_the_main_colours_as_the_walls_do():
    """The user, 2026-11-14: the by-strike bars take the Put and Call colours
    on every tab (Put low and Call low from 2026-10-28 until then). The walls
    and the hedge panel wear the same pair."""
    b = gamma.bars_from_gex(GEX, 450.0)
    assert set(b["colors"]) <= {gamma.BAR_POS_COLOR, gamma.BAR_NEG_COLOR}
    assert gamma.BAR_POS_COLOR.lower() == "#800080"     # call
    assert gamma.BAR_NEG_COLOR.lower() == "#800000"     # put
    assert (gamma.BAR_POS_COLOR, gamma.BAR_NEG_COLOR) == (gamma.POS_COLOR, gamma.NEG_COLOR)
    assert gamma.POS_COLOR.lower() == "#800080"         # call
    assert gamma.NEG_COLOR.lower() == "#800000"         # put
    assert (gamma.CALL_WALL_COLOR, gamma.PUT_WALL_COLOR) == (gamma.POS_COLOR, gamma.NEG_COLOR)
    assert (gamma.HEDGE_BUY_COLOR, gamma.HEDGE_SELL_COLOR) == (gamma.POS_COLOR, gamma.NEG_COLOR)


# --- 3D bevel + glow (the reference design's rail bars) ---

def test_composite_flattens_an_overlay_over_the_base():
    # White at full alpha is white; black at full alpha is black; alpha 0 is a no-op.
    assert gamma._composite("#35c8ff", 255, 1.0) == "#ffffff"
    assert gamma._composite("#35c8ff", 0, 1.0) == "#000000"
    assert gamma._composite("#35c8ff", 255, 0.0) == "#35c8ff"
    # Half-white lightens every channel toward 255.
    mid = gamma._composite("#35c8ff", 255, 0.5)
    r, g, b = (int(mid.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    assert (r, g, b) > (0x35, 0xc8, 0xff - 1)


# --- Intraday level-movement tracks on the heatmap (toggleable) ---


# --- Spot overlay style: line / candles / OHLC ---

def test_ohlc_bars_buckets_samples_with_carried_open():
    # Spot is a 1-min POINT SAMPLE, not a bar. Bars are built the standard way for a
    # sampled series: open = the PREVIOUS bar's close, so bars are contiguous and a
    # 1-min bar still has a body instead of a degenerate O==H==L==C dash.
    bars = gamma.ohlc_bars([10.0, 12.0, 11.0, 9.0, 13.0, 14.0], 3)
    assert bars[0] == [1, 10.0, 12.0, 10.0, 11.0]      # x = bucket centre column
    assert bars[1] == [4, 11.0, 14.0, 9.0, 14.0]       # open carried; low spans it


def test_ohlc_bars_one_minute_interval_still_has_a_body():
    bars = gamma.ohlc_bars([10.0, 11.0, 10.5], 1)
    assert [b[0] for b in bars] == [0, 1, 2]
    assert bars[0] == [0, 10.0, 10.0, 10.0, 10.0]      # first bar has no prior close
    assert bars[1] == [1, 10.0, 11.0, 10.0, 11.0]      # carried open -> real body


def test_ohlc_bars_skips_gaps_and_is_defensive():
    assert gamma.ohlc_bars([], 5) == []
    assert gamma.ohlc_bars(None, 5) == []
    assert gamma.ohlc_bars([1.0, 2.0], 0) == []        # no div-by-zero
    # A None sample is skipped, not read as 0 (which would spike the low).
    assert gamma.ohlc_bars([10.0, None, 12.0], 3) == [[1, 10.0, 12.0, 10.0, 12.0]]
    assert gamma.ohlc_bars([None, None], 2) == []      # no usable sample -> no bar


# --- Net Prem view ---------------------------------------------------------
# The payload is DELIBERATELY loose (NetPremiumSnapshot.series is typed `dict`),
# so these builders must be TOTAL: a malformed row skips that point, a malformed
# symbol skips that series, and everything else still renders. A bare row[1]
# would raise IndexError and 500 the whole Dealer Positioning page.

_T1, _T2, _T3 = 1_700_000_000, 1_700_000_060, 1_700_000_120


def _np_series():
    """Two symbols on a STAGGERED clock -- SPY starts a minute late, so the union
    x-axis is the only thing that keeps them aligned."""
    return {
        "QQQ": [[_T1, 3.0e6, 1.0e6], [_T2, 4.0e6, 1.0e6], [_T3, 5.0e6, 1.0e6]],
        "SPY": [[_T2, 1.0e6, 5.0e6], [_T3, 1.0e6, 9.0e6]],
    }


def test_net_prem_symbols_is_every_group_member_in_group_order():
    syms = gamma.net_prem_symbols()
    assert syms[:3] == ["$SPX", "$NDX", "BIG10"]
    assert syms[-1] == "AMD"
    assert len(syms) == len(set(syms)) == 28
    # Flat list == the concatenation of the group tuples.
    flat = [s for g in gamma.NET_PREM_GROUPS for s in g["symbols"]]
    assert syms == flat


def test_net_prem_groups_match_the_service():
    """Both tiers must show the same Net Prem groups.

    The duplication is now GONE: the page and ``options_svc/net_premium.GROUPS``
    both read ``config/symbols.toml`` through ``shared.symbols``, so they cannot
    drift. This test used to AST-parse the ``GROUPS`` literal out of the service
    file without importing it (the tier rule forbids importing ``services.*``,
    not reading the file) - and that pin broke the moment the constant stopped
    being a literal, exactly as the sibling window test below records happening
    when the GEX window moved into the shared calendar. Pin against the shared
    source itself instead.
    """
    from shared import symbols as shared_symbols

    assert gamma.NET_PREM_GROUPS == shared_symbols.netprem_groups()
    # Non-vacuity: the real groups, not an empty default.
    assert [g["key"] for g in gamma.NET_PREM_GROUPS] ==         ["indices", "sectors", "megacaps"]


def test_net_prem_collection_window_matches_the_scheduler():
    """The staleness gate's window duplicates the scheduler's GEX collection
    window, and only agreement makes the gate honest.

    If the service window ever NARROWS, the page raises a daily false STALE —
    exactly the cry-wolf outcome net_prem_status_text exists to avoid, which
    would poison the one diagnostic this view adds. If it WIDENS, the page goes
    blind during the extra minutes instead. The GEX start has already moved once
    (08:30 -> 08:00), so this is a live risk, not a hypothetical.

    The duplication is now GONE: both the page and options_svc's scheduler read
    the window from ``shared.market_calendar`` (backed by ``config/sessions.toml``),
    so they cannot drift. This test used to AST-parse ``_GEX_START``/``_GEX_STOP``
    literals out of the service file; those constants no longer exist, and the
    literal-parsing pin broke the moment the source of truth moved. Pin against
    the shared calendar itself instead.
    """
    from shared import market_calendar as mc
    open_t, close_t = mc.window_bounds("collection")
    assert gamma._NP_WINDOW_OPEN == (open_t.hour, open_t.minute)
    assert gamma._NP_WINDOW_CLOSE == (close_t.hour, close_t.minute)
    # Non-vacuity: these are the real collection bounds, not an empty default.
    assert gamma._NP_WINDOW_OPEN < gamma._NP_WINDOW_CLOSE


def test_net_prem_every_group_symbol_has_a_distinct_color():
    syms = gamma.net_prem_symbols()
    colors = [gamma.net_prem_color(s) for s in syms]
    # Coverage: nothing falls through to the grey fallback.
    assert gamma.NET_PREM_FALLBACK not in colors
    for s in syms:
        assert s in gamma.NET_PREM_COLORS, f"{s} has no colour"
    # Distinctness: two lines on one chart must never share a colour.
    assert len(set(colors)) == len(colors)


def test_net_prem_color_is_stable_across_selections():
    # A symbol's colour is a property of the SYMBOL, never of the selection --
    # SPY is the same line colour whether you plot 2 names or 20. Keyed by
    # symbol, so this holds by construction; asserted anyway because a
    # palette-by-index would recolour every line on each checkbox tick.
    assert gamma.net_prem_color("SPY") == gamma.NET_PREM_COLORS["SPY"]
    assert gamma.net_prem_color("QQQ") != gamma.net_prem_color("SPY")
    assert gamma.net_prem_color("NOTATICKER") == gamma.NET_PREM_FALLBACK


def test_net_prem_color_falls_back_for_an_unknown_symbol():
    assert gamma.net_prem_color("ZZZZ") == gamma.NET_PREM_FALLBACK


def test_net_prem_value_dollars_is_millions_of_net_premium():
    assert gamma.net_prem_value([_T1, 3.0e6, 1.0e6], "dollars") == 2.0
    assert gamma.net_prem_value([_T1, 1.0e6, 5.0e6], "dollars") == -4.0
    assert gamma.net_prem_value([_T1, 0.0, 0.0], "dollars") == 0.0   # real zero


def test_net_prem_value_skew_is_a_signed_percent_of_total():
    assert gamma.net_prem_value([_T1, 3.0e6, 1.0e6], "skew") == 50.0
    assert gamma.net_prem_value([_T1, 1.0e6, 3.0e6], "skew") == -50.0
    # Nothing traded either side -> nothing to report (and no div-by-zero).
    assert gamma.net_prem_value([_T1, 0.0, 0.0], "skew") is None
    assert gamma.net_prem_value([_T1, -1.0, 0.0], "skew") is None


def test_net_prem_value_is_total_over_malformed_rows():
    for bad in (None, [], [1], [1, 2], "notalist", "x", {"call": 1},
                [1, "x", "y"], [1, None, 2.0], [1, True, 2.0],
                [1, float("nan"), 2.0], [1, float("inf"), 2.0], 42):
        assert gamma.net_prem_value(bad, "dollars") is None, bad
        assert gamma.net_prem_value(bad, "skew") is None, bad


def test_net_prem_group_symbols_returns_one_group():
    assert gamma.net_prem_group_symbols("megacaps") == [
        "NVDA", "AVGO", "AAPL", "META", "MSFT",
        "TSLA", "PLTR", "AMZN", "GOOGL", "AMD"]
    assert "$SPX" in gamma.net_prem_group_symbols("indices")
    # Disjoint groups, so a mega-cap request can never carry an index back.
    assert "$SPX" not in gamma.net_prem_group_symbols("megacaps")


def test_net_prem_group_symbols_is_total_over_an_unknown_key():
    """A persisted group key that no longer exists must degrade, not raise —
    gamma_netprem_group lives in the hand-editable settings.json."""
    for junk in ("gone", "", None, 7):
        assert gamma.net_prem_group_symbols(junk) == []


def test_only_this_group_drops_out_of_group_symbols():
    """The one case where the group tab touches the CHART rather than visibility.

    The tab filters which tick-boxes you see — that is what lets $SPX plot beside
    XLK — so switching to Mega-caps leaves ticked indices on the chart. This
    reduces the selection to the active group in one click.
    """
    out = gamma.net_prem_only_group(
        ["$SPX", "$NDX", "SPY", "NVDA", "AAPL"], "megacaps")
    assert out == ["NVDA", "AAPL"]


def test_only_this_group_keeps_ticks_rather_than_selecting_the_whole_group():
    """A narrowing, not a set-to-all: pressing it can only REMOVE lines. If it
    selected the whole group it would silently add nine symbols you never asked
    for whenever one mega-cap happened to be ticked."""
    out = gamma.net_prem_only_group(["$SPX", "NVDA"], "megacaps")
    assert out == ["NVDA"]


def test_only_this_group_is_total_over_junk():
    assert gamma.net_prem_only_group([], "megacaps") == []
    assert gamma.net_prem_only_group(["NVDA"], "gone") == []
    # Hostile persisted selections must not raise (settings.json is editable).
    assert gamma.net_prem_only_group([123, None, "NVDA"], "megacaps") == ["NVDA"]


def test_select_all_adds_the_active_group():
    out = gamma.net_prem_with_group(["$SPX"], "megacaps")
    assert out[0] == "$SPX"                      # other groups survive
    assert set(gamma.net_prem_group_symbols("megacaps")) <= set(out)


def test_select_all_is_group_scoped_not_all_28():
    """The tick-boxes on screen ARE the active group, so ticking a hidden 28
    would plot lines whose source the reader cannot see."""
    out = gamma.net_prem_with_group([], "sectors")
    assert set(out) == set(gamma.net_prem_group_symbols("sectors"))
    assert "NVDA" not in out and "$SPX" not in out


def test_select_all_returns_group_order_and_dedupes():
    out = gamma.net_prem_with_group(["AMD", "AMD", "NVDA"], "megacaps")
    assert out == gamma.net_prem_group_symbols("megacaps")   # order, no dupes


def test_select_all_is_total_over_junk():
    assert gamma.net_prem_with_group([123, None], "gone") == []
    assert gamma.net_prem_with_group([123, None, "NVDA"], "gone") == ["NVDA"]


def test_select_all_is_wired_to_the_button():
    import inspect
    src = inspect.getsource(gamma.render)
    assert "np_all_btn.on_click(_np_select_all)" in src
    sel = src[src.index("def _np_select_all("):]
    sel = sel[:sel.index("\n    @guard\n    def _np_only_group(")]
    assert "net_prem_with_group(_np_current(), np_group_tabs.value)" in sel, sel


def test_symbol_scoped_controls_hide_on_net_prem():
    """Symbol / Refresh / Level movement / Spot / Bar drive the
    symbol-scoped views. Net Prem plots a fixed universe from its own cache key
    and has no spot overlay, so leaving them visible there is five dead knobs."""
    import inspect
    src = inspect.getsource(gamma.render)
    sync = src[src.index("def _sync_spot_controls("):]
    sync = sync[:sync.index("\n    spot_style_sel.on_value_change")]
    assert 'view_toggle.value != "Net Prem"' in sync, sync
    for name in ("symbol_in", "fetch_btn", "tracks_sw", "spot_style_sel",
                 # These three report on the symbol in the now-hidden dropdown,
                 # so on Net Prem they would act on a symbol the reader can
                 # neither see nor change.
                 "explain_btn", "analyze_btn", "briefings_btn"):
        assert name in sync, f"{name} not hidden on Net Prem"
    # Bar stays subject to its own line-style rule as well as the view.
    assert "spot_style_sel.value != \"line\"" in sync, sync
    # ...and the view switch must actually call it.
    assert "_sync_spot_controls()" in src[src.index("def _on_view_change("):]


def test_only_this_group_is_wired_to_the_button():
    import inspect
    src = inspect.getsource(gamma.render)
    assert "np_only_btn.on_click(_np_only_group)" in src
    only = src[src.index("def _np_only_group("):]
    only = only[:only.index("\n    np_group_tabs.on_value_change")]
    # It must read the ACTIVE tab, not a hardcoded group.
    assert "net_prem_only_group(_np_current(), np_group_tabs.value)" in only, only


def test_net_prem_missing_names_selected_symbols_without_rows():
    series = _np_series()
    assert gamma.net_prem_missing(series, ["QQQ", "XLE", "SPY", "XLB"]) == ["XLE", "XLB"]
    assert gamma.net_prem_missing(series, ["QQQ", "SPY"]) == []
    # Present-but-unusable counts as missing, exactly like absent.
    assert gamma.net_prem_missing({"SPY": []}, ["SPY"]) == ["SPY"]
    assert gamma.net_prem_missing({"SPY": "notalist"}, ["SPY"]) == ["SPY"]
    assert gamma.net_prem_missing({"SPY": [None]}, ["SPY"]) == ["SPY"]
    assert gamma.net_prem_missing(None, ["SPY"]) == ["SPY"]


def test_net_prem_summary_text_names_the_extremes():
    txt = gamma.net_prem_summary_text(_np_series(), ["QQQ", "SPY"])
    assert "2 symbols" in txt
    assert "QQQ" in txt and "+$4.00M" in txt     # most call-led (last point)
    assert "SPY" in txt and "-$8.00M" in txt     # most put-led
    skew = gamma.net_prem_summary_text(_np_series(), ["QQQ", "SPY"], "skew")
    assert "+66.67%" in skew and "-80.00%" in skew


def test_net_prem_summary_text_reports_missing_names():
    txt = gamma.net_prem_summary_text(_np_series(), ["QQQ", "XLE", "XLB"])
    assert "XLE" in txt and "XLB" in txt and "no data yet" in txt


def test_net_prem_summary_text_handles_nothing_selected_and_nothing_plotted():
    assert "Select" in gamma.net_prem_summary_text(_np_series(), [])
    only_missing = gamma.net_prem_summary_text({}, ["XLE", "XLB"])
    assert "no data yet" in only_missing and "XLE" in only_missing
    # A single plotted symbol has no two extremes -- one reading, not a repeat.
    one = gamma.net_prem_summary_text(_np_series(), ["QQQ"])
    assert one.count("QQQ") == 1


def _ct(y, m, d, hh, mm):
    import datetime as _dt
    from zoneinfo import ZoneInfo
    return _dt.datetime(y, m, d, hh, mm, tzinfo=ZoneInfo("America/Chicago"))


def _iso(when):
    import datetime as _dt
    return when.astimezone(_dt.timezone.utc).isoformat()


def test_net_prem_status_text_never_published():
    now = _ct(2026, 8, 5, 10, 0)          # Wednesday, mid-window
    for payload in (None, {}):
        assert "never been published" in gamma.net_prem_status_text(payload, now)


def test_net_prem_status_text_fresh_but_empty_is_not_collected_yet():
    now = _ct(2026, 8, 5, 8, 5)
    payload = {"session_date": "2026-08-05", "ts": _iso(_ct(2026, 8, 5, 8, 4)),
               "series": {}, "error": None}
    txt = gamma.net_prem_status_text(payload, now)
    assert "not collected yet" in txt
    assert "stale" not in txt.lower()


def test_net_prem_status_text_stale_inside_the_collection_window_is_an_error():
    now = _ct(2026, 8, 5, 11, 0)          # Wednesday, inside 08:00-15:20 CT
    payload = {"session_date": "2026-08-05", "ts": _iso(_ct(2026, 8, 5, 10, 50)),
               "series": _np_series(), "error": None}
    txt = gamma.net_prem_status_text(payload, now)
    assert "stale" in txt.lower()


def test_net_prem_status_text_stale_outside_the_window_is_not_an_error():
    # Off-hours the key legitimately holds the last tick -- correct persistence,
    # matching the heatmap/Flow views. Never flag it.
    payload = {"session_date": "2026-08-05", "ts": _iso(_ct(2026, 8, 5, 15, 19)),
               "series": _np_series(), "error": None}
    for now in (_ct(2026, 8, 5, 19, 0),        # same evening
                _ct(2026, 8, 8, 11, 0),        # Saturday, inside the clock window
                _ct(2026, 8, 5, 7, 30)):       # weekday, before the window opens
        txt = gamma.net_prem_status_text(payload, now)
        assert "stale" not in txt.lower(), now


def test_net_prem_status_text_not_stale_on_a_market_holiday():
    # Jan 1 2027 is an NYSE full closure that falls on a Friday inside the clock
    # window -- nothing collects, so a day-old payload is correct, not broken.
    payload = {"session_date": "2026-12-31", "ts": _iso(_ct(2026, 12, 31, 15, 19)),
               "series": _np_series(), "error": None}
    txt = gamma.net_prem_status_text(payload, _ct(2027, 1, 1, 11, 0))
    assert "stale" not in txt.lower()


def test_net_prem_status_text_normal_publish_reports_the_symbol_count():
    now = _ct(2026, 8, 5, 11, 0)
    payload = {"session_date": "2026-08-05", "ts": _iso(_ct(2026, 8, 5, 10, 59)),
               "series": _np_series(), "error": None}
    txt = gamma.net_prem_status_text(payload, now)
    # "collected", not "symbols": the summary line beside this one counts the
    # SELECTION ("N symbols plotted"), so the two must not look like one number.
    assert "2 collected" in txt
    assert "2026-08-05" in txt and "stale" not in txt.lower()


def test_net_prem_status_text_renders_the_service_error_verbatim():
    # House pattern (matrix.status_text): the error string is user-facing UI copy
    # rendered as-is -- never matched on.
    now = _ct(2026, 8, 5, 11, 0)
    payload = {"session_date": "2026-08-05", "ts": _iso(_ct(2026, 8, 5, 10, 59)),
               "series": {}, "error": "net premium unavailable"}
    assert "net premium unavailable" in gamma.net_prem_status_text(payload, now)


def test_net_prem_status_text_tolerates_a_junk_timestamp():
    now = _ct(2026, 8, 5, 11, 0)
    for ts in (None, "", "not-a-date", 12345):
        assert gamma.net_prem_status_text({"ts": ts, "series": {}}, now)


def test_net_prem_modes_label_both_axes():
    assert set(gamma.NET_PREM_MODES) == {"dollars", "skew"}
    # An unknown mode degrades to dollars rather than raising.
    assert gamma.net_prem_value([_T1, 3.0e6, 1.0e6], "bogus") == 2.0


def test_net_prem_rows_are_sorted_by_timestamp():
    # Highcharts line data MUST be x-ascending. Losing the sort corrupts the
    # chart SILENTLY rather than raising, and every other fixture here is already
    # in order -- so this is the only thing holding it.
    desc = {"SPY": [[_T3, 5.0e6, 1.0e6], [_T1, 1.0e6, 3.0e6], [_T2, 2.0e6, 2.0e6]]}
    rows = gamma._np_rows(desc, "SPY")
    assert [ts for ts, _ in rows] == [_T1, _T2, _T3]
    assert [gamma.net_prem_value(row) for _ts, row in rows] == [-2.0, 0.0, 4.0]
    # ...and "latest" must be the NEWEST point, not the last one listed.
    assert "+$4.00M" in gamma.net_prem_summary_text(desc, ["SPY"])


def test_net_prem_missing_is_mode_aware_and_agrees_with_the_summary():
    # Parseable rows that draw NO skew line: (0, 0) has no ratio to report. A
    # mode-blind "missing" would call SPY present while the chart showed nothing.
    series = {"SPY": [[_T1, 0.0, 0.0]]}
    assert gamma.net_prem_missing(series, ["SPY"], "dollars") == []
    assert gamma.net_prem_missing(series, ["SPY"], "skew") == ["SPY"]
    assert gamma.net_prem_value(series["SPY"][0], "skew") is None
    # ONE definition of missing -- the header cannot contradict the chart.
    assert "no data yet: SPY" in gamma.net_prem_summary_text(series, ["SPY"], "skew")
    assert "no data yet" not in gamma.net_prem_summary_text(series, ["SPY"], "dollars")


def test_net_prem_summary_adjectives_never_contradict_the_sign():
    # Whole selection put-led: the top of the range is the LEAST put-led one --
    # "most call-led SPY -$4.00M" would read as a self-contradiction.
    down = {"SPY": [[_T1, 1.0e6, 5.0e6]], "QQQ": [[_T1, 1.0e6, 9.0e6]]}
    txt = gamma.net_prem_summary_text(down, ["SPY", "QQQ"])
    assert "least put-led SPY -$4.00M" in txt and "most put-led QQQ -$8.00M" in txt
    assert "most call-led" not in txt

    up = {"SPY": [[_T1, 5.0e6, 1.0e6]], "QQQ": [[_T1, 3.0e6, 1.0e6]]}
    txt = gamma.net_prem_summary_text(up, ["SPY", "QQQ"])
    assert "most call-led SPY +$4.00M" in txt and "least call-led QQQ +$2.00M" in txt
    assert "most put-led" not in txt

    # Straddling zero keeps both plain superlatives.
    mixed = gamma.net_prem_summary_text(_np_series(), ["QQQ", "SPY"])
    assert "most call-led QQQ" in mixed and "most put-led SPY" in mixed


def test_net_prem_selection_drops_junk_and_unknown_entries():
    # The selection is PERSISTED to webgui/data/settings.json -- tracked,
    # hand-editable, no type validation on read -- so it is untrusted input.
    series = _np_series()
    for junk in ([123, "SPY"], [None, "SPY"], [{"a": 1}, "SPY"], ["FB", "SPY"]):
        assert gamma.net_prem_missing(series, junk) == [], junk
        assert gamma._np_selected(junk) == ["SPY"], junk
        # A non-str would raise TypeError at ", ".join(missing) and 500 the page.
        assert gamma.net_prem_summary_text(series, junk), junk
    # A stale saved ticker no longer in the groups is dropped too, so a caller's
    # `key=order.index` sort cannot raise ValueError on it.
    assert gamma.net_prem_missing(series, ["FB"]) == []
    assert gamma.net_prem_summary_text(series, ["FB"]).startswith("Select")


def test_net_prem_status_text_staleness_boundary_is_two_minutes():
    import datetime as _dt
    now = _ct(2026, 8, 5, 11, 0)

    def at(age_sec):
        payload = {"session_date": "2026-08-05", "series": _np_series(),
                   "ts": _iso(now - _dt.timedelta(seconds=age_sec)), "error": None}
        return gamma.net_prem_status_text(payload, now).lower()

    assert "stale" not in at(119)      # inside 2x the 1-min publish cadence
    assert "stale" in at(121)


def test_net_prem_status_text_window_boundaries():
    payload = {"session_date": "2026-08-05", "series": _np_series(),
               "ts": _iso(_ct(2026, 8, 5, 5, 0)), "error": None}   # hours stale

    def stale_at(hh, mm):
        return "stale" in gamma.net_prem_status_text(
            payload, _ct(2026, 8, 5, hh, mm)).lower()

    assert not stale_at(7, 59)      # before the window opens
    assert stale_at(8, 0)           # open is INCLUSIVE
    assert stale_at(15, 19)         # last minute inside
    assert not stale_at(15, 20)     # close is EXCLUSIVE


def test_net_prem_status_text_tolerates_a_naive_now_and_a_non_dict_payload():
    import datetime as _dt
    payload = {"session_date": "2026-08-05", "series": _np_series(),
               "ts": _iso(_ct(2026, 8, 5, 10, 59)), "error": None}
    assert gamma.net_prem_status_text(payload, _dt.datetime(2026, 8, 5, 16, 0))
    for junk in ("notadict", [1, 2], 42):
        assert "never been published" in gamma.net_prem_status_text(
            junk, _ct(2026, 8, 5, 11, 0)), junk


# --- view identity for the single full-width chart element -------------------

def test_view_order_puts_net_prem_beside_flow_on_their_own_page():
    """Flow and Net Prem are the two options-FLOW views, so they sit together,
    on Net Premium & Flow since 2026-12-05 (Net Prem first, as the page's name
    reads), with Open Interest after them."""
    order = gamma._VIEW_ORDER
    assert gamma.FAMILIES["flow"] == ["Net Prem", "Flow", "Open Interest"]
    assert order[-3:] == ["Net Prem", "Flow", "Open Interest"]
    for v in gamma._VIEWS:
        assert v in order


# One representative figure builder per VIEW. Registered here rather than
# hand-listed inside a single assertion so that adding a view to _VIEW_ORDER
# without registering it FAILS — chart_kind is a structural proxy (a future
# single-axis "line" view would compute ('line', 0) and silently collide with
# Net Prem, reintroducing the merge-leak bug class), so the distinctness guard
# has to be forget-proof rather than depend on someone remembering to extend it.
_VIEW_FIGS = {
    "GEX": lambda: gamma.bar_figure({"spot": 100.0, "gex": {100.0: {"net": 1.0}}}, 100.0,
                                    view="GEX"),
    "Charm": lambda: gamma.bar_figure({"spot": 100.0, "gex": {100.0: {"net": 1.0}}}, 100.0,
                                      view="Charm"),
    "DEX": lambda: gamma.bar_figure({"spot": 100.0, "gex": {100.0: {"net": 1.0}}}, 100.0,
                                    view="DEX"),
    "Vanna": lambda: gamma.bar_figure({"spot": 100.0, "gex": {100.0: {"net": 1.0}}}, 100.0,
                                      view="Vanna"),
}

# Views that SHARE a figure builder must share a kind (no needless recreate);
# views with DIFFERENT builders must not collide (no merge leak).
_VIEW_BUILDER = {"GEX": "bars", "Charm": "bars", "DEX": "bars", "Vanna": "bars"}

# Flow, Net Prem and Open Interest are NOT Highcharts views: they render as
# console fragments (flow_panels, gamma_oi) into a ui.html element, so chart_kind never sees them and _set_chart
# is never called for them. Listed explicitly rather than simply omitted, so the
# completeness guard below still fails on a NEW view that nobody registered.
_PANEL_VIEWS = {"Flow", "Net Prem", "Open Interest"}


def test_every_view_is_registered_for_the_chart_kind_guard():
    """A new subtab must be registered here (or declared a panel view), so the
    guards below cover it."""
    assert set(_VIEW_FIGS) | _PANEL_VIEWS == set(gamma._VIEW_ORDER)
    assert set(_VIEW_BUILDER) | _PANEL_VIEWS == set(gamma._VIEW_ORDER)


def test_net_prem_groups_are_disjoint():
    """np_boxes is keyed by SYMBOL, so a symbol in two groups would overwrite its
    own checkbox — orphaning the first widget, which is then never wired to
    on_value_change nor visibility-toggled and would sit visible on every view.
    net_prem_symbols() already dedupes, so the two paths must not disagree."""
    seen = {}
    for group in gamma.NET_PREM_GROUPS:
        for sym in group["symbols"]:
            assert sym not in seen, f"{sym} in both {seen[sym]} and {group['key']}"
            seen[sym] = group["key"]
    assert len(seen) == len(gamma.net_prem_symbols())


# --- closure-bound wiring (guarded by source inspection: these live inside
# --- render()'s closure and cannot be called directly).

def test_tick_refreshes_the_net_prem_status_line():
    """Staleness is a CLOCK function, but np_status_lbl was only recomputed on a
    repaint — whose drivers are all cache-version bumps. So the one failure the
    line exists to report (the whole options service down, no key bumping at all)
    would freeze it at its last-good "updated HH:MM" forever. The 1 s _tick, which
    is already running, must recompute it."""
    import inspect
    src = inspect.getsource(gamma.render)
    tick = src[src.index("def _tick("):]
    tick = tick[:tick.index("\n    @guard_async")]
    assert "_paint_np_status()" in tick, tick
    # ...and it must be a pure recompute, not a bus read on a 1 s timer.
    paint = src[src.index("def _paint_np_status("):]
    paint = paint[:paint.index("\n    def _render_net_prem(")]
    assert "bus_client" not in paint and "io_bound" not in paint, paint


def test_auto_refresh_skips_the_chain_fetch_on_net_prem():
    """Net Prem never reads the gamma snapshot, so the 120 s gamma_refresh would
    cost the options service a full option-chain fetch + GammaEngine compute for
    a result this view discards."""
    import inspect
    src = inspect.getsource(gamma.render)
    fn = src[src.index("def _auto_refresh("):]
    fn = fn[:fn.index("\n    @guard\n    def _tick(")]
    assert 'view_toggle.value == "Net Prem"' in fn, fn
    # The guard must precede the enqueue, or it does nothing.
    assert fn.index('"Net Prem"') < fn.index("gamma_refresh"), fn


# --- Projected EOD delta-flip line (0-DTE charm drift), on every view ---

def test_wall_plot_lines_adds_projected_flip():
    lines = gamma.wall_plot_lines(450.0, [455.0], flip=449.5, projected_flip=452.25)
    by_val = {pl["value"]: pl for pl in lines}
    assert set(by_val) == {455.0, 449.5, 452.25}
    pf = by_val[452.25]
    # Labeled so it can't be mistaken for the view's own (actual) flip.
    assert "Proj" in pf["text"] and "452.25" in pf["text"]
    # Its own color, distinct from the actual flip and the walls.
    assert pf["color"] == gamma.PROJ_FLIP_COLOR
    assert pf["color"] not in (gamma.FLIP_COLOR, gamma.CALL_WALL_COLOR,
                               gamma.PUT_WALL_COLOR)


def test_projected_flip_is_optional_and_defensive():
    # Absent (most symbols never have a 0-DTE expiry) -> no line, no raise.
    base = gamma.wall_plot_lines(450.0, [], flip=449.5)
    assert len(base) == 1
    assert gamma.wall_plot_lines(450.0, [], flip=449.5, projected_flip=None) == base
    assert gamma.wall_plot_lines(450.0, [], flip=449.5, projected_flip="x") == base


# --- Hedge-pressure history panel (0-DTE charm drift over the session) ---

_HEDGE = [{"ts": 1, "hedge_pressure": 1.5e9, "net_delta_0dte": 5e10, "projected_flip": 99.0},
          {"ts": 2, "hedge_pressure": -2.5e9, "net_delta_0dte": 5e10, "projected_flip": 98.0},
          {"ts": 3, "hedge_pressure": 3.0e9, "net_delta_0dte": 5e10, "projected_flip": 99.5}]


def test_hedge_summary_text_reads_direction_and_size():
    txt = gamma.hedge_summary_text(_HEDGE)
    assert "+$3.00B" in txt and "buy" in txt.lower()      # last value drives the read
    assert gamma.hedge_summary_text([]) == ""
    down = gamma.hedge_summary_text([{"ts": 1, "hedge_pressure": -1.2e9}])
    assert "-$1.20B" in down and "sell" in down.lower()


# --- Projected DEX bars (each strike's own 0-DTE charm drift) ---

_DRIFT_DATA = {
    "spot": 450.0,
    "gex": {448.0: {"call": 100.0, "put": -40.0, "net": 60.0},
            450.0: {"call": 200.0, "put": -250.0, "net": -50.0},
            452.0: {"call": 30.0, "put": -10.0, "net": 20.0}},
    # Only the 0-DTE strikes carry drift; 452 has none.
    "hedge_drift_by_strike": {448.0: 15.0, 450.0: -30.0},
}


def test_bars_from_gex_adds_projected_where_drift_exists():
    b = gamma.bars_from_gex(_DRIFT_DATA, 450.0)
    assert b["nets"] == [60.0, -50.0, 20.0]
    # projected = net + that strike's OWN drift; None where the strike has no
    # 0-DTE interest, so the chart can skip drawing a coincident outline.
    assert b["projected"] == [75.0, -80.0, None]


def test_bars_from_gex_projected_absent_without_drift_map():
    # Most symbols never have a 0-DTE book -> no drift map -> all None, no raise.
    plain = {k: v for k, v in _DRIFT_DATA.items() if k != "hedge_drift_by_strike"}
    assert gamma.bars_from_gex(plain, 450.0)["projected"] == [None, None, None]
    assert gamma.bars_from_gex({}, None)["projected"] == []


# --- Hedge panel ↔ heatmap column alignment ---------------------------------
# The panel is a SEPARATE element under the heatmap whose only job is to read
# vertically against it, so its columns must land on the heatmap's own time
# columns. Two things break that, and both are invisible in the figure dicts
# unless asserted: the hedge series is stored per-row (a minute with no 0-DTE
# book is SKIPPED by load_hedge_series, which shifts every later column left),
# and the GEX view widens the heatmap's axis with a forward projection band the
# hedge panel knows nothing about (which stretches its session across the
# projection's width too).

_ALIGN_ROWS = [(10, 100.0, None, None, None, 0, {100.0: {"net": 1.0}}),
               (20, 100.1, None, None, None, 0, {100.0: {"net": 2.0}}),
               (30, 100.2, None, None, None, 0, {100.0: {"net": 3.0}}),
               (40, 100.3, None, None, None, 0, {100.0: {"net": 4.0}})]
# Two projected minutes after the last collected row (ts 40): 60 and 120.
_ALIGN_PROJ = {"ts": [45, 120], "spot": 100.0,
               "call": {"100.0": [5.0, 6.0]}, "put": {"100.0": [0.0, 0.0]},
               "cone": {"mid": [100.0, 100.0], "up": [100.5, 100.8],
                        "down": [99.5, 99.2]}}


def test_hedge_points_land_on_the_column_matching_their_timestamp():
    # Minute 20 has no 0-DTE book, so load_hedge_series returns 3 rows for 4
    # columns. Indexed by row position the 30/40 bars would slide onto columns
    # 1 and 2 — one minute early, over the wrong heatmap cells.
    hedge = [{"ts": 10, "hedge_pressure": 1e9},
             {"ts": 30, "hedge_pressure": 2e9},
             {"ts": 40, "hedge_pressure": -3e9}]
    pts = gamma.hedge_points(hedge, [r[0] for r in _ALIGN_ROWS])
    assert [p[0] for p in pts] == [0, 2, 3]


def test_hedge_points_drop_rows_with_no_heatmap_column():
    # A pressure reading outside the heatmap's window (the two series are RTH-
    # filtered independently) has no column to sit under — drawing it anyway
    # would put it under whatever minute happened to share its index.
    hedge = [{"ts": 5, "hedge_pressure": 1e9}, {"ts": 20, "hedge_pressure": 2e9}]
    assert [p[0] for p in gamma.hedge_points(hedge, [r[0] for r in _ALIGN_ROWS])] == [1]


def test_hedge_panel_spans_the_heatmaps_full_axis_including_the_projection():
    cats = gamma.heatmap_categories(_ALIGN_ROWS, _ALIGN_PROJ)
    heat = gamma_plot.heatmap_figure(_ALIGN_ROWS, "GEX", yrange=[95.0, 105.0],
                                     forward=_ALIGN_PROJ)
    assert cats == heat["layout"]["meta"]["times"]     # one definition, two panels
    hedge = gamma_plot.hedge_figure([{"ts": 40, "hedge_pressure": 1e9}], cats,
                                    col_ts=[r[0] for r in _ALIGN_ROWS])
    assert hedge["layout"]["xaxis"]["range"] == heat["layout"]["xaxis"]["range"]
    # …and the bar still sits on the LAST COLLECTED column, not the last column.
    assert hedge["data"][0]["x"] == [3]


def test_heatmap_categories_without_a_projection_are_just_the_collected_times():
    heat = gamma_plot.heatmap_figure(_ALIGN_ROWS, "Charm", yrange=[95.0, 105.0])
    times = heat["layout"]["meta"]["times"]
    assert gamma.heatmap_categories(_ALIGN_ROWS) == times
    assert gamma.heatmap_categories(_ALIGN_ROWS, {"ts": [], "call": {}, "put": {}}) == times


def test_render_builds_the_hedge_panel_on_the_heatmaps_own_axis():
    """Regression: the hedge panel must be wired to BOTH halves of the alignment.

    It is a second element under the heatmap, so nothing about the layout forces
    the two to agree — the wiring is the whole guarantee. It must pass the
    heatmap's full category list (``heatmap_categories``, projected afternoon
    included) and the heatmap rows' timestamps (so a skipped minute doesn't shift
    the bars), for the visibility probe as well as the figure."""
    src = inspect.getsource(gamma.render)
    assert "heatmap_categories(rows, forward)" in src
    assert "col_ts=" in src
    # The has-hedge probe must use the same mapping the figure does, or a symbol
    # whose readings all fall outside the heatmap window shows an empty panel.
    assert "hedge_points(_hedge)" not in src
    # …and the heatmap itself must be drawn from that same category list, not a
    # second independent build of it.
    assert 'hedge_figure(_hedge, heatmap_matrix(rows)["x"])' not in src


# ── per-view history now lives in its own cache key (2026-08-20) ────────────

def test_history_key_names_the_view_in_lower_case():
    assert gamma.history_key("GEX") == "options:gamma_hist_gex"
    assert gamma.history_key("Charm") == "options:gamma_hist_charm"
    assert gamma.history_key("Vanna") == "options:gamma_hist_vanna"


def test_history_rows_returns_the_rows_for_a_matching_symbol():
    payload = {"symbol": "$SPX", "view": "GEX", "rows": [[1, 5400.0], [2, 5401.0]]}
    assert gamma.history_rows(payload, "$SPX") == [[1, 5400.0], [2, 5401.0]]


def test_history_rows_refuses_another_symbols_history():
    """The main snapshot and the history keys are separate writes. A one-tick skew
    within a symbol is benign (rows are append-only for the session), but pairing
    SPY's heatmap rows with $SPX's bars would silently draw two symbols at once --
    so the symbol stamp is checked, and a mismatch reads as no history."""
    payload = {"symbol": "SPY", "view": "GEX", "rows": [[1, 500.0]]}
    assert gamma.history_rows(payload, "$SPX") == []


def test_history_rows_is_case_insensitive_about_the_symbol():
    payload = {"symbol": "spy", "rows": [[1, 500.0]]}
    assert gamma.history_rows(payload, "SPY") == [[1, 500.0]]


def test_history_rows_degrades_to_empty_on_junk():
    for bad in (None, {}, {"symbol": "$SPX"}, {"symbol": "$SPX", "rows": None}, "nope"):
        assert gamma.history_rows(bad, "$SPX") == []


def test_history_rows_accepts_any_symbol_when_none_is_requested():
    """Before the first snapshot lands the page has no symbol to check against;
    the rows are still the freshest thing available."""
    payload = {"symbol": "$SPX", "rows": [[1, 5400.0]]}
    assert gamma.history_rows(payload, None) == [[1, 5400.0]]


def test_page_reads_each_views_history_off_loop_from_its_own_key():
    """The four history blobs were ~1.1 MB EACH and the page draws one view at a
    time. It must fetch only the visible view's, and off the event loop."""
    src = inspect.getsource(gamma.render)
    flat = " ".join(src.split())
    assert ('run.io_bound(clock.timed("hist", bus_client.read_shared), '
            'history_key(') in flat
    assert 'entry.get("history")' not in src, "still reading history inline"
    # switching subtabs must be able to fetch, so the handler is async + guarded
    assert "async def _on_view_change" in src


def test_render_accepts_a_pinned_symbol_and_view():
    """The public live screens pin Gamma to $SPX/GEX, Net Prem, and Flow on SPY
    and QQQ. Pinning is an optional keyword on the REAL render so there is one
    implementation and the public screen cannot drift from the private one."""
    sig = inspect.signature(gamma.render)
    assert sig.parameters["symbol"].default is None
    assert sig.parameters["view"].default is None


def test_a_pinned_view_must_be_one_the_page_actually_has():
    """A typo'd pin would otherwise render the default view and look correct."""
    assert gamma._resolve_view("Net Prem") == "Net Prem"
    assert gamma._resolve_view("Flow") == "Flow"
    assert gamma._resolve_view("nonsense") == "GEX"
    assert gamma._resolve_view(None) == "GEX"


def test_both_pins_are_actually_consumed_by_render():
    """The signature test above passes just as well if render accepts the two
    keywords and ignores them -- which would render the private page on every
    public screen and look plausible. Assert they reach the two things they
    steer: the subtab value, and the symbol dropdown's seed."""
    src = inspect.getsource(gamma.render)
    # Through first_view since 2026-10-15 (it also reads ``?tab=``); a pin
    # still resolves through _resolve_view there, ahead of any tab.
    assert "_pinned_view = first_view(view, tab, public, family)" in src, (
        "the view pin never reaches the subtabs")
    assert "return _resolve_view(view)" in inspect.getsource(gamma.first_view)
    assert gamma.first_view("Flow", "open-interest") == "Flow"
    assert "ui.tabs(value=_pinned_view)" in src
    assert "_set_symbol(symbol or " in src, "the symbol pin never reaches the dropdown"


# ── a pinned symbol reads that symbol's OWN published key ───────────────────
# cache:options:gamma is one shared slot holding whatever the private app last
# looked at, so pinning the RENDER without pinning the DATA gives a screen
# labelled "$SPX" that shows whatever someone last selected in the app.

def test_the_bare_page_still_reads_the_shared_key():
    """The private page is untouched: same view, same history keys as before."""
    assert gamma.snapshot_view() == "options:gamma"
    assert gamma.snapshot_view(None) == "options:gamma"
    assert gamma.history_key("GEX") == "options:gamma_hist_gex"
    assert gamma.history_key("GEX", None) == "options:gamma_hist_gex"


def test_a_pinned_symbol_reads_its_own_published_view():
    assert gamma.snapshot_view("$SPX") == "options:gamma_pub:$SPX"
    assert gamma.snapshot_view("SPY") == "options:gamma_pub:SPY"
    assert gamma.snapshot_view("qqq") == "options:gamma_pub:QQQ"


def test_a_pinned_symbols_history_is_per_symbol_too():
    """Per SYMBOL as well as per view: one slot per view cannot hold three."""
    assert gamma.history_key("GEX", "SPY") == "options:gamma_pub_hist_SPY_gex"
    assert gamma.history_key("Vanna", "$SPX") == "options:gamma_pub_hist_$SPX_vanna"


def test_the_page_view_names_match_the_keys_the_service_writes():
    """A page view is the service's cache key minus the ``cache:`` prefix. The
    two are written in different tiers, so nothing but this pairs them -- and a
    typo would read a key nobody writes and render an empty screen forever."""
    import pathlib
    src = (pathlib.Path(__file__).resolve().parents[2]
           / "services/options_svc/handlers.py").read_text(encoding="utf-8")
    # Both tiers build their names with f-strings, so what pairs them is the
    # literal PREFIX each writes either side of the ``cache:`` boundary.
    for page_name in (gamma.snapshot_view("SPY"), gamma.history_key("GEX", "SPY")):
        prefix = page_name.rsplit("SPY", 1)[0]
        assert f'f"cache:{prefix}' in src or f'(f"cache:{prefix}' in src, (
            f"nothing in options_svc/handlers.py writes cache:{prefix}… — this "
            "page would poll a key nobody publishes and stay empty forever")


def test_render_reads_the_resolved_view_not_the_shared_key_literal():
    """The signature + key-builder tests both pass if render still hard-codes
    "options:gamma" everywhere, which is exactly the bug this task exists to
    fix. Assert the literal is gone from the read path."""
    src = inspect.getsource(gamma.render)
    assert '"options:gamma"' not in src, (
        "render still reads the shared symbol-agnostic key by name; a pinned "
        "symbol would render whatever the private app last selected")
    assert "snapshot_view(symbol)" in src
    # Since the public Gamma page (2026-09-22) the history symbol is resolved by
    # _hsym(): the PIN on a pinned or private render, the symbol on screen on
    # the public one. Both halves are asserted, so a render that dropped the
    # pin again would still fail here.
    assert "history_key(view, _hsym())" in src
    assert "return _current_symbol() if _public else symbol" in src


# ── a PINNED page shows only its pinned view, and drives no fetches ─────────
# The public live screens render this page with a view pinned. Two consequences,
# both of which the private page must not feel:
#   * the view PICKER is not built at all -- the screen is "Premium Divergence",
#     not "Dealer Positioning parked on Flow", and nothing can be clicked to a
#     view the service does not publish a history for;
#   * nothing enqueues ``gamma_refresh``. On a public origin that would let every
#     anonymous visitor drive Schwab chain fetches, and once the live process
#     installs a read-only bus client the enqueue would raise every 120 s.

def _rendered(**pins):
    """Render the page into a throwaway card and return its element tree."""
    from nicegui import ui

    bus_client.reset()
    with ui.card() as card:
        gamma.render(**pins)
    return list(card.descendants())


def _view_tab_names(kids):
    """The view-picker's tab names among everything rendered.

    The Net Prem GROUP tabs share the .compact-subtabs class, so the picker is
    identified by the views it offers, not by its styling."""
    names = {e.props.get("name") for e in kids if type(e).__name__ == "Tab"}
    return names & set(gamma._VIEW_ORDER)


def _timer_callbacks(kids):
    return {getattr(t.callback, "__name__", "") for t in kids
            if type(t).__name__ == "Timer"}


def test_the_bare_page_still_builds_its_view_picker():
    """The private page keeps its picker, now Dealer Positioning's four views
    (Flow, Net Prem and Open Interest moved to Net Premium & Flow on
    2026-12-05; ``test_net_premium_flow.py`` builds that page)."""
    assert _view_tab_names(_rendered()) == set(gamma.view_order())
    assert gamma.view_order() == ["GEX", "Charm", "DEX", "Vanna"]


def test_a_pinned_view_builds_no_view_picker():
    """Not merely hidden and not merely absent because the shell slot is None --
    the tabs must not be BUILT, so there is no control at all."""
    assert _view_tab_names(_rendered(view="Flow", symbol="SPY")) == set()
    assert _view_tab_names(_rendered(view="Net Prem")) == set()


def test_a_pinned_page_still_draws_the_view_it_was_pinned_to():
    """Hiding the picker must not take the view with it."""
    kids = _rendered(view="Net Prem")
    # The Net Prem group tabs live inside the block that view alone shows.
    assert {e.props.get("name") for e in kids if type(e).__name__ == "Tab"} \
        >= {"indices"}


def test_the_bare_page_still_schedules_its_120s_refresh():
    assert "_auto_refresh" in _timer_callbacks(_rendered())


def test_a_pinned_page_schedules_no_refresh_enqueue():
    """Every anonymous visitor would otherwise drive a Schwab chain fetch every
    120 s -- and the read-only bus client the live process installs would raise
    on each one."""
    assert "_auto_refresh" not in _timer_callbacks(_rendered(view="Flow",
                                                             symbol="SPY"))
    assert "_auto_refresh" not in _timer_callbacks(_rendered(symbol="$SPX"))
    assert "_auto_refresh" not in _timer_callbacks(_rendered(view="GEX"))


def test_the_pinned_page_keeps_the_timers_that_only_READ():
    """The gate is on ENQUEUEING, not on staying current: the service refreshes
    the published keys on its own cadence and the page must still repaint."""
    cbs = _timer_callbacks(_rendered(view="Flow", symbol="SPY"))
    assert {"_poll", "_tick", "_initial_load"} <= cbs


def test_the_picker_gate_is_the_view_pin_and_nothing_else():
    assert gamma.shows_view_picker(None) is True
    for pinned in ("GEX", "Flow", "Net Prem", "nonsense"):
        assert gamma.shows_view_picker(pinned) is False


def test_only_a_wholly_unpinned_render_may_enqueue():
    """Either pin means a public screen. A pinned SYMBOL with no pinned view is
    still public -- it would enqueue for a symbol the visitor cannot change."""
    assert gamma.may_enqueue(None, None) is True
    assert gamma.may_enqueue("SPY", None) is False
    assert gamma.may_enqueue(None, "Flow") is False
    assert gamma.may_enqueue("SPY", "Flow") is False


def test_the_breadcrumb_binding_goes_with_the_picker(monkeypatch):
    """bind_breadcrumb_leaf takes the tabs element as its subject, so it cannot
    outlive them -- and the live shell has no breadcrumb to bind anyway."""
    import shell as _shell

    bound = []
    monkeypatch.setattr(_shell, "bind_breadcrumb_leaf",
                        lambda el, fn=None: bound.append(el))

    _rendered()
    assert len(bound) == 1, "the private page lost its breadcrumb leaf"
    bound.clear()

    _rendered(view="Flow", symbol="SPY")
    assert bound == [], "a pinned page bound a breadcrumb to tabs it never built"


def test_a_pinned_page_counts_down_to_nothing_it_will_do():
    """The strip's countdown is the page's OWN next enqueue. A render that never
    enqueues must not advertise one — the collector's last/next scan times, which
    are still true, stay."""
    assert "Next refresh" in gamma.status_strip_text({}, "", 90)
    assert "Next refresh" not in gamma.status_strip_text({}, "", None)

    def _strip(kids):
        return [t for t in (str(getattr(e, "text", "")) for e in kids)
                if "Next refresh" in t]

    assert _strip(_rendered()), "the private page lost its refresh countdown"
    assert _strip(_rendered(view="Flow", symbol="SPY")) == []


# ── a PINNED page sends NO command, and draws no control that would ─────────
# Task 3c closed the 120 s refresh enqueue and left the rest open in its own
# report. This closes the rest. On live.neuralstrike.co these screens are public
# and unauthenticated, and two of the four commands this page can send cost real
# money — ``gamma_analyze`` is a paid Claude call, ``gamma_explain`` a full
# infographic generation — so a button that cannot work must not be drawn.
#
# The gate is the PIN, not a read-only bus flag. The live process installs a
# read-only bus client, which is the backstop that makes an enqueue impossible;
# this is the design. Both, not either.
#
# The test that matters is SOURCE-LEVEL: it walks gamma.py for every
# ``bus_client.request(`` and asserts each one's enclosing function is gated,
# so a fifth command added next year is covered without anyone remembering to
# add it here. Naming today's four would pass forever while the fifth leaked.

_GAMMA_SRC = pathlib.Path(gamma.__file__).read_text(encoding="utf-8")
_GAMMA_TREE = ast.parse(_GAMMA_SRC)

# The public live screens, as the shell will pin them. A pinned SYMBOL alone is
# public too — it would act on a symbol the visitor cannot change.
PUBLIC_PINS = ({"symbol": "$SPX", "view": "GEX"},
               {"symbol": "SPY", "view": "Flow"},
               {"symbol": "QQQ", "view": "Flow"},
               {"view": "Net Prem"},
               {"symbol": "$SPX"})


def _parents(tree):
    out = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            out[child] = node
    return out


def _enqueue_calls():
    """Every ``<anything>.request(...)`` call node in gamma.py.

    Deliberately NOT anchored on the receiver being literally ``bus_client``.
    Mutation-tested: requiring that name caught a plain ungated call and a guard
    demoted to the second statement, but silently MISSED ``import bus_client as
    _bc`` / ``_bc.request(...)`` — one keystroke past a security enumeration
    whose whole promise is that a command added next year is covered. The
    receiver carries no information the test needs; the method name does.

    The other spelling, ``from bus_client import request`` / ``request(...)``,
    is an ``ast.Name`` call and cannot be caught by a method-name walk at all.
    That one is closed by forbidding the import form instead — see
    ``test_gamma_reaches_the_bus_only_through_the_module``. ⚠ Both halves are
    load-bearing: neither covers the other's spelling.

    Nothing else in gamma.py calls a ``.request(`` of any kind (asserted below),
    so widening the receiver costs no false positives today; if one ever appears
    it is a warning worth reading, not noise.
    """
    return [n for n in ast.walk(_GAMMA_TREE)
            if isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute) and n.func.attr == "request"]


def _enqueue_functions():
    """``{function name: FunctionDef}`` for every enqueue site's INNERMOST
    enclosing function — so ``render`` itself is never the answer."""
    up = _parents(_GAMMA_TREE)
    out = {}
    for call in _enqueue_calls():
        node = up.get(call)
        while node is not None and not isinstance(
                node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            node = up.get(node)
        assert node is not None, f"enqueue at line {call.lineno} sits in no function"
        out[node.name] = node
    return out


def _first_statement(fn):
    body = list(fn.body)
    if (body and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)):
        body = body[1:]                       # skip the docstring
    return body[0] if body else None


def _guards_on_the_pin(fn) -> bool:
    """True when ``fn`` opens with ``if not _may_enqueue: return``.

    A first-statement early return is a TOTAL proof: it covers the button, the
    timer, the hand-off path and any closure that reaches the function, which no
    "is this control built?" check can do on its own."""
    stmt = _first_statement(fn)
    return (isinstance(stmt, ast.If) and not stmt.orelse
            and isinstance(stmt.test, ast.UnaryOp)
            and isinstance(stmt.test.op, ast.Not)
            and isinstance(stmt.test.operand, ast.Name)
            and stmt.test.operand.id == "_may_enqueue"
            and isinstance(stmt.body[-1], ast.Return))


def test_the_walker_finds_every_enqueue_in_the_source():
    """The enumeration's own smoke test: an AST walk that silently matched
    nothing would make every assertion below vacuously true.

    ``>=`` rather than ``==`` since the walk widened past the ``bus_client.``
    receiver: it must find AT LEAST every literal occurrence, and finding more
    (an aliased module) is the point. The count of literal occurrences is what
    keeps it non-vacuous."""
    assert len(_enqueue_calls()) >= _GAMMA_SRC.count("bus_client.request(") > 0
    assert _enqueue_functions()


def test_gamma_reaches_the_bus_only_through_the_module():
    """The half a method-name walk cannot do.

    ``from bus_client import request as _req`` makes the enqueue a bare-name
    call — an ``ast.Name``, indistinguishable from any other one-word call in
    the file — so no enumeration over ``.request`` attributes can see it. The
    fix is to make the spelling unavailable rather than to try to recognise it:
    the page reaches the bus through ``import bus_client`` and reads attributes
    off it, which is also what every other page here does."""
    bad = [n for n in ast.walk(_GAMMA_TREE)
           if isinstance(n, ast.ImportFrom)
           and (n.module or "").split(".")[-1] == "bus_client"]
    assert not bad, (
        "gamma.py does `from bus_client import ...` at line(s) "
        f"{[n.lineno for n in bad]}. That binds a bus function to a bare name, "
        "which test_every_command_this_page_can_send_is_gated_on_the_pin walks "
        "`.request` attributes and so cannot see. Use `import bus_client` and "
        "call `bus_client.request(...)`.")


def test_every_command_this_page_can_send_is_gated_on_the_pin():
    """Enumerated from the source, never from a list of today's four names."""
    for name, fn in sorted(_enqueue_functions().items()):
        assert _guards_on_the_pin(fn), (
            f"{name}() (line {fn.lineno}) puts a command on cmd:options without "
            "first checking _may_enqueue. On the public live origin that is an "
            "open tap on the owner's Schwab budget and Claude bill.")


def _control_labels(kids):
    """Every button caption and every input label the page actually built."""
    out = set()
    for e in kids:
        if type(e).__name__ in ("Button", "Switch"):
            out.add(str(getattr(e, "text", "")))
        label = e.props.get("label")
        if label:
            out.add(str(label))
    return out


# Every control whose handler reaches an enqueue, by the caption a visitor sees.
# ⚠ "Refresh now" became "Refresh" with the page-kit migration (2026-09-20) — the
# design retires the two-word form by name. The rename and this set moved in the
# SAME commit: leaving the old caption here would make
# test_the_bare_page_builds_every_control_that_sends_a_command fail and
# test_a_pinned_page_builds_no_control_that_sends_a_command pass vacuously, on a
# caption nothing builds. test_the_refresh_button_is_the_app_s_one_word is the
# guard that the two stay in step.
ENQUEUEING_CONTROLS = {"Refresh", "Explain", "Analyze", "Open", "Date",
                       "Symbol"}


def test_the_bare_page_builds_every_control_that_sends_a_command():
    """The private page is untouched — this is the other half of the proof."""
    assert ENQUEUEING_CONTROLS <= _control_labels(_rendered())


def test_a_pinned_page_builds_no_control_that_sends_a_command():
    for pins in PUBLIC_PINS:
        got = _control_labels(_rendered(**pins)) & ENQUEUEING_CONTROLS
        assert got == set(), f"{pins} still offers {sorted(got)}"


def test_a_pinned_page_keeps_the_controls_that_only_DRAW():
    """The gate is on commanding, not on looking: the overlay switches and the
    Net Prem picker touch nothing but this browser."""
    labels = _control_labels(_rendered(view="GEX", symbol="$SPX"))
    assert "Level movement" in labels and "Spot" in labels


# ── Briefings: a live control that sends no command ────────────────────────
# may_enqueue's rule is about commands, and Briefings sends none — its items
# only ``ui.navigate.to``. It is still the wrong thing to draw on a public
# screen, and worse than a dead button: the route it opens is not served by the
# live process, and what it would open is the OWNER'S PAID Claude briefing.


def _menu_items(kids):
    return [e for e in kids if type(e).__name__ == "MenuItem"]


def _menu_item_captions(kids):
    """The menu-item captions a visitor reads.

    NiceGUI hangs a ``ui.menu_item``'s text on the ``ItemSection`` it wraps, not
    on the ``MenuItem`` — reading ``MenuItem.text`` returns "" for every one of
    them and would make this assertion vacuously true."""
    return sorted(str(getattr(e, "text", "")) for e in kids
                  if type(e).__name__ == "ItemSection")


def test_the_bare_page_still_offers_its_briefings():
    """The private page is untouched — the button, the menu and all four slots."""
    kids = _rendered()
    assert "Briefings" in _control_labels(kids)
    assert len(_menu_items(kids)) == 4
    assert _menu_item_captions(kids) == ["EOD recap", "Midday", "Open",
                                         "Premarket"]
    assert [s for s, _t in gamma._SCHED_SLOTS] == ["premarket", "open",
                                                   "midday", "close"]


def test_a_pinned_page_builds_no_briefings_menu():
    """Not hidden — never built. ``_sync_spot_controls`` would only hide it on
    the Net Prem view, so on the three symbol screens it was fully clickable."""
    for pins in PUBLIC_PINS:
        kids = _rendered(**pins)
        assert "Briefings" not in _control_labels(kids), pins
        assert _menu_items(kids) == [], pins
        assert _menu_item_captions(kids) == [], pins
        assert not [e for e in kids if type(e).__name__ == "Menu"], pins


def _clickable_menu_items(kids):
    """Menu items actually wired to a click handler.

    Counted as ITEMS, not as listeners: NiceGUI attaches TWO click listeners to
    a ``ui.menu_item`` — the caller's handler and the menu's own auto-close — so
    a listener count is 2x the number of things a visitor can press."""
    return [e for e in kids if type(e).__name__ == "MenuItem"
            and any(ls.type == "click"
                    for ls in getattr(e, "_event_listeners", {}).values())]


def test_a_pinned_page_offers_no_route_the_live_process_does_not_serve():
    """The reason the menu goes, stated as the thing a visitor could reach.

    Every briefing item navigates to ``/options/analyze?slot=…``; the live
    process registers only the fourteen screens in ``live_screens.SCREENS``. The
    bare-page assertion is what stops this being vacuous — with no menu items to
    find, "no click handlers" is true of a page that never had any."""
    assert len(_clickable_menu_items(_rendered())) == 4
    for pins in PUBLIC_PINS:
        assert _clickable_menu_items(_rendered(**pins)) == [], pins


# ── a PINNED render reads only the keys it can draw from ───────────────────
# ``render(view="Net Prem")`` pins no symbol, so ``snapshot_view(None)`` is
# ``options:gamma`` — the PRIVATE page's shared slot, holding whatever the owner
# last looked at. The Net Prem branch of ``_render_view`` returns before the
# snapshot is ever read, so the public process was polling that key every two
# seconds and deserializing the owner's snapshot every minute to discard it.


def test_the_private_page_reads_the_snapshot_on_every_view():
    assert gamma.reads_snapshot(None) is True


def test_a_pinned_net_prem_screen_needs_no_gamma_snapshot():
    assert gamma.reads_snapshot("Net Prem") is False


def test_every_other_pinned_view_still_reads_the_snapshot():
    """Checked rather than assumed — Flow draws ``flow`` + ``prem_ladder`` from
    the MAIN payload, so it needs the snapshot even though it needs no history."""
    for v in gamma._VIEW_ORDER:
        if v != "Net Prem":
            assert gamma.reads_snapshot(v) is True, v


def test_an_unknown_view_pin_still_reads_the_snapshot():
    """A bad pin resolves to GEX (``_resolve_view`` is total), and GEX needs it —
    a degraded pin must not also silently stop reading."""
    assert gamma.reads_snapshot("Nonsense") is True


def test_the_net_prem_screen_polls_neither_the_private_key_nor_the_reports():
    got = gamma.polled_views(None, "Net Prem")
    assert got == ["options:gex_status", "options:net_premium"]
    # Named explicitly: that key is the PRIVATE page's shared slot, and it is
    # what an unpinned symbol resolves to.
    assert gamma.snapshot_view(None) == "options:gamma"
    assert "options:gamma" not in got


def test_a_pinned_symbol_screen_polls_its_own_published_key_and_no_reports():
    got = gamma.polled_views("SPY", "Flow")
    assert got == ["options:gex_status", "options:net_premium",
                   "options:gamma_pub:SPY"]


def test_the_private_page_polls_every_view_it_ever_did():
    """The other half: nothing was dropped from the page that draws all of it."""
    got = gamma.polled_views(None, None)
    assert set(got) == {
        "options:gamma", "options:gex_status", "options:net_premium",
        "options:gamma_explain", "options:gamma_analyze",
        "options:gamma_briefings", "options:gamma_history",
        "options:gamma_analyze_premarket", "options:gamma_analyze_open",
        "options:gamma_analyze_midday", "options:gamma_analyze_close"}
    assert len(got) == len(set(got))


def _reads_during_build(**pins):
    """Every cache view the page BUILD asks the bus for."""
    import bus_client as _bc

    seen, orig = [], (_bc.read, _bc.read_version, _bc.read_versions)
    _bc.read = lambda v: (seen.append(v), orig[0](v))[1]
    _bc.read_version = lambda v: (seen.append(v), orig[1](v))[1]
    _bc.read_versions = lambda vs: (seen.extend(vs), orig[2](vs))[1]
    try:
        _rendered(**pins)
    finally:
        _bc.read, _bc.read_version, _bc.read_versions = orig
    return seen


def test_the_net_prem_screen_never_touches_the_private_gamma_key():
    """Behavioural, not source-level: nothing in the page build asks for it."""
    assert "options:gamma" not in _reads_during_build(view="Net Prem")


def test_the_private_page_still_seeds_the_private_gamma_key():
    assert "options:gamma" in _reads_during_build()


def _run_poll(kids):
    """Drive the page's own 2 s poll once, and return the views it asked for."""
    import asyncio

    import bus_client as _bc

    poll = [t.callback for t in kids if type(t).__name__ == "Timer"
            and getattr(t.callback, "__name__", "") == "_poll"]
    assert len(poll) == 1, "the version-poll timer moved"
    seen, orig = [], _bc.read_versions
    _bc.read_versions = lambda vs: (seen.append(list(vs)), orig(vs))[1]
    try:
        asyncio.run(poll[0]())
    finally:
        _bc.read_versions = orig
    assert len(seen) == 1
    return seen[0]


@pytest.mark.parametrize("pins", [{}, *PUBLIC_PINS])
def test_the_poll_asks_for_exactly_polled_views_and_indexes_nothing_else(pins):
    """The drift guard, and the reason ``polled_views`` may be pure.

    ``_poll`` indexes the returned dict by name, so a key it reads that the list
    omits raises KeyError HERE rather than every two seconds in a browser. Driving
    the real timer callback is what makes that true — a source assertion could
    not."""
    assert _run_poll(_rendered(**pins)) == gamma.polled_views(
        pins.get("symbol"), pins.get("view"))


def _navigations(kids, monkeypatch, bump):
    """Drive one _poll tick with ``bump`` views version-bumped, and return every
    URL the page tried to open."""
    import asyncio

    from nicegui import ui

    went = []
    monkeypatch.setattr(ui.navigate, "to",
                        lambda target, *a, **k: went.append(target))
    for view in bump:
        bus_client.bus().cache_set(f"cache:{view}", {"generated_at": "2026-09-07"})
    poll = next(t.callback for t in kids if type(t).__name__ == "Timer"
                and getattr(t.callback, "__name__", "") == "_poll")
    asyncio.run(poll())
    return went


_REPORT_VIEWS = ("options:gamma_explain", "options:gamma_analyze",
                 "options:gamma_history")


def test_the_bare_page_opens_the_report_it_asked_for(monkeypatch):
    """The watchers exist to open the result of a click THIS page made."""
    went = _navigations(_rendered(), monkeypatch, _REPORT_VIEWS)
    assert len(went) == 3


def test_a_pinned_page_opens_no_report_it_could_never_have_asked_for(monkeypatch):
    """With the buttons gone the watchers have no click to complete — and the
    version they watch moves when the OWNER clicks Explain on the PRIVATE app.
    Left wired, one private click pops a tab in every anonymous visitor's
    browser, pointed at a route the live process does not even serve."""
    went = _navigations(_rendered(symbol="SPY", view="Flow"), monkeypatch,
                        _REPORT_VIEWS)
    assert went == []


# ── the ``?view=`` ROUTE parameter ──────────────────────────────────────────
# ``gamma.render`` has taken a ``view`` pin since the public live screens; until
# 2026-09-08 the ``@_page`` function took no parameters, so ``/options/gamma?
# view=Flow`` was accepted by the router and silently ignored: a link asking for
# one view would have opened the default GEX view, and nothing would have
# raised. (Found when the site's Gallery, retired 2026-10-24, captured three
# views through it.)
#
# ⚠ A ``@ui.page`` function's signature IS the query-parameter surface (see
# ``live_main._register`` for the injection this repo already closed). These
# tests are the other half of that rule: the parameter is fine BECAUSE its value
# only ever reaches ``_resolve_view``, which is total.

@contextlib.contextmanager
def _no_chrome():
    """``main._layout`` reduced to a bare container.

    The real one reads the bus, builds the rail and the tab strip — none of
    which this file is about, and all of which would drown the page's own
    elements in the tree these tests read."""
    from nicegui import ui
    with ui.card():
        yield


def _route_rendered(monkeypatch, **query):
    """Render the page THROUGH ``main.options_gamma_page`` and return its tree.

    The point of going through the route function rather than calling
    ``gamma.render`` directly: a signature check alone passes against a page
    that declares ``view`` and drops it on the floor."""
    import main
    from nicegui import ui

    monkeypatch.setattr(main, "_layout", lambda *a, **k: _no_chrome())
    bus_client.reset()
    with ui.card() as card:
        main.options_gamma_page(**query)
    return list(card.descendants())


def test_the_gamma_route_declares_a_view_query_parameter():
    """Declared, and optional so the bare route pins nothing."""
    import main
    p = inspect.signature(main.options_gamma_page).parameters.get("view")
    assert p is not None, "/options/gamma takes no ?view= — the pin is ignored"
    assert p.default is None, (
        "the bare route must pin nothing, exactly as before the parameter "
        "existed — a non-None default would silently pin every navigation")


def test_fastapi_binds_the_view_pin_from_the_QUERY_STRING():
    """The half a signature check cannot reach.

    Every test below calls the page function in Python, which proves the value
    travels once it arrives — not that ``?view=Flow`` in a URL is where it comes
    from. A parameter FastAPI classified as a path or body field would satisfy
    all of them and still leave every ``?view=`` link opening the same view. Read
    off the route's own dependant, which is what the router consults per
    request, and checked beside ``/sentiment/momentum`` so the shipped precedent
    says what a correctly-wired pin looks like."""
    import main
    bound = {r.path: {q.name for q in r.dependant.query_params}
             for r in main.app.routes
             if getattr(r, "path", "") in ("/options/gamma", "/sentiment/momentum")
             and hasattr(r, "dependant")}
    assert bound.get("/sentiment/momentum") == {"level"}, "the precedent moved"
    assert bound.get("/options/gamma") == {"view", "tab"}


def test_the_view_query_is_handed_to_the_render(monkeypatch):
    """Driven, not merely declared: patch the render, read what it got."""
    import main
    got = {}
    monkeypatch.setattr(main, "_layout", lambda *a, **k: _no_chrome())
    monkeypatch.setattr(gamma, "render", lambda **kw: got.update(kw))
    main.options_gamma_page(view="Flow")
    assert got == {"view": "Flow", "tab": None}


def test_the_bare_route_hands_the_render_no_pin_at_all(monkeypatch):
    """The PRIVATE page is not to change. ``view=None`` is what it has always
    been called with, and it is what keeps the picker and the four command
    buttons (see may_enqueue)."""
    import main
    got = {}
    monkeypatch.setattr(main, "_layout", lambda *a, **k: _no_chrome())
    monkeypatch.setattr(gamma, "render", lambda **kw: got.update(kw))
    main.options_gamma_page()
    assert got == {"view": None, "tab": None}


def test_the_bare_route_still_builds_the_whole_view_picker(monkeypatch):
    """End to end, with the real render: no query string ⇒ the whole of
    Dealer Positioning's picker."""
    assert _view_tab_names(_route_rendered(monkeypatch)) == set(gamma.view_order())


def test_a_pinned_route_renders_that_one_view(monkeypatch):
    """The pin reaches the page's OWN behaviour, not just its argument list.

    A pinned render builds no picker (``shows_view_picker``) — which is also the
    visible consequence of wiring this parameter."""
    assert _view_tab_names(_route_rendered(monkeypatch, view="Flow")) == set()


def test_an_unknown_view_coerces_to_the_default_instead_of_raising(monkeypatch):
    """``?view=nonsense`` is a stranger's string on a page behind the login. It
    must render, and render the DEFAULT — ``_resolve_view`` is total for exactly
    this reason. Asserted through the route, not on the helper."""
    junk = _route_rendered(monkeypatch, view="nonsense")
    gex = _route_rendered(monkeypatch, view="GEX")
    gex_again = _route_rendered(monkeypatch, view="GEX")
    netprem = _route_rendered(monkeypatch, view="Net Prem")

    def shape(kids):
        return [(type(e).__name__, str(getattr(e, "text", "") or "")) for e in kids]

    # Stated first so a future one-shot per-render stash (the handoff symbol is
    # already one) fails HERE, saying repeated renders differ, rather than in the
    # comparison below saying the coercion broke.
    assert shape(gex) == shape(gex_again), (
        "two identical renders differ, so comparing renders proves nothing")
    assert shape(junk) == shape(gex), "an unknown pin did not fall back to GEX"
    # ...and the fallback is a real comparison only because a DIFFERENT pin
    # really does render a different page. Without this, the assertion above
    # would also pass against a route that ignored the parameter entirely.
    assert shape(junk) != shape(netprem)


# ── the ``?tab=`` ROUTE parameter (2026-10-15) ──────────────────────────────
# One address per subtab on the PRIVATE page: ``/options/gamma?tab=flow``. Not
# the ``?view=`` pin above — that one is a public screen (no picker, no
# commands); ``tab`` only chooses which subtab opens, and the page rewrites it
# as the reader clicks.

def _picker(kids):
    """The view-picker ``ui.tabs`` element, or None when none was built."""
    for e in kids:
        if type(e).__name__ == "Tabs":
            names = {t.props.get("name") for t in e.descendants()
                     if type(t).__name__ == "Tab"}
            if names and names <= set(gamma._VIEW_ORDER):
                return e
    return None


def test_every_subtab_has_its_own_slug_and_the_slug_opens_it():
    slugs = [gamma.tab_slug(v) for v in gamma._VIEW_ORDER]
    assert slugs == ["gamma", "charm", "delta", "vanna", "net-prem", "flow",
                     "open-interest"]
    for v in gamma._VIEW_ORDER:
        assert gamma.view_for_tab(gamma.tab_slug(v)) == v


def test_a_tab_value_is_matched_loosely_and_refused_totally():
    """The slug or the engine key, any case. Anything else is None, never an
    exception: it is a stranger's string."""
    assert gamma.view_for_tab("FLOW") == "Flow"
    assert gamma.view_for_tab("gex") == "GEX"
    assert gamma.view_for_tab("Net Prem") == "Net Prem"
    for junk in (None, "", "nonsense", "net_prem", 7, "<script>"):
        assert gamma.view_for_tab(junk) is None
    # The public strip has no Open Interest (its wider chain costs Schwab
    # calls), so its tab cannot name one. Net Prem joined that strip on
    # 2026-12-04, so it is named there as in the app.
    assert gamma.view_for_tab("open-interest") == "Open Interest"
    assert gamma.view_for_tab("open-interest", public=True) is None
    assert gamma.view_for_tab("net-prem", public=True) == "Net Prem"


def test_the_route_opens_the_page_on_the_tab_it_names(monkeypatch):
    """End to end through ``main.options_gamma_page``: the picker is still
    whole (it is not a pin), and it opens on the named subtab. (A tab that moved
    to Net Premium & Flow redirects there: ``test_net_premium_flow.py``.)"""
    kids = _route_rendered(monkeypatch, tab="charm")
    assert _view_tab_names(kids) == set(gamma.view_order())
    assert _picker(kids).value == "Charm"
    assert _picker(_route_rendered(monkeypatch, tab="delta")).value == "DEX"


def test_an_unknown_or_absent_tab_opens_the_default(monkeypatch):
    assert _picker(_route_rendered(monkeypatch)).value == "GEX"
    assert _picker(_route_rendered(monkeypatch, tab="nonsense")).value == "GEX"


def test_a_pin_outranks_a_tab():
    """``?view=`` is a public screen of one view; a ``tab`` cannot move it."""
    assert gamma.first_view("Flow", "open-interest") == "Flow"
    assert gamma.first_view(None, "charm") == "Charm"
    assert gamma.first_view(None, "open-interest", family="flow") == "Open Interest"
    assert gamma.first_view(None, None) == "GEX"


def test_the_address_bar_follows_the_subtab(monkeypatch):
    """Clicking a subtab rewrites ``?tab=`` in place (replaceState: nothing
    listens for Back, so a pushed entry would desync address and page)."""
    from nicegui import ui
    sent = []
    monkeypatch.setattr(ui, "run_javascript", lambda js, **k: sent.append(js))
    with ui.card():
        tabs = ui.tabs(value="GEX")
        gamma.wire_view_tabs(tabs, lambda e: None, None)
    tabs.value = "Net Prem"
    assert len(sent) == 1
    assert "searchParams.set('tab', \"net-prem\")" in sent[0]
    assert "replaceState" in sent[0] and "pushState" not in sent[0]


@pytest.mark.parametrize("pin", [{"view": "Flow"}, {"public": True}])
def test_only_the_private_picker_rewrites_the_address(monkeypatch, pin):
    """A pinned render has no picker; the public /gamma route takes no
    ``tab``, so writing one into its address would promise a link that does
    nothing. The page's own handler is still wired in both."""
    from nicegui import ui
    sent, changed = [], []
    monkeypatch.setattr(ui, "run_javascript", lambda js, **k: sent.append(js))
    with ui.card():
        tabs = ui.tabs(value="GEX")
        gamma.wire_view_tabs(tabs, changed.append, pin.get("view"),
                             pin.get("public", False))
    tabs.value = "Flow"
    assert sent == [] and len(changed) == 1


# ── the page kit frame (2026-09-20) ────────────────────────────────────────
# Phase 2 Task 7. The page gains the app's header line, button vocabulary,
# toast vocabulary and empty style. Every chart fact below it — HEAT_STOPS'
# transparent zero stop, ``interpolation``, the colorAxis present at element
# creation, the press-and-hold tooltip's three attachment sites, ``_set_chart``'s
# recreate-on-kind-change, ``uniform_strike_grid``, the fixed series count and the
# ``_INIT_FLEX`` split — is untouched, and the must-not-change guards at
# the end of this block are green on BOTH sides of the migration by design.


def test_the_gamma_frame_is_the_kit_and_names_the_page():
    """Nothing on screen named this page: its own title went in the 2026-07-11
    dead-space cleanup, so a reader met a symbol dropdown and seven subtabs.

    ⚠ ``stale=False`` is the decision. ``refresh_gamma_current`` genuinely stops
    after the close, so ``alerts.stale_after`` would paint the stamp amber 45
    minutes after 15:20 CT every evening and all weekend — a true reading of the
    key's age and a false one about the page.

    Since 2026-12-05 the title is the family's (Net Premium & Flow draws the
    same render); ``test_net_premium_flow.py`` reads both rendered titles."""
    src = inspect.getsource(gamma.render)
    assert "kit.page()" in src
    assert "kit.header(FAMILY_TITLE[family]" in src
    assert gamma.FAMILY_TITLE["dealer"] == "Dealer Positioning"
    assert "stale=False" in src


def test_the_header_stamps_the_key_this_render_actually_draws_from():
    """PURE. A pinned Net Prem screen pins no SYMBOL, so ``snapshot_view(None)``
    is ``options:gamma`` — the PRIVATE page's shared slot. Stamping that on the
    public Net Prem screen would report the age of a key nothing on screen comes
    from, and make the public process read the owner's private slot to do it."""
    assert gamma.stamp_view() == "options:gamma"
    assert gamma.stamp_view("$SPX", "GEX") == "options:gamma_pub:$SPX"
    assert gamma.stamp_view("SPY", "Flow") == "options:gamma_pub:SPY"
    # The one render that draws no snapshot stamps the key it does draw.
    assert gamma.stamp_view(None, "Net Prem") == "options:net_premium"


def test_the_header_stamp_follows_the_page_s_own_view_resolution():
    """Non-vacuity: the stamp is not a second answer to "which key?" — it is
    ``snapshot_view`` and ``reads_snapshot``, the two the poll already uses, so
    a pin that changes one cannot leave the stamp behind."""
    for pins in [{}, *PUBLIC_PINS]:
        sym, view = pins.get("symbol"), pins.get("view")
        want = (gamma.snapshot_view(sym) if gamma.reads_snapshot(view)
                else "options:net_premium")
        assert gamma.stamp_view(sym, view) == want, pins
    assert "stamp_view(symbol, view)" in inspect.getsource(gamma.render)


def test_the_page_builds_no_button_and_raises_no_toast_of_its_own():
    """The guard in ``test_ui_kit_guard.py`` is the tree-wide form; this is the
    one that names the page, and it is what lets gamma.py's ALLOWED entry go."""
    src = inspect.getsource(gamma)
    assert "ui.button(" not in src
    assert "ui.notify(" not in src
    assert "kit.button(" in src


def test_the_refresh_button_is_the_app_s_one_word():
    """The design retires "Refresh now" by name. ``ENQUEUEING_CONTROLS`` moved
    with it in the same commit, so the two proofs either side of this one keep
    biting rather than going vacuous on a caption nothing builds."""
    labels = _control_labels(_rendered())
    assert "Refresh" in labels
    assert "Refresh now" not in labels


def _fn_body(src, name, until):
    start = src.index(f"def {name}(")
    body = src[start:]
    return body[:body.index(until)]


def test_the_three_tab_opening_actions_hold_their_button_until_the_tab_opens():
    """Explain, Analyze and Open each build something server-side and then open
    a NEW TAB seconds later; none had a wait of any kind, only a toast saying so.
    ``gamma_analyze`` is a PAID Claude call with no rate limit in front of it, so
    a second click is real money.

    ⚠ Every ``kit.set_busy`` sits AFTER the ``if not _may_enqueue: return``
    gate — as a first statement it would break both may_enqueue proofs, which
    ``test_every_command_this_page_can_send_is_gated_on_the_pin`` still proves."""
    src = inspect.getsource(gamma.render)
    for req, watch, btn in (("_request_explain", "_watch_explain", "explain_btn"),
                            ("_request_analyze", "_watch_analyze", "analyze_btn"),
                            ("_open_history", "_watch_history", "hist_open")):
        held = _fn_body(src, req, f"def {watch}(")
        assert f"kit.set_busy({btn})" in held, f"{req} holds no button"
        released = src[src.index(f"def {watch}("):]
        assert f"kit.set_busy({btn}, False)" in released, \
            f"{watch} never releases {btn}"


def test_the_no_snapshot_line_names_no_control_a_public_screen_lacks():
    """PURE. "Fetch a symbol…" is the private page's advice; a pinned public
    screen has no symbol box to fetch with and no Refresh to press."""
    private, public = gamma.no_snapshot_text(True), gamma.no_snapshot_text(False)
    assert "Fetch" in private
    for word in ("Fetch", "Refresh", "symbol"):
        assert word.lower() not in public.lower(), public


def test_the_no_spot_line_names_no_control_a_public_screen_lacks():
    """PURE. Same rule, the other empty state — and the SYMBOL must survive in
    both, because which symbol has no price is the whole content of the line."""
    private = gamma.no_spot_text("SPY", True)
    public = gamma.no_spot_text("SPY", False)
    assert "SPY" in private and "SPY" in public
    assert "Refresh" in private
    assert "Refresh" not in public, public


def test_the_no_greeks_line_names_the_symbol_and_no_control():
    """PURE. 2026-10-19: Schwab sent every Greek as "not computed". The line
    says so for the symbol on screen, and names no button: waiting is all a
    reader on either origin can do."""
    line = gamma.no_greeks_text("SPY")
    assert "SPY" in line and "Schwab" in line and "Greeks" in line
    for word in ("Refresh", "Fetch"):
        assert word not in line, line


class _Vis:
    def __init__(self):
        self.visible, self.text = True, ""

    def set_visibility(self, v):
        self.visible = v


def test_a_flagged_view_shows_the_sentence_in_place_of_the_bars():
    chart, msg, said = _Vis(), _Vis(), []
    msg.visible = False
    shown = gamma.show_no_greeks({"no_greeks": True}, chart, msg, "SPY", said.append)
    assert shown is True
    assert chart.visible is False and msg.visible is True
    assert msg.text == gamma.no_greeks_text("SPY")
    assert said == [""]


def test_an_unflagged_view_is_left_to_draw_its_bars():
    chart, msg, said = _Vis(), _Vis(), []
    msg.visible = False
    for entry in ({}, {"no_greeks": False}, None):
        assert gamma.show_no_greeks(entry, chart, msg, "SPY", said.append) is False
    assert chart.visible is True and msg.visible is False and said == []


def test_render_asks_before_drawing_the_bars():
    """The bar figure is built only on the branch where the view is NOT flagged."""
    src = inspect.getsource(gamma.render)
    gate = src.index("if not show_no_greeks(entry,")
    assert gate < src.index('clock.timed("bar", _plot.bar_figure)(')


def test_the_empty_states_use_the_app_s_one_empty_style():
    """Scoped to the TWO empty states, not to a class string: the "History:"
    caption beside the date picker wears ``opacity-60 text-sm`` too and is a
    field label, which the kit's empty style would centre across the page."""
    src = inspect.getsource(gamma.render)
    assert "kit.empty(no_snapshot_text(_may_enqueue))" in src   # the bar panel
    assert 'kit.empty("")' in src                               # the heatmap panel
    # ...and the wording itself moved out to the pure builders, so a literal
    # here would be a third spelling of a line two origins word differently.
    assert "Fetch a symbol" not in src
    assert "No spot price for" not in src


def test_the_explain_css_is_gone():
    """DEAD, verified three ways: ``gx-explain`` and its children appeared only
    inside the block that defined them with no dynamic ``f"gx-…"`` anywhere, the
    service emits none of those classes, and ``/options/explain`` returns the
    payload's own HTML as a standalone ``HTMLResponse`` — a separate document
    ``ui.add_css`` could never reach."""
    assert not hasattr(gamma, "EXPLAIN_CSS")
    assert "gx-explain" not in inspect.getsource(gamma)


# ── must-not-change: green on BOTH sides of the migration ──────────────────

def test_the_flow_keyframes_css_stays():
    """``[flow]`` survives entirely: ``.fx-pulse`` is the live dot and
    ``.fx-panel``'s crosshair cursor IS the readout affordance, and both live
    inside a raw SVG fragment no component ``.classes()`` can reach."""
    assert "ui.add_css(FLOW_KEYFRAMES_CSS)" in inspect.getsource(gamma.render)


def test_the_chart_row_keeps_the_crosshair_hook_and_its_deliberate_overflow():
    """``gamma-xhair-row`` is the selector ``gamma_plot.crosshair_js`` starts from, so
    dropping it kills the shared bar-to-heatmap crosshair silently, with no
    error. ``relative`` is what the busy scrim anchors to, and
    ``w-[calc(100%+1rem)]`` is a deliberate overflow into the content column's
    padding so the heatmap's right edge reaches the window edge."""
    src = inspect.getsource(gamma.render)
    row = src[src.index("chart_row = ui.row()"):]
    row = row[:row.index("with chart_row:")]
    for token in ("gamma-xhair-row", "relative", "w-[calc(100%+1rem)]",
                  "no-wrap", "gap-0", "items-start"):
        assert token in row, row
    assert ".gamma-xhair-row" in gamma_plot.crosshair_js()


def test_the_wait_stays_the_inline_scrim_on_the_chart_row():
    """``kit.region`` is for a block a repaint REPLACES; this page updates its
    Highcharts elements in place and never clears the row, so a region would be
    a wrapper and nothing more. The scrim must cover the two chart panels."""
    src = inspect.getsource(gamma.render)
    assert "_busy.build_busy(chart_row" in src
    assert "kit.region(" not in src


def test_the_pinned_screens_still_build_no_enqueueing_control_through_the_kit():
    """The gate restated against the kit: a ``kit.button`` built unconditionally
    and merely DISABLED on a pinned render would satisfy every source check here
    and still put the caption on a public screen."""
    for pins in PUBLIC_PINS:
        kids = _rendered(**pins)
        assert not [e for e in kids if type(e).__name__ == "Button"
                    and str(getattr(e, "text", "")) in ENQUEUEING_CONTROLS], pins


# ── The heatmap's value, scale and frame controls (2026-10-09) ──────────────
# docs/plans/2026-10-09-gamma-heatmap-value-scale-frame-design.md

def test_overlay_handler_persists_then_repaints(monkeypatch):
    """One factory serves every overlay control: it stores the choice under its
    key, cast to the setting's own type, and then runs the repaint."""
    stored, ran = {}, []
    monkeypatch.setattr(gamma.app_settings, "set",
                        lambda k, v: stored.__setitem__(k, v))
    handler = gamma.overlay_handler("gamma_spot_interval", int, lambda: ran.append(1))

    class _Event:
        value = "15"
    handler(_Event())
    assert stored == {"gamma_spot_interval": 15}
    assert ran == [1]


def test_the_overlay_handlers_no_longer_live_in_render():
    src = inspect.getsource(gamma.render)
    for name in ("_on_tracks_toggle", "_on_spot_style", "_on_spot_interval"):
        assert f"def {name}(" not in src


def _sided_rows():
    return [("09:30", 100.0, None, None, None, 0,
             {99.0: {"call": 2.0, "put": -8.0, "net": -6.0},
              100.0: {"call": 50.0, "put": -50.0, "net": 0.0},
              101.0: {"call": 9.0, "put": -1.0, "net": 8.0}}),
            ("09:31", 100.0, None, None, None, 0,
             {99.0: {"call": 2.0, "put": -9.0, "net": -7.0},
              100.0: {"call": 55.0, "put": -55.0, "net": 0.0},
              101.0: {"call": 9.0, "put": -2.0, "net": 7.0}})]


def test_heatmap_matrix_net_is_unchanged_by_the_new_argument():
    assert gamma.heatmap_matrix(_sided_rows()) == gamma.heatmap_matrix(_sided_rows(), "net")
    # The balanced strike has zero net in every column, so net drops its row.
    assert gamma.heatmap_matrix(_sided_rows())["y"] == [99.0, 101.0]


def test_heatmap_matrix_size_keeps_the_balanced_strike():
    m = gamma.heatmap_matrix(_sided_rows(), "size")
    assert m["y"] == [99.0, 100.0, 101.0]
    assert m["z"][1] == [100.0, 110.0]          # the largest row on the board
    assert m["z"][0] == [-10.0, -11.0]          # signed by net


def test_heatmap_matrix_calls_and_puts():
    assert gamma.heatmap_matrix(_sided_rows(), "call")["z"][2] == [9.0, 9.0]
    assert gamma.heatmap_matrix(_sided_rows(), "put")["z"][0] == [-8.0, -9.0]


SIDED = {"spot": 100.0, "strike_count": 4, "gex": {
    99.0: {"call": 2.0, "put": -8.0, "net": -6.0},
    100.0: {"call": 50.0, "put": -50.0, "net": 0.0},
    101.0: {"call": 9.0, "put": -1.0, "net": 8.0},
    102.0: {"net": 4.0}}}                          # a cell with no sides stored


def test_bars_draw_one_side_in_calls_and_puts():
    calls = gamma.bars_from_gex(SIDED, 100.0, mode="call")
    puts = gamma.bars_from_gex(SIDED, 100.0, mode="put")
    # The strike with no sides stored has no bar: never a zero bar.
    assert calls["strikes"] == puts["strikes"] == [99.0, 100.0, 101.0]
    assert calls["nets"] == [2.0, 50.0, 9.0]
    assert puts["nets"] == [-8.0, -50.0, -1.0]
    assert calls["projected"] == [None, None, None]


def test_the_balanced_colour_is_no_other_levels_colour():
    taken = {gamma.POS_COLOR, gamma.NEG_COLOR, gamma.FLIP_COLOR,
             gamma.PROJ_FLIP_COLOR, gamma.SPOT_COLOR, gamma.PRICE_LINE}
    assert gamma.BALANCED_COLOR not in taken


def test_refloat_rows_floats_each_grids_keys_and_copies_the_rows():
    """History rows come off the bus with string strike keys, and the list is
    shared by every open tab: the rows handed back are new objects."""
    stored = [[1000, 100.0, None, None, None, 0, {"99.0": {"net": 1.0}}],
              [1060, 100.5, None, None, None, 0, {"100.0": {"net": 2.0}}],
              [1120, 101.0]]                                   # a short row
    before = json.dumps(stored)
    out = gamma.refloat_rows(stored)
    assert out[0] == (1000, 100.0, None, None, None, 0, {99.0: {"net": 1.0}})
    assert list(out[1][6]) == [100.0]
    assert out[2] == (1120, 101.0)
    assert json.dumps(stored) == before
    assert gamma.refloat_rows(None) == [] and gamma.refloat_rows([]) == []


def test_heat_setting_falls_back_on_a_value_it_does_not_know(monkeypatch):
    monkeypatch.setattr(gamma.app_settings, "get", lambda k: "gross")
    assert gamma._heat_setting("gamma_heat_value", gamma._heat.VALUES, "net") == "net"
    monkeypatch.setattr(gamma.app_settings, "get", lambda k: "size")
    assert gamma._heat_setting("gamma_heat_value", gamma._heat.VALUES, "net") == "size"
    monkeypatch.setattr(gamma.app_settings, "get", lambda k: None)
    assert gamma._heat_setting("gamma_heat_value", gamma._heat.VALUES, "net") == "net"


def test_the_heat_value_is_a_stored_setting_that_defaults_to_net():
    import app_settings
    assert app_settings.DEFAULTS["gamma_heat_value"] == "net"


def test_render_builds_the_heat_controls_and_feeds_both_panels():
    src = inspect.getsource(gamma.render)
    assert "heat = HeatControls()" in src
    assert "heat.on_change(_render_view" in src
    paint = src[src.index("def _render_view("):src.index("def _request_refresh(")]
    assert paint.count("heat.read(") == 1
    # bar_figure and heatmap_figure: both from the one dict.
    assert paint.count("**_hk") == 2
    assert paint.count("heat_yrange(") == 1          # one range for both panels
    assert "heat.show_legend(" in paint
    sync = src[src.index("def _sync_spot_controls("):]
    assert "heat.sync(" in sync[:sync.index("\n    spot_style_sel.on_value_change")]


def test_the_hedge_panel_is_built_on_the_band_the_heatmap_was_given():
    """One ``forward`` name feeds both, read from the view's own history payload,
    so the hedge panel always has the heatmap's columns."""
    src = inspect.getsource(gamma.render)
    paint = src[src.index("def _render_view("):]
    assert "forward=forward," in paint
    assert "heatmap_categories(rows, forward)" in paint
    assert 'forward = (state.get("fwd") or {}).get(view)' in paint
    assert "history_forward(payload, sym)" in src


def test_robust_zmax_is_still_reachable_under_its_old_name():
    assert gamma._robust_zmax is gamma._heat.robust_max


_LOCK = {"minutes": 1, "net": 123.0, "call": 77.0, "put": 55.0, "size": 200.0}


def test_the_display_window_is_read_from_config_when_called(monkeypatch):
    """Patched at the accessor, so the value is proven READ, and at call time:
    a saved change needs no restart and matches what options_svc crops to."""
    strikes = [float(s) for s in range(100, 201)]
    assert len(gamma.strikes_around(strikes, 150.0)) == 41            # 20 each side
    monkeypatch.setattr(gamma._heat_cfg, "n_side", lambda: 3)
    assert gamma.strikes_around(strikes, 150.0) == [147.0, 148.0, 149.0, 150.0,
                                                    151.0, 152.0, 153.0]
    big = {"spot": 150.0, "gex": {s: {"net": 1.0} for s in strikes}}
    assert len(gamma.bars_from_gex(big, 150.0)["strikes"]) == 7
    assert len(gamma_plot.bar_figure(big, 150.0)["data"][0]["y"]) == 7
    assert len(gamma.strikes_around(strikes, 150.0, n_side=1)) == 3     # explicit wins


def _frame_rows():
    """Three one-minute rows on a 1-wide ladder 90..110; spot walks 100 → 102."""
    def grid(spot):
        return {float(k): {"call": 10.0 + k - spot, "put": -5.0,
                           "net": 5.0 + k - spot} for k in range(90, 111)}
    return [(i, s, None, None, None, 0, grid(s))
            for i, s in enumerate((100.0, 101.0, 102.0))]


def test_heat_yrange_is_one_range_for_both_panels():
    strikes = [float(k) for k in range(90, 111)]
    # The bars' window (padded 4%), with the spot path (padded 1%):
    # 88.98 … 111.02, widened to the strike ladder and half a row past it.
    lo, hi = gamma.heat_yrange(strikes, 100.0, [98.0, 104.0], "strike", 3)
    assert (lo, hi) == (87.5, 112.5)
    # The spot frame: three strikes each side, and the half row.
    lo, hi = gamma.heat_yrange(strikes, 100.0, [98.0, 104.0], "spot", 3)
    assert (lo, hi) == (-3.5, 3.5)
    # A 5-wide ladder: three strikes tall is 15 points.
    wide = [float(k) for k in range(5700, 5905, 5)]
    lo, hi = gamma.heat_yrange(wide, 5800.0, [], "spot", 3)
    assert (lo, hi) == (-17.5, 17.5)


def test_heat_yrange_sits_on_the_ladder_the_heatmap_draws():
    """The range follows the price path and the 4% pad, then ends half a row past
    a strike of the finest gap, so every row drawn is whole."""
    strikes = [5900.0 + 5 * k for k in range(31)]
    lo, hi = gamma.heat_yrange(strikes, 5975.0, [5968.3, 6061.7], "strike", 20)
    assert (lo - 5900.0) % 5.0 == (hi - 5900.0) % 5.0 == 2.5
    assert lo <= 5894.0 and hi >= 6061.7
    # A mixed ladder ($NDX: 5-wide by the money among 10-wide) snaps to the 5s,
    # the step uniform_strike_grid fills the heatmap's rows to.
    ndx = [20000.0, 20010.0, 20015.0, 20020.0, 20030.0]
    lo, hi = gamma.heat_yrange(ndx, 20015.0, [], "strike", 20)
    assert lo % 5.0 == hi % 5.0 == 2.5


def _change_rows():
    """Four one-minute rows. Strike 100 grows, 101 is flat and nets to zero, and
    102 first appears in the third row."""
    def cell(call, put):
        return {"call": call, "put": put, "net": call + put}
    grids = [{100.0: cell(10.0, -4.0), 101.0: cell(5.0, -5.0)},
             {100.0: cell(12.0, -4.0), 101.0: cell(5.0, -5.0)},
             {100.0: cell(15.0, -5.0), 101.0: cell(5.0, -5.0), 102.0: cell(3.0, -1.0)},
             {100.0: cell(20.0, -5.0), 101.0: cell(5.0, -5.0), 102.0: cell(4.0, -1.0)}]
    return [(60 * i, 100.0, None, None, None, 0, g) for i, g in enumerate(grids)]


class _FakeEl:
    """Stands in for a NiceGUI element in HeatControls."""
    def __init__(self, value=None):
        self.value, self.content, self.enabled, self.visible = value, None, True, True

    def set_enabled(self, on):
        self.enabled = on

    def set_visibility(self, on):
        self.visible = on


def _heat_controls(value="size", scale="locked", frame="strike", show="level"):
    heat = gamma.HeatControls.__new__(gamma.HeatControls)
    heat.value, heat.scale, heat.legend = _FakeEl(value), _FakeEl(scale), _FakeEl()
    heat.frame, heat.show = _FakeEl(frame), _FakeEl(show)
    heat.contours = _FakeEl(False)
    heat.smooth = _FakeEl("off")
    heat._sided, heat._lock, heat._lock_time = True, None, ""
    return heat


# What read() adds when nothing about them is chosen: the strike frame with the
# spot frame's height from config ([window] spot_side), and the level with the
# change window from config ([show] change_window_min).
_STRIKE_FRAME = {"frame": "strike", "half": 10, "show": "level", "contours": None,
                 "change_window_min": 30, "smooth": None}


def test_heat_controls_read_carries_what_to_show(monkeypatch):
    heat = _heat_controls("net", "locked", "strike", "window")
    hk = heat.read(SIDED["gex"], _sided_rows(), [100.0], {})
    assert hk["show"] == "window" and hk["change_window_min"] == 30
    monkeypatch.setattr(gamma._heat_cfg, "change_window_min", lambda: 15)
    assert heat.read(SIDED["gex"], _sided_rows(), [100.0], {})["change_window_min"] == 15
    heat.show.value = "yesterday"
    assert heat.read(SIDED["gex"], _sided_rows(), [100.0], {})["show"] == "level"


def test_heat_controls_give_the_bars_their_basis(monkeypatch):
    rows = _change_rows()
    assert _heat_controls(show="level").basis(rows) is None
    assert _heat_controls(show="open").basis(rows) == rows[0][6]
    monkeypatch.setattr(gamma._heat_cfg, "change_window_min", lambda: 2)
    # Two minutes before the last row (180 s) is 60 s: the second row.
    assert _heat_controls(show="window").basis(rows) == rows[1][6]


def test_both_builders_take_everything_read_returns_in_a_change_view():
    rows = _change_rows()
    heat = _heat_controls("net", "adaptive", "strike", "open")
    data = {"spot": 100.0, "gex": rows[-1][6]}
    hk = heat.read(data["gex"], rows, [100.0, 101.0, 102.0], {})
    bars = gamma_plot.bar_figure(data, 100.0, basis=heat.basis(rows), **hk)["data"][0]
    cells = gamma_plot.heatmap_figure(rows, "GEX", yrange=[95.0, 105.0], **hk)["data"][0]
    assert dict(zip(bars["y"], bars["x"]))[100.0] == 9.0
    assert cells["z"][cells["y"].index(100.0)][3] == 9.0


def test_the_show_picker_is_shown_with_the_others():
    heat = _heat_controls()
    heat.sync("GEX")
    assert heat.show.visible is True
    heat.sync("Open Interest")
    assert heat.show.visible is False


def test_render_gives_the_bars_their_basis():
    src = inspect.getsource(gamma.render)
    paint = src[src.index("def _render_view("):src.index("def _request_refresh(")]
    assert "basis=heat.basis(rows)" in paint


def test_the_heat_show_is_a_stored_setting_that_defaults_to_level():
    import app_settings
    assert app_settings.DEFAULTS["gamma_heat_show"] == "level"


def test_the_show_tooltip_says_what_a_change_is_not():
    """The honest part of the feature: open interest updates once a day, so a
    change in a Greek value is repricing, not new trades."""
    text = gamma._heat.SHOW_HELP
    assert "Open interest updates once a day" in text and "not new trades" in text
    assert "self.show.tooltip(_heat.SHOW_HELP)" in inspect.getsource(gamma.HeatControls)


def _epoch_rows():
    """The sided rows with real clock times: 08:30 and 08:31 local."""
    import datetime as dt
    t0 = int(dt.datetime(2026, 10, 9, 8, 30).timestamp())
    return [(t0 + 60 * i, *r[1:]) for i, r in enumerate(_sided_rows())]


def test_heat_controls_read_gives_both_builders_their_keywords():
    heat = _heat_controls("size")
    rows = _sided_rows()
    hk = heat.read(SIDED["gex"], rows, [99.0, 100.0, 101.0, 102.0], {"scale_lock": _LOCK})
    assert hk == {"mode": "size", "balanced": [100.0], "scale": "locked", "lock": _LOCK,
                  **_STRIKE_FRAME}
    bars = gamma_plot.bar_figure(SIDED, 100.0, **hk)                # both accept them
    heat_fig = gamma_plot.heatmap_figure(rows, "GEX", yrange=[95.0, 105.0], **hk)
    assert heat_fig["data"][0]["zmax"] == 200.0
    assert bars["layout"]["xaxis"]["range"][1] == 77.0


def test_heat_controls_read_without_a_lock_in_the_entry():
    heat = _heat_controls("net", "locked")
    for entry in ({}, None, {"scale_lock": None}):
        hk = heat.read(SIDED["gex"], _sided_rows(), [100.0], entry)
        assert hk["scale"] == "locked" and hk["lock"] is None


def test_heat_controls_fall_back_to_net_when_no_cell_has_sides():
    heat = _heat_controls("size")
    grid = {100.0: {"net": 5.0}}
    rows = [("09:30", 100.0, None, None, None, 0, {100.0: 4.0})]
    hk = heat.read(grid, rows, [100.0], {"scale_lock": _LOCK})
    assert hk == {"mode": "net", "balanced": [], "scale": "locked", "lock": _LOCK,
                  **_STRIKE_FRAME}
    assert heat.value.enabled is False
    assert heat.value.value == "size"        # the reader's choice is kept, not overwritten
    # ...and it comes back by itself when a sided session loads.
    assert heat.read(SIDED["gex"], _sided_rows(), [100.0], {})["mode"] == "size"
    assert heat.value.enabled is True


def test_heat_controls_show_on_the_four_greek_views_only():
    heat = _heat_controls()
    for view, shown in (("GEX", True), ("Vanna", True), ("Flow", False),
                        ("Net Prem", False), ("Open Interest", False)):
        heat.sync(view)
        assert heat.value.visible is shown and heat.legend.visible is shown
        assert heat.scale.visible is shown and heat.frame.visible is shown


def test_heat_controls_legend_carries_the_views_unit():
    heat = _heat_controls()
    heat.show_legend("GEX", {"zmax": 2.5e9, "mode": "size", "scale": "adaptive"})
    assert "$ gamma per 1% move" in heat.legend.content and "+$2.50B" in heat.legend.content
    heat.show_legend("Charm", {"zmax": 2.5e9, "mode": "net", "scale": "adaptive"})
    assert "$" not in heat.legend.content and "+2.50B" in heat.legend.content
    heat.show_legend("GEX", {})
    assert heat.legend.content == ""


def test_heat_controls_legend_says_when_the_lock_was_set():
    heat = _heat_controls("net", "locked")
    hk = heat.read(SIDED["gex"], _epoch_rows(), [100.0], {"scale_lock": _LOCK})
    heat.show_legend("GEX", {"zmax": 123.0, "mode": hk["mode"], "scale": hk["scale"]})
    assert "held since 08:31" in heat.legend.content        # 08:30 + the lock's 1 minute


def test_heat_controls_legend_says_the_lock_is_still_settling(monkeypatch):
    monkeypatch.setattr(gamma._heat_cfg, "lock", lambda: {"minutes": 60, "quantile": 0.95,
                                                          "headroom": 1.5})
    heat = _heat_controls("net", "locked")
    hk = heat.read(SIDED["gex"], _epoch_rows(), [100.0], {"scale_lock": None})
    heat.show_legend("GEX", {"zmax": 9.0, "mode": hk["mode"], "scale": hk["scale"]})
    assert "settling until 09:30" in heat.legend.content


def test_the_legend_does_not_say_settling_once_the_time_has_passed(monkeypatch):
    """No lock although the session is past the minutes it is set from (a
    snapshot that predates the field, or rows the service could not read):
    there is nothing left to wait for, so the scale is said to adapt."""
    monkeypatch.setattr(gamma._heat_cfg, "lock", lambda: {"minutes": 1, "quantile": 0.95,
                                                          "headroom": 1.5})
    heat = _heat_controls("net", "locked")
    rows = _epoch_rows()                       # 08:30 and 08:31: the minute has passed
    hk = heat.read(SIDED["gex"], rows, [100.0], {"scale_lock": None})
    heat.show_legend("GEX", {"zmax": 9.0, "mode": hk["mode"], "scale": hk["scale"]})
    assert "adapts to what is visible" in heat.legend.content
    assert "settling" not in heat.legend.content


def test_heat_controls_legend_in_percent_for_a_share_scale():
    heat = _heat_controls("net", "share")
    hk = heat.read(SIDED["gex"], _epoch_rows(), [100.0], {"scale_lock": _LOCK})
    heat.show_legend("GEX", {"zmax": 8.3, "mode": hk["mode"], "scale": hk["scale"]})
    assert "+8.30%" in heat.legend.content and "share of each column" in heat.legend.content
    assert "$" not in heat.legend.content


def test_heat_controls_read_carries_the_frame_and_its_height(monkeypatch):
    heat = _heat_controls("net", "locked", "spot")
    hk = heat.read(SIDED["gex"], _sided_rows(), [100.0], {})
    assert hk["frame"] == "spot" and hk["half"] == 10
    monkeypatch.setattr(gamma._heat_cfg, "spot_side", lambda: 6)
    assert heat.read(SIDED["gex"], _sided_rows(), [100.0], {})["half"] == 6
    # 0 turns the service's wider crop off; the frame is then the display
    # window tall and shows gaps where a column has no strikes.
    monkeypatch.setattr(gamma._heat_cfg, "spot_side", lambda: 0)
    assert heat.read(SIDED["gex"], _sided_rows(), [100.0], {})["half"] == 20
    heat.frame.value = "sideways"
    assert heat.read(SIDED["gex"], _sided_rows(), [100.0], {})["frame"] == "strike"


def test_both_builders_take_everything_read_returns_in_the_spot_frame():
    heat = _heat_controls("size", "locked", "spot")
    hk = heat.read(SIDED["gex"], _frame_rows(), [99.0, 100.0, 101.0], {"scale_lock": _LOCK})
    yr = gamma.heat_yrange([99.0, 100.0, 101.0], 100.0, [100.0, 102.0],
                           hk["frame"], hk["half"])
    bars = gamma_plot.bar_figure(SIDED, 100.0, yrange=yr, **hk)
    fig = gamma_plot.heatmap_figure(_frame_rows(), "GEX", yrange=yr, **hk)
    assert bars["layout"]["yaxis"]["range"] == fig["layout"]["yaxis"]["range"] == [-10.5, 10.5]


def test_the_spot_frame_hides_the_spot_overlay_pickers():
    """A candle of price against itself is nothing, so the Spot and Bar pickers
    would be dead knobs in this frame."""
    overlays = (_FakeEl(), _FakeEl())
    heat = _heat_controls("net", "locked", "spot")
    heat.sync("GEX", overlays)
    assert [el.visible for el in overlays] == [False, False]
    # The strike frame leaves them as the page set them.
    shown = (_FakeEl(), _FakeEl())
    _heat_controls("net", "locked", "strike").sync("GEX", shown)
    assert [el.visible for el in shown] == [True, True]
    # ...and so does a view with no heatmap, whatever the frame.
    other = (_FakeEl(), _FakeEl())
    heat.sync("Flow", other)
    assert [el.visible for el in other] == [True, True]


def test_render_hands_the_overlay_pickers_to_the_heat_controls():
    """Spot and Bar only. The Level movement switch is NOT handed over: it works
    in the spot frame too, so that frame must never hide it."""
    src = inspect.getsource(gamma.render)
    sync = src[src.index("def _sync_spot_controls("):]
    sync = sync[:sync.index("\n    spot_style_sel.on_value_change")]
    assert "heat.sync(view_toggle.value, (spot_style_sel, spot_int_sel))" in sync
    assert "tracks_sw" not in sync[sync.index("heat.sync("):]
    assert "_sync_spot_controls()" in src[src.index("heat.on_change(_render_view"):][:120]


def test_the_heat_frame_is_a_stored_setting_that_defaults_to_strike():
    import app_settings
    assert app_settings.DEFAULTS["gamma_heat_frame"] == "strike"


def test_the_heat_scale_is_a_stored_setting_that_defaults_to_locked():
    import app_settings
    assert app_settings.DEFAULTS["gamma_heat_scale"] == "locked"


# ── smoothing the heat map's values ──────────────────────────────────────────
# Asked for by the user 2026-10-11. The arithmetic is gamma_heat's own suite;
# these pin where it sits in the figure and how the controls hand it over.


def test_heat_controls_hand_over_the_smoothing_for_the_strength_chosen(monkeypatch):
    heat = _heat_controls()
    args = ({}, [], [], {})
    assert heat.read(*args)["smooth"] is None                  # Off
    monkeypatch.setattr(gamma._heat_cfg, "smooth",
                        lambda: {"minutes": 4.0, "strikes": 1.0})
    for level, want in (("light", {"minutes": 2.0, "strikes": 0.5}),
                        ("medium", {"minutes": 4.0, "strikes": 1.0}),
                        ("strong", {"minutes": 8.0, "strikes": 2.0}),
                        ("off", None), ("nonsense", None)):
        heat.smooth.value = level
        assert heat.read(*args)["smooth"] == want, level


def test_the_smooth_picker_belongs_to_the_heat_map_views():
    heat = _heat_controls()
    heat.sync("GEX")
    assert heat.smooth.visible is True
    heat.sync("Flow")
    assert heat.smooth.visible is False


def test_the_page_starts_at_medium_smoothing():
    """The user's choice (2026-10-11): they asked for real smoothing, so a page
    that has never had the picker touched draws Medium. The picker falls back
    to the same strength when the stored value is not one it knows. The figure
    BUILDER still smooths nothing unless it is handed the widths."""
    import app_settings
    assert app_settings.DEFAULTS["gamma_heat_smooth"] == "medium"
    assert "medium" in gamma._heat.SMOOTHS
    source = inspect.getsource(gamma.HeatControls.__init__)
    assert '_heat_setting("gamma_heat_smooth", _heat.SMOOTHS, "medium")' in source
    assert inspect.signature(gamma_plot.heatmap_figure).parameters["smooth"].default is None


def test_heat_controls_read_hands_over_the_contour_settings_only_when_on(monkeypatch):
    heat = _heat_controls("net")
    args = (SIDED["gex"], _sided_rows(), [99.0, 100.0, 101.0], {})
    assert heat.read(*args)["contours"] is None
    heat.contours.value = True
    assert heat.read(*args)["contours"] == gamma._heat_cfg.contours()
    monkeypatch.setattr(gamma._heat_cfg, "contours", lambda: {"steps": 1})
    assert heat.read(*args)["contours"] == {"steps": 1}       # the accessor is READ


def test_the_contour_switch_shows_with_the_other_heatmap_controls():
    heat = _heat_controls("net")
    heat.sync("GEX")
    assert heat.contours.visible is True
    heat.sync("Flow")
    assert heat.contours.visible is False


def test_contours_are_off_until_asked_for():
    import app_settings
    assert app_settings.DEFAULTS["gamma_heat_contours"] is False


# ── the gravity well ─────────────────────────────────────────────────────────
# Net gamma by strike as ground: valleys where it is positive, hills where it
# is negative, and price as a ball. The arithmetic is gamma_well's own suite;
# these pin the figure and the panel.

WELL = {"spot": 103.0, "strike_count": 5, "gex": {
    90.0: {"net": -4.0}, 95.0: {"net": 0.0}, 100.0: {"net": 10.0},
    105.0: {"net": 2.0}, 110.0: {"net": -6.0}}}
_WELL_SNAP = {"symbol": "TEST", "spot": 103.0, "views": {"GEX": {
    "flip": 96.0, "data": {"spot": 103.0, "strike_count": 5, "gex": {
        "90.0": {"net": -4.0}, "95.0": {"net": 0.0}, "100.0": {"net": 10.0},
        "105.0": {"net": 2.0}, "110.0": {"net": -6.0}}}}}}


def test_view_data_gives_the_builders_float_strike_keys():
    entry = {"data": {"spot": 5.0, "strike_count": 2,
                      "gex": {"100.0": {"net": 1.0}},
                      "hedge_drift_by_strike": {"100.0": 2.0}}}
    assert gamma.view_data(entry) == {
        "spot": 5.0, "strike_count": 2, "gex": {100.0: {"net": 1.0}},
        "hedge_drift_by_strike": {100.0: 2.0}}
    for junk in ({}, None, {"data": "x"}):
        assert gamma.view_data(junk) == {"spot": None, "strike_count": None,
                                         "gex": {}, "hedge_drift_by_strike": {}}


@pytest.fixture
def linear_well(monkeypatch):
    """The plain height, so the figures below read as the nets they are built
    from. The shipped scale is the square root; that is the next test."""
    monkeypatch.setattr(gamma._heat_cfg, "well_height", lambda: "linear")


def test_well_points_are_the_bars_net_values_as_ground(linear_well):
    assert gamma.well_points(WELL, 103.0) == [
        (90.0, 4.0, -4.0), (95.0, 0.0, 0.0), (100.0, -10.0, 10.0),
        (105.0, -2.0, 2.0), (110.0, 6.0, -6.0)]
    assert gamma.well_points(WELL, None) == [] and gamma.well_points({}, 100.0) == []


def test_well_points_take_their_height_scale_from_config(monkeypatch):
    monkeypatch.setattr(gamma._heat_cfg, "well_height", lambda: "root")
    assert gamma.well_points(WELL, 103.0)[0] == (90.0, 2.0, -4.0)     # sqrt(4)
    monkeypatch.setattr(gamma._heat_cfg, "well_height", lambda: "linear")
    assert gamma.well_points(WELL, 103.0)[0] == (90.0, 4.0, -4.0)


def test_the_ridge_panel_hands_the_figure_the_bars_window():
    panel = _ridge_panel(on=True)
    panel.paint("GEX", _RIDGE_SNAP, {"GEX": _ridge_rows()}, "net")
    x = panel.plot.figure["layout"]["xaxis"]
    assert x["range"] == [95.0, 105.0]                       # _RIDGE_SNAP's strikes


class _WellEl:
    """Stands in for the well's switch, chart and caption."""
    def __init__(self, value=None):
        self.value, self.visible, self.text, self.figure = value, None, None, None

    def set_visibility(self, on):
        self.visible = on

    def set_text(self, text):
        self.text = text

    def update_figure(self, figure):
        self.figure = figure


def _well_panel(on=True):
    well = gamma.WellPanel.__new__(gamma.WellPanel)
    well.switch, well.plot, well.note = _WellEl(on), _WellEl(), _WellEl()
    return well


def test_the_well_draws_on_gamma_when_its_switch_is_on():
    well = _well_panel(on=True)
    well.paint("GEX", _WELL_SNAP)
    assert well.switch.visible is True and well.plot.visible is True
    assert well.note.visible is True
    assert [t["name"] for t in well.plot.figure["data"]][-2:] == ["Low point", "Price"]
    assert "positive gamma" in well.note.text and "100.00" in well.note.text
    # The flip the service published, on the strike axis.
    assert 96.0 in [s["x0"] for s in well.plot.figure["layout"]["shapes"]]


def test_the_well_is_hidden_until_its_switch_is_on():
    well = _well_panel(on=False)
    well.paint("GEX", _WELL_SNAP)
    assert well.switch.visible is True                 # the switch is still offered
    assert well.plot.visible is False and well.note.visible is False
    assert well.plot.figure is None


@pytest.mark.parametrize("view", ["Charm", "DEX", "Vanna", "Flow", "Net Prem",
                                  "Open Interest"])
def test_the_well_and_its_switch_belong_to_the_gamma_view_only(view):
    """Valleys and hills are a statement about gamma. Another view's numbers
    drawn as ground would mean nothing."""
    well = _well_panel(on=True)
    well.paint(view, _WELL_SNAP)
    assert well.switch.visible is False
    assert well.plot.visible is False and well.note.visible is False


@pytest.mark.parametrize("snap", [
    None, {}, {"views": {}}, {"views": {"GEX": {}}},
    {"views": {"GEX": {"data": {"spot": None, "gex": {"100.0": {"net": 1.0}}}}}}])
def test_the_well_hides_when_there_is_nothing_to_draw(snap):
    well = _well_panel(on=True)
    well.paint("GEX", snap)
    assert well.plot.visible is False and well.note.visible is False


def test_the_well_says_so_when_there_is_no_gamma_to_draw():
    """Seen on prod the Saturday it shipped: an index's net gamma reads zero at
    every strike outside market hours, and the caption named a "low point"."""
    snap = {"spot": 103.0, "views": {"GEX": {"data": {"spot": 103.0, "gex": {
        "90.0": {"net": 0.0}, "100.0": {"net": 0.0}, "110.0": {"net": 0.0}}}}}}
    well = _well_panel(on=True)
    well.paint("GEX", snap)
    assert well.plot.visible is True
    assert well.note.text == ("Net gamma is zero at every strike shown, so there "
                              "is no ground to draw.")
    assert not {"Price", "Low point"} & {t["name"] for t in well.plot.figure["data"]}


def test_the_well_is_off_until_asked_for():
    import app_settings
    assert app_settings.DEFAULTS["gamma_well"] is False


def test_render_builds_mounts_and_paints_the_panels_under_the_charts():
    """One object for the well and the ridge plot, so render holds three lines
    for both of them."""
    src = inspect.getsource(gamma.render)
    assert "under = UnderCharts(lambda: _render_view())" in src
    assert "under.mount()" in src
    paint = src[src.index("def _render_view("):]
    paint = paint[:paint.index("\n    def ", 10)]
    # Before every early return, so each view (and no snapshot) hides them.
    call = ('under.paint(view_toggle.value, state["snap"], state.get("hist"), '
            'heat.value.value)')
    assert paint.index(call) < paint.index("return")


class _Panel:
    def __init__(self):
        self.calls = []

    def mount(self):
        self.calls.append("mount")

    def paint(self, *args):
        self.calls.append(("paint", args))


def test_under_charts_hands_each_panel_what_it_needs():
    under = gamma.UnderCharts.__new__(gamma.UnderCharts)
    under.well, under.ridge = _Panel(), _Panel()
    under.mount()
    under.paint("GEX", {"s": 1}, {"GEX": []}, "size")
    assert under.well.calls == ["mount", ("paint", ("GEX", {"s": 1}))]
    assert under.ridge.calls == ["mount", ("paint", ("GEX", {"s": 1}, {"GEX": []}, "size"))]


def test_under_charts_hands_both_panels_the_narrow_layout():
    under = gamma.UnderCharts.__new__(gamma.UnderCharts)
    under.well, under.ridge = _Panel(), _Panel()
    fit = gamma.NarrowFit.__new__(gamma.NarrowFit)
    assert under.fitted(fit) is fit
    assert under.well.fit == under.ridge.fit == fit.other


# ── the ridge plot ───────────────────────────────────────────────────────────
# One by-strike profile every so many minutes, stacked front to back. The
# arithmetic is gamma_ridge's own suite; these pin the figure and the panel.

def _ridge_rows(minutes=65, sided=True):
    """One reading a minute from 08:30: strike 100 grows through the session
    (+1 a minute) and strike 95 is a steady -5."""
    import datetime as dt
    t0 =int(dt.datetime(2026, 10, 9, 8, 30).timestamp())
    rows = []
    for i in range(minutes):
        cells = {95.0: -5.0, 100.0: 10.0 + i, 105.0: 2.0}
        grid = {k: ({"call": max(v, 0.0) + 0.5, "put": min(v, 0.0) - 0.5, "net": v}
                    if sided else v) for k, v in cells.items()}
        rows.append((t0 + 60 * i, 100.0 + 0.01 * i, None, None, None, 0, grid))
    return rows


_RIDGE_SNAP = {"symbol": "TEST", "spot": 100.5, "views": {"GEX": {"data": {
    "spot": 100.5, "gex": {"95.0": {"net": -5.0}, "100.0": {"net": 74.0},
                           "105.0": {"net": 2.0}}}}}}


def test_ridge_model_draws_a_profile_each_half_hour_and_now():
    ridges, mode = gamma.ridge_model(_ridge_rows(), "net", 90.0, 110.0)
    assert mode == "net"
    assert [gamma._fmt_ts(r["ts"]) for r in ridges] == ["08:30", "09:00", "09:30", "09:34"]
    assert [r["baseline"] for r in ridges] == [3.0, 2.0, 1.0, 0.0]
    # Strike 100's real value is in each ridge, and it grows.
    assert [dict((p[0], p[3]) for p in r["points"])[100.0] for r in ridges] == [
        10.0, 40.0, 70.0, 74.0]


def test_ridge_model_follows_the_value_being_drawn():
    ridges, mode = gamma.ridge_model(_ridge_rows(), "put", 90.0, 110.0)
    assert mode == "put"
    assert all(p[3] <= 0 for r in ridges for p in r["points"])


def test_ridge_model_falls_back_to_net_when_the_cells_have_no_sides():
    """A session stored before cells carried a call and a put has nothing to
    draw in Calls, and the title must then say net, not calls."""
    ridges, mode = gamma.ridge_model(_ridge_rows(sided=False), "call", 90.0, 110.0)
    assert mode == "net" and any(r["points"] for r in ridges)


def test_ridge_model_reads_its_settings(monkeypatch):
    monkeypatch.setattr(gamma._heat_cfg, "ridge", lambda: {
        "every_min": 15, "overlap": 2.0, "height": "linear"})
    ridges, _mode = gamma.ridge_model(_ridge_rows(), "net", 90.0, 110.0)
    assert [gamma._fmt_ts(r["ts"]) for r in ridges] == [
        "08:30", "08:45", "09:00", "09:15", "09:30", "09:34"]
    # Strike 100 peaks each ridge at 10, 25, 40, 55, 70, 74: the typical one
    # (55, at 09:15) spans the overlap and the front one is past it.
    rise = [dict((p[0], p[2] - p[1]) for p in r["points"])[100.0] for r in ridges]
    assert rise[3] == pytest.approx(2.0)
    assert rise[-1] == pytest.approx(2.0 * 74 / 55)


def _ridge_panel(on=True):
    panel = gamma.RidgePanel.__new__(gamma.RidgePanel)
    panel.switch, panel.plot = _WellEl(on), _WellEl()
    return panel


def test_the_ridge_plot_draws_the_views_history_when_its_switch_is_on():
    panel = _ridge_panel(on=True)
    panel.paint("GEX", _RIDGE_SNAP, {"GEX": _ridge_rows()}, "net")
    assert panel.switch.visible is True and panel.plot.visible is True
    names = [t["name"] for t in panel.plot.figure["data"]]
    assert list(dict.fromkeys(names)) == ["08:30", "09:00", "09:30", "09:34", "Price"]


def test_the_ridge_plot_is_hidden_until_its_switch_is_on():
    panel = _ridge_panel(on=False)
    panel.paint("GEX", _RIDGE_SNAP, {"GEX": _ridge_rows()}, "net")
    assert panel.switch.visible is True and panel.plot.visible is False
    assert panel.plot.figure is None


@pytest.mark.parametrize("view, offered", [
    ("GEX", True), ("Charm", True), ("DEX", True), ("Vanna", True),
    ("Flow", False), ("Net Prem", False), ("Open Interest", False)])
def test_the_ridge_switch_is_offered_on_the_four_greek_views(view, offered):
    panel = _ridge_panel(on=True)
    panel.paint(view, _RIDGE_SNAP, {}, "net")
    assert panel.switch.visible is offered
    assert panel.plot.visible is False                 # no history for it here


@pytest.mark.parametrize("snap, hist", [
    (None, {"GEX": "rows"}), ({}, {}), (_RIDGE_SNAP, None), (_RIDGE_SNAP, {}),
    (_RIDGE_SNAP, {"GEX": []}), (_RIDGE_SNAP, {"Charm": "other"})])
def test_the_ridge_plot_hides_when_there_is_nothing_to_draw(snap, hist):
    panel = _ridge_panel(on=True)
    if hist and hist.get("GEX") == "rows":
        hist = {"GEX": _ridge_rows()}
    if hist and hist.get("Charm") == "other":
        hist = {"Charm": _ridge_rows()}
    panel.paint("GEX", snap, hist, "net")
    assert panel.plot.visible is False


def test_the_ridge_plot_draws_only_the_strikes_the_bars_show():
    """The window is the bars' own, so a strike far from price is on neither."""
    rows = _ridge_rows()
    wide = [(r[0], r[1], None, None, None, 0, {**r[6], 500.0: {
        "call": 9.0, "put": -1.0, "net": 8.0}}) for r in rows]
    panel = _ridge_panel(on=True)
    panel.paint("GEX", _RIDGE_SNAP, {"GEX": wide}, "net")
    xs = [x for t in panel.plot.figure["data"] for x in t["x"] if x is not None]
    assert min(xs) >= 95.0 and max(xs) <= 105.0


def test_the_ridge_plot_is_off_until_asked_for():
    import app_settings
    assert app_settings.DEFAULTS["gamma_ridge"] is False
