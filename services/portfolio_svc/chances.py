"""The three chances behind the Rescue thermometer on a Holdings option row.

For one open option trade, in whole percent:

* ``assign``: a short option finishes in the money at expiration. None for a
  trade with no short option and for an index option (settled in cash).
* ``stop``: its stop is reached BEFORE its target, by expiration.
* ``target``: its target is reached before its stop, by expiration.

The levels are the Progress column's own. The volatility is what the trade's
option marks imply, so nothing is asked of Schwab. ``stop`` and ``target`` come
from one backward finite-difference pass over a grid of stock prices, with the
trade revalued at every step; they never add to more than 100. What is left is
the chance of reaching expiration between the two.

An ESTIMATE: constant volatility, no price gaps, no early exercise, and a
trailing stop taken where it stands now. It describes; nothing reads it to
decide anything. No usable price is None, never zero.

Design: docs/plans/2026-12-30-portfolio-chance-meter-design.md
"""
import datetime as _dt
import math
import sys
import threading
import time

import numpy as np
from scipy.linalg import solve_banded

from repo_paths import OPTIONS_SCANNER
from services.portfolio_svc import events
from shared import market_calendar as _mc
from shared.numeric import positive_finite
from shared.symbols import schwab_symbol

# Appended, never inserted: this service's own folders must win a name both hold.
if str(OPTIONS_SCANNER) not in sys.path:
    sys.path.append(str(OPTIONS_SCANNER))

from options_calculator import (  # noqa: E402
    RISK_FREE_RATE, bs_price_v, expiry_time_to_years, implied_vol, norm_cdf)

#: Index prices, which the equity stream cannot quote (``market_svc``).
QUOTES_VIEW = "cache:market:held_quotes"
#: The chances in the order a tie is settled: the worse news first.
KINDS = ("stop", "assign", "target")

# The grid's accuracy, not a preference: +-5 standard deviations of the move to
# expiration. Within about one and a half points of the closed form (test_chances).
_NODES = 601
_STEPS = 80
_WIDTH_SD = 5.0
#: An implied volatility under this is a price sitting on its floor, not a reading.
_MIN_VOL = 0.01


def leg_vols(legs, spot, years):
    """Each leg's implied volatility, a leg that implies none taking that of
    the solved leg with the nearest strike. None when no leg implies one. PURE."""
    vols = []
    for leg in legs:
        v = implied_vol(leg["mark"], spot, leg["strike"], years, RISK_FREE_RATE,
                        _right(leg)) if leg.get("mark") else None
        vols.append(v if v is not None and v >= _MIN_VOL else None)
    solved = [(leg["strike"], v) for leg, v in zip(legs, vols) if v is not None]
    if not solved:
        return None
    return [v if v is not None
            else min(solved, key=lambda s: abs(s[0] - leg["strike"]))[1]
            for leg, v in zip(legs, vols)]


def _right(leg):
    return "call" if leg["right"] == "C" else "put"


def assign_chance(legs, vols, spot, years):
    """The chance any short leg finishes in the money, 0 to 1; None with no
    short leg. Short calls and short puts cannot both be, except where their
    strikes cross, so the two sides add, up to 1. PURE."""
    total, any_short = 0.0, False
    for right, nearest in (("C", min), ("P", max)):
        shorts = [(leg["strike"], v) for leg, v in zip(legs, vols)
                  if leg["short"] and leg["right"] == right]
        if not shorts:
            continue
        any_short = True
        strike, vol = nearest(shorts, key=lambda s: s[0])
        d2 = ((math.log(spot / strike) + (RISK_FREE_RATE - vol * vol / 2) * years)
              / (vol * math.sqrt(years)))
        total += norm_cdf(d2 if right == "C" else -d2)
    return min(1.0, total) if any_short else None


def first_reached(legs, vols, spot, years, side, mark, stop, target):
    """``(stop, target)``: the chance each is reached before the other, by
    expiration, 0 to 1. PURE.

    ``legs`` carry ``strike``, ``right``, ``short`` and ``qty`` per unit;
    ``mark``, ``stop`` and ``target`` are the trade's price the way Progress
    has it (what a credit costs to buy back, what a debit sells for)."""
    credit = side == "credit"
    if (mark >= stop) if credit else (mark <= stop):
        return 1.0, 0.0
    if (mark <= target) if credit else (mark >= target):
        return 0.0, 1.0

    vol = min(zip(legs, vols), key=lambda p: abs(p[0]["strike"] - spot))[1]
    half = _WIDTH_SD * vol * math.sqrt(years)
    x = np.linspace(-half, half, _NODES)
    prices, dx, dt = spot * np.exp(x), x[1] - x[0], years / _STEPS
    sign = -1.0 if credit else 1.0

    def value(left):
        out = np.zeros(_NODES)
        for leg, v in zip(legs, vols):
            each = bs_price_v(prices, leg["strike"], left, RISK_FREE_RATE, v, _right(leg))
            out += (-1.0 if leg["short"] else 1.0) * leg["qty"] * each
        return sign * out

    offset = mark - value(years)[_NODES // 2]

    def reached(left):
        v = value(left) + offset * (left / years)
        # A worthless trade is at zero exactly, a hair either side in floats.
        at_stop = v >= stop - 1e-9 if credit else v <= stop + 1e-9
        at_target = v <= target + 1e-9 if credit else v >= target - 1e-9
        return at_stop, at_target & ~at_stop

    drift = (RISK_FREE_RATE - vol * vol / 2) * dt / (2 * dx)
    spread = vol * vol * dt / (2 * dx * dx)
    at_stop, at_target = reached(0.0)
    f = np.column_stack([at_stop, at_target]).astype(float)
    for k in range(1, _STEPS + 1):
        at_stop, at_target = reached(k * dt)
        held = at_stop | at_target
        bands = np.zeros((3, _NODES))
        up = np.full(_NODES, -(spread + drift))
        down = np.full(_NODES, -(spread - drift))
        centre = np.full(_NODES, 1.0 + 2 * spread)
        # The edges reflect: nothing is beyond five standard deviations.
        centre[0] += down[0]
        centre[-1] += up[-1]
        up[held] = down[held] = 0.0
        centre[held] = 1.0
        f[at_stop], f[at_target] = (1.0, 0.0), (0.0, 1.0)
        bands[0, 1:], bands[1], bands[2, :-1] = up[:-1], centre, down[1:]
        f = solve_banded((1, 1), bands, f)
    got_stop, got_target = f[_NODES // 2]
    return float(min(1.0, max(0.0, got_stop))), float(min(1.0, max(0.0, got_target)))


def _percent(chance):
    """Whole percent. 100 is kept for what HAS happened."""
    if chance is None:
        return None
    return 100 if chance >= 1.0 else min(99, round(chance * 100))


def read(trade, qtys, spot, stop, target, years):
    """``{"assign", "stop", "target"}`` in whole percent for one ``stop_alerts``
    trade, or None when it cannot be told: no stock price, no mark, no time
    left, or marks that imply no volatility. PURE."""
    legs = [{**leg, "qty": qty} for leg, qty in zip(trade["legs"], qtys or ())]
    if (positive_finite(spot) is None or trade["mark"] is None or not years > 0
            or not legs or len(legs) != len(trade["legs"])
            or any(leg["strike"] is None or leg["right"] not in ("C", "P") for leg in legs)):
        return None
    vols = leg_vols(legs, spot, years)
    if vols is None:
        return None
    at_stop, at_target = first_reached(legs, vols, spot, years, trade["side"],
                                       trade["mark"], stop, target)
    assign = None if events.is_index(trade["underlying"]) \
        else assign_chance(legs, vols, spot, years)
    return {"assign": _percent(assign), "stop": _percent(at_stop),
            "target": _percent(at_target)}


def top(chances):
    """Which chance is the largest (a tie goes to the worse news), or None. PURE."""
    known = [k for k in KINDS if (chances or {}).get(k) is not None]
    return max(known, key=lambda k: chances[k]) if known else None


def cells(chances) -> dict:
    """What the thermometer adds to its Options row; empty with no reading."""
    kind = top(chances)
    return {"chances": chances, "chance_top": kind} if kind else {}


def index_prices(bus, now, settings) -> dict:
    """``{symbol: price}`` off the Macro Board's quotes; empty when the view is
    missing or, in the session, older than ``price_max_age_sec``."""
    env = bus.cache_get(QUOTES_VIEW)
    if env is None:
        return {}
    if _mc.is_session_open(now):
        try:
            age = (now - _dt.datetime.fromisoformat(env.ts)).total_seconds()
        except (AttributeError, TypeError, ValueError):
            return {}
        if age > settings["price_max_age_sec"]:
            return {}
    quotes = (env.payload or {}).get("quotes") or {}
    return {s: q["last"] for s, q in quotes.items()
            if isinstance(q, dict) and positive_finite(q.get("last")) is not None}


class Reader:
    """Remembers each trade's chances for ``refresh_sec``: the page is
    republished about once a second, and the figures do not move that fast."""

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._lock = threading.Lock()
        self._kept = {}

    def get(self, trade, qtys, spot, stop, target, now, settings):
        """:func:`read` for ``trade`` now, from memory when it is recent, its
        levels have not moved and it is on the same side of both."""
        if not settings["enabled"]:
            return None
        credit, mark = trade["side"] == "credit", trade["mark"]
        past = None if mark is None else (
            (mark >= stop, mark <= target) if credit else (mark <= stop, mark >= target))
        # The levels to the cent: a trailing estimate drifts in the last digits.
        sig = (round(stop, 2), round(target, 2), past, spot is None)
        at = self._clock()
        with self._lock:
            kept = self._kept.get(trade["key"])
        if kept and kept[0] == sig and at - kept[1] < settings["refresh_sec"]:
            return kept[2]
        years = expiry_time_to_years(now, _dt.date.fromisoformat(trade["expiry"]))
        got = read(trade, qtys, spot, stop, target, years)
        with self._lock:
            self._kept[trade["key"]] = (sig, at, got)
            # A closed trade's entry goes once it is well past use.
            for key in [k for k, v in self._kept.items()
                        if at - v[1] > 10 * settings["refresh_sec"]]:
                del self._kept[key]
        return got


READER = Reader()


def price_of(symbol, streamed, indexes):
    """The stock price: the stream's, else the index's own quote."""
    if streamed is not None:
        return streamed
    return (indexes or {}).get(schwab_symbol(symbol)) if isinstance(symbol, str) else None
