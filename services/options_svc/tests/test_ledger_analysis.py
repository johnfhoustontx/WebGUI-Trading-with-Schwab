"""Analyze on a Ledger row that is not a PCS / CCS / IC.

The credit-spread analyzer raised ``Unknown strategy: BEAR_PUT`` for every one
of them (2026-12-30). These drive ``compute.analyze_paper`` itself, through the
real pricing and the real exit rules, with only the store and the chain faked."""
import datetime as dt
import types

import pytest

from services.options_svc import compute, ledger_analysis

EXP = (dt.date.today() + dt.timedelta(days=30)).isoformat()


def _c(mid, delta, theta=-0.05, vega=0.10, gamma=0.02, iv=20.0):
    return [{"bid": round(mid - 0.01, 2), "ask": round(mid + 0.01, 2), "mark": mid,
             "delta": delta, "theta": theta, "vega": vega, "gamma": gamma,
             "volatility": iv}]


def _chain(long_put=4.00, short_put=2.50, spot=267.0):
    return {"underlyingPrice": spot, "callExpDateMap": {},
            "putExpDateMap": {f"{EXP}:30": {
                "268.0": _c(long_put, -0.52, theta=-0.09, vega=0.30),
                "265.0": _c(short_put, -0.40, theta=-0.07, vega=0.28)}}}


class _Client:
    Options = types.SimpleNamespace(ContractType=types.SimpleNamespace(ALL="ALL"))

    def __init__(self, chain):
        self.chain = chain

    def get_option_chain(self, symbol, **_kw):
        return types.SimpleNamespace(status_code=200, json=lambda: self.chain)


def _row(**over):
    row = {"trade_id": "T1", "status": "OPEN", "symbol": "IWM", "strategy": "BEAR_PUT",
           "expiration": EXP, "dte_at_entry": 30, "quantity": 2, "direction": "DEBIT",
           "legs": [{"kind": "put", "side": "long", "strike": 268.0, "expiration": EXP, "qty": 1},
                    {"kind": "put", "side": "short", "strike": 265.0, "expiration": EXP, "qty": 1}],
           "entry_credit": -1.306, "entry_debit": 130.60, "max_profit_total": 338.80,
           "max_loss_total": 261.20, "breakeven": "266.69",
           "short_strike": None, "long_strike": None}
    row.update(over)
    return row


@pytest.fixture
def analyze(monkeypatch):
    import paper_trader
    import signal_repricer

    def run(row, chain=None):
        signal_repricer.clear_chain_cache()
        monkeypatch.setattr(paper_trader, "get_all_trades", lambda: [row])
        monkeypatch.setattr(compute, "scan_earnings", lambda s: (True, None))
        monkeypatch.setattr(compute._proxy, "schwab_py_client", _Client(chain or _chain()))
        return compute.analyze_paper(row["trade_id"])

    yield run
    signal_repricer.clear_chain_cache()


def test_a_put_debit_spread_is_analyzed(analyze):
    out = analyze(_row())
    assert out["note"] is None
    assert out["action"] == "HOLD"
    m = out["metrics"]
    # (4.00 - 2.50) x 100 - 130.60 = 19.40 a contract, two contracts
    assert m["unrealized_pnl"] == pytest.approx(38.80)
    assert m["unrealized_pnl_pct"] == pytest.approx(11.5, abs=0.1)   # of 169.40
    assert m["underlying_now"] == 267.0 and m["dte_remaining"] == 30
    assert m["breakeven"] == 266.69 and m["target_pct"] == 50.0


def test_the_greeks_are_the_positions_own_and_no_probability_is_invented(analyze):
    d = analyze(_row())["detail"]
    assert d["short_delta"] == pytest.approx(-0.12)       # long -0.52, short -0.40
    assert d["net_theta"] == pytest.approx(-0.02)
    assert d["net_vega"] == pytest.approx(0.02)
    assert d["current_iv"] == 20.0
    assert d["pop_pct"] is None       # 1 - |net delta| means nothing for a debit


def test_a_missing_greek_is_absent_not_zero(analyze):
    chain = _chain()
    chain["putExpDateMap"][f"{EXP}:30"]["265.0"][0]["delta"] = -999.0
    assert analyze(_row(), chain)["detail"]["short_delta"] is None


def test_my_own_debit_trade_follows_the_ledgers_exit_rule(analyze):
    # 2.30 -> +99.40 a contract, past half of the 169.40 max profit
    out = analyze(_row(), _chain(4.80, 2.50))
    assert out["action"] == "TAKE PROFIT"
    assert "max profit" in out["rationale"]


@pytest.mark.parametrize("mids, action", [
    ((4.00, 2.50), "HOLD"),            # +19.40
    ((3.00, 2.50), "CLOSE"),           # -80.60, past its own -65.30 stop
    ((4.80, 2.50), "TAKE PROFIT"),     # +99.40, past its own +84.70 target
])
def test_a_trade_idea_follows_its_own_stop_and_target(analyze, mids, action):
    row = _row(source="trade_idea", stop_pnl=65.30, target_pnl=84.70)
    out = analyze(row, _chain(*mids))
    assert out["note"] is None and out["action"] == action
    assert "$65.30" in out["rationale"] or "$84.70" in out["rationale"]


def test_analyzing_never_changes_the_row(analyze):
    row = _row(source="trade_idea", stop_pnl=65.30, target_pnl=84.70)
    before = dict(row)
    analyze(row)
    assert row == before


def test_an_unbounded_trade_shows_no_percent_of_max_profit(analyze):
    row = _row(strategy="LONG_PUT", max_profit_total=None, entry_credit=-3.90,
               entry_debit=390.0, legs=_row()["legs"][:1])
    out = analyze(row)
    assert out["note"] is None
    assert out["metrics"]["unrealized_pnl"] == pytest.approx(20.0)
    assert out["metrics"]["unrealized_pnl_pct"] is None
    assert out["metrics"]["target_pct"] is None


def test_a_leg_with_no_market_says_so(analyze):
    chain = _chain()
    del chain["putExpDateMap"][f"{EXP}:30"]["265.0"]
    out = analyze(_row(), chain)
    assert out["detail"] is None and "missing leg quote" in out["note"]


def test_the_credit_spreads_keep_their_own_analyzer():
    for name in ("PCS", "CCS", "IC"):
        assert not ledger_analysis.handles(_row(strategy=name))
    for name in ("BEAR_PUT", "BULL_CALL", "LONG_CALL", "BUTTERFLY_PUT", "CONDOR_CALL",
                 "LONG_STRADDLE", "CALL_BACKSPREAD"):
        assert ledger_analysis.handles(_row(strategy=name))
    assert not ledger_analysis.handles({"strategy": "BEAR_PUT"})      # no legs to price
