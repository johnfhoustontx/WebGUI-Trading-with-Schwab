"""The payoff is valued over a whole price grid at once (audit EF-03).

``payoff_metrics`` and ``pop_from_payoff`` valued a position one price at a
time in Python, about 1,450 calls per candidate: 3.7 s of CPU per SPY Finder
scan and 12.8 s per autoscan. A single-expiry position is now valued with numpy
over the grid. The answer must be the SAME floats, not merely close: the
Finder's single-expiry path is pinned byte-identical.
"""
import random

import pytest

import strategy_scanner as ssn


def _scalar_pl(legs, entry_cost, S):
    """The reference: the per-price valuation as it was."""
    return sum(ssn._sign(l) * ssn._intrinsic(l, S) * l.get("qty", 1) for l in legs) - entry_cost


def _random_legs(rng):
    out = []
    for _ in range(rng.randint(1, 4)):
        out.append({"kind": rng.choice(["call", "put"]),
                    "side": rng.choice(["long", "short"]),
                    "strike": round(rng.uniform(50, 150) * 2) / 2,
                    "qty": rng.choice([1, 1, 2, 3]),
                    "mark": round(rng.uniform(0.05, 9), 2),
                    "expiration": "2030-01-18",
                    "delta": 0.3, "theta": -0.1, "vega": 0.1, "gamma": 0.01, "iv": 25.0})
    return out


@pytest.mark.parametrize("seed", range(40))
def test_the_grid_valuation_is_the_same_floats_as_one_price_at_a_time(seed):
    rng = random.Random(seed)
    legs = _random_legs(rng)
    cost = sum(ssn._sign(l) * l["mark"] * l.get("qty", 1) for l in legs)
    prices = [0.0] + [rng.uniform(0, 300) for _ in range(300)] + [l["strike"] for l in legs]
    got = ssn._pl_grid(legs, cost, prices)
    assert [float(v) for v in got] == [_scalar_pl(legs, cost, S) for S in prices]


@pytest.mark.parametrize("seed", range(25))
def test_metrics_and_pop_are_unchanged(seed, monkeypatch):
    rng = random.Random(1000 + seed)
    legs = _random_legs(rng)
    spot = rng.uniform(60, 140)
    fast_m = ssn.payoff_metrics(legs, spot, symbol="SPY")
    fast_p = ssn.pop_from_payoff(legs, spot, 0.25, 30, years=30 / 365)
    monkeypatch.setattr(ssn, "_pl_grid",
                        lambda legs, cost, prices: [_scalar_pl(legs, cost, S) for S in prices])
    assert ssn.payoff_metrics(legs, spot, symbol="SPY") == fast_m
    assert ssn.pop_from_payoff(legs, spot, 0.25, 30, years=30 / 365) == fast_p


def test_a_two_expiry_or_share_position_keeps_the_model_path(monkeypatch):
    """Only the intrinsic path is vectorized; a later leg is priced by the
    model, one price at a time, as before."""
    called = []
    monkeypatch.setattr(ssn, "_pl_grid", lambda *a: called.append(1) or [])
    legs = [{"kind": "stock", "side": "long", "strike": None, "qty": 1, "mark": 100.0,
             "delta": 1, "theta": 0, "vega": 0, "gamma": 0},
            {"kind": "call", "side": "short", "strike": 105.0, "qty": 1, "mark": 2.0,
             "expiration": "2030-01-18", "delta": 0.3, "theta": 0, "vega": 0,
             "gamma": 0, "iv": 25.0}]
    ssn.payoff_metrics(legs, 100.0, symbol="SPY")
    assert called == []


def _old_pop(legs, spot, atm_iv, years):
    """The probability loop as it was before EF-03, one price at a time."""
    import math
    vol = max(atm_iv, 1e-6)
    cost = sum(ssn._sign(l) * l["mark"] * l.get("qty", 1) for l in legs)
    spread = vol * math.sqrt(years)
    q = next((ssn._leg_yield(l) for l in ssn._option_legs(legs)), 0.0)
    centre = (ssn._oc.RISK_FREE_RATE - q - 0.5 * vol * vol) * years
    prob, prev_z = 0.0, -ssn._POP_Z
    prev_S = spot * math.exp(centre + spread * prev_z)
    prev_cdf = ssn._norm_cdf(prev_z)
    if _scalar_pl(legs, 0.0, prev_S) - cost > 0:
        prob += prev_cdf
    for i in range(1, ssn._POP_STEPS):
        z = -ssn._POP_Z + 2.0 * ssn._POP_Z * i / (ssn._POP_STEPS - 1)
        S = spot * math.exp(centre + spread * z)
        cdf = ssn._norm_cdf(z)
        if _scalar_pl(legs, 0.0, (S + prev_S) / 2) - cost > 0:
            prob += (cdf - prev_cdf)
        prev_S, prev_cdf = S, cdf
    if _scalar_pl(legs, 0.0, prev_S) - cost > 0:
        prob += 1.0 - prev_cdf
    return round(min(prob, 1.0) * 100, 1)


@pytest.mark.parametrize("seed", range(40))
def test_the_probability_is_the_old_loops_answer(seed):
    rng = random.Random(5000 + seed)
    legs = _random_legs(rng)
    spot, iv, years = rng.uniform(60, 140), rng.uniform(0.05, 1.2), rng.uniform(0.001, 1.5)
    assert ssn.pop_from_payoff(legs, spot, iv, None, years=years) == _old_pop(legs, spot, iv, years)
