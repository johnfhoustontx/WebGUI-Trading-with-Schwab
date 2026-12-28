"""trade_svc's scheduler: one branch, the daily dividend pull (news v2, Task 15)."""
import asyncio
import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from services.trade_svc import scheduler

CT = ZoneInfo("America/Chicago")
C = {"enabled": True, "refresh_at": "06:40", "retry_min": 15}


def ct(text):
    return dt.datetime.fromisoformat(text).replace(tzinfo=CT)


def test_due_only_on_a_trading_day_at_or_after_refresh_at():
    assert scheduler.dividends_due(ct("2026-09-26 06:39"), last_run=None, cfg=C) is False   # Saturday
    assert scheduler.dividends_due(ct("2026-09-26 12:00"), last_run=None, cfg=C) is False   # Saturday
    assert scheduler.dividends_due(ct("2026-09-28 06:39"), last_run=None, cfg=C) is False
    assert scheduler.dividends_due(ct("2026-09-28 06:40"), last_run=None, cfg=C) is True
    assert scheduler.dividends_due(ct("2026-09-28 14:00"), last_run="2026-09-28", cfg=C) is False
    assert scheduler.dividends_due(ct("2026-09-29 06:40"), last_run="2026-09-28", cfg=C) is True


def test_a_holiday_is_not_due():
    assert scheduler.dividends_due(ct("2026-11-26 09:00"), last_run=None, cfg=C) is False  # Thanksgiving


def test_an_aware_utc_now_is_read_in_central_time():
    # 11:40 UTC Monday is 06:40 CT (CDT, UTC-5).
    now = dt.datetime(2026, 9, 28, 11, 40, tzinfo=dt.timezone.utc)
    assert scheduler.dividends_due(now, last_run=None, cfg=C) is True
    assert scheduler.dividends_due(now - dt.timedelta(minutes=1), last_run=None, cfg=C) is False


def test_disabled_never_due():
    for enabled in (False, "true", 1, None):
        cfg = {"enabled": enabled, "refresh_at": "06:40"}
        assert scheduler.dividends_due(ct("2026-09-28 10:00"), last_run=None, cfg=cfg) is False


@pytest.mark.parametrize("bad", ["6:40pm", "25:00", "06:61", "", None, 640, True])
def test_a_bad_refresh_at_falls_back_to_the_default(bad):
    assert scheduler.refresh_at_time({"refresh_at": bad}) == dt.time(6, 40)


def test_refresh_at_is_read_from_the_config():
    assert scheduler.refresh_at_time({"refresh_at": "07:05"}) == dt.time(7, 5)
    cfg = {"enabled": True, "refresh_at": "07:05"}
    assert scheduler.dividends_due(ct("2026-09-28 07:04"), None, cfg) is False
    assert scheduler.dividends_due(ct("2026-09-28 07:05"), None, cfg) is True


def test_dividends_config_delegates_to_the_shared_accessor(monkeypatch):
    """calendar_config() leaves sub-tables out, so the dividends table comes
    from its own accessor."""
    from shared import news_config as nc
    monkeypatch.setattr(nc, "dividends_config",
                        lambda: {"enabled": True, "refresh_at": "07:00"}, raising=False)
    assert scheduler.dividends_config() == {"enabled": True, "refresh_at": "07:00"}


# ── the loop ───────────────────────────────────────────────────────────────

class _Stop(Exception):
    pass


class _Harness:
    """A fake clock: each sleep advances it; the loop stops after ``passes``."""

    def __init__(self, monkeypatch, *, start, passes, refresh, last_run=None):
        self.now = start
        self.passes = passes
        self.ticks = 0
        self.sleeps = []
        self.calls = []
        self.threads = []
        self.last_run = last_run
        self._refresh = refresh
        monkeypatch.setattr(scheduler, "_utcnow", lambda: self.now)
        monkeypatch.setattr(scheduler, "_sleep", self.sleep)
        monkeypatch.setattr(scheduler, "_monotonic",
                            lambda: (self.now - start).total_seconds())
        monkeypatch.setattr(scheduler, "dividends_config", lambda: dict(C))
        monkeypatch.setattr(scheduler, "earnings_config", lambda: {"enabled": False})
        monkeypatch.setattr(scheduler, "board_config", lambda: {"enabled": False})
        monkeypatch.setattr(scheduler, "profile_config", lambda: {"enabled": False})
        monkeypatch.setattr(scheduler, "_profile_publish", lambda bus: None)
        monkeypatch.setattr(scheduler, "_read_last_run", lambda: self.last_run)
        monkeypatch.setattr(scheduler, "_refresh", self.refresh)
        monkeypatch.setattr(scheduler._heartbeat, "tick", self.tick)

    def tick(self):
        self.ticks += 1

    def refresh(self):
        import threading
        self.threads.append(threading.current_thread() is threading.main_thread())
        self.calls.append(self.now)
        return self._refresh(self)

    async def sleep(self, s):
        self.sleeps.append(s)
        if len(self.sleeps) >= self.passes:
            raise _Stop
        self.now = self.now + dt.timedelta(seconds=s)

    def run(self):
        with pytest.raises(_Stop):
            asyncio.run(scheduler.loop(object()))


def _ok(h):
    h.last_run = h.now.astimezone(CT).date().isoformat()
    return 3


def test_loop_runs_refresh_in_an_executor_once_a_day(monkeypatch):
    h = _Harness(monkeypatch, start=ct("2026-09-28 06:38"), passes=10, refresh=_ok)
    h.run()
    assert len(h.calls) == 1 and h.calls[0] >= ct("2026-09-28 06:40")
    assert h.threads == [False]            # not on the event-loop thread
    assert h.ticks == 10                   # one beat per pass
    assert all(s <= scheduler.TICK_S for s in h.sleeps)


def test_loop_does_not_refetch_after_a_restart(monkeypatch):
    h = _Harness(monkeypatch, start=ct("2026-09-28 09:00"), passes=5, refresh=_ok,
                 last_run="2026-09-28")
    h.run()
    assert h.calls == []


def test_loop_survives_a_failure_and_retries_after_the_backoff(monkeypatch):
    def boom(h):
        raise RuntimeError("proxy down")

    retry_s = C["retry_min"] * 60
    passes = int(retry_s / scheduler.TICK_S) + 3
    h = _Harness(monkeypatch, start=ct("2026-09-28 06:40"), passes=passes, refresh=boom)
    h.run()
    assert len(h.calls) == 2                               # it kept going
    assert (h.calls[1] - h.calls[0]).total_seconds() >= retry_s


def test_the_retry_backoff_is_read_from_the_config(monkeypatch):
    def boom(h):
        raise RuntimeError("proxy down")

    passes = int(5 * 60 / scheduler.TICK_S) + 3            # 8 minutes of ticks
    h = _Harness(monkeypatch, start=ct("2026-09-28 06:40"), passes=passes, refresh=boom)
    monkeypatch.setattr(scheduler, "dividends_config", lambda: dict(C, retry_min=5))
    h.run()
    assert len(h.calls) == 2                   # 15 minutes would still be waiting
    assert 300 <= (h.calls[1] - h.calls[0]).total_seconds() < 900


@pytest.mark.parametrize("bad", [0, -3, 1441, True, 15.0, "15", None])
def test_a_bad_retry_min_is_the_shared_default(bad):
    from shared import news_config as nc
    default = nc.DEFAULTS["calendar"]["dividends"]["retry_min"]
    assert scheduler.retry_after_fail_s({"retry_min": bad}) == default * 60
    assert scheduler.retry_after_fail_s(None) == default * 60


def test_the_retry_is_not_a_module_literal():
    assert not hasattr(scheduler, "RETRY_AFTER_FAIL_S")
    assert scheduler.retry_after_fail_s({"retry_min": 7}) == 420


def test_loop_survives_a_config_failure(monkeypatch):
    h = _Harness(monkeypatch, start=ct("2026-09-28 06:40"), passes=3, refresh=_ok)

    def broken():
        raise ValueError("bad toml")
    monkeypatch.setattr(scheduler, "dividends_config", broken)
    h.run()
    assert h.calls == [] and h.ticks == 3


def test_read_last_run_reads_the_store(tmp_path, monkeypatch):
    from shared import dividends as store
    monkeypatch.setattr(store, "DEFAULT_DB_PATH", tmp_path / "d.db")
    assert scheduler._read_last_run() is None
    conn = store.init_db()
    store.set_last_run_day(conn, "2026-09-28")
    store.close_db(conn)
    assert scheduler._read_last_run() == "2026-09-28"


# ── app wiring and the on-demand command ────────────────────────────────────

def test_app_wires_the_scheduler_loop(monkeypatch):
    """Under pytest the ``schedulers`` flag is off, so wire-check by capture."""
    import importlib
    from services import _scaffold
    from services.trade_svc import app as app_module

    seen = {}
    real = _scaffold.make_app

    def spy(domain, **kw):
        seen.update(kw)
        return real(domain, **kw)
    monkeypatch.setattr(_scaffold, "make_app", spy)
    importlib.reload(app_module)
    assert seen["scheduler"] is scheduler.loop


def _cmd(type_, age_s=0):
    from shared.contracts.envelope import Command
    ts = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=age_s)).isoformat()
    return Command(type=type_, args={}, ts=ts)


def _spy(monkeypatch):
    from services.trade_svc import dividends
    calls = []
    monkeypatch.setattr(dividends, "refresh", lambda **kw: calls.append(kw) or 0)
    return calls


def test_dividends_refresh_command_forces_the_pull(monkeypatch):
    from services.trade_svc import handlers
    calls = _spy(monkeypatch)
    monkeypatch.setattr(scheduler, "dividends_config", lambda: dict(C))
    handlers.handle_command(object(), _cmd("dividends_refresh"))
    assert calls == [{"force": True}]


def test_dividends_refresh_command_honours_the_off_switch(monkeypatch):
    from services.trade_svc import handlers
    calls = _spy(monkeypatch)
    monkeypatch.setattr(scheduler, "dividends_config",
                        lambda: {"enabled": False, "refresh_at": "06:40"})
    handlers.handle_command(object(), _cmd("dividends_refresh"))
    assert calls == []


def test_a_replayed_refresh_command_is_dropped_by_age(monkeypatch):
    """Forced, the pull is not idempotent - so an old command (a fresh consumer
    group re-reading the stream) must not run it."""
    from services.trade_svc import handlers
    calls = _spy(monkeypatch)
    monkeypatch.setattr(scheduler, "dividends_config", lambda: dict(C))
    handlers.handle_command(
        object(), _cmd("dividends_refresh", age_s=handlers.DIVIDENDS_REFRESH_MAX_AGE_SEC + 5))
    assert calls == []
    handlers.handle_command(
        object(), _cmd("dividends_refresh", age_s=handlers.DIVIDENDS_REFRESH_MAX_AGE_SEC - 30))
    assert calls == [{"force": True}]


def test_a_command_with_no_ts_is_treated_as_fresh(monkeypatch):
    from shared.contracts.envelope import Command
    from services.trade_svc import handlers
    calls = _spy(monkeypatch)
    monkeypatch.setattr(scheduler, "dividends_config", lambda: dict(C))
    handlers.handle_command(object(), Command(type="dividends_refresh", ts=None))
    assert calls == [{"force": True}]


# ── the in-memory run day, and the parse that trusts the validated config ──

class _CountingHarness(_Harness):
    def __init__(self, monkeypatch, **kw):
        super().__init__(monkeypatch, **kw)
        self.reads = []
        monkeypatch.setattr(scheduler, "_read_last_run", self.read)

    def read(self):
        import threading
        self.reads.append((self.now, threading.current_thread() is threading.main_thread()))
        return self.last_run


def test_after_a_run_the_rest_of_the_day_reads_no_store(monkeypatch):
    """The run day is kept in memory once a pull succeeds, so the ticks after
    it until midnight never open the store."""
    h = _CountingHarness(monkeypatch, start=ct("2026-09-28 06:38"), passes=30, refresh=_ok)
    h.run()
    assert len(h.calls) == 1
    ran = h.calls[0]
    assert [t for t, _ in h.reads if t > ran] == []      # 0 reads after the run
    assert len([t for t, _ in h.reads if t <= ran]) == 1  # the one that decided it


def test_the_store_read_runs_in_the_executor(monkeypatch):
    h = _CountingHarness(monkeypatch, start=ct("2026-09-28 09:00"), passes=3, refresh=_ok,
                         last_run="2026-09-28")
    h.run()
    assert h.reads and all(on_main is False for _, on_main in h.reads)


def test_a_restart_reads_the_store_once_then_remembers_the_day(monkeypatch):
    """Nothing in memory after a restart: the store says today already ran, so
    no pull, and the day is remembered - one read, not one per tick."""
    h = _CountingHarness(monkeypatch, start=ct("2026-09-28 09:00"), passes=10, refresh=_ok,
                         last_run="2026-09-28")
    h.run()
    assert h.calls == [] and len(h.reads) == 1


def test_the_next_trading_day_runs_again(monkeypatch):
    h = _CountingHarness(monkeypatch, start=ct("2026-09-28 23:58"), passes=3, refresh=_ok,
                         last_run="2026-09-28")
    monkeypatch.setattr(scheduler, "TICK_S", 60)
    h.run()
    assert h.calls == []            # before 06:40 on the 29th: nothing due
    h2 = _CountingHarness(monkeypatch, start=ct("2026-09-29 06:39"), passes=4, refresh=_ok,
                          last_run="2026-09-28")
    h2.run()
    assert len(h2.calls) == 1


def test_the_fallback_is_the_shared_default_not_a_second_literal(monkeypatch):
    from shared import news_config as nc
    div = dict(nc.DEFAULTS["calendar"]["dividends"], refresh_at="05:15")
    cal = dict(nc.DEFAULTS["calendar"], dividends=div)
    monkeypatch.setattr(nc, "DEFAULTS", dict(nc.DEFAULTS, calendar=cal))
    assert scheduler.refresh_at_time({"refresh_at": "junk"}) == dt.time(5, 15)
    assert not hasattr(scheduler, "_DEFAULT_REFRESH_AT")


# ── the earnings-calendar pull ───────────────────────────────────────────────

_E = {"enabled": True, "refresh_at": "06:25", "retry_min": 240}


class _Earn:
    def __init__(self, monkeypatch, *, now, stored, ran=None, cfg=_E):
        self.now, self.stored, self.ran, self.calls, self.memo = now, stored, ran, 0, {}
        self.mono = 0.0
        monkeypatch.setattr(scheduler, "_utcnow", lambda: self.now)
        monkeypatch.setattr(scheduler, "_monotonic", lambda: self.mono)
        monkeypatch.setattr(scheduler, "earnings_config", lambda: dict(cfg))
        monkeypatch.setattr(scheduler, "_earnings_ran", lambda: self.ran)
        monkeypatch.setattr(scheduler, "_earnings_refresh", self.pull)

    def pull(self):
        self.calls += 1
        if isinstance(self.stored, Exception):
            raise self.stored
        return self.stored

    def step(self):
        async def go():
            await scheduler.earnings_step(asyncio.get_running_loop(), self.memo)
        asyncio.run(go())


def test_the_earnings_calendar_is_pulled_once_a_trading_day(monkeypatch):
    e = _Earn(monkeypatch, now=ct("2026-11-30 06:24"), stored=1800)
    e.step()
    assert e.calls == 0
    e.now = ct("2026-11-30 06:25")
    e.step(), e.step()
    assert e.calls == 1
    e.now = ct("2026-12-01 06:30")
    e.step()
    assert e.calls == 2
    e.now = ct("2026-12-05 09:00")                          # Saturday
    e.step()
    assert e.calls == 2


def test_a_restart_or_an_analysis_that_already_pulled_today_is_not_repeated(monkeypatch):
    e = _Earn(monkeypatch, now=ct("2026-11-30 09:00"), stored=1800, ran="2026-11-30")
    e.step()
    assert e.calls == 0 and e.memo["ran"] == "2026-11-30"


@pytest.mark.parametrize("bad", [0, RuntimeError("down")])
def test_a_pull_that_stores_nothing_waits_for_the_retry(monkeypatch, bad):
    e = _Earn(monkeypatch, now=ct("2026-11-30 06:30"), stored=bad)
    e.step()
    e.mono = 239 * 60
    e.step()
    assert e.calls == 1
    e.mono, e.stored = 240 * 60, 5
    e.step()
    assert e.calls == 2 and e.memo["ran"] == "2026-11-30"


def test_the_earnings_pull_can_be_switched_off(monkeypatch):
    e = _Earn(monkeypatch, now=ct("2026-11-30 09:00"), stored=5,
              cfg={**_E, "enabled": False})
    e.step()
    assert e.calls == 0


def test_the_day_the_calendar_was_pulled_is_a_central_day(monkeypatch, tmp_path):
    from shared import earnings as store
    path = tmp_path / "e.db"
    real = store.init_db
    monkeypatch.setattr(store, "init_db", lambda *_a: real(path))
    assert scheduler._earnings_ran() is None
    conn = real(path)
    conn.execute("INSERT INTO earnings VALUES ('X','2026-12-20',NULL,NULL,"
                 "'2026-12-01T03:00:00+00:00')")
    conn.commit(), conn.close()
    assert scheduler._earnings_ran() == "2026-11-30"


# ── the daily Rank Board rebuild ─────────────────────────────────────────────
# The board was rebuilt only by the page's Rebuild button, so with nobody
# pressing it it showed October's scores into December, publicly.

_B = {"enabled": True, "rebuild_at": "07:10", "retry_min": 30}


class _Board:
    def __init__(self, monkeypatch, *, now, status="ok", ran=None, cfg=_B):
        self.now, self.status, self.ran, self.cfg = now, status, ran, cfg
        self.calls, self.memo, self.mono, self.bus = 0, {}, 0.0, object()
        monkeypatch.setattr(scheduler, "_utcnow", lambda: self.now)
        monkeypatch.setattr(scheduler, "_monotonic", lambda: self.mono)
        monkeypatch.setattr(scheduler, "board_config", lambda: dict(self.cfg))
        monkeypatch.setattr(scheduler, "_board_ran", self.board_ran)
        monkeypatch.setattr(scheduler, "_rebuild_board", self.rebuild)

    def board_ran(self, bus):
        assert bus is self.bus
        return self.ran

    def rebuild(self, bus):
        assert bus is self.bus
        self.calls += 1
        if isinstance(self.status, Exception):
            raise self.status
        return {"status": self.status}

    def step(self):
        async def go():
            await scheduler.board_step(asyncio.get_running_loop(), self.bus, self.memo)
        asyncio.run(go())


def test_the_board_is_rebuilt_once_a_trading_day_at_rebuild_at(monkeypatch):
    b = _Board(monkeypatch, now=ct("2026-12-07 07:09"))
    b.step()
    assert b.calls == 0
    b.now = ct("2026-12-07 07:10")
    b.step(), b.step()
    assert b.calls == 1 and b.memo["ran"] == "2026-12-07"
    b.now = ct("2026-12-08 07:30")
    b.step()
    assert b.calls == 2
    b.now = ct("2026-12-12 09:00")                          # Saturday
    b.step()
    assert b.calls == 2


def test_a_board_already_built_today_is_not_rebuilt(monkeypatch):
    """A restart, or the operator's own Rebuild earlier that morning."""
    b = _Board(monkeypatch, now=ct("2026-12-07 09:00"), ran="2026-12-07")
    b.step()
    assert b.calls == 0 and b.memo["ran"] == "2026-12-07"


@pytest.mark.parametrize("bad", ["no_snapshot", "legacy_snapshot", RuntimeError("down")])
def test_a_board_that_is_not_ok_waits_for_the_retry(monkeypatch, bad):
    b = _Board(monkeypatch, now=ct("2026-12-07 07:10"), status=bad)
    b.step()
    b.mono = 29 * 60
    b.step()
    assert b.calls == 1 and "ran" not in b.memo
    b.mono, b.status = 30 * 60, "ok"
    b.step()
    assert b.calls == 2 and b.memo["ran"] == "2026-12-07"


def test_the_rebuild_can_be_switched_off(monkeypatch):
    b = _Board(monkeypatch, now=ct("2026-12-07 09:00"), cfg={**_B, "enabled": False})
    b.step()
    assert b.calls == 0


def test_the_loop_runs_the_board_step(monkeypatch):
    seen = []

    async def step(ev, bus, memo):
        seen.append(bus)

    h = _Harness(monkeypatch, start=ct("2026-12-07 05:00"), passes=2, refresh=_ok)
    monkeypatch.setattr(scheduler, "board_step", step)
    h.run()
    assert len(seen) == 2


def test_the_loop_runs_the_symbol_snapshot_step(monkeypatch):
    seen = []

    async def step(ev, bus, memo):
        seen.append(bus)

    h = _Harness(monkeypatch, start=ct("2026-12-07 05:00"), passes=2, refresh=_ok)
    monkeypatch.setattr(scheduler, "profile_step", step)
    h.run()
    assert len(seen) == 2


# ── its config: [board] in config/swing_model.toml ──

def _board_cfg(monkeypatch, table):
    monkeypatch.setattr(scheduler, "_load_board", lambda: {"board": table})
    return scheduler.board_config()


def test_board_config_reads_the_file(monkeypatch):
    assert _board_cfg(monkeypatch, {"enabled": True, "rebuild_at": "7:25",
                                    "retry_min": 45}) == {
        "enabled": True, "rebuild_at": "07:25", "retry_min": 45}


@pytest.mark.parametrize("raw", ["yes", 1, None])
def test_an_enabled_that_is_not_a_bool_is_off(monkeypatch, raw):
    assert _board_cfg(monkeypatch, {**_B, "enabled": raw})["enabled"] is False


@pytest.mark.parametrize("key,bad", [("rebuild_at", "25:00"), ("rebuild_at", 710),
                                     ("retry_min", 0), ("retry_min", 2000),
                                     ("retry_min", True)])
def test_a_bad_value_is_the_shipped_default(monkeypatch, key, bad):
    got = _board_cfg(monkeypatch, {**_B, key: bad})
    assert got[key] == scheduler.BOARD_DEFAULTS["board"][key]


def test_the_shipped_file_matches_the_defaults():
    """The tracked file states what the code ships, so Settings shows it."""
    import tomllib
    from repo_paths import SWING_MODEL_TOML
    with open(SWING_MODEL_TOML, "rb") as f:
        assert tomllib.load(f)["board"] == scheduler.BOARD_DEFAULTS["board"]


# ── what a rebuild does ──

def test_board_ran_is_todays_as_of_only_for_an_ok_board(monkeypatch):
    from shared.bus import Bus
    from services.trade_svc import handlers as H
    bus = Bus(fake=True)
    assert scheduler._board_ran(bus) is None
    bus.cache_set(H.CACHE_RANK_BOARD, {"status": "ok", "as_of": "2026-12-07"})
    assert scheduler._board_ran(bus) == "2026-12-07"
    bus.cache_set(H.CACHE_RANK_BOARD, {"status": "no_snapshot", "as_of": "2026-12-08"})
    assert scheduler._board_ran(bus) is None


@pytest.mark.parametrize("status,ticks", [("ok", 1), ("no_snapshot", 0)])
def test_a_rebuild_ticks_the_model_book_only_after_an_ok_board(monkeypatch, status, ticks):
    """As the page's Rebuild does: the book follows the board."""
    from services.trade_svc import handlers as H
    booked = []
    monkeypatch.setattr(H, "rank_board", lambda bus, args=None: {"status": status})
    monkeypatch.setattr(H, "model_book", lambda bus, args=None: booked.append(bus))
    bus = object()
    assert scheduler._rebuild_board(bus) == {"status": status}
    assert booked == [bus] * ticks
