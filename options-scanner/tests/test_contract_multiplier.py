"""Every dealer-exposure formula uses the contract's OWN multiplier (100 when a
chain omits it, as Schwab's equity/index chains do; 50 for /ES, 20 for /NQ).

``GOLDEN`` was captured from the code BEFORE the multiplier change, on a Schwab
shaped chain with no ``multiplier`` key: a Schwab chain's output must not move.
"""
import copy
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

import gamma_tool
from gamma_tool import GammaEngine

TZ = ZoneInfo("America/Chicago")
AS_OF = datetime(2026, 10, 14, 10, 0, tzinfo=TZ)
EXP1 = "2026-10-16:2"
EXP2 = "2026-10-30:16"


def _chain():
    def leg(iv, oi, vol, delta, gamma, charm=None):
        d = {"volatility": iv, "openInterest": oi, "totalVolume": vol,
             "delta": delta, "gamma": gamma, "daysToExpiration": 2}
        if charm is not None:
            d["charm"] = charm
        return [d]
    return {
        "symbol": "SPY", "underlyingPrice": 500.0,
        "callExpDateMap": {
            EXP1: {"495.0": leg(22.0, 1000, 300, 0.7, 0.05, -0.4),
                   "500.0": leg(20.0, 2000, 800, 0.52, 0.06, -0.3)},
            EXP2: {"505.0": leg(19.0, 1500, 100, 0.40, 0.03, -0.1)}},
        "putExpDateMap": {
            EXP1: {"495.0": leg(23.0, 1100, 200, -0.30, 0.05, 0.4),
                   "500.0": leg(21.0, 2200, 900, -0.48, 0.06, 0.3)},
            EXP2: {"505.0": leg(20.0, 1700, 150, -0.62, 0.03, 0.1)}},
    }


def _with_multiplier(chain, m):
    out = copy.deepcopy(chain)
    for side in ("callExpDateMap", "putExpDateMap"):
        for strikes in out[side].values():
            for contracts in strikes.values():
                for c in contracts:
                    c["multiplier"] = m
    return out


def _clock(monkeypatch):
    class _Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return AS_OF if tz is None else AS_OF.astimezone(tz)
    monkeypatch.setattr(gamma_tool, "datetime", _Clock)


def _run(chain):
    eng = GammaEngine()
    out = {}
    out["gex"] = eng.calc_from_chain(chain)["gex"]
    out["gex_vol"] = eng.calc_from_chain(chain, use_volume=True)["gex"]
    out["charm"] = eng.calc_charm_from_chain(chain)["gex"]
    out["dex"] = eng.calc_dex_from_chain(chain)["gex"]
    out["vanna"] = eng.calc_vanna_from_chain(chain)["gex"]
    out["mod_dex"] = gamma_tool.calc_dex_from_chain(chain)["dex"]
    out["term"] = eng.compute_term_grid(chain)["cells"]
    g, c, d, v = eng.calc_all_from_chain(chain, now=AS_OF)
    out["all"] = {"gex": g["gex"], "charm": c["gex"], "dex": d["gex"],
                  "vanna": v["gex"],
                  "pressure": (d["net_delta_0dte"],
                               d["projected_net_delta_close"],
                               d["hedge_pressure"]),
                  "drift": d["hedge_drift_by_strike"]}
    for view in ("gex", "charm", "dex", "vanna"):
        out["fwd_" + view] = eng.project_exposure_forward(view, 0.01)
    contracts = list(gamma_tool.iter_contracts(chain, dte=None))
    out["drift"] = gamma_tool.project_0dte_drift_by_strike(contracts, 500.0, 3.0)
    out["pressure"] = gamma_tool.project_0dte_pressure(
        [(c, t) for c, t, _ in contracts], 500.0, 3.0)
    return out


def _flat(x, prefix=""):
    if isinstance(x, dict):
        for k, v in x.items():
            yield from _flat(v, f"{prefix}/{k}")
    elif isinstance(x, (tuple, list)):
        for i, v in enumerate(x):
            yield from _flat(v, f"{prefix}/{i}")
    else:
        yield prefix, x


GOLDEN = {
    '/gex/495.0/call': 12500000.0,
    '/gex/495.0/put': -13750000.0,
    '/gex/495.0/net': -1250000.0,
    '/gex/500.0/call': 30000000.0,
    '/gex/500.0/put': -33000000.0,
    '/gex/500.0/net': -3000000.0,
    '/gex_vol/495.0/call': 3750000.0,
    '/gex_vol/495.0/put': -2500000.0,
    '/gex_vol/495.0/net': 1250000.0,
    '/gex_vol/500.0/call': 12000000.0,
    '/gex_vol/500.0/put': -13500000.0,
    '/gex_vol/500.0/net': -1500000.0,
    '/charm/495.0/call': 764528787.1500905,
    '/charm/495.0/put': 815744789.9875923,
    '/charm/495.0/net': 1580273577.137683,
    '/charm/500.0/call': -83122051.72298314,
    '/charm/500.0/put': -89827626.76518755,
    '/charm/500.0/net': -172949678.48817068,
    '/dex/495.0/call': 35000000.0,
    '/dex/495.0/put': -16500000.0,
    '/dex/495.0/net': 18500000.0,
    '/dex/500.0/call': 52000000.0,
    '/dex/500.0/put': -52800000.0,
    '/dex/500.0/net': -800000.0,
    '/vanna/495.0/call': -447157.1801850738,
    '/vanna/495.0/put': -456437.51759891515,
    '/vanna/495.0/net': -903594.6977839889,
    '/vanna/500.0/call': -19388.186817401725,
    '/vanna/500.0/put': -17758.194193895542,
    '/vanna/500.0/net': -37146.38101129727,
    '/mod_dex/495.0/call': 35000000.0,
    '/mod_dex/495.0/put': -16500000.0,
    '/mod_dex/495.0/net': 18500000.0,
    '/mod_dex/500.0/call': 52000000.0,
    '/mod_dex/500.0/put': -52800000.0,
    '/mod_dex/500.0/net': -800000.0,
    '/term/2026-10-16/495.0/call_gex_usd': 12500000.0,
    '/term/2026-10-16/495.0/put_gex_usd': 13750000.0,
    '/term/2026-10-16/495.0/net_gex_usd': -1250000.0,
    '/term/2026-10-16/495.0/call_oi': 1000.0,
    '/term/2026-10-16/495.0/put_oi': 1100.0,
    '/term/2026-10-16/500.0/call_gex_usd': 30000000.0,
    '/term/2026-10-16/500.0/put_gex_usd': 33000000.0,
    '/term/2026-10-16/500.0/net_gex_usd': -3000000.0,
    '/term/2026-10-16/500.0/call_oi': 2000.0,
    '/term/2026-10-16/500.0/put_oi': 2200.0,
    '/term/2026-10-30/505.0/call_gex_usd': 11250000.0,
    '/term/2026-10-30/505.0/put_gex_usd': 12750000.0,
    '/term/2026-10-30/505.0/net_gex_usd': -1500000.0,
    '/term/2026-10-30/505.0/call_oi': 1500.0,
    '/term/2026-10-30/505.0/put_oi': 1700.0,
    '/all/gex/495.0/call': 12500000.0,
    '/all/gex/495.0/put': -13750000.0,
    '/all/gex/495.0/net': -1250000.0,
    '/all/gex/500.0/call': 30000000.0,
    '/all/gex/500.0/put': -33000000.0,
    '/all/gex/500.0/net': -3000000.0,
    '/all/charm/495.0/call': 769480237.5856087,
    '/all/charm/495.0/put': 821090186.347934,
    '/all/charm/495.0/net': 1590570423.9335427,
    '/all/charm/500.0/call': -83317989.2364418,
    '/all/charm/500.0/put': -90039366.10848026,
    '/all/charm/500.0/net': -173357355.34492207,
    '/all/dex/495.0/call': 35000000.0,
    '/all/dex/495.0/put': -16500000.0,
    '/all/dex/495.0/net': 18500000.0,
    '/all/dex/500.0/call': 52000000.0,
    '/all/dex/500.0/put': -52800000.0,
    '/all/dex/500.0/net': -800000.0,
    '/all/vanna/495.0/call': -447157.1801850738,
    '/all/vanna/495.0/put': -456437.51759891515,
    '/all/vanna/495.0/net': -903594.6977839889,
    '/all/vanna/500.0/call': -19388.186817401725,
    '/all/vanna/500.0/put': -17758.194193895542,
    '/all/vanna/500.0/net': -37146.38101129727,
    '/all/pressure/0': None,
    '/all/pressure/1': None,
    '/all/pressure/2': None,
    '/fwd_gex/495.0': 16598142.67946824,
    '/fwd_gex/500.0': 40822909.99759857,
    '/fwd_gex/505.0': 29180224.330864877,
    '/fwd_charm/495.0': 775693069.4182041,
    '/fwd_charm/500.0': -134815306.08819228,
    '/fwd_charm/505.0': -1545238794.67712,
    '/fwd_dex/495.0': 16772991.842184119,
    '/fwd_dex/500.0': -2302761.5465585217,
    '/fwd_dex/505.0': -34327123.66746438,
    '/fwd_vanna/495.0': -755780.843379928,
    '/fwd_vanna/500.0': -47746.500276654464,
    '/fwd_vanna/505.0': 1449499.069452858,
    '/drift/495.0': 684.931506852171,
    '/drift/500.0': 1027.397260279784,
    '/drift/505.0': 342.46575342455935,
    '/pressure/0': -5000000.0,
    '/pressure/1': -4997945.2054794505,
    '/pressure/2': 2054.794520549476,
}


@pytest.fixture(autouse=True)
def _pin_clock(monkeypatch):
    _clock(monkeypatch)


def test_multiplier_default_100():
    cm = gamma_tool.contract_multiplier
    assert cm({}) == 100.0
    assert cm({"multiplier": "x"}) == 100.0
    assert cm({"multiplier": None}) == 100.0
    assert cm({"multiplier": 0}) == 100.0
    assert cm({"multiplier": -5}) == 100.0
    assert cm({"multiplier": float("nan")}) == 100.0
    assert cm({"multiplier": True}) == 100.0
    assert cm({"multiplier": 50}) == 50.0
    assert cm({"multiplier": "20"}) == 20.0


def test_schwab_chain_numbers_unchanged():
    got = dict(_flat(_run(_chain())))
    assert set(got) == set(GOLDEN)
    for k, v in GOLDEN.items():
        if v is None:
            assert got[k] is None, k
        else:
            # Not ==: GOLDEN was captured on Windows, and Linux's math library
            # rounds the last digit of a projected value differently.
            assert got[k] == pytest.approx(v, rel=1e-12, abs=1e-9), k


def test_explicit_100_is_the_same_as_absent():
    assert dict(_flat(_run(_with_multiplier(_chain(), 100.0)))) == dict(
        _flat(_run(_chain())))


def test_futures_multiplier_scales_every_dollar_exposure():
    got = dict(_flat(_run(_with_multiplier(_chain(), 50))))
    for k, v in GOLDEN.items():
        if v is None or k.endswith("_oi"):
            assert got[k] == v, k      # no reading / open interest is contracts
        else:
            assert got[k] == pytest.approx(v * 0.5, rel=1e-12, abs=1e-9), k


def test_mixed_contract_multipliers_sum_per_contract():
    chain = _chain()
    chain["callExpDateMap"][EXP1]["495.0"][0]["multiplier"] = 50
    got = GammaEngine().calc_from_chain(chain)["gex"]
    g = {k: v for k, v in GOLDEN.items() if k.startswith("/gex/")}
    assert got[495.0]["call"] == pytest.approx(g["/gex/495.0/call"] * 0.5)
    assert got[495.0]["put"] == g["/gex/495.0/put"]
