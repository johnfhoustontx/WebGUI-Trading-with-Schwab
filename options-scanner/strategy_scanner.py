"""Multi-strategy candidate builders for the Strategy Finder (pure).

Given a Schwab option chain + spot, build NORMALIZED candidate signals. Each
carries a canonical ``legs`` list + payoff economics (max P/L, breakevens, PoP,
capital) in per-contract dollars. ``net_debit`` / ``net_credit`` are gross; max
profit, max loss and capital are net of round-trip commission.

* ``build_directional`` - long/short call and put, nearest expiry in the window.
* ``build_debit_verticals`` - call debit and put debit spreads, nearest expiry.
* ``build_straddles_strangles`` - long/short straddle and strangle.
* ``build_butterflies_condors`` - call/put butterfly, iron butterfly, call/put condor.
* ``build_calendars`` - call/put calendar and the call/put diagonal.
* ``build_stock_structures`` - covered call, protective put and collar on one
  100-share lot.

Every builder from straddles down takes a front expiry at least
``_MIN_FRONT_DTE`` (7) days out. Credit verticals (PCS/CCS) and iron condors are
produced by ``scanner_engine`` and only normalized here
(``adapt_credit_spread`` / ``adapt_iron_condor``).
"""
import datetime as _dt
import math
import threading as _threading
from collections import OrderedDict as _OrderedDict

import numpy as _np
import pathlib as _pathlib
import sys as _sys

import commissions as _cm
import options_calculator as _oc
import signal_repricer as _sr  # _chain_spot: the ONE read of a chain's spot

_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))  # repo root
from shared import greeks as _greeks  # noqa: E402
from shared import quotes as _quotes  # noqa: E402 - the ONE mid price
from shared.numeric import positive_finite as _positive_finite  # noqa: E402
from shared.numeric import finite as _finite  # noqa: E402
from shared import expected_move as _em  # noqa: E402 - the ONE expected move
from shared import structures as _structures  # noqa: E402
from shared import scanner_config as _scfg  # noqa: E402

_GRID_LO, _GRID_HI, _GRID_N = 0.5, 1.5, 401   # ±50% of spot payoff grid

# Contract multiplier: option economics are per-share; a standard US equity/index
# option controls 100 shares. ALL normalized families report per-CONTRACT dollars
# (matching the calculator + the ×100 scanner convention), so a directional row's
# max_loss and a credit row's max_loss compare on the same scale.
_CONTRACT_MULT = 100.0


def _norm_mark(c):
    """The mark, else the two-sided mid, else the close / theoretical value.
    A NaN mark priced the leg at nan, and an infinite offer at inf (2026-11-28)."""
    m = _positive_finite(c.get("mark"))
    if m is None:
        mid = _quotes.contract_mid(c)
        m = round(mid, 4) if mid is not None else None
    if m is None:
        m = c.get("close") or c.get("theoreticalOptionValue") or 0
    return m


def chain_div_yield(chain):
    """The chain header's ``dividendYield`` as a FRACTION, or 0.0.

    Schwab sends it as a percent on every chain (2.512 for XOM, 0.0 for a
    non-payer); measured 2026-10-03 against put-call parity on seven names it
    agreed within 0.4 points. A missing, non-numeric, non-finite or negative
    figure is no yield.
    """
    v = (chain or {}).get("dividendYield")
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return 0.0
    return v / 100.0 if math.isfinite(v) and v > 0 else 0.0


# The last few chains' parses (audit EF-04). Each builder asked for the same
# chain again: 22 parses per symbol per autoscan, 386 per Finder scan. Keyed by
# the chain's id, holding the chain itself so a new chain that reuses a freed
# id is never served the old answer.
_PARSED: "_OrderedDict[tuple, tuple]" = _OrderedDict()
_PARSED_LOCK = _threading.Lock()


def clear_parse_cache():
    with _PARSED_LOCK:
        _PARSED.clear()


def extract_options(chain, kind, dte_min, dte_max):
    """{exp_str: {dte, strikes: {strike: leg_data}}} for one option kind.

    The answer for one of the last ``[parse] chains_kept`` chains is the SAME
    object each time it is asked for: treat it as read-only."""
    keep = _scfg.parse_chains_kept()
    if keep <= 0:
        return _parse_options(chain, kind, dte_min, dte_max)
    key = (id(chain), kind, dte_min, dte_max)
    with _PARSED_LOCK:
        hit = _PARSED.get(key)
        if hit is not None and hit[0] is chain:
            _PARSED.move_to_end(key)
            return hit[1]
    parsed = _parse_options(chain, kind, dte_min, dte_max)
    with _PARSED_LOCK:
        _PARSED[key] = (chain, parsed)
        _PARSED.move_to_end(key)
        chains = []
        for held, _p in reversed(_PARSED.values()):
            if not any(held is c for c in chains):
                chains.append(held)
        kept = chains[:keep]
        for k in [k for k, (held, _p) in _PARSED.items()
                  if not any(held is c for c in kept)]:
            del _PARSED[k]
    return parsed


def _parse_options(chain, kind, dte_min, dte_max):
    """The parse itself, uncached.

    A contract whose price is under its no-arbitrage floor is left out
    (``config/scanner.toml [quote_floor]``): that price is a stale or broken
    quote, and every structure priced off it is fiction. On 2026-12-09 a stale
    mark on SOFI's deep in-the-money 12 call posted a call condor at less than
    half its value. A chain with no spot skips the check."""
    key = "callExpDateMap" if kind == "call" else "putExpDateMap"
    div_yield = chain_div_yield(chain)
    floor_cfg = _scfg.quote_floor()
    spot = _sr._chain_spot(chain) if floor_cfg["enabled"] else None
    out = {}
    for exp_key, strikes in (chain.get(key) or {}).items():
        exp_str, dte = exp_key.split(":")[0], int(float(exp_key.split(":")[1]))
        if not (dte_min <= dte <= dte_max):
            continue
        years = _years_to_expiry(exp_str) if spot is not None else None
        sd = {}
        for sk, contracts in strikes.items():
            if not contracts:
                continue
            c = contracts[0]
            if c.get("delta") is None:
                continue
            mark = _norm_mark(c)
            if spot is not None and _quotes.below_floor(
                    mark, kind, spot, float(sk), years, rate=_oc.RISK_FREE_RATE,
                    div_yield=div_yield, tolerance=floor_cfg["tolerance"],
                    tolerance_pct=floor_cfg["tolerance_pct"]):
                continue
            sd[float(sk)] = {
                "strike": float(sk), "delta": c.get("delta"),
                "mark": mark, "bid": c.get("bid") or 0, "ask": c.get("ask") or 0,
                "theta": c.get("theta") or 0, "vega": c.get("vega") or 0,
                "gamma": c.get("gamma") or 0, "iv": c.get("volatility") or 0,
                "volume": c.get("totalVolume") or 0, "oi": c.get("openInterest") or 0,
                # The UNDERLYING's dividend yield, carried on the leg so a
                # later-expiring one can be priced with it (see _front_value).
                "div_yield": div_yield,
            }
        if sd:
            out[exp_str] = {"dte": dte, "strikes": sd}
    return out


def nearest_by_delta(strikes, target_abs_delta):
    """Leg whose |delta| is closest to target_abs_delta, among the legs whose
    delta is a reading. None when there is none.

    A NaN delta makes the distance NaN, and ``min`` keeps a NaN key once it
    holds it (every later ``x < nan`` is False) - so whether a bad contract won
    depended on its position in the ladder. A missing delta raised. Both are
    skipped, as is Schwab's -999 placeholder (audit AC-10)."""
    usable = [(abs(d), leg) for leg in (strikes or {}).values()
              if (d := _greeks.delta(leg.get("delta"))) is not None]
    if not usable:
        return None
    return min(usable, key=lambda pair: abs(pair[0] - target_abs_delta))[1]


def _intrinsic(leg, S):
    if leg["kind"] == "call":
        return max(0.0, S - leg["strike"])
    return max(0.0, leg["strike"] - S)


def _sign(leg):
    return 1.0 if leg["side"] == "long" else -1.0


def _is_stock(leg):
    """A 100-share-lot leg (the Calculator's D4 convention), not an option."""
    return leg.get("kind") == _oc.STOCK_KIND


def _option_contracts(legs):
    """Option CONTRACTS in a leg set: each option leg's qty, share legs excluded.

    ``commissions.round_trip_commission`` bills per contract but was handed
    ``len(legs)``, which is right only while every leg is one contract. A
    butterfly's body is one dict at qty 2, and Schwab charges nothing for stock.
    For every all-options qty-1 leg set this equals ``len(legs)``, so the existing
    nine structures are billed exactly as before.
    """
    return sum(int(l.get("qty", 1) or 1) for l in legs if not _is_stock(l))


def _option_legs(legs):
    return [l for l in legs if not _is_stock(l)]


def _front_expiration(legs):
    """Earliest expiration among the OPTION legs (a share leg never expires)."""
    exps = [l["expiration"] for l in _option_legs(legs) if l.get("expiration")]
    return min(exps) if exps else None


def latest_expiration(sig):
    """The LAST expiration a candidate is exposed to, or its ``expiration`` when
    its legs name none. A calendar's back month can span a report its front leg
    expires ahead of, so an earnings check reads this, not ``sig["expiration"]``
    (the front). Single-expiry rows are unchanged."""
    sig = sig or {}
    exps = [l.get("expiration") for l in sig.get("legs") or [] if l.get("expiration")]
    return max(exps) if exps else sig.get("expiration")


def _needs_front_valuation(legs):
    """True when intrinsic-at-one-expiry is WRONG for this leg set: it holds a
    share leg, or its option legs span more than one expiration.

    Everything else - every structure the Finder built before 2026-09-13 - takes
    the untouched intrinsic path, which is what keeps those numbers byte-identical.
    """
    if any(_is_stock(l) for l in legs):
        return True
    return len({l.get("expiration") for l in legs}) > 1


def _leg_yield(leg):
    """A leg's ``div_yield`` (a fraction) as a usable number, else 0.0."""
    v = leg.get("div_yield")
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return 0.0
    return float(v) if math.isfinite(v) and v > 0 else 0.0


def later_leg_vols(legs, spot, front, now=None):
    """Per leg, the volatility its OWN MARK implies today, or None.

    One entry per leg, in order. A number only for an option leg expiring AFTER
    ``front`` whose mark can be inverted under Black-Scholes-Merton at the
    leg's dividend yield; None for a share leg, a leg expiring at the front, and
    any mark with no implied volatility (at or under intrinsic, unreachable, or
    one that does not survive the round trip).

    WHY the mark and not the chain's ``volatility``. The position is entered at
    the legs' marks, so the model that values it later has to be worth those
    marks today - otherwise entry cost and exit value come from two different
    worlds and their difference, the P&L, is partly an artefact. Schwab's
    per-contract ``volatility`` does not have that property under this app's
    model: measured 2026-10-03 on seven names it ran 0.71 to 1.08 of the
    mark-implied figure, and call and put at one strike share a single value
    although a dividend prices them apart. A volatility solved from the mark
    reproduces the mark by construction, whatever convention the feed uses.

    ``now`` is the valuation instant (naive = Central, the project rule);
    it defaults to the wall clock and exists so tests are deterministic.
    """
    out = [None] * len(legs)
    try:
        s = float(spot)
    except (TypeError, ValueError):
        return out
    if not front or not math.isfinite(s) or s <= 0:
        return out
    now = now or _dt.datetime.now()
    for i, leg in enumerate(legs):
        if _is_stock(leg):
            continue
        try:
            exp = leg.get("expiration")
            if not exp or exp <= front:
                continue
            T = _oc.expiry_time_to_years(now, _dt.date.fromisoformat(exp))
            mark, strike, kind = float(leg["mark"]), float(leg["strike"]), leg["kind"]
            q = _leg_yield(leg)
            sigma = _oc.implied_vol(mark, s, strike, T, _oc.RISK_FREE_RATE, kind, q=q)
            if sigma is None:
                continue
            # Bisection returns its lower bound for a price under the model's
            # floor, so trust a solution only when it prices back to the mark.
            back = _oc.bs_price(s, strike, T, _oc.RISK_FREE_RATE, sigma, kind, q)
            if abs(back - mark) <= max(1e-6, 1e-4 * mark):
                out[i] = sigma
        except (KeyError, TypeError, ValueError):
            continue
    return out


def _front_value(leg, S, front, sigma=None):
    """Per-share value of one leg at the FRONT expiration with the underlying at S.

    A share is worth S. A leg expiring at the front is worth its intrinsic. A
    later leg keeps time value: Black-Scholes-Merton over the calendar days
    between the two expirations, floored at intrinsic. Both settle at 16:00 ET,
    so whole days / 365 is exact here and is not the inline time-to-expiry
    CLAUDE.md forbids (that rule is about a wall-clock ``now``, which does not
    enter this calculation).

    ``sigma`` is the leg's entry from ``later_leg_vols``: the volatility its own
    mark implies, priced here at the leg's dividend yield - the model that is
    worth the leg's mark today. With no ``sigma`` (a mark that cannot be
    inverted, or a caller that supplies none) the leg falls back to the chain's
    own ``volatility`` (a percent) at a zero yield, which is exactly how every
    later leg was priced before 2026-10-03. An unusable chain ``volatility``
    RAISES either way.
    """
    if _is_stock(leg):
        return float(S)
    exp = leg.get("expiration")
    if not front or not exp or exp == front:
        return _intrinsic(leg, S)
    days = (_dt.date.fromisoformat(exp) - _dt.date.fromisoformat(front)).days
    if days <= 0:
        return _intrinsic(leg, S)
    iv = leg.get("iv")
    try:
        iv = float(iv)
    except (TypeError, ValueError):
        iv = float("nan")
    if not math.isfinite(iv) or iv <= 0:
        # Schwab's -999 sentinel, a NaN, or no IV at all. Pricing anyway would turn
        # a missing input into a confident payoff (-999 clamped to a 1% vol, NaN
        # making max() order-dependent), so refuse loudly. ⚠ Checked BEFORE the
        # calibrated volatility is used, on purpose: the feed withholding an IV
        # is its own statement that the contract's quote is not to be trusted,
        # and a volatility solved from that same quote does not make it so.
        raise ValueError(f"unpriceable later leg: iv={leg.get('iv')!r}")
    if sigma is not None:
        vol, q = sigma, _leg_yield(leg)         # the leg's own mark-implied model
    else:
        vol, q = iv / 100.0, 0.0                # chain IV is always a percent
    # The floor is INTRINSIC, not European BS: equity options are American, so a
    # long put deep in the money is worth at least K - S (it can be exercised).
    # European BS gives K*e^(-rT) - S there - below intrinsic - which would book a
    # put calendar a loss of more than its whole debit on every downside point.
    if S <= 0:
        # bs_price takes log(S/K). At a stock price of zero a call is worthless and
        # a put is worth its intrinsic, the whole strike.
        return 0.0 if leg["kind"] == "call" else float(leg["strike"])
    theo = _oc.bs_price(S, leg["strike"], days / 365.0, _oc.RISK_FREE_RATE,
                        vol, leg["kind"], q)
    return max(theo, _intrinsic(leg, S))


def _pl_at(legs, entry_cost, S, front=None, sigmas=None):
    if front is None:
        v = sum(_sign(l) * _intrinsic(l, S) * l.get("qty", 1) for l in legs)
    else:
        vols = sigmas if sigmas is not None else [None] * len(legs)
        v = sum(_sign(l) * _front_value(l, S, front, vols[i]) * l.get("qty", 1)
                for i, l in enumerate(legs))
    return v - entry_cost


def _pl_grid(legs, entry_cost, prices):
    """``_pl_at`` with no front expiry, over every price at once (audit EF-03).

    The SAME floats as valuing one price at a time: each leg is added in leg
    order, as ``sum`` adds them, and ``max(0.0, x)`` and ``np.maximum`` agree.
    Only the intrinsic path: a later leg is priced by the model, per price."""
    S = _np.asarray(prices, dtype=float)
    v = _np.zeros_like(S)
    for leg in legs:
        k = leg["strike"]
        intr = _np.maximum(0.0, S - k) if leg["kind"] == "call" else _np.maximum(0.0, k - S)
        v = v + _sign(leg) * intr * leg.get("qty", 1)
    return (v - entry_cost).tolist()


def _pls(legs, entry_cost, prices, front, sigmas):
    """The P/L at each price: on the grid when no leg needs the model."""
    if front is None:
        return _pl_grid(legs, entry_cost, prices)
    return [_pl_at(legs, entry_cost, S, front, sigmas) for S in prices]


def payoff_metrics(legs, spot, symbol=None, now=None):
    entry_cost = sum(_sign(l) * l["mark"] * l.get("qty", 1) for l in legs)   # +debit
    net = round(entry_cost, 4)
    # None on every single-expiry options set -> the unchanged intrinsic path.
    front = _front_expiration(legs) if _needs_front_valuation(legs) else None
    # Each later leg's own mark-implied volatility, solved ONCE per position.
    sigmas = later_leg_vols(legs, spot, front, now) if front is not None else None

    # --- Tail analysis (structure-driven, not grid-driven) ---
    # As S->inf the payoff slope equals call_coeff = sum(sign*qty) over CALL legs.
    #   > 0 unbounded PROFIT (long call) ; < 0 unbounded LOSS (naked short call) ;
    #   == 0 bounded on the upside (verticals/condors/flies). The downside (S->0)
    # is ALWAYS bounded (puts floor at S=0), so never flag unbounded from below.
    # A long share lot slopes like a long call, so it counts here too.
    call_coeff = sum(_sign(l) * l.get("qty", 1) for l in legs
                     if l["kind"] == "call" or _is_stock(l))
    # Emit that SIDE explicitly: `unbounded` alone is True for both cases, so a
    # caller rendering a max-profit/max-loss cell cannot tell a long call from a
    # naked short. Kept as the OR of the two for back-compat (paper_trader reads it).
    unbounded_profit = (call_coeff > 0)
    unbounded_loss = (call_coeff < 0)
    unbounded = (call_coeff != 0)

    # --- Bounded extrema at payoff BREAKPOINTS (S=0, each strike, a far-high pt) ---
    strikes = [l["strike"] for l in legs if l.get("strike") is not None]
    far_high = 2.0 * max(strikes) if strikes else spot * 2.0
    points = {0.0, far_high} | set(strikes)
    if front is not None:
        # A Black-Scholes-valued curve peaks BETWEEN breakpoints, so sample it.
        points |= {far_high * i / 800 for i in range(801)}
        # ...and past it. A later leg keeps time value beyond 2x the top strike, so
        # a put diagonal's worst case (S -> infinity: the back put decays to zero
        # and the whole debit is lost) sits out there. Measured at IV 150 on a
        # 7/35-DTE ladder, stopping at far_high understated max loss by ~$117.
        points |= {far_high * 2 ** j for j in range(1, 5)}      # out to 32x the top strike
    pls = _pls(legs, entry_cost, sorted(points), front, sigmas)
    bounded_max = max(pls)
    bounded_min = min(pls)

    # Round-trip (open+close) commission in per-CONTRACT dollars — modeled as a
    # real cost against reward: subtract from max_profit, ADD to max_loss/capital
    # so R:R / capital-efficiency / grade all see net-of-commission economics.
    # Never subtracted from an UNBOUNDED profit (None). Breakevens are the
    # gross-payoff crossing levels (display convention); left unshifted.
    comm = _cm.round_trip_commission(_option_contracts(legs), symbol, 1)

    # Override the extremum on whichever side is unbounded. Everything ×100
    # (per-contract dollars), commission then folded in.
    if call_coeff > 0:          # unbounded upside profit
        max_profit = None
    else:
        max_profit = round(bounded_max * _CONTRACT_MULT - comm, 2)

    margin_proxy = round((abs(net) if net > 0 else spot * 0.20) * _CONTRACT_MULT, 2)
    if call_coeff < 0:          # unbounded upside loss -> can't read off the grid
        max_loss = round(margin_proxy + comm, 2)
        capital = max_loss
    else:
        max_loss = round(abs(bounded_min) * _CONTRACT_MULT + comm, 2)
        capital = max_loss if not unbounded else round(margin_proxy + comm, 2)
    if any(_is_stock(l) for l in legs):
        # A share structure ties up the cash that buys the shares, whatever it
        # risks. A collar's max loss is ~10% of that, so capital = max loss rated
        # it ~10x as capital-efficient as a covered call on the same lot.
        cash = round(max(net, 0.0) * _CONTRACT_MULT, 2) + comm
        capital = round(max(max_loss, cash), 2)

    net_debit = round(net * _CONTRACT_MULT, 2) if net > 0 else None
    net_credit = round(-net * _CONTRACT_MULT, 2) if net < 0 else None

    # --- Breakevens: scan a fine grid for sign changes + interpolate ---
    grid = [spot * (_GRID_LO + (_GRID_HI - _GRID_LO) * i / (_GRID_N - 1))
            for i in range(_GRID_N)]
    gpls = _pls(legs, entry_cost, grid, front, sigmas)
    breakevens = []
    for i in range(1, len(grid)):
        if (gpls[i - 1] <= 0 < gpls[i]) or (gpls[i - 1] >= 0 > gpls[i]):
            t = gpls[i - 1] / (gpls[i - 1] - gpls[i])
            breakevens.append(round(grid[i - 1] + t * (grid[i] - grid[i - 1]), 2))

    return {
        "net_debit": net_debit,
        "net_credit": net_credit,
        "max_profit": max_profit, "max_loss": max_loss,
        "breakevens": breakevens, "unbounded": unbounded,
        "unbounded_profit": unbounded_profit, "unbounded_loss": unbounded_loss,
        "capital": capital,
        "commission": comm,
        "rr": (round(max_profit / max_loss, 3) if (max_profit and max_loss) else None),
        "net_delta": round(sum(_sign(l) * l["delta"] * l.get("qty", 1) for l in legs), 4),
        "net_theta": round(sum(_sign(l) * l["theta"] * l.get("qty", 1) for l in legs), 4),
        "net_vega":  round(sum(_sign(l) * l["vega"]  * l.get("qty", 1) for l in legs), 4),
        "net_gamma": round(sum(_sign(l) * l["gamma"] * l.get("qty", 1) for l in legs), 4),
    }


# The one standard normal CDF (erfc form: no cancellation in the tails).
_norm_cdf = _oc.norm_cdf


# With no clock time and no whole days to go on, half a day of movement. Only
# the fallback: a row with a readable expiry uses the time actually left.
_POP_FALLBACK_DAYS = 0.5
_POP_Z = 6.0            # the distribution is integrated over +/- this many sigmas
_POP_STEPS = 801
# The grid in standard deviations and its normal CDF: the same for every
# position, so found once (audit EF-03).
_POP_ZS = tuple(-_POP_Z + 2.0 * _POP_Z * i / (_POP_STEPS - 1) for i in range(_POP_STEPS))
_POP_CDFS = tuple(_norm_cdf(z) for z in _POP_ZS)


def _years_to_expiry(exp_str, now=None):
    """Years from ``now`` to ``exp_str``'s 16:00 ET close, on the clock (so an
    expiration-day row has hours left, not a fixed half day). ``None`` when the
    date cannot be read; 0.0 once the close has passed."""
    try:
        exp = _dt.date.fromisoformat(str(exp_str))
    except (TypeError, ValueError):
        return None
    return _oc.expiry_time_to_years(now or _dt.datetime.now(), exp)


def pop_from_payoff(legs, spot, atm_iv, dte, now=None, years=None):
    """Probability (percent) that the position is in profit at its front
    expiry, or ``None`` when it cannot be computed.

    The stock price at expiry is LOGNORMAL, centred on the forward:
    ``ln(S_T / S_0) ~ N((r - q - vol^2 / 2) * T, vol^2 * T)``, the distribution
    the pricing model itself assumes. ``T`` is ``years`` when the caller knows
    the time actually left (``_assemble`` does, from the row's own expiry and the
    clock); otherwise ``dte`` whole days.

    Until 2026-10-04 this was a zero-drift NORMAL in price, floored at half a
    day (audit AC-11). A normal has no skew and puts mass below a price of zero,
    so it overstated a long-dated short put (66.0% against 54.8% two years out
    at 70% volatility, 20% out of the money), and every same-day row got twelve
    hours of movement whatever the clock said (86% for a 1%-out-of-the-money
    short put, where three hours left is 98.5%). Inside two months the two
    models agree within a point."""
    if not spot or spot <= 0:
        return None
    if years is None:
        years = (dte if dte and dte > 0 else _POP_FALLBACK_DAYS) / 365.0
    years = max(float(years), 0.0)
    vol = max(atm_iv, 1e-6)
    entry_cost = sum(_sign(l) * l["mark"] * l.get("qty", 1) for l in legs)
    front = _front_expiration(legs) if _needs_front_valuation(legs) else None
    vols = later_leg_vols(legs, spot, front, now) if front is not None else None
    spread = vol * math.sqrt(years)             # the std of the log return
    if spread <= 0:
        # No time left: the outcome is where the stock is now.
        return 100.0 if _pl_at(legs, 0.0, spot, front, vols) - entry_cost > 0 else 0.0
    q = next((_leg_yield(l) for l in _option_legs(legs)), 0.0)
    centre = (_oc.RISK_FREE_RATE - q - 0.5 * vol * vol) * years
    # Every price is found first and valued in one pass (audit EF-03); the
    # probability is then added up in the same order as before.
    zs, cdfs = _POP_ZS, _POP_CDFS
    edges = [spot * math.exp(centre + spread * z) for z in zs]
    mids = [(edges[i] + edges[i - 1]) / 2 for i in range(1, _POP_STEPS)]
    vals = _pls(legs, 0.0, [edges[0], *mids, edges[-1]], front, vols)
    prob = 0.0
    if vals[0] - entry_cost > 0:
        prob += cdfs[0]                          # the tail below the grid
    for i in range(1, _POP_STEPS):
        if vals[i] - entry_cost > 0:
            prob += (cdfs[i] - cdfs[i - 1])
    if vals[-1] - entry_cost > 0:
        prob += 1.0 - cdfs[-1]                   # ... and above it
    return round(min(prob, 1.0) * 100, 1)


def payoff_curve(legs, spot, atm_iv, dte, n=25, width_moves=2.0, now=None):
    """``n`` ``[price, pnl_per_contract]`` points for the Strategy Finder's payoff
    shapes, across the WIDER of spot ± ``width_moves`` × the expected move to the
    front expiry and the outermost OPTION strikes ± 3%. The strike bound is what
    keeps a defined-risk position looking defined: a wide-winged condor's max loss
    sits past two expected moves, and a window that stops short draws it as
    unbounded. A missing, non-numeric, NaN or non-positive ``atm_iv`` sizes the
    move at 0.20.

    Valued exactly as ``payoff_metrics`` values the position (``_pl_at`` with the
    same front-expiry rule) and GROSS of commission - it is a shape, not a
    number the page quotes. ``None`` when the position cannot be valued (no spot,
    or a later leg with an unusable IV, which ``_front_value`` refuses): the page
    then draws no shape rather than a made-up one. ``None`` too for no legs
    (a flat line at zero would be exactly such a made-up shape) and for ``n < 2``,
    which is no grid at all. A missing, non-numeric, NaN or sub-one ``dte`` spans
    a ONE-day move - the narrowest honest width, never a crash.
    """
    if not legs or not isinstance(n, int) or n < 2:
        return None
    try:
        s = float(spot)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(s) or s <= 0:
        return None
    try:
        iv = float(atm_iv)                  # a numpy scalar is a real reading too
    except (TypeError, ValueError):
        iv = float("nan")
    if not math.isfinite(iv) or iv <= 0:
        iv = 0.20
    try:
        days = float(dte)
    except (TypeError, ValueError):
        days = 1.0
    days = max(int(days), 1) if math.isfinite(days) else 1
    move = _em.one_sigma(s, iv, days)        # s, iv and days are already usable
    lo, hi = s - width_moves * move, s + width_moves * move
    points = []
    try:
        # One malformed leg (no mark, a non-numeric strike or qty) must cost that
        # row its shape, never the whole scan it is drawn inside.
        strikes = [l["strike"] for l in _option_legs(legs) if l.get("strike") is not None]
        if strikes:
            lo, hi = min(lo, min(strikes) * 0.97), max(hi, max(strikes) * 1.03)
        lo = max(lo, 0.0)
        entry_cost = sum(_sign(l) * l["mark"] * l.get("qty", 1) for l in legs)
        front = _front_expiration(legs) if _needs_front_valuation(legs) else None
        vols = later_leg_vols(legs, s, front, now) if front is not None else None
        for i in range(n):
            x = lo + (hi - lo) * i / (n - 1)
            pnl = _pl_at(legs, entry_cost, x, front, vols) * _CONTRACT_MULT
            points.append([round(x, 2), round(pnl, 2)])
    except (KeyError, TypeError, ValueError):
        return None
    return points


_LONG_DELTA, _SHORT_DELTA = 0.55, 0.28


def _band_abs(band):
    """A caller's (lo, hi) short-delta band as ABSOLUTE, ordered floats, or None.

    ``compute.INCOME_PUT_DELTA`` is SIGNED (-0.25, -0.15) while the call band is
    positive, and ``nearest_by_delta`` works on ``abs`` - so normalising here is
    what stops a caller getting the sign or the order wrong. Anything unusable
    degrades to None, i.e. the legacy fixed target, never to a band of (0, 0)
    that would aim every short at the far wing.
    """
    try:
        lo, hi = (abs(float(band[0])), abs(float(band[1])))
    except (TypeError, ValueError, IndexError):
        return None
    lo, hi = min(lo, hi), max(lo, hi)
    return None if hi <= 0 else (lo, hi)


_DIRECTIONAL = [
    ("LONG_CALL",  "call", "long",  "bullish", "Long Call",  _LONG_DELTA),
    ("LONG_PUT",   "put",  "long",  "bearish", "Long Put",   _LONG_DELTA),
    ("SHORT_CALL", "call", "short", "bearish", "Short Call", _SHORT_DELTA),
    ("SHORT_PUT",  "put",  "short", "bullish", "Short Put",  _SHORT_DELTA),
]


def _front_exp(opts_by_exp):
    return min(opts_by_exp.items(), key=lambda kv: kv[1]["dte"]) if opts_by_exp else None


def _atm_strike(strikes, spot, prefer=()):
    """The listed strike nearest spot, or None for an empty ladder.

    An exact tie (spot midway between two strikes) goes first to a strike in
    ``prefer`` - the strikes BOTH option maps list, so a tie never lands on a strike
    one side does not offer - and then to the LOWER strike, so the choice never
    depends on set iteration order."""
    if not strikes:
        return None
    return min(strikes, key=lambda k: (abs(k - spot), k not in prefer, k))


def _listed_strikes(chain, map_key, exp):
    """The strikes the chain LISTS for expiration ``exp`` (``YYYY-MM-DD``) - the
    raw keys, before ``extract_options`` drops a strike with no delta. An
    at-the-money hole is judged on these: a strike missing only after that filter
    is a hole, one the chain never lists is just not on the ladder."""
    for exp_key, strikes in (chain.get(map_key) or {}).items():
        if exp_key.split(":")[0] == exp:
            return {float(k) for k in strikes}
    return set()


def _half_em(spot, atm_iv, dte):
    """Half the 1-sigma expected move to ``dte`` - the wing target (design doc).

    0.0 (no target) when the spot or the IV is unusable. A missing or NaN
    ``dte`` spans one day, as in :func:`payoff_curve` (until 2026-11-28 it
    raised or returned NaN, and a negative spot gave a negative target)."""
    d = _finite(dte)
    iv = _finite(atm_iv)
    move = _em.one_sigma(spot, max(iv, 0.0) if iv is not None else 0.0,
                         max(d, 1) if d is not None else 1)
    return move / 2.0 if move else 0.0


def _symmetric_wing(strikes, center, target):
    """A wing DISTANCE listed on BOTH sides of ``center``, nearest ``target``.

    Butterflies and condors are built symmetric on purpose: a broken wing is a
    different risk profile, and a ladder that happens to lack the mirror strike
    must not quietly produce one. None when no distance exists on both sides.
    """
    have = {round(k, 4) for k in strikes}
    c = round(center, 4)
    dists = [round(k - c, 4) for k in have if k > c and round(2 * c - k, 4) in have]
    return min(dists, key=lambda d: abs(d - target)) if dists else None


def _leg_from(leg_data, kind, side, exp):
    return {"kind": kind, "side": side, "strike": leg_data["strike"], "expiration": exp,
            "qty": 1, "mark": leg_data["mark"], "delta": leg_data["delta"],
            "theta": leg_data["theta"], "vega": leg_data["vega"],
            "gamma": leg_data["gamma"], "iv": leg_data["iv"],
            "bid": leg_data.get("bid"), "ask": leg_data.get("ask"),
            "volume": leg_data.get("volume"), "oi": leg_data.get("oi"),
            "div_yield": leg_data.get("div_yield") or 0.0}


def _dte_for(exp_str):
    try:
        return max(0, (_dt.date.fromisoformat(exp_str) - _dt.date.today()).days)
    except Exception:
        return 0


def _assemble(stype, family, label, bias, legs, symbol, spot, atm_iv):
    m = payoff_metrics(legs, spot, symbol)
    front_exp = _front_expiration(legs)
    dte = _dte_for(front_exp)
    # The row's own expiry, on the clock. None for an unreadable date, which
    # falls back to whole days inside.
    pop = pop_from_payoff(legs, spot, atm_iv, dte,
                          years=_years_to_expiry(front_exp))
    sk = "_".join("SH" if _is_stock(l) else str(l["strike"]) for l in legs)
    return {"id": f"{symbol}_{stype}_{front_exp}_{sk}",
            "symbol": symbol, "type": stype, "family": family,
            "strategy_label": label, "bias": bias, "legs": legs,
            "expiration": front_exp, "dte": dte,
            "pop_pct": pop, "underlying_price": spot,
            "timestamp": _dt.datetime.now().isoformat(), **m}


def build_directional(chain, symbol, spot, atm_iv, dte_min, dte_max,
                      put_band=None, call_band=None):
    """Single-leg directional candidates: long/short call and put.

    ``put_band`` / ``call_band`` are the caller's SHORT-delta bands, e.g.
    ``compute.INCOME_PUT_DELTA``. They do two things and nothing else:

    * **aim** a short at the band's MIDPOINT instead of the fixed
      ``_SHORT_DELTA``. Measured on the live XOM 2026-10-16 ladder, a $5-wide
      chain offering |delta| 0.131 / 0.218 / 0.328, the 0.28 target picked 0.328
      while the 0.15-0.25 band's midpoint picks 0.218 - a third less assignment
      risk on the same chain. The midpoint convention mirrors
      ``compute._COVERED_TARGET_DELTA``, so a band edit moves both.
    * **enforce the CEILING only.** A short whose |delta| lands above ``hi`` is
      dropped; one below ``lo`` is kept. That asymmetry is deliberate: "richer
      premium and more assignment than the window documents" is the harm, and
      escaping the band DOWNWARD is a thin credit that the delta-aware edge floor
      (``credit/width >= |delta| + EDGE_MARGIN``) and the credit floor already
      refuse. A symmetric drop would add a second gate that can only empty the
      board for a reason something else already covers.

    ⚠ **A band never touches the LONG legs.** It says where the caller is willing
    to SELL premium and nothing about where to buy it - a 0.20-delta long call is
    a lottery ticket, not the 0.55 directional bet this builder intends.

    No band (the default, and every caller before 2026-09-11) keeps the fixed
    ``_SHORT_DELTA`` target with no ceiling, so behaviour is unchanged.
    """
    out = []
    bands = {"put": _band_abs(put_band), "call": _band_abs(call_band)}
    by_kind = {k: extract_options(chain, k, dte_min, dte_max) for k in ("call", "put")}
    for stype, kind, side, bias, label, target in _DIRECTIONAL:
        fe = _front_exp(by_kind[kind])
        if not fe:
            continue
        exp, data = fe
        band = bands[kind] if side == "short" else None
        if band:
            target = (band[0] + band[1]) / 2.0
        leg_data = nearest_by_delta(data["strikes"], target)
        if not leg_data:
            continue
        if band and abs(leg_data.get("delta") or 0) > band[1]:
            continue    # richer than the band's ceiling - see the docstring
        legs = [_leg_from(leg_data, kind, side, exp)]
        out.append(_assemble(stype, "DIRECTIONAL", label, bias, legs, symbol, spot, atm_iv))
    return out


_DEBIT_BUY, _DEBIT_SELL = 0.60, 0.30


def build_debit_verticals(chain, symbol, spot, atm_iv, dte_min, dte_max):
    out = []
    for stype, kind, bias, label in [("BULL_CALL", "call", "bullish", "Call Debit Spread"),
                                      ("BEAR_PUT", "put", "bearish", "Put Debit Spread")]:
        fe = _front_exp(extract_options(chain, kind, dte_min, dte_max))
        if not fe:
            continue
        exp, data = fe
        buy = nearest_by_delta(data["strikes"], _DEBIT_BUY)
        sell = nearest_by_delta(data["strikes"], _DEBIT_SELL)
        if not buy or not sell or buy["strike"] == sell["strike"]:
            continue
        legs = [_leg_from(buy, kind, "long", exp), _leg_from(sell, kind, "short", exp)]
        out.append(_assemble(stype, "VERTICAL", label, bias, legs, symbol, spot, atm_iv))
    return out


def _short_target(band):
    return (band[0] + band[1]) / 2.0 if band else _SHORT_DELTA


def _front_pair(chain, dte_min, dte_max, min_front_dte=None):
    """(exp, call_strikes, put_strikes) for the nearest expiry both maps list at
    least ``_MIN_FRONT_DTE`` (7) days out - the floor is applied HERE, so every
    caller (straddles/strangles, butterflies/condors, share structures) gets it
    and none can forget it. A window whose ``dte_min`` is already higher keeps it.

    ``min_front_dte`` replaces the 7 for a caller that names its own floor: the
    Market Scanner's 0-DTE window (DTE 0..4) passes its window minimum. The
    Strategy Finder passes nothing and keeps 7 (operator decision 2026-09-13,
    left standing 2026-10-06).
    """
    floor = max(dte_min, _MIN_FRONT_DTE if min_front_dte is None else min_front_dte)
    calls = extract_options(chain, "call", floor, dte_max)
    puts = extract_options(chain, "put", floor, dte_max)
    common = sorted(set(calls) & set(puts), key=lambda e: calls[e]["dte"])
    if not common:
        return None
    e = common[0]
    return e, calls[e]["strikes"], puts[e]["strikes"]


def _front_atm(chain, exp, spot):
    """ATM for a single-expiry neutral structure: nearest the strikes either map
    lists for ``exp``, an exact tie preferring one both maps list."""
    lc = _listed_strikes(chain, "callExpDateMap", exp)
    lp = _listed_strikes(chain, "putExpDateMap", exp)
    return _atm_strike(lc | lp, spot, prefer=lc & lp)


# ``family`` is read in one place, ``strategy_scoring.q_breakeven_vs_em``: NEUTRAL
# (with two breakevens) rewards a WIDE profit zone, anything else rewards the
# nearest breakeven being CLOSE to spot. A short straddle/strangle wants the wide
# zone; a long one profits from a big move, so the move it needs should be small.
_STRADDLE_FAMILY = {"long": "VOLATILITY", "short": "NEUTRAL"}
# A standard long strangle buys ~0.25-0.35 delta wings. On the $5 test ladder at
# 30 DTE and the Finder's default bands that is PoP 34.5, against 17.7 buying the
# short strangle's 110C/90P - under the LONG profile's 30 bar.
_LONG_STRANGLE_DELTA = 0.30


def build_straddles_strangles(chain, symbol, spot, atm_iv, dte_min, dte_max,
                              put_band=None, call_band=None, min_front_dte=None):
    """Long/short straddle (ATM) and long/short strangle, on the nearest expiry at
    least ``_MIN_FRONT_DTE`` (7) days out, or ``min_front_dte`` when the caller
    names its own floor (see ``_front_pair``).

    The short strangle sells the out-of-the-money strikes nearest the short-delta
    bands' midpoints, and those bands' CEILING binds it alone - a straddle's shorts
    are ~0.50 delta by definition and applying it would delete the structure every
    time. The long strangle buys its OWN wings nearest ``_LONG_STRANGLE_DELTA``
    (0.30), whatever the bands say: a band says where you SELL premium, and buying
    the short strangle's ~0.15-delta strikes gave a PoP that never cleared
    the LONG profile's 30 bar. The two rows may sit on different strikes.
    """
    fp = _front_pair(chain, dte_min, dte_max, min_front_dte)
    if not fp:
        return []
    exp, cs, ps = fp
    out = []
    # The ATM over the strikes EITHER map LISTS, judged before extract_options'
    # delta filter: a strike with no delta on both sides would otherwise vanish
    # from both extracted maps and the builder would recentre. Recentring on the
    # next COMMON strike builds an off-centre "straddle" (a 0.30 call against a
    # -0.70 put); a hole at the money builds no straddle instead.
    k = _front_atm(chain, exp, spot)
    if k is not None and k in cs and k in ps:
        for stype, side, label in (("LONG_STRADDLE", "long", "Long Straddle"),
                                   ("SHORT_STRADDLE", "short", "Short Straddle")):
            legs = [_leg_from(cs[k], "call", side, exp), _leg_from(ps[k], "put", side, exp)]
            out.append(_assemble(stype, _STRADDLE_FAMILY[side], label, "neutral", legs,
                                 symbol, spot, atm_iv))
    cb, pb = _band_abs(call_band), _band_abs(put_band)
    otm_c = {s: v for s, v in cs.items() if s > spot}
    otm_p = {s: v for s, v in ps.items() if s < spot}
    wings = {"long": (nearest_by_delta(otm_c, _LONG_STRANGLE_DELTA),
                      nearest_by_delta(otm_p, _LONG_STRANGLE_DELTA)),
             "short": (nearest_by_delta(otm_c, _short_target(cb)),
                       nearest_by_delta(otm_p, _short_target(pb)))}
    for stype, side, label in (("LONG_STRANGLE", "long", "Long Strangle"),
                               ("SHORT_STRANGLE", "short", "Short Strangle")):
        c, p = wings[side]
        if c and p:
            if side == "short" and ((cb and abs(c["delta"]) > cb[1])
                                    or (pb and abs(p["delta"]) > pb[1])):
                continue
            legs = [_leg_from(c, "call", side, exp), _leg_from(p, "put", side, exp)]
            out.append(_assemble(stype, _STRADDLE_FAMILY[side], label, "neutral", legs,
                                 symbol, spot, atm_iv))
    return out


_LISTED_TOL = 5e-5   # half of _symmetric_wing's round(..., 4) step - see _listed


def _listed(strikes, target):
    """The listed strike KEY equal to ``target`` up to float error, else None.

    Strike keys are floats parsed from the chain while wing distances are rounded,
    so ``k - d`` on a fractional ladder need not hash to the listed key. The
    tolerance is set at HALF the 4-dp rounding step ``_symmetric_wing`` applies
    (5e-5) - a working choice, not a proven bound. Real listed strikes carry at
    most three decimals, so the 4-dp rounding is exact for them and the gap left is
    float error, far inside 5e-5; the margin only matters for a synthetic ladder
    with more decimals than any chain lists.
    """
    if not strikes:
        return None
    best = min(strikes, key=lambda x: abs(x - target))
    return best if abs(best - target) <= _LISTED_TOL else None


def _priced_inside(sig, key, wing):
    """True when ``sig[key]`` (per-contract dollars) is strictly between 0 and the
    wing's full value, ``wing * 100``.

    A long butterfly or condor is worth between 0 and its wing at expiry, so it
    must cost a DEBIT inside that range; an iron butterfly is the same payoff
    shifted down by its wing, so it must collect a CREDIT inside it. Mid marks on
    a wide market can put either outside: measured 95C 6.5 / 100C 4.1 x2 / 105C
    1.5 is a $20 credit for a long fly, which reported max loss 25.2, R:R 20.4, no
    breakevens and PoP 100 and ranked first. Outside the range the marks are
    wrong, not the trade good, so the row is not emitted.
    """
    v = sig.get(key)
    return (isinstance(v, (int, float)) and math.isfinite(v)
            and 0 < v < wing * _CONTRACT_MULT)


def build_butterflies_condors(chain, symbol, spot, atm_iv, dte_min, dte_max,
                              min_front_dte=None):
    """Call/put butterfly, iron butterfly (ATM body) and call/put condor, on the
    nearest expiry at least ``_MIN_FRONT_DTE`` (7) days out, or ``min_front_dte``
    when the caller names its own floor (see ``_front_pair``).

    Wings sit at the listed SYMMETRIC distance nearest half the 1-sigma expected
    move to the front expiry; a condor's shorts sit one wing either side of ATM and
    its longs two. All carry ``family="NEUTRAL"`` so ``q_breakeven_vs_em`` rewards a
    wide profit zone rather than a breakeven near spot.

    A long fly or condor not priced for a debit under its wing, and an iron
    butterfly not priced for a credit under its wing, is dropped (``_priced_inside``).
    So is one priced inside that range whose round-trip commission still leaves no
    positive max profit (``_can_profit``) - a fly bought just under its wing.
    """
    fp = _front_pair(chain, dte_min, dte_max, min_front_dte)
    if not fp:
        return []
    exp, cs, ps = fp
    both = set(cs) & set(ps)
    # ATM over the LISTED strikes, and it must survive extraction on BOTH sides -
    # see build_straddles_strangles. Recentring on a common strike after a hole at
    # the money built a 95/105/115 "neutral" butterfly.
    k = _front_atm(chain, exp, spot)
    if k is None or k not in both:
        return []
    dte = _dte_for(exp)
    d = _symmetric_wing(both, k, _half_em(spot, atm_iv, dte))
    if not d:
        return []
    lo, hi = _listed(both, k - d), _listed(both, k + d)
    if lo is None or hi is None:
        return []
    out = []

    def body(leg, qty):
        leg["qty"] = qty
        return leg

    for stype, kind, m, label in (("BUTTERFLY_CALL", "call", cs, "Call Butterfly"),
                                  ("BUTTERFLY_PUT", "put", ps, "Put Butterfly")):
        legs = [_leg_from(m[lo], kind, "long", exp), body(_leg_from(m[k], kind, "short", exp), 2),
                _leg_from(m[hi], kind, "long", exp)]
        fly = _assemble(stype, "NEUTRAL", label, "neutral", legs, symbol, spot, atm_iv)
        if _priced_inside(fly, "net_debit", d) and _can_profit(fly):
            out.append(fly)

    legs = [_leg_from(ps[lo], "put", "long", exp), _leg_from(ps[k], "put", "short", exp),
            _leg_from(cs[k], "call", "short", exp), _leg_from(cs[hi], "call", "long", exp)]
    iron = _assemble("IRON_BUTTERFLY", "NEUTRAL", "Iron Butterfly", "neutral", legs,
                     symbol, spot, atm_iv)
    if _priced_inside(iron, "net_credit", d) and _can_profit(iron):
        out.append(iron)

    lo2, hi2 = _listed(both, k - 2 * d), _listed(both, k + 2 * d)
    if lo2 is not None and hi2 is not None:
        for stype, kind, m, label in (("CONDOR_CALL", "call", cs, "Call Condor"),
                                      ("CONDOR_PUT", "put", ps, "Put Condor")):
            legs = [_leg_from(m[lo2], kind, "long", exp),
                    _leg_from(m[lo], kind, "short", exp),
                    _leg_from(m[hi], kind, "short", exp),
                    _leg_from(m[hi2], kind, "long", exp)]
            condor = _assemble(stype, "NEUTRAL", label, "neutral", legs, symbol, spot, atm_iv)
            if _priced_inside(condor, "net_debit", d) and _can_profit(condor):
                out.append(condor)
    return out


_CAL_BACK_OFFSET, _CAL_MIN_GAP = 28, 7
# The front leg sits at least a week out. ONE constant governs every group that
# takes it: calendars and diagonals (``build_calendars``), the share structures
# (covered call, protective put, collar), straddles and strangles, and butterflies,
# the iron butterfly and condors (the last three through ``_front_pair``). Only the
# single-leg directionals and the debit verticals keep the nearest expiry in the
# window. The page's default DTE window starts at 0, so "nearest expiry" was a 0-2
# DTE front: a calendar there can barely profit (measured call-calendar R:R -0.004
# at 0/28, 0.18 at 1/29, 0.55 at 7/35, and every such row was cut), a protective
# put hedging with a put that expires tomorrow showed a $110 max loss and passed
# the LONG gate, and a straddle, fly or condor on a daily-listing name was a
# same-day bet (operator decision 2026-09-13).
_MIN_FRONT_DTE = 7
_DIAG_SHORT_DELTA, _DIAG_LONG_DELTA = 0.30, 0.70
# The short front leg must sit inside this |delta| band. Out of the money alone let
# through a near-ATM short (spot 100.1 on a $5 ladder sold the 100P at -0.47) and,
# on a coarse ladder, a token 0.09-0.12 option that ranked above real diagonals.
_DIAG_SHORT_BAND = (0.15, 0.45)


def _can_profit(sig):
    """A structure whose best case is not a positive dollar figure is not a trade."""
    mp = sig.get("max_profit")
    return isinstance(mp, (int, float)) and math.isfinite(mp) and mp > 0


def _usable_iv(iv):
    """A chain IV (percent) that _front_value can price: finite and positive.
    Schwab's -999 sentinel, NaN and 0 are not."""
    try:
        v = float(iv)
    except (TypeError, ValueError):
        return False
    return math.isfinite(v) and v > 0


# A local strike step wider than max(10% of spot, $2.50) is a hole. A back month
# listing only 80 and 120 under a $100 stock passes both the grid check (80 is on
# a 40-wide grid) and the distance limit (20 points is inside that 40 step), so
# only a step limit refuses it. The $2.50 floor keeps low-priced chains whose
# normal spacing already exceeds 10% of spot: $0.50 or $1 under $10, and $2.50
# from $12.50 to $25, which a $1 floor refused.
_LADDER_MAX_STEP_FRAC, _LADDER_MAX_STEP_FLOOR = 0.10, 2.5


def _local_step(listed, spot):
    """The ladder's own spacing AT the money, or None when it has a hole there.

    A ladder has a hole at the money when the strike its OWN local spacing puts
    nearest spot is not listed. The spacing is read next to the money - the gap
    from the strike nearest spot to its immediate listed neighbours - never from
    the whole ladder, so a stray far strike (62.5 on a $5 ladder) cannot distort
    it. Also a hole: fewer than two strikes (no spacing to judge by), and a local
    step wider than max(10% of spot, $2.50) - see ``_LADDER_MAX_STEP_FRAC``.
    """
    strikes = sorted(listed)
    if len(strikes) < 2:
        return None
    origin = _atm_strike(listed, spot)
    i = strikes.index(origin)
    gaps = [abs(strikes[j] - origin) for j in (i - 1, i + 1) if 0 <= j < len(strikes)]
    step = round(min(gaps), 4)
    if step <= 0 or step > max(_LADDER_MAX_STEP_FRAC * spot, _LADDER_MAX_STEP_FLOOR):
        return None
    grid = origin + round((spot - origin) / step) * step
    return step if _listed(listed, grid) is not None else None


def _calendar_atm(front_listed, back_listed, spot):
    """The calendar strike from the two expiries' LISTED strikes, or None.

    Both ladders must be whole at the money (``_local_step``): a strike missing
    where either expiry's own spacing says it belongs is a hole, and recentring
    would build an off-centre calendar - on the front as much as on the back. Then
    the calendar sits at the nearest strike BOTH list, no further from spot than
    the wider of the two local steps. That is what lets a $1 weekly against a $5
    or $2.5 monthly (ladders that need not nest) build at 100 when spot is 102.
    """
    front_step = _local_step(front_listed, spot)
    back_step = _local_step(back_listed, spot)
    if front_step is None or back_step is None:
        return None
    k = _atm_strike(front_listed & back_listed, spot)
    if k is None or abs(k - spot) > max(front_step, back_step):
        return None
    return k


def _nearest_delta_strike(strikes, target):
    """The strike whose |delta| is nearest ``target``; a tie goes to the LOWER
    strike, so the choice never depends on dict order. None for no strikes."""
    if not strikes:
        return None
    return min(strikes, key=lambda s: (abs(abs(strikes[s]["delta"]) - target), s))


def _diagonal(kind, label, direction, f_exp, f, b_exp, b, symbol, spot, atm_iv):
    """The standard diagonal (the poor man's covered call and its put mirror):
    SELL the out-of-the-money front strike nearest 0.30 delta, among those inside
    ``_DIAG_SHORT_BAND`` (none inside: no diagonal), BUY the in-the-money back
    strike nearest 0.70 delta, both judged against SPOT.

    Skipped when the net debit reaches the strike width. With an AT-the-money short
    that rule could never pass for calls on a flat term structure - debit = width +
    (back time value - front time value) - and passed for puts only by the sign of
    the interest rate; the out-of-the-money short puts the spot-to-short distance
    inside the width, which is what the practitioner rule assumes. Also skipped
    when max profit is not positive.
    """
    lo, hi = _DIAG_SHORT_BAND
    otm = {s: leg for s, leg in f["strikes"].items()
           if (s - spot) * direction > 0 and lo <= abs(leg["delta"]) <= hi}
    itm = {s: leg for s, leg in b["strikes"].items() if (spot - s) * direction > 0}
    ks = _nearest_delta_strike(otm, _DIAG_SHORT_DELTA)
    kb = _nearest_delta_strike(itm, _DIAG_LONG_DELTA)
    if ks is None or kb is None:
        return None
    legs = [_leg_from(f["strikes"][ks], kind, "short", f_exp),
            _leg_from(b["strikes"][kb], kind, "long", b_exp)]
    if (legs[1]["mark"] - legs[0]["mark"]) >= abs(ks - kb):
        return None     # costs its width: no upside beyond rate carry
    diag = _assemble(f"DIAGONAL_{kind.upper()}", "DIRECTIONAL", f"{label} Diagonal",
                     "bullish" if direction > 0 else "bearish", legs, symbol, spot, atm_iv)
    return diag if _can_profit(diag) else None


def build_calendars(chain, symbol, spot, atm_iv, dte_min, dte_max):
    """Call/put calendar (short and long at the same ATM strike) and call/put
    diagonal (see ``_diagonal``), inside the scan's own DTE window.

    Front = nearest expiry at least ``_MIN_FRONT_DTE`` (7) days out; back = the
    expiry whose DTE is nearest front + 28 with at least 7 days between them. A
    candidate whose max profit is not a positive number is dropped. No second
    chain fetch: a window without two such expiries builds nothing, and the user
    widens DTE max for longer calendars.
    """
    out = []
    for kind, label, direction in (("call", "Call", 1), ("put", "Put", -1)):
        # A back leg without a usable IV cannot be priced at the front expiry
        # (_front_value raises on it), so it is never a candidate. The filter also
        # drops such strikes from the FRONT expiry, which is valued at intrinsic and
        # would not need one - deliberately conservative: a leg with no IV is a leg
        # whose quote is not trustworthy either.
        raw = extract_options(chain, kind, dte_min, dte_max)
        by_exp = {e: {**v, "strikes": {k: leg for k, leg in v["strikes"].items()
                                       if _usable_iv(leg.get("iv"))}}
                  for e, v in raw.items()}
        by_exp = {e: v for e, v in by_exp.items() if v["strikes"]}
        ordered = sorted(by_exp.items(), key=lambda kv: kv[1]["dte"])
        fronts = [(e, v) for e, v in ordered
                  if v["dte"] >= max(dte_min, _MIN_FRONT_DTE)]
        if not fronts:
            continue
        f_exp, f = fronts[0]
        backs = [(e, v) for e, v in ordered if v["dte"] - f["dte"] >= _CAL_MIN_GAP]
        if not backs:
            continue
        b_exp, b = min(backs, key=lambda kv: abs(kv[1]["dte"] - (f["dte"] + _CAL_BACK_OFFSET)))
        # The strike is judged on what the chain LISTS (see _calendar_atm), before
        # the delta and IV filters, and must survive those filters in both
        # expiries. A listed ATM dropped for a missing delta or an unusable IV is a
        # hole: judging after the filters would let a sentinel-IV ATM on BOTH
        # expiries silently recentre. The diagonal does not use this strike.
        map_key = "callExpDateMap" if kind == "call" else "putExpDateMap"
        k = _calendar_atm(_listed_strikes(chain, map_key, f_exp),
                          _listed_strikes(chain, map_key, b_exp), spot)
        if k is not None and k in f["strikes"] and k in b["strikes"]:
            legs = [_leg_from(f["strikes"][k], kind, "short", f_exp),
                    _leg_from(b["strikes"][k], kind, "long", b_exp)]
            cal = _assemble(f"CALENDAR_{kind.upper()}", "NEUTRAL", f"{label} Calendar",
                            "neutral", legs, symbol, spot, atm_iv)
            if _can_profit(cal):
                out.append(cal)
        diag = _diagonal(kind, label, direction, f_exp, f, b_exp, b, symbol, spot, atm_iv)
        if diag is not None:
            out.append(diag)
    return out


# A ratio backspread sells ONE option near the money and buys TWO further out,
# same expiry: long volatility with a direction. The deltas are the practitioner
# shape (docs/plans/2026-09-11-options-strategy-playbook.md, "Backspread") - a
# short near 0.50 funds two longs near 0.30.
_BACK_SHORT_DELTA, _BACK_LONG_DELTA = 0.50, 0.30
# The most a backspread may COST, as a fraction of its strike distance, when the
# caller names no cap. It is normally entered for a credit or close to even.
_BACK_MAX_DEBIT_FRAC = 0.25


BACKSPREAD_TYPES = ("CALL_BACKSPREAD", "PUT_BACKSPREAD")


def finish_backspread(sig):
    """Set the two fields a backspread row needs that ``_assemble`` cannot know.
    In place; returns ``sig``. ``build_backspreads`` applies it, and so does
    anything else that assembles a backspread from legs (the Calculator's Rate
    my trade), so the same trade reads the same wherever it was built.

    * ``capital`` becomes the max loss. ``payoff_metrics`` gives any row it
      flags unbounded a margin proxy, and a call backspread is flagged - for
      its PROFIT. Its loss is bounded on both sides. Left alone on a row whose
      loss really is unbounded.
    * ``target_breakeven`` is the FAR breakeven, past the long strike: the one
      the trade is for. Taken for a credit there is a second, beside the short
      strike, and that one is where the LOSS zone begins - see
      ``strategy_scoring.q_breakeven_vs_em``, which would otherwise reward the
      trade for sitting next to its own loss.
    """
    if not sig.get("unbounded_loss"):
        sig["capital"] = sig.get("max_loss")
    bes = sig.get("breakevens") or []
    kinds = {l.get("kind") for l in _option_legs(sig.get("legs") or [])}
    if bes and len(kinds) == 1:
        sig["target_breakeven"] = max(bes) if kinds == {"call"} else min(bes)
    return sig


def _backspread_priced(sig, width, max_debit_frac):
    """True when a 1x2 backspread's net is a credit under its strike distance, a
    debit no more than ``max_debit_frac`` of it, or even money.

    The short option is worth at most the strike distance more than ONE long, so
    on real quotes the credit is always under the distance. A credit at or over
    it is a bad mark, not a good trade - the reading ``_priced_inside`` refuses
    for a butterfly, and for the same reason: outside the range the marks are
    wrong.
    """
    cap = width * _CONTRACT_MULT
    credit, debit = sig.get("net_credit"), sig.get("net_debit")
    if credit is not None:
        return (isinstance(credit, (int, float)) and math.isfinite(credit)
                and 0 < credit < cap)
    if debit is not None:
        return (isinstance(debit, (int, float)) and math.isfinite(debit)
                and debit <= max_debit_frac * cap)
    return True


def build_backspreads(chain, symbol, spot, atm_iv, dte_min, dte_max,
                      max_debit_frac=None):
    """Call and put ratio backspread on the nearest expiry in the window.

    Short one option nearest ``_BACK_SHORT_DELTA`` (0.50), long two of the same
    kind nearest ``_BACK_LONG_DELTA`` (0.30) among the strikes BEYOND the short
    (higher for calls, lower for puts). The call version profits from a large
    rise and the put version from a large fall; the worst case is the underlying
    finishing AT the long strike, where the short option is worth the whole
    strike distance and the two longs nothing.

    Not built when the chain lists no strike beyond the short, or when the net
    is not priced as a backspread can be (``_backspread_priced``;
    ``max_debit_frac`` defaults to ``_BACK_MAX_DEBIT_FRAC``). Each row is
    finished by :func:`finish_backspread` (its capital and the breakeven it is
    scored on).
    """
    cap = _BACK_MAX_DEBIT_FRAC if max_debit_frac is None else max_debit_frac
    out = []
    for stype, kind, bias, label in (
            ("CALL_BACKSPREAD", "call", "bullish", "Call Backspread"),
            ("PUT_BACKSPREAD", "put", "bearish", "Put Backspread")):
        fe = _front_exp(extract_options(chain, kind, dte_min, dte_max))
        if not fe:
            continue
        exp, data = fe
        short = nearest_by_delta(data["strikes"], _BACK_SHORT_DELTA)
        if not short:
            continue
        beyond = {k: v for k, v in data["strikes"].items()
                  if (k > short["strike"] if kind == "call" else k < short["strike"])}
        long_ = nearest_by_delta(beyond, _BACK_LONG_DELTA)
        if not long_:
            continue
        width = abs(long_["strike"] - short["strike"])
        bought = _leg_from(long_, kind, "long", exp)
        bought["qty"] = 2
        legs = [_leg_from(short, kind, "short", exp), bought]
        sig = _assemble(stype, "VOLATILITY", label, bias, legs, symbol, spot, atm_iv)
        if not _backspread_priced(sig, width, cap):
            continue
        out.append(finish_backspread(sig))
    return out


# The protective put and collar buy a real hedge. Under 0.10 delta the "hedge" is
# a lottery ticket and the position is bare stock; a collar selling a call under
# 0.05 delta is a protective put with a token credit attached.
_PROTECTIVE_PUT_DELTA, _MIN_HEDGE_PUT_DELTA, _MIN_COLLAR_CALL_DELTA = 0.25, 0.10, 0.05


def _stock_leg(spot):
    """One 100-share lot at spot (the Calculator's D4 share-leg convention)."""
    return {"kind": _oc.STOCK_KIND, "side": "long", "strike": None, "expiration": None,
            "qty": 1, "mark": float(spot), "delta": 1.0, "theta": 0.0, "vega": 0.0,
            "gamma": 0.0, "iv": 0.0}


def build_stock_structures(chain, symbol, spot, atm_iv, dte_min, dte_max,
                           put_band=None, call_band=None):
    """Covered call, protective put and collar, each on one 100-share lot bought at
    spot, on the nearest expiry at least ``_MIN_FRONT_DTE`` (7) days out.

    The short call is the out-of-the-money call nearest the call band's midpoint and
    obeys its CEILING. The long put is the out-of-the-money put nearest
    ``_PROTECTIVE_PUT_DELTA`` (0.25) and ignores ``put_band``, which is accepted for
    signature symmetry only: a band says where you SELL premium, and borrowed for a
    hedge it bought a 0.08-delta lottery ticket. A hedge under
    ``_MIN_HEDGE_PUT_DELTA`` builds neither the protective put nor the collar, and a
    collar whose call is under ``_MIN_COLLAR_CALL_DELTA`` is not built - both are
    essentially bare stock (or a bare protective put) under another name.

    ⚠ ``COVERED_CALL`` here is the WHOLE position, as in the Calculator - the paper
    account's ``COVERED_CALL`` is the option leg alone, so this row gets no Paper
    button.
    """
    fp = _front_pair(chain, dte_min, dte_max)     # applies the _MIN_FRONT_DTE floor
    if not fp:
        return []
    exp, cs, ps = fp
    cb = _band_abs(call_band)
    c = nearest_by_delta({s: v for s, v in cs.items() if s > spot}, _short_target(cb))
    if c and cb and abs(c["delta"]) > cb[1]:
        c = None
    p = nearest_by_delta({s: v for s, v in ps.items() if s < spot}, _PROTECTIVE_PUT_DELTA)
    if p and abs(p["delta"]) < _MIN_HEDGE_PUT_DELTA:
        p = None
    out = []
    if c:
        legs = [_stock_leg(spot), _leg_from(c, "call", "short", exp)]
        out.append(_assemble("COVERED_CALL", "DIRECTIONAL", "Covered Call", "bullish",
                             legs, symbol, spot, atm_iv))
    if p:
        legs = [_stock_leg(spot), _leg_from(p, "put", "long", exp)]
        out.append(_assemble("PROTECTIVE_PUT", "DIRECTIONAL", "Protective Put", "bullish",
                             legs, symbol, spot, atm_iv))
    if c and p and abs(c["delta"]) >= _MIN_COLLAR_CALL_DELTA:
        legs = [_stock_leg(spot), _leg_from(c, "call", "short", exp),
                _leg_from(p, "put", "long", exp)]
        out.append(_assemble("COLLAR", "DIRECTIONAL", "Collar", "bullish",
                             legs, symbol, spot, atm_iv))
    return out


# The build groups that take the caller's DTE window as it is, in the order the
# Strategy Finder lists them: (group, builder name, takes the short-delta bands).
# The other three groups are built by the caller from inputs this module does not
# hold - DIRECTIONAL and the debit half of VERTICAL from the bands alone, the
# credit half and NEUTRAL from ``scanner_engine.screen_spreads``.
_WINDOW_GROUPS = (("STRADDLE", "build_straddles_strangles", True),
                  ("BUTTERFLY", "build_butterflies_condors", False),
                  ("CALENDAR", "build_calendars", False),
                  ("STOCK", "build_stock_structures", True),
                  ("RATIO", "build_backspreads", False))
WINDOW_GROUPS = tuple(group for group, _name, _banded in _WINDOW_GROUPS)


def build_groups(chain, symbol, spot, atm_iv, dte_min, dte_max, groups, bands=None):
    """``[(group, candidates)]`` for each window build group in ``groups``, in
    :data:`WINDOW_GROUPS` order. A group this module does not own is ignored.

    ``bands`` is ``{"put_band": ..., "call_band": ...}`` and reaches only the
    builders that sell an out-of-the-money option. The builder is looked up by
    name WHEN CALLED, so a test that replaces one on the module is honoured.
    """
    out = []
    for group, name, banded in _WINDOW_GROUPS:
        if group in groups:
            kw = dict(bands or {}) if banded else {}
            out.append((group, globals()[name](chain, symbol, spot, atm_iv,
                                               dte_min, dte_max, **kw)))
    return out


def _credit_leg(kind, side, strike, mark, src, delta_key=None, carry_liq=False,
                liq_keys=("bid", "ask", "volume")):
    """Build a normalized leg from a credit-spread source dict (greeks default 0).

    When ``carry_liq`` is set (a SHORT leg — the one whose liquidity the source
    dict describes), copy the source dict's liquidity fields (``liq_keys``, in the
    normalized leg's ``bid``/``ask``/``volume`` order) onto the leg when present so
    ``q_liq`` can gate on real liquidity. ``liq_keys`` lets the CALL-short leg of an
    iron condor pull the call-side fields (``call_bid``/``call_ask``/``call_volume``)
    while the put-short uses the top-level put-side ones. Missing values (and long
    legs) stay absent so ``norm_liquidity`` degrades to a neutral 50 rather than
    false-failing — do NOT fabricate.
    """
    leg = {"kind": kind, "side": side, "strike": strike,
           "expiration": src.get("expiration"), "qty": 1, "mark": mark or 0,
           "delta": src.get(delta_key, 0) or 0 if delta_key else 0,
           "theta": 0, "vega": 0, "gamma": 0, "iv": 0}
    if carry_liq:
        for leg_field, src_key in zip(("bid", "ask", "volume"), liq_keys):
            if src.get(src_key) is not None:
                leg[leg_field] = src[src_key]
    return leg


def _normalize_credit(sig, family, label, bias, legs, source_breakevens):
    """Fill the full normalized contract for an adapted credit structure.

    Structural keys (breakevens/capital/rr/net_delta/net_gamma) are computed
    from the reconstructed legs via payoff_metrics; the source dict's
    authoritative economics (credit -> net_credit/max_profit, max_loss) and any
    real source greeks (net_delta/net_theta/net_vega, converted to POSITION sign - see
    ``shared.structures.position_greek``) and pop_pct then RE-OVERRIDE so they
    win over the leg-reconstructed zeros.

    ``source_breakevens`` are the structure-derived breakevens (short_strike
    -/+ credit). When the reconstructed legs have NO usable marks (all marks
    <= 0 -> payoff_metrics would see a zero-cost spread and produce garbage
    breakevens/capital/rr), the structural economics fall back to these
    source-derived values instead. Production IC/spread dicts always carry
    marks, so the marks-present path (computed from legs) is the normal one.

    UNITS + COMMISSION: the source ``credit`` / ``max_loss`` are PER-SHARE
    dollars; they are scaled to per-CONTRACT dollars (x100) here so credit
    families report on the SAME scale as the natively-built directional/debit
    families. Round-trip (open+close) commission is then folded in — subtracted
    from max_profit, added to max_loss — and ``capital`` is set = the (dollar,
    commission-inclusive) max_loss (a defined-risk credit spread risks exactly
    its max loss; the old per-share ``capital`` was a latent unit bug).
    """
    symbol = sig.get("symbol")
    credit = sig.get("credit")
    max_loss = sig.get("max_loss")
    spot = sig.get("underlying_price") or 0
    m = payoff_metrics(legs, spot, symbol)

    # Round-trip commission (per-contract dollars), same scale as the x100 economics.
    comm = _cm.round_trip_commission(legs, symbol, 1)

    # Authoritative source economics -> per-contract dollars, net of commission.
    credit_d = (credit * _CONTRACT_MULT) if isinstance(credit, (int, float)) else None
    max_loss_d = (max_loss * _CONTRACT_MULT) if isinstance(max_loss, (int, float)) else None
    net_credit = round(credit_d, 2) if credit_d is not None else None
    max_profit = round(credit_d - comm, 2) if credit_d is not None else None
    max_loss_net = round(max_loss_d + comm, 2) if max_loss_d is not None else None
    capital_net = max_loss_net   # defined-risk: capital == (dollar) max loss
    rr_net = (round(max_profit / max_loss_net, 3)
              if (max_profit and max_loss_net) else None)

    has_marks = any((l.get("mark") or 0) > 0 for l in legs)
    if not has_marks:
        # Override the marks-derived structural economics with source-derived ones.
        m = dict(m)
        m["breakevens"] = [round(b, 2) for b in source_breakevens]

    out = dict(sig)            # preserve source fields
    out.update(m)              # structural keys from the legs (or source fallback)
    out.update({
        "family": family, "strategy_label": label, "bias": bias, "legs": legs,
        "net_credit": net_credit, "net_debit": None,
        "max_profit": max_profit, "max_loss": max_loss_net,
        "capital": capital_net, "rr": rr_net, "commission": comm,
        # Defined risk, declared from the AUTHORITATIVE source economics — not
        # from the reconstructed legs. All three flags must be normalized here
        # together: a consumer that reads a side flag first (the webgui's max-loss
        # cell does) would let a leg-derived True outrank the `unbounded` False.
        "unbounded": False, "unbounded_profit": False, "unbounded_loss": False,
        "timestamp": sig.get("timestamp") or _dt.datetime.now().isoformat(),
    })
    # Keep the authoritative source PoP where present (don't let leg=0 clobber).
    if sig.get("pop_pct") is not None:
        out["pop_pct"] = sig["pop_pct"]
    # The source greeks win over the legs' zeros too - but CONVERTED. The
    # scanner writes ``net_theta``/``net_vega`` as short-minus-long (a credit
    # spread's vega POSITIVE), while this contract is position-signed like every
    # natively built family beside it in the Finder's one ranked table. Copied
    # straight across, ``shared.vol_gate`` read every credit spread and iron
    # condor as LONG premium and never applied the floor (the 2026-09-14 Income
    # board was two IREN put spreads at IV rank 2.3), and ``fit_vol`` rewarded
    # selling cheap volatility. The explicit position fields are stamped too, so
    # ``paper_trader`` - which gets both raw scanner rows and these - never has to
    # guess which convention it was handed.
    #
    # Delta has the other half of the problem. The reconstructed legs carry the
    # short leg's delta and 0 on every long leg (0 on all four of an IC's), so
    # the legs' ``net_delta`` ignored the long leg that offsets the short:
    # measured on prod's Income boards it overstated the position 3-24x (IREN
    # 38/37 PCS 0.246 against 0.032) and inflated ``fit_directional`` for credit
    # spreads ranked beside leg-exact native families. A raw row has no
    # ``net_delta``, so only the explicit ``entry_net_delta_position`` can win
    # here; without one the legs' reading stands, as before.
    for greek in ("delta", "theta", "vega"):
        pos = _structures.position_greek(sig, greek)
        if pos is not None:
            out[f"net_{greek}"] = pos
            out[f"entry_net_{greek}_position"] = pos
    return out


def adapt_credit_spread(sig):
    """Adapt a screen_spreads PCS/CCS dict into the normalized signal shape.

    Preserves every source field; adds the full normalized contract
    (legs/family/strategy_label/bias/breakevens/capital/rr/net_* /timestamp).
    PCS -> bullish, CCS -> bearish; source economics stay authoritative.
    """
    is_pcs = sig.get("type") == "PCS"
    kind = "put" if is_pcs else "call"
    bias = "bullish" if is_pcs else "bearish"
    label = "Put Credit Spread" if is_pcs else "Call Credit Spread"
    legs = [
        _credit_leg(kind, "short", sig.get("short_strike"), sig.get("short_mark"),
                    sig, delta_key="short_delta", carry_liq=True),
        _credit_leg(kind, "long", sig.get("long_strike"), sig.get("long_mark"), sig),
    ]
    # PCS breakeven = short - credit (below); CCS = short + credit (above).
    short_k = sig.get("short_strike") or 0
    credit = sig.get("credit") or 0
    src_be = [short_k - credit] if is_pcs else [short_k + credit]
    return _normalize_credit(sig, "VERTICAL", label, bias, legs, src_be)


def adapt_iron_condor(sig):
    """Adapt a build_iron_condors IC dict into the normalized signal shape.

    Put side = short_strike / long_strike; call side = call_short / call_long.
    """
    legs = [
        _credit_leg("put", "short", sig.get("short_strike"), sig.get("short_mark"), sig,
                    carry_liq=True),
        _credit_leg("put", "long", sig.get("long_strike"), sig.get("long_mark"), sig),
        _credit_leg("call", "short", sig.get("call_short"), sig.get("call_short_mark"), sig,
                    carry_liq=True, liq_keys=("call_bid", "call_ask", "call_volume")),
        _credit_leg("call", "long", sig.get("call_long"), sig.get("call_long_mark"), sig),
    ]
    # IC breakevens: put_short - credit (lower) and call_short + credit (upper).
    credit = sig.get("credit") or 0
    src_be = [(sig.get("short_strike") or 0) - credit,
              (sig.get("call_short") or 0) + credit]
    return _normalize_credit(sig, "NEUTRAL", "Iron Condor", "neutral", legs, src_be)
