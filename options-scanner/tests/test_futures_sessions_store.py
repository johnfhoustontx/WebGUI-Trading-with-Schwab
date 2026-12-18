"""The futures session in the gamma store and the archive: 17:00 CT the evening
before to 16:00 CT, so one session spans two calendar days."""
import datetime as dt
import sqlite3

import gex_archive as ga
import gex_history_db as gh
from shared import market_calendar as mc

CFG = {"enabled": True, "grid_interval_min": 5, "strike_band": 0.15, "term_interval_min": 15}
MON = dt.date(2026, 12, 14)   # session: Sun 12-13 17:00 -> Mon 12-14 16:00
TUE = dt.date(2026, 12, 15)


def _ct(day, hour, minute=0):
    return int(dt.datetime(day.year, day.month, day.day, hour, minute, tzinfo=mc.CT).timestamp())


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.executescript(gh._SCHEMA + gh.TERM_SCHEMA_SQL)
    return conn


def _row(conn, symbol, ts, view="gex", spot=100.0):
    conn.execute(
        "INSERT INTO snapshots (symbol, view, ts, spot, net_total, gex_json) "
        "VALUES (?, ?, ?, ?, 1.0, ?)",
        (symbol, view, ts, spot, gh._encode_grid({100.0: {"call": 1.0, "put": -1.0, "net": 0.0}})))


def test_equity_range_unchanged():
    for d in (MON, dt.date(2026, 1, 2), None):
        assert gh.session_range("SPY", d) == gh._local_unix_range(d)
        assert gh.session_range("$SPX", d) == gh._local_unix_range(d)


def test_futures_range_starts_previous_evening():
    start, end = gh.session_range("/ES", MON)
    assert start == _ct(dt.date(2026, 12, 13), 17)      # Sunday 17:00
    assert end == _ct(MON, 16)                          # Monday 16:00
    assert gh.session_range("/NQ", MON) == (start, end)


def test_futures_range_after_a_holiday_starts_on_the_holiday_evening():
    start, end = gh.session_range("/ES", dt.date(2027, 1, 19))   # Monday 1-18 is MLK day
    assert start == _ct(dt.date(2027, 1, 18), 17)
    assert end == _ct(dt.date(2027, 1, 19), 16)


def test_futures_default_range_is_the_current_futures_session(monkeypatch):
    seen = {}

    def fake(now):
        seen["now"] = now
        return MON
    monkeypatch.setattr(mc, "futures_session_date", fake)
    assert gh.session_range("/ES") == gh.session_range("/ES", MON)
    assert "now" in seen


def test_load_today_futures_includes_overnight_rows(monkeypatch):
    monkeypatch.setattr(mc, "futures_session_date", lambda now: MON)
    conn = _conn()
    sun_eve = _ct(dt.date(2026, 12, 13), 18)
    mon_am = _ct(MON, 9)
    mon_post = _ct(MON, 16, 30)       # next session's halt: belongs to nobody yet
    mon_eve = _ct(MON, 18)            # Tuesday's session
    before = _ct(dt.date(2026, 12, 13), 16)
    for ts in (sun_eve, mon_am, mon_post, mon_eve, before):
        _row(conn, "/ES", ts)
    got = [r[0] for r in gh.load_today(conn, "/ES", "gex")]
    assert got == [sun_eve, mon_am]
    got = [r[0] for r in gh.load_date_with_grid(conn, "/ES", "gex", TUE)]
    assert got == [mon_eve]
    assert gh.latest_spot_flip(conn, "/ES", "gex", MON)[0] == mon_am
    assert [r[0] for r in gh.load_flow_series(conn, "/ES", MON)] == [sun_eve, mon_am]


def test_equity_reader_keeps_calendar_day():
    conn = _conn()
    d = dt.date(2026, 12, 14)
    s, e = gh._local_unix_range(d)
    _row(conn, "SPY", s + 3600)
    _row(conn, "SPY", e + 3600)
    assert [r[0] for r in gh.load_date_with_grid(conn, "SPY", "gex", d)] == [s + 3600]


def test_purge_counts_futures_sessions():
    conn = _conn()
    days = [dt.date(2026, 12, 7) + dt.timedelta(days=i) for i in range(5)]   # Mon..Fri
    # session D: evening before at 18:00 plus D at 09:00
    for d in days:
        _row(conn, "/ES", _ct(d - dt.timedelta(days=1), 18))
        _row(conn, "/ES", _ct(d, 9))
        _row(conn, "SPY", _ct(d, 9))
    # Friday 18:00 belongs to Monday's session 12-14
    _row(conn, "/ES", _ct(days[-1], 18))
    gh.purge_keep_sessions(conn, keep_sessions=2)
    # equity: Thu + Fri kept. futures: sessions 12-14 and 12-11 kept
    rows = {r[0] for r in conn.execute("SELECT ts FROM snapshots WHERE symbol='/ES'")}
    assert _ct(days[4] - dt.timedelta(days=1), 18) in rows       # Thu 18:00 -> Fri session
    assert _ct(days[4], 9) in rows
    assert _ct(days[4], 18) in rows                              # Fri 18:00 -> Mon session
    assert _ct(days[3], 9) not in rows                           # Thu session (12-10) gone
    assert _ct(days[3], 18) in rows                              # Thu 18:00 -> Fri session, kept
    assert _ct(days[3] - dt.timedelta(days=1), 18) not in rows   # Wed 18:00 is Thu's session
    spy = {r[0] for r in conn.execute("SELECT ts FROM snapshots WHERE symbol='SPY'")}
    assert spy == {_ct(days[3], 9), _ct(days[4], 9)}


def test_purge_never_splits_a_futures_session():
    conn = _conn()
    # sessions Thu 12-10, Fri 12-11, Mon 12-14; keep 2 -> Thu's session deleted whole
    for d in (dt.date(2026, 12, 10), dt.date(2026, 12, 11), dt.date(2026, 12, 14)):
        start, end = gh.session_range("/ES", d)
        _row(conn, "/ES", start)
        _row(conn, "/ES", end - 60)
    gh.purge_keep_sessions(conn, keep_sessions=2)
    left = sorted(r[0] for r in conn.execute("SELECT ts FROM snapshots"))
    s11, e11 = gh.session_range("/ES", dt.date(2026, 12, 11))
    s14, e14 = gh.session_range("/ES", dt.date(2026, 12, 14))
    assert left == [s11, e11 - 60, s14, e14 - 60]


def test_futures_rows_do_not_make_a_sunday_an_equity_session():
    conn = _conn()
    _row(conn, "/ES", _ct(dt.date(2026, 12, 13), 18))
    _row(conn, "SPY", _ct(MON, 9))
    assert gh._distinct_session_dates(conn) == ["2026-12-14"]
    assert gh.futures_session_dates(conn) == ["2026-12-14"]


def test_archive_keeps_futures_session_whole():
    src = _conn()
    sun = _ct(dt.date(2026, 12, 13), 17, 30)
    mon = _ct(MON, 10)
    tonight = _ct(MON, 18)
    for ts in (sun, mon, tonight):
        _row(src, "/ES", ts)
    _row(src, "SPY", _ct(MON, 9))
    arch = ga.connect_archive(":memory:")
    now = dt.datetime(2026, 12, 14, 17, 5)   # after close; tonight's session just began
    done = ga.archive_new_sessions(src, arch, now)
    assert [d for d, *_ in done] == ["2026-12-14"]
    got = sorted(r[0] for r in arch.execute("SELECT ts FROM snapshots WHERE symbol='/ES'"))
    assert got == [sun, mon]                  # whole session, none of tonight's
    # the next run archives Tuesday's session (tonight's) once it has closed
    later = dt.datetime(2026, 12, 15, 17, 5)
    done = ga.archive_new_sessions(src, arch, later)
    assert [d for d, *_ in done] == ["2026-12-15"]
    assert tonight in {r[0] for r in arch.execute("SELECT ts FROM snapshots WHERE symbol='/ES'")}


def test_open_futures_session_is_not_archived():
    src = _conn()
    _row(src, "/ES", _ct(dt.date(2026, 12, 13), 18))
    _row(src, "/ES", _ct(MON, 10))
    _row(src, "SPY", _ct(MON, 9))
    arch = ga.connect_archive(":memory:")
    # 15:30: equity collection stopped, the futures session ends at 16:00
    assert ga.closed_sessions(src, dt.datetime(2026, 12, 14, 15, 30)) == []
    assert ga.closed_sessions(src, dt.datetime(2026, 12, 14, 16, 1)) == ["2026-12-14"]
    assert ga.archive_new_sessions(src, arch, dt.datetime(2026, 12, 14, 15, 30)) == []


def test_date_with_no_futures_rows_yet_waits_for_the_futures_close():
    """15:30: equity collection has stopped and no futures row exists yet, but
    the session's futures rows may still arrive before 16:00: do not archive."""
    src = _conn()
    _row(src, "SPY", _ct(MON, 9))
    assert ga.closed_sessions(src, dt.datetime(2026, 12, 14, 15, 30)) == []
    assert ga.closed_sessions(src, dt.datetime(2026, 12, 14, 16, 1)) == ["2026-12-14"]


def test_dst_week_session_range():
    mon = dt.date(2027, 3, 15)        # DST began Sunday 2027-03-14 at 02:00
    start, end = gh.session_range("/ES", mon)
    utc = dt.timezone.utc
    assert dt.datetime.fromtimestamp(start, utc) == dt.datetime(2027, 3, 14, 22, 0, tzinfo=utc)
    assert dt.datetime.fromtimestamp(end, utc) == dt.datetime(2027, 3, 15, 21, 0, tzinfo=utc)
    # the Friday session before it still ends on standard time (16:00 CST = 22:00 UTC)
    _s, fri_end = gh.session_range("/ES", dt.date(2027, 3, 12))
    assert dt.datetime.fromtimestamp(fri_end, utc) == dt.datetime(2027, 3, 12, 22, 0, tzinfo=utc)


def test_futures_session_dates_reads_the_window_once(monkeypatch):
    """One call reads [windows.futures_collection] once, not once per row."""
    conn = _conn()
    for h in (1, 2, 3, 10, 17, 18, 20):
        _row(conn, "/ES", _ct(MON, h))
    calls = []
    real = gh._mc._futures_cfg
    monkeypatch.setattr(gh._mc, "_futures_cfg",
                        lambda: calls.append(1) or real())
    assert gh.futures_session_dates(conn) == ["2026-12-15", "2026-12-14"]
    assert len(calls) == 1
