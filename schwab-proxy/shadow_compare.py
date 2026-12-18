"""Shadow mode's verdict: how far tastytrade's chain is from Schwab's.

Pure: two chains in Schwab's shape in, counts and gaps out. A contract is
matched by side, expiration DATE and strike VALUE (the day count in the
expiration key and the spelling of the strike key may differ). A gap is taken
only where both sides hold a usable number; Schwab's ``-999`` is no reading.
"""
import math

FIELDS = ("bid", "ask", "mark", "delta", "gamma", "volatility", "openInterest")
_SIDES = ("callExpDateMap", "putExpDateMap")


def _index(chain):
    out = {}
    if not isinstance(chain, dict):
        return out
    for side in _SIDES:
        expiries = chain.get(side)
        if not isinstance(expiries, dict):
            continue
        for exp_key, strikes in expiries.items():
            if not isinstance(strikes, dict):
                continue
            day = str(exp_key).split(":")[0]
            for strike_key, contracts in strikes.items():
                try:
                    strike = float(strike_key)
                except (TypeError, ValueError):
                    continue
                if isinstance(contracts, list) and contracts and isinstance(
                        contracts[0], dict):
                    out[(side, day, strike)] = contracts[0]
    return out


def _usable(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    if not math.isfinite(v) or v == -999:
        return None
    return float(v)


def _rank(values, pct):
    """Nearest-rank percentile of sorted ``values``."""
    k = max(1, math.ceil(pct / 100.0 * len(values)))
    return values[k - 1]


def _summary(gaps):
    if not gaps:
        return {"n": 0, "median": None, "p95": None}
    gaps = sorted(gaps)
    n = len(gaps)
    mid = n // 2
    median = gaps[mid] if n % 2 else (gaps[mid - 1] + gaps[mid]) / 2.0
    return {"n": n, "median": median, "p95": _rank(gaps, 95)}


def compare(schwab_chain, tasty_chain):
    a, b = _index(schwab_chain), _index(tasty_chain)
    both = a.keys() & b.keys()
    gaps = {f: [] for f in FIELDS}
    for key in both:
        for f in FIELDS:
            x, y = _usable(a[key].get(f)), _usable(b[key].get(f))
            if x is not None and y is not None:
                gaps[f].append(abs(x - y))
    return {"both": len(both),
            "only_schwab": len(a.keys() - b.keys()),
            "only_tasty": len(b.keys() - a.keys()),
            "gaps": {f: _summary(g) for f, g in gaps.items()}}
