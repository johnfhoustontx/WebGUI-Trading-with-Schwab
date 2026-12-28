"""The Symbol page's two on-demand reports: Deep Dive and AI Query.

The owner's only. Both came from the Trade Analyzer's command bar when those
screens were removed (2026-12-28): they have an engine of their own
(``services/trade_svc/deepdive/``) and never depended on the swing model.

* **Deep Dive** builds a long-form report (technicals, fundamentals, options
  analytics, volatility rank) and opens it in a new tab.
* **AI Query** writes a chat prompt from the same digest and opens it in a new
  tab with a Copy button. Nothing is sent to a model.

This module is the ONLY place the Symbol page sends a command from, so
``pages/symbol.py`` itself still sends none (``test_snapshot_tiles.py`` pins
that), and nothing here is built on the public origin: a report spends Schwab
calls (``shell.may_enqueue``).

Two places draw the buttons:

* ``board_actions(symbol)`` beside a board's links, for the board's symbol;
* ``lookup(held, open_board)`` over the tile grid, for ANY ticker: the tiles
  cover only the symbols the app holds, and this is how a symbol outside them
  is still looked up.
"""
import bus_client
import shell as _shell
from nicegui import run, ui

from pages import ui_kit as kit
from pages.ui_guard import guard, guard_async
from shared.symbols import clean_symbol, display_symbol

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
        "new browser tab. It takes a little while. If nothing appears, check "
        "that your browser did not block the new tab."),
    "deepdive_query": (
        "Writes a chat prompt describing this symbol from the app's own data, "
        "and opens it in a new browser tab with a Copy button. Nothing is "
        "sent anywhere: you paste the prompt into a chat yourself."),
}

LOOKUP_LABEL = "Any ticker"
NO_SYMBOL = "Type a ticker first."
NOT_A_TICKER = "That is not a ticker."


def no_tile_text(symbol):
    """What Enter says for a ticker the app holds no tile for. PURE."""
    return (f"{display_symbol(symbol)} has no tile: the tiles cover the "
            "symbols the app holds. Deep Dive and AI Query work for any "
            "ticker.")


def should_open_tab(pending, version, baseline):
    """Open the report tab only when a click is pending AND the view's version
    moved past the one read at click time, so a report cached by an earlier
    run never opens a tab. PURE."""
    return bool(pending) and version is not None and version != baseline


def _buttons(get_symbol):
    """The two buttons, acting on ``get_symbol()`` at click time, and the
    timer that opens each answer. Call inside the row they belong to."""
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
            bus_client.request("trade", {"type": cmd, "args": {"symbol": sym}})
            kit.set_busy(state[f"{cmd}_btn"], timeout=REPORT_TIMEOUT_SEC)
            watch.active = True
        return _go

    for label, cmd, view, _route in REPORTS:
        state[f"{cmd}_btn"] = kit.button(
            label, kind="secondary", on_click=_click(cmd, view),
            tooltip=HELP[cmd])

    @guard
    def _tick():
        waiting = False
        for _label, cmd, view, route in REPORTS:
            if not state.get(f"{cmd}_pending"):
                continue
            version = bus_client.read_version(view)
            if should_open_tab(True, version, state.get(f"{cmd}_ver")):
                state[f"{cmd}_pending"] = False
                kit.set_busy(state[f"{cmd}_btn"], False)
                _shell.navigate_to(f"{route}?v={version}", new_tab=True)
            else:
                waiting = True
        watch.active = waiting

    # Idle until a click: two version probes every two seconds for a page
    # nobody asked a report from would be work for nothing.
    watch = ui.timer(POLL_SEC, _tick, active=False)
    return state


def board_actions(symbol):
    """Deep Dive and AI Query for a board's own symbol. Builds nothing on the
    public origin."""
    if not _shell.may_enqueue():
        return None
    return _buttons(lambda: symbol)


def lookup(held, open_board):
    """The any-ticker bar over the tile grid: a Symbol box and the two report
    buttons. Enter opens the board of a held symbol and says so for any other.

    ``held()`` returns the held set (read off the event loop, on Enter only);
    ``open_board(symbol)`` opens a held symbol's board. Builds nothing on the
    public origin."""
    if not _shell.may_enqueue():
        return None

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
