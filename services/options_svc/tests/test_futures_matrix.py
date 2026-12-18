"""The matrix and the Gamma symbol list carry /ES and /NQ (futures gamma, Task 9).

Futures rows and dropdown members appear ONLY while ``[futures] gamma`` is
``show``; ``off`` and ``collect`` publish exactly what they did before. A futures
row is read over its own Globex session (17:00 CT the evening before to 16:00),
carries the dealer fields, and leaves every flow and premium field blank (None),
never 0.0. The public Gamma list never gets a future in this build.
"""
import datetime as dt
import logging
import sqlite3
import sys
from zoneinfo import ZoneInfo

import pytest

from services.options_svc import (compute, futures_collect, futures_matrix,
                                  gamma_incremental, handlers)
from shared import feeds_config, public_gamma
from shared.contracts.options import MatrixSnapshot

sys.path.insert(0, str(__import__("repo_paths").OPTIONS_SCANNER))
import gex_collector as gc  # noqa: E402
import gex_history_db as gh  # noqa: E402

CT = ZoneInfo("America/Chicago")


def _ct(y, mo, d, h, mi, s=0):
    return dt.datetime(y, mo, d, h, mi, s, tzinfo=CT)


@pytest.fixture
def mode(monkeypatch):
    def _set(value):
        monkeypatch.setattr(feeds_config, "futures_gamma", lambda: value)
    return _set


# ── a store with futures rows in it ──────────────────────────────────────────

EXP = "2026-12-21:4"


def _leg(iv, oi, delta, gamma, vol, mark, mult):
    return [{"volatility": iv, "openInterest": oi, "delta": delta, "gamma": gamma,
             "daysToExpiration": 4, "totalVolume": vol, "mark": mark,
             "bid": mark - 0.25, "ask": mark + 0.25, "multiplier": mult}]


def _fut_chain(symbol, spot, mult, feed="tastytrade"):
    k = [spot - 25.0, spot, spot + 25.0]
    calls = {str(k[0]): _leg(18.0, 900, 0.70, 0.004, 300, 40.0, mult),
             str(k[1]): _leg(16.0, 2000, 0.50, 0.006, 900, 22.0, mult),
             str(k[2]): _leg(17.0, 1200, 0.30, 0.004, 400, 9.0, mult)}
    puts = {str(k[0]): _leg(19.0, 1100, -0.30, 0.004, 350, 9.5, mult),
            str(k[1]): _leg(17.0, 2100, -0.50, 0.006, 800, 21.0, mult),
            str(k[2]): _leg(18.0, 1000, -0.70, 0.004, 200, 39.0, mult)}
    out = {"symbol": symbol, "underlyingPrice": spot,
           "callExpDateMap": {EXP: calls}, "putExpDateMap": {EXP: puts}}
    if feed is not None:
        out["feed"] = feed
    return out


class _Resp:
    def __init__(self, data):
        self.status_code = 200
        self._data = data

    def json(self):
        return self._data


class _Client:
    class Options:
        class ContractType:
            ALL = "ALL"

    supports_caller = True

    def __init__(self, chains):
        self.chains = chains

    def get_option_chain(self, symbol, **kw):
        return _Resp(self.chains[symbol])


def _client(feed="tastytrade"):
    return _Client({"/ES": _fut_chain("/ES", 6000.0, 50.0, feed),
                    "/NQ": _fut_chain("/NQ", 21000.0, 20.0, feed)})


class _Shared:
    """The test's one in-memory connection, handed out with a close that does
    nothing, so a reader that closes its connection keeps the store."""

    def __init__(self, conn):
        self._conn = conn

    def close(self):
        pass

    def __getattr__(self, name):
        return getattr(self._conn, name)


class _GH:
    """``gex_history_db`` whose ``connect`` answers the shared connection."""

    def __init__(self, conn):
        self._conn = conn

    def connect(self, *a, **k):
        return _Shared(self._conn)

    def __getattr__(self, name):
        return getattr(gh, name)


def _store():
    conn = sqlite3.connect(":memory:")
    gh.init_schema(conn)
    return conn


# Thursday 2026-12-17 20:55 CT: the Globex session of Friday 12-18.
THU_2055 = _ct(2026, 12, 17, 20, 55)
THU_2100 = _ct(2026, 12, 17, 21, 0)


def _write_futures(conn, now, monkeypatch, feed="tastytrade"):
    monkeypatch.setattr(feeds_config, "futures_gamma", lambda: "collect")
    assert futures_collect.collect(now=now, client=_client(feed), conn=conn) == 2


def _matrix(monkeypatch, conn, now, value):
    monkeypatch.setattr(feeds_config, "futures_gamma", lambda: value)
    monkeypatch.setattr(compute, "_matrix_symbols", lambda: ["SPY"])
    monkeypatch.setattr(compute, "_matrix_gh", lambda: _GH(conn))
    monkeypatch.setattr(compute, "_matrix_eth_symbols", lambda: set())
    monkeypatch.setattr(compute, "_now_iso", lambda: "2026-12-17T21:00:00")
    # The equity session shown at 21:00 Thursday is Thursday's.
    return compute.build_matrix(scan_day={}, flow_cooldowns={},
                                today="2026-12-17",
                                session_date=dt.date(2026, 12, 17),
                                now_ts=int(now.timestamp()))


# ── the matrix ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("value", ["off", "collect"])
def test_matrix_has_no_futures_unless_show(monkeypatch, value):
    conn = _store()
    empty = _matrix(monkeypatch, conn, THU_2100, value)
    _write_futures(conn, THU_2055, monkeypatch)
    out = _matrix(monkeypatch, conn, THU_2100, value)
    assert [r["symbol"] for r in out["rows"]] == ["SPY"]
    assert out == empty            # byte-for-byte what it was with no futures


def test_matrix_futures_row_overnight(monkeypatch):
    """At 21:00 CT Thursday the futures rows are Friday's session (written at
    20:55 Thursday); the equity day Thursday would find none of them."""
    conn = _store()
    _write_futures(conn, THU_2055, monkeypatch)
    out = _matrix(monkeypatch, conn, THU_2100, "show")
    rows = {r["symbol"]: r for r in out["rows"]}
    assert set(rows) == {"SPY", "/ES", "/NQ"}
    assert rows["/ES"]["spot"] == 6000.0
    assert rows["/NQ"]["spot"] == 21000.0
    assert rows["/ES"]["flip"] is not None or rows["/ES"]["net_gex"] is not None
    assert rows["/ES"]["net_gex"] is not None
    # the equity day is untouched: SPY has no rows, and the envelope's
    # session_date is still the equity one
    assert rows["SPY"]["spot"] is None
    assert out["session_date"] == "2026-12-17"


def test_matrix_futures_row_reads_the_session_not_the_calendar_day(monkeypatch):
    """A row written Thursday 10:00 belongs to Thursday's session. At 21:00
    Friday's session is in force; with rows of its own it shows them alone,
    and with none yet the row falls back to Thursday's, and says so."""
    conn = _store()
    _write_futures(conn, _ct(2026, 12, 17, 10, 0), monkeypatch)
    out = _matrix(monkeypatch, conn, THU_2100, "show")
    es = next(r for r in out["rows"] if r["symbol"] == "/ES")
    assert es["futures_session"] == "2026-12-17"
    _write_futures(conn, THU_2055, monkeypatch)
    conn.execute("UPDATE snapshots SET spot = 6001.0 WHERE ts = ?",
                 (int(THU_2055.timestamp()),))
    out = _matrix(monkeypatch, conn, THU_2100, "show")
    es = next(r for r in out["rows"] if r["symbol"] == "/ES")
    assert es["futures_session"] == "2026-12-18"
    assert es["_open_spot"] == 6001.0          # Thursday's 10:00 row is not read


FLOW_FIELDS = ("pc_ratio", "net_prem_m", "call_prem", "put_prem",
               "n_signals", "n_alerts", "call_accel", "put_accel")


def test_futures_row_has_no_flow_fields(monkeypatch):
    conn = _store()
    _write_futures(conn, THU_2055, monkeypatch)
    out = _matrix(monkeypatch, conn, THU_2100, "show")
    rows = {r["symbol"]: r for r in out["rows"]}
    for sym in ("/ES", "/NQ"):
        for field in FLOW_FIELDS:
            assert rows[sym][field] is None, (sym, field)
        # the dealer fields are carried
        for field in ("spot", "net_gex", "gex_regime", "dealer_regime", "atm_iv"):
            assert field in rows[sym]
    # an equity row still carries its numbers
    assert rows["SPY"]["net_prem_m"] == 0.0
    assert rows["SPY"]["n_signals"] == 0


def test_futures_counts_stay_blank_even_if_a_payload_names_one(monkeypatch):
    conn = _store()
    _write_futures(conn, THU_2055, monkeypatch)
    monkeypatch.setattr(compute, "_count_scan_signals", lambda *a: {"/ES": 3})
    monkeypatch.setattr(compute, "_count_flow_alerts", lambda *a: {"/ES": 2})
    out = _matrix(monkeypatch, conn, THU_2100, "show")
    es = next(r for r in out["rows"] if r["symbol"] == "/ES")
    assert es["n_signals"] is None and es["n_alerts"] is None


def test_market_premium_leaves_the_futures_out(monkeypatch):
    conn = _store()
    _write_futures(conn, THU_2055, monkeypatch)
    off = _matrix(monkeypatch, conn, THU_2100, "off")
    show = _matrix(monkeypatch, conn, THU_2100, "show")
    assert show["premium"] == off["premium"]


def test_matrix_snapshot_contract_still_validates(monkeypatch):
    conn = _store()
    _write_futures(conn, THU_2055, monkeypatch)
    out = _matrix(monkeypatch, conn, THU_2100, "show")
    snap = MatrixSnapshot(**out)
    dumped = {r["symbol"]: r for r in snap.model_dump()["rows"]}
    assert dumped["/ES"]["net_prem_m"] is None
    assert dumped["/ES"]["spot"] == 6000.0


def test_cache_matrix_publishes_a_futures_matrix(monkeypatch):
    conn = _store()
    _write_futures(conn, THU_2055, monkeypatch)
    out = _matrix(monkeypatch, conn, THU_2100, "show")
    bus = _Bus()
    handlers._cache_matrix(bus, out)
    assert {r["symbol"] for r in bus.sets[handlers.CACHE_MATRIX]["rows"]} == {
        "SPY", "/ES", "/NQ"}


# ── the futures chain's feed ─────────────────────────────────────────────────

@pytest.mark.parametrize("feed", [None, "", "dxlink", "schwab"])
def test_a_futures_chain_is_always_recorded_as_tastytrade(monkeypatch, feed):
    """A /ES chain can only come from tastytrade: a missing or unknown feed key
    is never recorded as Schwab, nor left empty."""
    conn = _store()
    _write_futures(conn, THU_2055, monkeypatch, feed=feed)
    feeds = {f for (f,) in conn.execute("SELECT DISTINCT feed FROM snapshots")}
    assert feeds == {"tastytrade"}


def test_futures_collect_logs_its_write_time(monkeypatch, caplog):
    conn = _store()
    with caplog.at_level(logging.INFO, logger=futures_collect.log.name):
        _write_futures(conn, THU_2055, monkeypatch)
    lines = [r.getMessage() for r in caplog.records
             if r.levelno == logging.INFO and " ms" in r.getMessage()]
    assert len(lines) == 1
    assert "/ES" in lines[0] and "/NQ" in lines[0]


# ── the Gamma symbol list ────────────────────────────────────────────────────

class _Bus:
    def __init__(self):
        self.sets = {}

    def cache_set(self, key, value, **kw):
        self.sets[key] = value


_BASE = ["$SPX", "$VIX", "SPY", "QQQ", "$NDX", "IWM"]


@pytest.mark.parametrize("value", ["off", "collect"])
def test_gamma_symbols_unchanged_unless_show(monkeypatch, mode, value):
    mode(value)
    monkeypatch.setattr(gc, "collection_symbols", lambda: list(_BASE))
    assert compute.gamma_symbol_options() == ["$SPX", "SPY", "QQQ", "$NDX", "IWM"]


def test_gamma_symbols_add_futures_only_when_show(monkeypatch, mode):
    mode("show")
    monkeypatch.setattr(gc, "collection_symbols", lambda: list(_BASE))
    assert compute.gamma_symbol_options() == [
        "$SPX", "/ES", "SPY", "QQQ", "$NDX", "/NQ", "IWM"]


def test_nq_follows_qqq_when_ndx_is_not_listed(monkeypatch, mode):
    mode("show")
    monkeypatch.setattr(gc, "collection_symbols",
                        lambda: ["$SPX", "SPY", "QQQ", "IWM"])
    assert compute.gamma_symbol_options() == [
        "$SPX", "/ES", "SPY", "QQQ", "/NQ", "IWM"]


def test_a_future_with_no_anchor_goes_last(monkeypatch, mode):
    mode("show")
    monkeypatch.setattr(gc, "collection_symbols", lambda: ["SPY", "IWM"])
    assert compute.gamma_symbol_options() == ["SPY", "IWM", "/ES", "/NQ"]


def test_public_gamma_symbols_never_have_futures(monkeypatch, mode):
    mode("show")
    monkeypatch.setattr(gc, "collection_symbols", lambda: list(_BASE))
    bus = _Bus()
    handlers.publish_gamma_symbols(bus)
    assert bus.sets[handlers.CACHE_GAMMA_SYMBOLS]["symbols"] == [
        "$SPX", "/ES", "SPY", "QQQ", "$NDX", "/NQ", "IWM"]
    assert bus.sets[public_gamma.SYMBOLS_KEY]["symbols"] == [
        "$SPX", "SPY", "QQQ", "$NDX", "IWM"]


@pytest.mark.parametrize("value", ["off", "collect"])
def test_published_gamma_symbols_identical_unless_show(monkeypatch, mode, value):
    mode(value)
    monkeypatch.setattr(gc, "collection_symbols", lambda: list(_BASE))
    bus = _Bus()
    handlers.publish_gamma_symbols(bus)
    want = {"symbols": ["$SPX", "SPY", "QQQ", "$NDX", "IWM"]}
    assert bus.sets[handlers.CACHE_GAMMA_SYMBOLS] == want
    assert bus.sets[public_gamma.SYMBOLS_KEY] == want


# ── one owner per publish ────────────────────────────────────────────────────

def _spies(monkeypatch, current="$SPX"):
    calls = []
    monkeypatch.setattr(futures_collect, "collect", lambda *a, **k: calls.append("collect") or 2)
    for name in ("publish_matrix", "publish_gamma_symbols", "refresh_gamma_current"):
        monkeypatch.setattr(handlers, name, lambda bus, _n=name: calls.append(_n))
    monkeypatch.setattr(handlers, "refresh_gamma",
                        lambda bus, sym: calls.append(("refresh_gamma", sym)))
    monkeypatch.setattr(handlers, "_current_gamma_symbol", lambda bus: current)
    return calls


@pytest.mark.parametrize("now", [
    _ct(2026, 12, 15, 10, 0),        # the equity day, mid-session
    _ct(2026, 12, 15, 8, 0),         # the equity collection's first minute
])
def test_futures_branch_leaves_the_day_to_the_equity_branch(monkeypatch, mode, now):
    mode("show")
    calls = _spies(monkeypatch, current="/ES")
    handlers.collect_futures_gex(object(), now=now)
    assert calls == ["collect"]


@pytest.mark.parametrize("now", [
    _ct(2026, 12, 15, 21, 0),        # overnight
    _ct(2026, 12, 15, 2, 0),         # before the equity collection opens
    _ct(2026, 12, 15, 15, 30),       # the tail after the equity window, before the halt
    _ct(2026, 12, 20, 18, 0),        # Sunday evening's open
])
def test_futures_branch_publishes_when_the_equity_window_is_closed(monkeypatch, mode, now):
    mode("show")
    calls = _spies(monkeypatch, current="/ES")
    handlers.collect_futures_gex(object(), now=now)
    assert calls == ["collect", "publish_matrix", "publish_gamma_symbols",
                     ("refresh_gamma", "/ES")]


def test_equity_gex_open_is_gex_due_gate():
    from services.options_svc import scheduler
    for now in (_ct(2026, 12, 15, 10, 0), _ct(2026, 12, 15, 15, 30),
                _ct(2026, 12, 15, 21, 0), _ct(2026, 12, 19, 10, 0)):
        assert scheduler.equity_gex_open(now) == scheduler.gex_due(now, None)[0], now


# ── the Gamma snapshot of a future reads the futures session ─────────────────

def test_gamma_snapshot_of_a_future_reads_its_globex_session(monkeypatch):
    """At 02:00 Monday the equity display is Friday's; /ES's heatmap is the
    Monday session that opened Sunday 17:00, so a row written Sunday 20:00
    is shown."""
    from services.options_svc import scheduler
    conn = _store()
    _write_futures(conn, _ct(2026, 12, 13, 20, 0), monkeypatch)
    monkeypatch.setattr(feeds_config, "futures_gamma", lambda: "show")
    monkeypatch.setattr(gh, "connect", lambda *a, **k: _Shared(conn))
    monkeypatch.setattr(scheduler, "_market_now", lambda: _ct(2026, 12, 14, 2, 0))
    compute.reset_gamma_history_memo()
    snap = compute.gamma_snapshot("/ES", chain=_fut_chain("/ES", 6000.0, 50.0),
                                  with_term=False)
    assert snap is not None
    assert len(snap["views"]["GEX"]["history"]) == 1
    # an equity symbol at the same moment still reads Friday (no rows)
    eq = compute.gamma_snapshot("SPY", chain=_fut_chain("SPY", 600.0, 100.0),
                                with_term=False)
    assert eq["views"]["GEX"]["history"] == []


def test_futures_session_bounds_cover_the_whole_session():
    d, (lo, hi) = futures_matrix.session_and_bounds(_ct(2026, 12, 14, 2, 0))
    assert d == dt.date(2026, 12, 14)
    assert lo == int(_ct(2026, 12, 13, 17, 0).timestamp())
    assert hi < int(_ct(2026, 12, 14, 16, 0).timestamp())


def test_history_memo_keeps_futures_apart_from_the_equity_day(monkeypatch):
    """The futures session date and the equity day differ every evening: one
    must not wipe the other's memo on each alternate read."""
    conn = _store()
    _write_futures(conn, _ct(2026, 12, 13, 20, 0), monkeypatch)
    compute.reset_gamma_history_memo()
    calls = []
    real = gh.load_date_with_grid

    def spy(c, symbol, view, date=None, since_ts=None):
        calls.append((symbol, since_ts))
        return real(c, symbol, view, date=date, since_ts=since_ts)

    g = _GH(conn)
    monkeypatch.setattr(gh, "load_date_with_grid", spy)
    compute._history_rows_incremental(g, conn, "/ES", "gex", dt.date(2026, 12, 14))
    compute._history_rows_incremental(g, conn, "SPY", "gex", dt.date(2026, 12, 11))
    compute._history_rows_incremental(g, conn, "/ES", "gex", dt.date(2026, 12, 14))
    # the third read is warm: it asks only for rows after the last one seen
    assert calls[0] == ("/ES", None)
    assert calls[2][0] == "/ES" and calls[2][1] is not None


def test_incremental_memo_keeps_futures_apart(monkeypatch):
    gamma_incremental.reset()
    rows = [(1, 0.0), (2, 0.0)]
    n = []
    gamma_incremental.once(("/ES", "GEX", "lock"), dt.date(2026, 12, 14), rows,
                           lambda rs: n.append(1) or 1)
    gamma_incremental.once(("SPY", "GEX", "lock"), dt.date(2026, 12, 11), rows,
                           lambda rs: n.append(1) or 1)
    gamma_incremental.once(("/ES", "GEX", "lock"), dt.date(2026, 12, 14), rows,
                           lambda rs: n.append(1) or 1)
    assert len(n) == 2         # the /ES result survived the SPY read


# ── fix round 1: the live-spot overlay leaves a future alone ─────────────────

class _Env:
    def __init__(self, payload):
        self.payload = payload


class _MatrixBus(_Bus):
    def __init__(self, payload):
        super().__init__()
        self._payload = payload

    def cache_get(self, key):
        return _Env(self._payload) if key == handlers.CACHE_MATRIX else None


def test_live_spot_overlay_never_touches_a_futures_row(monkeypatch, mode):
    """Schwab's /ES root quote can be another contract month than the
    tastytrade chain: a futures row keeps the spot its rebuild set."""
    mode("show")
    rows = [{"symbol": "SPY", "spot": 600.0, "_open_spot": 600.0, "flip": 590.0},
            {"symbol": "/ES", "spot": 6000.0, "_open_spot": 5990.0, "flip": 6010.0,
             "gex_regime": "below"}]
    asked = []

    def quotes(symbols):
        asked.append(list(symbols))
        return {s: {"quote": {"lastPrice": 6050.0 if s.startswith("/") else 601.0}}
                for s in ("SPY", "/ES")}

    monkeypatch.setattr(compute, "matrix_quotes", quotes)
    bus = _MatrixBus({"rows": rows})
    handlers.refresh_matrix_spots(bus)
    assert asked == [["SPY"]]
    out = {r["symbol"]: r for r in bus.sets[handlers.CACHE_MATRIX]["rows"]}
    assert out["SPY"]["spot"] == 601.0
    assert out["/ES"]["spot"] == 6000.0 and out["/ES"]["gex_regime"] == "below"


def test_live_spot_overlay_with_only_futures_asks_nothing(monkeypatch, mode):
    mode("show")
    monkeypatch.setattr(compute, "matrix_quotes",
                        lambda s: pytest.fail("asked Schwab for a future"))
    handlers.refresh_matrix_spots(_MatrixBus({"rows": [{"symbol": "/NQ", "spot": 1.0}]}))


# ── fix round 1: a closed weekend shows the last session that has rows ───────

FRI_1000 = _ct(2026, 12, 18, 10, 0)


def _es_snapshot(monkeypatch, conn, now):
    from services.options_svc import scheduler
    monkeypatch.setattr(feeds_config, "futures_gamma", lambda: "show")
    monkeypatch.setattr(gh, "connect", lambda *a, **k: _Shared(conn))
    monkeypatch.setattr(scheduler, "_market_now", lambda: now)
    compute.reset_gamma_history_memo()
    return compute.gamma_snapshot("/ES", chain=_fut_chain("/ES", 6000.0, 50.0),
                                  with_term=False)


@pytest.mark.parametrize("now", [_ct(2026, 12, 19, 12, 0), _ct(2026, 12, 20, 16, 30)])
def test_weekend_gamma_snapshot_shows_fridays_session(monkeypatch, now):
    conn = _store()
    _write_futures(conn, FRI_1000, monkeypatch)
    snap = _es_snapshot(monkeypatch, conn, now)
    assert len(snap["views"]["GEX"]["history"]) == 1
    assert snap["futures_session"] == "2026-12-18"


def test_sunday_open_with_rows_shows_mondays_session(monkeypatch):
    conn = _store()
    _write_futures(conn, FRI_1000, monkeypatch)
    _write_futures(conn, _ct(2026, 12, 20, 17, 5), monkeypatch)
    snap = _es_snapshot(monkeypatch, conn, _ct(2026, 12, 20, 17, 10))
    hist = snap["views"]["GEX"]["history"]
    assert [r[0] for r in hist] == [int(_ct(2026, 12, 20, 17, 5).timestamp())]
    assert snap["futures_session"] == "2026-12-21"


def test_equity_gamma_snapshot_has_no_futures_session_key(monkeypatch):
    conn = _store()
    _write_futures(conn, FRI_1000, monkeypatch)
    from services.options_svc import scheduler
    monkeypatch.setattr(gh, "connect", lambda *a, **k: _Shared(conn))
    monkeypatch.setattr(scheduler, "_market_now", lambda: _ct(2026, 12, 19, 12, 0))
    snap = compute.gamma_snapshot("SPY", chain=_fut_chain("SPY", 600.0, 100.0),
                                  with_term=False)
    assert "futures_session" not in snap


def test_weekend_matrix_row_shows_fridays_session(monkeypatch):
    conn = _store()
    _write_futures(conn, FRI_1000, monkeypatch)
    out = _matrix(monkeypatch, conn, _ct(2026, 12, 19, 12, 0), "show")
    es = next(r for r in out["rows"] if r["symbol"] == "/ES")
    assert es["spot"] == 6000.0
    assert es["futures_session"] == "2026-12-18"


def test_matrix_row_names_the_current_session_when_it_has_rows(monkeypatch):
    conn = _store()
    _write_futures(conn, THU_2055, monkeypatch)
    out = _matrix(monkeypatch, conn, THU_2100, "show")
    es = next(r for r in out["rows"] if r["symbol"] == "/ES")
    assert es["futures_session"] == "2026-12-18"


# ── fix round 1: one definition of "is a future" ─────────────────────────────

def test_one_definition_of_a_future():
    for sym in ("/ES", "/NQ", "/ZZ", "SPY", "$SPX"):
        assert gamma_incremental._is_future((sym, "GEX")) == futures_matrix.is_future(sym), sym
    assert futures_matrix.is_future("/ZZ") is False


def test_a_futures_snapshot_carries_its_band_and_feed(monkeypatch, mode):
    mode("show")
    snap = {"symbol": "/ES", "spot": 6000.0, "views": {}, "term": {},
            "futures_session": "2026-12-18"}
    monkeypatch.setattr(handlers.compute, "gamma_snapshot", lambda s, **kw: dict(snap))
    out = handlers._gamma_snapshot_or_empty("/ES")
    assert out["banded_pct"] == feeds_config.section("futures")["band_pct"]
    assert out["feed"] == "tastytrade"


def test_an_equity_snapshot_is_unchanged(monkeypatch, mode):
    mode("show")
    snap = {"symbol": "SPY", "spot": 600.0, "views": {}, "term": {}}
    monkeypatch.setattr(handlers.compute, "gamma_snapshot", lambda s, **kw: dict(snap))
    assert handlers._gamma_snapshot_or_empty("SPY") == snap


# ── fix round 1 (task 10): no equity-clock projected afternoon on a future ───

def test_a_future_gets_no_projected_afternoon_but_an_equity_does(monkeypatch):
    conn = _store()
    _write_futures(conn, FRI_1000, monkeypatch)
    calls = []
    monkeypatch.setattr(compute._forward, "attach",
                        lambda views, *a, **k: calls.append(1) or views)
    snap = _es_snapshot(monkeypatch, conn, FRI_1000)
    assert not calls
    assert all("forward" not in e for e in snap["views"].values())
    compute.gamma_snapshot("SPY", chain=_fut_chain("SPY", 600.0, 100.0), with_term=False)
    assert calls == [1]
