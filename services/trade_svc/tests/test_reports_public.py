"""The public report worker: every refusal in order, what a run writes, and the
two ways its report differs from the owner's."""
import datetime as dt
import sqlite3
from zoneinfo import ZoneInfo

import pytest

from services.trade_svc import compute, handlers
from services.trade_svc import reports_public as rp
from shared import iv_history as ivh
from shared import public_reports as pr
from shared import public_scan
from shared.bus import Bus
from shared.bus.client import reset_fake_bus
from shared.contracts.envelope import Command

CT = ZoneInfo("America/Chicago")
T0 = dt.datetime(2026, 12, 29, 20, 0, tzinfo=CT)


@pytest.fixture
def bus():
    reset_fake_bus()
    return Bus(fake=True)


@pytest.fixture
def runs(monkeypatch):
    class Runs(list):
        answer = {"symbol": "TSLA", "html": "<h1>R</h1>", "markdown": "M"}
        now = T0
    calls = Runs()

    def build(symbol):
        calls.append(symbol)
        if isinstance(calls.answer, Exception):
            raise calls.answer
        return calls.answer
    monkeypatch.setattr(rp, "build", build)
    monkeypatch.setattr(rp, "_now", lambda: calls.now)
    return calls


def _ask(bus, runs, symbol="TSLA", age_s=0):
    ts = (runs.now - dt.timedelta(seconds=age_s)).astimezone(dt.timezone.utc).isoformat()
    rp.handle(bus, Command(type=pr.COMMAND_TYPE, args={"symbol": symbol}, ts=ts))
    env = bus.cache_get(pr.cache_key(pr.answer_view(symbol)))
    return env.payload["outcome"] if env else None


def test_one_run_builds_both_reports_and_the_next_click_reuses_them(bus, runs):
    assert _ask(bus, runs) == "done"
    held = bus.cache_get(pr.cache_key(pr.result_view("TSLA"))).payload
    assert held["html"] == "<h1>R</h1>" and held["markdown"] == "M"
    runs.now += dt.timedelta(minutes=1)
    assert _ask(bus, runs) == "cached"
    assert runs == ["TSLA"]
    runs.now += dt.timedelta(minutes=pr.limits()["result_ttl_min"])
    assert _ask(bus, runs) == "done" and len(runs) == 2


def test_the_owners_views_are_never_written(bus, runs):
    _ask(bus, runs)
    assert bus.cache_get(handlers.CACHE_DEEPDIVE) is None
    assert bus.cache_get(handlers.CACHE_DEEPDIVE_QUERY) is None


def test_every_visitor_key_expires(bus, runs):
    _ask(bus, runs)
    for view in (pr.result_view("TSLA"), pr.answer_view("TSLA")):
        assert bus._r.ttl(pr.cache_key(view)) > 0


@pytest.mark.parametrize("raw", ["", None, "../x", 7])
def test_a_string_that_is_no_ticker_runs_nothing(bus, runs, raw):
    rp.handle(bus, Command(type=pr.COMMAND_TYPE, args={"symbol": raw}))
    assert runs == []


@pytest.mark.parametrize("age_s", [pr.DEFAULTS["limits"]["max_wait_sec"] + 1, -120])
def test_a_replayed_or_future_request_runs_nothing(bus, runs, age_s):
    assert _ask(bus, runs, age_s=age_s) == "expired"
    assert runs == []


@pytest.mark.parametrize("answer,outcome", [(None, "no_data"),
                                            (RuntimeError("x"), "error")])
def test_a_failed_symbol_is_answered_from_memory_then_tried_again(bus, runs, answer, outcome):
    runs.answer = answer
    assert _ask(bus, runs) == outcome
    window = pr.limits()["negative_ttl_min"]
    runs.now += dt.timedelta(minutes=window - 1)
    assert _ask(bus, runs) == outcome and len(runs) == 1
    # Asking again did not extend the window.
    runs.now += dt.timedelta(minutes=2)
    assert _ask(bus, runs) == outcome and len(runs) == 2


def test_the_days_budget_stops_runs_and_resets_tomorrow(bus, runs, monkeypatch):
    lim = {**pr.limits(), "daily_budget": 2}
    monkeypatch.setattr(pr, "limits", lambda: lim)
    assert [_ask(bus, runs, s) for s in ("TSLA", "NVDA", "AMD")] == [
        "done", "done", "budget"]
    assert _ask(bus, runs, "TSLA") == "cached"      # a refusal of nothing: free
    runs.now += dt.timedelta(days=1)
    assert _ask(bus, runs, "AMD") == "done"


# ── the report itself ───────────────────────────────────────────────────────

def _exp(**over):
    return {"expiration": "2027-01-15", "dte": 17, "atm_iv": 40.0, "straddle": 23.45,
            "implied_move_pct": 6.7, "put_call_oi": 1.0, "max_pain": 300,
            "risk_reversal_25d": 1.0, **over}


def _result():
    first = _exp()
    return {"symbol": "TSLA", "quote": {}, "technicals": {}, "fundamentals": {},
            "ranks": {}, "takeaways": ["prices a 6.7% move."],
            "options": {"available": True, "expirations": [first, _exp(straddle=34.56)],
                        "front": first, "implied_move_pct": 6.7}}


@pytest.mark.parametrize("on", [True, False])
def test_the_one_quotes_switch_decides_the_straddle_figures(monkeypatch, on):
    monkeypatch.setattr(public_scan, "show_leg_quotes", lambda: on)
    result = _result()
    monkeypatch.setattr(compute, "_deep_dive_result",
                        lambda symbol, open_conn=None: (result, "TSLA"))
    out = rp.build("TSLA")
    for text in (out["html"], out["markdown"]):
        for figure in ("23.45", "34.56", "6.7"):
            assert (figure in text) is on, figure
    assert result["options"]["front"]["straddle"] == 23.45      # never edited in place


def test_a_symbol_the_engine_cannot_read_has_no_reports(monkeypatch):
    monkeypatch.setattr(compute, "_deep_dive_result",
                        lambda symbol, open_conn=None: (None, symbol))
    assert rp.build("NOPE") is None


def test_a_strangers_request_never_writes_the_volatility_history(tmp_path, monkeypatch):
    import repo_paths
    path = tmp_path / "iv.db"
    conn = ivh.init_db(path)
    for sym in ("TSLA", "NVDA"):
        conn.execute("INSERT INTO iv_snapshots (symbol, snapshot_date, cm30_iv, captured_at)"
                     " VALUES (?, '2026-12-28', 40, 'x')", (sym,))
    ivh.close_db(conn)
    monkeypatch.setattr(repo_paths, "IV_HISTORY_DB", path)
    scratch = rp._scratch_iv_conn("TSLA")
    assert [r[0] for r in scratch.execute("SELECT symbol FROM iv_snapshots")] == ["TSLA"]
    scratch.execute("DELETE FROM iv_snapshots")
    ivh.close_db(scratch)
    with sqlite3.connect(path) as check:
        assert check.execute("SELECT COUNT(*) FROM iv_snapshots").fetchone()[0] == 2


def test_the_worker_hands_the_engine_the_scratch_store(monkeypatch):
    seen = {}

    def fake(symbol, open_conn=None):
        seen["conn"] = open_conn
        return None, symbol
    monkeypatch.setattr(compute, "_deep_dive_result", fake)
    monkeypatch.setattr(rp, "_scratch_iv_conn", lambda s: ("scratch", s))
    rp.build("SPX")
    assert seen["conn"]() == ("scratch", "$SPX")


def test_the_service_reads_the_public_stream():
    from services.trade_svc import app
    import inspect
    assert "(public_reports.STREAM, reports_public.handle)" in inspect.getsource(app)
