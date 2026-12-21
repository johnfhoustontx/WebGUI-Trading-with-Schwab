"""ThinkorSwim text for the EXITS of a trade already open: a take-profit limit
and a stop, priced off the price it opened at (2026-12-19).

A live ticket sends its opening order alone (``config/live_orders.toml
attach_exits = false``). Once it fills, the operator enters the exits by hand,
from the two lines written here. The dialog offers three Copy buttons
(2026-12-21, the operator's order): the stop, the take-profit (the limit), and
**both**, the two lines one under the other in a single copy:

    SELL -2 VERTICAL SPY 100 (Weeklys) 30 DEC 26 600/605 CALL @2.46 LMT GTC [TO CLOSE/TO CLOSE]
    SELL -2 VERTICAL SPY 100 (Weeklys) 30 DEC 26 600/605 CALL STP 0.62 MARK GTC [TO CLOSE/TO CLOSE]

The rules are the copy button's own (``config/tos_order.toml``): the target
is ``target_pct`` from the FILL, as ThinkorSwim's ``TRG+100.00%`` prices it;
the stop follows ``stop_type``: ``fixed`` (shipped) writes a stop at
``stop_pct`` from the fill, a price that never moves; ``trailing`` writes the
trailing stop ``trail_pct`` off the CURRENT mark, which is not the fill once
the mark has moved. Both prices are put on the option's price step
(``live_order.exit_prices``, the ticket's own arithmetic).

**What was pasted, and what was not.** Each line is the bracket's closing line
(paste-verified 2026-10-28 and 2026-11-12) with its trigger (``TRG BY #1 OCO``)
taken off and a fixed price in place of a percentage of the trigger. The
``@2.46 LMT`` limit is the shape of the opening line. ``STP 0.62 MARK`` (the
fixed stop at a price) has NOT been pasted yet. The two lines are not linked:
in ThinkorSwim, make them one-cancels-the-other, or cancel the other when one
fills, or a stop left working after a target fills could open a new position.

Legs are the live-order shape (``shared.live_order``): ``{"kind", "side",
"strike", "qty", "expiration"}``, ``qty`` per unit. PURE except :func:`settings`.
"""
from shared import live_order, live_orders_config

from . import tos_order

PASTE_TEXT = "Paste it with Order Entry Tools > Paste order from clipboard."
#: The two exits a trade can lack.
KINDS = ("limit", "stop")
#: The dialog's buttons, in the order it lists them: the stop, the
#: take-profit, then both in one copy (only when both are written).
ORDER = ("stop", "limit", "both")
LINK_NOTE = ("The two orders are not linked. In ThinkorSwim make them one-cancels-"
             "the-other, or cancel the other one when one fills.")


def settings():
    """``tos_order.settings()``: the copy button's percentages and stop type."""
    return tos_order.settings()


def _side_text(side, q):
    return f"BUY +{q}" if side > 0 else f"SELL -{q}"


def exit_orders(symbol, legs, price, contracts, debit=None, missing=KINDS,
                cfg=None, ticks=None):
    """``[{"kind", "label", "text", "summary", "price"}]`` for the exits of an
    open trade: ``kind`` ``stop`` and ``limit`` (the take-profit), those named
    in ``missing``, then ``both`` (the two lines in one copy, ``price`` None)
    when both are written; in :data:`ORDER`. ``price`` is what the trade opened at, per
    unit and positive; ``contracts`` how many units it holds. ``debit`` is
    needed only for a mixed custom position whose legs cannot say. Empty when
    the trade cannot be written (no legs, a share leg, no price)."""
    if not isinstance(legs, list) or not legs or not isinstance(contracts, int) \
            or contracts < 1:
        return []
    try:
        price = float(price)
    except (TypeError, ValueError):
        return []
    if not price > 0:
        return []
    signal = {"symbol": symbol, "legs": legs,
              # tos_order's sign: a debit is a NEGATIVE net cost. Read only
              # for a CUSTOM position that both buys and sells.
              "net_cost": -price if debit or debit is None else price}
    st = tos_order.structure(signal)
    if st is None or st["shares"]:
        return []
    cfg = cfg or settings()
    ticks = ticks or live_orders_config.ticks()
    is_debit = st["side"] > 0
    pcts = cfg["debit"] if is_debit else cfg["credit"]
    try:
        target, fixed_stop = live_order.exit_prices(
            price, is_debit, pcts, str(symbol or ""), ticks)
    except (ValueError, KeyError):
        return []
    q = contracts * st["lots"]
    close = _side_text(-st["side"], q)
    effects = "/".join(["TO CLOSE"] * st["legs"])
    tif = "" if cfg["exit_tif"] == "DAY" else f" {cfg['exit_tif']}"
    lasts = "good till cancelled" if tif else "for the day"
    word = "debit" if is_debit else "credit"
    opened = f"opened for a {price:.2f} {word}"
    out = []
    if "limit" in missing:
        out.append({
            "kind": "limit", "price": target,
            "label": f"Copy limit, profit ({target:.2f})",
            "text": f"{close} {st['body']} @{target:.2f} LMT{tif} [{effects}]",
            "summary": (f"Copies the take-profit for this {st['name']}, {opened}: "
                        f"a limit at {target:.2f}, {pcts['target_pct']:.2f}% "
                        f"{'above' if is_debit else 'below'} it, {lasts}. {PASTE_TEXT}")})
    if "stop" in missing:
        if cfg.get("stop_type", "fixed") == "trailing":
            trail = pcts["trail_pct"]
            sign = "-" if is_debit else "+"
            start = price * (1 - trail / 100) if is_debit else price * (1 + trail / 100)
            out.append({
                "kind": "stop", "price": round(start, 2),
                "label": f"Copy trailing stop ({trail:.0f}%)",
                "text": (f"{close} {st['body']} "
                         f"{tos_order._TRAIL_STOP.format(sign=sign, pct=trail)}{tif} [{effects}]"),
                "summary": (f"Copies a trailing stop for this {st['name']}, {opened}: "
                            f"{trail:.2f}% {'below the highest' if is_debit else 'above the lowest'} "
                            f"mark, about {start:.2f} at the fill, {lasts}. {PASTE_TEXT}")})
        else:
            out.append({
                "kind": "stop", "price": fixed_stop,
                "label": f"Copy stop ({fixed_stop:.2f})",
                "text": f"{close} {st['body']} STP {fixed_stop:.2f} MARK{tif} [{effects}]",
                "summary": (f"Copies the stop for this {st['name']}, {opened}: "
                            f"at {fixed_stop:.2f} on the mark, {pcts['stop_pct']:.2f}% "
                            f"{'below' if is_debit else 'above'} it, {lasts}. {PASTE_TEXT}")})
    by_kind = {o["kind"]: o for o in out}
    if "limit" in by_kind and "stop" in by_kind:
        stop, limit = by_kind["stop"], by_kind["limit"]
        by_kind["both"] = {
            "kind": "both", "price": None,
            "label": f"Copy both ({stop['price']:.2f} stop, {limit['price']:.2f} limit)",
            "text": f"{stop['text']}\n{limit['text']}",
            "summary": (f"Copies the stop and the take-profit for this {st['name']}, "
                        f"one line each, in one copy. {PASTE_TEXT}")}
    return [by_kind[k] for k in ORDER if k in by_kind]


def _leg_key(legs):
    return tuple(sorted(
        (str(l.get("kind", "")).lower(), str(l.get("side", "")).lower(),
         round(float(l.get("strike") or 0), 3), int(l.get("qty") or 0),
         str(l.get("expiration") or "")[:10])
        for l in legs if isinstance(l, dict)))


def _root(symbol):
    return str(symbol or "").strip().lstrip("$").upper()


def fill_for(spec, fills):
    """The newest of the day's live fills (``live_order.FILLS_KEY``'s
    ``fills``) whose symbol and legs are the row's ``exits_spec``'s, or None.
    A row's own price is Schwab's average cost, which carries the fees; a fill
    the app watched is the price itself. PURE."""
    s = spec if isinstance(spec, dict) else {}
    want = (_root(s.get("symbol")), _leg_key(s.get("legs") or []))
    for f in fills if isinstance(fills, list) else ():
        if not isinstance(f, dict) or not isinstance(f.get("legs"), list) \
                or not f.get("fill_price"):
            continue
        if (_root(f.get("symbol")), _leg_key(f["legs"])) == want:
            return f
    return None


def for_row(spec, fills=None, cfg=None, ticks=None):
    """``(orders, price, source)`` for a Portfolio row's ``exits_spec``: the
    missing exits priced off the matching live fill when there is one
    (``source`` ``"fill"``), else off the row's own opening price
    (``"position"``, Schwab's average cost)."""
    s = spec if isinstance(spec, dict) else {}
    hit = fill_for(s, fills)
    price, source = (hit["fill_price"], "fill") if hit else (s.get("price"), "position")
    orders = exit_orders(s.get("symbol"), s.get("legs"), price, s.get("contracts"),
                         debit=s.get("debit"), missing=s.get("missing") or KINDS,
                         cfg=cfg, ticks=ticks)
    return orders, price, source


def for_fill(fill, cfg=None, ticks=None):
    """Both exits for one of the day's live fills, priced off its fill."""
    f = fill if isinstance(fill, dict) else {}
    return exit_orders(f.get("symbol"), f.get("legs"), f.get("fill_price"),
                       f.get("contracts"), debit=f.get("debit"), cfg=cfg, ticks=ticks)
