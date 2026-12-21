"""
options_calculator.py - Black-Scholes Calculation Engine
Version: 1.0.0
Last Updated: 2026-04-07

Pure calculation module for option pricing, Greeks, spread summaries,
and P&L projection. No GUI dependencies.

Uses only stdlib math and datetime - no numpy, scipy, or external deps.

Version 1.0.0 Changes:
- Initial implementation
- Black-Scholes pricing and delta
- Spread summary metrics (credit, max P/L, breakevens, PoP)
- P&L grid generation for visualization
"""

import math
import logging
from datetime import datetime, timedelta

log = logging.getLogger("scanner")

UNLIMITED = 999999  # placeholder for unlimited risk/reward in single-leg strategies

# Single source of truth for the risk-free rate used across the pricing/PoP stack
# (this module, the options simulator, and services/options_svc compute.calc_iv).
# STATIC ASSUMPTION — a fixed short-term Treasury proxy, NOT sourced live. For the
# short-dated retail options this tool prices, r is a second-order input; a live
# curve is out of scope. Import this everywhere rather than re-typing the literal
# (previously it drifted: calculator 0.045 vs simulator 0.04).
RISK_FREE_RATE = 0.045

# Expiry settlement convention — options stop trading at the 4:00pm ET close. The
# time-to-expiry helper below (and services/options_svc compute) both settle to
# 16:00 US/Eastern so the calculator and the simulator compute an IDENTICAL T.
EXPIRY_CLOSE_HOUR_ET = 16  # 4:00pm ET

# The zone a TZ-NAIVE wall-clock is understood to be in. Every naive producer in
# this project is CENTRAL: options_simulator/data.py builds its price-history
# index with .tz_convert("America/Chicago").tz_localize(None) ("project-wide
# convention"), and `as_of=datetime.now()` is host-local on the CT deployment
# box. Settling a naive ref against a naive 16:00 measured to 16:00 CT = 17:00
# ET -- an hour past the real close -- so Replay/IV-shock carried T + 1h on every
# bar and showed live time value on already-dead options. (Corrected 2026-08-20;
# the pre-C6 `hour=15` had been right for CT input all along.)
NAIVE_WALLCLOCK_TZ = "America/Chicago"

# DIVIDEND-YIELD ASSUMPTION (q = 0 by default): every Black-Scholes routine here
# assumes a ZERO continuous dividend yield unless told otherwise. That slightly
# OVERSTATES call value and UNDERSTATES put value for dividend-paying names
# (SPX/SPY carry ~1.3% annualized), growing with T - acceptable for the
# short-dated structures most of this tool prices.
#
# ``bs_price`` and ``implied_vol`` take an optional ``q`` (Black-Scholes-Merton)
# since 2026-10-03. ONE caller passes it: the Strategy Finder's valuation of a
# later-expiring leg (``strategy_scanner.later_leg_vols`` / ``_front_value``),
# where the gap between two expirations is long enough for the dividend to
# matter (audit AC-07). Every other caller leaves it at the default, and with
# ``q = 0.0`` each formula below is the exact expression it was before.


def expiry_time_to_years(ref_dt, expiry_date):
    """Years from ``ref_dt`` to the expiry's 4:00pm ET close (/365, never negative).

    Settles at ``EXPIRY_CLOSE_HOUR_ET`` (16:00 US/Eastern) so this matches the
    calculator's canonical ``services/options_svc/compute.time_to_expiry_years``
    convention — both tools then produce an IDENTICAL time-to-expiry, which
    matters most at 0DTE where T is acutely sensitive to the settlement hour.

    ``ref_dt`` may be tz-aware or tz-naive. Either way there is exactly ONE
    settlement instant -- 16:00 America/New_York on the expiry date. A naive
    ``ref_dt`` is localized to :data:`NAIVE_WALLCLOCK_TZ` (Central, the project's
    naive convention) rather than compared against a naive settlement, so the two
    branches return an identical T for the same instant. A naive 15:00 is
    therefore exactly the close, and 15:30 is past it.
    """
    import datetime as _dt
    from zoneinfo import ZoneInfo as _ZoneInfo

    settlement = _dt.datetime(expiry_date.year, expiry_date.month,
                              expiry_date.day, EXPIRY_CLOSE_HOUR_ET, 0, 0,
                              tzinfo=_ZoneInfo("America/New_York"))
    if getattr(ref_dt, "tzinfo", None) is None:
        ref_dt = ref_dt.replace(tzinfo=_ZoneInfo(NAIVE_WALLCLOCK_TZ))
    # Subtract in UTC. Two datetimes that carry the SAME timezone object are
    # subtracted on the wall clock in Python, which ignores a daylight-saving
    # change between them: a reference time given in New York came out an hour
    # off across one (audit AC-06).
    utc = _dt.timezone.utc
    seconds = (settlement.astimezone(utc) - ref_dt.astimezone(utc)).total_seconds()
    return max(seconds, 0.0) / (365.0 * 86400.0)

#############################################
# NORMAL DISTRIBUTION HELPERS
#############################################

def norm_cdf(x):
    """
    Cumulative distribution function for the standard normal distribution.
    Uses stdlib math.erfc (Abramowitz & Stegun rational approximation
    under the hood). No scipy dependency.
    """
    return 0.5 * math.erfc(-x / math.sqrt(2.0))


def norm_pdf(x):
    """Standard normal probability density function."""
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


#############################################
# BLACK-SCHOLES PRICING
#############################################

def _d1_d2(S, K, T, r, sigma, q=0.0):
    """Compute d1 and d2 for the Black-Scholes(-Merton) formula.

    ``q`` is a continuous dividend yield; the default 0.0 is the plain
    Black-Scholes drift - see the module-level DIVIDEND-YIELD ASSUMPTION note.
    """
    sqrt_T = math.sqrt(T)
    d1 = (math.log(S / K) + (r - q + 0.5 * sigma * sigma) * T) / (sigma * sqrt_T)
    d2 = d1 - sigma * sqrt_T
    return d1, d2


def bs_price(S, K, T, r, sigma, option_type, q=0.0):
    """
    Black-Scholes option price (Black-Scholes-Merton when ``q`` is given).

    Parameters:
        S          - Current spot price
        K          - Strike price
        T          - Time to expiration in years
        r          - Risk-free interest rate (annualized)
        sigma      - Implied volatility (annualized)
        option_type - 'call' or 'put'

        q          - Continuous dividend yield (annualized); default 0.0

    With the default ``q = 0`` this slightly overstates call value and
    understates put value for dividend-paying underlyings (e.g. SPX/SPY ~1.3%),
    the error growing with T; acceptable for the short-dated retail options
    here. See the module-level DIVIDEND-YIELD ASSUMPTION note.

    Returns intrinsic value when T <= 0 (at or past expiration).
    """
    option_type = option_type.lower()
    if T <= 0:
        if option_type == "call":
            return max(S - K, 0.0)
        else:
            return max(K - S, 0.0)
    if S <= 0:
        # The S -> 0+ limit: a call is worthless, a put is the discounted
        # strike. log(S / K) is undefined here, and a grid that scans from zero
        # (a net short put) reaches it with time left on a later leg.
        return 0.0 if option_type == "call" else K * math.exp(-r * T)

    d1, d2 = _d1_d2(S, K, T, r, sigma, q)
    carry = math.exp(-q * T)            # exactly 1.0 at q = 0

    if option_type == "call":
        return S * carry * norm_cdf(d1) - K * math.exp(-r * T) * norm_cdf(d2)
    else:
        return K * math.exp(-r * T) * norm_cdf(-d2) - S * carry * norm_cdf(-d1)


def implied_vol(price, S, K, T, r, option_type, lo=1e-4, hi=5.0, iters=100, q=0.0):
    """
    Implied volatility back-solved from an option price via bisection on bs_price.

    bs_price is monotonically increasing in sigma, so bisection is robust and
    needs no derivative. ToS-style: pass an *intraday* T (e.g. hours-to-close/365)
    and the option *mark* to reproduce the broker's displayed IV at 0DTE.

    Returns None (rather than a misleading number) when the price carries no
    implied time value: non-positive price/spot/strike, T <= 0 (expired), a price
    at or below intrinsic, or a price unreachable within [lo, hi].
    """
    option_type = option_type.lower()
    if (price is None or price <= 0 or T is None or T <= 0
            or S is None or S <= 0 or K is None or K <= 0):
        return None
    # A NaN passes every comparison above (they are all False), and then every
    # ``bs_price(...) < price`` in the bisection is False too, so the search
    # walks to its floor and returns 0.0001 as if it were a volatility.
    try:
        if not all(math.isfinite(x) for x in (price, S, K, T, r, q)):
            return None
    except TypeError:
        return None
    intrinsic = max(S - K, 0.0) if option_type == "call" else max(K - S, 0.0)
    if price <= intrinsic + 1e-9:
        return None
    # Price must be bracketed by [bs_price(lo), bs_price(hi)] for bisection.
    if bs_price(S, K, T, r, hi, option_type, q) < price:
        return None
    a, b = lo, hi
    for _ in range(iters):
        mid = 0.5 * (a + b)
        if bs_price(S, K, T, r, mid, option_type, q) < price:
            a = mid
        else:
            b = mid
    return 0.5 * (a + b)


def bs_delta(S, K, T, r, sigma, option_type):
    """
    Black-Scholes delta.

    Parameters:
        S          - Current spot price
        K          - Strike price
        T          - Time to expiration in years
        r          - Risk-free interest rate (annualized)
        sigma      - Implied volatility (annualized)
        option_type - 'call' or 'put'

    Returns 1/-1 or 0 at expiration depending on moneyness.
    """
    option_type = option_type.lower()
    if T <= 0:
        if option_type == "call":
            return 1.0 if S > K else 0.0
        else:
            return -1.0 if S < K else 0.0

    d1, _ = _d1_d2(S, K, T, r, sigma)

    if option_type == "call":
        return norm_cdf(d1)
    else:
        return norm_cdf(d1) - 1.0


def bs_charm(S, K, T, r, sigma, option_type):
    """
    Black-Scholes charm (delta decay: d(delta)/d(time)).

    Measures how delta changes as time passes. Positive charm means
    delta is increasing; negative means delta is decreasing.

    Parameters:
        S          - Current spot price
        K          - Strike price
        T          - Time to expiration in years (must be > 0)
        r          - Risk-free interest rate (annualized)
        sigma      - Implied volatility (annualized)
        option_type - 'call' or 'put'

    Returns 0.0 at or past expiration.
    """
    option_type = option_type.lower()
    if T <= 0 or sigma <= 0:
        return 0.0

    d1, d2 = _d1_d2(S, K, T, r, sigma)
    sqrt_T = math.sqrt(T)
    pdf_d1 = norm_pdf(d1)

    charm_call = -pdf_d1 * (2.0 * r * T - d2 * sigma * sqrt_T) / (2.0 * T * sigma * sqrt_T)

    # With no dividend yield, put delta = call delta - 1. That -1 is a CONSTANT,
    # so it contributes nothing to d(delta)/d(time): put charm == call charm.
    # (A `+ r*exp(-r*T)` term here would be a forward-delta/Black-model artifact
    # -- it biased every put strike by +0.0449 at r=4.5%, T=30d, until 2026-08-20.)
    return charm_call


def bs_vanna(S, K, T, r, sigma, option_type="call"):
    """
    Black-Scholes vanna (d(delta)/d(sigma) = d(vega)/d(S)).

    Measures how delta changes per unit change in implied volatility.
    Scaled to **per 1 vol-point** (divides analytical vanna by 100) so callers
    can multiply by raw IV deltas in percent without extra scaling.

    Same value for calls and puts. Returns 0.0 at/past expiration and for
    non-positive sigma.

    Parameters:
        S          - Current spot price
        K          - Strike price
        T          - Time to expiration in years (must be > 0)
        r          - Risk-free interest rate (annualized)
        sigma      - Implied volatility (annualized)
        option_type - 'call' or 'put' (ignored — vanna is symmetric)
    """
    if T <= 0 or sigma <= 0:
        return 0.0

    d1, d2 = _d1_d2(S, K, T, r, sigma)
    return -norm_pdf(d1) * d2 / sigma / 100.0


def bs_gamma(S, K, T, r, sigma, option_type="call"):
    """
    Black-Scholes gamma (d²V/dS²).

    Parameters:
        S          - Current spot price
        K          - Strike price
        T          - Time to expiration in years (must be > 0)
        r          - Risk-free interest rate (annualized)
        sigma      - Implied volatility (annualized)
        option_type - 'call' or 'put' (ignored — gamma is symmetric for both)

    Returns 0.0 at or past expiration and for non-positive sigma.
    """
    if T <= 0 or sigma <= 0:
        return 0.0

    d1, _ = _d1_d2(S, K, T, r, sigma)
    return norm_pdf(d1) / (S * sigma * math.sqrt(T))


#############################################
# EXTENDED GREEKS (options simulator)
#
# These accept scalar or numpy-array S/K. They mirror the
# (S, K, T, r, sigma, option_type) convention of the stdlib
# helpers above and use numpy/scipy internally so the simulator
# can evaluate a full strike vector in one call.
#############################################

def _as_array(x):
    import numpy as np
    return np.asarray(x, dtype=float)


def bs_price_v(S, K, T, r, sigma, option_type="call"):
    """Vectorized Black-Scholes theoretical price. Accepts scalar or array S/K."""
    import numpy as np
    from scipy.stats import norm
    option_type = option_type.lower()
    S = _as_array(S)
    K = _as_array(K)
    if T <= 0:
        intrinsic = np.maximum(S - K, 0.0) if option_type == "call" else np.maximum(K - S, 0.0)
        return intrinsic if intrinsic.ndim else float(intrinsic)
    if sigma <= 0:
        intrinsic = np.maximum(S - K, 0.0) if option_type == "call" else np.maximum(K - S, 0.0)
        return intrinsic if intrinsic.ndim else float(intrinsic)
    d1 = (np.log(S / K) + (r + 0.5 * sigma ** 2) * T) / (sigma * np.sqrt(T))
    d2 = d1 - sigma * np.sqrt(T)
    if option_type == "call":
        out = S * norm.cdf(d1) - K * np.exp(-r * T) * norm.cdf(d2)
    else:
        out = K * np.exp(-r * T) * norm.cdf(-d2) - S * norm.cdf(-d1)
    return out if out.ndim else float(out)


def bs_delta_v(S, K, T, r, sigma, option_type="call"):
    """Vectorized Black-Scholes delta."""
    import numpy as np
    from scipy.stats import norm
    option_type = option_type.lower()
    S = _as_array(S)
    K = _as_array(K)
    if T <= 0:
        if option_type == "call":
            out = np.where(S > K, 1.0, 0.0)
        else:
            out = np.where(S < K, -1.0, 0.0)
        return out if out.ndim else float(out)
    if sigma <= 0:
        if option_type == "call":
            out = np.where(S > K, 1.0, 0.0)
        else:
            out = np.where(S < K, -1.0, 0.0)
        return out if out.ndim else float(out)
    d1 = (np.log(S / K) + (r + 0.5 * sigma ** 2) * T) / (sigma * np.sqrt(T))
    if option_type == "call":
        out = norm.cdf(d1)
    else:
        out = norm.cdf(d1) - 1.0
    return out if out.ndim else float(out)


def bs_gamma_v(S, K, T, r, sigma, option_type="call"):
    """Vectorized Black-Scholes gamma."""
    import numpy as np
    from scipy.stats import norm
    S = _as_array(S)
    K = _as_array(K)
    if T <= 0 or sigma <= 0:
        z = np.zeros_like(S * K)
        return z if z.ndim else 0.0
    d1 = (np.log(S / K) + (r + 0.5 * sigma ** 2) * T) / (sigma * np.sqrt(T))
    out = norm.pdf(d1) / (S * sigma * np.sqrt(T))
    return out if out.ndim else float(out)


def bs_vanna_v(S, K, T, r, sigma, option_type="call"):
    """Vectorized Black-Scholes vanna, per 1 vol-point. Accepts scalar or array S/K."""
    import numpy as np
    from scipy.stats import norm
    S = _as_array(S)
    K = _as_array(K)
    if T <= 0 or sigma <= 0:
        z = np.zeros_like(S * K)
        return z if z.ndim else 0.0
    d1 = (np.log(S / K) + (r + 0.5 * sigma ** 2) * T) / (sigma * np.sqrt(T))
    d2 = d1 - sigma * np.sqrt(T)
    out = -norm.pdf(d1) * d2 / sigma / 100.0
    return out if out.ndim else float(out)


def bs_greek_arrays(S, K, T, r, sigma):
    """Gamma, charm, vanna (per 1 vol-point) and CALL delta for one spot ``S``
    over ``K``, ``T`` and ``sigma`` broadcast against each other element by
    element: ``{"gamma", "charm", "vanna", "delta_call"}``.

    The ``_v`` functions above take one volatility and one time; this takes one
    per element, which is what pricing every contract of a chain at its own
    volatility, at many times at once, needs (``K`` and ``sigma`` as a column,
    ``T`` as a row). Put delta is ``delta_call - 1`` and put charm equals call
    charm (see ``bs_charm``). Where ``T <= 0`` or ``sigma <= 0`` the gamma, charm
    and vanna are 0 and the delta is the expiry's, as the scalar functions say;
    such an element never poisons the others with a NaN."""
    import numpy as np
    from scipy.stats import norm
    K, sig, T = np.broadcast_arrays(_as_array(K), _as_array(sigma), _as_array(T))
    live = (sig > 0) & (T > 0)
    s = np.where(live, sig, 1.0)                    # placeholders, masked below
    t = np.where(live, T, 1.0)
    sqrt_t = np.sqrt(t)
    d1 = (np.log(S / K) + (r + 0.5 * s * s) * t) / (s * sqrt_t)
    d2 = d1 - s * sqrt_t
    pdf = norm.pdf(d1)
    gamma = pdf / (S * s * sqrt_t)
    charm = -pdf * (2.0 * r * t - d2 * s * sqrt_t) / (2.0 * t * s * sqrt_t)
    vanna = -pdf * d2 / s / 100.0
    expired = np.where(S > K, 1.0, 0.0)
    return {"gamma": np.where(live, gamma, 0.0), "charm": np.where(live, charm, 0.0),
            "vanna": np.where(live, vanna, 0.0),
            "delta_call": np.where(live, norm.cdf(d1), expired)}


def bs_theta(S, K, T, r, sigma, option_type="call"):
    """
    Black-Scholes theta per-day (annual theta / 365).

    Negative for long options. Returns 0 at/past expiration.
    Accepts scalar or numpy-array S/K.
    """
    import numpy as np
    from scipy.stats import norm
    option_type = option_type.lower()
    S = _as_array(S)
    K = _as_array(K)
    if T <= 0 or sigma <= 0:
        z = np.zeros_like(S * K)
        return z if z.ndim else 0.0
    d1 = (np.log(S / K) + (r + 0.5 * sigma ** 2) * T) / (sigma * np.sqrt(T))
    d2 = d1 - sigma * np.sqrt(T)
    term1 = -(S * norm.pdf(d1) * sigma) / (2 * np.sqrt(T))
    if option_type == "call":
        term2 = -r * K * np.exp(-r * T) * norm.cdf(d2)
    else:
        term2 = r * K * np.exp(-r * T) * norm.cdf(-d2)
    out = (term1 + term2) / 365.0
    return out if out.ndim else float(out)


def bs_vega(S, K, T, r, sigma, option_type="call"):
    """
    Black-Scholes vega per 1 vol point (annual vega / 100).

    Same for calls and puts. Returns 0 at/past expiration.
    Accepts scalar or numpy-array S/K.
    """
    import numpy as np
    from scipy.stats import norm
    S = _as_array(S)
    K = _as_array(K)
    if T <= 0 or sigma <= 0:
        z = np.zeros_like(S * K)
        return z if z.ndim else 0.0
    d1 = (np.log(S / K) + (r + 0.5 * sigma ** 2) * T) / (sigma * np.sqrt(T))
    out = S * np.sqrt(T) * norm.pdf(d1) / 100.0
    return out if out.ndim else float(out)


def bs_rho(S, K, T, r, sigma, option_type="call"):
    """
    Black-Scholes rho per 1% rate move (annual rho / 100).

    Returns 0 at/past expiration. Accepts scalar or numpy-array S/K.
    """
    import numpy as np
    from scipy.stats import norm
    option_type = option_type.lower()
    S = _as_array(S)
    K = _as_array(K)
    if T <= 0 or sigma <= 0:
        z = np.zeros_like(S * K)
        return z if z.ndim else 0.0
    d1 = (np.log(S / K) + (r + 0.5 * sigma ** 2) * T) / (sigma * np.sqrt(T))
    d2 = d1 - sigma * np.sqrt(T)
    if option_type == "call":
        out = K * T * np.exp(-r * T) * norm.cdf(d2) / 100.0
    else:
        out = -K * T * np.exp(-r * T) * norm.cdf(-d2) / 100.0
    return out if out.ndim else float(out)


def bs_greeks(S, K, T, r, sigma, option_type="call"):
    """
    Full Greek bundle in one call.

    Returns a dict with keys: price, delta, gamma, theta, vega, rho.
    Each value is a scalar float or numpy array, matching the input shape.
    Accepts scalar or numpy-array S/K.

    Assumes a ZERO continuous dividend yield (q = 0) throughout — see the
    module-level DIVIDEND-YIELD ASSUMPTION note (no dividend drift on price/delta,
    no dividend term on charm/theta).
    """
    return {
        "price": bs_price_v(S, K, T, r, sigma, option_type),
        "delta": bs_delta_v(S, K, T, r, sigma, option_type),
        "gamma": bs_gamma_v(S, K, T, r, sigma, option_type),
        "vanna": bs_vanna_v(S, K, T, r, sigma, option_type),
        "theta": bs_theta(S, K, T, r, sigma, option_type),
        "vega":  bs_vega(S, K, T, r, sigma, option_type),
        "rho":   bs_rho(S, K, T, r, sigma, option_type),
    }


#############################################
# SPREAD SUMMARY
#############################################

#: ``option_type`` of a STOCK leg (gap assessment D4). Shares in the leg model
#: are what makes covered call / protective put / collar analysable at all.
STOCK_KIND = "stock"


def is_stock_leg(leg) -> bool:
    """Is this normalized leg SHARES rather than an option contract?

    ⚠ Matched exactly (case- and space-insensitively) rather than by prefix: a
    near-miss like ``"stocks"`` must read as an OPTION and raise on its missing
    strike, not silently price as a share.
    """
    if not isinstance(leg, dict):
        return False
    kind = leg.get("option_type")
    return isinstance(kind, str) and kind.strip().lower() == STOCK_KIND


def leg_value(price, leg, T, r, sigma):
    """Per-SHARE value of one normalized leg with the underlying at ``price``.

    ⚠ **A share is worth the underlying at any T and any IV**, so a stock leg
    cannot go through ``bs_price`` — which would raise on its ``strike = None``
    long before the numbers were wrong. Every consumer's existing
    ``value x qty x 100`` arithmetic is unchanged, because a stock leg's ``qty``
    counts **100-share LOTS, not shares**: one lot of a $100 stock is $10,000,
    exactly as one $100 option contract would be.

    That convention is the whole reason this is a small change. The alternative —
    ``qty`` in shares with a per-leg multiplier — would have needed a branch at
    every one of the ~six places that multiply by 100.
    """
    if is_stock_leg(leg):
        return float(price)
    return bs_price(price, leg["strike"], T, r, sigma,
                    str(leg["option_type"]).lower())


def has_stock_leg(legs) -> bool:
    """True when any leg is shares — the flag that widens a P&L scan to zero."""
    return any(is_stock_leg(l) for l in (legs or []))


def calc_summary(legs, strategy, spot, r=RISK_FREE_RATE, iv=0.20, T=None):
    """
    Calculate summary metrics for a credit spread or iron condor.

    Parameters:
        legs     - List of leg dicts, each with keys:
                     strike, option_type ('call'/'put'),
                     side ('long'/'short'), premium, qty
        strategy - 'CCS' (call credit spread), 'PCS' (put credit spread),
                   or 'IC' (iron condor)
        spot     - Current underlying price
        r        - Risk-free rate (default RISK_FREE_RATE = 0.045, static)
        iv       - Implied volatility (default 0.20)
        T        - Time to expiration in years (default None -> 1/365)

    Returns dict with: entry_credit, max_profit, max_loss,
        breakevens, return_on_risk, pop

    ``pop`` is a risk-neutral LOGNORMAL probability of profit (drift = r) — see
    ``_estimate_pop`` for the exact convention.
    """
    if T is None:
        T = 1.0 / 365.0

    strategy = strategy.upper()

    SINGLE_LEG = {"LONG_PUT", "LONG_CALL", "NAKED_PUT", "NAKED_CALL"}
    if strategy in SINGLE_LEG:
        leg = legs[0]
        qty = leg.get("qty", 1)
        prem = leg["premium"]
        prem_total = prem * qty * 100
        strike = leg["strike"]

        if strategy == "LONG_PUT":
            entry_credit = -prem_total  # debit
            max_profit = strike * qty * 100 - prem_total
            max_loss = prem_total
            breakevens = [strike - prem]
        elif strategy == "LONG_CALL":
            entry_credit = -prem_total  # debit
            max_profit = UNLIMITED
            max_loss = prem_total
            breakevens = [strike + prem]
        elif strategy == "NAKED_PUT":
            entry_credit = prem_total
            max_profit = prem_total
            max_loss = strike * qty * 100 - prem_total
            breakevens = [strike - prem]
        else:  # NAKED_CALL
            entry_credit = prem_total
            max_profit = prem_total
            max_loss = UNLIMITED
            breakevens = [strike + prem]

        if max_loss in (0, UNLIMITED) or max_profit == UNLIMITED:
            return_on_risk = 0.0
        else:
            return_on_risk = (max_profit / max_loss * 100) if max_loss > 0 else 0.0

        pop = _estimate_pop(legs, strategy, spot, r, iv, T)

        return {
            "entry_credit": round(entry_credit, 2),
            "max_profit": round(max_profit, 2) if max_profit != UNLIMITED else UNLIMITED,
            "max_loss": round(max_loss, 2) if max_loss != UNLIMITED else UNLIMITED,
            "breakevens": [round(b, 2) for b in breakevens],
            "return_on_risk": round(return_on_risk, 2),
            "pop": round(pop, 2),
        }

    # --- entry_credit: net premium received ---
    # Sum short premiums minus long premiums, scaled by qty * 100
    total_short_premium = 0.0
    total_long_premium = 0.0
    for leg in legs:
        prem_per_share = leg["premium"]
        qty = leg.get("qty", 1)
        if leg["side"] == "short":
            total_short_premium += prem_per_share * qty * 100
        else:
            total_long_premium += prem_per_share * qty * 100

    entry_credit = total_short_premium - total_long_premium

    # --- credit_per_share: for breakeven calculation ---
    # This is the net credit per share (not scaled by 100 or qty)
    short_prem_per_share = sum(
        l["premium"] for l in legs if l["side"] == "short"
    )
    long_prem_per_share = sum(
        l["premium"] for l in legs if l["side"] == "long"
    )
    credit_per_share = short_prem_per_share - long_prem_per_share

    # --- Identify strikes by role ---
    short_legs = [l for l in legs if l["side"] == "short"]
    long_legs = [l for l in legs if l["side"] == "long"]

    # Use first leg's qty for width calculation (assumes uniform qty)
    qty = legs[0].get("qty", 1) if legs else 1

    if strategy == "IC":
        # Iron Condor: has both call and put spreads
        short_calls = [l for l in short_legs if l["option_type"].lower() == "call"]
        short_puts = [l for l in short_legs if l["option_type"].lower() == "put"]
        long_calls = [l for l in long_legs if l["option_type"].lower() == "call"]
        long_puts = [l for l in long_legs if l["option_type"].lower() == "put"]

        call_width = abs(long_calls[0]["strike"] - short_calls[0]["strike"]) if long_calls and short_calls else 0
        put_width = abs(short_puts[0]["strike"] - long_puts[0]["strike"]) if long_puts and short_puts else 0

        max_profit = entry_credit
        max_loss = (max(call_width, put_width) * qty * 100) - entry_credit

        short_put_strike = short_puts[0]["strike"] if short_puts else 0
        short_call_strike = short_calls[0]["strike"] if short_calls else 0

        breakevens = [
            short_put_strike - credit_per_share,
            short_call_strike + credit_per_share,
        ]
    else:
        # CCS or PCS: single vertical spread
        if len(short_legs) > 0 and len(long_legs) > 0:
            spread_width = abs(short_legs[0]["strike"] - long_legs[0]["strike"])
        else:
            spread_width = 0

        max_profit = entry_credit
        max_loss = (spread_width * qty * 100) - entry_credit

        short_strike = short_legs[0]["strike"] if short_legs else 0

        if strategy == "CCS":
            breakevens = [short_strike + credit_per_share]
        else:  # PCS
            breakevens = [short_strike - credit_per_share]

    return_on_risk = (max_profit / max_loss * 100) if max_loss > 0 else 0.0

    pop = _estimate_pop(legs, strategy, spot, r, iv, T)

    return {
        "entry_credit": round(entry_credit, 2),
        "max_profit": round(max_profit, 2),
        "max_loss": round(max_loss, 2),
        "breakevens": [round(b, 2) for b in breakevens],
        "return_on_risk": round(return_on_risk, 2),
        "pop": round(pop, 2),
    }


def _signed_qty(leg):
    """A leg's quantity, signed by side: long +, short -."""
    q = leg.get("qty", 1)
    return q if leg.get("side") == "long" else -q


def _upside_slope(legs):
    """The payoff's slope above the highest strike, in contracts (PURE).

    Each call - and each 100-share lot, which is a call struck at zero - adds its
    signed quantity; a put is worthless up there and adds nothing. Negative
    means the loss is UNBOUNDED above; positive, the profit is.
    """
    return sum(_signed_qty(leg) for leg in legs
               if leg.get("option_type") in ("call", STOCK_KIND))


def _net_short_puts(legs):
    """How many more puts the position is short than long (PURE).

    Above zero, the loss keeps growing as the underlying falls, all the way to
    zero - bounded, but far below any grid that stops at half of spot.
    """
    return -sum(_signed_qty(leg) for leg in legs if leg.get("option_type") == "put")


def calc_summary_generic(legs, spot, r=RISK_FREE_RATE, iv=0.20, T=None):
    """Numeric summary for ANY leg set (incl. butterfly/condor/calendar).

    Evaluates net position P&L across a dense price grid at the FRONT-leg
    expiry (calendars price the back leg via BS at its remaining T) and reads
    max-profit / max-loss / breakevens off that curve.

    PoP CONVENTION: risk-neutral LOGNORMAL terminal distribution with drift = r
    (``mu = ln(spot) + (r - 0.5*iv^2)*T``, ``sd = iv*sqrt(T)``), integrating the
    probability mass over the profitable price region at expiration. This is the
    same lognormal-with-r-drift basis as ``_estimate_pop`` — and DELIBERATELY
    DIFFERENT from the Swing Scanner's zero-drift NORMAL PoP; the two are not
    unified so each keeps its tuned behavior (labels should distinguish them).
    ``r`` defaults to the module ``RISK_FREE_RATE`` (0.045, static).
    """
    import math
    if T is None or T <= 0:
        T = 1.0 / 365.0

    # Entry net credit (short premium - long premium), scaled.
    entry_credit = 0.0
    for leg in legs:
        q = leg.get("qty", 1)
        amt = leg["premium"] * q * 100
        entry_credit += amt if leg["side"] == "short" else -amt

    # Front (nearest) expiry sets the horizon; each leg keeps its own remaining T.
    leg_t0, front_t0 = [], None
    for leg in legs:
        t = _leg_expiry_years(leg)
        leg_t0.append(t)
        if t is not None:
            front_t0 = t if front_t0 is None else min(front_t0, t)

    def _leg_T(i):
        t = leg_t0[i]
        if t is None or front_t0 is None:
            return 0.0                 # same-expiry set -> expiration payoff
        return max(t - front_t0, 0.0)

    # ⚠ A leg set holding SHARES scans from ZERO. 0.5x spot is the right floor
    # for an option-only structure — no vertical, condor or fly can lose more
    # than its width — but shares really can go to nothing, and the old floor
    # reported a covered call on a $100 stock as risking $4,800 (the loss at
    # $50) when the position risks $9,800. It is also what proves a protective
    # put's loss is BOUNDED, which is the entire reason to own one.
    #
    # ⚠ A leg set NET SHORT PUTS scans from zero too (audit AC-05). Its loss
    # keeps growing all the way down - a short 100 put loses $9,800 at zero, not
    # the $4,800 the old floor reported at $50 - and a far-OTM short put whose
    # strike sits below 0.5x spot never reached the grid at all and read as a
    # max loss of ZERO.
    lo = 0.0 if (has_stock_leg(legs) or _net_short_puts(legs) > 0) else spot * 0.5
    hi = spot * 1.5
    n = 601
    xs = [lo + (hi - lo) * k / (n - 1) for k in range(n)]
    pnl = []
    for S in xs:
        val = 0.0
        for i, leg in enumerate(legs):
            q = leg.get("qty", 1)
            price = leg_value(S, leg, _leg_T(i), r, max(iv, 0.01))
            val += price * q * 100 * (1 if leg["side"] == "long" else -1)
        pnl.append(entry_credit + val)

    max_profit = max(pnl)
    max_loss_signed = min(pnl)
    max_loss = abs(max_loss_signed) if max_loss_signed < 0 else 0.0
    # ⚠ The grid stops at 1.5x spot, and above the last strike the payoff is a
    # straight line whose slope is the net call count. Short more calls than the
    # position is long (shares count as long calls), and that line falls forever:
    # the grid's edge is where the scan stopped, not a risk figure. A short
    # straddle read $4,310 here (audit AC-05). ``UNLIMITED`` is the sentinel the
    # analytic summaries already return and the page already renders.
    if _upside_slope(legs) < 0:
        max_loss = UNLIMITED

    # Breakevens: linear-interpolated zero-crossings of the P&L curve.
    bes = []
    for k in range(1, n):
        a, b = pnl[k - 1], pnl[k]
        if (a <= 0 < b) or (a >= 0 > b):
            x0, x1 = xs[k - 1], xs[k]
            bes.append(round(x0 + (x1 - x0) * (0 - a) / (b - a), 2))

    ror = ((max_profit / max_loss * 100)
           if max_loss > 0 and max_loss != UNLIMITED else 0.0)

    # PoP: risk-neutral lognormal mass over the profitable region (P&L > 0).
    mu = math.log(spot) + (r - 0.5 * iv * iv) * T
    sd = iv * math.sqrt(T)

    def _cdf_S(x):
        return norm_cdf((math.log(x) - mu) / sd) if x > 0 and sd > 0 else 0.0

    pop = 0.0
    prev_prof = pnl[0] > 0
    seg_start = xs[0]
    for k in range(1, n):
        prof = pnl[k] > 0
        if prof != prev_prof:
            if prev_prof:
                pop += _cdf_S(xs[k]) - _cdf_S(seg_start)
            seg_start = xs[k]
            prev_prof = prof
    if prev_prof:
        pop += _cdf_S(xs[-1]) - _cdf_S(seg_start)

    return {
        "entry_credit": round(entry_credit, 2),
        "max_profit": round(max_profit, 2),
        "max_loss": round(max_loss, 2),
        "breakevens": sorted(bes),
        "return_on_risk": round(ror, 2),
        "pop": round(max(0.0, min(100.0, pop * 100.0)), 2),
    }


#############################################
# PROBABILITY OF PROFIT
#############################################

def _estimate_pop(legs, strategy, spot, r, iv, T=1/365):
    """
    Estimate probability of profit using the Black-Scholes CDF.

    CONVENTION (state this on any user-facing PoP label): a RISK-NEUTRAL LOGNORMAL
    terminal distribution with DRIFT = r. The BS ``d2`` is evaluated with the
    breakeven price as the "strike", so ``P(S_T > breakeven) = N(d2)`` and
    ``P(S_T < breakeven) = N(-d2)`` under
    ``d2 = [ln(S/be) + (r - 0.5*iv^2)*T] / (iv*sqrt(T))`` — i.e. the probability
    that S finishes on the profitable side of the breakeven AT EXPIRATION.

    NOTE — this is INTENTIONALLY a different convention from the Swing Scanner's
    PoP, which uses a ZERO-DRIFT NORMAL terminal distribution. The two are kept
    separate on purpose (unifying would shift the scanner's tuned gates); a
    user-facing label should say "lognormal, r-drift" here vs "zero-drift" there
    so the two numbers are distinguishable.

    Parameters:
        legs     - List of leg dicts
        strategy - 'CCS', 'PCS', or 'IC'
        spot     - Current underlying price
        r        - Risk-free rate
        iv       - Implied volatility
        T        - Time to expiration in years (defaults to 1/365 if None)

    Returns probability as a percentage (0-100).
    """
    if T is None:
        T = 1.0 / 365.0
    if T <= 0:
        T = 1.0 / 365.0

    strategy = strategy.upper()

    # Calculate breakevens (inline to avoid circular dependency)
    short_prem = sum(l["premium"] for l in legs if l["side"] == "short")
    long_prem = sum(l["premium"] for l in legs if l["side"] == "long")
    credit_per_share = short_prem - long_prem

    short_legs = [l for l in legs if l["side"] == "short"]

    sqrt_T = math.sqrt(T)

    def _calc_d2(breakeven):
        """d2 for the BS formula using breakeven as the strike."""
        d1 = (math.log(spot / breakeven) + (r + 0.5 * iv * iv) * T) / (iv * sqrt_T)
        return d1 - iv * sqrt_T

    if strategy in ("LONG_PUT", "LONG_CALL", "NAKED_PUT", "NAKED_CALL"):
        leg = legs[0]
        strike = leg["strike"]
        prem = leg["premium"]
        if strategy == "LONG_PUT":
            be = strike - prem
            d2 = _calc_d2(be)
            return norm_cdf(-d2) * 100.0
        if strategy == "LONG_CALL":
            be = strike + prem
            d2 = _calc_d2(be)
            return norm_cdf(d2) * 100.0
        if strategy == "NAKED_PUT":
            be = strike - prem
            d2 = _calc_d2(be)
            return norm_cdf(d2) * 100.0
        # NAKED_CALL
        be = strike + prem
        d2 = _calc_d2(be)
        return norm_cdf(-d2) * 100.0

    if strategy == "CCS":
        short_strike = short_legs[0]["strike"]
        be = short_strike + credit_per_share
        d2 = _calc_d2(be)
        # Profit when S < breakeven -> P(S < be) = norm_cdf(-d2)
        return norm_cdf(-d2) * 100.0

    elif strategy == "PCS":
        short_strike = short_legs[0]["strike"]
        be = short_strike - credit_per_share
        d2 = _calc_d2(be)
        # Profit when S > breakeven -> P(S > be) = norm_cdf(d2)
        return norm_cdf(d2) * 100.0

    elif strategy == "IC":
        short_puts = [l for l in short_legs if l["option_type"].lower() == "put"]
        short_calls = [l for l in short_legs if l["option_type"].lower() == "call"]

        be_lower = short_puts[0]["strike"] - credit_per_share
        be_upper = short_calls[0]["strike"] + credit_per_share

        d2_lower = _calc_d2(be_lower)
        d2_upper = _calc_d2(be_upper)

        # Under risk-neutral measure with d2 = [ln(S/K) + (r - 0.5*sig^2)*T] / (sig*sqrt(T)):
        #   P(S_T > K) = N(d2),  P(S_T < K) = N(-d2)
        # Profit when be_lower < S_T < be_upper:
        #   P(S < be_lower) = N(-d2_lower)
        #   P(S > be_upper) = N(d2_upper)
        #   PoP = 1 - P(S < be_lower) - P(S > be_upper)
        p_below = norm_cdf(-d2_lower)
        p_above = norm_cdf(d2_upper)
        pop_pct = (1.0 - p_below - p_above) * 100.0
        return max(pop_pct, 0.0)

    return 0.0


#############################################
# P&L PROJECTION
#############################################

def generate_eval_dates(start_date, expiry_date, max_columns=7):
    """
    Generate evenly-spaced evaluation dates between start and expiry.
    Expiry is always the last date.

    Parameters:
        start_date  - date or datetime for first eval date
        expiry_date - date or datetime for expiration
        max_columns - Maximum number of date columns (default 7)

    Returns list of date objects.
    """
    if isinstance(start_date, datetime):
        start_date = start_date.date()
    if isinstance(expiry_date, datetime):
        expiry_date = expiry_date.date()

    total_days = (expiry_date - start_date).days
    if total_days <= 0:
        return [expiry_date]

    if max_columns <= 1:
        return [expiry_date]

    # Number of intervals = max_columns - 1
    n_intervals = max_columns - 1
    step = total_days / n_intervals

    dates = []
    for i in range(max_columns - 1):
        d = start_date + timedelta(days=round(i * step))
        if d not in dates:
            dates.append(d)

    # Ensure expiry is always last and not duplicated
    if dates and dates[-1] == expiry_date:
        pass
    else:
        dates.append(expiry_date)

    return dates


def generate_price_range(spot, pct=0.05):
    """
    Generate a price range around spot.

    Parameters:
        spot - Current underlying price
        pct  - Percentage above/below spot (default 5%)

    Returns tuple (low, high) rounded to 2 decimals.
    """
    low = round(spot * (1.0 - pct), 2)
    high = round(spot * (1.0 + pct), 2)
    return (low, high)


def _leg_expiry_years(leg, expiry_date=None):
    """Leg's CURRENT (now) time-to-expiry in years from its own ``expiry``
    (16:00 ET settlement, /365, never negative). None if the leg has no
    ``expiry`` (caller then falls back to the column T).

    Delegates to :func:`expiry_time_to_years` so the Calculator's P&L grid uses
    the SAME settlement instant as the summary tiles and the simulator. It used
    to build its own ``datetime(y, m, d, 16)`` against a naive host-local
    ``now()``, which on the CT box measured to 17:00 ET -- an hour of phantom
    time value in every cell, including the T=0 "Exp" column (fixed 2026-08-20).
    """
    import datetime as _dt
    # ⚠ A SHARE leg never expires, so it contributes NO horizon — even if it is
    # carrying a stale ``expiry`` (the leg editor clears it on retype, but a
    # pasted or hand-built leg set can still arrive with one). Without this, a
    # stale share expiry EARLIER than the real option leg's would become the
    # front expiry in ``calc_summary_generic``, and the option would be priced
    # with time remaining at the wrong horizon — a payoff diagram that is not a
    # payoff.
    if is_stock_leg(leg):
        return None
    e = leg.get("expiry")
    if not e:
        return None
    try:
        d = _dt.date.fromisoformat(str(e))
    except (TypeError, ValueError):
        return None
    return expiry_time_to_years(_dt.datetime.now(), d)


def calc_spread_pnl(legs, spot, iv, r, eval_dates, price_range,
                    expiry_date, iv_adjustment=0.0, rows_per_side=30,
                    eval_times=None, per_leg_expiry=False, price_rows=None):
    """
    Calculate P&L grid for a spread across prices and dates.

    Parameters:
        legs          - List of leg dicts with: strike, option_type,
                        side ('long'/'short'), premium, qty
        spot          - Current underlying price
        iv            - Base implied volatility
        r             - Risk-free rate
        eval_dates    - List of date objects for evaluation
        price_range   - Tuple (low, high) for price axis
        expiry_date   - Expiration date (date object)
        iv_adjustment - Additive IV shift (default 0.0)
        rows_per_side - Max rows above/below spot (default 30)
        eval_times    - Optional list of explicit time-to-expiry values (years),
                        one per column. When given it OVERRIDES the calendar-day
                        ``(expiry - eval_date).days`` math entirely and defines the
                        number of columns — this is how the caller injects an
                        intraday "Now" column (fractional day) and an expiration
                        column (T=0) for 0DTE. ``eval_dates`` is ignored for timing
                        when ``eval_times`` is supplied.
        price_rows    - Optional explicit list of price-axis rows (e.g. the
                        Calculator's ±N real chain strikes around spot). When given,
                        used verbatim (sorted/deduped) and the spot-magnitude step
                        grid + ``price_range``/``rows_per_side`` are bypassed.

    Returns list of dicts: {price: float, pnl: [floats], pnl_pct: [floats]}
        Each pnl/pnl_pct list has one value per column.
    """
    if isinstance(expiry_date, datetime):
        expiry_date = expiry_date.date()

    adjusted_iv = max(iv + iv_adjustment, 0.01)

    # Total premium received at entry (per-share basis, then scaled)
    total_premium_received = 0.0
    for leg in legs:
        qty = leg.get("qty", 1)
        if leg["side"] == "short":
            total_premium_received += leg["premium"] * qty * 100
        else:
            total_premium_received -= leg["premium"] * qty * 100

    # Grid price rows. Explicit ``price_rows`` (the Calculator's ±N real chain
    # strikes around spot) win and are used verbatim. Otherwise generate the legacy
    # spot-magnitude step grid (±rows_per_side, clamped to price_range):
    #   spot > 5000 -> $5.00 · 1000-5000 -> $2.50 · spot < 1000 -> $1.00
    if price_rows:
        price_steps = sorted({round(float(p), 2) for p in price_rows})
    else:
        import math
        if spot > 5000:
            step = 5.00
        elif spot < 1000:
            step = 1.00
        else:
            step = 2.50

        inv = 1.0 / step  # used to snap to the step grid
        low_limit = math.floor((spot - rows_per_side * step) * inv) / inv
        high_limit = math.ceil((spot + rows_per_side * step) * inv) / inv
        # Also respect the user-supplied price_range boundaries
        low = max(price_range[0], low_limit)
        high = min(price_range[1], high_limit)
        low_r = math.floor(low * inv) / inv
        high_r = math.ceil(high * inv) / inv
        if high_r <= low_r:
            price_steps = [low_r]
        else:
            price_steps = []
            p = low_r
            while p <= high_r + 0.01:
                price_steps.append(round(p, 2))
                p += step

    # Per-column time-to-expiry (years). Explicit ``eval_times`` (intraday "Now"
    # + expiration) win; otherwise fall back to the legacy calendar-day math.
    if eval_times is not None:
        col_times = [max(float(t), 0.0) for t in eval_times]
    else:
        col_times = []
        for eval_date in eval_dates:
            eval_date_d = eval_date.date() if isinstance(eval_date, datetime) else eval_date
            col_times.append(max((expiry_date - eval_date_d).days / 365.0, 0.0))

    t0 = col_times[0] if col_times else 0.0
    leg_t0 = [(_leg_expiry_years(l) if per_leg_expiry else None) for l in legs]

    results = []

    for price in price_steps:
        pnl_list = []
        pnl_pct_list = []

        for T in col_times:
            # Calculate current position value
            position_value = 0.0
            for li, leg in enumerate(legs):
                qty = leg.get("qty", 1)

                base = leg_t0[li]
                t_leg = T if base is None else max(base - (t0 - T), 0.0)
                # ⚠ Not bs_price: a stock leg has no strike, and this loop runs
                # on every keystroke of the Calculator's grid.
                current_price = leg_value(price, leg, t_leg, r, adjusted_iv)

                if leg["side"] == "long":
                    # Long position: we own it, positive value
                    position_value += current_price * qty * 100
                else:
                    # Short position: we owe it, negative value
                    position_value -= current_price * qty * 100

            # P&L = premium received + current position value
            # (position_value is negative for short legs we'd buy back)
            pnl = total_premium_received + position_value
            pnl = round(pnl, 2)

            # P&L percentage based on premium received
            if abs(total_premium_received) > 0:
                pnl_pct = round(pnl / abs(total_premium_received) * 100, 2)
            else:
                pnl_pct = 0.0

            pnl_list.append(pnl)
            pnl_pct_list.append(pnl_pct)

        results.append({
            "price": price,
            "pnl": pnl_list,
            "pnl_pct": pnl_pct_list,
        })

    return results
