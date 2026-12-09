"""One option quote's mid price: the ONE definition of "has a market".

Measured 2026-11-28: ``(bid + ask) / 2`` was written out at 24 sites in 17
files, with five different ideas of a market. Over one battery of quotes,
several took a CROSSED quote (bid above the offer) as a price, three passed a
NaN or an infinity through, one read a 0 x 0 quote as a mid of 0.00, and two
read a bid with no offer as half the bid.

What stays the caller's choice, named and passed on purpose:

* ``zero_bid_max_ask`` - whether a ZERO bid is still a market. A far
  out-of-the-money option near expiry is quoted 0.00 x 0.05, and that is
  exactly the long leg of a spread that has won (CLAUDE.md: "a zero bid under
  a small offer is still a market"); 0.00 x 1.20 is a broken quote. A zero bid
  is a market only when the offer is at or below this. The default ``0.0``
  refuses every zero bid (an entry gate); ``math.inf`` accepts any (a mark
  that must exist for a worthless leg); the paper books pass their configured
  limit.
* whether the published ``mark`` is preferred: :func:`mark_or_mid`.

What is never a market: a missing, non-finite or bool side, a non-positive
offer, a negative bid, and a crossed quote. A LOCKED quote (bid == ask) is one.

What a market can still be wrong about: its PRICE. :func:`below_floor` says
when a price sits under what the option must be worth whatever its volatility,
the no-arbitrage floor. Measured on prod 2026-12-09: SOFI's deep in-the-money
Dec 11 12 call was priced near 1.12-1.19 with its intrinsic value at 1.23-1.41,
while it traded at 1.27-1.40. A call condor built on that leg posted at less than
half its value and was then marked at -0.01 and stopped out. Each caller decides
what to do with a price under its floor and passes its own tolerance.

``math`` and ``shared.numeric`` only, so every tier may import it; pinned for
Tier 1 by ``webgui/tests/test_quotes_tier1.py``.
"""
from __future__ import annotations

import math

from shared.numeric import finite, positive_finite


def mid(bid, ask, *, zero_bid_max_ask: float = 0.0) -> float | None:
    """``(bid + ask) / 2`` when the two sides are a market, else None."""
    b, a = finite(bid), finite(ask)
    if b is None or a is None or a <= 0 or b < 0 or b > a:
        return None
    if b == 0 and a > zero_bid_max_ask:
        return None
    return (b + a) / 2.0


def contract_mid(contract, *, zero_bid_max_ask: float = 0.0) -> float | None:
    """:func:`mid` of a chain contract's ``bid`` / ``ask``."""
    if not isinstance(contract, dict):
        return None
    return mid(contract.get("bid"), contract.get("ask"),
               zero_bid_max_ask=zero_bid_max_ask)


def mark_or_mid(contract, *, zero_bid_max_ask: float = 0.0) -> float | None:
    """The contract's published ``mark`` when it is a positive finite number,
    else its :func:`contract_mid`."""
    if not isinstance(contract, dict):
        return None
    mark = positive_finite(contract.get("mark"))
    if mark is not None:
        return mark
    return contract_mid(contract, zero_bid_max_ask=zero_bid_max_ask)


def floor_value(kind, spot, strike, years, *, rate: float,
                div_yield: float = 0.0) -> float | None:
    """The least an option can be worth whatever its volatility, per share.

    The European bound: ``spot e^(-q T) - strike e^(-r T)`` for a call,
    ``strike e^(-r T) - spot e^(-q T)`` for a put, never below zero. An American
    option is worth at least its European twin, so the bound holds for both: a
    deep $SPX put rightly trades under its intrinsic value, and stays above this.
    ``years`` is the caller's (one helper per tier computes it); ``rate`` and
    ``div_yield`` are annual fractions. None when an input is unusable."""
    s, k, t = positive_finite(spot), positive_finite(strike), finite(years)
    r, q = finite(rate), finite(div_yield)
    if kind not in ("call", "put") or s is None or k is None or t is None or t < 0 \
            or r is None or q is None:
        return None
    carried, owed = s * math.exp(-q * t), k * math.exp(-r * t)
    return max(0.0, carried - owed if kind == "call" else owed - carried)


def below_floor(price, kind, spot, strike, years, *, rate: float,
                div_yield: float = 0.0, tolerance: float = 0.0,
                tolerance_pct: float = 0.0) -> bool:
    """True when ``price`` is under :func:`floor_value` by more than the larger of
    ``tolerance`` (dollars a share) and ``tolerance_pct`` percent of the floor.

    False whenever the check cannot be made: no price, no spot, no floor. A
    missing input skips the check and is never a refusal."""
    p = finite(price)
    floor = floor_value(kind, spot, strike, years, rate=rate, div_yield=div_yield)
    if p is None or floor is None or floor <= 0:
        return False
    slack = max(finite(tolerance) or 0.0, floor * (finite(tolerance_pct) or 0.0) / 100.0)
    return p < floor - slack
