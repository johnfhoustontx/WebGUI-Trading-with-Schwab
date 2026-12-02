"""What the WHOLE trade can still make or lose after one rescue choice, and
how likely it is to end at a profit: the numbers a decision in a bad position
needs, on every rescue card.

For a choice, the trade's final result at expiry is

    opening cash  +  the choice's net cash (after its commission)
                  +  what the position that REMAINS is worth at expiry

where the remaining position is the held legs with the choice's own legs
(``est_fill_legs``) netted in. That result is a piecewise-linear function of
the underlying's price at expiry, so:

* **worst** and **best** are its lowest and highest values (a side that keeps
  falling or rising with the price is ``loss_unlimited`` / ``gain_unlimited``);
* **chance_profit** is the probability it ends above zero, and
  **chance_beats_close** the probability it ends better than closing now, under
  a lognormal price at the at-the-money implied volatility of the remaining
  position's expiry (the Strategy Finder's convention: over the time left, at
  the one pricing rate);
* **expected** is the probability-weighted average of the result under that
  same price: one number that weighs a narrow zone paying a lot against a wide
  zone paying a little. Every strike is priced at the one volatility;
* ``zone`` is the price ranges that end at a profit (``[[low, high]]``, a high
  of None having no top) and ``expected_move`` the one-sigma move to expiry;
* a choice that leaves no position has one result, ``locked`` (also its
  ``expected``).

It is the whole trade, not the remaining position: a roll that takes a loss
now and sells a new spread shows that loss inside both numbers. A later
closing commission is not in it.

``None`` means "not worked out", never zero: a choice whose trade is not in
its legs (a futures hedge, an assignment), a remaining position on more than
one expiry, a structure holding shares, or no price or volatility to work a
chance from (the dollars are still given then).

PURE: every market input is an argument. Imports nothing from ``compute``.
"""
from __future__ import annotations

import math

from shared.expected_move import one_sigma
from shared.numeric import parsed_finite as _num

MULT = 100

# strategy -> ((right, strike key, +1 long / -1 short), ...) per contract.
_LAYOUT = {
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
# A choice with no legs of its own whose effect is known all the same.
_CLOSES_ALL = ("close",)
_CLOSES_PART = ("partial_close",)       # half the contracts, rounded down


def _expiry(value):
    text = str(value or "")[:10]
    return text or None


def position_legs(pos):
    """The held position as ``{(right, strike, expiry): signed contracts}``,
    or None when it cannot be read (an unknown structure, one holding shares,
    a missing strike)."""
    if not isinstance(pos, dict):
        return None
    qty = _num(pos.get("quantity"))
    expiry = _expiry(pos.get("expiration"))
    if qty is None or qty < 1 or expiry is None:
        return None
    out: dict = {}
    raw = pos.get("legs")
    if raw:                                 # a range structure: per-unit legs
        for leg in raw:
            right = str(leg.get("right") or "").upper()
            side = str(leg.get("side") or "").lower()
            strike, n = _num(leg.get("strike")), _num(leg.get("qty"))
            if right not in ("CALL", "PUT") or side not in ("long", "short") \
                    or strike is None or not n:
                return None
            key = (right, strike, expiry)
            out[key] = out.get(key, 0.0) + (n if side == "long" else -n) * qty
        return out
    layout = _LAYOUT.get(str(pos.get("strategy") or "").upper())
    if layout is None:
        return None
    for right, key, sign in layout:
        strike = _num(pos.get(key))
        if strike is None or strike <= 0:
            return None
        out[(right, strike, expiry)] = out.get((right, strike, expiry), 0.0) + sign * qty
    return out


def after_legs(pos, candidate):
    """The position that remains after ``candidate`` (``None`` = hold), as
    :func:`position_legs` gives it with zero legs dropped; None when the
    choice's trade is not in its legs."""
    held = position_legs(pos)
    if held is None:
        return None
    if candidate is None:
        return held
    legs = candidate.get("est_fill_legs") or []
    action = candidate.get("action")
    if not legs:
        if action in _CLOSES_ALL:
            return {}
        if action in _CLOSES_PART:
            qty = int(_num(pos.get("quantity")) or 0)
            left = qty - qty // 2
            return {k: v * left / qty for k, v in held.items()} if qty else None
        return None
    out = dict(held)
    for leg in legs:
        side = str(leg.get("side") or "").upper()
        right = str(leg.get("right") or "").upper()
        strike, n = _num(leg.get("strike")), _num(leg.get("qty"))
        if side not in ("BUY", "SELL") or right not in ("CALL", "PUT") \
                or strike is None or not n:
            return None
        key = (right, strike, _expiry(leg.get("expiry")) or _expiry(pos.get("expiration")))
        out[key] = out.get(key, 0.0) + (n if side == "BUY" else -n)
    return {k: v for k, v in out.items() if abs(v) > 1e-9}


def value_at(legs, basis, price):
    """The trade's final result in dollars with the underlying at ``price``."""
    total = basis
    for (right, strike, _exp), qty in legs.items():
        intrinsic = max(price - strike, 0.0) if right == "CALL" else max(strike - price, 0.0)
        total += qty * MULT * intrinsic
    return total


def _tail_slope(legs):
    """Dollars per point above the highest strike: the calls' net contracts."""
    return MULT * sum(q for (right, _k, _e), q in legs.items() if right == "CALL")


def extremes(legs, basis):
    """``(worst, best, loss_unlimited, gain_unlimited)``; an unlimited side's
    figure is None."""
    points = sorted({0.0} | {k for (_r, k, _e) in legs})
    values = [value_at(legs, basis, p) for p in points]
    slope = _tail_slope(legs)
    loss_unl, gain_unl = slope < -1e-9, slope > 1e-9
    return (None if loss_unl else min(values), None if gain_unl else max(values),
            loss_unl, gain_unl)


def winning_ranges(legs, basis, threshold=0.0):
    """The price ranges ``[(low, high)]`` where the final result is above
    ``threshold``; ``high`` is ``math.inf`` on an open top."""
    points = sorted({0.0} | {k for (_r, k, _e) in legs})
    f = lambda p: value_at(legs, basis, p) - threshold  # noqa: E731
    out, start = [], None
    for a, b in zip(points, points[1:]):
        fa, fb = f(a), f(b)
        if fa > 0 and start is None:
            start = a
        if (fa > 0) != (fb > 0) and fa != fb:
            root = a + (b - a) * fa / (fa - fb)
            if fa > 0:
                out.append((start, root))
                start = None
            else:
                start = root
    last, slope = points[-1], _tail_slope(legs)
    fl = f(last)
    if fl > 0 and start is None:
        start = last
    if start is not None:                    # above the threshold at the last strike
        if slope < -1e-9:
            out.append((start, last + fl / -slope))
        else:
            out.append((start, math.inf))
    elif slope > 1e-9:                       # below it there, rising past it later
        out.append((last + -fl / slope, math.inf))
    return [(lo, hi) for lo, hi in out if hi > lo]


def chance_above(legs, basis, threshold, *, spot, iv, years):
    """The probability the final result is above ``threshold``, or None with
    no usable price, volatility or time left."""
    if not _usable(spot, iv, years):
        return None
    from options_calculator import RISK_FREE_RATE, norm_cdf   # lazy, as compute does
    sd = iv * math.sqrt(years)
    drift = (RISK_FREE_RATE - iv * iv / 2.0) * years

    def cdf(price):
        if price <= 0:
            return 0.0
        if price == math.inf:
            return 1.0
        return norm_cdf((math.log(price / spot) - drift) / sd)

    total = sum(cdf(hi) - cdf(lo) for lo, hi in winning_ranges(legs, basis, threshold))
    return round(min(1.0, max(0.0, total)), 4)


def _usable(*values):
    return all(isinstance(v, (int, float)) and math.isfinite(v) and v > 0
               for v in values)


def expected_result(legs, basis, *, spot, iv, years):
    """The average final result under the same lognormal price, or None with
    no usable price, volatility or time left."""
    if not _usable(spot, iv, years):
        return None
    from options_calculator import RISK_FREE_RATE, norm_cdf   # lazy, as above
    forward, sd = spot * math.exp(RISK_FREE_RATE * years), iv * math.sqrt(years)
    total = basis
    for (right, strike, _exp), qty in legs.items():
        if strike <= 0:
            call = forward - strike
        else:
            d1 = (math.log(forward / strike) + sd * sd / 2.0) / sd
            call = forward * norm_cdf(d1) - strike * norm_cdf(d1 - sd)
        total += qty * MULT * (call if right == "CALL" else call - forward + strike)
    return round(total, 2)


def outcome(pos, candidate, *, spot=None, iv_for=None, years_to=None,
            close_result=None):
    """The outcome dict for ``candidate`` (``None`` = hold as it is), or None
    when it cannot be worked out. See the module docstring for the keys."""
    legs = after_legs(pos, candidate)
    entry, qty = _num(pos.get("entry_credit")), _num(pos.get("quantity"))
    if legs is None or entry is None or not qty:
        return None
    basis = entry * MULT * qty
    if candidate is not None:
        cash = _num(candidate.get("net_cash"))
        if cash is None:
            return None
        basis += cash
    out = {"expiry": None, "locked": None, "worst": None, "best": None,
           "loss_unlimited": False, "gain_unlimited": False,
           "chance_profit": None, "chance_beats_close": None,
           "expected": None, "zone": [], "expected_move": None}
    if not legs:
        out.update(locked=round(basis, 2), worst=round(basis, 2), best=round(basis, 2),
                   expected=round(basis, 2))
        return out
    expiries = {e for (_r, _k, e) in legs}
    if len(expiries) != 1:
        return None
    expiry = next(iter(expiries))
    worst, best, loss_unl, gain_unl = extremes(legs, basis)
    out.update(expiry=expiry, loss_unlimited=loss_unl, gain_unlimited=gain_unl,
               worst=None if worst is None else round(worst, 2),
               best=None if best is None else round(best, 2))
    market = {"spot": spot,
              "iv": iv_for(expiry) if iv_for else None,
              "years": years_to(expiry) if years_to else None}
    out["chance_profit"] = chance_above(legs, basis, 0.0, **market)
    out["expected"] = expected_result(legs, basis, **market)
    out["zone"] = [[round(lo, 2), None if hi == math.inf else round(hi, 2)]
                   for lo, hi in winning_ranges(legs, basis)]
    if _usable(spot, market["iv"], market["years"]):
        out["expected_move"] = round(one_sigma(spot, market["iv"], market["years"] * 365.0), 2)
    if close_result is not None:
        out["chance_beats_close"] = chance_above(legs, basis, close_result, **market)
    return out


def attach(pos, candidates, *, spot=None, iv_for=None, years_to=None):
    """``(candidates, hold)``: each candidate with its ``outcome`` (None when
    not worked out), and the outcome of doing nothing. The chance of beating a
    close is measured against the menu's own close, when it has one."""
    market = {"spot": spot, "iv_for": iv_for, "years_to": years_to}
    close_result = None
    for cand in candidates:
        if cand.get("action") == "close":
            found = outcome(pos, cand)
            close_result = found["locked"] if found else None
            break
    out = [{**cand, "outcome": outcome(pos, cand, close_result=close_result, **market)}
           for cand in candidates]
    return out, outcome(pos, None, close_result=close_result, **market)
