"""An option leg's day P/L, worked out from its own parts.

⚠ Schwab's ``currentDayProfitLoss`` cannot be trusted on an option leg whose
quantity moved through zero or changed on recent days. On 2026-12-02 it gave
the short SOFI 13.50 put (22 held overnight, 20 more sold that morning) a day
P/L of +$1,671, when the leg had moved about +$180; the Portfolio page's Day
P/L (and the Change % column, since dropped) for both spreads that share the leg were built on it (one
read +153% on a day it fell). The two long legs beside it were right.

So an option leg's day P/L is rebuilt from three things Schwab does report
reliably: the position's market value now, yesterday's close of the contract
(its quote's ``closePrice``), and the day's own fills::

    held overnight  = quantity now - today's signed fills
    day P/L         = market value now
                      - held overnight x yesterday's close x 100
                      - today's net cost (buys positive, sells negative)

which is (mark - close) on what was held overnight plus (mark - fill) on what
was traded today. A leg partly closed today includes what the closed part made
today. When any part is missing (no close for a leg held overnight, a fill that
cannot be read, or the fills could not be fetched at all) Schwab's own figure
stands: a figure is never guessed.

Pure: no network. The service fetches the fills and closes
(``services/portfolio_svc/compute.py``).
"""
from __future__ import annotations

from shared.numeric import parsed_finite

from src.grouping import OPTION_MULTIPLIER

_SIGN = {"BUY": 1.0, "SELL": -1.0}


def leg_day_pl(quantity, market_value, close, fills) -> float | None:
    """The day P/L of one option leg; ``None`` when it cannot be worked out.

    ``quantity`` is signed (short negative), ``market_value`` Schwab's (signed,
    at the mark), ``close`` yesterday's close per share, ``fills`` today's
    fills of THIS contract in THIS account (the proxy's trade rows:
    ``quantity``, ``price`` per share, ``instruction`` BUY / SELL)."""
    qty, value = parsed_finite(quantity), parsed_finite(market_value)
    if qty is None or value is None:
        return None
    traded = cost = 0.0
    for fill in fills or []:
        sign = _SIGN.get(fill.get("instruction"))
        size, price = parsed_finite(fill.get("quantity")), parsed_finite(fill.get("price"))
        if sign is None or size is None or price is None:
            return None
        traded += sign * abs(size)
        cost += sign * abs(size) * price * OPTION_MULTIPLIER
    held = qty - traded
    if abs(held) < 1e-9:
        return value - cost
    close = parsed_finite(close)
    if close is None or close < 0:
        return None
    return value - held * close * OPTION_MULTIPLIER - cost


def correct_option_day_pl(positions, fills, closes, day) -> list:
    """``positions`` (one account's) with each OPTION leg's ``day_pl``
    rebuilt by :func:`leg_day_pl`.

    ``fills`` is the account's trade rows (only those dated ``day``, an ISO
    date, are today's), or ``None`` when they could not be fetched: then
    every figure is Schwab's. ``closes`` is ``{symbol: yesterday's close}``.
    A leg that cannot be worked out, and every non-option row, is passed
    through as the same object; a corrected leg is a copy."""
    if fills is None:
        return list(positions or [])
    today: dict = {}
    for fill in fills:
        if fill.get("trade_date") == day and fill.get("asset_type") == "OPTION":
            today.setdefault(fill.get("symbol"), []).append(fill)
    out = []
    for pos in positions or []:
        if pos.get("asset_type") != "OPTION":
            out.append(pos)
            continue
        symbol = pos.get("symbol")
        value = leg_day_pl(pos.get("quantity"), pos.get("market_value"),
                           (closes or {}).get(symbol), today.get(symbol, []))
        out.append(pos if value is None else {**pos, "day_pl": value})
    return out
