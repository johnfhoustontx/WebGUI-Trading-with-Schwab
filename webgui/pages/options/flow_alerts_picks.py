"""What a reader has picked on Flow Alerts, and the rules for changing it.

Pure. Every value that arrives is BROWSER input: it is checked against its own
list before it touches a pick, a setting or the Dealer Positioning hand-off.

Design: docs/plans/2026-12-24-flow-alerts-by-symbol-design.md, "What a click does"
"""
from dataclasses import dataclass, field

from . import flow_alerts_model as _m
from .panel_events import event_value

VIEW_EVENT, SIDE_EVENT = "fx_alerts_view", "fx_alerts_side"
KIND_EVENT, ORDER_EVENT = "fx_alerts_kind", "fx_alerts_order"
SORT_EVENT, SYMBOL_EVENT = "fx_alerts_sort", "fx_alerts_symbol"
CELL_EVENT, OPEN_EVENT = "fx_alerts_cell", "fx_alerts_open"
ROW_EVENT = "fx_alerts_row"     # a row of the list: opens its alert, never closes it
MORE_EVENT, GAMMA_EVENT = "fx_alerts_more", "fx_alerts_gamma"

# What ``apply`` handles; GAMMA_EVENT leaves the page and changes no pick.
PICK_EVENTS = (VIEW_EVENT, SIDE_EVENT, KIND_EVENT, ORDER_EVENT, SORT_EVENT, SYMBOL_EVENT,
               CELL_EVENT, OPEN_EVENT, ROW_EVENT, MORE_EVENT)

VIEWS = {"symbol": "By symbol", "time": "By time"}
SIDES = {"all": "All", "call": "Calls", "put": "Puts"}
ORDERS = {"count": "Most alerts", "latest": "Latest", "name": "A to Z"}
PARTS = ("grid", "list", "before")
CLOSED = ""                     # the reader closed the open alert
# A heading's first click: figures from the top, words from A.
_FALLING = ("time", "size", "odd", "bought")


@dataclass(frozen=True)
class Known:
    """What today's SHOWN alerts can be asked for."""
    symbols: frozenset = frozenset()
    columns: frozenset = frozenset()
    ids: dict = field(default_factory=dict)     # alert id -> symbol


def start(saved=None, symbol=None):
    """A page's opening picks. Only the hidden types are remembered. ``symbol``
    is one handed over by another page (the Symbol board's link): it becomes
    the pick the first time today's alerts hold it, and is then forgotten."""
    return {"view": "symbol", "side": "all", "order": "count", "sort": ("time", True),
            "saved": tuple(t for k in _m.hidden_kinds(saved) for t in _m.KINDS[k]),
            "symbol": None,     # the reader's own pick
            "handed": symbol,   # another page's, until the alerts are read
            "shown": None,      # what the side list last showed, so it does not hop
            "cell": None,       # (symbol, column key)
            "open": None,       # an alert id; None is the symbol's biggest
            "more": frozenset()}


def allowed(event, known):
    """The values ``event`` may carry; empty for an event nobody knows."""
    return {VIEW_EVENT: VIEWS, SIDE_EVENT: SIDES, KIND_EVENT: _m.KINDS, ORDER_EVENT: ORDERS,
            SORT_EVENT: _m.SORTS, MORE_EVENT: PARTS, SYMBOL_EVENT: known.symbols,
            GAMMA_EVENT: known.symbols, OPEN_EVENT: known.ids,
            ROW_EVENT: known.ids}.get(event, ())


def _cell(args, known):
    if isinstance(args, (list, tuple)) and len(args) == 1:
        args = args[0]
    if not isinstance(args, str):
        return None
    symbol, _bar, column = args.rpartition("|")
    return (symbol, column) if symbol in known.symbols and column in known.columns else None


def checked(event, args, known):
    """The event's value when it is one it may carry, else None."""
    if event == CELL_EVENT:
        return _cell(args, known)
    return event_value(args, allowed(event, known))


def apply(picks, event, args, known, opened=None):
    """Apply one event to ``picks``; True when it changed something. ``opened``
    is the alert open on screen, which a second click closes."""
    value = checked(event, args, known)
    if value is None or event == GAMMA_EVENT:
        return False
    new = dict(picks)
    if event == KIND_EVENT:
        new["saved"] = tuple(_m.saved_after(picks["saved"], value))
    elif event == SORT_EVENT:
        key, falling = picks["sort"]
        new["sort"] = (value, not falling if value == key else value in _FALLING)
    elif event == MORE_EVENT:
        new["more"] = picks["more"] ^ {value}
    elif event == SYMBOL_EVENT:
        new |= {"symbol": value, "cell": None}
        if value != picks["shown"]:
            new["open"] = None
    elif event == CELL_EVENT:
        new |= {"symbol": value[0], "open": None,
                "cell": None if value == picks["cell"] else value}
    elif event in (OPEN_EVENT, ROW_EVENT):
        symbol = known.ids[value]
        if symbol != picks["shown"] or picks["view"] == "time":     # a row may be of any half hour
            new |= {"symbol": symbol, "cell": None}
        new["open"] = CLOSED if value == opened and event == OPEN_EVENT else value
    else:
        new[{VIEW_EVENT: "view", SIDE_EVENT: "side", ORDER_EVENT: "order"}[event]] = value
    changed = new != picks
    picks.update(new)
    return changed


def settle(picks, alerts, columns):
    """Forget what today's shown alerts no longer hold, and fix which symbol the
    side list shows. Returns what may be asked for next."""
    kept = _m.keep(alerts, picks["side"], _m.hidden_kinds(picks["saved"]))
    known = Known(frozenset(a.symbol for a in kept), frozenset(c.key for c in columns),
                  {a.id: a.symbol for a in kept})
    if picks.get("handed") and known.symbols:
        # Used once, on the first paint that has alerts: the page's very first
        # paint has read nothing, and a pick is dropped when nothing holds it.
        handed, picks["handed"] = picks["handed"], None
        if handed in known.symbols:
            picks["symbol"] = handed
    if picks["symbol"] not in known.symbols:
        picks["symbol"] = None
    picks["shown"] = _m.chosen(_m.grid(kept, columns, picks["order"]),
                               picks["symbol"], picks["shown"])
    if picks["cell"]:
        symbol, key = picks["cell"]
        if symbol != picks["shown"] or not any(
                a.symbol == symbol and columns[i].key == key for a in kept
                if (i := _m.column_index(a, columns)) is not None):
            picks["cell"] = None
    if picks["open"] and known.ids.get(picks["open"]) != picks["shown"]:
        picks["open"] = None
    return known
