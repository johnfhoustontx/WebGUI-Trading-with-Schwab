"""Which feed (Schwab or tastytrade) produced each stored gamma minute.

NULL in ``snapshots.feed`` means Schwab. The column is additive; no row of an
existing store is rewritten."""
import datetime as dt
import sqlite3
from unittest.mock import MagicMock
from zoneinfo import ZoneInfo

import gex_collector as gc
import gex_history_db as db
from shared import raw_store
from shared.raw_minute import RawMinute
from tests.test_gex_collector_tiers import _client

CT = ZoneInfo("America/Chicago")
RTH = dt.datetime(2026, 10, 5, 10, 0, tzinfo=CT)


def _summary(**over):
    s = {"ts": int(RTH.timestamp()), "spot": 100.0, "flip": 99.0,
         "top_pos_strike": 101.0, "top_neg_strike": 98.0, "net_total": 5.0}
    s.update(over)
    return s


def _feeds(conn):
    return [r[0] for r in conn.execute("SELECT feed FROM snapshots ORDER BY symbol")]


def test_feed_column_added_to_old_db():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE snapshots (symbol TEXT, view TEXT, ts INTEGER, "
                 "PRIMARY KEY (symbol, view, ts))")
    conn.execute("INSERT INTO snapshots (symbol, view, ts) VALUES ('SPY', 'gex', 1)")
    db.init_schema(conn)
    cols = {r[1]: r[2] for r in conn.execute("PRAGMA table_info(snapshots)")}
    assert cols["feed"] == "TEXT"
    assert conn.execute("SELECT feed FROM snapshots").fetchone() == (None,)


def test_insert_writes_feed():
    conn = sqlite3.connect(":memory:")
    db.init_schema(conn)
    db.insert_snapshot(conn, "SPY", "gex", _summary(feed="tastytrade"), {}, 0)
    db.insert_snapshot(conn, "QQQ", "gex", _summary(), {}, 0)
    assert dict(conn.execute("SELECT symbol, feed FROM snapshots")) == {
        "SPY": "tastytrade", "QQQ": None}


def test_feed_clause_old_db():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE snapshots (symbol TEXT, view TEXT, ts INTEGER)")
    assert db.feed_clause(conn, "schwab") == "1 = 1"
    assert db.feed_clause(conn, "tastytrade") == "1 = 0"


def test_feed_clause_new_db_and_refuses_other_text():
    import pytest
    conn = sqlite3.connect(":memory:")
    db.init_schema(conn)
    db.insert_snapshot(conn, "SPY", "gex", _summary(feed="tastytrade"), {}, 0)
    db.insert_snapshot(conn, "QQQ", "gex", _summary(), {}, 0)
    q = "SELECT symbol FROM snapshots WHERE "
    assert [r[0] for r in conn.execute(q + db.feed_clause(conn, "schwab"))] == ["QQQ"]
    assert [r[0] for r in conn.execute(q + db.feed_clause(conn, "tastytrade"))] == ["SPY"]
    with pytest.raises(ValueError):
        db.feed_clause(conn, "x'; DROP TABLE snapshots; --")


def _chain(symbol, feed=None):
    c = {"symbol": symbol, "underlyingPrice": 100.0,
         "callExpDateMap": {}, "putExpDateMap": {}}
    if feed:
        c["feed"] = feed
    return c


def test_minute_records_feed_from_chain():
    client = _client(chain=lambda s: _chain(s, "tastytrade" if s == "QQQ" else None))
    m = gc.fetch_minute(client, symbols=["SPY", "QQQ"], now=RTH, poll_term=False)
    assert m.feeds == {"SPY": "schwab", "QQQ": "tastytrade"}
    assert gc.last_feed("QQQ") == "tastytrade"
    assert gc.last_feed("SPY") == "schwab"
    assert gc.last_feed("NOSUCH") == "schwab"


class _Engine:
    _last_dte = 0

    def calc_all_from_chain(self, chain, use_volume=False, now=None):
        g = {"gex": {100.0: {"net": 1.0}}, "spot": chain["underlyingPrice"],
             "flip": None, "top_pos_strike": 100.0, "top_neg_strike": 100.0,
             "net_total": 1.0, "total": 1.0}
        return (g, None, None, None)


def _derive(minute):
    conn = sqlite3.connect(":memory:")
    db.init_schema(conn)
    gc.derive_minute(_Engine(), conn, minute)
    return conn


def test_derive_minute_stores_feed():
    m = RawMinute(ts=int(RTH.timestamp()),
                  chains=[("SPY", _chain("SPY")), ("QQQ", _chain("QQQ", "tastytrade"))],
                  symbols=["SPY", "QQQ"],
                  feeds={"SPY": "schwab", "QQQ": "tastytrade"})
    conn = _derive(m)
    assert dict(conn.execute("SELECT symbol, feed FROM snapshots WHERE view='gex'")) == {
        "SPY": None, "QQQ": "tastytrade"}


def test_rederived_minute_keeps_feed(tmp_path):
    """The raw store keeps each chain whole, so a minute read back has no
    ``feeds`` but its chains still carry the key: the replay writes the same."""
    m = RawMinute(ts=int(RTH.timestamp()),
                  chains=[("QQQ", _chain("QQQ", "tastytrade")), ("SPY", _chain("SPY"))],
                  symbols=["QQQ", "SPY"],
                  feeds={"QQQ": "tastytrade", "SPY": "schwab"})
    raw_store.write_minute("2026-10-05", m, root=tmp_path)
    back = raw_store.read_minute("2026-10-05", m.ts, root=tmp_path)
    assert back.feeds == {}
    live = _derive(m)
    replay = _derive(back)
    q = "SELECT symbol, feed FROM snapshots ORDER BY symbol, view"
    assert list(replay.execute(q)) == list(live.execute(q))
    assert dict(replay.execute("SELECT symbol, feed FROM snapshots")) == {
        "QQQ": "tastytrade", "SPY": None}


def test_derive_minute_does_not_read_module_state():
    gc._LAST_FEED["QQQ"] = "tastytrade"
    try:
        m = RawMinute(ts=int(RTH.timestamp()), chains=[("QQQ", _chain("QQQ"))],
                      symbols=["QQQ"], feeds={"QQQ": "schwab"})
        conn = _derive(m)
        assert _feeds(conn) == [None]
    finally:
        gc._LAST_FEED.pop("QQQ", None)


def test_poll_once_still_commits_with_feed():
    conn = MagicMock()
    gc.poll_once(_client(), MagicMock(_last_dte=0, **{
        "calc_all_from_chain.return_value": (None, None, None, None)}),
        conn, symbols=["SPY"], now=RTH, poll_term=False)
    conn.commit.assert_called_once()
