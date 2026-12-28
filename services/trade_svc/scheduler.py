"""trade_svc's scheduler: the daily watchlist dividend pull, the daily
earnings-calendar pull (:func:`earnings_step`) and the daily Rank Board rebuild
(:func:`board_step`).

trade_svc was on-demand only until news v2 (design, "trade_svc gains a
scheduler"). The pull (``services/trade_svc/dividends.refresh``) runs once a
TRADING day (``shared.market_calendar``) at or after ``[calendar.dividends]
refresh_at`` in ``config/news.toml`` — 06:40 CT as shipped, outside the session
and off the quarter hours the options autoscan's chain bursts own.

The loop wakes every ``TICK_S`` seconds, beats the heartbeat, re-reads the
config (``news_config.load`` is mtime-cached, so a stat) and runs the pull when
:func:`dividends_due` says so. "Already ran today" is kept IN MEMORY once a
pull succeeds (or the store says the day already ran), so the ticks after the
run until midnight never open the store; with nothing in memory - a restart -
it is read from the STORE (``shared.dividends.last_run_day``), in the executor,
so a restart does not refetch. ``refresh`` checks the same day again itself,
under a lock that keeps a command pull from overlapping this one. The pull is
blocking I/O (~80 proxy calls), so it runs in the default executor. A failure
is logged and retried after ``[calendar.dividends] retry_min`` minutes
(:func:`retry_after_fail_s`), never every tick.

``make_app``'s ``schedulers`` flag gates the whole loop, so dev stays quiet.
"""
import asyncio
import datetime as dt
import logging
import threading
import time
from zoneinfo import ZoneInfo

from repo_paths import SWING_MODEL_TOML
from services import _degrade, _heartbeat
from shared import market_calendar as mc
from shared.config_toml import toml_loader

_log = logging.getLogger("trade_svc.scheduler")
_CT = ZoneInfo("America/Chicago")

TICK_S = 60               # how often the loop wakes (heartbeat, config re-read)

# Seams for tests (a fake clock and sleep; never patch asyncio.sleep globally).
_sleep = asyncio.sleep
_monotonic = time.monotonic
_warned = set()


def _utcnow():
    return dt.datetime.now(dt.timezone.utc)


def _warn_once(key, msg, *args):
    if key not in _warned:
        _warned.add(key)
        _log.warning(msg, *args)


def dividends_config() -> dict:
    """The validated ``[calendar.dividends]`` table (``enabled``, ``refresh_at``,
    ``lookback_days``, ...) from ``shared.news_config.dividends_config``.

    ⚠ Not ``calendar_config()["dividends"]``: that accessor returns the
    ``[calendar]`` SCALARS only, so the key is absent. A seam for tests."""
    from shared import news_config as nc
    return nc.dividends_config()


def _default_refresh_at() -> str:
    from shared import news_config as nc
    return nc.DEFAULTS["calendar"]["dividends"]["refresh_at"]


def retry_after_fail_s(cfg) -> int:
    """Seconds before a failed pull is retried: ``cfg["retry_min"]`` x 60.

    ``shared.news_config.dividends_config`` already validated it (an int in
    1..1440); anything else here is the shipped default from
    ``shared.news_config.DEFAULTS``, not a second literal."""
    from shared import news_config as nc
    raw = cfg.get("retry_min") if isinstance(cfg, dict) else None
    if isinstance(raw, bool) or not isinstance(raw, int) or not 1 <= raw <= 1440:
        raw = nc.DEFAULTS["calendar"]["dividends"]["retry_min"]
    return raw * 60


def _parse_hhmm(raw) -> dt.time:
    return dt.datetime.strptime(raw, "%H:%M").time()


def refresh_at_time(cfg) -> dt.time:
    """``cfg["refresh_at"]`` as a CT wall-clock time.

    The value comes from :func:`shared.news_config.dividends_config`, which
    already validated it as ``"HH:MM"`` (zero-padded), so it is parsed as is.
    Anything else is the shipped default from ``shared.news_config.DEFAULTS``
    (not a second literal here), with one WARNING per distinct bad value."""
    raw = cfg.get("refresh_at") if isinstance(cfg, dict) else None
    try:
        return _parse_hhmm(raw)
    except (TypeError, ValueError):
        default = _default_refresh_at()
        _warn_once(("refresh_at", repr(raw)),
                   "news.toml: [calendar.dividends] refresh_at = %r is not HH:MM - "
                   "using %s", raw, default)
        return _parse_hhmm(default)


def _local(now):
    return now.replace(tzinfo=_CT) if now.tzinfo is None else now.astimezone(_CT)


def dividends_due(now, last_run, cfg) -> bool:
    """True when the pull should run at ``now`` (naive is CT): enabled, a
    trading day, at or after ``refresh_at``, and not yet run today."""
    # ``is not True``: an ``enabled`` that is not a real bool fails closed here
    # too, whatever the accessor did with it.
    if not isinstance(cfg, dict) or cfg.get("enabled") is not True:
        return False
    local = _local(now)
    if not mc.is_trading_day(local.date()):
        return False
    if local.time() < refresh_at_time(cfg):
        return False
    return last_run != local.date().isoformat()


def _read_last_run():
    """The store's ``last_run_day`` (None when the store has never run)."""
    from shared import dividends as store
    conn = store.init_db()
    try:
        return store.last_run_day(conn)
    finally:
        store.close_db(conn)


def _refresh():
    from services.trade_svc import dividends
    return dividends.refresh()


# ── the daily earnings-calendar pull ─────────────────────────────────────────
# One vendor request a day. Until 2026-11-29 the calendar was pulled only by a
# Trade analysis, so with none run it went stale (a month, on prod) while every
# earnings gate that reads it went on answering "none scheduled".

def earnings_config() -> dict:
    from shared import news_config as nc
    return nc.earnings_config()


def _earnings_ran():
    """The CT day the calendar was last pulled, or None."""
    from shared import earnings as store
    conn = store.init_db()
    try:
        at = store.last_recorded(conn)
    finally:
        store.close_db(conn)
    return _local(dt.datetime.fromisoformat(at)).date().isoformat() if at else None


def _earnings_refresh() -> int:
    from services.trade_svc import earnings_calendar as ec
    conn = ec.init_db()
    try:
        return ec.refresh(conn)
    finally:
        ec.close_db(conn)


async def earnings_step(ev, memo) -> None:
    """One pass of the earnings pull. ``memo`` is the loop's own dict (``ran``
    the CT day done, ``failed_at``). Never raises: a pull that stores nothing
    is retried after ``retry_min``."""
    try:
        cfg = earnings_config()
        now = _utcnow()
        if not dividends_due(now, memo.get("ran"), cfg):
            return
        failed_at = memo.get("failed_at")
        if failed_at is not None and _monotonic() - failed_at < cfg["retry_min"] * 60:
            return
        today = _local(now).date().isoformat()
        if await ev.run_in_executor(None, _earnings_ran) == today:
            memo["ran"] = today
            return
        n = await ev.run_in_executor(None, _earnings_refresh)
        if n:
            memo.update(ran=today, failed_at=None)
            _log.info("earnings calendar: %s reports stored", n)
        else:
            memo["failed_at"] = _monotonic()
            _log.warning("earnings calendar: nothing stored - retrying in %s min",
                         cfg["retry_min"])
    except asyncio.CancelledError:
        raise
    except Exception:  # never let a bad pull kill the scheduler
        memo["failed_at"] = _monotonic()
        _log.exception("earnings calendar pull failed")


# ── the daily Rank Board rebuild ─────────────────────────────────────────────
# Until 2026-12-04 the board was rebuilt only by the page's Rebuild button, so
# with nobody pressing it the board (public at /rank-board since that day)
# showed October's scores in December. Before the open, not after the close:
# the snapshot's daily bars come from /pricehistory with no endDate, which ends
# at the PREVIOUS business day's close, so a pre-open build is the one that
# carries the close just made (CLAUDE.md, "Schwab price history").

BOARD_DEFAULTS = {"board": {"enabled": True, "rebuild_at": "07:10",
                            "retry_min": 30}}
_load_board, reset_board_config = toml_loader(
    SWING_MODEL_TOML, BOARD_DEFAULTS, label="swing_model.toml")


def board_config() -> dict:
    """``[board]`` of ``config/swing_model.toml``, validated: ``enabled`` not a
    real bool is off (fail closed); ``rebuild_at`` not ``"HH:MM"`` and
    ``retry_min`` not an int in 1..1440 are the shipped defaults, one WARNING
    per distinct bad value. Read every tick (mtime-cached): no restart."""
    default = BOARD_DEFAULTS["board"]
    raw = (_load_board() or {}).get("board")
    raw = raw if isinstance(raw, dict) else {}
    out = {"enabled": raw.get("enabled", default["enabled"]) is True}
    at = raw.get("rebuild_at", default["rebuild_at"])
    try:
        out["rebuild_at"] = _parse_hhmm(at).strftime("%H:%M")
    except (TypeError, ValueError):
        _warn_once(("board.rebuild_at", repr(at)),
                   "swing_model.toml: [board] rebuild_at = %r is not HH:MM - "
                   "using %s", at, default["rebuild_at"])
        out["rebuild_at"] = default["rebuild_at"]
    mins = raw.get("retry_min", default["retry_min"])
    if isinstance(mins, bool) or not isinstance(mins, int) or not 1 <= mins <= 1440:
        _warn_once(("board.retry_min", repr(mins)),
                   "swing_model.toml: [board] retry_min = %r is not 1-1440 - "
                   "using %s", mins, default["retry_min"])
        mins = default["retry_min"]
    out["retry_min"] = mins
    return out


def _board_ran(bus):
    """The CT day of the published board when it is a real one (``ok``), else
    None. A rebuild by the page's button counts, so a morning Rebuild is not
    repeated."""
    from services.trade_svc import handlers
    env = bus.cache_get(handlers.CACHE_RANK_BOARD)
    board = env.payload if env is not None else None
    if isinstance(board, dict) and board.get("status") == "ok":
        return board.get("as_of")
    return None


def _rebuild_board(bus):
    """What the page's Rebuild sends, in order: the board, then the model book
    (which follows the board), the book only after a real board."""
    from services.trade_svc import handlers
    board = handlers.rank_board(bus)
    if (board or {}).get("status") == "ok":
        handlers.model_book(bus)
    return board


async def board_step(ev, bus, memo) -> None:
    """One pass of the rebuild. ``memo`` is the loop's own dict (``ran`` the CT
    day done, ``failed_at``). Never raises: a board that is not ``ok`` (no
    snapshot, a failed build) is retried after ``retry_min``."""
    try:
        cfg = board_config()
        now = _utcnow()
        if not dividends_due(now, memo.get("ran"),
                             {"enabled": cfg["enabled"],
                              "refresh_at": cfg["rebuild_at"]}):
            return
        failed_at = memo.get("failed_at")
        if failed_at is not None and _monotonic() - failed_at < cfg["retry_min"] * 60:
            return
        today = _local(now).date().isoformat()
        if await ev.run_in_executor(None, _board_ran, bus) == today:
            memo["ran"] = today
            return
        board = await ev.run_in_executor(None, _rebuild_board, bus)
        status = (board or {}).get("status")
        if status == "ok":
            memo.update(ran=today, failed_at=None)
            _log.info("rank board: rebuilt, %s names", (board or {}).get("n"))
        else:
            memo["failed_at"] = _monotonic()
            _log.warning("rank board: status %r - retrying in %s min",
                         status, cfg["retry_min"])
    except asyncio.CancelledError:
        raise
    except Exception:  # never let a bad rebuild kill the scheduler
        memo["failed_at"] = _monotonic()
        _log.exception("rank board rebuild failed")


# ── the daily Symbol Snapshot refresh ────────────────────────────────────────
# The slow figures a symbol's board shows (company profile, filed financials,
# price performance) are pulled once per trading day into
# ``symbol_profile_store`` and published to Redis, so a board opens with no
# Schwab call. The first pass after a start publishes the store as it stands:
# a restart or a restore leaves Redis empty and the store full.

def profile_config() -> dict:
    """``[refresh]`` of ``config/symbol_snapshot.toml``, validated by its loader."""
    from shared import symbol_snapshot_config
    return symbol_snapshot_config.config()["refresh"]


def _profile_ran():
    """The CT day the stored figures were last pulled, or None."""
    from services.trade_svc import symbol_profile_store as store
    conn = store.init_db()
    try:
        return store.last_run_day(conn)
    finally:
        store.close_db(conn)


def _profile_publish(bus) -> int:
    """Put the store on the bus; how many symbols were held (0: no matrix yet)."""
    from services.trade_svc import symbol_profile, symbol_profile_store as store
    conn = store.init_db()
    try:
        symbols = symbol_profile.held_symbols(bus)
        symbol_profile.publish(bus, conn, symbols)
        return len(symbols)
    finally:
        store.close_db(conn)


def _profile_refresh(bus) -> int:
    from services.trade_svc import symbol_profile, symbol_profile_store as store
    conn = store.init_db()
    try:
        symbols = symbol_profile.held_symbols(bus)
        n = symbol_profile.refresh(
            conn, symbols, today=_local(_utcnow()).date().isoformat())
        symbol_profile.publish(bus, conn, symbols)
        return n
    finally:
        store.close_db(conn)


async def profile_step(ev, bus, memo) -> None:
    """One pass of the Symbol Snapshot refresh. ``memo`` is the loop's own dict
    (``published`` once the store was put on the bus, ``ran`` the CT day done,
    ``failed_at``). Never raises: a pull that stored nothing is retried after
    ``retry_min``."""
    try:
        if not memo.get("published"):
            # Done only once the held set is known: with every service
            # starting together the options matrix may not be there yet, and
            # an empty publish must not stand until tomorrow's refresh.
            memo["published"] = bool(
                await ev.run_in_executor(None, _profile_publish, bus))
        cfg = profile_config()
        now = _utcnow()
        if not dividends_due(now, memo.get("ran"),
                             {"enabled": cfg["enabled"], "refresh_at": cfg["at"]}):
            return
        failed_at = memo.get("failed_at")
        if failed_at is not None and _monotonic() - failed_at < cfg["retry_min"] * 60:
            return
        today = _local(now).date().isoformat()
        if await ev.run_in_executor(None, _profile_ran) == today:
            memo["ran"] = today
            return
        n = await ev.run_in_executor(None, _profile_refresh, bus)
        if n:
            memo.update(ran=today, failed_at=None)
            _log.info("symbol snapshot: %s symbols' figures stored", n)
        else:
            memo["failed_at"] = _monotonic()
            _log.warning("symbol snapshot: nothing stored - retrying in %s min",
                         cfg["retry_min"])
    except asyncio.CancelledError:
        raise
    except Exception:  # never let a bad pull kill the scheduler
        memo["failed_at"] = _monotonic()
        _log.exception("symbol snapshot refresh failed")


# ── the nightly case and the logos (background threads) ─────────────────────
# One Claude call per held symbol takes the better part of an hour, and a first
# logo lookup several minutes. Neither may hold the loop, so each runs on a
# thread of its own and the step only starts it and reads how it ended.

def case_config() -> dict:
    """``[case]`` of ``config/symbol_snapshot.toml``."""
    from shared import symbol_snapshot_config
    return symbol_snapshot_config.config()["case"]


def logos_config() -> dict:
    from shared import symbol_snapshot_config
    return symbol_snapshot_config.config()["logos"]


def _start(target):
    thread = threading.Thread(target=target, daemon=True,
                              name="symbol-snapshot-background")
    thread.start()
    return thread


def _case_ran():
    """The CT day the case pass last completed, or None."""
    from services.trade_svc import symbol_profile_store as store
    conn = store.init_db()
    try:
        return store.last_case_day(conn)
    finally:
        store.close_db(conn)


def _case_job(bus):
    """Tonight's cases. The CT day the pass completed, or ``None`` when it was
    left open (no held set yet, or Claude could not be reached). The day is
    the one the pass STARTED on: a pass that ends after midnight must not mark
    the new day as run."""
    from services.trade_svc import (symbol_case, symbol_profile,
                                    symbol_profile_store as store)
    conn = store.init_db()
    try:
        today = _local(_utcnow()).date().isoformat()
        n = symbol_case.run(bus, conn, symbol_profile.held_symbols(bus),
                            today=today)
        _log.info("symbol snapshot: %s cases stored", n)
        return today if store.last_case_day(conn) == today else None
    finally:
        store.close_db(conn)


def _logos_job(bus) -> int:
    """Put the logos on the bus; how many symbols were held (0: no matrix)."""
    from services.trade_svc import (symbol_logos, symbol_profile,
                                    symbol_profile_store as store)
    conn = store.init_db()
    try:
        symbols = symbol_profile.held_symbols(bus)
        if symbols:
            _log.info("symbol snapshot: %s logos on the bus",
                      symbol_logos.refresh(bus, conn, symbols))
        return len(symbols)
    finally:
        store.close_db(conn)


def _background(memo, job, bus) -> None:
    """Run ``job`` on its own thread; its result (or ``None`` after a raise)
    is left in ``memo["result"]`` for the step's next pass."""
    def target():
        try:
            memo["result"] = job(bus)
        except Exception:  # a thread's own failure must never go unseen
            _degrade.degraded("trade.symbol_snapshot_background")
            memo["result"] = None
    memo.pop("result", None)
    memo["thread"] = _start(target)


def _settled(memo):
    """``(finished, result)`` of the last started thread, taken once."""
    thread = memo.get("thread")
    if thread is None or thread.is_alive():
        return False, None
    memo["thread"] = None
    return True, memo.pop("result", None)


def _case_settle(memo) -> None:
    finished, day = _settled(memo)
    if finished and day:
        memo.update(ran=day, failed_at=None)
    elif finished:
        memo["failed_at"] = _monotonic()


def _logos_settle(memo, today) -> None:
    finished, held = _settled(memo)
    if finished and held:
        memo.update(day=today, failed_at=None)
    elif finished:
        memo["failed_at"] = _monotonic()


async def case_step(ev, bus, memo) -> None:
    """Start tonight's case pass when it is due: a trading day, at or after
    ``[case] at``, not yet completed today, and not already running. A pass
    that left the day open (Claude could not be reached) is tried again after
    ``[refresh] retry_min``. Never raises."""
    try:
        thread = memo.get("thread")
        if thread is not None and thread.is_alive():
            return
        cfg = case_config()
        now = _utcnow()
        today = _local(now).date().isoformat()
        _case_settle(memo)
        if not dividends_due(now, memo.get("ran"),
                             {"enabled": cfg["enabled"], "refresh_at": cfg["at"]}):
            return
        failed_at = memo.get("failed_at")
        if (failed_at is not None
                and _monotonic() - failed_at < profile_config()["retry_min"] * 60):
            return
        if await ev.run_in_executor(None, _case_ran) == today:
            memo["ran"] = today
            return
        _background(memo, _case_job, bus)
        _case_settle(memo)                    # a job that already ended
    except asyncio.CancelledError:
        raise
    except Exception:  # never let the case kill the scheduler
        memo["failed_at"] = _monotonic()
        _log.exception("symbol snapshot case step failed")


async def logos_step(ev, bus, memo) -> None:
    """Put the logos on the bus once after a start and once each day after
    that (a restart or a restore leaves Redis empty). Never raises."""
    try:
        thread = memo.get("thread")
        if thread is not None and thread.is_alive():
            return
        today = _local(_utcnow()).date().isoformat()
        _logos_settle(memo, today)
        if memo.get("day") == today:
            return
        failed_at = memo.get("failed_at")
        if (failed_at is not None
                and _monotonic() - failed_at < profile_config()["retry_min"] * 60):
            return
        # Run even when switched off: the refresh then publishes an empty
        # list, which is what takes yesterday's logos off the page.
        _background(memo, _logos_job, bus)
        _logos_settle(memo, today)
    except asyncio.CancelledError:
        raise
    except Exception:  # never let a logo kill the scheduler
        _log.exception("symbol snapshot logos step failed")


async def loop(bus) -> None:
    ev = asyncio.get_running_loop()
    failed_at = None
    check_failing = False
    ran_day = None   # the CT day a pull last succeeded (or the store said ran)
    retry_s = retry_after_fail_s(None)
    earnings_memo = {}
    board_memo = {}
    profile_memo = {}
    case_memo = {}
    logos_memo = {}
    while True:
        _heartbeat.tick()
        await earnings_step(ev, earnings_memo)
        await board_step(ev, bus, board_memo)
        await profile_step(ev, bus, profile_memo)
        await logos_step(ev, bus, logos_memo)
        await case_step(ev, bus, case_memo)
        try:
            cfg = dividends_config()
            retry_s = retry_after_fail_s(cfg)
            now = _utcnow()
            today = _local(now).date().isoformat()
            # The store is opened only once the clock says a run could be due
            # AND memory does not already say today ran - off the event loop.
            due = dividends_due(now, ran_day, cfg)
            if due:
                last = await ev.run_in_executor(None, _read_last_run)
                if last == today:
                    ran_day = today
                due = dividends_due(now, last, cfg)
            check_failing = False
        except asyncio.CancelledError:
            raise
        except Exception:  # a config or store bug must never escape the loop
            if not check_failing:   # once per failure run, not every tick
                _log.exception("dividend schedule check failed")
            check_failing = True
            due = False
        if due and (failed_at is None or _monotonic() - failed_at >= retry_s):
            try:
                n = await ev.run_in_executor(None, _refresh)
                _log.info("dividend pull: %s symbols fetched", n)
                failed_at = None
                ran_day = today
            except asyncio.CancelledError:
                raise
            except Exception:  # never let one bad pull kill the scheduler
                _log.exception("dividend pull failed - retrying in %s s",
                               retry_s)
                failed_at = _monotonic()
        await _sleep(TICK_S)
