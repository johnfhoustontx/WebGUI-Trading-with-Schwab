"""Simulator page (Tier-3 reader) — Replay, What-if price sweep + IV-shock.

This page holds **no engine call**: the ChainSnapshot fetch + both sweep engines
(``WhatIfEngine``/``IVShockEngine`` over the snapshot) live in
``services/options_svc/compute`` (``sim_fetch``/``sim_run``). The snapshot is a
Python object that can't be JSON-serialized whole, so it stays in-process in the
service; this page only ever sees the JSON-safe selector **meta** and the
computed **sweep rows**.

Interaction model:

* **Enter / tab out / Load** on the shared entry panel's ticker → enqueue
  ``sim_fetch``; a version-poll on ``options:sim_meta`` populates the **leg
  table** (``pages.options.leg_editor``, ``layout="table"``) — its expiry and
  strike choices pull from the cached meta — and one on ``options:sim_chain``
  paints the **chain grid** from the same fetch. Clicking a Bid in the grid adds
  a short leg, an Ask a long one; a pill on the expiry strip moves every leg.
* Picking a **strategy** (the dropdown) or any **leg edit** (add/remove/type/
  side/strike/expiry/qty) → enqueue both ``sim_run`` + ``sim_replay`` with the
  current legs (discrete, immediate); a version-poll on ``options:sim_result`` /
  ``options:sim_replay`` repaints the figures from the cached rows.
* A Δt / IV-mult **slider** change → enqueue ``sim_run``; the What-if ``dt`` is
  ELAPSED days from now (per-leg decay).
* The **ΔS** slider is purely a CLIENT-SIDE overlay line on the what-if chart
  (``target_s = spot*(1+ΔS/100)``) — it NEVER enqueues a command.

Sliders fire on every drag step, so ``sim_run`` is **debounced**: a slider change
only stashes the latest params; a short ``ui.timer`` flushes the most recent
params at most ~every 0.4 s. Strategy/leg edits enqueue immediately (they're
discrete). The pure figure builders (``whatif_figure``/``replay_figure`` +
``_records``/``_plotline``) are unit-tested. Charts render via Highcharts
(``ui.highchart``). The leg payload sent to the SIMULATOR commands uses ``kind``
(NOT ``option_type``) — the editor returns ``option_type``, so it is mapped.

**Readouts (2026-09-11).** Every number the page states — the six position
tiles, the What-if readout line, the Days-slider range and snaps, the structure
warnings, the IV-shock table, the Replay cursor line — comes from the PURE
``sim_view`` module. This file holds widgets and wiring only.

**The frame is ``pages/ui_kit.py``'s (2026-09-20)** — one header line with the
snapshot's Updated stamp, the app surface and the app's one empty line. The page
injects no CSS and wears no scope class of its own. ⚠ Its two charts mount
HIDDEN (one in an inactive tab panel, one until a result lands), so every path
that reveals one goes through ``_show_chart`` and reflows it: see the comment
above that function.
"""
import screen_names
import bus_client
import page_help as _page_help
from nicegui import ui

from pages.ui_guard import guard

from .inputs import should_load
# The app-wide dark-navy vocabulary. The page injects no CSS and wears no scope
# class of its own: the boxed q-fields, the narrow leg-table tracks and the tab
# chrome it needs are the SAME rules, shipped app-wide as ``theme.APP_FIELD_CSS``
# under ``ns-app`` by both entrypoints (2026-09-20).
from .theme import (CARD, EYEBROW, BTN, LABEL, MUTED, TXT_POS, TXT_NEG, TXT_WARN)
from .theme import NEG_HEX, POS_HEX
from .theme import THEME as _THEME
from . import page_state as _ps
# The ONE position shared with the Calculator (replaces the copy buttons).
from . import shared_position as _shared

# Persisted (single-user) Simulator input snapshot — survives navigation + browser
# reload, resets on a webgui restart (same as the other persisting pages). The pure
# snapshot/merge/precedence helpers live in page_state.py.
_SIM_KEYS = ("symbol", "strategy", "legs", "dt", "mult", "lookback", "ds", "active_tab")
_SIM_DEFAULTS = {"symbol": "SPY", "strategy": "PCS", "legs": [], "dt": 5.0,
                 "mult": 1.5, "lookback": "auto", "ds": 0.0, "active_tab": "Price & Time"}

# The view tabs, in order (2026-09-12): named for what you change — price and
# time, volatility — and the look back at real prices last. Tab VALUES are these
# names, so a snapshot saved under the old ones ("Replay", "What-if", "IV shock")
# falls back to the first tab.
TAB_PRICE_TIME = "Price & Time"
TAB_VOLATILITY = "Volatility"
TAB_HISTORY = "History"
SIM_TABS = (TAB_PRICE_TIME, TAB_VOLATILITY, TAB_HISTORY)
_LAST_SIM: dict = {}

SPOT_COLOR = "#ffd54f"
TARGET_COLOR = "#42a5f5"

# Position tiles (2026-09-11). Tone maps the finite {pos, neg, neutral} set onto
# fixed classes (the Tailwind-first rule: never a runtime-built colour); repaints
# swap them with ``.classes(remove=_TONE_REMOVE, add=…)`` so they never stack.
_THEME_P = _THEME["palette"]
_TILE = (f"border border-[{_THEME_P['card_border']}] rounded-[8px] "
         f"bg-[{_THEME_P['input_bg']}] px-3 py-2 min-w-0")   # UI-04: from the theme
_TILE_VALUE = "text-lg font-semibold tabular-nums leading-tight"
_TONE_CLASS = {"pos": TXT_POS, "neg": TXT_NEG, "neutral": "text-[#eaf0fb]"}
_TONE_REMOVE = " ".join(_TONE_CLASS.values())

# P/L payoff palette (What-if) — green profit zone above zero, red loss
# zone below, on the dark dashboard navy. The fills are vertical gradients
# (strongest at the extremes, fading toward the zero/breakeven line); the faint
# *_BAND colors wash the full profit/loss half-planes behind the curve.
PNL_GREEN = POS_HEX   # the theme's one pair (audit UI-02)
PNL_RED = NEG_HEX
_PNL_GREEN_FILL = {"linearGradient": {"x1": 0, "y1": 0, "x2": 0, "y2": 1},
                   "stops": [[0, "rgba(52,211,153,0.45)"], [1, "rgba(52,211,153,0.04)"]]}
_PNL_RED_FILL = {"linearGradient": {"x1": 0, "y1": 0, "x2": 0, "y2": 1},
                 "stops": [[0, "rgba(248,113,113,0.04)"], [1, "rgba(248,113,113,0.45)"]]}
# What-if tooltip: price and P/L to exactly two decimals, sign before the "$".
_WHATIF_TOOLTIP_JS = (
    "function(){var y=this.y;"
    "var m=Math.abs(y).toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2});"
    "return 'Price <b>'+this.x.toFixed(2)+'</b><br/>P/L <b>'"
    "+(y<0?'-':'')+'$'+m+'</b>';}"
)
_BAND_GREEN = "rgba(52,211,153,0.06)"
_BAND_RED = "rgba(248,113,113,0.06)"


def _records(df):
    """Normalize a DataFrame or list-of-dicts to a list of dict rows."""
    if hasattr(df, "to_dict"):
        return df.to_dict("records")
    return list(df or [])


def _plotline(value, color, dash=None, width=2):
    """Highcharts plotLine dict (vertical on an xAxis, horizontal on a yAxis)."""
    pl = {"value": value, "color": color, "width": width, "zIndex": 3}
    if dash:
        pl["dashStyle"] = dash
    return pl


_DARK_AXIS = {"labels": {"style": {"color": "#bdbdbd"}},
              "gridLineColor": "rgba(255,255,255,0.06)",
              "lineColor": "rgba(255,255,255,0.15)"}


def whatif_pnl(df, spot, baseline=None):
    """``[S, P/L]`` pairs where ``P/L = theo_price(S) − baseline``.

    The What-if rows carry the position's signed theo *value* in DOLLARS (the ×100
    contract multiplier is applied by the service). When ``baseline`` is given (the
    service's ``whatif_baseline`` — the position's value at the current spot AND
    current time = the entry mark), the curve is **profit / loss from entry**: it
    matches the Calculator's ``entry_credit + value(S,t)`` (profit caps at the net
    credit, loss floors at width−credit), splitting cleanly into a green profit zone
    above zero and a red loss zone below.

    With no ``baseline`` it falls back to the legacy "zero at spot" subtraction (the
    row nearest spot) — kept for back-compat and pre-update cached results."""
    rows = _records(df)
    if not rows:
        return []
    if baseline is None:
        baseline = (min(rows, key=lambda r: abs(r["S"] - spot)).get("theo_price", 0)
                    if spot is not None else 0)
    return [[r["S"], r.get("theo_price", 0) - baseline] for r in rows]


def whatif_figure(df, spot, target_s=None, baseline=None):
    """Profit/loss payoff: underlying price (S) vs position **P/L** in dollars
    (theo value relative to the entry ``baseline`` — see ``whatif_pnl``).

    Styled to match the dashboard payoff mock: an **area** with Highcharts y-zones
    at the ``0`` threshold paints a green profit fill above zero and a red loss fill
    below (the line itself switches green↔red at the breakevens); faint Profit/Loss
    background bands wash each half-plane; the gold **spot** + blue dashed **ΔS
    target** verticals and the solid zero/breakeven line are kept."""
    data = whatif_pnl(df, spot, baseline)
    xplotlines = [_plotline(spot, SPOT_COLOR)]
    if target_s is not None:
        xplotlines.append(_plotline(target_s, TARGET_COLOR, dash="Dash"))
    yplotlines = [_plotline(0, "rgba(255,255,255,0.35)", width=1)]  # zero / breakeven
    # Full-height profit (green) / loss (red) washes behind the curve, labelled on
    # the right like the mock. The ±1e7 extents clip to the visible y-axis.
    yplotbands = [
        {"from": 0, "to": 1e7, "color": _BAND_GREEN,
         "label": {"text": "Profit", "align": "right", "verticalAlign": "top",
                   "x": -8, "y": 18, "style": {"color": PNL_GREEN, "fontWeight": "600"}}},
        {"from": -1e7, "to": 0, "color": _BAND_RED,
         "label": {"text": "Loss", "align": "right", "verticalAlign": "bottom",
                   "x": -8, "y": -8, "style": {"color": PNL_RED, "fontWeight": "600"}}},
    ]
    return {
        # Explicit height: this chart mounts inside an inactive tab panel, and
        # NiceGUI's highchart only reflows once at mount (no ResizeObserver). Without
        # a fixed height it measures the hidden 0-height container and collapses to
        # title-height when the tab is shown.
        "chart": {"type": "area", "backgroundColor": "transparent", "height": 420},
        "title": {"text": "What-if: profit / loss", "style": {"color": "#e6e6e6"}},
        "credits": {"enabled": False},
        "accessibility": {"enabled": False},
        "legend": {"enabled": False},
        "xAxis": {**_DARK_AXIS, "title": {"text": "Underlying price"}, "plotLines": xplotlines},
        "yAxis": {**_DARK_AXIS, "title": {"text": "P/L"}, "plotLines": yplotlines,
                  "plotBands": yplotbands},
        # Two decimals on both figures, and a loss reads "-$1,317.00" rather than
        # "$-1,317". A formatter is the only way to put the sign before the "$" —
        # and it replaces the default header, which printed the raw sweep price
        # (87.33760000000001). Shipped via NiceGUI's ":"-prefixed key.
        "tooltip": {":formatter": _WHATIF_TOOLTIP_JS},
        # Smooth transition when the chart is updated in place on a slider change.
        "plotOptions": {"series": {"animation": {"duration": 500}}},
        # Area filled to the 0 threshold: the part above zero is green (profit), the
        # part below red (loss) — both line AND fill — split at the breakeven
        # crossings via color/negativeColor. Setting an explicit base ``color`` +
        # ``fillColor`` stops Highcharts painting a default-blue base path under the
        # zones.
        "series": [{"name": "P/L", "type": "area", "data": data,
                    "threshold": 0, "lineWidth": 2, "marker": {"enabled": False},
                    "color": PNL_GREEN, "fillColor": _PNL_GREEN_FILL,
                    "negativeColor": PNL_RED, "negativeFillColor": _PNL_RED_FILL}],
    }


# Replay panels, top to bottom: the underlying, the POSITION's own P/L (the
# question the tab exists to answer), then four Greeks in position units. Rho is
# left out of the panels (it stays in the payload): it matters least at these
# tenors, and a seventh panel in the same height crowded all six.
_REPLAY_PANELS = [("price", "Price"), ("pnl", "P/L"), ("delta", "Delta"),
                  ("gamma", "Gamma"), ("theta", "Theta per day"), ("vega", "Vega")]
CURSOR_COLOR = NEG_HEX
PRICE_COLOR = POS_HEX
GREEK_COLOR = "#42a5f5"

# Replay look-back override menu (key → label). "auto" lets the service pick the
# window from the selected contract's DTE; the rest force a fixed window.
REPLAY_LOOKBACKS = [
    ("auto", "Auto (by DTE)"),
    ("1m_1d", "1-minute bars, 1 day"),
    ("5m_3d", "5-minute bars, 3 days"),
    ("5m_5d", "5-minute bars, 5 days"),
    ("15m_10d", "15-minute bars, 10 days"),
    ("1d_20d", "Daily bars, 20 days"),
]


def lookback_options():
    """{key: label} dict for the Replay look-back ui.select."""
    return {key: label for key, label in REPLAY_LOOKBACKS}


def replay_figure(trace, cursor=None):
    """Stacked price + position P/L + 4-Greek replay chart over an integer
    (gap-compressed) x.

    One Highcharts element with six stacked yAxes sharing the integer x-axis
    (overnight/weekend breaks already collapsed by ``compute.sim_replay``). The
    axis carries one CATEGORY per bar — its real time — so the tooltip header and
    the tick labels (on session starts) read as dates, not bar numbers. A
    category axis still takes numeric plotLines, so session boundaries render as
    dashed lines and ``cursor`` (an int x-index) as the scrub line; categories
    also sidestep the datetime-crosshair epoch-ms gotcha. The P/L panel is the
    What-if payoff's green-above / red-below area. Greeks arrive in position
    units; a pre-upgrade per-share trace is scaled by
    ``sim_view.replay_in_position_units``. Returns an empty-but-valid chart when
    ``trace`` is missing."""
    from . import sim_view
    trace = sim_view.replay_in_position_units(trace)
    x = trace.get("x") or []
    greeks = trace.get("greeks") or {}
    sessions = trace.get("sessions") or []

    n = len(_REPLAY_PANELS)
    gap = 3                                  # % vertical gap between panels
    h = (100 - gap * (n - 1)) / n
    yaxes, series = [], []
    for i, (panel, title) in enumerate(_REPLAY_PANELS):
        top = i * (h + gap)
        yaxis = {**_DARK_AXIS,
                 "title": {"text": title, "style": {"color": "#bdbdbd"}},
                 "top": f"{top}%", "height": f"{h}%", "offset": 0, "lineWidth": 1}
        if panel == "price":
            col = trace.get("prices") or []
        elif panel == "pnl":
            col = trace.get("pnl") or []
            yaxis["plotLines"] = [_plotline(0, "rgba(255,255,255,0.35)", width=1)]
        else:
            col = greeks.get(panel) or []
        yaxes.append(yaxis)
        data = [[xi, v] for xi, v in zip(x, col)]
        if panel == "pnl":
            series.append({"name": title, "type": "area", "yAxis": i, "data": data,
                           "threshold": 0, "lineWidth": 1.5, "marker": {"enabled": False},
                           "color": PNL_GREEN, "fillColor": _PNL_GREEN_FILL,
                           "negativeColor": PNL_RED, "negativeFillColor": _PNL_RED_FILL})
        else:
            series.append({"name": title, "type": "line", "yAxis": i, "data": data,
                           "color": PRICE_COLOR if panel == "price" else GREEK_COLOR,
                           "marker": {"enabled": False}})

    # Dashed session boundaries (skip the first session's start) + scrub cursor.
    xplotlines = [_plotline(s["start"] - 0.5, "#777777", dash="Dot", width=1)
                  for s in sessions[1:]]
    if cursor is not None:
        xplotlines.append(_plotline(cursor, CURSOR_COLOR, width=1))

    return {
        "chart": {"height": 640, "backgroundColor": "transparent"},
        "title": {"text": f"Replay — {trace.get('resolution', '')}".rstrip(" —"),
                  "style": {"color": "#e6e6e6"}},
        "credits": {"enabled": False},
        "accessibility": {"enabled": False},
        "legend": {"enabled": False},
        "xAxis": {**_DARK_AXIS, "plotLines": xplotlines,
                  "categories": sim_view.replay_categories(trace.get("timestamps")),
                  "tickPositions": sim_view.replay_tick_positions(trace),
                  "labels": {"style": {"color": "#bdbdbd"}}},
        "yAxis": yaxes,
        # valueDecimals caps the hover readout at 2dp (raw float precision is noise).
        "tooltip": {"shared": True, "valueDecimals": 2},
        "plotOptions": {"series": {"animation": False}},
        "series": series,
    }


def render(public=False):
    """Simulator page: the shared entry panel (chain grid + leg table) +
    position tiles + Replay / What-if / IV-shock tabs.

    ``public=True`` is the PUBLIC site's Simulator, a different page
    (``sim_live``), answered through the public tools streams. It returns
    before this page builds anything, so the owner's ``sim_*`` commands and the
    single-user ``shared_position`` / ``page_state`` stores never exist on the
    public origin. The public screen names this module so
    ``live_screens.private_route`` stays true. Every function that enqueues
    opens with ``if not _may_enqueue: return``."""
    if public:
        from . import sim_live
        return sim_live.render()
    # The private page on the public origin would be a bug: nothing routes it
    # there (the public screen passes public=True). The gate is the belt the
    # live-commands guard asks every published module for, beside the braces
    # of never building the page at all - the swing.py precedent.
    import shell as _shell_gate
    _may_enqueue = _shell_gate.may_enqueue()
    from nicegui import run

    from pages import ui_kit as kit
    from pages.ui_guard import guard_async

    from . import entry as _entry
    from . import entry_panel
    from . import leg_editor
    from . import strategies
    from . import overlay as _overlay
    from . import sim_view as sv
    from .chain_grid import leg_delta

    # No ``ui.add_css`` and no scope hook: every rule this page used to inject
    # (``QUASAR_INTERNAL_CSS`` under ``.calc-v2``) is the identical block shipped
    # app-wide as ``theme.APP_FIELD_CSS`` under ``.ns-app``, which both
    # entrypoints put on the shell's content column.

    # Full-screen wait overlay shown while a user-initiated chain load is in flight.
    wait = _overlay.build_loading_overlay()

    # Page state (local closure, not module globals — built per request).
    state: dict = {
        "meta": None,        # last sim_meta payload (selector source)
        "result": None,      # last sim_result payload (sweep rows)
        "meta_ver": None,    # last-seen sim_meta cache version
        "chain": None,       # the thinned chain from the same fetch (the grid)
        "pending_move": None,  # an unloaded expiry the legs move to once it lands
        "carried_shares": [],  # share legs from the shared position (not simulated)
        "carried_strategy": None,  # the shared strategy name while shares ride along
        "chain_ver": None,   # last-seen sim_chain cache version
        "chain_fetching": False,  # in-flight guard for the off-loop chain read
        "result_ver": None,  # last-seen sim_result cache version
        "pending": None,     # latest sim_run params awaiting the debounce flush
        "replay": None,      # last sim_replay payload (price/Greek trace)
        "replay_ver": None,  # last-seen sim_replay cache version
        "restoring": False,  # True while restoring a persisted snapshot (suppress enqueues)
        "last_loaded": None,   # last symbol a load was triggered for (tab/Enter dedup)
        "loading": False,      # True while a user-initiated load is in flight (overlay up)
        "days_key": None,      # last Days-slider range applied (skip no-op rebuilds)
        "scrub_sync": False,   # True while the page itself moves the replay scrubber
    }

    # Replay / What-if / IV-shock as SUBTABS directly under the main tab strip
    # (2026-07-11 — like Gamma/Scanner): rendered into shell.subtab_slot(), folder-
    # styled by .compact-subtabs, so the view tabs sit as high as possible. Falls
    # back inline if the slot is absent. Same value/on_value_change API as before.
    import shell as _shell
    _slot = _shell.subtab_slot()

    def _build_sim_tabs():
        with ui.tabs().classes("compact-subtabs").props(
                "dense no-caps inline-label align=left") as t:
            t_whatif = ui.tab(TAB_PRICE_TIME)
            t_ivshock = ui.tab(TAB_VOLATILITY)
            t_replay = ui.tab(TAB_HISTORY)
            for _tab, _key in ((t_whatif, TAB_PRICE_TIME), (t_ivshock, TAB_VOLATILITY),
                               (t_replay, TAB_HISTORY)):
                with _tab:
                    ui.tooltip(_page_help.subtab_help("/options/simulator", _key)
                               ).props("delay=350 max-width=340px")
        return t, t_replay, t_whatif, t_ivshock

    if _slot is not None:
        with _slot:
            tabs, tab_replay, tab_whatif, tab_ivshock = _build_sim_tabs()
    else:
        tabs, tab_replay, tab_whatif, tab_ivshock = _build_sim_tabs()
    _shell.bind_breadcrumb_leaf(tabs, initial=TAB_PRICE_TIME)   # default set on tab_panels

    tile_refs = {}      # tile key -> (label, value, sub) labels, built once
    shock_cells = []    # one (base, shock, change) label triple per IV-shock row

    with kit.page():
        # ⚠ ``stale=False``. All four ``sim_*`` views are REQUEST/RESPONSE — a
        # command handler is the only thing that publishes them, so nothing is
        # ever due and an age can never mean "behind". The stamp still answers
        # the question this page's reader has: whether the snapshot on screen is
        # the one the last Load brought back. No page ACTION sits beside it —
        # the entry panel's Load button is this screen's control bar.
        head = kit.header(screen_names.name("/options/simulator"), view="options:sim_meta", stale=False)
        kit.tour_mark(head.row, "simulator-header")

        # The shared entry panel (2026-09-12): ticker, expiry strip, and the
        # chain grid BESIDE the leg table. The Simulator keeps the app-wide navy
        # (no tokens).
        # ⚠ The three STOCK structures are excluded here. The Replay and
        # IV-shock engines price a ``ContractRow`` pulled from the option chain
        # and have NO share concept, so a covered call selected here would draw
        # an option-only curve under a frame that said "covered call". The
        # Calculator is D4's analysis surface.
        panel = entry_panel.build_entry_panel(
            strategy_value="PCS", strategy_exclude=strategies.STOCK_STRATEGIES)
        symbol_in = panel.symbol_in
        strategy_sel = panel.strategy_sel
        fetch_btn = panel.refresh_btn
        status = panel.status_lbl
        status.text = "Load a symbol to begin."
        legs_box = kit.tour_mark(panel.legs_box, "simulator-legs")
        kit.tour_mark(panel.frame, "simulator-entry")
        with panel.legs_footer:
            edited_chip = ui.label(
                "Edited: these legs no longer match the strategy's shape") \
                .classes(f"sim-edited {TXT_WARN} text-xs border border-[#5a4a1f] "
                         "rounded px-2 py-0.5")
            edited_chip.set_visibility(False)
            warn_box = ui.column().classes("gap-1 w-full")

        # POSITION tiles, one row under the panel.
        with kit.tour_mark(ui.column().classes(f"{CARD} w-full gap-2"), "simulator-position"):
            ui.label("Position").classes(EYEBROW)
            with ui.element("div").classes(
                    "grid grid-cols-2 md:grid-cols-3 2xl:grid-cols-6 gap-2 w-full"):
                for t in sv.position_tiles([], None):
                    with ui.column().classes(f"sim-tile {_TILE} gap-0.5"):
                        t_lbl = ui.label(t["label"]).classes(EYEBROW)
                        t_val = ui.label(t["value"]).classes(
                            f"{_TILE_VALUE} {_TONE_CLASS['neutral']}")
                        t_sub = ui.label(t["sub"]).classes(f"{MUTED} text-xs")
                    tile_refs[t["key"]] = (t_lbl, t_val, t_sub)

        # Chart card: the panels follow the subtabs mounted under the main strip.
        with kit.tour_mark(ui.column().classes(f"{CARD} w-full gap-2"), "simulator-whatif"):
            with ui.tab_panels(tabs, value=tab_whatif).classes("w-full flush-panels"):
                with ui.tab_panel(tab_replay):
                    with ui.row().classes("items-center gap-4 w-full"):
                        lookback_sel = kit.select_field(
                            "Look-back", lookback_options(), value="auto",
                            width="w-44")
                        scrub_slider = ui.slider(min=0, max=1, value=0).classes("w-80 sim-scrub")
                        scrub_lbl = ui.label("Drag the slider to step through time")
                    # Persistent chart built ONCE (present at first render for the ESM
                    # import map) and updated in place. Empty-state label toggled until
                    # the first replay trace arrives.
                    replay_empty = kit.empty("").classes("sim-replay-empty")
                    replay_chart = ui.highchart(replay_figure({}, None)).classes("w-full")
                with ui.tab_panel(tab_whatif):
                    with ui.row().classes("items-center gap-4 w-full flex-wrap"):
                        ds_lbl = ui.label("Price change: 0%").tooltip(
                            "Move the stock or index price up or down by this percent")
                        ds_slider = ui.slider(min=-20, max=20, value=0).classes("w-48")
                        dt_lbl = ui.label("Time passed: 5 days").tooltip(
                            "Calendar time forward from now — each leg loses that much time value")
                        dt_slider = ui.slider(min=0, max=30, value=5).classes("w-48 sim-days")
                        snap_row = ui.row().classes("items-center gap-1 sim-snaps")
                    readout_lbl = ui.label("").classes(
                        f"sim-readout text-subtitle1 font-semibold {_TONE_CLASS['neutral']}")
                    # Persistent charts built ONCE (present at first render for the ESM
                    # import map) and updated in place so slider changes ANIMATE instead
                    # of flickering through a clear()/recreate. Empty-state label toggled
                    # alongside until the first sweep result arrives.
                    whatif_empty = kit.empty("").classes("sim-whatif-empty")
                    whatif_chart = ui.highchart(whatif_figure([], 0)).classes("w-full")
                with ui.tab_panel(tab_ivshock):
                    with ui.row().classes("items-center gap-4 w-full"):
                        mult_lbl = ui.label("Volatility multiplier: 1.5").tooltip(
                            "Multiplies each leg's implied volatility — 1.5 means 50% higher")
                        mult_slider = ui.slider(min=0.5, max=3.0, step=0.1, value=1.5).classes("w-64")
                    # A table, not a chart (2026-09-11): the old column chart put
                    # dollars and Greeks on one axis, so four of five categories
                    # drew as flat lines. Each row now reads at its own scale.
                    ivshock_head = ui.label("").classes(
                        f"sim-shock-head text-subtitle1 font-semibold {_TONE_CLASS['neutral']}")
                    ivshock_empty = kit.empty("").classes("sim-shock-empty")
                    with ui.element("div").classes(
                            "sim-shock-grid grid grid-cols-[minmax(0,1.6fr)_repeat(3,minmax(0,1fr))] "
                            "gap-x-6 gap-y-2 w-full max-w-[760px] items-baseline") as ivshock_grid:
                        ui.label("")
                        ui.label("Today's volatility").classes(f"{EYEBROW} text-right")
                        shock_hdr = ui.label("Volatility times 1.5").classes(f"{EYEBROW} text-right")
                        ui.label("Change").classes(f"{EYEBROW} text-right")
                        for row_label in sv.SHOCK_ROW_LABELS:
                            ui.label(row_label).classes(LABEL)
                            cells = tuple(
                                ui.label(sv.NO_READING).classes(
                                    f"text-right tabular-nums {_TONE_CLASS['neutral']}")
                                for _ in range(3))
                            shock_cells.append(cells)

    # ── leg editor mounted with meta-backed option sources ───────────────────
    # Strikes/expiries come from the cached sim_meta snapshot (``strikes`` is a
    # nested {expiry: {call:[...], put:[...]}} map). When no expiry is set yet we
    # union strikes across expiries (used by apply_template before a per-leg expiry
    # is chosen).
    def _strikes_for(expiry, otype):
        sm = ((state.get("meta") or {}).get("strikes") or {})
        if expiry:
            return (sm.get(str(expiry)) or {}).get(otype) or []
        out = set()
        for e in (state.get("meta") or {}).get("expiries") or []:
            out.update((sm.get(str(e)) or {}).get(otype) or [])
        return sorted(out)

    def _expiries_for():
        return (state.get("meta") or {}).get("expiries") or []

    # ``layout="table"`` — the shared one-row-per-leg table, in the app-wide dark
    # navy. No ``tokens``, and since 2026-09-20 no mount passes any: the
    # Calculator's near-black ``[calc]`` repaint was the one override and retired
    # with that language, so ``DEFAULT_LEG_TOKENS`` is simply what the table is.
    # ``show_premium=False``: the simulator prices each leg off the chain's IV, so
    # a typed premium would be a lie. DELTA reads the grid's chain — the SAME
    # fetch the snapshot came from — and an em-dash until it lands, never a
    # made-up 0.00. ``min_legs`` stays at the default 1: a zero-leg simulator
    # enqueues nothing (``_current_params`` returns None) and silently freezes the
    # charts on the previous sweep, so the last remove is better locked than live.
    # ``on_reset`` stays None — the strategy picker already re-seeds the template.
    editor = leg_editor.build_leg_editor(
        legs_box, strikes_for=_strikes_for, expiries_for=_expiries_for,
        show_premium=False,
        on_change=lambda: (_on_legs_changed(), _capture(), _legs_ui()),
        layout="table",
        delta_for=lambda leg: leg_delta(state.get("chain"), leg),
        spot_getter=lambda: (state.get("meta") or {}).get("spot") or 0)

    # Seed the default template (PCS) so a cold page shows the strategy's legs
    # immediately. Tolerates empty strikes/expiries pre-load; strikes snap to the
    # real ladder once a chain arrives (see ``_apply_meta``). ``apply_template`` →
    # ``set_legs`` does NOT fire ``on_change``, so no premature command enqueues.
    editor.apply_template(strategy_sel.value)

    # ── persist + restore full UI state across navigation (single-user) ───────
    def _capture():
        """Snapshot the current inputs into the module-level _LAST_SIM (cheap dict
        write; wired to every input change). No-op while restoring."""
        if state.get("restoring"):
            return
        pending = state.get("pending_legs")
        legs = [dict(l) for l in pending] if pending else editor.get_legs()
        _LAST_SIM.clear()
        _LAST_SIM.update(_ps.snapshot({
            "symbol": (symbol_in.value or "").strip().upper(),
            "strategy": strategy_sel.value,
            "legs": legs,
            "dt": float(dt_slider.value), "mult": float(mult_slider.value),
            "lookback": lookback_sel.value, "ds": float(ds_slider.value),
            "active_tab": tabs.value,
        }, _SIM_KEYS))
        # …and the position the Calculator opens with. Share legs this page cannot
        # simulate ride along untouched — an edit here must never delete them.
        shares = state.get("carried_shares") or []
        _shared.publish(symbol_in.value,
                        state.get("carried_strategy") if shares else strategy_sel.value,
                        list(shares) + legs, panel.selected_expiry())

    def _restore(snap):
        """Apply a persisted snapshot to the widgets under the restoring guard
        (so wiring fires no stray commands). Legs ride ``pending_legs`` so the
        post-load ``_apply_meta`` applies them (beating the template re-seed) and
        runs with the restored sliders."""
        s = _ps.merge_restore(snap, _SIM_DEFAULTS)
        state["restoring"] = True
        try:
            symbol_in.value = s["symbol"]
            strategy_sel.value = s["strategy"]
            dt_slider.value = s["dt"]
            mult_slider.value = s["mult"]
            lookback_sel.value = s["lookback"]
            ds_slider.value = s["ds"]
            tabs.value = s["active_tab"] if s["active_tab"] in SIM_TABS else TAB_PRICE_TIME
            state["pending_legs"] = s["legs"] or None
        finally:
            state["restoring"] = False

    # ── the readouts: tiles, structure line, Days range ──────────────────────
    def _set_tone(el, tone):
        el.classes(remove=_TONE_REMOVE, add=_TONE_CLASS.get(tone, _TONE_CLASS["neutral"]))

    def _for_screen(payload):
        """``payload`` if it was priced for the symbol and legs on screen, else None.

        ONE gate for every readout — tiles, What-if chart + readout, IV-shock
        table, Replay. The review of 2026-09-11 found only the tiles gated: after
        a webgui restart the page drew the LAST priced position's chart and
        verdicts beside the default template's legs. Both services echo what they
        priced; a pre-upgrade payload without the echo is trusted, as before."""
        return payload if sv.result_matches(payload, _sym(), _legs_payload()) else None

    def _paint_tiles():
        """The six position tiles, from the result for the legs on screen only —
        otherwise they say they are waiting rather than pair new legs with the
        previous legs' price."""
        for t in sv.position_tiles(editor.get_legs(), _for_screen(state.get("result"))):
            lbl, val, sub = tile_refs[t["key"]]
            lbl.text, val.text, sub.text = t["label"], t["value"], t["sub"]
            _set_tone(val, t["tone"])

    def _paint_structure():
        """The Edited chip and the structure warnings."""
        legs = editor.get_legs()
        edited_chip.set_visibility(not sv.matches_template(strategy_sel.value, legs))
        warn_box.clear()
        warnings = list(sv.structure_warnings(legs))
        n_shares = len(state.get("carried_shares") or [])
        if n_shares:
            warnings.insert(0, f"The Calculator's position also holds {n_shares} share "
                               f"leg{'' if n_shares == 1 else 's'}. The Simulator prices "
                               "option legs only, so the figures here leave the shares "
                               "out; they stay in the position.")
        with warn_box:
            for w in warnings:
                with ui.row().classes("items-start gap-1 no-wrap sim-warning"):
                    ui.icon("warning").classes(f"{TXT_WARN} text-base")
                    ui.label(w).classes(f"{TXT_WARN} text-xs")

    def _apply_days_range():
        """Fit the Days slider to the legs: its max is the longest leg's time to its
        close, its step a quarter day near expiry, plus Now / Halfway / Expiry
        snaps. ``ui.slider`` keeps min/max/step in ``_props`` (a plain attribute
        assignment never reaches the browser), hence the direct writes."""
        r = sv.days_range(editor.get_legs())
        key = (r["max"], r["step"], tuple(r["snaps"]))
        if key == state.get("days_key"):
            return
        state["days_key"] = key
        dt_slider._props["max"] = r["max"]
        dt_slider._props["step"] = r["step"]
        dt_slider.update()
        if float(dt_slider.value or 0) > r["max"]:
            dt_slider.value = r["max"]
        snap_row.clear()
        # ⚠ These three stay RAW ``ui.button``s, and the reason is in the guard's
        # ALLOWED beside the entry: they are a STEPPER for the slider they sit
        # next to — Now / Halfway / Expiry write a value into ``dt_slider`` and
        # nothing else — not actions the page takes. Through ``kit.button`` they
        # would read as three page actions inside a slider row, and they are
        # rebuilt once per snap on every range change.
        with snap_row:
            for label, days in r["snaps"]:
                ui.button(label, color=None, on_click=lambda e, d=days: _snap_days(d)) \
                    .props("flat dense no-caps").classes(f"{BTN} px-2 min-h-0 text-xs")

    @guard
    def _snap_days(days):
        dt_slider.value = days      # fires on_value_change → debounced sim_run

    def _legs_ui():
        """Everything that reads the legs — including every readout's gate, so an
        edit hides the previous legs' figures until the new ones are priced."""
        _paint_structure()
        _apply_days_range()
        _paint_tiles()
        _render_figures()
        _render_replay()

    # ── revealing a chart means reflowing it ─────────────────────────────────
    @guard
    def _reflow_charts():
        # A ``ui.highchart`` measures its container ONCE, at mount, and NiceGUI's
        # element has no ResizeObserver (``chart.update()`` does NOT resize). So a
        # chart that mounted hidden — inside an inactive tab panel, or simply
        # built with ``set_visibility(False)`` — measured 0×0 and renders at
        # title height for the rest of the session unless something asks it to
        # re-measure once it is really on screen.
        for el in (replay_chart, whatif_chart):
            ui.run_javascript(f"getElement({el.id})?.chart?.reflow()")

    def _queue_reflow():
        """Reflow AFTER the browser has laid the now-visible element out.

        One tick's delay, the same shape ``gamma._reflow_charts`` uses: the panel
        or the chart has only just been told to show, and reflowing a still-hidden
        element just re-measures zero. ``once=True`` removes the timer from its
        slot as soon as it has fired, so these do not accumulate."""
        ui.timer(0.05, _reflow_charts, once=True)

    # ⚠ Every path that REVEALS a chart has to go through ``_show_chart``, not
    # only the tab strip. Until 2026-09-20 the reflow fired on ``tabs.
    # on_value_change`` alone — but the path a COLD page takes is the
    # ``set_visibility(True)`` below, when its first result or replay trace
    # lands, and that called nothing: the What-if chart appeared collapsed and
    # stayed that way until the reader happened to change tabs and come back.
    #
    # Gated on the hidden→visible TRANSITION, which is the load-bearing half:
    # ``_render_figures`` runs on every slider step, so an ungated reflow would
    # queue a timer per step of a drag.
    _chart_shown = {"replay": None, "whatif": None}

    def _show_chart(key, el, visible):
        el.set_visibility(visible)
        was, _chart_shown[key] = _chart_shown[key], visible
        if visible and was is not True:
            _queue_reflow()

    # ── render figures from the cached sweep result ──────────────────────────
    def _paint_empty_states():
        text = sv.empty_state_text(state.get("meta"), editor.get_legs())
        whatif_empty.text = text
        ivshock_empty.text = text
        tr = _for_screen(state.get("replay")) or {}
        replay_empty.text = tr.get("error") or text

    def _render_ivshock(result):
        mult = float(mult_slider.value)
        mult_lbl.text = f"Volatility multiplier: {mult:.2f}"
        priced = (result or {}).get("mult")
        shown = priced if isinstance(priced, (int, float)) else mult
        table = sv.ivshock_table((result or {}).get("ivshock"), shown)
        has = bool(table["rows"])
        ivshock_empty.set_visibility(not has)
        ivshock_grid.set_visibility(has)
        ivshock_head.set_visibility(has)
        if not has:
            return
        shock_hdr.text = f"Volatility times {shown:.2f}"
        ivshock_head.text = table["headline"]
        _set_tone(ivshock_head, table["tone"])
        for (b, s, c), row in zip(shock_cells, table["rows"]):
            b.text, s.text, c.text = row["base"], row["shock"], row["change"]
            _set_tone(c, row["tone"])

    def _render_figures():
        ds_lbl.text = f"Price change: {ds_slider.value:+.2f}%"
        dt_lbl.text = f"Time passed: {sv.days_text(dt_slider.value)}"
        _paint_empty_states()

        result = _for_screen(state["result"])
        _render_ivshock(result)
        if not result:
            whatif_empty.set_visibility(True)
            _show_chart("whatif", whatif_chart, False)
            readout_lbl.text = ""
            return
        whatif_empty.set_visibility(False)
        _show_chart("whatif", whatif_chart, True)

        spot = result.get("spot")
        # ΔS is a CLIENT-SIDE overlay line only — no command, computed here.
        target_s = spot * (1 + ds_slider.value / 100.0) if spot is not None else None
        rows = result.get("whatif_rows") or []
        baseline = result.get("whatif_baseline")
        # Update in place so Highcharts animates the transition (no clear/recreate).
        whatif_chart.options = whatif_figure(rows, spot, target_s, baseline=baseline)
        whatif_chart.update()
        # The readout reads the curve the chart just drew, at the result's OWN Δt
        # when it carries one — the slider may be mid-drag ahead of the pricing.
        priced_dt = result.get("dt")
        days = priced_dt if isinstance(priced_dt, (int, float)) else dt_slider.value
        text, tone = sv.whatif_readout(whatif_pnl(rows, spot, baseline), target_s, days,
                                       legs=editor.get_legs())
        readout_lbl.text = text
        _set_tone(readout_lbl, tone)

    # ── render the replay trace + client-side scrub cursor ───────────────────
    def _sync_scrubber():
        """A NEW trace resizes the scrubber and parks it on the latest bar.

        ``ui.slider`` keeps ``max`` in ``_props``: the old ``scrub_slider.max = …``
        set a plain Python attribute the browser never saw, so the cursor could
        only ever reach bars 0 and 1."""
        tr = state.get("replay") or {}
        n = len(tr.get("x") or [])
        scrub_slider._props["max"] = max(n - 1, 1)
        state["scrub_sync"] = True
        try:
            scrub_slider.value = max(n - 1, 0)
        finally:
            state["scrub_sync"] = False
        scrub_slider.update()

    def _render_replay():
        tr = _for_screen(state["replay"])
        if not tr or tr.get("error") or not tr.get("x"):
            replay_empty.text = (tr or {}).get("error") or \
                sv.empty_state_text(state.get("meta"), editor.get_legs())
            replay_empty.set_visibility(True)
            _show_chart("replay", replay_chart, False)
            scrub_lbl.text = "Drag the slider to step through time"
            return
        replay_empty.set_visibility(False)
        _show_chart("replay", replay_chart, True)
        n = len(tr["x"])
        cur = int(min(max(scrub_slider.value or 0, 0), n - 1))
        scrub_lbl.text = sv.replay_cursor_text(tr, cur) or "Drag the slider to step through time"
        # Update in place (chart already present for the ESM import map).
        replay_chart.options = replay_figure(tr, cursor=cur)
        replay_chart.update()

    # ── command enqueue (sim_run / sim_replay) ───────────────────────────────
    def _sym():
        return ((state.get("meta") or {}).get("symbol") or symbol_in.value or "").upper()

    def _legs_payload():
        """Editor legs → the SIMULATOR leg shape. NOTE: the simulator commands key
        the option type as ``kind`` (NOT ``option_type``) — map it here. Legs with
        no chosen strike are skipped."""
        legs = []
        for l in editor.get_legs():
            if l.get("strike") is None:
                continue
            legs.append({"kind": l["option_type"], "strike": float(l["strike"]),
                         "expiry": l.get("expiry"), "side": l["side"],
                         "qty": int(l.get("qty", 1) or 1)})
        return legs

    def _current_params():
        if not state.get("meta") or not _legs_payload():
            return None
        return {
            "symbol": _sym(),
            "legs": _legs_payload(),
            "dt": float(dt_slider.value),
            "mult": float(mult_slider.value),
        }

    @guard
    def _enqueue_run():
        """Enqueue a sim_run immediately (used for discrete strategy/leg edits)."""
        if not _may_enqueue:
            return          # the public origin uses sim_live only
        if state.get("restoring"):
            return
        params = _current_params()
        if params is None:
            return
        bus_client.request("options", {"type": "sim_run", "args": params})

    @guard
    def _enqueue_replay():
        """Enqueue a sim_replay — fires on discrete strategy/leg edits + look-back
        changes (not the dt/mult sliders), since the replay trace depends only on
        the legs + the look-back window."""
        if not _may_enqueue:
            return          # the public origin uses sim_live only
        if state.get("restoring"):
            return
        if not state.get("meta") or not _legs_payload():
            return
        bus_client.request("options", {"type": "sim_replay", "args": {
            "symbol": _sym(), "legs": _legs_payload(),
            "lookback": lookback_sel.value}})

    def _on_legs_changed():
        """A strategy pick or any leg edit changes both the sweep + the replay —
        enqueue both immediately (discrete, like the old selector path)."""
        _enqueue_run()
        _enqueue_replay()

    @guard
    def _slider_changed():
        """Sliders fire often during drag → stash latest params; the debounce
        timer flushes the most recent at most ~every 0.4s. Also repaint the ΔS
        overlay immediately (client-side, no command needed)."""
        if state.get("restoring"):
            return
        params = _current_params()
        if params is not None:
            state["pending"] = params
        _render_figures()

    @guard
    def _flush_pending():
        if not _may_enqueue:
            return          # the public origin uses sim_live only
        if state["pending"] is not None:
            bus_client.request("options", {"type": "sim_run", "args": state["pending"]})
            state["pending"] = None

    # ── load ─────────────────────────────────────────────────────────────────
    @guard
    def _request_fetch(show_wait=False):
        if not _may_enqueue:
            return          # the public origin uses sim_live only
        sym = (symbol_in.value or "").strip().upper()
        if not sym:
            # VALIDATION, not an outcome: it belongs under the field the reader
            # is looking at, not in a toast at the other end of the page.
            kit.symbol_error(symbol_in, "Enter a symbol first.")
            return
        kit.symbol_error(symbol_in, None)
        if show_wait and state.get("loading"):
            # Collapses the focusout-then-button-click double fire while a load is in
            # flight. (The Load button still force-reloads once loading clears — it
            # bypasses should_load, unlike the Trade page's button-through-dedup.)
            return
        state["last_loaded"] = sym
        if show_wait:
            state["loading"] = True
            wait.show(f"Loading {sym}…")
            ui.timer(_overlay.LOAD_TIMEOUT_SEC, _fetch_timeout, once=True)
        # lazy: every expiration listed, contracts for the first two plus the
        # expiries this page already needs (see compute.sim_fetch)
        wanted = {panel.selected_expiry()}
        for leg in (state.get("pending_legs") or []) + editor.get_legs():
            wanted.add(leg.get("expiry"))
        bus_client.request("options", {"type": "sim_fetch", "args": {
            "symbol": sym, "lazy": True,
            "expiries": sorted(str(e) for e in wanted if e)}})
        status.text = "Loading chain…"

    @guard
    def _fetch_timeout():
        """Safety net: if the chain never arrived, drop the overlay + reset the
        dedup so a retry re-triggers (e.g. the service is down)."""
        if state.get("loading"):
            state["loading"] = False
            wait.hide()
            state["last_loaded"] = None

    @guard
    def _symbol_submit():
        """Tab-out / Enter on the symbol field → load (deduped: only when changed)."""
        if not should_load((symbol_in.value or "").strip().upper(), state.get("last_loaded")):
            return
        _request_fetch(show_wait=True)

    @guard
    def _set_all_expiry(expiry):
        """An expiry pill → every leg to that expiry (``leg_editor.apply_expiry``
        fires the editor's on_change, which re-runs and repaints).

        An expiry the snapshot does not hold yet is fetched first
        (``sim_fetch_expiry``); the legs move when its meta lands."""
        if not _may_enqueue:
            return          # the public origin uses sim_live only
        if not expiry or state.get("restoring"):
            return
        if expiry not in _expiries_for():
            state["pending_move"] = expiry
            bus_client.request("options", {"type": "sim_fetch_expiry", "args": {
                "symbol": _sym(), "expiry": expiry}})
            return
        state["pending_move"] = None
        editor.apply_expiry(expiry)

    @guard
    def _add_pick(column, option_type, strike, expiry):
        """A chain-grid click MOVES the leg on the same side and type to that
        contract, or adds one when none matches (``editor.place_pick``). No price:
        this page prices every leg off the chain's IV, not off a premium."""
        editor.place_pick(_entry.leg_from_pick(column, option_type, strike, expiry,
                                               price=None))

    panel.on_expiry(_set_all_expiry)
    panel.on_pick(_add_pick)

    # Reflow after the newly-selected panel has actually become visible (+ persist
    # the active tab). The other caller is ``_show_chart``, above.
    tabs.on_value_change(lambda e: (_queue_reflow(), _capture()))

    fetch_btn.on_click(lambda e: _request_fetch(show_wait=True))
    # Strategy pick → re-seed the editor from the template, then enqueue both runs.
    # Suppressed while restoring (the restored legs come via pending_legs, not the
    # template).
    strategy_sel.on_value_change(
        lambda e: None if state.get("restoring")
        else (editor.apply_template(strategy_sel.value), _on_legs_changed(), _capture(),
              _legs_ui()))
    # ΔS is client-side only (overlay) — re-render, never enqueue.
    ds_slider.on_value_change(lambda e: (_render_figures(), _capture()))
    # Δt + IV-mult drive the sweep → debounced enqueue.
    dt_slider.on_value_change(lambda e: (_slider_changed(), _capture()))
    mult_slider.on_value_change(lambda e: (_slider_changed(), _capture()))
    # The scrub cursor is client-side only — move the cursor, never enqueue (not
    # persisted). A move the page makes itself (a new trace) repaints once, below.
    scrub_slider.on_value_change(
        lambda e: None if state.get("scrub_sync") else _render_replay())
    # Look-back override re-runs the replay with a different window.
    lookback_sel.on_value_change(lambda e: (_enqueue_replay(), _capture()))
    symbol_in.on_value_change(lambda e: _capture())
    symbol_in.on("keydown.enter", lambda e: _symbol_submit())
    symbol_in.on("focusout", lambda e: _symbol_submit())

    # ── version-poll repaint (fetch-free) ────────────────────────────────────
    def _merge_meta(meta):
        """One more expiry arrived for the snapshot on screen. Nothing is
        re-seeded; legs waiting on it move there (which re-runs), and a fetch
        that brought no contracts stops the wait and says so."""
        state["meta"] = meta
        _paint_chain()
        move = state.get("pending_move")
        if move and move == meta.get("added"):
            state["pending_move"] = None
            if move in _expiries_for():
                editor.apply_expiry(move)   # fires on_change: run + replay + repaint
                return
            status.text = f"No contracts came back for {move}."
        _legs_ui()

    def _apply_meta(meta):
        if (meta and meta.get("added") and state.get("meta")
                and meta.get("symbol") == (state.get("meta") or {}).get("symbol")):
            _merge_meta(meta)
            return
        state["loading"] = False
        wait.hide()
        state["pending_move"] = None
        state["meta"] = meta or None
        # Repopulate the editor's per-leg expiry/strike selects from the new
        # chain. Pending legs copied in from the Calculator win; else when the
        # user hasn't touched the legs, re-seed the template so strikes snap to the
        # real ladder (mirrors the calculator's chain-load behavior); else just
        # refresh the option lists (preserve in-progress edits).
        pending = state.pop("pending_legs", None)
        if pending:
            editor.set_legs(pending)
            _capture()          # these legs are the shared position now
        elif not editor.is_dirty():
            editor.apply_template(strategy_sel.value)
        else:
            editor.refresh_options()
        _paint_chain()
        if meta:
            spot = meta.get("spot")
            spot_txt = f"{spot:,.2f}" if isinstance(spot, (int, float)) else "—"
            panel.spot_lbl.text = spot_txt
            n = meta.get("n_contracts")
            n_txt = f"{n:,}" if isinstance(n, int) else "—"
            status.text = f"{meta.get('symbol')} spot {spot_txt} — {n_txt} contracts"
            # Kick off the first sweep + replay for the current legs.
            _enqueue_run()
            _enqueue_replay()
        _legs_ui()

    def _chain_for_screen():
        """The grid's chain, only when it belongs to the symbol on screen — a
        fetch for another symbol landing late must not paint under this one."""
        payload = state.get("chain_payload") or {}
        sym = (payload.get("symbol") or "").upper()
        return payload.get("chain") if sym and sym == _sym() else None

    def _paint_chain():
        state["chain"] = _chain_for_screen()
        spot = (state.get("meta") or {}).get("spot")
        panel.set_chain(state["chain"], spot,
                        expirations=(state.get("meta") or {}).get("expirations"))
        editor.refresh_options()        # the DELTA column reads the chain

    @guard_async
    async def _poll_chain():
        # The :ver probe stays on the event loop (cheap); the chain payload is
        # read OFF the loop, the Calculator's _poll_chain shape.
        version = bus_client.read_version("options:sim_chain")
        if version == state["chain_ver"] or state.get("chain_fetching"):
            return
        state["chain_ver"] = version
        state["chain_fetching"] = True
        try:
            state["chain_payload"] = await run.io_bound(bus_client.read, "options:sim_chain")
        finally:
            state["chain_fetching"] = False
        _paint_chain()

    @guard
    def _poll_meta():
        version = bus_client.read_version("options:sim_meta")
        if version == state["meta_ver"]:
            return
        state["meta_ver"] = version
        _apply_meta(bus_client.read("options:sim_meta"))

    @guard
    def _poll_result():
        version = bus_client.read_version("options:sim_result")
        if version == state["result_ver"]:
            return
        state["result_ver"] = version
        state["result"] = bus_client.read("options:sim_result") or None
        _render_figures()
        _paint_tiles()

    @guard
    def _poll_replay():
        version = bus_client.read_version("options:sim_replay")
        if version == state["replay_ver"]:
            return
        state["replay_ver"] = version
        state["replay"] = bus_client.read("options:sim_replay") or None
        _sync_scrubber()
        _render_replay()

    # Initial paint: paint the cached result/replay instantly (no empty flash), then
    # seed. We track the current meta version WITHOUT applying the stale meta — the
    # seed below re-loads, and _poll_meta applies the fresh one (with the restored /
    # copied legs riding pending_legs).
    state["result_ver"] = bus_client.read_version("options:sim_result")
    state["result"] = bus_client.read("options:sim_result") or None
    state["replay_ver"] = bus_client.read_version("options:sim_replay")
    state["replay"] = bus_client.read("options:sim_replay") or None
    _legs_ui()
    _render_figures()
    _sync_scrubber()
    _render_replay()
    state["meta_ver"] = bus_client.read_version("options:sim_meta")
    state["chain_ver"] = bus_client.read_version("options:sim_chain")

    ui.timer(2.0, _poll_meta)
    ui.timer(1.0, _poll_chain)
    ui.timer(2.0, _poll_result)
    ui.timer(2.0, _poll_replay)
    ui.timer(0.4, _flush_pending)  # debounce flush for slider-driven sweeps

    # Seed: this page's own snapshot supplies its sliders and tab, and the
    # position shared with the Calculator — whichever page was edited last —
    # supplies the symbol, legs and strategy. Both ride ``pending_legs`` and a
    # re-load; ``_apply_meta`` applies the legs when the fresh meta lands.
    position = _shared.current()
    if _LAST_SIM:
        _restore(_LAST_SIM)
    if position:
        options, shares = _shared.split_stock_legs(position.get("legs"))
        state["carried_shares"] = shares
        state["carried_strategy"] = position.get("strategy") if shares else None
        state["restoring"] = True
        try:
            symbol_in.value = position["symbol"]
            state["pending_legs"] = options or None
            # Name the strategy the legs actually form, so the picker and the
            # Edited chip describe THEM; the template must not overwrite them.
            code = sv.template_for(options) or (
                position.get("strategy")
                if position.get("strategy") not in strategies.STOCK_STRATEGIES else None)
            if code:
                strategy_sel.value = code
        finally:
            state["restoring"] = False
    if _LAST_SIM or position:
        _request_fetch()   # auto-refresh: re-load + re-run with the legs/sliders
