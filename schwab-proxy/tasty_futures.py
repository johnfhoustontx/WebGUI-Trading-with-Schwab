"""The front-month futures contract, read off tastytrade's own instruments list.

Pure: no I/O, no clock (the caller passes ``today``). The month comes from
``shared.futures.front_month`` (the roll rule); the symbol, streamer symbol and
multiplier come only from the instruments payload, never from a table here.
"""
import math
from dataclasses import dataclass

from shared import futures
from shared.numeric import positive_finite
from shared.quotes import mid


@dataclass(frozen=True)
class Front:
    symbol: str        # "/ES"
    code: str          # tastytrade's "/ESH7"
    streamer: str      # "/ESH27:XCME"
    multiplier: float  # 50.0


def _multiplier(item):
    try:
        m = float(item.get("notional-multiplier"))
    except (TypeError, ValueError):
        return None
    return m if math.isfinite(m) and m > 0 else None


def front(symbol, instruments_payload, today, roll_days=None):
    """The instrument the roll rule picks on ``today``, or None when it is
    absent or has no usable multiplier or streamer symbol. ``roll_days`` is
    passed to ``futures.front_month`` (None: its config default)."""
    items = ((instruments_payload or {}).get("data") or {}).get("items") or []
    want = futures.front_month(symbol, today, roll_days=roll_days).expiry.isoformat()
    for item in items:
        if not isinstance(item, dict) or item.get("expiration-date") != want:
            continue
        root = item.get("root-symbol") or ("/" + str(item.get("product-code") or ""))
        if root != symbol:
            continue
        mult = _multiplier(item)
        code, streamer = item.get("symbol"), item.get("streamer-symbol")
        if mult is None or not code or not streamer:
            return None
        return Front(symbol, str(code), str(streamer), mult)
    return None


def live_price(row):
    """A future's price from its book row: the Trade price, else the Quote's
    mid. None when neither is usable."""
    if not row:
        return None
    px = positive_finite((row.get("Trade") or {}).get("price"))
    if px is not None:
        return px
    q = row.get("Quote") or {}
    return mid(q.get("bidPrice"), q.get("askPrice"))
