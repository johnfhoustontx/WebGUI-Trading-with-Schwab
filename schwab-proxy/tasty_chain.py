"""Build a Schwab-shaped option chain from tastytrade's nested chain + DXLink book.

Pure functions: no I/O, no clock (the caller passes ``today``), no logging.
Every option consumer reads Schwab's chain shape; this makes the stream's
answer indistinguishable from it. ``interestRate`` is deliberately omitted
(its one reader uses ``.get``).
"""
import math
from dataclasses import dataclass
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from shared import quotes

_CT = ZoneInfo("America/Chicago")

CONTRACT_FIELDS = (
    "putCall", "symbol", "description", "bid", "ask", "last", "mark",
    "bidSize", "askSize", "totalVolume", "openInterest", "volatility",
    "delta", "gamma", "theta", "vega", "rho", "timeValue",
    "theoreticalOptionValue", "strikePrice", "expirationDate",
    "daysToExpiration", "expirationType", "multiplier", "inTheMoney",
    "closePrice", "netChange",
)

_EXP_TYPES = {"Weekly": "W", "Regular": "S", "Quarterly": "Q"}
_NEEDED_GREEKS = ("delta", "gamma", "theta", "vega", "volatility")


@dataclass(frozen=True)
class Contract:
    occ_symbol: str
    streamer_symbol: str
    put_call: str
    strike: float
    expiration: date
    expiration_type: str
    settlement_type: str
    underlying: str | None = None


def parse_nested(payload, roots=None, underlying=None):
    """tastytrade nested chain -> [Contract], across every root in the payload,
    or only the roots named in ``roots`` (a set of root symbols) when given.
    ``underlying`` keeps only the contracts on that underlying, read off the
    expiration and falling back to its chain."""
    data = (payload or {}).get("data") or {}
    items = data.get("items") or data.get("option-chains") or []
    out = []
    for root in items:
        if roots is not None and root.get("root-symbol") not in roots:
            continue
        for exp in root.get("expirations") or []:
            under = exp.get("underlying-symbol") or root.get("underlying-symbol")
            if underlying is not None and under != underlying:
                continue
            try:
                expiration = date.fromisoformat(exp["expiration-date"])
            except (KeyError, ValueError, TypeError):
                continue
            etype = str(exp.get("expiration-type") or "")
            stype = str(exp.get("settlement-type") or "")
            for s in exp.get("strikes") or []:
                try:
                    strike = float(s["strike-price"])
                except (KeyError, ValueError, TypeError):
                    continue
                for side, key in (("CALL", "call"), ("PUT", "put")):
                    occ, stream = s.get(key), s.get(key + "-streamer-symbol")
                    if occ and stream:
                        out.append(Contract(occ, stream, side, strike, expiration,
                                            etype, stype, under))
    return out


def _num(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v) if math.isfinite(v) else None


def _int(v):
    n = _num(v)
    return int(n) if n is not None else 0


def _exp_type(raw):
    if raw in _EXP_TYPES:
        return _EXP_TYPES[raw]
    return raw[:1].upper() if raw else "S"


def _expiration_date(expiration, settle_time):
    """Schwab's ``expirationDate`` text. Equity options: a fixed 21:00 UTC.
    A future's option (``settle_time`` given): that Central time on the expiry
    date, as UTC, so the offset follows daylight saving."""
    if settle_time is None:
        return expiration.isoformat() + "T21:00:00.000+00:00"
    at = datetime.combine(expiration, settle_time, tzinfo=_CT)
    return at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000+00:00")


def _contract_row(c, row, underlying, today, multiplier=100.0,
                  settle_time=None):
    if not row:
        return None
    g = row.get("Greeks")
    if not g or any(_num(g.get(k)) is None for k in _NEEDED_GREEKS):
        return None
    q = row.get("Quote") or {}
    t = row.get("Trade") or {}
    s = row.get("Summary") or {}
    bid, ask = _num(q.get("bidPrice")), _num(q.get("askPrice"))
    last = _num(t.get("price"))
    theo = _num(g.get("price"))
    mark = quotes.mid(bid, ask)
    if mark is None:
        mark = theo if theo is not None else (last if last is not None else 0.0)
    close = _num(s.get("prevDayClosePrice")) or 0.0
    last_v = last if last is not None else 0.0
    net = last_v - close if last_v > 0 and close > 0 else 0.0
    intrinsic = (max(underlying - c.strike, 0.0) if c.put_call == "CALL"
                 else max(c.strike - underlying, 0.0))
    dte = (c.expiration - today).days
    return {
        "putCall": c.put_call,
        "symbol": c.occ_symbol,
        "description": "%s %s %.2f %s" % (
            c.occ_symbol.split()[0], c.expiration.strftime("%m/%d/%Y"),
            c.strike, c.put_call[0]),
        "bid": bid if bid is not None else 0.0,
        "ask": ask if ask is not None else 0.0,
        "last": last_v,
        "mark": mark,
        "bidSize": _int(q.get("bidSize")),
        "askSize": _int(q.get("askSize")),
        "totalVolume": _int(t.get("dayVolume")),
        "openInterest": _int(s.get("openInterest")),
        "volatility": float(g["volatility"]) * 100.0,
        "delta": float(g["delta"]),
        "gamma": float(g["gamma"]),
        "theta": float(g["theta"]),
        "vega": float(g["vega"]),
        "rho": _num(g.get("rho")) or 0.0,
        "timeValue": max(mark - intrinsic, 0.0),
        "theoreticalOptionValue": theo if theo is not None else mark,
        "strikePrice": c.strike,
        "expirationDate": _expiration_date(c.expiration, settle_time),
        "daysToExpiration": dte,
        "expirationType": _exp_type(c.expiration_type),
        "multiplier": multiplier,
        "inTheMoney": (c.strike < underlying if c.put_call == "CALL"
                       else c.strike > underlying),
        "closePrice": close,
        "netChange": net,
    }


def _bound(params, key):
    try:
        return date.fromisoformat(str(params[key])[:10])
    except (KeyError, ValueError, TypeError):
        return None


def build_chain(symbol, params, contracts, book, *, underlying_streamer, today,
                multiplier=100.0, settle_time=None, settled_on=None,
                price=None):
    """``price`` is the underlying's, when the caller has judged it (a future);
    else the last trade, then the quote's mid."""
    params = params or {}
    urow = book.get(underlying_streamer) or {}
    uq, ut = urow.get("Quote") or {}, urow.get("Trade") or {}
    ubid, uask = _num(uq.get("bidPrice")), _num(uq.get("askPrice"))
    if price is None:
        price = _num(ut.get("price"))
    if price is None:
        price = quotes.mid(ubid, uask)
    if price is None:
        return None
    ctype = str(params.get("contractType") or "ALL").upper()
    lo, hi = _bound(params, "fromDate"), _bound(params, "toDate")
    us = urow.get("Summary") or {}
    maps = {"CALL": {}, "PUT": {}}
    n = 0
    for c in sorted(contracts, key=lambda c: (c.expiration, c.strike)):
        if ctype in ("CALL", "PUT") and c.put_call != ctype:
            continue
        if settled_on is not None and c.expiration <= settled_on:
            continue
        if (lo and c.expiration < lo) or (hi and c.expiration > hi):
            continue
        row = _contract_row(c, book.get(c.streamer_symbol), price, today,
                            multiplier, settle_time)
        if row is None:
            continue
        key = "%s:%d" % (c.expiration.isoformat(), (c.expiration - today).days)
        maps[c.put_call].setdefault(key, {}).setdefault(
            str(float(c.strike)), []).append(row)
        n += 1
    mark = quotes.mid(ubid, uask)
    under = {
        "symbol": symbol,
        "last": price,
        "mark": mark if mark is not None else price,
        "bid": ubid if ubid is not None else 0.0,
        "ask": uask if uask is not None else 0.0,
        "totalVolume": _int(ut.get("dayVolume")),
    }
    close = _num(us.get("prevDayClosePrice"))
    if close:
        # No Summary yet: the key is left out, never a made-up 0.0.
        under["close"] = close
    return {
        "symbol": symbol,
        "status": "SUCCESS",
        "underlyingPrice": price,
        "underlying": under,
        "numberOfContracts": n,
        "callExpDateMap": maps["CALL"],
        "putExpDateMap": maps["PUT"],
        "feed": "tastytrade",
    }
