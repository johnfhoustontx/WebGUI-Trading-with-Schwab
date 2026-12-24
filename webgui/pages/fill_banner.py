"""The "Order filled" banner under the header, and the exits dialog (2026-12-19).

A live ticket sends its opening order ALONE (``config/live_orders.toml
attach_exits = false``). The options service watches the order; when it fills
it publishes the ``live_order:fills`` view (the fill price per unit and the legs)
and has the Portfolio page rebuilt. Every private page's ``_layout`` mounts this
banner, which says what filled and at what price, and OPENS the exits dialog by
itself once per fill: the take-profit and the stop, priced off the fill, as
ThinkorSwim text behind two Copy buttons (``pages/options/tos_exits.py``). The
operator enters them in ThinkorSwim by hand. Nothing here sends anything.

The same dialog is the Portfolio page's **Exits** button, on an option row
that lacks a working stop or a working take-profit at Schwab.

**In the app only**, as the idea banner: it is mounted by ``main._layout``
alone, so the public process never draws it. Shown while live orders are not
off and ``[fills] banner`` is on, for a fill younger than
``[fills] banner_max_age_min``. **Dismiss** clears every fill the banner counts
and opens nothing; **Exit orders** opens the dialog and clears the banner too
(the Portfolio page's Exits button has them afterwards). As the dialog pops for
a fill, the ticket window that sent it closes (``close_ticket``), so
one Esc clears the screen. A dismissed fill stays dismissed, and only a NEW fill pops
the dialog, once, for this process (a single-user app).
"""
from __future__ import annotations

import datetime as _dt
from collections import OrderedDict
from types import SimpleNamespace

from nicegui import ui

import bus_client
from pages import ui_kit as kit
from pages.options import theme as _t
from pages.options import tos_exits, tos_order
from pages.ui_guard import guard
from pages.view_watch import watch_view
from shared import live_orders_config

VIEW = "live_order:fills"
PORTFOLIO = "/portfolio"

_DISMISSED: "OrderedDict[str, None]" = OrderedDict()
_POPPED: "OrderedDict[str, None]" = OrderedDict()
_REMEMBER = 64

NO_EXITS_TEXT = ("No stop and no take-profit went with the order. Copy them into "
                 "ThinkorSwim:")
LIMIT_SOURCE_TEXT = ("Schwab did not say the fill price, so these are priced off "
                     "the order's limit.")
CANNOT_WRITE_TEXT = ("The exits for this trade cannot be written as ThinkorSwim "
                     "text. Set them in ThinkorSwim by hand.")


def _remember(store, key) -> None:
    store[key] = None
    store.move_to_end(key)
    while len(store) > _REMEMBER:
        store.popitem(last=False)


def dismiss(ticket_id: str) -> None:
    _remember(_DISMISSED, ticket_id)


def dismiss_all(shown) -> None:
    """Dismiss every fill the banner counted, so one click clears it. A fill
    that arrives later still brings it back."""
    for f in shown:
        dismiss(f["ticket_id"])


def should_pop(shown) -> bool:
    """Whether the exits dialog opens by itself: the newest fill has not been
    seen yet. Every fill in ``shown`` counts as seen afterwards, so an older
    one that later becomes the newest shown never opens it."""
    if not shown:
        return False
    new = shown[0]["ticket_id"] not in _POPPED
    for f in shown:
        _remember(_POPPED, f["ticket_id"])
    return new


def fill_name(fill) -> str:
    """``SPY vertical 600/595 put``: the symbol, the structure and its strikes."""
    f = fill if isinstance(fill, dict) else {}
    root = str(f.get("symbol") or "").lstrip("$")
    legs = [l for l in f.get("legs") or () if isinstance(l, dict)]
    st = tos_order.structure({"symbol": root, "legs": legs,
                              "net_cost": -1.0 if f.get("debit") else 1.0}) if legs else None
    if st is None:
        return root or "The order"
    strikes = "/".join(tos_order.strike_text(float(l["strike"])) for l in legs)
    kinds = {str(l.get("kind")) for l in legs}
    kind = next(iter(kinds)) if len(kinds) == 1 else ""
    return " ".join(p for p in (root, st["name"], strikes, kind) if p)


def fill_line(fill) -> str:
    """``SPY vertical 600/595 put: 2 filled at 1.23 credit, Trading account, 10:02``."""
    f = fill if isinstance(fill, dict) else {}
    price = f.get("fill_price")
    at = str(f.get("filled_at") or "")
    when = at[11:16] if len(at) >= 16 and at[10] == "T" else ""
    money = f"{float(price):.2f} {'debit' if f.get('debit') else 'credit'}" \
        if isinstance(price, (int, float)) else "an unknown price"
    parts = [f"{f.get('contracts')} filled at {money}", f.get("alias") or "", when]
    return f"{fill_name(f)}: " + ", ".join(p for p in parts if p)


def fills_to_show(payload, now: _dt.datetime, *, mode: str, cfg: dict,
                  dismissed=()) -> list:
    """The fills the banner names, newest first. PURE. ``now`` is aware."""
    if mode == "off" or not cfg.get("banner"):
        return []
    fills = (payload or {}).get("fills") if isinstance(payload, dict) else None
    out = []
    for f in fills if isinstance(fills, list) else ():
        if not isinstance(f, dict) or f.get("ticket_id") in dismissed:
            continue
        if not isinstance(f.get("legs"), list) or not f.get("fill_price"):
            continue
        epoch = f.get("filled_epoch")
        if not isinstance(epoch, (int, float)):
            continue
        age_min = (now.timestamp() - epoch) / 60
        if age_min < -1 or age_min > cfg.get("banner_max_age_min", 480):
            continue
        out.append(f)
    return out


# ── the exits dialog ─────────────────────────────────────────────────────────

def exits_dialog():
    """ONE exits dialog for a page: ``show(title, lines, orders)`` repaints and
    opens it. Build it at the page's own level, never inside a part that a
    repaint deletes."""
    dlg = kit.info_dialog("Exit orders", width="w-[720px]")
    with dlg.content:
        body = ui.column().classes("w-full gap-2")

    @guard
    def _copied(e):
        from pages.options import detail as _detail
        if _detail.tos_copied(getattr(e, "args", None)):
            kit.toast("ok", _detail.TOS_COPIED_TEXT)
        else:
            kit.toast("warn", _detail.TOS_REFUSED_TEXT)

    def show(title, lines, orders, *, portfolio_link=False):
        from pages.options import detail as _detail
        dlg.title.text = title
        body.clear()
        with body:
            for line in lines:
                ui.label(line).classes(f"text-sm {_t.LABEL}")
            if not orders:
                kit.notice(CANNOT_WRITE_TEXT)
            for order in orders:
                with ui.column().classes("w-full gap-1"):
                    kit.button(order["label"], kind="secondary", icon="content_copy",
                               tooltip=order["summary"]) \
                        .on("click", _copied, js_handler=_detail.tos_copy_js(order["text"]))
                    ui.label(order["text"]).classes(
                        f"text-xs font-mono whitespace-pre-wrap break-words {_t.MUTED}")
            if len(orders) > 1:
                ui.label(tos_exits.LINK_NOTE).classes(f"text-xs {_t.TXT_WARN}")
            if portfolio_link:
                import shell as _shell
                kit.button("Open Portfolio", kind="quiet", icon="account_balance_wallet",
                           on_click=lambda: (dlg.close(), _shell.navigate_to(PORTFOLIO)))
        dlg.open()

    return SimpleNamespace(show=show, dialog=dlg)


def close_ticket(ticket_id) -> None:
    """Close this browser tab's order ticket window if it sent ``ticket_id``, so
    the exits window is never stacked on it and one Esc clears the screen. The
    ticket leaves its own closer on the client; none open means nothing to do."""
    close = getattr(ui.context.client, "_ns_close_ticket", None)
    if close is not None:
        close(ticket_id)


def show_fill(dialog, fill) -> None:
    """Paint ``dialog`` (:func:`exits_dialog`) with one fill's exits."""
    lines = [fill_line(fill), NO_EXITS_TEXT]
    if fill.get("fill_source") == "limit":
        lines.append(LIMIT_SOURCE_TEXT)
    dialog.show("Order filled", lines, tos_exits.for_fill(fill), portfolio_link=True)


def render() -> None:
    """Mount the banner; it repaints when the fills view moves, and pops the
    exits dialog once for each fill it has not popped."""
    box = ui.row().classes("w-full")
    dialog = exits_dialog()

    def _open(newest, shown):
        show_fill(dialog, newest)
        dismiss_all(shown)
        _paint()

    @guard
    def _paint():
        shown = fills_to_show(bus_client.read(VIEW), _dt.datetime.now(_dt.timezone.utc),
                              mode=live_orders_config.mode(),
                              cfg=live_orders_config.fills(), dismissed=_DISMISSED)
        box.clear()
        if not shown:
            box.set_visibility(False)
            return
        newest = shown[0]
        box.set_visibility(True)
        with box, ui.row().classes(f"{_t.CARD} w-full items-center gap-3 flex-wrap"):
            ui.icon("task_alt").classes(_t.TXT_POS)
            more = f" (and {len(shown) - 1} more today)" if len(shown) > 1 else ""
            ui.label(f"Order filled: {fill_line(newest)}{more}").classes(
                f"text-sm font-semibold {_t.LABEL}")
            ui.space()
            kit.button("Exit orders", kind="primary", icon="content_copy",
                       on_click=lambda: _open(newest, shown))
            kit.button("Dismiss", kind="secondary", icon="close",
                       on_click=lambda: (dismiss_all(shown), _paint()))
        if should_pop(shown):
            close_ticket(newest["ticket_id"])
            show_fill(dialog, newest)

    _paint()
    watch_view(VIEW, _paint, interval=3.0)
    ui.timer(60.0, _paint)            # drops a fill that has aged out
