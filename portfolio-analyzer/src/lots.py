"""A contract's open lots, rebuilt from its own fills.

Schwab reports one position per contract with ONE average price, so when a
contract is shared by two spreads (the short SOFI 13.50 put of 2026-12-02:
22 sold on 12-01 with the 14.50 put, 20 sold on 12-02 with the 14.00 put) the
page had no way to tell which contracts belong to which spread, and split the
leg by contract count: the spread opened that morning showed the leg's blended
price and a share of the older contracts' day.

The lots are rebuilt from the account's fills, first in, first out, oldest
first (by trade date, then by Schwab's activity id within a day). They are only
used when they add up to EXACTLY the position Schwab reports: a window that
starts after the position was opened, or a fill that cannot be read, gives no
lots, and the split stays by contract count (``grouping._part``).

Pure: no network. ``services/portfolio_svc/compute.py`` fetches the fills.
"""
from __future__ import annotations

from shared.numeric import parsed_finite

_SIGN = {"BUY": 1.0, "SELL": -1.0}
_EPS = 1e-9


def _order(fill):
    tid = str(fill.get("trade_id") or "")
    return (str(fill.get("trade_date") or ""), (0, int(tid)) if tid.isdigit() else (1, tid))


def open_lots(fills, quantity, today=None) -> list | None:
    """The open lots of ONE contract in ONE account, oldest first:
    ``[{"qty", "price", "date", "today"}]`` with ``qty`` signed (short
    negative), ``price`` the fill's per share and ``today`` whether ``date``
    is ``today``. ``None`` when the fills do not rebuild ``quantity``
    exactly, or one cannot be read."""
    want = parsed_finite(quantity)
    if want is None or abs(want) < _EPS:
        return None
    lots: list = []
    for fill in sorted(fills or [], key=_order):
        sign = _SIGN.get(fill.get("instruction"))
        size, price = parsed_finite(fill.get("quantity")), parsed_finite(fill.get("price"))
        if sign is None or size is None or price is None:
            return None
        left = sign * abs(size)
        # close the oldest lots on the other side first
        while abs(left) > _EPS and lots and (lots[0]["qty"] > 0) != (left > 0):
            used = min(abs(left), abs(lots[0]["qty"]))
            lots[0]["qty"] += used if lots[0]["qty"] < 0 else -used
            left += used if left < 0 else -used
            if abs(lots[0]["qty"]) < _EPS:
                lots.pop(0)
        if abs(left) > _EPS:
            date = str(fill.get("trade_date") or "")
            lots.append({"qty": left, "price": price, "date": date,
                         "today": bool(today) and date == today})
    if abs(sum(lot["qty"] for lot in lots) - want) > _EPS:
        return None
    return lots
