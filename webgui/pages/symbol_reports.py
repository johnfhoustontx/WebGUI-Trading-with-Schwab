"""The Symbol page's two on-demand reports: Deep Dive and AI Query.

Both came from the Trade Analyzer's command bar when those screens were removed
(2026-12-28): they have an engine of their own
(``services/trade_svc/deepdive/``) and never depended on the swing model.

* **Deep Dive** builds a long-form report (technicals, fundamentals, options
  analytics, volatility rank) and opens it in a pop-up over the page.
* **AI Query** writes a chat prompt from the same digest and opens it in a
  pop-up with a Copy button. Nothing is sent to a model.

This module is the ONLY place the Symbol page sends a command from, so
``pages/symbol.py`` itself still sends none (``test_snapshot_tiles.py`` pins
that).

The controls are the same on both origins (2026-12-29). What a click SENDS is
not, because a report spends Schwab calls:

* the app puts ``deepdive`` / ``deepdive_query`` on ``cmd:trade`` and opens the
  owner's last report (:func:`_owner_buttons`);
* the website asks through ``bus_client.request_public_report``, the one write
  this page may make there, under a per-visitor limit here and a daily budget in
  ``services/trade_svc/reports_public.py``. Each symbol has a result of its own,
  so no visitor is shown a report another one asked for on a different symbol
  (:func:`_public_buttons`).

Two places draw the buttons:

* ``board_actions(symbol)`` beside a board's links, for the board's symbol;
* ``lookup(held, open_board)`` over the tile grid, for ANY ticker: the tiles
  cover only the symbols the app holds, and this is how a symbol outside them
  is still looked up.
"""
import datetime as _dt
import logging
import time
from urllib.parse import quote as _quote

import bus_client
import shell as _shell
import visitor_limit
from nicegui import context, run, ui

from pages import ui_kit as kit
from pages.ui_guard import guard, guard_async
from shared import public_reports as _pr
from shared.symbols import clean_symbol, display_symbol

log = logging.getLogger(__name__)

POLL_SEC = 2.0
# A report takes tens of seconds; the kit's 30 s default would hand the button
# back while it was still being written (a Deep Dive was measured past 90 s).
REPORT_TIMEOUT_SEC = 300

# (label, command, the view it answers on, the route that serves the answer)
REPORTS = (
    ("Deep Dive", "deepdive", "trade:deepdive", "/symbol/deepdive"),
    ("AI Query", "deepdive_query", "trade:deepdive_query",
     "/symbol/deepdive-query"),
)

HELP = {
    "deepdive": (
        "Builds a long-form written report on this symbol and opens it in a "
        "pop-up on this page. It takes a little while."),
    "deepdive_query": (
        "Writes a chat prompt describing this symbol from the app's own data, "
        "and opens it in a pop-up on this page with a Copy button. Nothing "
        "is sent anywhere: you paste the prompt into a chat yourself."),
}

OPEN_TAB = "Open in a new tab"
# The report is a page of its own, with its own scroll. The height is the window
# less the dialog's margin, head and padding, so the pop-up never grows a second
# scrollbar around it.
FRAME = "w-full h-[calc(100vh-200px)] min-h-[240px] border-0 rounded"

# On the website: how long past the queue's own limit a click waits (one run was
# measured past 90 s), what it says when nothing came, and one limiter for the
# whole process, shared by every visitor's page.
PUBLIC_ALLOWANCE_SEC = 180
NO_ANSWER = ("No answer yet. Reports may be busy or offline; please try again "
             "in a few minutes.")
REQUEST_FAILED = "The report could not be requested. Please try again later."
LIMITER = visitor_limit.Limiter(_pr.reports_per_hour)

LOOKUP_LABEL = "Any ticker"
NO_SYMBOL = "Type a ticker first."
NOT_A_TICKER = "That is not a ticker."


def no_tile_text(symbol):
    """What Enter says for a ticker the app holds no tile for. PURE."""
    return (f"{display_symbol(symbol)} has no tile: the tiles cover the "
            "symbols the app holds. Deep Dive and AI Query work for any "
            "ticker.")


def should_open(pending, version, baseline):
    """Open the report only when a click is pending AND the view's version
    moved past the one read at click time, so a report cached by an earlier
    run never opens a pop-up. PURE."""
    return bool(pending) and version is not None and version != baseline


def answered(answer, since):
    """The outcome of a public answer recorded at or after ``since`` (an aware
    datetime), or ``None`` while there is none. An answer left by an earlier
    request never settles this one. PURE."""
    a = answer if isinstance(answer, dict) else {}
    try:
        at = _dt.datetime.fromisoformat(str(a.get("at")))
    except ValueError:
        return None
    if at.tzinfo is None or at < since:
        return None
    return a.get("outcome")


def limit_text():
    """What a visitor over the hourly limit reads."""
    return (f"You have reached the limit of {_pr.reports_per_hour()} reports an "
            "hour. Please try again later.")


def _visitor():
    try:
        return visitor_limit.client_key(context.client.request)
    except Exception:  # noqa: BLE001 - no request is one bucket, not a crash
        return "unknown"


def open_label(label, symbol):
    """The words of a finished report's link. It names the symbol, because the
    ticker box beside it may have moved on to another one. PURE."""
    return f"→ Open {display_symbol(symbol)} {label}"


def _popup(title, href):
    """Show the report at ``href`` in a pop-up over the page. ``kit.window`` is
    built at the client's top level, so a repaint of the page behind it cannot
    take it away, and is deleted on closing, so each open is a new one."""
    win = kit.window(title, width="w-[1100px]")
    win.close_on_outside_click()                # nothing in it to lose
    with win.content:
        kit.link(OPEN_TAB, href, new_tab=True)
        ui.element("iframe").classes(FRAME).props(
            f'src="{href}" title="{title}" referrerpolicy="no-referrer"')
    win.open()
    return win


def _open_report(link_slot, label, symbol, address):
    """Open a finished report in a pop-up, and leave a link that opens it again.
    ``link_slot`` belongs to this report alone, so the other one's stays."""
    path, sep, query = address.partition("?")
    target = _shell.route_for(path)
    link_slot.clear()
    if target is None:
        return
    title, href = f"{display_symbol(symbol)} {label}", f"{target}{sep}{query}"
    with link_slot:
        ui.label(open_label(label, symbol)).classes(kit.LINK).on(
            "click", guard(lambda *_: _popup(title, href)))
        _popup(title, href)


def _link_slots():
    """One empty place per report for its link, in the buttons' own order."""
    with ui.row().classes("items-center gap-3"):
        return {cmd: ui.row().classes("items-center") for _l, cmd, _v, _r in REPORTS}


def _buttons(get_symbol):
    """The two buttons, acting on ``get_symbol()`` at click time, and the timer
    that opens each answer. Call inside the row they belong to."""
    build = _public_buttons if _shell.is_public() else _owner_buttons
    return build(get_symbol)


def _public_buttons(get_symbol):
    """The website's pair: a validated symbol on the public stream, answered
    per symbol."""
    visitor = _visitor()
    waiting, buttons = {}, {}

    def _click(label, cmd, route):
        @guard
        def _go(*_):
            sym = clean_symbol(get_symbol())
            if not sym:
                kit.toast("warn", NO_SYMBOL)
                return
            if cmd in waiting:
                return                              # one of each at a time
            if not LIMITER.allow(visitor):
                kit.toast("warn", limit_text())
                return
            since = _dt.datetime.now(_dt.timezone.utc)
            try:
                bus_client.request_public_report(sym)
            except Exception:  # noqa: BLE001 - worded for the visitor, logged for us
                log.warning("public report request for %s failed", sym, exc_info=True)
                kit.toast("error", REQUEST_FAILED)
                return
            wait = _pr.limits()["max_wait_sec"] + PUBLIC_ALLOWANCE_SEC
            waiting[cmd] = {"symbol": sym, "since": since, "label": label,
                            "route": route, "until": time.monotonic() + wait}
            links[cmd].clear()
            kit.set_busy(buttons[cmd], timeout=wait)
            watch.active = True
        return _go

    for label, cmd, _view, route in REPORTS:
        buttons[cmd] = kit.button(label, kind="secondary",
                                  on_click=_click(label, cmd, route),
                                  tooltip=HELP[cmd])
    links = _link_slots()

    def _done(cmd):
        waiting.pop(cmd, None)
        kit.set_busy(buttons[cmd], False)

    @guard_async
    async def _tick():
        for cmd, ask in list(waiting.items()):
            answer = await run.io_bound(bus_client.read,
                                        _pr.answer_view(ask["symbol"]))
            if cmd not in waiting:
                continue                            # settled by an overlapping tick
            outcome = answered(answer, ask["since"])
            if outcome in _pr.READY:
                _done(cmd)
                _open_report(links[cmd], ask["label"], ask["symbol"],
                             f"{ask['route']}?symbol={_quote(ask['symbol'], safe='')}")
            elif outcome is not None:
                _done(cmd)
                kit.toast("warn", _pr.OUTCOME_TEXT.get(
                    outcome, _pr.OUTCOME_TEXT["error"]))
            elif time.monotonic() > ask["until"]:
                _done(cmd)
                kit.toast("warn", NO_ANSWER)
        watch.active = bool(waiting)

    watch = ui.timer(POLL_SEC, _tick, active=False)
    return buttons


def _owner_buttons(get_symbol):
    """The app's pair: a command on ``cmd:trade``, answered on one view each."""
    state = {}

    def _click(cmd, view):
        @guard
        def _go(*_):
            if not _shell.may_enqueue():
                return
            sym = clean_symbol(get_symbol())
            if not sym:
                kit.toast("warn", NO_SYMBOL)
                return
            state[f"{cmd}_ver"] = bus_client.read_version(view)
            state[f"{cmd}_pending"] = True
            state[f"{cmd}_symbol"] = sym
            links[cmd].clear()
            bus_client.request("trade", {"type": cmd, "args": {"symbol": sym}})
            kit.set_busy(state[f"{cmd}_btn"], timeout=REPORT_TIMEOUT_SEC)
            watch.active = True
        return _go

    for label, cmd, view, _route in REPORTS:
        state[f"{cmd}_btn"] = kit.button(
            label, kind="secondary", on_click=_click(cmd, view),
            tooltip=HELP[cmd])
    links = _link_slots()

    @guard
    def _tick():
        waiting = False
        for label, cmd, view, route in REPORTS:
            if not state.get(f"{cmd}_pending"):
                continue
            version = bus_client.read_version(view)
            if should_open(True, version, state.get(f"{cmd}_ver")):
                state[f"{cmd}_pending"] = False
                kit.set_busy(state[f"{cmd}_btn"], False)
                _open_report(links[cmd], label, state[f"{cmd}_symbol"],
                             f"{route}?v={version}")
            else:
                waiting = True
        watch.active = waiting

    # Idle until a click: two version probes every two seconds for a page
    # nobody asked a report from would be work for nothing.
    watch = ui.timer(POLL_SEC, _tick, active=False)
    return state


def board_actions(symbol):
    """Deep Dive and AI Query for a board's own symbol."""
    return _buttons(lambda: symbol)


def lookup(held, open_board):
    """The any-ticker bar over the tile grid: a Symbol box and the two report
    buttons. Enter opens the board of a held symbol and says so for any other.

    ``held()`` returns the held set (read off the event loop, on Enter only);
    ``open_board(symbol)`` opens a held symbol's board."""

    @guard_async
    async def _resolve(sym):
        if sym in (await run.io_bound(held) or ()):
            open_board(sym)
            return
        kit.toast("info", no_tile_text(sym))

    @guard
    def _enter(*_):
        sym = clean_symbol(box.value)
        if not sym:
            if (box.value or "").strip():
                kit.symbol_error(box, NOT_A_TICKER)
            return
        # The field fires its load synchronously, and the held set is a
        # payload read: hand it to a one-shot timer in this bar's slot.
        with bar:
            ui.timer(0.01, lambda: _resolve(sym), once=True)

    with kit.control_bar() as bar:
        box = kit.symbol_field(LOOKUP_LABEL, on_load=_enter, tab=False)
        _buttons(lambda: box.value)
    return bar
