"""A contract priced under its no-arbitrage floor is not a market.

Prod, 2026-12-09. SOFI's Dec 11 12 call was priced near 1.12-1.19 while SOFI
stood at 13.23-13.41 (intrinsic 1.23-1.41), and the contract was TRADING at
1.27-1.40 (OPRA prints). The other three legs of a 12/12.5/13.5/14 call condor
were priced where they traded. So the hourly idea posted the condor at a 0.142
debit against a fair ~0.33, and the Ledger's 08:51 mark put it at -0.01 (a long
condor can never be worth less than nothing) and stopped it out for -$760.

Two places read that price, and each now asks ``shared.quotes.below_floor``:
the strategy builders' parse leaves the contract out, so no structure is priced
off it, and a Ledger mark refuses the leg, so the row keeps its last mark.
"""
import datetime as dt
import json

import pytest

import signal_repricer as sr
import strategy_scanner as ssn
import structure_marks as sm

# Two days out from whenever the suite runs, so the floor's discounting is the
# SOFI case's and no fixture date can drift into the past.
EXP = (dt.date.today() + dt.timedelta(days=2)).isoformat()
SPOT = 13.41                       # SOFI at the 08:51 mark


def _c(strike, bid, ask, delta, mark=None):
    return [{"strike": strike, "delta": delta, "bid": bid, "ask": ask,
             "mark": mark if mark is not None else round((bid + ask) / 2, 4),
             "theta": -0.01, "vega": 0.01, "gamma": 0.1, "volatility": 60.0,
             "totalVolume": 10, "openInterest": 100}]


def _chain(c12, spot=SPOT):
    """The four condor strikes, the 12 call as given and the rest as they traded."""
    return {"underlyingPrice": spot, "dividendYield": 0.0,
            "callExpDateMap": {f"{EXP}:2": {
                "12.0": c12,
                "12.5": _c(12.5, 1.00, 1.04, 0.85),
                "13.5": _c(13.5, 0.29, 0.31, 0.45),
                "14.0": _c(14.0, 0.11, 0.13, 0.22)}},
            "putExpDateMap": {}}


STALE_12C = _c(12.0, 1.10, 1.28, 0.95)     # mid 1.19, under the 1.41 floor
SANE_12C = _c(12.0, 1.40, 1.52, 0.95)      # mid 1.46, as it traded


@pytest.fixture(autouse=True)
def _fresh():
    ssn.clear_parse_cache()
    sr.clear_chain_cache()
    yield
    ssn.clear_parse_cache()
    sr.clear_chain_cache()


# ── the strategy builders' parse ───────────────────────────────────────────

def test_a_contract_priced_under_its_floor_is_left_out_of_the_parse():
    strikes = ssn.extract_options(_chain(STALE_12C), "call", 0, 10)[EXP]["strikes"]
    assert 12.0 not in strikes
    assert {12.5, 13.5, 14.0} <= set(strikes)


def test_a_contract_priced_over_its_floor_stays():
    strikes = ssn.extract_options(_chain(SANE_12C), "call", 0, 10)[EXP]["strikes"]
    assert strikes[12.0]["mark"] == pytest.approx(1.46)


def test_the_check_reads_the_mark_the_builders_price_with():
    # A fine bid and offer, but the published mark the builders use is stale.
    leg = _c(12.0, 1.40, 1.52, 0.95, mark=1.12)
    assert 12.0 not in ssn.extract_options(_chain(leg), "call", 0, 10)[EXP]["strikes"]


def test_a_chain_with_no_spot_skips_the_check():
    chain = _chain(STALE_12C)
    del chain["underlyingPrice"]
    assert 12.0 in ssn.extract_options(chain, "call", 0, 10)[EXP]["strikes"]


def test_the_switch_turns_the_check_off(monkeypatch):
    monkeypatch.setattr(ssn._scfg, "quote_floor",
                        lambda: {"enabled": False, "tolerance": 0.05, "tolerance_pct": 2.0})
    assert 12.0 in ssn.extract_options(_chain(STALE_12C), "call", 0, 10)[EXP]["strikes"]


def test_the_tolerance_is_read_from_config(monkeypatch):
    # A tolerance wider than the gap (1.41 - 1.19) keeps the contract.
    monkeypatch.setattr(ssn._scfg, "quote_floor",
                        lambda: {"enabled": True, "tolerance": 0.30, "tolerance_pct": 0.0})
    assert 12.0 in ssn.extract_options(_chain(STALE_12C), "call", 0, 10)[EXP]["strikes"]


# ── a Ledger mark ──────────────────────────────────────────────────────────

LEGS = [{"side": "long", "kind": "call", "strike": 12.0, "expiration": EXP, "qty": 1},
        {"side": "short", "kind": "call", "strike": 12.5, "expiration": EXP, "qty": 1},
        {"side": "short", "kind": "call", "strike": 13.5, "expiration": EXP, "qty": 1},
        {"side": "long", "kind": "call", "strike": 14.0, "expiration": EXP, "qty": 1}]
ROW = {"trade_id": "6792e1ed", "symbol": "SOFI", "strategy": "CONDOR_CALL",
       "entry_credit": -0.142, "legs_json": json.dumps(LEGS)}


def test_the_sofi_stop_mark_is_refused():
    rep = sm.value_from_chains(ROW, {EXP: _chain(STALE_12C)})
    assert rep["error"] == "leg under its floor"
    assert rep["current_value"] is None and rep["unrealized_pnl"] is None


def test_the_same_condor_on_its_traded_prices_is_marked():
    rep = sm.value_from_chains(ROW, {EXP: _chain(SANE_12C)})
    assert rep["error"] is None
    # 1.46 - 1.02 - 0.30 + 0.12: worth 0.26, bought for 0.142.
    assert rep["current_value"] == pytest.approx(-0.26)
    assert rep["unrealized_pnl"] == pytest.approx(11.8)


def test_a_mark_with_no_spot_skips_the_check():
    chain = _chain(STALE_12C)
    del chain["underlyingPrice"]
    assert sm.value_from_chains(ROW, {EXP: chain})["error"] is None


def test_the_mark_tolerance_is_read_from_config(monkeypatch):
    monkeypatch.setattr(sm._paper_limits, "mark_floor_tolerance", lambda: (0.30, 0.0))
    assert sm.value_from_chains(ROW, {EXP: _chain(STALE_12C)})["error"] is None
