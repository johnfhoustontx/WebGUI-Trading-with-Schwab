"""The slot store: one row per hourly slot, kept forever."""
import datetime

from services.options_svc import idea_context_db as D


def row(slot_at="2026-12-19T09:00:00", **over):
    r = {"slot_at": slot_at, "session_date": "2026-12-19", "slot": "09:00",
         "reason": "differs", "hourly_id": "a", "hourly_key": "ka",
         "hourly_symbol": "SPY", "vetted_id": "b", "vetted_key": "kb",
         "vetted_symbol": "QQQ", "booked_trade_id": 7,
         "hourly_verdict": {"vetoed": True}, "vetted_verdict": {"vetoed": False},
         "veto_counts": {"regime_opposes": 1}, "fired_counts": {"regime_opposes": 1}}
    r.update(over)
    return r


def test_record_slot_roundtrip(tmp_path):
    p = tmp_path / "ic.db"
    D.record_slot(row(), p)
    rows = D.load(p)
    assert len(rows) == 1
    r = rows[0]
    assert r["reason"] == "differs" and r["booked_trade_id"] == "7"
    assert r["hourly_symbol"] == "SPY" and r["vetted_symbol"] == "QQQ"
    assert r["hourly_verdict_json"] == '{"vetoed": true}'
    assert r["veto_counts_json"] == '{"regime_opposes": 1}'


def test_booked_trade_id_keeps_its_leading_zeros(tmp_path):
    p = tmp_path / "ic.db"
    D.record_slot(row(booked_trade_id="01234567"), p)
    assert D.load(p)[0]["booked_trade_id"] == "01234567"


def test_repeat_slot_replaces(tmp_path):
    p = tmp_path / "ic.db"
    D.record_slot(row(), p)
    D.record_slot(row(reason="same as hourly"), p)
    D.record_slot(row("2026-12-19T10:00:00", slot="10:00"), p)
    rows = D.load(p)
    assert [r["slot"] for r in rows] == ["09:00", "10:00"]
    assert rows[0]["reason"] == "same as hourly"


def test_non_serializable_never_raises(tmp_path):
    p = tmp_path / "ic.db"
    D.record_slot(row(hourly_verdict={"when": datetime.date(2026, 12, 19)},
                      vetted_verdict=None), p)
    r = D.load(p)[0]
    assert "2026-12-19" in r["hourly_verdict_json"]
    assert r["vetted_verdict_json"] is None


def test_db_path_resolved_at_call_time(tmp_path, monkeypatch):
    p = tmp_path / "later.db"
    monkeypatch.setattr(D, "DB_PATH", p)
    D.record_slot(row())
    assert p.exists() and len(D.load()) == 1


def test_load_empty_store(tmp_path):
    assert D.load(tmp_path / "none.db") == []


def test_load_of_a_missing_file_creates_nothing(tmp_path):
    p = tmp_path / "newdir" / "none.db"
    assert D.load(p) == []
    assert not p.exists() and not p.parent.exists()


def test_load_is_read_only(tmp_path):
    p = tmp_path / "x.db"
    D.record_slot(row(), p)
    assert len(D.load(p)) == 1
    import sqlite3
    # an existing store without the table is read, never altered
    q = tmp_path / "bare.db"
    sqlite3.connect(str(q)).close()
    try:
        D.load(q)
    except sqlite3.OperationalError:
        pass
    conn = sqlite3.connect(str(q))
    try:
        assert conn.execute("SELECT name FROM sqlite_master").fetchall() == []
    finally:
        conn.close()
