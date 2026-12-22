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


def live_price(row, max_lag_sec=None):
    """A future's price from its book row: the Trade price, else the Quote's
    mid. None when neither is usable.

    With ``max_lag_sec``, a Trade that arrived more than that long before the
    newest Quote is passed over for the mid: the Trade stream can stop while
    the quotes go on (2026-12-21: /ES read 37 points high for 20 hours)."""
    if not row:
        return None
    px = positive_finite((row.get("Trade") or {}).get("price"))
    q = row.get("Quote") or {}
    quoted = mid(q.get("bidPrice"), q.get("askPrice"))
    if px is None:
        return quoted
    if max_lag_sec is not None and quoted is not None:
        at = row.get("at") or {}
        traded_at, quoted_at = at.get("Trade"), at.get("Quote")
        if (traded_at is not None and quoted_at is not None
                and quoted_at - traded_at > max_lag_sec):
            return quoted
    return px
