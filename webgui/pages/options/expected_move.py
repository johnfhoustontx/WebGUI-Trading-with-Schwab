"""Expected Move page (Tier-3 reader) — candlestick history + ATM-IV cone.

Engine-free: render() enqueues an ``expected_move`` command on ``cmd:options``
and version-polls ``options:expected_move``; the cone + candles + ATM IV are all
computed in ``services/options_svc``. Pure figure builders are unit-tested.

Reached via a new-browser-tab handoff (handoff.send_to_expected_move) from the
Scanner / Paper / Captured / Calculator pages, or as the third tab of Strategy
Tools (2026-10-24), beside the Calculator and the Simulator. It shares their ONE
position (``shared_position``): it opens on the symbol, expiry and strikes they
were last showing, and a symbol, expiry or strike picked here is what they open
with next. Look-back is this page's own.
Chart is Highcharts candlestick (extras=["stock"], which also provides the axis
crosshair label boxes).

**The frame is ``pages/ui_kit.py``'s (2026-09-20)** — and it is the first thing
that has ever NAMED this page on screen: it carries no title of its own and no
tab strip sits above it, so a reader arriving from a hand-off used to meet a
control row and a chart. ⚠ The chart construction below is untouched and must
stay so: ``extras=["stock"]`` + ``type="stockChart"`` + in-place ``update()`` is
the combination CLAUDE.md's blanket rule forbade, measured and settled FOR THIS
PAGE in commit 4980539 (1 → 3 series, no throw); and every colour in this module
encodes a value."""

import screen_names
import math

from pages import fmt as _fmt

from .theme import MUTED, NEG_HEX, POS_HEX

UP_COLOR = "#26a69a"
# The theme's one pair (audit UI-02).
DOWN_COLOR = NEG_HEX
EM_UP_COLOR = POS_HEX
EM_DOWN_COLOR = NEG_HEX
PUT_COLOR = NEG_HEX
CALL_COLOR = "#90caf9"

# Crosshair date readout note: this Highcharts build renders the datetime X-axis
# crosshair LABEL box as the raw epoch-ms value and ignores both ``label.format``
# (date tokens) and a ``label.formatter`` function (verified on plain chart AND
# stockChart). So we keep the X crosshair LINE but disable its (raw-ms) label box,
# show the PRICE on the Y crosshair label, and put the DATE in the shared tooltip
# header (``tooltip.xDateFormat``) which appears at the cursor on hover.

_DARK_AXIS = {"labels": {"style": {"color": "#bdbdbd"}},
              "gridLineColor": "rgba(255,255,255,0.06)",
              "lineColor": "rgba(255,255,255,0.15)"}

# Expected Move trailing-history override menu (key → label). "auto" lets the
# service size the window to ~3× DTE (short DTE → intraday); the rest force a
# fixed daily window.
EM_LOOKBACKS = [
    ("auto", "Auto (≈3× DTE)"),
    ("1mo", "Daily · 1mo"),
    ("3mo", "Daily · 3mo"),
    ("6mo", "Daily · 6mo"),
    ("1y", "Daily · 1y"),
]


def em_lookback_options():
    """{key: label} dict for the Expected Move look-back ui.select."""
    return {key: label for key, label in EM_LOOKBACKS}


def strike_options(strikes):
    """{strike_float: label} for the strike ui.select — two places."""
    return {float(s): _fmt.strike(s) for s in (strikes or [])}


def nearest_strike(strikes, spot):
    """The strike in ``strikes`` closest to ``spot`` — the pre-selection for
    the Strike dropdown so the user isn't scrolling a 181-strike ladder.

    ``None`` for an empty/all-junk ladder or a missing/non-finite spot. Ties
    break toward the LOWER strike so the result is deterministic regardless
    of input order. Total over junk input — never raises."""
    if not isinstance(spot, (int, float)) or isinstance(spot, bool) or not math.isfinite(spot):
        return None
    candidates = [float(s) for s in (strikes or [])
                  if isinstance(s, (int, float)) and not isinstance(s, bool)
                  and math.isfinite(s)]
    if not candidates:
        return None
    return min(candidates, key=lambda s: (abs(s - spot), s))


def expiry_options(expirations, today=None):
    """{expiry: "YYYY-MM-DD (N)"} for the expiry ui.select.

    The DTE suffix is what makes the list scannable — a bare date column of 50
    weeklies does not tell you which one is the 0-DTE. Unparseable entries fall
    back to the raw string rather than being dropped."""
    import datetime as dt

    today = today or dt.date.today()
    out = {}
    for e in expirations or []:
        try:
            out[e] = f"{e} ({(dt.date.fromisoformat(str(e)) - today).days})"
        except (ValueError, TypeError):
            out[e] = str(e)
    return out


def leg_lines(legs):
    """yAxis plotLines for each leg: short solid / long dashed, put/call colored."""
    lines = []
    for leg in legs or []:
        strike = leg.get("strike")
        if not isinstance(strike, (int, float)):
            continue
        otype = leg.get("option_type", "")
        side = leg.get("side", "")
        color = CALL_COLOR if otype == "call" else PUT_COLOR
        pl = {"value": float(strike), "color": color, "width": 1.5, "zIndex": 4,
              "label": {"text": f"{side} {otype} {_fmt.strike(strike)}",
                        "style": {"color": color, "fontSize": "10px"}}}
        if side == "long":
            pl["dashStyle"] = "Dash"
        lines.append(pl)
    return lines


def summary_text(payload):
    """A compact "Spot … · ATM IV …% · Expected move ±$ (±%) to <expiry>" line
    shown above the chart. The move's half-width is read off the LAST point of
    the payload's own ``em_upper`` cone (the series actually plotted) rather
    than recomputed independently, so the number can never disagree with the
    drawn cone. Each clause degrades independently — a missing/non-finite
    ``atm_iv``, an empty cone, or a missing spot just omits that clause, not
    the whole line. Returns "" when there is nothing to say. Total over junk
    input (a non-dict payload, wrong-shaped cone points, etc.) — never
    raises."""
    p = payload if isinstance(payload, dict) else {}
    parts = []

    spot = p.get("spot")
    spot_ok = (isinstance(spot, (int, float)) and not isinstance(spot, bool)
               and math.isfinite(spot) and spot > 0)
    if spot_ok:
        parts.append(f"Spot {spot:.2f}")

    atm_iv = p.get("atm_iv")
    if (isinstance(atm_iv, (int, float)) and not isinstance(atm_iv, bool)
            and math.isfinite(atm_iv)):
        parts.append(f"ATM IV {atm_iv * 100:.2f}%")

    em_upper = p.get("em_upper") or []
    if spot_ok and em_upper:
        last = em_upper[-1]
        upper = last[1] if isinstance(last, (list, tuple)) and len(last) >= 2 else None
        if (isinstance(upper, (int, float)) and not isinstance(upper, bool)
                and math.isfinite(upper)):
            dollar = upper - spot
            pct = dollar / spot * 100
            clause = f"Expected move ±{dollar:.2f} (±{pct:.2f}%)"
            expiry = p.get("expiry")
            if expiry:
                clause += f" to {expiry}"
            parts.append(clause)

    return " · ".join(parts)


# ── the live range forecast (shadow) ────────────────────────────────────────
#: The view ``options_svc.range_live`` publishes after each 15-minute slot.
RANGE_VIEW = "options:range_live"
RANGE_TITLE = "Range forecast (shadow)"
RANGE_HELP = ("How far the price is likely to travel, high to low, from the bars "
              "already closed today. Fitted on earlier sessions and scored on Model "
              "Health. Shadow: no rule, score or trade uses it.")


def _clock(t_min) -> str:
    m = _fmt.num(t_min)
    return "" if m is None else f"{int(m) // 60:02d}:{int(m) % 60:02d}"


def range_forecast_lines(view, symbol, today) -> list:
    """The forecast's lines for ``symbol``: a heading with the time it was made,
    then one line per horizon with the likely range in points, its 10th to 90th
    band, and the move the volatility index implies for the same stretch. Empty
    when the view is not today's, holds no forecast for the symbol, or is not a
    mapping at all. ``symbol`` is matched without its ``$``. Never raises."""
    v = view if isinstance(view, dict) else {}
    if not today or v.get("day") != str(today):
        return []
    want = str(symbol or "").replace("$", "").upper()
    symbols = v.get("symbols") if isinstance(v.get("symbols"), dict) else {}
    entry = next((e for s, e in symbols.items()
                  if str(s).replace("$", "").upper() == want and isinstance(e, dict)), None)
    if not want or entry is None:
        return []
    lines = []
    for h in entry.get("horizons") or []:
        if not isinstance(h, dict):
            continue
        low, mid, high = (_fmt.num(h.get(k)) for k in ("low", "mid", "high"))
        minutes = _fmt.num(h.get("minutes"))
        if None in (low, mid, high, minutes) or mid <= 0:
            continue
        label = ("Rest of session" if h.get("horizon") == 0
                 else f"Next {minutes:.0f} minutes")
        line = (f"{label}: {_fmt.price(mid)} points likely "
                f"({_fmt.price(low)} to {_fmt.price(high)})")
        implied = _fmt.num(h.get("implied_mid"))
        if implied is not None and implied > 0:
            line += (f" · the volatility index implies {_fmt.price(implied)} "
                     f"({_fmt.pct((implied / mid - 1.0) * 100.0, signed=True)})")
        lines.append(line)
    if not lines:
        return []
    made = _clock(entry.get("t_min"))
    head = f"{RANGE_TITLE} · {want}" + (f" · from bars closed by {made} Central" if made else "")
    return [head] + lines


def expected_move_figure(payload, timeframe="daily", legs=None):
    """Highcharts options for the candlestick + EM cone + leg lines.

    ``legs`` overrides the payload's own legs when given (INCLUDING an empty
    list, which clears the lines) — the page passes its current strike/type
    selection so a strike change repaints locally instead of re-running the
    service. ``timeframe`` is accepted for future intraday support."""
    p = payload or {}
    candles = p.get("candles") or []
    em_upper = p.get("em_upper") or []
    em_lower = p.get("em_lower") or []
    title = p.get("symbol") or "Expected Move"
    if p.get("expiry"):
        title = f"{title} — Expected Move to {p['expiry']}"

    series = [{
        "type": "candlestick", "name": p.get("symbol") or "Price", "data": candles,
        "color": DOWN_COLOR, "upColor": UP_COLOR,
        "lineColor": DOWN_COLOR, "upLineColor": UP_COLOR,
    }]
    # spline (not line) so the sqrt-time cone renders as a smooth parabola through
    # the (sparse, trading-day) points instead of straight segments. Solid (no
    # dashStyle) — a dashed cone read as visually "broken".
    if em_upper:
        series.append({"type": "spline", "name": "Upper EM", "data": em_upper,
                       "color": EM_UP_COLOR, "marker": {"enabled": False}})
    if em_lower:
        series.append({"type": "spline", "name": "Lower EM", "data": em_lower,
                       "color": EM_DOWN_COLOR, "marker": {"enabled": False}})

    return {
        "chart": {"backgroundColor": "transparent", "height": 540},
        "title": {"text": title, "style": {"color": "#e6e6e6"}},
        "credits": {"enabled": False},
        "accessibility": {"enabled": False},
        "legend": {"enabled": True, "itemStyle": {"color": "#bdbdbd"}},
        "rangeSelector": {"enabled": False},
        "navigator": {"enabled": False},
        "scrollbar": {"enabled": False},
        # X crosshair: keep the vertical line, drop the (raw-ms) label box — the
        # date is shown in the tooltip header instead (see note above).
        # ordinal=True (the stockChart default, set explicitly) collapses
        # non-trading days (weekends/holidays) so there are no blank gaps — the
        # candles + trading-day-only cone render contiguously.
        "xAxis": {**_DARK_AXIS, "type": "datetime", "ordinal": True,
                  "crosshair": {"label": {"enabled": False}, "snap": False}},
        # Y crosshair: line + a 2dp PRICE label box.
        "yAxis": {**_DARK_AXIS, "title": {"text": "Price"}, "opposite": False,
                  "crosshair": {"label": {"enabled": True,
                                          "format": "{value:.2f}"},
                                "snap": False},
                  "plotLines": leg_lines(p.get("legs") if legs is None else legs)},
        # Shared tooltip carries the DATE (header) + OHLC at the cursor on hover.
        # valueDecimals=2 limits the EM/price values to 2 decimals in the tooltip
        # regardless of the underlying float precision.
        "tooltip": {"shared": True, "xDateFormat": "%a, %b %e, %Y",
                    "valueDecimals": 2},
        # No hover-dim: without this Highcharts fades every non-hovered series
        # (candles or EM lines) to ~0.2 opacity on hover (see the RRG chart in
        # sentiment_rotation.py for the sibling opacity-based use of this hook).
        "plotOptions": {"series": {"states": {"inactive": {"enabled": False}}}},
        "series": series,
    }


def render(public=False):
    """Build the Expected Move page: input row + persistent candlestick chart.

    ``public=True`` is the PUBLIC site's Expected Move (``em_live``, 2026-10-24),
    answered through the public tools stream. It returns before this page
    builds anything, so the owner's ``em_chain`` / ``expected_move`` commands
    and the single-user ``shared_position`` never exist on the public origin.
    Every function here that enqueues opens with ``if not _may_enqueue: return``.

    Expiry and strike are now **chain-driven dropdowns**: typing a symbol loads
    its live expirations (an ``em_chain`` command → ``cache:options:em_chain``),
    picking an expiry populates that expiry's strike ladder and redraws, and
    picking a strike/put-call is a **local-only** repaint (no round trip — the
    strike is just a plotLine, see ``expected_move_figure``'s ``legs`` override).

    Handoff flow: a stashed payload (from Scanner/Paper/Captured/Calculator) is
    consumed once on load, its command enqueued immediately, and its chain
    loaded so the dropdowns populate. Standalone flow: the user types a symbol
    (chain loads on tab-out/Enter), picks an expiry (draws), and optionally
    picks a strike + put/call (local repaint only).

    ⚠ One behaviour change with the 2026-09-20 kit migration: ``kit.symbol_field``
    carries the app-wide ``enter_always=True``, so pressing **Enter** on an
    UNCHANGED symbol now reloads its expirations where it used to do nothing.
    That is the standard's intent — Enter is the reader pressing Load — and it
    costs one ``em_chain`` command. Tab-out keeps its dedup either way."""
    if public:
        from . import em_live
        return em_live.render()
    # The private page on the public origin would be a bug: nothing routes it
    # there (the public screen passes public=True). The gate is the belt the
    # live-commands guard asks every published module for - the Calculator's.
    import shell as _shell_gate
    _may_enqueue = _shell_gate.may_enqueue()
    from nicegui import ui

    import bus_client

    from pages import busy as _busy
    from pages import ui_kit as kit

    from pages.ui_guard import guard

    from . import handoff
    from . import shared_position as _shared

    # "chain" holds the last-loaded ``cache:options:em_chain`` payload (expiries
    # + per-expiry strike ladders); "payload" holds the last expected-move result
    # (candles/cone/legs) — the two are polled + repainted independently.
    # "seeding" suppresses on_value_change while THIS code (not the user) is
    # writing expiry_sel.value, so a programmatic sync can never fire a spurious
    # _draw() — see the on_value_change re-entrancy note below.
    # "drawn_symbol" is the symbol the chart was last actually drawn FOR (set at
    # the _enqueue choke point) — used to force a redraw on a symbol switch that
    # happens to keep the same expiry string (see _apply_chain).
    # "strike_touched" is True once the user has picked (or explicitly cleared)
    # a strike — distinct from strike_sel.value is None, which is ambiguous
    # between "never touched" and "deliberately cleared" (see _strike_changed).
    # "strike_seeding" is strike_sel's own analog of "seeding" — kept SEPARATE
    # (not reused) so a strike default and an expiry sync can never be confused
    # with each other; it suppresses on_value_change while THIS code (not the
    # user) writes strike_sel.value in _fill_strikes.
    # "preserve_handed_legs" is True while there is a handed (Scanner/Paper/
    # Captured/Calculator, or the shared position) leg list on screen that a
    # silent strike default must not be allowed to clobber — see _fill_strikes
    # + the handoff block below. "handed_legs" / "handed_symbol" are that list
    # and the symbol its strikes belong to: a Draw keeps drawing it (a new
    # expiry no longer wipes a spread's lines) until the reader picks a strike
    # or a chain for another symbol lands.
    state = {"ver": None, "chain_ver": None, "last": None,
             "payload": None, "chain": {}, "seeding": False,
             "drawn_symbol": None, "strike_touched": False,
             "strike_seeding": False, "preserve_handed_legs": False,
             "handed_legs": None, "handed_symbol": None,
             "range": None, "range_ver": None}

    with kit.page():
        # ⚠ ``stale=False``. ``options:expected_move`` is REQUEST/RESPONSE — the
        # service publishes it only in answer to a Draw — so nothing is ever due
        # and an age can never mean "behind". The stamp still answers the
        # question this reader has: whether the cone on screen is the one the
        # last Draw brought back. No page ACTION sits beside it — Draw, in the
        # control bar under it, is this screen's one action.
        head = kit.header(screen_names.name("/options/expected-move"), view="options:expected_move", stale=False)
        kit.tour_mark(head.row, "expected-move-header")

        with kit.control_bar():
            kit.tour_mark(ui.context.slot.parent, "expected-move-controls")   # the bar itself
            symbol_in = kit.symbol_field(value="SPY",
                                         on_load=lambda: _load_chain(user=True))
            expiry_sel = kit.select_field("Expiry", {}, with_input=True,
                                          width="w-56")
            strike_sel = kit.select_field("Strike (optional)", {}, with_input=True,
                                          clearable=True, width="w-40")
            # Stays a raw ``ui.toggle``: put/call is a two-state segmented
            # picker over an ALREADY-loaded ladder, not a field with a value to
            # type, and ``ui.toggle`` is not one of the controls the kit guards.
            type_tog = ui.toggle(["put", "call"], value="put")
            lookback_sel = kit.select_field("Look-back", em_lookback_options(),
                                            value="auto", width="w-40")
            # The page's Go button, already sitting right after the last field.
            draw_btn = kit.button("Draw", kind="primary", icon="show_chart")

        # ⚠ The two rules below are what make ``kit.gate`` BITE: it asks each
        # field's OWN validation, and a field with none is always valid. They
        # are deliberately SILENT (``without_auto_validation``) — a reader
        # mid-retype of a ticker, or a symbol switch that drops the kept expiry
        # out of the new chain, must not turn a field red. The held Draw button
        # is the signal, which is the whole point of gating rather than
        # toasting. ``error = None`` undoes the one ``validate()`` the
        # ``validation`` setter runs as it is assigned.
        for _f, _rule in ((symbol_in, {"Enter a symbol": lambda v: bool((v or "").strip())}),
                          (expiry_sel, {"Pick an expiry": lambda v: bool(v)})):
            _f.validation = _rule
            _f.without_auto_validation()
            _f.error = None

        status = kit.status_line()
        summary_lbl = ui.label("").classes(f"text-sm {MUTED}")
        # The live range forecast for the symbol on screen: private (this
        # render never runs on the public origin) and hidden until there is
        # one for today.
        range_box = ui.column().classes("w-full gap-0")
        range_box.set_visibility(False)

        # stockChart gives an ordinal x-axis (collapses non-trading-day gaps); the
        # stock module also provides candlestick + crosshair label boxes.
        chart_box = kit.tour_mark(ui.element("div").classes("w-full"), "expected-move-chart")
        with chart_box:
            chart = ui.highchart(expected_move_figure({}), type="stockChart",
                                 extras=["stock"]).classes("w-full")
        # Both waits land here: loading a symbol's expirations, and computing the
        # move itself. Until either returns the chart still shows the previous
        # symbol. Deliberately ``build_busy`` rather than ``kit.region``: nothing
        # on this page CLEARS a container — the chart is one persistent element
        # updated in place — so a region would be a layout wrapper with no job,
        # and the spinner belongs on the chart box it covers.
        chart_busy = _busy.build_busy(chart_box, "Loading…")

    # ── the two waits share ONE scrim ────────────────────────────────────────
    # Loading a symbol's expirations and computing the move are INDEPENDENT
    # fetches that are routinely in flight together (picking an expiry while the
    # chain for a new symbol is still coming), and both cover the chart. Until
    # 2026-09-20 either one landing called ``chart_busy.hide()`` outright, so a
    # chain load landing mid-compute took the compute's spinner down with it and
    # the page read as finished while it was still working. ``waits`` names what
    # is still outstanding; only the last one out turns the light off.
    waits = set()

    def _wait_start(key, msg):
        waits.add(key)
        chart_busy.show(msg)

    def _wait_done(key):
        waits.discard(key)
        # ``visible()`` is the backstop's footprint: if busy.py's 30 s watchdog
        # has already taken the scrim down, an outstanding claim is stale and
        # would otherwise swallow the NEXT fetch's hide.
        if not waits or not chart_busy.visible():
            waits.clear()
            chart_busy.hide()

    def _paint_range():
        """Redraw the forecast lines for the symbol the chart is drawn for (the
        symbol box before any draw)."""
        import datetime as _dt
        lines = range_forecast_lines(state["range"], state["drawn_symbol"] or symbol_in.value,
                                     _dt.date.today().isoformat())
        range_box.clear()
        with range_box:
            kit.tip(RANGE_HELP)       # a child, so clear() above removed the last one
            for i, text in enumerate(lines):
                ui.label(text).classes("text-sm" if i == 0 else f"text-sm {MUTED}")
        range_box.set_visibility(bool(lines))

    def _current_legs():
        """The leg list for the CURRENT strike/type selection (may be empty)."""
        if strike_sel.value is None:
            return []
        return [{"strike": float(strike_sel.value),
                 "option_type": type_tog.value, "side": "short"}]

    def _drawn_legs():
        """The legs a Draw sends: the handed list while it still stands (see
        "handed_legs" above), else the strike/type selection."""
        if state["preserve_handed_legs"] and state["handed_legs"]:
            return [dict(l) for l in state["handed_legs"]]
        if strike_sel.value is None:
            return []
        return [{"strike": float(strike_sel.value),
                 "option_type": type_tog.value, "side": "short"}]

    def _repaint(payload=None):
        """Repaint from the SERVICE's own legs (a poll landing a fresh result).

        Deliberately does NOT apply the local strike/type override here: a
        freshly-enqueued payload — including a multi-leg handoff (PCS/IC/…) —
        already carries its own authoritative ``legs`` list, and the user has
        not touched the strike dropdown for this result yet. Applying
        ``_current_legs()`` unconditionally would replace those handed lines
        with an empty single-strike selection the instant the result lands.
        The local override only engages once the user picks a strike/type —
        see ``_repaint_local``."""
        if payload is not None:
            state["payload"] = payload
            err = (payload or {}).get("error")
            spec = ((payload or {}).get("lookback") or {}).get("label") or ""
            status.text = err or (f"Look-back: {spec}" if spec else "")
        chart.options = expected_move_figure(state["payload"] or {})
        chart.update()
        summary_lbl.text = summary_text(state["payload"])

    def _repaint_local():
        """Repaint with the CURRENT strike/type selection as a local override —
        no service round trip (the plotline only needs the already-loaded
        chain/spot, not a re-run of the cone/candle compute)."""
        chart.options = expected_move_figure(state["payload"] or {},
                                             legs=_current_legs())
        chart.update()

    @guard
    def _enqueue(payload):
        if not _may_enqueue:
            return
        # ⚠ A refusal, no longer a message. "Symbol + expiry required." was FIELD
        # VALIDATION delivered as an outcome toast, and the Draw button is now
        # simply held disabled until both are set (``kit.gate`` below), so there
        # is nobody left to tell: every other caller here is internal and already
        # knows it has both. The check stays so an internal caller can never
        # enqueue a half-payload.
        if not payload or not payload.get("symbol") or not payload.get("expiry"):
            return
        # Remember the query (sans look-back) so a look-back change can re-run it.
        state["last"] = {k: payload.get(k) for k in ("symbol", "expiry", "legs")}
        # Single choke point for every draw (Draw button, expiry pick, look-back
        # change, handoff) — records the symbol the chart is now FOR, so a later
        # chain load can tell a real symbol switch apart from a same-symbol
        # refresh even when the expiry string happens to survive unchanged.
        state["drawn_symbol"] = payload["symbol"]
        args = {**payload, "lookback": lookback_sel.value}
        bus_client.request("options", {"type": "expected_move", "args": args})
        # What is drawn is the position the Calculator and the Simulator open
        # with next. ``merge_view`` keeps what this page cannot see (quantities,
        # prices, share legs), and an unchanged draw changes nothing. The strike
        # the page pre-selects nearest spot is a convenience, not a position:
        # only a handed list or a strike the reader picked is shared.
        named = state["strike_touched"] or state["preserve_handed_legs"]
        _shared.publish_view(payload["symbol"], payload["expiry"],
                             payload.get("legs") if named else None)
        status.text = f"Computing expected move for {payload['symbol']}…"
        _wait_start("compute", f"Computing expected move for {payload['symbol']}…")

    @guard
    def _draw():
        _enqueue({"symbol": (symbol_in.value or "").replace("$", "").upper(),
                  "expiry": expiry_sel.value or "", "legs": _drawn_legs()})

    @guard
    def _lookback_changed():
        if not state.get("last"):
            return
        payload = state["last"]
        if state.get("strike_touched"):
            # The user has taken manual control of the leg overlay since this
            # query was last enqueued (state["last"] only ever stores what was
            # sent, never updated by a LOCAL-only strike/type repaint) — resend
            # the CURRENT on-screen selection so a look-back change can't
            # silently revert a picked strike back to the stale legs. Gated on
            # strike_touched so an UNTOUCHED multi-leg handoff (PCS/IC/…) still
            # re-sends its own multi-leg list, not an empty override.
            payload = {**payload, "legs": _current_legs()}
        _enqueue(payload)

    @guard
    def _load_chain(user=False):
        if not _may_enqueue:
            return
        sym = (symbol_in.value or "").replace("$", "").upper()
        if not sym:
            return
        if user:
            # A symbol the reader loads is shared at once, before any expiry is
            # picked; the page's own start-up load is not an edit.
            _shared.publish_view(sym, None)
        bus_client.request("options", {"type": "em_chain", "args": {"symbol": sym}})
        status.text = f"Loading {sym} expirations…"
        _wait_start("chain", f"Loading {sym} expirations…")

    @guard
    def _strike_changed():
        if state["strike_seeding"]:
            return  # programmatic default from _fill_strikes, not a user pick
        # Local-only: the strike is a plotLine, and the candles/cone do not
        # depend on it. No command, no chain refetch.
        if strike_sel.value is not None:
            # Only a REAL strike pick counts as "the user took control of the
            # local override" — toggling put/call before ever picking a strike
            # must not latch this, or a later look-back change would resend an
            # empty override in place of a still-untouched handed multi-leg
            # list (see _lookback_changed). Once latched it stays latched
            # (including through an explicit clear back to None), since that
            # too is a deliberate user action, not "never touched".
            state["strike_touched"] = True
            # The user has now demonstrably taken manual control, so a handed
            # payload's legs no longer need silent-default protection either
            # (see _fill_strikes) — a later symbol switch is free to re-default.
            state["preserve_handed_legs"] = False
            # A picked strike is a one-leg position the Strategy Tools share.
            _shared.publish_view(symbol_in.value, expiry_sel.value,
                                 _current_legs())
        _repaint_local()

    def _fill_strikes():
        """Repopulate the strike ladder for the current expiry and, when
        nothing is already kept, pre-select the strike nearest spot — so the
        user isn't scrolling a 181-strike ladder.

        The default is SKIPPED while ``state["preserve_handed_legs"]`` is set
        (a Scanner/Paper/Captured/Calculator handoff's own multi-leg — or
        single-leg — list is on screen and the user hasn't touched the strike
        dropdown yet): silently pre-filling strike_sel.value there wouldn't
        itself repaint the chart (that only happens via a REAL, unguarded
        on_value_change), but it WOULD make a later put/call toggle look like
        "the user already picked a strike" (``strike_sel.value is not None``
        in ``_strike_changed``), latching strike_touched and replacing the
        handed lines with a single-strike override the user never asked for.

        The write itself is wrapped in ``state["strike_seeding"]`` (strike_sel's
        own guard, kept separate from expiry_sel's ``state["seeding"]`` so the
        two programmatic syncs can't be confused) so it can never fire
        on_value_change -> _strike_changed on its own."""
        ladder = (state["chain"].get("strikes") or {}).get(expiry_sel.value) or []
        keep = strike_sel.value
        strike_sel.options = strike_options(ladder)
        new_value = keep if keep in strike_sel.options else None
        if new_value is None and not state["preserve_handed_legs"]:
            new_value = nearest_strike(ladder, state["chain"].get("spot"))
        state["strike_seeding"] = True
        try:
            strike_sel.value = new_value
            strike_sel.update()
        finally:
            state["strike_seeding"] = False

    @guard
    def _expiry_changed():
        if state["seeding"]:
            return  # programmatic sync (handoff seed / chain poll), not a user pick
        _fill_strikes()
        if expiry_sel.value:
            _draw()

    def _apply_chain(version):
        """Apply a freshly-landed ``options:em_chain`` payload. Not decorated with
        ``@guard`` itself — called only from the already-guarded coalesced
        ``_poll`` tick."""
        state["chain_ver"] = version
        meta = bus_client.read("options:em_chain") or {}
        state["chain"] = meta
        if meta.get("error"):
            status.text = meta["error"]
            return
        chain_symbol = meta.get("symbol")
        if chain_symbol and chain_symbol != state["handed_symbol"]:
            # The handed strikes belong to another symbol: from here the
            # strike ladder and its nearest-spot default are this chain's.
            state["preserve_handed_legs"] = False
            state["handed_legs"] = None
        keep = expiry_sel.value
        # Re-pointing the select at its OWN current value is a no-op in NiceGUI
        # (on_value_change only fires on an actual change), so this seeding guard
        # only matters the rare time the kept expiry drops out of a refreshed
        # chain (value flips to None) — belt-and-braces against ever firing a
        # spurious _draw() from a background poll.
        state["seeding"] = True
        try:
            expiry_sel.options = expiry_options(meta.get("expirations") or [])
            expiry_sel.value = keep if keep in expiry_sel.options else None
            expiry_sel.update()
        finally:
            state["seeding"] = False
        _fill_strikes()
        # A standard monthly expiry (e.g. "2026-09-18") is commonly listed for
        # BOTH the old and the new symbol, so the reassignment above can be a
        # value-unchanged no-op — on_value_change never fires, _expiry_changed
        # never runs, and _draw() never runs FOR THE NEW SYMBOL. Left alone,
        # the chart would keep showing the OLD symbol's candles/cone paired
        # with the NEW symbol's strike ladder (silently mismatched data — the
        # exact class of bug the chain-driven dropdowns exist to remove).
        # Force the redraw here, independent of whether the expiry string
        # moved, whenever the just-loaded chain names a different symbol than
        # the one the chart is currently drawn for. No-op until an expiry is
        # actually selected (nothing to draw yet).
        if chain_symbol and chain_symbol != state["drawn_symbol"] and expiry_sel.value:
            _draw()

    draw_btn.on_click(_draw)
    # Held disabled until there is both a symbol and an expiry to draw. Wired
    # BEFORE the hand-off block below, so a seeded expiry hands Draw back too.
    kit.gate(draw_btn, symbol_in, expiry_sel)
    expiry_sel.on_value_change(lambda e: _expiry_changed())
    strike_sel.on_value_change(lambda e: _strike_changed())
    type_tog.on_value_change(lambda e: _strike_changed())
    lookback_sel.on_value_change(lambda e: _lookback_changed())

    @guard
    def _poll():
        # One coalesced 1s tick: read both view versions in a single pipelined
        # round-trip (cheap :ver counters, no payload deserialize) and dispatch
        # only whichever changed — the house pattern (see pages/options/gamma.py).
        v = bus_client.read_versions(["options:expected_move", "options:em_chain",
                                      RANGE_VIEW])
        if v[RANGE_VIEW] != state["range_ver"]:
            state["range_ver"] = v[RANGE_VIEW]
            state["range"] = bus_client.read(RANGE_VIEW)
            _paint_range()
        if v["options:expected_move"] != state["ver"]:
            state["ver"] = v["options:expected_move"]
            _repaint(bus_client.read("options:expected_move"))
            _paint_range()          # the chart may now be for another symbol
            _wait_done("compute")
        if v["options:em_chain"] != state["chain_ver"]:
            _apply_chain(v["options:em_chain"])
            _wait_done("chain")

    # A hand-off wins; otherwise the page opens on the position the Calculator
    # and the Simulator share, drawn exactly as a hand-off would be.
    pending = handoff.take_pending_expected_move()
    if not pending:
        position = _shared.current()
        if position:
            pending = {"symbol": position["symbol"],
                       "expiry": position.get("expiry"),
                       "legs": _shared.view_legs(position)}
    if pending:
        symbol_in.value = pending.get("symbol") or symbol_in.value
        if pending.get("legs"):
            # A handed leg list (single OR multi) must survive the chain load
            # that's about to run (_load_chain -> _apply_chain -> _fill_strikes)
            # untouched by the strike-nearest-spot default — see _fill_strikes.
            state["preserve_handed_legs"] = True
            state["handed_legs"] = [dict(l) for l in pending["legs"]]
            state["handed_symbol"] = (symbol_in.value or "").replace("$", "").upper()
        if pending.get("expiry"):
            # Seed the select with the handed expiry so it shows BEFORE the
            # chain lands; _apply_chain keeps it if the real list contains it.
            # Guarded (seeding=True) so this programmatic set can't fire
            # _expiry_changed -> a premature _draw() with the WRONG (empty
            # single-strike) legs, ahead of the _enqueue(pending) below which
            # carries the real (possibly multi-leg) payload.
            state["seeding"] = True
            try:
                expiry_sel.options = expiry_options([pending["expiry"]])
                expiry_sel.value = pending["expiry"]
                expiry_sel.update()
            finally:
                state["seeding"] = False
        state["ver"] = bus_client.read_version("options:expected_move")
        state["chain_ver"] = bus_client.read_version("options:em_chain")
        # A symbol-only hand-off (the Symbol Dossier's link) has nothing to
        # draw yet: load its expirations and let the user pick one. This branch
        # is older than the gate and was the evidence FOR it — it existed to
        # route around a "Symbol + expiry required." toast fired at a reader who
        # had asked for nothing wrong. Draw now simply stays held until the pick.
        if pending.get("expiry"):
            _enqueue(pending)
        _load_chain()
    else:
        state["ver"] = bus_client.read_version("options:expected_move")
        state["chain_ver"] = bus_client.read_version("options:em_chain")
        _load_chain()

    ui.timer(1.0, _poll)
