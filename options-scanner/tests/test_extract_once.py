"""A chain is parsed once per scan, not once per builder (audit EF-04).

Each builder called ``extract_options`` on the same chain: 22 parses per symbol
per autoscan and 386 per Finder scan, about 30% of the autoscan's CPU. The
answer for a chain, a kind and a day range is now kept for the few most recent
chains. It is the same object each time, so callers treat it as read-only
(none writes to it).
"""
import copy

import pytest

import strategy_scanner as ssn


def _chain(mark=1.0):
    c = {"strike": 100.0, "delta": 0.3, "bid": mark - 0.05, "ask": mark + 0.05,
         "mark": mark, "theta": -0.1, "vega": 0.1, "gamma": 0.01, "volatility": 25.0,
         "totalVolume": 10, "openInterest": 100}
    return {"callExpDateMap": {"2030-01-18:30": {"100.0": [c]}},
            "putExpDateMap": {"2030-01-18:30": {"100.0": [dict(c, delta=-0.3)]}},
            "dividendYield": 1.0}


@pytest.fixture(autouse=True)
def _fresh():
    ssn.clear_parse_cache()
    yield
    ssn.clear_parse_cache()


def test_the_same_chain_is_parsed_once(monkeypatch):
    chain = _chain()
    calls = []
    real = ssn._parse_options
    monkeypatch.setattr(ssn, "_parse_options",
                        lambda *a: calls.append(a[1:]) or real(*a))
    first = ssn.extract_options(chain, "call", 0, 60)
    again = ssn.extract_options(chain, "call", 0, 60)
    assert again is first and len(calls) == 1
    ssn.extract_options(chain, "put", 0, 60)
    ssn.extract_options(chain, "call", 31, 60)
    assert len(calls) == 3


def test_the_answer_is_what_a_fresh_parse_gives():
    chain = _chain()
    assert ssn.extract_options(chain, "call", 0, 60) == ssn._parse_options(chain, "call", 0, 60)
    assert ssn.extract_options(chain, "call", 31, 60) == {}


def test_an_equal_but_different_chain_is_parsed_on_its_own():
    a, b = _chain(1.0), _chain(2.0)
    assert ssn.extract_options(a, "call", 0, 60)["2030-01-18"]["strikes"][100.0]["mark"] == 1.0
    assert ssn.extract_options(b, "call", 0, 60)["2030-01-18"]["strikes"][100.0]["mark"] == 2.0


def test_a_new_chain_at_a_reused_address_is_not_served_the_old_answer(monkeypatch):
    """``id`` can be reused once a chain is freed: the cache keeps the chain it
    parsed and checks it is the same object."""
    a = _chain(1.0)
    ssn.extract_options(a, "call", 0, 60)
    b = _chain(3.0)
    monkeypatch.setattr(ssn, "id", lambda obj: id(a) if obj is b else id(obj), raising=False)
    assert ssn.extract_options(b, "call", 0, 60)["2030-01-18"]["strikes"][100.0]["mark"] == 3.0


def test_only_the_last_few_chains_are_kept(monkeypatch):
    monkeypatch.setattr(ssn._scfg, "parse_chains_kept", lambda: 2)
    chains = [_chain(float(i + 1)) for i in range(3)]
    for c in chains:
        ssn.extract_options(c, "call", 0, 60)
    held = {id(entry[0]) for entry in ssn._PARSED.values()}
    assert held == {id(chains[1]), id(chains[2])}


def test_zero_kept_parses_every_time(monkeypatch):
    monkeypatch.setattr(ssn._scfg, "parse_chains_kept", lambda: 0)
    chain = _chain()
    assert ssn.extract_options(chain, "call", 0, 60) is not ssn.extract_options(chain, "call", 0, 60)


def _ladder():
    """Two expirations of 21 strikes each, enough for every builder to build."""
    import math
    out = {"callExpDateMap": {}, "putExpDateMap": {}, "dividendYield": 0.0,
           "underlyingPrice": 100.0}
    for key, dte in (("2030-01-18:10", 10), ("2030-02-15:38", 38)):
        for side, sign in (("callExpDateMap", 1), ("putExpDateMap", -1)):
            strikes = {}
            for k in range(80, 121, 2):
                d = sign / (1 + math.exp((k - 100) / 4 * sign))
                mark = max(0.05, round(abs(d) * 4 + max(0, sign * (100 - k)), 2))
                strikes[f"{float(k)}"] = [{
                    "strike": float(k), "delta": round(d, 3), "bid": mark - 0.05,
                    "ask": mark + 0.05, "mark": mark, "theta": -0.05, "vega": 0.1,
                    "gamma": 0.02, "volatility": 25.0, "totalVolume": 500,
                    "openInterest": 2000}]
            out[side][key] = strikes
    return out


def test_no_builder_writes_to_what_it_was_given():
    """The shared answer must stay as parsed after every builder has run."""
    chain = _ladder()
    ranges = [(k, lo, hi) for k in ("call", "put") for lo, hi in ((0, 60), (7, 60), (0, 15))]
    before = {r: copy.deepcopy(ssn.extract_options(chain, *r)) for r in ranges}
    built = ssn.build_groups(chain, "SPY", 100.0, 0.25, 0, 60, set(ssn.WINDOW_GROUPS))
    built += [("DEBIT", ssn.build_debit_verticals(chain, "SPY", 100.0, 0.25, 0, 60))]
    assert any(cands for _g, cands in built)
    assert {r: ssn.extract_options(chain, *r) for r in ranges} == before


@pytest.mark.parametrize("raw, want", [(4, 4), (0, 0), (64, 64), (65, 4), (-1, 4),
                                       ("4", 4), (True, 4), (2.0, 4)])
def test_the_setting_is_read_and_bounded(monkeypatch, raw, want):
    monkeypatch.setattr(ssn._scfg, "load", lambda: {"parse": {"chains_kept": raw}})
    assert ssn._scfg.parse_chains_kept() == want
