"""The gamma delta: gex_history.db's new rows as immutable hourly pieces.

A piece is the input of the merge a takeover runs, so what matters is that every
row after the base is in exactly the hour it belongs to, that a closed piece is
never touched again, and that a correction to one is written beside it.
Design: docs/plans/2026-12-29-intraday-copy-design.md, section 2.
"""
import datetime as dt
import json
import pathlib
import shutil
import sqlite3
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from repo_paths import OPTIONS_SCANNER  # noqa: E402

if str(OPTIONS_SCANNER) not in sys.path:
    sys.path.insert(0, str(OPTIONS_SCANNER))

import gex_history_db as gh  # noqa: E402
from shared.market_calendar import CT  # noqa: E402
from tools import intraday_gex as ig  # noqa: E402
from tools.intraday_set import PIECE_RE  # noqa: E402

VIEW_NAMES = ("gex", "charm", "dex", "vanna", "prem")
VIEWS = len(VIEW_NAMES)
DAY = dt.date(2026, 12, 29)
APPEND = ("snapshots", "gex_term_snapshots", "hiro_minutes")


def at(hour, minute, day=DAY):
    return dt.datetime.combine(day, dt.time(hour, minute))


def ts(hour, minute, day=DAY):
    return int(at(hour, minute, day).replace(tzinfo=CT).timestamp())


def iso(stamp):
    return dt.datetime.fromtimestamp(stamp, CT).isoformat()


def add_minute(conn, stamp, symbols=("SPY",)):
    for symbol in symbols:
        conn.executemany(
            "INSERT INTO snapshots (symbol, view, ts, net_total, gex_json) "
            "VALUES (?, ?, ?, ?, ?)",
            [(symbol, v, stamp, 0.1 * i + stamp % 977, b"G1" + bytes(i))
             for i, v in enumerate(VIEW_NAMES)])
        conn.execute("INSERT INTO hiro_minutes VALUES (?, ?, 1.0, 0.3, 2.0, 3.0)",
                     (symbol, stamp))
    conn.execute("INSERT INTO gex_term_snapshots VALUES "
                 "(?, 'SPX', '2026-12-31', 6900.0, 2.0, -1.0, 1.0, 6905.0)",
                 (iso(stamp),))
    conn.commit()


def flow_row(conn, day, alert_id, bought):
    conn.execute(
        "INSERT OR REPLACE INTO flow_contract_days (session_date, alert_id, symbol, "
        "osi, poll_bought, poll_sold, poll_unlabelled) VALUES (?, ?, 'SPY', 'x', ?, 0, 0)",
        (day, alert_id, bought))
    conn.commit()


@pytest.fixture
def make(tmp_path):
    def _make(*stamps, name="gex_history.db", symbols=("SPY",)):
        path = tmp_path / name
        conn = sqlite3.connect(path)
        gh.init_schema(conn)
        for stamp in stamps:
            add_minute(conn, stamp, symbols)
        conn.close()
        return path
    return _make


@pytest.fixture
def gex(make):
    return make(ts(13, 59), ts(14, 5), ts(14, 40), ts(15, 10))


@pytest.fixture
def out(tmp_path):
    return tmp_path / "set" / "gex"


def marks_at(stamp):
    return {"snapshots": stamp, "gex_term_snapshots": iso(stamp),
            "hiro_minutes": stamp,
            "day": dt.datetime.fromtimestamp(stamp, CT).date().isoformat()}


MARKS_1359 = marks_at(ts(13, 59))


def run(path, sql, *args):
    conn = sqlite3.connect(path)
    try:
        got = conn.execute(sql, args).fetchall()
        conn.commit()
        return got
    finally:
        conn.close()


def rows(path, table):
    return run(path, f"SELECT count(*) FROM {table}")[0][0]


def names(folder):
    return sorted(p.name for p in folder.iterdir())


def through_json(state):
    return json.loads(json.dumps(state))


# --- the rules -----------------------------------------------------------------

def test_every_table_has_a_rule(gex):
    conn = sqlite3.connect(gex)
    assert ig.unnamed_tables(conn) == []
    conn.close()


def test_an_unnamed_table_is_reported(gex):
    conn = sqlite3.connect(gex)
    conn.execute("CREATE TABLE new_thing (a)")
    conn.commit()
    assert ig.unnamed_tables(conn) == ["new_thing"]
    conn.close()


def test_base_marks_are_the_newest_keys_and_the_day(gex):
    assert ig.base_marks(gex) == marks_at(ts(15, 10))


def test_base_marks_of_an_empty_store(make):
    assert ig.base_marks(make()) == {
        "snapshots": None, "gex_term_snapshots": None, "hiro_minutes": None,
        "day": dt.datetime.now(CT).date().isoformat()}


def test_a_base_taken_on_a_holiday_starts_the_flow_rows_at_the_last_session(make):
    """Futures gamma writes on an exchange holiday, and the next session still
    writes its verdicts into the flow rows of the session before it."""
    gex = make(ts(17, 5, dt.date(2026, 12, 25)))
    conn = sqlite3.connect(gex)
    flow_row(conn, "2026-12-23", "older", 1.0)
    flow_row(conn, "2026-12-24", "a", 1.0)
    assert ig.base_marks(gex)["day"] == "2026-12-24"
    flow_row(conn, "2026-12-28", "b", 1.0)      # and never later than the snapshots
    conn.close()
    assert ig.base_marks(gex)["day"] == "2026-12-25"


# --- hourly pieces -------------------------------------------------------------

def test_hours_before_now_are_closed_and_the_current_hour_is_live(gex, out):
    state = ig.export(gex, out, marks=MARKS_1359, now=at(15, 12), recheck_min=90,
                      prior=None)
    # 13: the base's own last minute, exported again (see the recheck window below)
    assert names(out) == ["closed-20261229-13.db", "closed-20261229-14.db", "live.db"]
    for table, per_minute in (("snapshots", VIEWS), ("gex_term_snapshots", 1),
                              ("hiro_minutes", 1)):
        assert rows(out / "closed-20261229-14.db", table) == 2 * per_minute
        assert rows(out / "live.db", table) == 1 * per_minute
        assert state["rows"][table] == 4 * per_minute
    assert state["last"]["snapshots"] == ts(15, 10)
    assert state["last"]["gex_term_snapshots"] == iso(ts(15, 10))
    assert {n: p["hour"] for n, p in state["pieces"].items()} == {
        "closed-20261229-13.db": "20261229-13",
        "closed-20261229-14.db": "20261229-14", "live.db": "20261229-15"}
    assert all(PIECE_RE.fullmatch(n) for n in state["pieces"])
    assert state["pieces"]["closed-20261229-14.db"]["fp"]["snapshots"][0] == 2 * VIEWS


@pytest.mark.parametrize("recheck,first,oldest", [
    (0, (13, 29), "13"), (30, (12, 59), "12"), (90, (11, 59), "12")])
def test_the_pieces_together_are_the_source_from_the_window_on(
        make, out, recheck, first, oldest):
    gex = make(*(ts(h, m) for h in (12, 13, 14, 15) for m in (0, 29, 30, 59)),
               symbols=("SPY", "$SPX", "QQQ"))
    marks = marks_at(ts(13, 29))                    # a base in the middle of an hour
    ig.export(gex, out, marks=marks, now=at(15, 59), recheck_min=recheck, prior=None)
    assert names(out) == [f"closed-20261229-{h}.db" for h in
                          ("12", "13", "14") if h >= oldest] + ["live.db"]
    for table in APPEND:
        key = ig.GEX_TABLES[table].key
        want = run(gex, f"SELECT * FROM {table} WHERE {key} >= ?",
                   marks_at(ts(*first))[table])
        got = [r for p in out.iterdir() for r in run(p, f"SELECT * FROM {table}")]
        assert sorted(got, key=repr) == sorted(want, key=repr) and want


def test_an_empty_base_exports_everything(gex, out):
    marks = {**dict.fromkeys(APPEND), "day": DAY.isoformat()}
    state = ig.export(gex, out, marks=marks, now=at(15, 12), recheck_min=90, prior=None)
    assert names(out) == ["closed-20261229-13.db", "closed-20261229-14.db", "live.db"]
    assert state["rows"]["snapshots"] == 4 * VIEWS


def test_nothing_new_since_the_base_exports_only_its_last_minute(gex, out):
    state = ig.export(gex, out, marks=marks_at(ts(15, 10)), now=at(16, 0),
                      recheck_min=0, prior=None)
    assert names(out) == ["closed-20261229-15.db", "live.db"]
    assert state["last"]["snapshots"] == ts(15, 10)
    assert state["rows"]["snapshots"] == VIEWS


def test_an_empty_source_keeps_the_marks(make, out):
    state = ig.export(make(), out, marks=MARKS_1359, now=at(16, 0), recheck_min=90,
                      prior=None)
    assert names(out) == ["live.db"]
    assert state["last"]["snapshots"] == ts(13, 59) and state["rows"]["snapshots"] == 0


@pytest.mark.parametrize("recheck", [0, 90])
def test_a_minute_the_base_holds_half_of_is_completed(make, out, recheck):
    minute = ts(20, 0)
    base = make(ts(19, 59), minute, name="base.db", symbols=("SPY",))
    marks = ig.base_marks(base)
    assert marks["snapshots"] == minute
    gex = make(ts(19, 59), minute, symbols=("SPY", "QQQ"))      # QQQ came later
    ig.export(gex, out, marks=marks, now=at(20, 4), recheck_min=recheck, prior=None)
    for table, per_symbol in (("snapshots", VIEWS), ("hiro_minutes", 1)):
        assert run(out / "live.db", f"SELECT symbol, count(*) FROM {table} "
                   "WHERE ts = ? GROUP BY symbol", minute) == [
            ("QQQ", per_symbol), ("SPY", per_symbol)]


def test_a_minute_before_the_base_derived_again_after_it_is_exported(make, out):
    gex = make(ts(19, 40), ts(20, 0))
    marks = ig.base_marks(gex)
    s1 = ig.export(gex, out, marks=marks, now=at(20, 4), recheck_min=90, prior=None)
    run(gex, "UPDATE snapshots SET net_total = 123.0 WHERE ts = ?", ts(19, 40))
    ig.export(gex, out, marks=marks, now=at(20, 9), recheck_min=90, prior=s1)
    assert run(out / "closed-20261229-19.1.db",
               "SELECT DISTINCT net_total FROM snapshots") == [(123.0,)]


def test_a_row_stamped_after_now_is_in_the_live_piece(gex, out):
    # A run that starts at 14:59 can read the 15:10 row's hour already.
    ig.export(gex, out, marks=MARKS_1359, now=at(14, 59), recheck_min=90, prior=None)
    assert names(out) == ["closed-20261229-13.db", "live.db"]
    assert rows(out / "live.db", "snapshots") == 3 * VIEWS


def test_the_same_clock_hour_on_two_days_does_not_collide(make, out):
    friday, sunday, monday = (dt.date(2026, 12, d) for d in (25, 27, 28))
    gex = make(ts(15, 0, friday), ts(17, 5, sunday), ts(17, 5, monday))
    ig.export(gex, out, marks=marks_at(ts(15, 0, friday)), now=at(18, 0, monday),
              recheck_min=90, prior=None)
    assert names(out) == ["closed-20261225-15.db", "closed-20261227-17.db",
                          "closed-20261228-17.db", "live.db"]


def test_the_repeated_november_hour_is_one_piece(make, out):
    first = int(dt.datetime(2026, 11, 1, 1, 30, tzinfo=CT).timestamp())
    gex = make(first, first + 3600, first + 7200)       # 01:30, 01:30 again, 02:30
    marks = {**dict.fromkeys(APPEND), "day": "2026-11-01"}
    ig.export(gex, out, marks=marks, now=dt.datetime(2026, 11, 1, 3, 0),
              recheck_min=0, prior=None)
    assert names(out) == ["closed-20261101-01.db", "closed-20261101-02.db", "live.db"]
    for table in ("hiro_minutes", "gex_term_snapshots"):
        assert rows(out / "closed-20261101-01.db", table) == 2


# --- closed pieces -------------------------------------------------------------

def test_a_closed_piece_is_never_rewritten(gex, out):
    s1 = ig.export(gex, out, marks=MARKS_1359, now=at(15, 12), recheck_min=0, prior=None)
    before = (out / "closed-20261229-14.db").stat().st_mtime_ns
    s2 = ig.export(gex, out, marks=MARKS_1359, now=at(15, 17), recheck_min=0,
                   prior=through_json(s1))
    assert (out / "closed-20261229-14.db").stat().st_mtime_ns == before
    assert s2["pieces"]["closed-20261229-14.db"] == s1["pieces"]["closed-20261229-14.db"]


@pytest.mark.parametrize("remembered", [True, False])
def test_an_unchanged_hour_inside_the_recheck_window_is_left_alone(make, out, remembered):
    """Also with no prior state: a run killed after the rename and before
    STATE.json. The piece's own fingerprint must equal the store's, floats and all."""
    gex = make(*(ts(14, m) for m in range(0, 60, 7)), symbols=("SPY", "$SPX", "QQQ"))
    s1 = ig.export(gex, out, marks=MARKS_1359, now=at(15, 12), recheck_min=90, prior=None)
    s2 = ig.export(gex, out, marks=MARKS_1359, now=at(15, 17), recheck_min=90,
                   prior=through_json(s1) if remembered else None)
    assert names(out) == ["closed-20261229-14.db", "live.db"]
    assert s2["pieces"] == s1["pieces"]


def test_a_late_rederive_makes_a_numbered_piece(gex, out):
    s1 = ig.export(gex, out, marks=MARKS_1359, now=at(15, 12), recheck_min=90, prior=None)
    old = (out / "closed-20261229-14.db").read_bytes()
    run(gex, "UPDATE snapshots SET net_total = 123.0 WHERE ts = ?", ts(14, 40))
    s2 = ig.export(gex, out, marks=MARKS_1359, now=at(15, 17), recheck_min=90, prior=s1)
    new = out / "closed-20261229-14.1.db"
    assert (out / "closed-20261229-14.db").read_bytes() == old
    assert run(new, "SELECT DISTINCT net_total FROM snapshots WHERE ts = ?",
               ts(14, 40)) == [(123.0,)]
    assert rows(new, "snapshots") == 2 * VIEWS          # the whole hour, not the change

    # The numbered piece is now the one compared: no change writes nothing, and
    # another change (here a minute that arrived late) takes the next number.
    s3 = ig.export(gex, out, marks=MARKS_1359, now=at(15, 22), recheck_min=90, prior=s2)
    assert names(out) == ["closed-20261229-13.db", "closed-20261229-14.1.db",
                          "closed-20261229-14.db", "live.db"]
    conn = sqlite3.connect(gex)
    add_minute(conn, ts(14, 59))
    conn.close()
    s4 = ig.export(gex, out, marks=MARKS_1359, now=at(15, 27), recheck_min=90, prior=s3)
    assert rows(out / "closed-20261229-14.2.db", "snapshots") == 3 * VIEWS
    assert set(s4["pieces"]) == set(names(out))


def test_a_late_row_in_an_hour_past_the_recheck_window_is_still_exported(make, out):
    """A run at 15:02 closes 14:00 with the rows it has; the rest of the hour
    commits only when no run has succeeded for longer than the window."""
    gex = make(*(ts(14, m) for m in range(0, 20)))
    s1 = ig.export(gex, out, marks=MARKS_1359, now=at(15, 2), recheck_min=90, prior=None)
    conn = sqlite3.connect(gex)
    for stamp in range(ts(14, 20), ts(16, 32), 60):
        add_minute(conn, stamp)
    conn.close()
    s2 = ig.export(gex, out, marks=MARKS_1359, now=at(16, 32), recheck_min=90,
                   prior=through_json(s1))
    assert names(out) == ["closed-20261229-14.1.db", "closed-20261229-14.db",
                          "closed-20261229-15.db", "live.db"]
    for table in APPEND:
        held = {r for p in out.iterdir() for r in run(p, f"SELECT * FROM {table}")}
        assert held == set(run(gex, f"SELECT * FROM {table}"))
        assert s2["rows"][table] == len(held)
    # and the numbered piece settles it
    s3 = ig.export(gex, out, marks=MARKS_1359, now=at(16, 37), recheck_min=90, prior=s2)
    assert set(s3["pieces"]) == set(s2["pieces"]) == set(names(out))


@pytest.mark.parametrize("table", APPEND)
def test_a_late_row_in_any_one_table_is_enough(gex, out, table):
    s1 = ig.export(gex, out, marks=MARKS_1359, now=at(15, 12), recheck_min=90, prior=None)
    conn = sqlite3.connect(gex)
    add_minute(conn, ts(14, 50))
    for other in set(APPEND) - {table}:
        key = ig.GEX_TABLES[other].key
        conn.execute(f"DELETE FROM {other} WHERE {key} = ?",
                     (marks_at(ts(14, 50))[other],))
    conn.commit()
    conn.close()
    ig.export(gex, out, marks=MARKS_1359, now=at(18, 0), recheck_min=90, prior=s1)
    assert "closed-20261229-14.1.db" in names(out)


def test_a_changed_value_outside_the_recheck_window_is_not_compared(gex, out):
    s1 = ig.export(gex, out, marks=MARKS_1359, now=at(15, 12), recheck_min=90, prior=None)
    run(gex, "UPDATE snapshots SET net_total = 123.0 WHERE ts = ?", ts(14, 40))
    ig.export(gex, out, marks=MARKS_1359, now=at(16, 30), recheck_min=90, prior=s1)
    assert "closed-20261229-14.1.db" not in names(out)


# --- the table updated in place ------------------------------------------------

def test_flow_days_from_the_base_day_are_whole_in_live(gex, out):
    conn = sqlite3.connect(gex)
    flow_row(conn, "2026-12-28", "older", 1.0)
    flow_row(conn, "2026-12-29", "a", 1.0)
    s1 = ig.export(gex, out, marks=MARKS_1359, now=at(15, 12), recheck_min=90, prior=None)
    flow_row(conn, "2026-12-29", "a", 9.0)
    flow_row(conn, "2026-12-30", "b", 2.0)
    conn.close()
    s2 = ig.export(gex, out, marks=MARKS_1359, now=at(15, 17), recheck_min=90, prior=s1)
    assert run(out / "live.db", "SELECT session_date, alert_id, poll_bought "
               "FROM flow_contract_days ORDER BY 1") == [
        ("2026-12-29", "a", 9.0), ("2026-12-30", "b", 2.0)]
    assert rows(out / "closed-20261229-14.db", "flow_contract_days") == 0
    assert s2["rows"]["flow_contract_days"] == 2
    assert s2["last"]["flow_contract_days"] == "2026-12-30"


# --- the source ----------------------------------------------------------------

def test_a_new_column_is_carried(gex, out):
    run(gex, "ALTER TABLE snapshots ADD COLUMN extra REAL")
    run(gex, "UPDATE snapshots SET extra = 7.5")
    ig.export(gex, out, marks=MARKS_1359, now=at(15, 12), recheck_min=90, prior=None)
    for name in names(out):
        assert run(out / name, "SELECT DISTINCT extra FROM snapshots") == [(7.5,)]


def test_the_source_is_read_in_one_read_only_transaction(gex, out, monkeypatch):
    seen, uris, connect = [], [], sqlite3.connect

    def tracing(database, *a, **kw):
        conn = connect(database, *a, **kw)
        if "gex_history.db" in str(database):
            uris.append(database)
            conn.set_trace_callback(seen.append)
        return conn

    monkeypatch.setattr(sqlite3, "connect", tracing)
    ig.export(gex, out, marks=MARKS_1359, now=at(15, 12), recheck_min=90, prior=None)
    assert len(uris) == 1 and uris[0].endswith("?mode=ro")
    assert seen[0] == "BEGIN" and len(seen) > 5
    assert {s.split()[0] for s in seen[1:]} == {"SELECT", "PRAGMA"}


def test_a_store_without_one_of_the_tables_says_so(gex, out):
    whole = ig.export(gex, out, marks=MARKS_1359, now=at(15, 12), recheck_min=90,
                      prior=None)
    assert whole["missing_tables"] == []
    run(gex, "DROP TABLE hiro_minutes")
    run(gex, "DROP TABLE flow_contract_days")
    state = ig.export(gex, out, marks=MARKS_1359, now=at(15, 17), recheck_min=90,
                      prior=whole)
    assert state["missing_tables"] == ["flow_contract_days", "hiro_minutes"]
    assert rows(out / "live.db", "snapshots") == VIEWS


def test_the_collector_can_write_while_an_export_reads(gex, out, monkeypatch):
    """Prod's store is in WAL mode: the read transaction stops no writer, and
    does not see what was written after it began."""
    assert run(gex, "PRAGMA journal_mode=WAL") == [("wal",)]
    writer = sqlite3.connect(gex, timeout=0)
    write_piece, wrote = ig._write_piece, []

    def writing_meanwhile(*args):
        stamp = ts(15, 11) + 60 * len(wrote)
        add_minute(writer, stamp)               # raises if the store is locked
        wrote.append(stamp)
        write_piece(*args)

    monkeypatch.setattr(ig, "_write_piece", writing_meanwhile)
    state = ig.export(gex, out, marks=MARKS_1359, now=at(15, 12), recheck_min=90,
                      prior=None)
    writer.close()
    assert len(wrote) == 3 and rows(gex, "hiro_minutes") == 4 + 3
    assert rows(out / "live.db", "hiro_minutes") == 1
    assert state["last"]["hiro_minutes"] == ts(15, 10)


def test_every_read_by_time_seeks_in_the_primary_key(gex):
    conn = sqlite3.connect(gex)
    for name, table in ig._tables(conn).items():
        statements = []
        conn.set_trace_callback(statements.append)
        assert table._groups() == table.groups
        for what in ("*", "count(*)"):
            for cur in table.select(what, low=_low(name)):
                cur.fetchall()
        conn.set_trace_callback(None)
        assert len(statements) == 2 * len(table.groups) + (
            len(table.groups) + 1 if table.prefix else 0)
        for sql in statements:
            plan = conn.execute("EXPLAIN QUERY PLAN " + sql).fetchall()
            assert [p[3].split()[0] for p in plan] == ["SEARCH"], (sql, plan)
    conn.close()


def _low(name):
    return ts(14, 0) if ig.GEX_TABLES[name].fmt == "epoch" else "2026-12-29"


def test_a_locked_store_is_busy(gex, out):
    holder = sqlite3.connect(gex, isolation_level=None)
    holder.execute("BEGIN EXCLUSIVE")
    try:
        with pytest.raises(ig.GexBusy):
            ig.export(gex, out, marks=MARKS_1359, now=at(15, 12), recheck_min=90,
                      prior=None, timeout_s=0.05)
    finally:
        holder.close()


def test_a_missing_store_is_an_error_not_busy(tmp_path, out):
    with pytest.raises(sqlite3.OperationalError):
        ig.export(tmp_path / "absent.db", out, marks=MARKS_1359, now=at(15, 12),
                  recheck_min=90, prior=None)
    assert not (tmp_path / "absent.db").exists()


# --- a killed run --------------------------------------------------------------

def test_a_killed_run_leaves_no_partial_as_a_piece(gex, out, monkeypatch):
    def killed(*_a):
        raise KeyboardInterrupt

    with monkeypatch.context() as m:
        m.setattr(ig.os, "replace", killed)
        with pytest.raises(KeyboardInterrupt):
            ig.export(gex, out, marks=MARKS_1359, now=at(15, 12), recheck_min=90,
                      prior=None)
    assert names(out) == ["closed-20261229-13.db.partial"]
    ig.export(gex, out, marks=MARKS_1359, now=at(15, 17), recheck_min=90, prior=None)
    assert names(out) == ["closed-20261229-13.db", "closed-20261229-14.db", "live.db"]


# --- the merge -----------------------------------------------------------------

def copy_of(src):
    """The nightly generation's copy of the store, as it was at this moment."""
    dest = src.with_name("base.db")
    shutil.copy2(src, dest)
    return dest


def dump(path, table):
    return sorted(run(path, f"SELECT * FROM {table}"), key=repr)


def keep(_conn):
    """An ``init_schema`` that changes nothing."""


def totals(path, stamp):
    return run(path, "SELECT DISTINCT net_total FROM snapshots WHERE ts = ?", stamp)


def set_total(path, stamp, value):
    run(path, "UPDATE snapshots SET net_total = ? WHERE ts = ?", value, stamp)


def test_export_then_merge_reproduces_the_source(gex, out):
    base = copy_of(gex)                     # the "nightly generation" copy
    marks = ig.base_marks(base)
    state = None
    for step, now in enumerate((at(15, 22), at(15, 47), at(16, 2), at(16, 17),
                                at(16, 32), at(17, 2))):
        conn = sqlite3.connect(gex)         # new minutes
        add_minute(conn, int(now.replace(tzinfo=CT).timestamp()) - 120, ("SPY", "QQQ"))
        if step == 1:
            flow_row(conn, "2026-12-29", "a", 1.0)
        if step == 3:                       # a tally update
            flow_row(conn, "2026-12-29", "a", 9.0)
        conn.close()
        if step == 3:                       # a re-derive of a closed hour
            set_total(gex, ts(15, 10), 123.0)
        state = ig.export(gex, out, marks=marks, now=now, recheck_min=90,
                          prior=state)
    assert any(".1." in n for n in names(out))
    merged = ig.merge(out, base, init_schema=gh.init_schema)
    for table in ig.GEX_TABLES:
        assert dump(base, table) == dump(gex, table) and dump(gex, table)
        assert merged[table] >= 1
    assert merged.skipped == []


def test_pieces_are_ordered_by_hour_and_number_with_live_last(out):
    out.mkdir(parents=True)
    want = ["closed-20261228-23.db", "closed-20261229-09.db",
            "closed-20261229-09.1.db", "closed-20261229-09.2.db",
            "closed-20261229-09.10.db", "closed-20261229-10.db", "live.db"]
    for name in [*reversed(want), "closed-20261229-10.db.partial", "notes.txt"]:
        (out / name).touch()
    assert [p.name for p in ig.piece_order(out)] == want


def test_a_folder_with_no_live_piece_orders_the_closed_ones(out):
    out.mkdir(parents=True)
    (out / "closed-20261229-09.db").touch()
    assert [p.name for p in ig.piece_order(out)] == ["closed-20261229-09.db"]


def test_numbered_piece_wins_over_the_original(gex, out):
    base = copy_of(gex)
    s1 = ig.export(gex, out, marks=MARKS_1359, now=at(15, 12), recheck_min=90, prior=None)
    set_total(gex, ts(14, 40), 123.0)
    ig.export(gex, out, marks=MARKS_1359, now=at(15, 17), recheck_min=90, prior=s1)
    assert "closed-20261229-14.1.db" in names(out)
    ig.merge(out, base, init_schema=gh.init_schema)
    assert totals(base, ts(14, 40)) == [(123.0,)]


def test_every_piece_is_merged_so_a_removed_row_stays(gex, out):
    """A re-derive that removed a row: the earlier piece still holds it."""
    base = copy_of(gex)
    conn = sqlite3.connect(gex)
    add_minute(conn, ts(14, 50))
    conn.close()
    s1 = ig.export(gex, out, marks=MARKS_1359, now=at(15, 12), recheck_min=90, prior=None)
    run(gex, "DELETE FROM snapshots WHERE ts = ?", ts(14, 50))
    set_total(gex, ts(14, 40), 123.0)
    ig.export(gex, out, marks=MARKS_1359, now=at(15, 17), recheck_min=90, prior=s1)
    assert rows(out / "closed-20261229-14.1.db", "snapshots") == 2 * VIEWS
    ig.merge(out, base, init_schema=gh.init_schema)
    assert run(base, "SELECT count(*) FROM snapshots WHERE ts = ?",
               ts(14, 50)) == [(VIEWS,)]
    assert totals(base, ts(14, 40)) == [(123.0,)]


def test_the_live_piece_is_merged_over_the_closed_ones(gex, out):
    base = copy_of(gex)
    ig.export(gex, out, marks=MARKS_1359, now=at(15, 12), recheck_min=90, prior=None)
    shutil.copy2(out / "closed-20261229-14.db", out / "live.db")
    set_total(out / "live.db", ts(14, 40), 55.0)
    ig.merge(out, base, init_schema=gh.init_schema)
    assert totals(base, ts(14, 40)) == [(55.0,)]


def test_merge_says_what_it_skipped_and_counts_rows(gex, out, make):
    ig.export(gex, out, marks=MARKS_1359, now=at(15, 12), recheck_min=90, prior=None)
    (out / "closed-20261229-16.db.partial").write_bytes(b"half")
    (out / "notes.txt").write_text("x", encoding="utf-8")
    dest = make(name="dest.db")
    merged = ig.merge(out, dest, init_schema=gh.init_schema)
    assert merged.skipped == ["closed-20261229-16.db.partial", "notes.txt"]
    assert merged == {"snapshots": 4 * VIEWS, "gex_term_snapshots": 4,
                      "hiro_minutes": 4, "flow_contract_days": 0}


def test_merge_initialises_the_destination_first(gex, out, tmp_path):
    ig.export(gex, out, marks=MARKS_1359, now=at(15, 12), recheck_min=90, prior=None)
    dest = tmp_path / "dest.db"
    ig.merge(out, dest, init_schema=gh.init_schema)
    assert rows(dest, "snapshots") == 4 * VIEWS


def test_the_pieces_are_only_read(gex, out, monkeypatch):
    base = copy_of(gex)
    ig.export(gex, out, marks=MARKS_1359, now=at(15, 12), recheck_min=90, prior=None)
    before = {p.name: p.read_bytes() for p in out.iterdir()}
    opened, connect = [], sqlite3.connect

    def tracing(database, *a, **kw):
        opened.append(str(database))
        return connect(database, *a, **kw)

    monkeypatch.setattr(sqlite3, "connect", tracing)
    ig.merge(out, base, init_schema=gh.init_schema)
    pieces = [u for u in opened if "/set/gex/" in u]
    assert pieces and all(u.endswith("?mode=ro&immutable=1") for u in pieces)
    assert {p.name: p.read_bytes() for p in out.iterdir()} == before


def extra_column(path):
    run(path, "ALTER TABLE snapshots ADD COLUMN extra REAL")


def extra_table(path):
    run(path, "CREATE TABLE new_thing (a)")


def not_a_database(path):
    path.write_bytes(b"not a database" * 500)


def truncated(path):
    path.write_bytes(path.read_bytes()[:len(path.read_bytes()) // 2])


def emptied(path):
    path.write_bytes(b"")


def fails_quick_check(path):
    """A file every table of which reads, and the check still refuses: its
    header counts free pages it does not have."""
    data = bytearray(path.read_bytes())
    data[36:40] = (5).to_bytes(4, "big")
    path.write_bytes(data)
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    assert conn.execute("SELECT count(*) FROM snapshots").fetchone()[0]
    assert conn.execute("PRAGMA quick_check").fetchall() != [("ok",)]
    conn.close()


@pytest.mark.parametrize("damage", [extra_column, extra_table, not_a_database,
                                    truncated, emptied, fails_quick_check])
def test_a_bad_piece_refuses_the_whole_merge(gex, out, damage):
    base = copy_of(gex)
    set_total(gex, ts(14, 5), 77.0)         # an earlier piece would change the base
    ig.export(gex, out, marks=MARKS_1359, now=at(15, 12), recheck_min=90, prior=None)
    damage(out / "live.db")                 # the last one merged
    before = {t: dump(base, t) for t in ig.GEX_TABLES}
    with pytest.raises(ig.MergeError) as raised:
        ig.merge(out, base, init_schema=keep)
    assert raised.value.piece_name == "live.db" and raised.value.reason
    assert {t: dump(base, t) for t in ig.GEX_TABLES} == before


def test_a_write_that_fails_part_way_rolls_everything_back(gex, out):
    base = copy_of(gex)
    set_total(gex, ts(14, 5), 77.0)
    ig.export(gex, out, marks=MARKS_1359, now=at(15, 12), recheck_min=90, prior=None)
    run(base, "CREATE TRIGGER stop BEFORE INSERT ON hiro_minutes WHEN NEW.ts = "
              f"{ts(15, 10)} BEGIN SELECT RAISE(ABORT, 'full'); END")
    before = {t: dump(base, t) for t in ig.GEX_TABLES}
    with pytest.raises(ig.MergeError) as raised:
        ig.merge(out, base, init_schema=gh.init_schema)
    assert raised.value.piece_name == "live.db" and "full" in raised.value.reason
    assert {t: dump(base, t) for t in ig.GEX_TABLES} == before
