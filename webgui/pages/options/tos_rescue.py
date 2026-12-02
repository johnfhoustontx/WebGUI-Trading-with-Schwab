"""ThinkorSwim order text for one rescue option on a REAL position, for the
Copy buttons in the Portfolio page's Rescue dialog.

A rescue option is either one order (close, close part, an action on a single
option) or two (a roll, a narrow, a convert: take contracts off, put others
on). Each order is ONE line at a limit, a DAY order with no attached exits:

    BUY +2 VERTICAL NVDA 100 18 DEC 26 170/165 PUT @2.35 LMT [TO CLOSE/TO CLOSE]
    SELL -2 VERTICAL NVDA 100 (Weeklys) 24 DEC 26 165/160 PUT @1.10 LMT [TO OPEN/TO OPEN]

The spread is named by ``tos_order.structure``, the namer behind the opening
orders pasted on 2026-10-28, so a rescue order lists its strikes exactly as
those do. The number after BUY / SELL is the trade's own contracts.

**Two orders for a roll, not one net order.** Both lines above have the shape
of a line already pasted (the bracket's closing line without its trigger, and
the opening line). One net order mixing ``TO CLOSE`` and ``TO OPEN`` has never
been pasted, so it is not written here.

**What is a closing leg.** A leg of the option that takes off contracts the
position holds (same right, strike and expiration, the opposite side) closes;
every other leg opens. A plain close carries no legs of its own
(``options_svc/rescue.build_close``): its order is the held position
reversed, at the card's own cash figure.

A leg with no usable price (the engine writes 0.00 for one) leaves the option
with no text at all: half a roll is not an order.

PURE. Tier 1: no engine import.
"""
import math

from ..fmt import num
from . import tos_order

PASTE_TEXT = "Paste it with Order Entry Tools > Paste order from clipboard."

#: strategy -> ((right, strike key, +1 long / -1 short), ...) of the HELD
#: position. The codes are the rescue spec's (``portfolio_svc/rescue_spec.py``).
_HELD = {
    "PCS": (("PUT", "short_strike", -1), ("PUT", "long_strike", +1)),
    "CCS": (("CALL", "short_strike", -1), ("CALL", "long_strike", +1)),
    "IC": (("PUT", "short_strike", -1), ("PUT", "long_strike", +1),
           ("CALL", "call_short", -1), ("CALL", "call_long", +1)),
    "VERT_CALL_DEBIT": (("CALL", "long_strike", +1), ("CALL", "short_strike", -1)),
    "VERT_PUT_DEBIT": (("PUT", "long_strike", +1), ("PUT", "short_strike", -1)),
    "LONG_CALL": (("CALL", "short_strike", +1),),
    "LONG_PUT": (("PUT", "short_strike", +1),),
    "NAKED_CALL": (("CALL", "short_strike", -1),),
    "NAKED_PUT": (("PUT", "short_strike", -1),),
}
# ``build_partial_close`` closes half the contracts, rounded down, and names
# no count on the candidate; this is that rule.
_PARTIAL_DIVISOR = 2


def _contracts(value):
    n = num(value)
    if n is None or n < 1 or n != int(n):
        return None
    return int(n)


def held_legs(spec):
    """The held position as ``[{right, qty (signed), strike, expiry}]``, or
    None when the spec cannot be read."""
    s = spec if isinstance(spec, dict) else {}
    layout = _HELD.get(str(s.get("strategy") or "").upper())
    qty = _contracts(s.get("quantity"))
    expiry = str(s.get("expiration") or "")[:10]
    if qty is None or not expiry:
        return None
    out = []
    if s.get("legs"):               # a butterfly: per-contract legs on the spec
        for leg in s["legs"]:
            leg = leg if isinstance(leg, dict) else {}
            right, side = str(leg.get("right") or "").upper(), str(leg.get("side") or "").lower()
            strike, n = num(leg.get("strike")), _contracts(leg.get("qty"))
            if right not in ("CALL", "PUT") or side not in ("long", "short") \
                    or strike is None or strike <= 0 or n is None:
                return None
            out.append({"right": right, "qty": (n if side == "long" else -n) * qty,
                        "strike": strike, "expiry": expiry})
        return out or None
    if layout is None:
        return None
    for right, key, sign in layout:
        strike = num(s.get(key))
        if strike is None or strike <= 0:
            return None
        out.append({"right": right, "qty": sign * qty, "strike": strike,
                    "expiry": expiry})
    return out


def _traded(candidate, fallback_expiry):
    """The option's own legs, signed as TRADED (a buy is +), each with its
    price; None when any leg is unreadable or has no usable price."""
    out = []
    for leg in candidate.get("est_fill_legs") or []:
        if not isinstance(leg, dict):
            return None
        side = str(leg.get("side") or "").upper()
        right = str(leg.get("right") or "").upper()
        qty, strike, price = _contracts(leg.get("qty")), num(leg.get("strike")), \
            num(leg.get("price"))
        if side not in ("BUY", "SELL") or right not in ("CALL", "PUT") \
                or qty is None or strike is None or strike <= 0 \
                or price is None or price <= 0:
            return None
        out.append({"right": right, "qty": qty if side == "BUY" else -qty,
                    "strike": strike, "price": price,
                    "expiry": str(leg.get("expiry") or fallback_expiry)[:10]})
    return out


def _split(legs, held):
    """``(closing, opening)``. A leg closes only while the position still holds
    that contract on the other side, so a roll one width over - which sells
    the 420 put it holds AND sells a new 420 put - closes one and opens the
    other (before 2026-12-01 both read as closing, and the text was wrong)."""
    left = {}
    for h in held:
        key = (h["right"], h["strike"], h["expiry"])
        left[key] = left.get(key, 0) + h["qty"]
    closing, opening = [], []
    for leg in legs:
        key = (leg["right"], leg["strike"], leg["expiry"])
        have = left.get(key, 0)
        if have * leg["qty"] < 0 and abs(leg["qty"]) <= abs(have):
            left[key] = have + leg["qty"]
            closing.append(leg)
        else:
            opening.append(leg)
    return closing, opening


def _line(symbol, legs, effect, limit=None):
    """One order line for ``legs`` (signed as traded), or None. ``limit`` is
    the per-unit price when the legs carry none of their own."""
    lots = math.gcd(*(abs(l["qty"]) for l in legs))
    net = sum(l["qty"] * l.get("price", 0.0) for l in legs)   # > 0: it pays
    signal = {"symbol": symbol,
              "legs": [{"side": "long" if l["qty"] > 0 else "short",
                        "qty": abs(l["qty"]), "kind": l["right"].lower(),
                        "strike": l["strike"], "expiration": l["expiry"]}
                       for l in legs],
              # tos_order's sign convention: a debit is a NEGATIVE net cost.
              "net_cost": -net if net else -1.0}
    st = tos_order.structure(signal)
    if st is None or st["shares"]:
        return None
    if limit is None:
        limit = abs(net) / st["lots"]
    if not limit > 0:
        return None
    side = f"BUY +{st['lots']}" if st["side"] > 0 else f"SELL -{st['lots']}"
    effects = "/".join([effect] * st["legs"])
    return {"text": f"{side} {st['body']} @{limit:.2f} LMT [{effects}]",
            "name": st["name"], "limit": limit, "lots": lots}


def _entry(label, line, verb):
    return {"label": label, "text": line["text"],
            "summary": (f"Copies the ThinkorSwim order to {verb} this "
                        f"{line['name']} at {line['limit']:.2f}, for the day, "
                        f"with no attached exits. {PASTE_TEXT}")}


def orders(spec, candidate):
    """``[{"label", "text", "summary"}]`` for one rescue candidate against the
    held position ``spec``: empty when the option is not an order or cannot be
    priced, one entry for a single order, two (close, then open) for a roll."""
    cand = candidate if isinstance(candidate, dict) else {}
    held = held_legs(spec)
    if not held:
        return []
    symbol = spec.get("symbol")
    legs = _traded(cand, held[0]["expiry"])
    if legs is None:
        return []
    if not legs:
        action = cand.get("action")
        if action not in ("close", "partial_close"):
            return []
        total = _contracts(spec.get("quantity"))
        qty = total // _PARTIAL_DIVISOR if action == "partial_close" else total
        gross = num(cand.get("gross_cash"))
        if gross is None or qty < 1:
            return []
        # Each leg in its own ratio (a butterfly's body is two a contract).
        reversed_ = [dict(h, qty=-(h["qty"] // total) * qty) for h in held]
        line = _line(symbol, reversed_, "TO CLOSE", limit=abs(gross) / (100 * qty))
        return [_entry("Copy order", line, "close")] if line else []
    closing, opening = _split(legs, held)
    close_line = _line(symbol, closing, "TO CLOSE") if closing else None
    open_line = _line(symbol, opening, "TO OPEN") if opening else None
    if (closing and close_line is None) or (opening and open_line is None):
        return []                       # half a roll is not an order
    if close_line and open_line:
        return [_entry("Copy close", close_line, "close"),
                _entry("Copy open", open_line, "open")]
    if close_line:
        return [_entry("Copy order", close_line, "close")]
    return [_entry("Copy order", open_line, "open")]
