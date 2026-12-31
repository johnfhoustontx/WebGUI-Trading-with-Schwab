import sqlite3
from pathlib import Path
import signal_db


def test_init_creates_three_tables(tmp_path):
    db_path = tmp_path / "signals.db"
    signal_db.init_db(db_path)

    conn = sqlite3.connect(db_path)
    cur = conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
    names = [r[0] for r in cur.fetchall()]
    conn.close()

    assert "signals" in names
    assert "signal_marks" in names
    assert "signal_outcomes" in names


def test_init_is_idempotent(tmp_path):
    db_path = tmp_path / "signals.db"
    signal_db.init_db(db_path)
    signal_db.init_db(db_path)  # should not raise


def test_signals_dedup_key_unique(tmp_path):
    db_path = tmp_path / "signals.db"
    signal_db.init_db(db_path)
    conn = sqlite3.connect(db_path)
    conn.execute(
        "INSERT INTO signals(signal_id, scanner_type, symbol, strategy, short_strike, long_strike, width, expiration, dte_at_entry, entry_credit, entry_max_loss, entry_score, entry_grade, entry_short_delta, entry_net_theta, entry_iv_rank, entry_underlying, first_seen_ts, first_seen_date, dedup_key, status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("a1","0DTE","SPY","PCS",690,688,2,"2026-04-15",0,0.6,1.4,54,"Marginal",-0.15,5.0,30.0,700.0,"2026-04-15T09:00:00-05:00","2026-04-15","SPY|PCS|690|688|2026-04-15|0DTE","OPEN"))
    conn.commit()
    try:
        conn.execute(
            "INSERT INTO signals(signal_id, scanner_type, symbol, strategy, short_strike, long_strike, width, expiration, dte_at_entry, entry_credit, entry_max_loss, entry_score, entry_grade, entry_short_delta, entry_net_theta, entry_iv_rank, entry_underlying, first_seen_ts, first_seen_date, dedup_key, status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ("a2","0DTE","SPY","PCS",690,688,2,"2026-04-15",0,0.6,1.4,54,"Marginal",-0.15,5.0,30.0,700.0,"2026-04-15T09:00:00-05:00","2026-04-15","SPY|PCS|690|688|2026-04-15|0DTE","OPEN"))
        assert False, "expected IntegrityError on duplicate dedup_key"
    except sqlite3.IntegrityError:
        pass
    conn.close()


def test_foreign_key_enforcement(tmp_path):
    db_path = tmp_path / "signals.db"
    conn = signal_db.connect(db_path)
    try:
        conn.execute(
            "INSERT INTO signal_marks(signal_id, mark_ts, mark_date) VALUES (?, ?, ?)",
            ("nonexistent", "2026-04-15T10:00:00-05:00", "2026-04-15"),
        )
        conn.commit()
        assert False, "expected IntegrityError for orphan signal_id"
    except sqlite3.IntegrityError:
        pass
    finally:
        conn.close()


def test_insert_and_fetch_signal(tmp_path):
    db = tmp_path / "signals.db"
    row = _sample_signal_row(dedup_key="SPY|PCS|690|688|2026-04-15|0DTE")
    signal_db.insert_signal(row, db_path=db)

    got = signal_db.get_signal("a1", db_path=db)
    assert got["symbol"] == "SPY"
    assert got["status"] == "OPEN"


def test_insert_signal_dedup_is_silent(tmp_path):
    db = tmp_path / "signals.db"
    row = _sample_signal_row(dedup_key="SPY|PCS|690|688|2026-04-15|0DTE")
    assert signal_db.insert_signal(row, db_path=db) is True
    row2 = _sample_signal_row(signal_id="a2", dedup_key="SPY|PCS|690|688|2026-04-15|0DTE")
    assert signal_db.insert_signal(row2, db_path=db) is False


def test_get_open_signals_filters_by_scanner_type(tmp_path):
    db = tmp_path / "signals.db"
    signal_db.insert_signal(_sample_signal_row(signal_id="a1", dedup_key="k1", scanner_type="0DTE"), db_path=db)
    signal_db.insert_signal(_sample_signal_row(signal_id="a2", dedup_key="k2", scanner_type="SWING"), db_path=db)
    opens = signal_db.get_open_signals(scanner_type="SWING", db_path=db)
    assert len(opens) == 1
    assert opens[0]["signal_id"] == "a2"


def test_insert_mark_and_outcome_lifecycle(tmp_path):
    db = tmp_path / "signals.db"
    signal_db.insert_signal(_sample_signal_row(dedup_key="k1"), db_path=db)
    signal_db.insert_mark({
        "signal_id": "a1",
        "mark_ts": "2026-04-15T10:00:00-05:00",
        "mark_date": "2026-04-15",
        "current_value": 0.30,
        "unrealized_pnl": 30.0,
        "pnl_pct_of_credit": 50.0,
        "current_underlying": 700.0,
        "current_short_delta": -0.12,
        "current_score": None,
        "score_drift": None,
        "recommendation": "HOLD",
        "recommendation_reason": "score steady",
    }, db_path=db)
    signal_db.insert_outcome({
        "signal_id": "a1",
        "close_ts": "2026-04-15T15:00:00-05:00",
        "close_date": "2026-04-15",
        "exit_value": 0.0,
        "realized_pnl": 60.0,
        "exit_reason": "EXPIRED",
        "settlement_underlying": 700.0,
    }, new_status="EXPIRED", db_path=db)
    # status should now be EXPIRED
    got = signal_db.get_signal("a1", db_path=db)
    assert got["status"] == "EXPIRED"
    # and get_open_signals should exclude it
    assert signal_db.get_open_signals(db_path=db) == []


def test_get_open_signals_no_filter_returns_all(tmp_path):
    db = tmp_path / "signals.db"
    signal_db.insert_signal(_sample_signal_row(signal_id="a1", dedup_key="k1", scanner_type="0DTE"), db_path=db)
    signal_db.insert_signal(_sample_signal_row(signal_id="a2", dedup_key="k2", scanner_type="SWING"), db_path=db)
    opens = signal_db.get_open_signals(db_path=db)
    assert len(opens) == 2


def _sample_signal_row(signal_id="a1", dedup_key="k", scanner_type="0DTE"):
    return {
        "signal_id": signal_id, "scanner_type": scanner_type, "symbol": "SPY",
        "strategy": "PCS", "short_strike": 690, "long_strike": 688, "call_short": None,
        "call_long": None, "width": 2, "expiration": "2026-04-15", "dte_at_entry": 0,
        "entry_credit": 0.6, "entry_max_loss": 1.4, "entry_score": 54, "entry_grade": "Marginal",
        "entry_short_delta": -0.15, "entry_net_theta": 5.0, "entry_iv_rank": 30.0,
        "entry_underlying": 700.0, "first_seen_ts": "2026-04-15T09:00:00-05:00",
        "first_seen_date": "2026-04-15", "dedup_key": dedup_key, "status": "OPEN",
    }


def test_get_open_signals_with_latest_mark_no_marks(tmp_path):
    db = tmp_path / "s.db"
    signal_db.insert_signal({
        "signal_id": "sig1", "scanner_type": "0DTE", "symbol": "SPX",
        "strategy": "PCS", "short_strike": 5000, "long_strike": 4995,
        "call_short": None, "call_long": None, "width": 5,
        "expiration": "2026-05-26", "dte_at_entry": 0,
        "entry_credit": 1.2, "entry_max_loss": 380, "entry_score": 70,
        "entry_grade": "B", "entry_short_delta": -0.15, "entry_net_theta": 0.5,
        "entry_iv_rank": 40, "entry_underlying": 5050,
        "first_seen_ts": "2026-05-26T09:00:00", "first_seen_date": "2026-05-26",
        "dedup_key": "k1", "status": "OPEN",
    }, db_path=db)
    rows = signal_db.get_open_signals_with_latest_mark(db_path=db)
    assert len(rows) == 1
    r = rows[0]
    assert r["signal_id"] == "sig1"
    assert r["unrealized_pnl"] is None
    assert r["current_score"] is None
    assert r["last_mark_ts"] is None

def test_get_open_signals_with_latest_mark_picks_newest(tmp_path):
    db = tmp_path / "s.db"
    signal_db.insert_signal({
        "signal_id": "sig1", "scanner_type": "0DTE", "symbol": "SPY",
        "strategy": "PCS", "short_strike": 500, "long_strike": 495,
        "call_short": None, "call_long": None, "width": 5,
        "expiration": "2026-05-26", "dte_at_entry": 0,
        "entry_credit": 1.0, "entry_max_loss": 400, "entry_score": 65,
        "entry_grade": "B", "entry_short_delta": -0.2, "entry_net_theta": 0.4,
        "entry_iv_rank": 30, "entry_underlying": 505,
        "first_seen_ts": "2026-05-26T09:00:00", "first_seen_date": "2026-05-26",
        "dedup_key": "k1", "status": "OPEN",
    }, db_path=db)
    signal_db.insert_mark({
        "signal_id": "sig1", "mark_ts": "2026-05-26T10:00:00",
        "mark_date": "2026-05-26", "current_value": 0.8,
        "unrealized_pnl": 20, "pnl_pct_of_credit": 20,
        "current_underlying": 506, "current_short_delta": -0.18,
        "current_score": 68, "score_drift": 3,
        "recommendation": "HOLD", "recommendation_reason": "ok",
    }, db_path=db)
    signal_db.insert_mark({
        "signal_id": "sig1", "mark_ts": "2026-05-26T11:00:00",
        "mark_date": "2026-05-26", "current_value": 0.5,
        "unrealized_pnl": 50, "pnl_pct_of_credit": 50,
        "current_underlying": 507, "current_short_delta": -0.10,
        "current_score": 72, "score_drift": 7,
        "recommendation": "TAKE", "recommendation_reason": "profit target",
    }, db_path=db)
    rows = signal_db.get_open_signals_with_latest_mark(db_path=db)
    assert len(rows) == 1
    assert rows[0]["unrealized_pnl"] == 50
    assert rows[0]["current_score"] == 72
    assert rows[0]["current_value"] == 0.5      # latest mark's spread value (cur option price)
    assert rows[0]["recommendation"] == "TAKE"
    assert rows[0]["last_mark_ts"] == "2026-05-26T11:00:00"

def test_get_open_signals_with_latest_mark_excludes_closed(tmp_path):
    db = tmp_path / "s.db"
    for sid, status in [("a", "OPEN"), ("b", "CLOSED")]:
        signal_db.insert_signal({
            "signal_id": sid, "scanner_type": "0DTE", "symbol": "SPY",
            "strategy": "PCS", "short_strike": 500, "long_strike": 495,
            "call_short": None, "call_long": None, "width": 5,
            "expiration": "2026-05-26", "dte_at_entry": 0,
            "entry_credit": 1.0, "entry_max_loss": 400, "entry_score": 65,
            "entry_grade": "B", "entry_short_delta": -0.2, "entry_net_theta": 0.4,
            "entry_iv_rank": 30, "entry_underlying": 505,
            "first_seen_ts": "2026-05-26T09:00:00", "first_seen_date": "2026-05-26",
            "dedup_key": f"k{sid}", "status": status,
        }, db_path=db)
    rows = signal_db.get_open_signals_with_latest_mark(db_path=db)
    assert [r["signal_id"] for r in rows] == ["a"]


def test_close_signal_manually_writes_outcome_and_flips_status(tmp_path):
    db = tmp_path / "s.db"
    signal_db.insert_signal({
        "signal_id": "sig1", "scanner_type": "0DTE", "symbol": "SPX",
        "strategy": "PCS", "short_strike": 5000, "long_strike": 4995,
        "call_short": None, "call_long": None, "width": 5,
        "expiration": "2026-05-26", "dte_at_entry": 0,
        "entry_credit": 1.2, "entry_max_loss": 380, "entry_score": 70,
        "entry_grade": "B", "entry_short_delta": -0.15, "entry_net_theta": 0.5,
        "entry_iv_rank": 40, "entry_underlying": 5050,
        "first_seen_ts": "2026-05-26T09:00:00", "first_seen_date": "2026-05-26",
        "dedup_key": "k1", "status": "OPEN",
    }, db_path=db)
    signal_db.close_signal_manually(
        "sig1", exit_value=0.4, exit_reason="TARGET_HIT", db_path=db,
    )
    sig = signal_db.get_signal("sig1", db_path=db)
    assert sig["status"] == "CLOSED"
    conn = signal_db.connect(db)
    try:
        row = conn.execute(
            "SELECT * FROM signal_outcomes WHERE signal_id='sig1'"
        ).fetchone()
    finally:
        conn.close()
    assert row is not None
    # realized_pnl = (entry_credit - exit_value) * 100  = (1.2 - 0.4) * 100 = 80
    assert abs(row["realized_pnl"] - 80.0) < 1e-6
    assert row["exit_value"] == 0.4
    assert row["exit_reason"] == "TARGET_HIT"


def test_close_signal_manually_unknown_signal_raises(tmp_path):
    db = tmp_path / "s.db"
    signal_db.init_db(db)
    import pytest
    with pytest.raises(ValueError):
        signal_db.close_signal_manually("nope", 0.0, "OTHER", db_path=db)


def test_close_signal_manually_none_entry_credit_raises(tmp_path):
    db = tmp_path / "s.db"
    signal_db.insert_signal({
        "signal_id": "sigX", "scanner_type": "0DTE", "symbol": "SPY",
        "strategy": "PCS", "short_strike": 500, "long_strike": 495,
        "call_short": None, "call_long": None, "width": 5,
        "expiration": "2026-05-26", "dte_at_entry": 0,
        "entry_credit": None, "entry_max_loss": 400, "entry_score": 65,
        "entry_grade": "B", "entry_short_delta": -0.2, "entry_net_theta": 0.4,
        "entry_iv_rank": 30, "entry_underlying": 505,
        "first_seen_ts": "2026-05-26T09:00:00", "first_seen_date": "2026-05-26",
        "dedup_key": "kX", "status": "OPEN",
    }, db_path=db)
    import pytest
    with pytest.raises(ValueError, match="entry_credit"):
        signal_db.close_signal_manually("sigX", 0.5, "OTHER", db_path=db)


def test_schema_migration_adds_new_columns(tmp_path):
    """init_schema is idempotent and adds the new columns even on pre-existing DBs."""
    import sqlite3
    import signal_db
    db_path = str(tmp_path / "signals.db")
    signal_db.init_schema(db_path=db_path)
    signal_db.init_schema(db_path=db_path)  # second call must not raise

    conn = sqlite3.connect(db_path)
    try:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(signals)").fetchall()}
        assert "entry_net_delta_position" in cols
        assert "entry_net_theta_position" in cols
        assert "entry_spread_bid" in cols
        assert "entry_spread_ask" in cols
    finally:
        conn.close()


class TestModeColumn:
    """Mode column for distinguishing PREMIUM vs DIRECTIONAL signals."""

    def test_mode_column_exists_after_init(self, tmp_path):
        """init_db creates the mode column on a fresh DB."""
        db = tmp_path / "test_mode.db"
        signal_db.init_db(db)
        import sqlite3
        conn = sqlite3.connect(db)
        try:
            cols = {row[1] for row in conn.execute("PRAGMA table_info(signals)")}
            assert "mode" in cols
        finally:
            conn.close()

    def test_mode_migration_is_idempotent(self, tmp_path):
        """Calling init_db twice on a DB with existing data does not error."""
        db = tmp_path / "test_mode_idempotent.db"
        signal_db.init_db(db)
        row = _sample_signal_row(signal_id="AAA111", dedup_key="test|key|1")
        signal_db.insert_signal(row, db_path=db)
        signal_db.init_db(db)  # Second migration pass must not raise
        assert signal_db.get_signal("AAA111", db_path=db) is not None

    def test_mode_defaults_to_null_when_not_provided(self, tmp_path):
        """Legacy callers that omit `mode` get NULL in the column."""
        db = tmp_path / "test_mode_null.db"
        signal_db.init_db(db)
        row = _sample_signal_row(signal_id="BBB222", dedup_key="test|key|2")
        signal_db.insert_signal(row, db_path=db)
        got = signal_db.get_signal("BBB222", db_path=db)
        assert got is not None
        assert got.get("mode") is None

    def test_mode_round_trip_directional(self, tmp_path):
        """When `mode='DIRECTIONAL'` is provided, it persists and is read back."""
        db = tmp_path / "test_mode_directional.db"
        signal_db.init_db(db)
        row = _sample_signal_row(signal_id="CCC333", dedup_key="test|key|3")
        row["mode"] = "DIRECTIONAL"
        signal_db.insert_signal(row, db_path=db)
        got = signal_db.get_signal("CCC333", db_path=db)
        assert got["mode"] == "DIRECTIONAL"


def test_schema_migration_idempotent_on_legacy_db(tmp_path):
    """If a DB was created with the OLD schema, init_schema adds the new columns."""
    import sqlite3
    import signal_db
    db_path = str(tmp_path / "signals.db")

    conn = sqlite3.connect(db_path)
    conn.execute("""
        CREATE TABLE signals (
            signal_id TEXT PRIMARY KEY,
            symbol TEXT,
            strategy TEXT,
            entry_short_delta REAL,
            entry_net_theta REAL
        )
    """)
    conn.commit()
    conn.close()

    signal_db.init_schema(db_path=db_path)

    conn = sqlite3.connect(db_path)
    try:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(signals)").fetchall()}
        assert "entry_net_delta_position" in cols
        assert "entry_net_theta_position" in cols
        assert "entry_spread_bid" in cols
        assert "entry_spread_ask" in cols
    finally:
        conn.close()


# ── be_armed column + closed-by-date query (captured-autoclose) ─────────────
def test_be_armed_defaults_zero_and_survives_round_trip(tmp_path):
    db = tmp_path / "s.db"
    signal_db.insert_signal(_sample_signal_row(dedup_key="ba1"), db_path=db)
    got = signal_db.get_signal("a1", db_path=db)
    assert got["be_armed"] == 0


def test_set_be_armed_flips_the_flag(tmp_path):
    db = tmp_path / "s.db"
    signal_db.insert_signal(_sample_signal_row(dedup_key="ba2"), db_path=db)
    assert signal_db.get_signal("a1", db_path=db)["be_armed"] == 0
    signal_db.set_be_armed("a1", db_path=db)
    assert signal_db.get_signal("a1", db_path=db)["be_armed"] == 1
    # idempotent — a second call keeps it armed
    signal_db.set_be_armed("a1", db_path=db)
    assert signal_db.get_signal("a1", db_path=db)["be_armed"] == 1


def test_open_view_exposes_be_armed(tmp_path):
    db = tmp_path / "s.db"
    signal_db.insert_signal(_sample_signal_row(dedup_key="ba3"), db_path=db)
    signal_db.set_be_armed("a1", db_path=db)
    rows = signal_db.get_open_signals_with_latest_mark(db_path=db)
    assert len(rows) == 1 and rows[0]["be_armed"] == 1


def test_be_armed_migration_on_legacy_db(tmp_path):
    """init_schema adds be_armed to a DB created without it (idempotent)."""
    import sqlite3
    db_path = str(tmp_path / "legacy.db")
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE signals (signal_id TEXT PRIMARY KEY, symbol TEXT)")
    conn.commit()
    conn.close()
    signal_db.init_schema(db_path=db_path)
    signal_db.init_schema(db_path=db_path)  # second pass must not raise
    conn = sqlite3.connect(db_path)
    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(signals)").fetchall()}
        assert "be_armed" in cols
    finally:
        conn.close()


def _seed_closed(db, signal_id, dedup_key, exit_value, exit_reason,
                 close_date, close_ts, entry_credit=1.2):
    signal_db.insert_signal(_sample_signal_row(
        signal_id=signal_id, dedup_key=dedup_key), db_path=db)
    # entry_credit override on the seeded row
    conn = signal_db.connect(db)
    conn.execute("UPDATE signals SET entry_credit=?, strategy='PCS' WHERE signal_id=?",
                 (entry_credit, signal_id))
    conn.commit(); conn.close()
    realized = (entry_credit - exit_value) * 100.0
    signal_db.insert_outcome({
        "signal_id": signal_id, "close_ts": close_ts, "close_date": close_date,
        "exit_value": exit_value, "realized_pnl": realized,
        "exit_reason": exit_reason, "settlement_underlying": None,
    }, new_status="CLOSED", db_path=db)


def test_get_outcomes_for_date_returns_today_only(tmp_path):
    db = tmp_path / "s.db"
    _seed_closed(db, "cA", "kcA", 0.40, "BREAKEVEN_STOP",
                 "2026-08-09", "2026-08-09T14:31:00-05:00")
    _seed_closed(db, "cB", "kcB", 1.50, "MONEY_STOP",
                 "2026-08-09", "2026-08-09T10:05:00-05:00")
    _seed_closed(db, "cOld", "kcOld", 0.10, "EXPIRED",
                 "2026-08-08", "2026-08-08T15:00:00-05:00")

    rows = signal_db.get_outcomes_for_date("2026-08-09", db_path=db)
    ids = [r["signal_id"] for r in rows]
    assert ids == ["cA", "cB"]                 # newest close_ts first, other date excluded
    a = rows[0]
    assert a["symbol"] == "SPY" and a["strategy"] == "PCS"
    assert a["exit_value"] == 0.40 and a["exit_reason"] == "BREAKEVEN_STOP"
    assert abs(a["realized_pnl"] - (1.2 - 0.40) * 100.0) < 1e-6
    assert a["entry_credit"] == 1.2 and a["close_ts"].startswith("2026-08-09")


def test_get_outcomes_for_date_empty_when_none(tmp_path):
    db = tmp_path / "s.db"
    signal_db.init_db(db)
    assert signal_db.get_outcomes_for_date("2026-08-09", db_path=db) == []


def test_insert_mark_ignores_unknown_columns_without_mutating(tmp_path):
    db = str(tmp_path / "signals.db")
    signal_db.insert_signal({
        "signal_id": "sig1", "scanner_type": "SWING", "symbol": "SPX",
        "strategy": "PCS", "short_strike": 5000.0, "long_strike": 4990.0,
        "call_short": None, "call_long": None,
        "width": 10.0, "expiration": "2026-12-31", "dte_at_entry": 30,
        "entry_credit": 1.0, "entry_max_loss": 9.0, "entry_score": 70,
        "entry_grade": "B", "entry_short_delta": 0.2, "entry_net_theta": 0.05,
        "entry_iv_rank": 40.0, "entry_underlying": 5050.0,
        "first_seen_ts": "2026-06-01T10:00:00-05:00",
        "first_seen_date": "2026-06-01", "dedup_key": "sig1",
        "status": "OPEN",
    }, db_path=db)

    row = {
        "signal_id": "sig1",
        "mark_ts": "2026-06-01T11:00:00-05:00",
        "current_value": 0.40,
        "recommendation": "TAKE_PROFIT",
        "recommendation_code": "TARGET_HIT",   # NOT a signal_marks column
    }
    signal_db.insert_mark(row, db_path=db)              # must not raise
    assert row["recommendation_code"] == "TARGET_HIT"  # caller dict untouched

    conn = signal_db.connect(db)
    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(signal_marks)")}
        assert "recommendation_code" not in cols
        got = conn.execute(
            "SELECT signal_id, current_value, recommendation FROM signal_marks "
            "WHERE signal_id='sig1'"
        ).fetchone()
    finally:
        conn.close()
    assert got["signal_id"] == "sig1"
    assert got["current_value"] == 0.40
    assert got["recommendation"] == "TAKE_PROFIT"


# ── day activity counts (Captured Signals footer) ───────────────────────────
def _open_on(db, signal_id, date_iso):
    signal_db.insert_signal(_sample_signal_row(
        signal_id=signal_id, dedup_key="k" + signal_id), db_path=db)
    conn = signal_db.connect(db)
    conn.execute("UPDATE signals SET first_seen_date=?, first_seen_ts=? "
                 "WHERE signal_id=?", (date_iso, date_iso + "T09:00:00-05:00", signal_id))
    conn.commit(); conn.close()


def test_count_opened_on_counts_only_that_date(tmp_path):
    db = tmp_path / "s.db"
    _open_on(db, "t1", "2026-08-19")
    _open_on(db, "t2", "2026-08-19")
    _open_on(db, "y1", "2026-08-18")
    assert signal_db.count_opened_on("2026-08-19", db_path=db) == 2
    assert signal_db.count_opened_on("2026-08-18", db_path=db) == 1


def test_count_opened_on_counts_a_signal_that_already_closed(tmp_path):
    # "Opened today" is a count of CAPTURES, not of positions still open — a
    # signal taken and closed in the same session must still be counted.
    db = tmp_path / "s.db"
    _open_on(db, "t1", "2026-08-19")
    signal_db.insert_outcome({
        "signal_id": "t1", "close_ts": "2026-08-19T14:00:00-05:00",
        "close_date": "2026-08-19", "exit_value": 0.2, "realized_pnl": 40.0,
        "exit_reason": "TARGET_HIT", "settlement_underlying": None,
    }, new_status="CLOSED", db_path=db)
    assert signal_db.get_signal("t1", db_path=db)["status"] == "CLOSED"
    assert signal_db.count_opened_on("2026-08-19", db_path=db) == 1


def test_count_opened_on_zero_for_a_quiet_day(tmp_path):
    db = tmp_path / "s.db"
    signal_db.init_db(db)
    assert signal_db.count_opened_on("2026-08-19", db_path=db) == 0


# ── the date-RANGE outcome reader (the captured score) ───────────────────────
_SIG_COLS = ("signal_id, scanner_type, symbol, strategy, short_strike, "
             "long_strike, width, expiration, dte_at_entry, entry_credit, "
             "entry_max_loss, entry_score, entry_grade, entry_short_delta, "
             "entry_net_theta, entry_iv_rank, entry_underlying, first_seen_ts, "
             "first_seen_date, dedup_key, status")


def _seed(conn, sid, *, seen_date, close_date, credit=1.00, pnl=50.0,
          scanner="0DTE", reason="MONEY_STOP"):
    """One signal opened on ``seen_date`` and closed on ``close_date``."""
    conn.execute(
        f"INSERT INTO signals({_SIG_COLS}) VALUES ({','.join('?' * 21)})",
        (sid, scanner, "SPY", "PCS", 690, 688, 2, "2026-09-30", 1, credit, 1.4,
         54, "Marginal", -0.15, 5.0, 30.0, 700.0, f"{seen_date}T10:00:00-05:00",
         seen_date, f"k-{sid}", "CLOSED"))
    conn.execute(
        "INSERT INTO signal_outcomes(signal_id, close_ts, close_date, "
        "exit_value, realized_pnl, exit_reason) VALUES (?,?,?,?,?,?)",
        (sid, f"{close_date}T14:00:00-05:00", close_date, 0.50, pnl, reason))
    conn.commit()


def test_get_outcomes_in_range_spans_dates_and_carries_the_open_date(tmp_path):
    """The weekly and monthly rows need BOTH dates: outcomes bucket by the close
    date, while "opened" counts by the date the signal was first seen — and a
    signal opened in August can close in September, so the open date routinely
    falls OUTSIDE the window being read."""
    db_path = tmp_path / "signals.db"
    signal_db.init_db(db_path)
    conn = sqlite3.connect(db_path)
    _seed(conn, "a", seen_date="2026-08-31", close_date="2026-09-01")
    _seed(conn, "b", seen_date="2026-09-02", close_date="2026-09-03",
          scanner="SWING")
    conn.close()

    rows = signal_db.get_outcomes_in_range("2026-09-01", "2026-09-03",
                                           db_path=db_path)
    assert [r["signal_id"] for r in rows] == ["a", "b"]        # oldest close first
    assert rows[0]["first_seen_ts"].startswith("2026-08-31")   # BEFORE the window
    assert rows[0]["scanner_type"] == "0DTE"
    assert rows[1]["scanner_type"] == "SWING"
    assert rows[0]["realized_pnl"] == 50.0
    assert rows[0]["entry_credit"] == 1.00


def test_get_score_totals_counts_as_the_report_does(tmp_path):
    """Closed and realized by the close date, opened by the first-seen date
    whatever became of the signal, both ends inclusive."""
    db_path = tmp_path / "signals.db"
    signal_db.init_db(db_path)
    conn = sqlite3.connect(db_path)
    _seed(conn, "before", seen_date="2026-08-30", close_date="2026-08-31")
    _seed(conn, "straddles", seen_date="2026-08-31", close_date="2026-09-01")
    _seed(conn, "win", seen_date="2026-09-02", close_date="2026-09-30", pnl=25.5)
    _seed(conn, "loss", seen_date="2026-09-02", close_date="2026-09-03", pnl=-80.0)
    _seed(conn, "flat", seen_date="2026-09-30", close_date="2026-10-02", pnl=0.0)
    conn.close()

    t = signal_db.get_score_totals("2026-09-01", "2026-09-30", db_path=db_path)
    assert t == {"realized": round(50.0 + 25.5 - 80.0, 2), "closed": 3,
                 "wins": 2, "losses": 1, "opened": 3}
    assert signal_db.get_score_totals("2027-01-01", "2027-01-31",
                                      db_path=db_path) == {
        "realized": 0.0, "closed": 0, "wins": 0, "losses": 0, "opened": 0}


def test_get_outcomes_in_range_is_inclusive_at_both_ends(tmp_path):
    """A half-open range would silently drop the newest day — which is exactly
    the day the Daily row is made of."""
    db_path = tmp_path / "signals.db"
    signal_db.init_db(db_path)
    conn = sqlite3.connect(db_path)
    _seed(conn, "a", seen_date="2026-09-03", close_date="2026-09-03")
    conn.close()

    assert len(signal_db.get_outcomes_in_range(
        "2026-09-03", "2026-09-03", db_path=db_path)) == 1
    assert signal_db.get_outcomes_in_range(
        "2026-09-04", "2026-09-05", db_path=db_path) == []
    assert signal_db.get_outcomes_in_range(
        "2026-09-01", "2026-09-02", db_path=db_path) == []


# --- PF-08: the latest-mark lookup is indexed, and a cycle's marks are one write --

def _plan(conn, sql, args=()):
    return " | ".join(str(r[-1]) for r in conn.execute("EXPLAIN QUERY PLAN " + sql, args))


def test_the_latest_mark_lookup_uses_one_index_and_no_sort(tmp_path):
    """``WHERE signal_id = ? ORDER BY mark_ts DESC LIMIT 1`` runs once per open
    signal on every read of the board. On the single-column index it fetched
    every mark of the signal and sorted them (280 ms on 640,000 rows)."""
    db = tmp_path / "signals.db"
    conn = signal_db.connect(db)
    try:
        plan = _plan(conn, "SELECT mark_id FROM signal_marks WHERE signal_id = ? "
                           "ORDER BY mark_ts DESC LIMIT 1", ("a1",))
    finally:
        conn.close()
    assert "idx_marks_signal_ts" in plan
    assert "TEMP B-TREE" not in plan.upper()


def test_an_existing_database_gains_the_index_and_loses_the_redundant_one(tmp_path):
    import sqlite3
    db = tmp_path / "old.db"
    signal_db.connect(db).close()                       # full schema
    raw = sqlite3.connect(db)
    raw.execute("DROP INDEX IF EXISTS idx_marks_signal_ts")
    raw.execute("CREATE INDEX IF NOT EXISTS idx_marks_signal ON signal_marks(signal_id)")
    raw.commit()
    raw.close()
    signal_db._initialised.discard(db.resolve())
    conn = signal_db.connect(db)
    try:
        names = {r[1] for r in conn.execute("PRAGMA index_list(signal_marks)")}
    finally:
        conn.close()
    assert "idx_marks_signal_ts" in names
    # (signal_id) alone is a prefix of (signal_id, mark_ts): pure write cost.
    assert "idx_marks_signal" not in names


def _mark(sid, ts, pnl):
    return {"signal_id": sid, "mark_ts": ts, "mark_date": ts[:10],
            "current_value": 0.3, "unrealized_pnl": pnl,
            "recommendation_code": "HOLD"}           # not a column: must be dropped


def test_insert_marks_writes_every_row(tmp_path):
    db = tmp_path / "signals.db"
    signal_db.insert_signal(_sample_signal_row(dedup_key="k1"), db_path=db)
    n = signal_db.insert_marks(
        [_mark("a1", "2026-04-15T10:00:00-05:00", 10.0),
         _mark("a1", "2026-04-15T11:00:00-05:00", 20.0)], db_path=db)
    assert n == 2
    conn = signal_db.connect(db)
    try:
        got = [r[0] for r in conn.execute(
            "SELECT unrealized_pnl FROM signal_marks ORDER BY mark_ts")]
    finally:
        conn.close()
    assert got == [10.0, 20.0]
    assert signal_db.peak_unrealized("a1", db_path=db) == 20.0


def test_insert_marks_is_one_transaction(tmp_path):
    """A row that cannot be written takes the whole batch with it, which is
    what one transaction means; nothing is left half-written."""
    import pytest
    db = tmp_path / "signals.db"
    signal_db.insert_signal(_sample_signal_row(dedup_key="k1"), db_path=db)
    bad = {"signal_id": None, "mark_ts": "2026-04-15T12:00:00-05:00"}   # NOT NULL
    with pytest.raises(Exception):
        signal_db.insert_marks(
            [_mark("a1", "2026-04-15T10:00:00-05:00", 10.0), bad], db_path=db)
    conn = signal_db.connect(db)
    try:
        assert conn.execute("SELECT COUNT(*) FROM signal_marks").fetchone()[0] == 0
    finally:
        conn.close()


def test_insert_marks_with_nothing_to_write_opens_nothing(tmp_path):
    assert signal_db.insert_marks([], db_path=tmp_path / "never.db") == 0
    assert not (tmp_path / "never.db").exists()
