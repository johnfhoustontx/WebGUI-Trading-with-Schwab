"""The alert record notes which feed priced the alert's symbol. NULL = Schwab."""
import sqlite3

from services.options_svc import alert_log

TS = 1794672000


def _alert(**over):
    a = {"id": "SPY|uoa|call|500|2026-11-20", "type": "uoa", "side": "call",
         "symbol": "SPY", "ts": TS, "text": "x", "volume": 900}
    a.update(over)
    return a


def _feeds(db):
    conn = sqlite3.connect(str(db))
    try:
        return [r[0] for r in conn.execute("SELECT feed FROM alerts ORDER BY alert_id")]
    finally:
        conn.close()


def test_alert_feed_recorded(tmp_path):
    db = tmp_path / "alert_log.db"
    alert_log.record([_alert(), _alert(id="QQQ|x", symbol="QQQ")], db_path=db,
                     feed_of=lambda s: "tastytrade" if s == "QQQ" else "schwab")
    assert dict(sqlite3.connect(str(db)).execute(
        "SELECT symbol, feed FROM alerts")) == {"SPY": "schwab", "QQQ": "tastytrade"}


def test_alert_feed_null_without_lookup(tmp_path):
    db = tmp_path / "alert_log.db"
    alert_log.record([_alert()], db_path=db)
    assert _feeds(db) == [None]


def test_a_raising_lookup_leaves_null_and_still_records(tmp_path):
    db = tmp_path / "alert_log.db"

    def boom(_s):
        raise RuntimeError("x")
    assert alert_log.record([_alert()], db_path=db, feed_of=boom) == 1
    assert _feeds(db) == [None]


def test_column_added_to_an_old_store_without_touching_rows(tmp_path):
    db = tmp_path / "alert_log.db"
    conn = sqlite3.connect(str(db))
    conn.executescript(alert_log._SCHEMA.replace(
        "    feed          TEXT,\n", ""))
    conn.execute("INSERT INTO alerts VALUES ('a','2026-11-14',1,'SPY','uoa',NULL,'{}','seed')")
    conn.commit()
    conn.close()
    alert_log.record([_alert()], db_path=db, feed_of=lambda s: "tastytrade")
    assert sorted(_feeds(db), key=str) == [None, "tastytrade"]
