"""Collecting /ES and /NQ gamma on the Globex cadence (futures gamma, Task 8).

The futures poll is its own gate and its own branch: it never touches the
equity collection's symbols, slot, carry or priority lane. It writes only the
four dealer views (gex, charm, dex, vanna) for the futures symbols, with
``feed = 'tastytrade'``, and runs none of the per-chain hooks (flow alerts,
bought/sold, traded premium, HIRO): Ruling F of the build.
"""
import datetime as dt
import logging
import sqlite3
import sys
from zoneinfo import ZoneInfo

import pytest

from services.options_svc import futures_collect, handlers, raw_shadow, scheduler
from shared import feeds_config, raw_store
from shared.raw_minute import RawMinute

sys.path.insert(0, str(__import__("repo_paths").OPTIONS_SCANNER))
import gex_collector as gc  # noqa: E402
import gex_history_db as gh  # noqa: E402
from gamma_tool import GammaEngine  # noqa: E402

CT = ZoneInfo("America/Chicago")


def _ct(y, mo, d, h, mi, s=0):
    return dt.datetime(y, mo, d, h, mi, s, tzinfo=CT)


@pytest.fixture
def mode(monkeypatch):
    def _set(value):
        monkeypatch.setattr(feeds_config, "futures_gamma", lambda: value)
    return _set


# ── the gate ─────────────────────────────────────────────────────────────────
# 2026-12-14 is a Monday, 2026-12-19 a Saturday, 2026-12-20 a Sunday.

def test_futures_gex_due_off_by_default():
    # The tracked config ships the futures gamma off.
    assert feeds_config.futures_gamma() == "off"
    due, slot = scheduler.futures_gex_due(_ct(2026, 12, 14, 10, 0), None)
    assert due is False and slot is None


def test_futures_gex_due_off_when_mode_is_off(mode):
    mode("off")
    assert scheduler.futures_gex_due(_ct(2026, 12, 14, 10, 0), None)[0] is False


@pytest.mark.parametrize("value", ["collect", "show"])
def test_futures_gex_due_every_minute_in_the_day(mode, value):
    mode(value)
    due, slot = scheduler.futures_gex_due(_ct(2026, 12, 14, 10, 0), None)
    assert due is True
    again, same = scheduler.futures_gex_due(_ct(2026, 12, 14, 10, 0, 30), slot)
    assert again is False and same == slot
    nxt, slot2 = scheduler.futures_gex_due(_ct(2026, 12, 14, 10, 1), slot)
    assert nxt is True and slot2 != slot


def test_futures_gex_due_every_five_minutes_at_night(mode):
    mode("collect")
    due, slot = scheduler.futures_gex_due(_ct(2026, 12, 14, 17, 0), None)
    assert due is True
    for minute in (1, 3, 4):
        d, s = scheduler.futures_gex_due(_ct(2026, 12, 14, 17, minute), slot)
        assert d is False and s == slot, minute
    due5, slot5 = scheduler.futures_gex_due(_ct(2026, 12, 14, 17, 5), slot)
    assert due5 is True and slot5 != slot
    # the night's slots are the clock's :00, :05, ... (02:10 opens one, 02:13 not)
    d10, s10 = scheduler.futures_gex_due(_ct(2026, 12, 15, 2, 10), slot5)
    assert d10 is True
    assert scheduler.futures_gex_due(_ct(2026, 12, 15, 2, 13), s10)[0] is False


def test_futures_gex_due_switches_to_the_day_cadence_at_seven(mode):
    mode("collect")
    _, slot = scheduler.futures_gex_due(_ct(2026, 12, 15, 6, 55), None)
    assert scheduler.futures_gex_due(_ct(2026, 12, 15, 6, 58), slot)[0] is False
    due, slot7 = scheduler.futures_gex_due(_ct(2026, 12, 15, 7, 0), slot)
    assert due is True
    assert scheduler.futures_gex_due(_ct(2026, 12, 15, 7, 1), slot7)[0] is True


def test_futures_gex_due_not_in_halt_or_saturday(mode):
    mode("collect")
    for now in (_ct(2026, 12, 14, 16, 0), _ct(2026, 12, 14, 16, 30),   # daily halt
                _ct(2026, 12, 19, 10, 0),                                # Saturday
                _ct(2026, 12, 20, 12, 0)):                               # Sunday before the open
        due, slot = scheduler.futures_gex_due(now, None)
        assert due is False and slot is None, now
    # Sunday evening's open is in
    assert scheduler.futures_gex_due(_ct(2026, 12, 20, 17, 0), None)[0] is True


def test_equity_gex_due_unchanged(mode):
    # The futures switch moves nothing on the equity gate.
    for value in ("off", "collect", "show"):
        mode(value)
        assert scheduler.gex_due(_ct(2026, 12, 14, 10, 0), None)[0] is True
        assert scheduler.gex_due(_ct(2026, 12, 14, 17, 0), None)[0] is False
        assert scheduler.gex_due(_ct(2026, 12, 19, 10, 0), None)[0] is False
        assert scheduler.gex_due(_ct(2026, 12, 14, 10, 0),
                                 scheduler._gex_slot_key(_ct(2026, 12, 14, 10, 0)))[0] is False


# ── the collection ───────────────────────────────────────────────────────────

EXP = "2026-12-16:1"


def _leg(iv, oi, delta, gamma, vol, mark, mult):
    return [{"volatility": iv, "openInterest": oi, "delta": delta, "gamma": gamma,
             "daysToExpiration": 1, "totalVolume": vol, "mark": mark,
             "bid": mark - 0.25, "ask": mark + 0.25, "multiplier": mult}]


def _fut_chain(symbol, spot, mult):
    k = [spot - 25.0, spot, spot + 25.0]
    calls = {str(k[0]): _leg(18.0, 900, 0.70, 0.004, 300, 40.0, mult),
             str(k[1]): _leg(16.0, 2000, 0.50, 0.006, 900, 22.0, mult),
             str(k[2]): _leg(17.0, 1200, 0.30, 0.004, 400, 9.0, mult)}
    puts = {str(k[0]): _leg(19.0, 1100, -0.30, 0.004, 350, 9.5, mult),
            str(k[1]): _leg(17.0, 2100, -0.50, 0.006, 800, 21.0, mult),
            str(k[2]): _leg(18.0, 1000, -0.70, 0.004, 200, 39.0, mult)}
    return {"symbol": symbol, "underlyingPrice": spot, "feed": "tastytrade",
            "callExpDateMap": {EXP: calls}, "putExpDateMap": {EXP: puts}}


class _Resp:
    def __init__(self, status, data=None):
        self.status_code = status
        self._data = data

    def json(self):
        return self._data


class _Client:
    """A proxy client double that records every call and its arguments."""

    class Options:
        class ContractType:
            ALL = "ALL"

    supports_priority = True
    supports_caller = True

    def __init__(self, answers):
        self.answers = answers
        self.calls = []
        self.quotes = []

    def get_option_chain(self, symbol, **kw):
        self.calls.append((symbol, kw))
        ans = self.answers.get(symbol)
        return ans(symbol) if callable(ans) else ans

    def get_quotes(self, symbols, **kw):     # must never be asked
        self.quotes.append(symbols)
        raise AssertionError("the futures poll asked for quotes")


def _db():
    conn = sqlite3.connect(":memory:")
    gh.init_schema(conn)
    return conn


def _ok_client():
    return _Client({"/ES": _Resp(200, _fut_chain("/ES", 6000.0, 50.0)),
                    "/NQ": _Resp(200, _fut_chain("/NQ", 21000.0, 20.0))})


NOW = _ct(2026, 12, 15, 10, 7, 25)
TS = int(_ct(2026, 12, 15, 10, 7).timestamp())


def test_collect_futures_writes_rows_with_feed_tastytrade(mode):
    mode("collect")
    conn, client = _db(), _ok_client()
    n = futures_collect.collect(now=NOW, client=client, conn=conn)
    assert n == 2
    rows = conn.execute("SELECT symbol, view, ts, feed, spot FROM snapshots").fetchall()
    got = {(s, v) for s, v, *_ in rows}
    assert got == {(s, v) for s in ("/ES", "/NQ")
                   for v in ("gex", "charm", "dex", "vanna")}
    assert {r[2] for r in rows} == {TS}                    # the collection minute
    assert {r[3] for r in rows} == {"tastytrade"}
    spots = {s: sp for s, v, _ts, _f, sp in rows if v == "gex"}
    assert spots == {"/ES": 6000.0, "/NQ": 21000.0}


def test_collect_futures_uses_the_contract_multiplier():
    """/ES at 50 a point: the stored net gamma is half what 100 would give."""
    chain = _fut_chain("/ES", 6000.0, 50.0)
    conn = _db()
    futures_collect.derive(conn, TS, [("/ES", chain)], engine=GammaEngine())
    es = conn.execute("SELECT net_total FROM snapshots WHERE symbol='/ES' AND view='gex'").fetchone()[0]
    c100 = _fut_chain("/ES", 6000.0, 100.0)
    conn2 = _db()
    futures_collect.derive(conn2, TS, [("/ES", c100)], engine=GammaEngine())
    es100 = conn2.execute("SELECT net_total FROM snapshots WHERE symbol='/ES' AND view='gex'").fetchone()[0]
    assert es100 != 0 and es == pytest.approx(es100 / 2)


def test_collect_futures_writes_no_premium_view_and_no_premium_totals(mode):
    """Ruling F: no prem / tprem view, and the gex rows' premium totals (priced
    at 100 a contract) stay empty for a future."""
    mode("collect")
    conn = _db()
    futures_collect.collect(now=NOW, client=_ok_client(), conn=conn)
    views = {v for (v,) in conn.execute("SELECT DISTINCT view FROM snapshots")}
    assert "prem" not in views and "tprem" not in views
    prem = conn.execute("SELECT call_prem, put_prem FROM snapshots").fetchall()
    assert set(prem) == {(None, None)}
    vols = conn.execute("SELECT call_vol, put_vol FROM snapshots WHERE view='gex'").fetchall()
    assert all(c and p for c, p in vols)           # contract counts are kept


def test_collect_futures_runs_no_chain_hook(mode, monkeypatch):
    """Ruling F: nothing per-chain (flow alerts, bought/sold, traded premium,
    HIRO) sees a futures chain, and nothing beside the poll is written."""
    mode("collect")
    seen = {}
    real = gc.derive_minute

    def spy(engine, conn, minute, on_chain=None, **kw):
        seen["on_chain"], seen["kw"] = on_chain, kw
        return real(engine, conn, minute, on_chain=on_chain, **kw)

    monkeypatch.setattr(gc, "derive_minute", spy)
    from services.options_svc import collect_derive, hiro_store, traded_premium

    def boom(*a, **k):
        raise AssertionError("a per-chain hook ran for a future")

    monkeypatch.setattr(collect_derive, "build_context", boom)
    monkeypatch.setattr(hiro_store, "write_rows", boom)
    monkeypatch.setattr(traded_premium, "write_rows", boom)
    conn = _db()
    assert futures_collect.collect(now=NOW, client=_ok_client(), conn=conn) == 2
    assert seen["on_chain"] is None and seen["kw"] == {"premium": False}
    tables = {t for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for t in ("hiro_minutes", "flow_contract_days"):
        if t in tables:
            assert conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] == 0


def test_collect_futures_asks_the_proxy_off_the_priority_lane(mode):
    mode("collect")
    client = _ok_client()
    futures_collect.collect(now=NOW, client=client, conn=_db())
    assert [s for s, _ in client.calls] == ["/ES", "/NQ"]
    for _sym, kw in client.calls:
        assert "priority" not in kw and "max_age" not in kw
        assert kw["contract_type"] == "ALL"
        assert kw["from_date"] == dt.date(2026, 12, 15)
        assert kw["to_date"] == dt.date(2026, 12, 22)
        assert kw["caller"] == "futures_gamma"
    assert client.quotes == []


def test_collect_futures_window_starts_at_the_session_date(mode):
    """At 18:00 on Friday the session is Monday's."""
    mode("collect")
    client = _ok_client()
    futures_collect.collect(now=_ct(2026, 12, 18, 18, 0), client=client, conn=_db())
    assert client.calls[0][1]["from_date"] == dt.date(2026, 12, 21)


def test_collect_futures_skips_a_503_without_a_row(mode, caplog):
    mode("collect")
    client = _Client({"/ES": _Resp(503, {"error": "futures chain unavailable"}),
                      "/NQ": _Resp(200, _fut_chain("/NQ", 21000.0, 20.0))})
    conn = _db()
    futures_collect.reset_state()
    with caplog.at_level(logging.INFO, logger=futures_collect.log.name):
        assert futures_collect.collect(now=NOW, client=client, conn=conn) == 1
        futures_collect.collect(now=_ct(2026, 12, 15, 10, 8), client=client, conn=conn)
        futures_collect.collect(now=_ct(2026, 12, 15, 10, 9), client=client, conn=conn)
    syms = {s for (s,) in conn.execute("SELECT DISTINCT symbol FROM snapshots")}
    assert syms == {"/NQ"}
    es_lines = _state_lines(caplog, "/ES")
    assert len(es_lines) == 1                      # once per state change, not per minute
    assert es_lines[0].levelno <= logging.WARNING
    # back again: one more line, then quiet
    client.answers["/ES"] = _Resp(200, _fut_chain("/ES", 6000.0, 50.0))
    caplog.clear()
    with caplog.at_level(logging.INFO, logger=futures_collect.log.name):
        futures_collect.collect(now=_ct(2026, 12, 15, 10, 10), client=client, conn=conn)
        futures_collect.collect(now=_ct(2026, 12, 15, 10, 11), client=client, conn=conn)
    assert len(_state_lines(caplog, "/ES")) == 1


def _state_lines(caplog, symbol):
    """The state-change lines naming ``symbol`` (the per-poll write-time line,
    which names every symbol written, is not one)."""
    return [r for r in caplog.records if symbol in r.getMessage()
            and "derived and committed" not in r.getMessage()]


def test_collect_futures_survives_a_raising_client(mode):
    mode("collect")

    def explode(symbol):
        raise RuntimeError("proxy down")

    client = _Client({"/ES": explode, "/NQ": _Resp(200, _fut_chain("/NQ", 21000.0, 20.0))})
    conn = _db()
    assert futures_collect.collect(now=NOW, client=client, conn=conn) == 1


def test_collect_futures_does_nothing_when_off(mode):
    mode("off")
    client = _ok_client()
    assert futures_collect.collect(now=NOW, client=client, conn=_db()) == 0
    assert client.calls == []


# ── the handler: what it publishes after ─────────────────────────────────────

# Overnight: the equity collection is closed, so the futures branch publishes
# (by day the equity branch owns those publishes: test_futures_matrix.py).
NIGHT = _ct(2026, 12, 15, 21, 0)


def _handler_spies(monkeypatch, current="$SPX"):
    calls = []
    monkeypatch.setattr(futures_collect, "collect", lambda *a, **k: calls.append("collect") or 2)
    for name in ("publish_matrix", "publish_gamma_symbols", "refresh_gamma_current",
                 "collect_gex_history", "run_flow_alerts", "publish_net_premium",
                 "publish_flow_skew"):
        monkeypatch.setattr(handlers, name, lambda bus, _n=name: calls.append(_n))
    monkeypatch.setattr(handlers, "refresh_gamma",
                        lambda bus, sym: calls.append(("refresh_gamma", sym)))
    monkeypatch.setattr(handlers, "_current_gamma_symbol", lambda bus: current)
    return calls


def test_collect_futures_gex_publishes_nothing_in_collect_mode(mode, monkeypatch):
    mode("collect")
    calls = _handler_spies(monkeypatch)
    handlers.collect_futures_gex(object(), now=NIGHT)
    assert calls == ["collect"]


def test_collect_futures_gex_publishes_in_show_mode(mode, monkeypatch):
    mode("show")
    calls = _handler_spies(monkeypatch)
    handlers.collect_futures_gex(object(), now=NIGHT)
    assert calls == ["collect", "publish_matrix", "publish_gamma_symbols"]


def test_collect_futures_gex_refreshes_gamma_only_for_a_future_on_screen(mode, monkeypatch):
    mode("show")
    calls = _handler_spies(monkeypatch, current="/ES")
    handlers.collect_futures_gex(object(), now=NIGHT)
    assert calls == ["collect", "publish_matrix", "publish_gamma_symbols",
                     ("refresh_gamma", "/ES")]


def test_collect_futures_gex_publish_failure_is_contained(mode, monkeypatch):
    mode("show")
    calls = _handler_spies(monkeypatch, current="/NQ")

    def bad(bus):
        raise RuntimeError("matrix")

    monkeypatch.setattr(handlers, "publish_matrix", bad)
    handlers.collect_futures_gex(object(), now=NIGHT)
    assert calls == ["collect", "publish_gamma_symbols", ("refresh_gamma", "/NQ")]


# ── the raw feed's shadow never compares a future ─────────────────────────────

def _eq_chain(symbol="SPY"):
    exp = "2026-12-16:1"
    leg = lambda iv, oi, d, g, v, m: [{"volatility": iv, "openInterest": oi,  # noqa: E731
                                       "delta": d, "gamma": g, "daysToExpiration": 1,
                                       "totalVolume": v, "mark": m,
                                       "bid": m - 0.05, "ask": m + 0.05}]
    return {"symbol": symbol, "underlyingPrice": 500.0,
            "callExpDateMap": {exp: {"500.0": leg(20.0, 2000, 0.52, 0.06, 900, 4.2)}},
            "putExpDateMap": {exp: {"500.0": leg(21.0, 2200, -0.48, 0.06, 800, 4.0)}}}


def test_raw_shadow_ignores_futures_rows_at_the_same_minute(tmp_path, mode):
    """Futures never enter the raw store; a futures row written at an equity
    minute must not read as a chain the raw minute lost."""
    mode("collect")
    conn = _db()
    gh.init_term_schema(conn)
    minute = RawMinute(ts=TS, chains=[("SPY", _eq_chain())], symbols=["SPY"])
    gc.derive_minute(GammaEngine(), conn, minute)
    futures_collect.collect(now=NOW, client=_ok_client(), conn=conn)
    raw_store.write_minute("2026-12-15", minute, root=tmp_path)
    out = raw_shadow.compare_minute("2026-12-15", TS, conn, root=tmp_path)
    assert out["diffs"] == []


def test_equity_derive_minute_unchanged_by_the_premium_switch():
    """The default derive still writes the prem view and its totals."""
    conn = _db()
    gc.derive_minute(GammaEngine(), conn,
                     RawMinute(ts=TS, chains=[("SPY", _eq_chain())], symbols=["SPY"]))
    views = {v for (v,) in conn.execute("SELECT DISTINCT view FROM snapshots")}
    assert views == {"gex", "charm", "dex", "vanna", "prem"}
    assert conn.execute("SELECT call_prem FROM snapshots WHERE view='gex'").fetchone()[0]
