import sqlite3
import tempfile
from pathlib import Path
from unittest.mock import MagicMock

import pytest

import gex_collector
from gamma_tool import GammaEngine
import gex_history_db as db


def _fake_chain_7_exps():
    """Build a minimal chain with 7 expirations, each with 3 strikes."""
    call_exp_map, put_exp_map = {}, {}
    exps = ["2026-04-29:0", "2026-04-30:1", "2026-05-01:2",
            "2026-05-02:3", "2026-05-05:6", "2026-05-09:10", "2026-05-16:17"]
    for exp in exps:
        call_exp_map[exp] = {
            "7100.0": [{"strike": 7100.0, "openInterest": 1000,
                        "gamma": 0.002, "volatility": 18, "delta": 0.6}],
            "7135.0": [{"strike": 7135.0, "openInterest": 5000,
                        "gamma": 0.005, "volatility": 18, "delta": 0.5}],
            "7170.0": [{"strike": 7170.0, "openInterest": 2000,
                        "gamma": 0.003, "volatility": 18, "delta": 0.4}],
        }
        put_exp_map[exp] = {
            "7100.0": [{"strike": 7100.0, "openInterest": 2000,
                        "gamma": 0.002, "volatility": 18, "delta": -0.4}],
            "7135.0": [{"strike": 7135.0, "openInterest": 4500,
                        "gamma": 0.005, "volatility": 18, "delta": -0.5}],
            "7170.0": [{"strike": 7170.0, "openInterest": 800,
                        "gamma": 0.003, "volatility": 18, "delta": -0.6}],
        }
    return {
        "underlyingPrice": 7135.9,
        "underlying": {"last": 7135.9},
        "callExpDateMap": call_exp_map,
        "putExpDateMap": put_exp_map,
    }


def test_compute_term_grid_keeps_top_5_expirations():
    chain = _fake_chain_7_exps()
    eng = GammaEngine()
    grid = eng.compute_term_grid(chain, top_n=5)
    assert len(grid["expirations"]) == 5
    assert grid["expirations"] == [
        "2026-04-29", "2026-04-30", "2026-05-01",
        "2026-05-02", "2026-05-05",
    ]
    assert grid["underlying_price"] == 7135.9


def test_compute_term_grid_call_heavy_strike_is_positive():
    chain = _fake_chain_7_exps()
    eng = GammaEngine()
    grid = eng.compute_term_grid(chain, top_n=5)
    cell = grid["cells"]["2026-04-29"][7170.0]
    assert cell["net_gex_usd"] > 0


def test_compute_term_grid_put_heavy_strike_is_negative():
    chain = _fake_chain_7_exps()
    eng = GammaEngine()
    grid = eng.compute_term_grid(chain, top_n=5)
    cell = grid["cells"]["2026-04-29"][7100.0]
    assert cell["net_gex_usd"] < 0


def test_compute_term_grid_carries_each_sides_open_interest():
    """The Open Interest tab draws these: contracts, per expiry and strike."""
    grid = GammaEngine().compute_term_grid(_fake_chain_7_exps(), top_n=5)
    cell = grid["cells"]["2026-04-30"][7135.0]
    assert (cell["call_oi"], cell["put_oi"]) == (5000.0, 4500.0)


def test_compute_term_grid_reads_a_one_sided_strike_as_zero_on_the_other():
    chain = _fake_chain_7_exps()
    del chain["putExpDateMap"]["2026-04-29:0"]["7170.0"]
    cell = GammaEngine().compute_term_grid(chain, top_n=5)["cells"]["2026-04-29"][7170.0]
    assert (cell["call_oi"], cell["put_oi"]) == (2000.0, 0.0)


def _two_roots_at_one_strike(chain):
    """A third Friday on a $SPX chain lists the AM-settled monthly (SPX) and the
    PM-settled weekly (SPXW) under ONE strike key. Both are open positions."""
    exp = "2026-04-30:1"
    chain["callExpDateMap"][exp]["7135.0"] = [
        {"symbol": "SPX   260430C07135000", "openInterest": 5000, "gamma": 0.005},
        {"symbol": "SPXW  260430C07135000", "openInterest": 3000, "gamma": 0.004},
    ]
    chain["putExpDateMap"][exp]["7135.0"] = [
        {"symbol": "SPX   260430P07135000", "openInterest": 4500, "gamma": 0.005},
        {"symbol": "SPXW  260430P07135000", "openInterest": 1500, "gamma": 0.006},
    ]
    return chain


def test_compute_term_grid_counts_every_contract_at_a_strike():
    """Fixed 2026-11-28: only the FIRST contract was read, so the SPXW weekly's
    open interest vanished from the Open Interest tab's bars, totals, walls and
    max pain on every third Friday."""
    chain = _two_roots_at_one_strike(_fake_chain_7_exps())
    cell = GammaEngine().compute_term_grid(chain, top_n=5)["cells"]["2026-04-30"][7135.0]
    assert (cell["call_oi"], cell["put_oi"]) == (8000.0, 6000.0)


def test_compute_term_grid_gex_sums_each_contract_with_its_own_gamma():
    """The same per-contract sum as the intraday GEX path (calc_from_chain)."""
    chain = _two_roots_at_one_strike(_fake_chain_7_exps())
    S = chain["underlyingPrice"]
    cell = GammaEngine().compute_term_grid(chain, top_n=5)["cells"]["2026-04-30"][7135.0]
    unit = S ** 2 * 100 * 0.01
    assert cell["call_gex_usd"] == pytest.approx((5000 * 0.005 + 3000 * 0.004) * unit)
    assert cell["put_gex_usd"] == pytest.approx((4500 * 0.005 + 1500 * 0.006) * unit)
    assert cell["net_gex_usd"] == pytest.approx(cell["call_gex_usd"] - cell["put_gex_usd"])


def test_compute_term_grid_reads_an_empty_contract_list_as_zero():
    chain = _fake_chain_7_exps()
    chain["callExpDateMap"]["2026-04-29:0"]["7100.0"] = []
    cell = GammaEngine().compute_term_grid(chain, top_n=5)["cells"]["2026-04-29"][7100.0]
    assert (cell["call_oi"], cell["call_gex_usd"]) == (0.0, 0.0)


def test_compute_term_grid_handles_missing_underlying():
    eng = GammaEngine()
    grid = eng.compute_term_grid({}, top_n=5)
    assert grid["expirations"] == []
    assert grid["cells"] == {}


def test_poll_term_once_writes_rows_to_db():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "t.db"
        conn = sqlite3.connect(path)
        try:
            db.init_term_schema(conn)
            client = MagicMock()
            client.get_option_chain.return_value = MagicMock(
                status_code=200, json=lambda: _fake_chain_7_exps())
            # Mock client.Options.ContractType.ALL - collector passes it through
            client.Options.ContractType.ALL = "ALL"
            eng = GammaEngine()
            gex_collector.poll_term_once(
                client, eng, conn,
                ts_iso="2026-04-29T09:30:00-05:00")
            rows = db.load_term_snapshot(conn, "2026-04-29T09:30:00-05:00", "SPX")
            # 5 expirations x 3 strikes = 15 rows
            assert len(rows) == 15
            assert all(r["underlying_price"] == 7135.9 for r in rows)
        finally:
            conn.close()


def test_poll_term_once_no_chain_no_rows():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "t.db"
        conn = sqlite3.connect(path)
        try:
            db.init_term_schema(conn)
            client = MagicMock()
            client.get_option_chain.return_value = MagicMock(
                status_code=500, json=lambda: None)
            client.Options.ContractType.ALL = "ALL"
            eng = GammaEngine()
            # Should not raise
            gex_collector.poll_term_once(
                client, eng, conn,
                ts_iso="2026-04-29T09:30:00-05:00")
            rows = db.load_term_snapshot(conn, "2026-04-29T09:30:00-05:00", "SPX")
            assert rows == []
        finally:
            conn.close()
