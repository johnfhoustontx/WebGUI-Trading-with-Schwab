"""Single source of truth for the market calendar and session windows.

**Holidays are consolidated here (Phase A, done).** The nine duplicated holiday
sets across the five Tier-2 services, the webgui and ``options-scanner``
(``scanner.py`` and ``scanner_engine.py``) now read from this module, and every
one of them calls ``is_holiday``/``is_trading_day`` rather than testing
membership against a bounded set.

**The session vocabulary now ships here too (Phase B, tasks B1-B2).** That is:
the ``Session`` enum (``CLOSED``/``GTH``/``REGULAR``/``CURB`` -- Cboe's own
naming, NOT "premarket"), the mtime-cached ``config/sessions.toml`` loader
(mirroring ``services/options_svc/flow_alerts.load_thresholds``), the
extended-hours activation gate, ``session_at`` and its predicates, and the
named operating windows (``in_window``, ``window_bounds``,
``in_collection_window``, ``session_flip_time``).

**No consumer has been migrated yet.** The fourteen hardcoded window constants
still live in their own modules and are still what the running services use;
repointing them at the helpers below is a separate, still-pending Phase B task.
Until then this half of the module has no live callers -- it is the target, not
yet the source of truth in production.

Every extended-hours branch is INERT before ``activation_date()``
(2026-08-17): ``session_at`` reports ``CLOSED`` for both ETH windows and
``in_collection_window`` ignores ``eth_eligible``, so behavior is
byte-identical to the pre-ETH app.

Everything here is a PURE function of its arguments -- no network, no
database, no clock.

``shared/`` is a namespace package (no ``__init__.py``), so
``from shared.market_calendar import ...`` resolves once the repo root is on
``sys.path`` -- which the services and webgui already arrange. The one caller
needing a bootstrap is ``options-scanner/scanner.py`` (legacy standalone CLI);
use the three-line pattern from ``services/options_svc/commission.py``.

The holiday set is **derived algorithmically** (see ``nyse_holidays``), so
there is no yearly maintenance edit. This module absorbed the former
``sentiment-dashboard/market_calendar.py``, whose derivation it carries over
verbatim; see the note on ``prev_trading_day`` for the one semantic
difference between the two.
"""
import logging
from datetime import date, datetime, time, timedelta
from enum import Enum
from functools import lru_cache
from zoneinfo import ZoneInfo

from repo_paths import SESSIONS_TOML
from shared import config_toml as _config_toml

log = logging.getLogger(__name__)

_MAX_SPAN_DAYS = 10  # longest plausible market closure; bounds the search loops


def _easter(year: int) -> date:
    """Anonymous Gregorian algorithm -- Easter Sunday for ``year``."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    L = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * L) // 451
    month = (h + L - 7 * m + 114) // 31
    day = ((h + L - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """``n``th occurrence of ``weekday`` (Mon=0..Sun=6) in (year, month)."""
    d = date(year, month, 1)
    offset = (weekday - d.weekday()) % 7
    return d + timedelta(days=offset + (n - 1) * 7)


def third_friday(year: int, month: int) -> date:
    """The third Friday of (year, month): monthly option expiration, and the
    final settlement of a quarterly index future (``shared/futures.py``).

    A WEEKDAY rule only. It does not ask whether that Friday is a session;
    when it is a closure (June 2026: Juneteenth) the caller moves to
    ``prev_trading_day``.
    """
    return _nth_weekday(year, month, 4, 3)


def _last_weekday(year: int, month: int, weekday: int) -> date:
    """Last occurrence of ``weekday`` in (year, month)."""
    if month == 12:
        next_first = date(year + 1, 1, 1)
    else:
        next_first = date(year, month + 1, 1)
    d = next_first - timedelta(days=1)
    while d.weekday() != weekday:
        d -= timedelta(days=1)
    return d


def _observed(d: date) -> date:
    """NYSE observance rule: Sat -> prior Fri; Sun -> following Mon."""
    if d.weekday() == 5:    # Saturday
        return d - timedelta(days=1)
    if d.weekday() == 6:    # Sunday
        return d + timedelta(days=1)
    return d


@lru_cache(maxsize=64)
def nyse_holidays(year: int) -> frozenset:
    """Full-day NYSE closures for ``year``, derived from today's NYSE rules.

    Memoized -- ``is_trading_day`` runs on scheduler ticks and must stay cheap.

    **Validity: 2022 onward.** The rule set encoded here is the *current* one,
    so historical years are wrong: Juneteenth only became an NYSE holiday in
    2022 (guarded below), and earlier rule changes are not modelled at all.

    **Ad-hoc closures are NOT derivable and are NOT included** -- national days
    of mourning (e.g. Presidents Ford/Bush/Carter), 9/11, and weather closures
    such as Hurricane Sandy. If one of those matters, it must be handled by the
    caller.

    Note the year-boundary spill: when 1 Jan falls on a Saturday, the observed
    holiday is 31 Dec of the *previous* year, so ``nyse_holidays(y)`` can
    contain a date in ``y - 1``. See ``is_holiday`` for how that is handled.
    """
    holidays = {
        _observed(date(year, 1, 1)),                  # New Year's Day
        _nth_weekday(year, 1, 0, 3),                  # MLK Day (3rd Mon Jan)
        _nth_weekday(year, 2, 0, 3),                  # Presidents Day
        _easter(year) - timedelta(days=2),            # Good Friday
        _last_weekday(year, 5, 0),                    # Memorial Day
        _observed(date(year, 6, 19)),                 # Juneteenth (from 2022)
        _observed(date(year, 7, 4)),                  # Independence Day
        _nth_weekday(year, 9, 0, 1),                  # Labor Day
        _nth_weekday(year, 11, 3, 4),                 # Thanksgiving
        _observed(date(year, 12, 25)),                # Christmas
    }
    # Juneteenth didn't become a federal holiday until 2021 (NYSE 2022).
    if year < 2022:
        holidays.discard(_observed(date(year, 6, 19)))
    return frozenset(holidays)


# NOTE: there is deliberately no ``HOLIDAYS`` constant here any more. It was the
# 2026-2027 union, bound as a local ``_HOLIDAYS`` alias during the migration so
# each site's ``d in _HOLIDAYS`` membership test kept working unchanged. But that
# left the module answering two different ways -- ``is_holiday()`` was
# year-general while the set stopped at 2027, so from 2028 a caller's answer
# depended on which one it happened to touch. Every consumer now calls
# ``is_holiday`` / ``is_trading_day``. If you need a set (e.g. to hand to code
# that wants a container), build it explicitly for the years you actually cover.


def is_holiday(d) -> bool:
    """True if ``d`` (a ``date``) is an NYSE full-closure holiday.

    Derived per-year, so any year works -- there is no set to update.

    **Both ``nyse_holidays(d.year)`` and ``nyse_holidays(d.year + 1)`` are
    consulted**, which is what catches the year-boundary spill: when 1 Jan falls
    on a Saturday the NYSE observes New Year's Day on the PRIOR 31 December, so
    that closure lives in the *next* year's set (next occurrence 2027-12-31, for
    New Year's 2028). Checking only the date's own year read those days as
    trading days. No holiday spills the other way -- Christmas observed is the
    latest in-year closure and never lands in January -- so the two lookups are
    sufficient.
    """
    return d in nyse_holidays(d.year) or d in nyse_holidays(d.year + 1)


def is_trading_day(d) -> bool:
    """True if ``d`` is a weekday that is not an NYSE full-closure holiday."""
    return d.weekday() < 5 and not is_holiday(d)


def prev_trading_day(d):
    """Most recent trading day STRICTLY before ``d``.

    **Exclusive.** ``sentiment-dashboard/market_calendar.py`` (absorbed into
    this module) exported a same-named *inclusive* variant -- "largest trading
    day <= d", returning ``d`` itself when ``d`` was a trading day. The
    exclusive form was kept because ``services/options_svc/scheduler.py``'s
    ``_prev_trading_day`` is exclusive and is the load-bearing caller.

    The difference is invisible at a call site -- both return a date and
    neither raises -- so do not "simplify" one into the other.
    """
    for _ in range(_MAX_SPAN_DAYS):
        d = d - timedelta(days=1)
        if is_trading_day(d):
            return d
    raise ValueError(f"no trading day within {_MAX_SPAN_DAYS} days before {d}")


def next_trading_day(d):
    """Next trading day STRICTLY after ``d``.

    **Exclusive** -- see the note on ``prev_trading_day``. The absorbed
    ``sentiment-dashboard`` module's variant was inclusive ("smallest trading
    day >= d"), and the difference is invisible at a call site.
    """
    for _ in range(_MAX_SPAN_DAYS):
        d = d + timedelta(days=1)
        if is_trading_day(d):
            return d
    raise ValueError(f"no trading day within {_MAX_SPAN_DAYS} days after {d}")


def add_trading_days(d, n):
    """The ``n``-th trading day after ``d`` (weekends AND NYSE holidays
    skipped); ``d`` itself when ``n`` is 0 or less. ``d`` need not be a
    trading day. A model that predicts "20 sessions" ends on the 20th
    session, not on the 20th weekday."""
    for _ in range(max(0, int(n))):
        d = next_trading_day(d)
    return d


# ---------------------------------------------------------------------------
# Sessions, config loading and the extended-hours activation gate
# ---------------------------------------------------------------------------

CT = ZoneInfo("America/Chicago")


class Session(Enum):
    """Which market session a moment falls in.

    Cboe's own vocabulary -- ``GTH`` (Global Trading Hours, the morning
    extended session) and ``CURB`` (the afternoon one). Deliberately NOT
    "premarket"/"afterhours": Cboe distinguishes option GTH from the equity
    pre-market, and conflating them invites wrong assumptions about which
    symbols quote and when.
    """

    CLOSED = "closed"
    GTH = "gth"
    REGULAR = "regular"
    CURB = "curb"


# Mirrors config/sessions.toml exactly. The file is the knob; this is the
# floor the loader falls back to when it is missing or unparseable, so the app
# still has a coherent calendar rather than crashing on a scheduler tick.
_DEFAULTS = {
    "activation": {"extended_hours_from": "2026-08-17"},
    # Half days: a LIST, not derived like the holidays (the NYSE's July rule
    # turns on the weekday the 4th falls on). The day after Thanksgiving closes
    # early every year; 2027-12-24 is the observed Christmas holiday, not a half day.
    "early_close": {"days": ["2026-11-27", "2026-12-24", "2027-11-26"], "time": "12:00"},
    "sessions": {
        "gth": {"start": "06:30", "end": "08:25"},
        "regular": {"start": "08:30", "end": "15:00"},
        "curb": {"start": "15:00", "end": "15:15"},
    },
    "windows": {
        "scan": {"start": "08:00", "end": "15:15", "offset_min": 2},
        "collection": {"start": "08:00", "eth_start": "06:30", "stop": "15:20"},
        "session_flip": {"at": "08:00"},
        # The Globex week (CT) for /ES and /NQ gamma. ``holidays`` empty = the
        # NYSE calendar.
        "futures_collection": {"open_day": "sun", "open": "17:00",
                               "close_day": "fri", "close": "16:00",
                               "halt_start": "16:00", "halt_end": "17:00",
                               "holidays": []},
        "market_snapshot": {"start": "08:30", "end": "15:00"},
        # The public Strategy Finder's on-demand scans. Opens after the first
        # minutes of the session (pre-open marks fail the quality cut, measured
        # 2026-09-21) and closes at the regular close.
        "finder_public": {"start": "08:40", "end": "15:00"},
        # The public Gamma page's hot symbols: when a visitor's pick is kept
        # live. The bounds are [windows.collection]'s, because a hot symbol is
        # only ever published by the collection tick, but held SEPARATE for the
        # reason a public surface always is: widening collection must not
        # silently extend one.
        "gamma_public": {"start": "08:00", "end": "15:20"},
        # The public Rescue form. Held separate from ``finder_public`` so one
        # public surface cannot move because the other was retimed. Opens after
        # the first minutes of the session for the same reason: the rescue menu
        # reprices the trade live, and pre-open marks are stale.
        "rescue_public": {"start": "08:40", "end": "15:00", "after_hours": True},
        # The public Calculator and Simulator's Schwab-spending requests (a
        # chain, one more expiration, a trade rating, a Simulator snapshot).
        # Held separate from ``rescue_public`` for the same reason that one is
        # separate from ``finder_public``. Pricing requests are not gated: they
        # spend no Schwab call and run on whatever is already held.
        "tools_public": {"start": "08:40", "end": "15:00", "after_hours": True},
    },
    # Scheduled SLOT times: named clock marks a service fires once per day at,
    # with a grace window so a missed tick or a mid-window start still fires.
    # Kept beside [windows] because they are the same kind of thing (a named
    # clock time), and two of these cost money per firing - each ``analyze`` slot
    # is a paid Claude call.
    "slots": {
        "analyze": {"grace_min": 20, "premarket": "08:00", "open": "08:48",
                    "midday": "11:30", "close": "15:15"},
        "action_alert": {"grace_min": 20, "morning": "10:00", "midday": "13:00",
                         "close": "15:00"},
        # The 30-45 DTE income scan. One firing, but the NAMED shape (not
        # ``{"at": …}``) because its gate returns a slot name, matching
        # ``analyze``/``action_alert`` -- and because a second daily pass, if it
        # is ever wanted, is then one line rather than a reshaped table.
        "income": {"grace_min": 20, "morning": "08:52"},
        "finder_public": {"grace_min": 20, "warm": "09:08"},
        # The Opening Scalp's morning call (options_svc/scalp_call):
        # 08:36, not 08:35 - the autoscan fetches :32-:35 and Schwab refuses the
        # first minute after the half hour.
        "scalp": {"grace_min": 20, "call": "08:36"},
        # The Opening Scalp's nightly bar top-up (options_svc/scalp_fetch):
        # after the 16:00 flow-delta report and the 15:20 collection stop.
        "scalp_bars": {"grace_min": 120, "close": "16:20"},
        # The Opening Scalp's weekly refit of the chance-of-target weights. It
        # fires on [prob] refit_weekday (config/scalp.toml), not on trading days.
        "scalp_prob": {"grace_min": 180, "refit": "08:00"},
        # The paper books' expiry settlement (options_svc): a settle-only pass
        # over the Account and the Ledger just after the 15:00 CT close. The
        # time must stay AFTER 15:00 - before it nothing is due yet and the slot
        # is spent for the day. The grace is long because a settlement is the
        # same answer an hour later, so a late start should still run it.
        "paper_settle": {"grace_min": 120, "close": "15:05"},
        # The delta-notional flow-alert instrumentation -- the ONLY measurement
        # of the [big_delta]/UOA thresholds, and a day it misses cannot be
        # recovered (the closing chain is gone, the alert channel resets
        # overnight). 16:00 sits after the close's settling and before the
        # 16:20/16:30 cascades -- see [slots.flow_delta].
        "flow_delta": {"at": "16:00"},
        # The daily HIRO-model validation report (tools/hiro_report.py). Reads
        # gex_history.db only, so it can run beside flow_delta's fan-out.
        "hiro_report": {"at": "16:10"},
        # The Gamma Archive (tools/archive_gex.py): after collection stops and the
        # 16:30 rebuild, before the 20:00 backup, so a night's session is in that
        # night's copy. Reads gex_history.db alone. Read by systemd.
        "gex_archive": {"at": "17:00"},
        "momentum": {"at": "16:20"},
        "calibration": {"at": "16:30"},
        # The end-of-day report archive (tools/generate_eod_report.py): the
        # Generate button on /eod, run for you. 15:15 sits after the 15:00 CT
        # cash close and after [slots.action_alert] close + the 15:10 EOD push,
        # so the books it reads have settled; it costs no Schwab and no Claude
        # call, so sharing the minute with the last autoscan slot is free.
        # ⚠ NINE of these slots are read by SYSTEMD rather than by a service
        # scheduler -- flow_delta, hiro_report, gex_archive, eod_report,
        # idea_review, label_journal, swing_refit, token_watch and stock_rank:
        # deploy/systemd/generate_units.py turns each into a timer's OnCalendar
        # at unit-GENERATION time, so moving one needs
        # `generate_units --install` + `daemon-reload`, not a service restart.
        # half_day_at: the same report on a half day ([early_close]), after its
        # 12:00 close; the tool's --scheduled gate keeps only today's firing.
        "eod_report": {"at": "15:15", "half_day_at": "12:15"},
        # The weekly review of the booked trade ideas: after the 15:05
        # paper_settle pass so the week's ideas have settled. Read by SYSTEMD
        # (a timer's OnCalendar), like eod_report above.
        "idea_review": {"at": "15:30"},
        # The recommendation-journal labeler (tools/label_journal.py): writes
        # the realized 5/10/20-day forward returns onto readings that have
        # matured. It reads daily closes, so any time after the close works;
        # 18:30 is the time it ran under Windows Task Scheduler, and it sits
        # before the 20:00 backup so a night's labels are in that night's copy.
        "label_journal": {"at": "18:30"},
        # The monthly swing-model refit (tools/refit_swing_model.sh), on the
        # 1st of each month at this time. Only the time is configurable; the
        # day is the unit's. After the labeler, before the 20:00 backup.
        "swing_refit": {"at": "19:00"},
        # The daily Schwab sign-in check (tools/token_watch.py): a system alert
        # when the 7-day refresh token is inside its warning window. Early, so
        # there is time to sign in again before the open. Read by systemd.
        "token_watch": {"at": "07:30"},
        # Prod's check that the warm standby synced (tools/standby_watch.py), after
        # the standby's 22:15 sync. Read by systemd.
        "standby_watch": {"at": "07:40"},
        # The weekly popularity re-rank of the listed-stocks classification
        # file (tools/rank_listed_stocks.py), on SATURDAY at this time. Only the
        # time is configurable; the day is the unit's. After token_watch, so a
        # lapsing Schwab sign-in has already been reported. Read by systemd.
        "stock_rank": {"at": "08:00"},
        # The public trade idea (options_svc). Ten past a quarter hour, after
        # that quarter's autoscan has published (at :35 it raced it): every 30
        # minutes from 08:40 to 11:40, then hourly to 14:40. No Schwab call and
        # no Claude call -- it reads the published scan.
        "trade_idea": {"grace_min": 10,
                       "h0840": "08:40", "h0910": "09:10", "h0940": "09:40",
                       "h1010": "10:10", "h1040": "10:40", "h1110": "11:10",
                       "h1140": "11:40", "h1240": "12:40", "h1340": "13:40",
                       "h1440": "14:40"},
        # The daily 0-DTE iron condor's entry into the Paper Ledger
        # (options_svc/daily_condor.py): one chain fetch, 15 minutes after the
        # open. A short grace: a late start skips the day, never enters late.
        "daily_condor": {"grace_min": 10, "at": "08:45"},
    },
    "alerts": {"fire_in_extended_hours": False},
    # The stock market's day as the app header's market pill names it, from
    # ``from`` on (the overnight session's first evening, Sunday 2026-12-06).
    # Pre-market ends at the regular open and post-market starts at the day's
    # close, so those two bounds are [sessions.regular]'s and are not repeated.
    "day_phases": {"from": "2026-12-06", "overnight_start": "20:00",
                   "premarket_start": "03:00", "postmarket_end": "19:00",
                   "show_next": True, "weekday_after_h": 12},
}

_TOML_PATH = SESSIONS_TOML


def _merge(base, over):
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in base.items()}
    for k, v in (over or {}).items():
        # A scalar where the default is a table (``sessions = "oops"``) would
        # otherwise be stored verbatim and detonate later, on a scheduler tick
        # rather than at load time. Reject it here -- this runs BEFORE the
        # recursion, so it also catches the nested form ([windows] with
        # scan = "oops"), where the bad value is one level down.
        if isinstance(out.get(k), dict) and not isinstance(v, dict):
            log.warning("sessions.toml: %r should be a table, got %r "
                        "-- using default", k, v)
            continue
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


_CACHE = {"mtime": None, "cfg": None}


def reset_config_cache():
    """Drop the mtime-cached config (test helper)."""
    _CACHE.update(mtime=None, cfg=None)


def load_config() -> dict:
    """``config/sessions.toml`` merged over ``_DEFAULTS``. Never raises.

    mtime-cached, mirroring
    ``services/options_svc/flow_alerts.load_thresholds``: this is consulted on
    every scheduler tick and every session predicate, but the file changes
    approximately never -- so re-parse only when its mtime moves (or it is
    missing). A missing or corrupt file degrades to the defaults; a scheduler
    must never die because someone fat-fingered a TOML. That covers bad
    *shapes* as well as bad values -- a scalar where a table belongs is
    rejected by ``_merge`` rather than stored to detonate downstream.

    **Returns the CACHED dict -- treat it as read-only.** A caller that
    mutates the result poisons the cache for every other caller in the
    process, including the scheduler ticks in five services.
    """
    # Both layers: the tracked file and the operator's config/local/ override.
    mtime = _config_toml.layered_mtime(_TOML_PATH)
    if _CACHE["cfg"] is not None and _CACHE["mtime"] == mtime:
        return _CACHE["cfg"]
    try:
        cfg = _merge(_DEFAULTS, _config_toml.read_layered(_TOML_PATH))
    except Exception:
        log.debug("sessions.toml load failed → defaults", exc_info=True)
        cfg = _merge(_DEFAULTS, {})
    _CACHE.update(mtime=mtime, cfg=cfg)
    return cfg


def _parse_time(raw, fallback: str) -> time:
    """``"HH:MM"`` -> ``time``. Malformed input warns and uses ``fallback``.

    Falling back rather than raising is deliberate: a typo in one window's
    start time should not take a service down, and the warning names the value
    so the mistake is still visible in the log.
    """
    for candidate, is_fallback in ((raw, False), (fallback, True)):
        if isinstance(candidate, time):
            return candidate
        try:
            hh, mm = str(candidate).split(":")
            return time(int(hh), int(mm))
        except Exception:
            if not is_fallback:
                log.warning("sessions.toml: bad time %r → using %r",
                            candidate, fallback)
    # Both the configured value and the default are unusable -- can only
    # happen if _DEFAULTS itself is edited wrongly.
    raise ValueError(f"unparseable time fallback {fallback!r}")


def _session_bounds(name: str):
    """``(start, end)`` times for session ``name``, both inclusive."""
    cfg = load_config().get("sessions", {}).get(name, {})
    dflt = _DEFAULTS["sessions"][name]
    return (_parse_time(cfg.get("start"), dflt["start"]),
            _parse_time(cfg.get("end"), dflt["end"]))


def activation_date() -> date:
    """The date Cboe extended options hours go live (``2026-08-17``).

    Every extended-hours branch in the app is gated on this, so a bad value
    falls back to the default rather than raising -- an unparseable date must
    not accidentally enable (or disable) ETH behavior.
    """
    raw = load_config().get("activation", {}).get("extended_hours_from")
    for candidate in (raw, _DEFAULTS["activation"]["extended_hours_from"]):
        if isinstance(candidate, date) and not isinstance(candidate, datetime):
            return candidate
        try:
            return date.fromisoformat(str(candidate))
        except Exception:
            if candidate is raw:
                log.warning("sessions.toml: bad extended_hours_from %r", raw)
    raise ValueError("unparseable activation date default")


def extended_hours_active(d: date) -> bool:
    """True on and after the activation date. Before it, every ETH branch is
    inert and the app behaves byte-identically to the pre-ETH build."""
    return d >= activation_date()


def _ct_of(now) -> datetime:
    """``now`` as a CT-aware datetime. A NAIVE datetime is treated as CT --
    the app's canonical zone -- not UTC."""
    if now.tzinfo is None:
        return now.replace(tzinfo=CT)
    return now.astimezone(CT)


def session_at(now) -> Session:
    """Which session ``now`` (a datetime; naive is treated as CT) falls in.

    Returns CLOSED on weekends, holidays, and -- before the activation date --
    for both extended-hours windows. REGULAR wins the 15:00 overlap with the
    curb window so RTH-gated work does not lose its final minute.
    """
    ct = _ct_of(now)
    d, t = ct.date(), ct.time()
    if not is_trading_day(d):
        return Session.CLOSED
    # Regular first: it owns the 15:00 minute it shares with the curb open.
    reg_start, reg_end = _session_bounds("regular")
    if reg_start <= t <= reg_end:
        return Session.REGULAR
    if not extended_hours_active(d):
        return Session.CLOSED
    for name, session in (("gth", Session.GTH), ("curb", Session.CURB)):
        start, end = _session_bounds(name)
        if start <= t <= end:
            return session
    return Session.CLOSED


def is_regular_hours(now) -> bool:
    """True during the regular 08:30-15:00 CT session only."""
    return session_at(now) is Session.REGULAR


def regular_session_has_opened(now) -> bool:
    """True on a trading day from the 08:30 CT open through end of day.

    Distinct from :func:`is_regular_hours`, which goes False at 15:00 CT. A
    consumer asking "is today's move real yet?" wants True from the opening
    bell until midnight CT -- the day's change does not stop being a fact at
    the close.

    False whenever the bell has NOT rung: weekends, holidays, and the pre-open
    hours alike. All three share one trap -- a quote's percent field is then a
    stale prior close or the proxy's literal 0.0 fallback, neither of which is
    today's move. The pre-open branch is the one a caller is most likely to
    loosen later to catch a GTH print; it is a real move, but it is not the one
    this predicate is asked about.
    """
    ct = _ct_of(now)
    if not is_trading_day(ct.date()):
        return False
    reg_start, _reg_end = _session_bounds("regular")
    return ct.time() >= reg_start


def mins_to_close(now):
    """Minutes remaining in the regular session (to 15:00 CT = 4pm ET cash
    close), or ``None`` when ``now`` is outside it.

    Reads the SAME ``sessions.regular`` bound ``session_at`` does, so the count
    cannot drift from the predicate that says whether the session is open --
    which is why this lives here and not in a caller. It adds no constant of
    its own.

    ``None`` rather than 0.0 or a negative outside RTH: this gates the
    time-of-day dealer setups (the charm grind and the late pin), and 0.0 reads
    as "the close is upon us", so degrading to it would leave the last-hour
    setups armed all weekend. 15:00 itself is INSIDE the regular session
    (REGULAR owns the minute it shares with the curb open), so the final
    reading is exactly 0.0 and the result is never negative.
    """
    if not is_regular_hours(now):
        return None
    ct = _ct_of(now)
    _start, end = _session_bounds("regular")
    return (datetime.combine(ct.date(), end, tzinfo=CT) - ct).total_seconds() / 60.0


def next_regular_open(now) -> datetime:
    """The next regular-session OPEN strictly after ``now``, CT-aware.

    The mirror of ``mins_to_close``, and here for the same reason: it reads the
    SAME ``sessions.regular`` start ``session_at`` does, so a countdown to the
    open cannot drift from the predicate that says whether the session is open.
    It carries no time literal and no holiday list of its own.

    Weekends and holidays roll forward through ``next_trading_day``, so the
    answer is always a real open. ``now`` at or after today's open (or on a
    non-trading day) goes to the NEXT trading day's open -- strictly after, so
    a caller looping on this can never stall on the instant it just passed. A
    naive ``now`` is treated as CT, matching every other predicate here.
    """
    ct = _ct_of(now)
    start, _end = _session_bounds("regular")
    today_open = datetime.combine(ct.date(), start, tzinfo=CT)
    if is_trading_day(ct.date()) and ct < today_open:
        return today_open
    return datetime.combine(next_trading_day(ct.date()), start, tzinfo=CT)


def regular_close_on(d) -> datetime:
    """The regular-session CLOSE on date ``d``, CT-aware (15:00 CT = 4pm ET).

    The instant a daily bar's close price was printed, so a caller pricing a
    daily bar has one to use. Reads the SAME ``sessions.regular`` end
    ``mins_to_close`` counts down to, and adds no time literal of its own. It
    does not ask whether ``d`` is a trading day: a caller holding a daily bar
    for ``d`` already has that answer.
    """
    _start, end = _session_bounds("regular")
    return datetime.combine(d, end, tzinfo=CT)


def early_close_days() -> frozenset:
    """The half days (``[early_close] days`` in ``config/sessions.toml``, ISO
    dates). A value that is not a list of ``YYYY-MM-DD`` strings reads as the
    defaults whole; an empty list is no half days."""
    raw = load_config().get("early_close", {}).get("days")
    if isinstance(raw, list) and all(isinstance(d, str) for d in raw):
        try:
            return frozenset(date.fromisoformat(d) for d in raw)
        except ValueError:
            pass
    return frozenset(date.fromisoformat(d) for d in _DEFAULTS["early_close"]["days"])


def early_close_time() -> time:
    """When a half day closes, Central (``[early_close] time``): strictly after
    the regular open and not after the regular close, else the default."""
    dflt = _parse_time(_DEFAULTS["early_close"]["time"], _DEFAULTS["early_close"]["time"])
    raw = load_config().get("early_close", {}).get("time")
    if not isinstance(raw, str) or len(raw) != 5 or raw[2] != ":":
        return dflt
    try:
        got = time(int(raw[:2]), int(raw[3:]))
    except ValueError:
        return dflt
    start, end = _session_bounds("regular")
    return got if start < got <= end else dflt


def early_close_on(d):
    """The aware Central close of ``d`` when it is a half day that trades, else
    ``None``. A listed date that is a weekend or a holiday is no half day."""
    if not isinstance(d, date) or d not in early_close_days() or not is_trading_day(d):
        return None
    return datetime.combine(d, early_close_time(), tzinfo=CT)


def session_close_on(d) -> datetime:
    """When ``d``'s session actually closes: the early close on a half day,
    else ``regular_close_on(d)``.

    ⚠ Only some callers use this (2026-11-19, the narrow first step; the paper
    books joined 2026-11-27 through ``is_session_open``): ``regular_close_on``,
    ``mins_to_close`` and ``session_at`` still read the 15:00 close on a half
    day, so the proxy store, the Desk's late-day setups, the GEX windows, the
    forward grid and the range forecast do not know about half days yet. Move a
    caller here when it should."""
    return early_close_on(d) or regular_close_on(d)


def is_session_open(now) -> bool:
    """``is_regular_hours`` ending at the day's ACTUAL close: the early close on
    a half day (``session_close_on``), 15:00 CT otherwise, so on a regular day
    the two are identical. The close instant itself is inside, as 15:00:00 is
    for ``is_regular_hours``. A naive ``now`` is Central.

    The paper books' gate (docs/plans/2026-11-27-half-day-paper-books-design.md):
    a mark, an exit rule, a capture or a published signal after the close is
    read off a closed market's quotes. ``is_regular_hours`` itself is left at
    15:00 for its other callers, which move here one at a time."""
    if not is_regular_hours(now):
        return False
    ct = _ct_of(now)
    return ct <= session_close_on(ct.date())


class DayPhase(Enum):
    """Which part of the stock market's day a moment falls in: what the app
    header's market pill names. Separate from :class:`Session`, which is the
    OPTIONS sessions (GTH, Curb) and gates collection and alerts; this gates
    nothing."""

    CLOSED = "closed"
    OVERNIGHT = "overnight"
    PREMARKET = "premarket"
    REGULAR = "regular"
    POSTMARKET = "postmarket"


def _iso_date(raw, fallback: str) -> date:
    for candidate in (raw, fallback):
        if isinstance(candidate, date) and not isinstance(candidate, datetime):
            return candidate
        try:
            return date.fromisoformat(str(candidate))
        except ValueError:
            continue
    raise ValueError(f"unparseable date fallback {fallback!r}")


def day_phases_from() -> date:
    """The first date the day is read in phases (``[day_phases] from``). A value
    that is not a date is the default."""
    return _iso_date(load_config().get("day_phases", {}).get("from"),
                     _DEFAULTS["day_phases"]["from"])


def day_phases_active(d: date) -> bool:
    """True on and after ``[day_phases] from``. Before it the pill is the
    two-state one it always was."""
    return d >= day_phases_from()


def _strict_time(raw):
    """``"HH:MM"`` -> ``time``, or ``None``. Silent, unlike ``_parse_time``: the
    caller falls back to the defaults whole."""
    if not isinstance(raw, str) or len(raw) != 5 or raw[2] != ":":
        return None
    try:
        return time(int(raw[:2]), int(raw[3:]))
    except ValueError:
        return None


def day_phase_bounds():
    """``(premarket_start, postmarket_end, overnight_start)`` from
    ``[day_phases]``. They must run in order around the regular session
    (pre-market start before the open, the close not after the post-market end,
    that not after the overnight start); a set that does not is the defaults
    whole, so one bad value cannot leave two phases overlapping."""
    cfg = load_config().get("day_phases", {})
    dflt = _DEFAULTS["day_phases"]
    keys = ("premarket_start", "postmarket_end", "overnight_start")
    got = tuple(_strict_time(cfg.get(k)) for k in keys)
    reg_start, reg_end = _session_bounds("regular")
    if None not in got:
        pre, post, night = got
        if pre < reg_start and reg_end <= post <= night:
            return got
    return tuple(_strict_time(dflt[k]) for k in keys)


def day_phase(now) -> DayPhase:
    """Which phase of the stock market's day ``now`` falls in (naive is Central).

    On a trading day: OVERNIGHT from midnight to the pre-market start,
    PREMARKET to the regular open, REGULAR to the day's close
    (``session_close_on``, so a half day ends early and its post-market starts
    then), POSTMARKET to its end. Each phase includes its start and not its
    end, save REGULAR, which includes the close instant as ``is_session_open``
    does. From the overnight start to midnight it is OVERNIGHT when TOMORROW
    trades: Sunday evening is, Friday evening and the evening before a holiday
    are not. Everything else is CLOSED.

    This does not ask ``day_phases_active``: the caller decides what the day
    looked like before that date.
    """
    ct = _ct_of(now)
    d, t = ct.date(), ct.time()
    pre, post, night = day_phase_bounds()
    if is_trading_day(d):
        if t < pre:
            return DayPhase.OVERNIGHT
        if ct < regular_open_on(d):
            return DayPhase.PREMARKET
        if ct <= session_close_on(d):
            return DayPhase.REGULAR
        if t < post:
            return DayPhase.POSTMARKET
    if t >= night and is_trading_day(d + timedelta(days=1)):
        return DayPhase.OVERNIGHT
    return DayPhase.CLOSED


# How many days ahead ``next_day_phase`` looks. The longest stretch with no
# change of phase is a long holiday weekend (four days); this is only a bound
# on the loop, never a reading.
_NEXT_PHASE_SCAN_DAYS = 10


def next_day_phase(now):
    """``(DayPhase, datetime)``: the phase that follows the current one and the
    aware Central instant it starts, or ``None`` past ``_NEXT_PHASE_SCAN_DAYS``.

    It asks ``day_phase`` at every candidate boundary (midnight, the
    pre-market start, the open, the day's close, the post-market end, the
    overnight start) in order and returns the first that changes the phase,
    so it can never disagree with the pill's own word. REGULAR includes its
    close instant, so the phase after it is read just past the close and the
    instant returned is the close itself (15:00, or a half day's early close).
    A naive ``now`` is Central."""
    ct = _ct_of(now)
    current = day_phase(ct)
    pre, post, night = day_phase_bounds()
    nudge = timedelta(microseconds=1)
    for i in range(_NEXT_PHASE_SCAN_DAYS):
        d = ct.date() + timedelta(days=i)
        close = session_close_on(d)
        marks = [(datetime.combine(d, t, tzinfo=CT),) * 2
                 for t in (time(0, 0), pre, post, night)]
        marks += [(regular_open_on(d),) * 2, (close + nudge, close)]
        for probe, at in sorted(marks):
            if probe <= ct:
                continue
            phase = day_phase(probe)
            if phase is not current:
                return phase, at
    return None


def day_phase_next_shown() -> bool:
    """Whether the pill adds the next phase's start time (``[day_phases]
    show_next``). Anything but a boolean is the default."""
    val = load_config().get("day_phases", {}).get("show_next")
    return val if isinstance(val, bool) else bool(_DEFAULTS["day_phases"]["show_next"])


def day_phase_weekday_after_h() -> float:
    """Past this many hours away the pill's next time carries its weekday
    (``[day_phases] weekday_after_h``): ``SUN 20:00`` on a Friday evening, a
    bare ``03:00`` overnight. A value that is not a positive number is the
    default."""
    val = load_config().get("day_phases", {}).get("weekday_after_h")
    if isinstance(val, (int, float)) and not isinstance(val, bool) and val > 0:
        return float(val)
    return float(_DEFAULTS["day_phases"]["weekday_after_h"])


def regular_open_on(d) -> datetime:
    """The regular-session OPEN on date ``d``, CT-aware (08:30 CT = 9:30am ET).

    The mirror of ``regular_close_on``: the instant from which a quote's open,
    high and low describe ``d``'s session rather than the one before it. Reads
    the SAME ``sessions.regular`` start ``regular_session_has_opened`` tests,
    and adds no time literal of its own. It does not ask whether ``d`` is a
    trading day: a caller that needs that already asked.
    """
    start, _end = _session_bounds("regular")
    return datetime.combine(d, start, tzinfo=CT)


def is_extended_hours(now) -> bool:
    """True during GTH or Curb -- so always False before the activation date."""
    return session_at(now) in (Session.GTH, Session.CURB)


def alerts_fire_in_extended_hours() -> bool:
    """Whether pushes/toasts should fire during GTH and Curb. Off by default:
    a 06:30 CT push on a handful of thin GTH prints is noise."""
    val = load_config().get("alerts", {}).get("fire_in_extended_hours")
    if isinstance(val, bool):
        return val
    return bool(_DEFAULTS["alerts"]["fire_in_extended_hours"])


# ---------------------------------------------------------------------------
# Named operating windows
# ---------------------------------------------------------------------------
#
# These are SERVICE CADENCE windows, not market sessions -- the scan window
# opens 30 min before the regular session by design, collection runs 5 min past
# the curb close, and so on. They legitimately differ from each other and from
# the sessions above, so they are kept distinct rather than merged.


def _window(name: str) -> dict:
    """The config block for window ``name``, merged over its default.

    Raises ``KeyError`` for an unknown name -- a typo'd window is a
    programming error, not something to degrade quietly past.
    """
    dflt = _DEFAULTS["windows"][name]
    return _merge(dflt, load_config().get("windows", {}).get(name, {}))


def _window_tz(win: dict):
    """A window's own timezone (``tz``), defaulting to CT. No shipped window
    sets one today; the mechanism is kept for a window specified in ET."""
    name = win.get("tz")
    if not name:
        return CT
    try:
        return ZoneInfo(str(name))
    except Exception:
        log.warning("sessions.toml: bad window tz %r → CT", name)
        return CT


_SLOT_GRACE_DEFAULT = 20


def _slot_group(name: str) -> dict:
    """Config block for slot group ``name``, merged over its default.

    Raises ``KeyError`` for an unknown group -- a typo is a programming error,
    not something to degrade quietly past (mirrors ``_window``).
    """
    dflt = _DEFAULTS["slots"][name]
    over = load_config().get("slots", {})
    over = over.get(name, {}) if isinstance(over, dict) else {}
    return _merge(dflt, over if isinstance(over, dict) else {})


def slot_times(name: str) -> dict:
    """``{slot_name: time}`` for a slot group, in CT.

    ``grace_min`` shares the table with the times and is excluded here -- taking
    it for a slot would schedule a firing at a nonsense hour. A malformed time
    falls back to its default rather than raising: a typo in one slot must not
    stop a service from starting.
    """
    grp, dflt = _slot_group(name), _DEFAULTS["slots"][name]
    return {k: _parse_time(v, dflt.get(k, "00:00"))
            for k, v in grp.items() if k != "grace_min"}


def slot_grace_min(name: str) -> int:
    """Minutes after a slot's target within which it may still fire."""
    raw = _slot_group(name).get("grace_min", _SLOT_GRACE_DEFAULT)
    try:
        return int(raw)
    except Exception:
        log.warning("sessions.toml: bad slots.%s.grace_min %r -> %d",
                    name, raw, _SLOT_GRACE_DEFAULT)
        return _SLOT_GRACE_DEFAULT


def window_bounds(name: str):
    """``(start, end)`` times for window ``name``, in the window's own tz.

    The close is keyed ``end`` for most windows but ``stop`` for
    ``collection`` -- both are read, matching what the file actually says.
    """
    win, dflt = _window(name), _DEFAULTS["windows"][name]
    close_key = "end" if "end" in dflt else "stop"
    return (_parse_time(win.get("start"), dflt["start"]),
            _parse_time(win.get(close_key), dflt[close_key]))


#: The most minutes a scan may start after its quarter hour. A scan takes a few
#: minutes and must finish inside its own slot, and its timestamp must stay in
#: the quarter hour the slot is named for.
SCAN_OFFSET_MAX_MIN = 10


def scan_offset_min() -> int:
    """Minutes after each quarter hour that the options scan starts
    (``[windows.scan] offset_min``). ``0`` is on the quarter hour.

    A whole number from 0 to :data:`SCAN_OFFSET_MAX_MIN`; anything else (text,
    a fraction, a bool, out of range) reads as the built-in value. Never
    raises."""
    dflt = _DEFAULTS["windows"]["scan"]["offset_min"]
    try:
        raw = _window("scan").get("offset_min")
    except Exception:
        return dflt
    if isinstance(raw, bool) or not isinstance(raw, int):
        return dflt
    return raw if 0 <= raw <= SCAN_OFFSET_MAX_MIN else dflt


def in_window(name: str, now) -> bool:
    """True when ``now`` falls inside named window ``name`` on a trading day.

    **INCLUSIVE at both ends** by default, matching the ``_is_market_hours``
    predicates this replaces -- UNLESS the window declares
    ``end_exclusive = true``, in which case the close is exclusive
    (``start <= t < end``).

    No shipped window declares it today; it exists for a window whose last minute
    must be OUTSIDE it (a gate written ``hm < start or hm >= end``).

    Note the asymmetry with ``in_collection_window``, whose stop is likewise
    exclusive -- the two mirror different existing predicates and are NOT
    unified on purpose.
    """
    win = _window(name)
    local = now.replace(tzinfo=CT) if now.tzinfo is None else now
    local = local.astimezone(_window_tz(win))
    if not is_trading_day(local.date()):
        return False
    start, end = window_bounds(name)
    t = local.time()
    if win.get("end_exclusive") is True:
        return start <= t < end
    return start <= t <= end


def after_hours_allowed(name: str) -> bool:
    """Whether window ``name`` still lets its work run OUTSIDE its bounds.

    For the public tools the window means "prices are live", not "allowed":
    with ``after_hours = true`` a request outside it still runs, and the page
    warns that bid, ask and mark may be stale. Only a literal ``true`` counts,
    so a typo keeps the stricter behaviour.
    """
    return _window(name).get("after_hours") is True


def open_for(name: str, now) -> bool:
    """True when work gated on window ``name`` may run at ``now``: inside the
    window, or at any time when the window allows after-hours work."""
    return in_window(name, now) or after_hours_allowed(name)


def opened_since(name: str, then, now) -> bool:
    """True when ``now`` is inside window ``name`` and ``then`` was not.

    A result built outside the live window (stale after-hours marks) must not
    be served as fresh once the window opens and live prices exist. A
    ``then`` of None never counts as crossing.
    """
    if then is None:
        return False
    return in_window(name, now) and not in_window(name, then)


def session_flip_time() -> time:
    """When the Gamma display flips from the prior session to today (08:00 CT).

    Held SEPARATE from the collection start on purpose: widening GTH
    collection to 06:30 must not silently move the display flip.
    """
    win = _window("session_flip")
    return _parse_time(win.get("at"), _DEFAULTS["windows"]["session_flip"]["at"])


def in_collection_window(now, *, eth_eligible: bool = False) -> bool:
    """True when GEX history collection should run for a symbol right now.

    ``eth_eligible`` symbols start at ``collection.eth_start`` (06:30) on and
    after the activation date; everything else -- and everything before
    activation -- starts at ``collection.start`` (08:00). The stop is EXCLUSIVE,
    matching the ``_in_gex_window`` semantics this replaces.
    """
    ct = _ct_of(now)
    d = ct.date()
    if not is_trading_day(d):
        return False
    win, dflt = _window("collection"), _DEFAULTS["windows"]["collection"]
    if eth_eligible and extended_hours_active(d):
        start = _parse_time(win.get("eth_start"), dflt["eth_start"])
    else:
        start = _parse_time(win.get("start"), dflt["start"])
    stop = _parse_time(win.get("stop"), dflt["stop"])
    return start <= ct.time() < stop


# ---------------------------------------------------------------------------
# Globex (/ES, /NQ) -- Sunday 17:00 to Friday 16:00 CT, daily halt 16:00-17:00
# ---------------------------------------------------------------------------

_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def _day_index(raw, fallback: str) -> int:
    """A three-letter day name -> 0 (Monday) .. 6; a bad value is ``fallback``."""
    for cand in (raw, fallback):
        name = str(cand).strip().lower()[:3] if isinstance(cand, str) else ""
        if name in _DAYS:
            return _DAYS.index(name)
    return _DAYS.index(fallback)


def _futures_cfg():
    """``(open_p, close_p, halt_start, halt_end, holidays)`` of the Globex week;
    ``*_p`` are minutes into the week from Monday 00:00."""
    win, dflt = _window("futures_collection"), _DEFAULTS["windows"]["futures_collection"]
    t_open = _parse_time(win.get("open"), dflt["open"])
    t_close = _parse_time(win.get("close"), dflt["close"])
    open_p = (_day_index(win.get("open_day"), dflt["open_day"]) * 1440
              + t_open.hour * 60 + t_open.minute)
    close_p = (_day_index(win.get("close_day"), dflt["close_day"]) * 1440
               + t_close.hour * 60 + t_close.minute)
    halt = (_parse_time(win.get("halt_start"), dflt["halt_start"]),
            _parse_time(win.get("halt_end"), dflt["halt_end"]))
    raw = win.get("holidays")
    days = set()
    if isinstance(raw, list):
        for item in raw:
            try:
                days.add(item if isinstance(item, date) and not isinstance(item, datetime)
                         else date.fromisoformat(str(item)))
            except Exception:
                log.warning("sessions.toml: bad futures holiday %r", item)
    return open_p, close_p, halt, frozenset(days)


def _futures_closed_day(d: date, days) -> bool:
    return d in days if days else is_holiday(d)


def in_futures_window(now) -> bool:
    """True while Globex trades: from the weekly open to the weekly close, not
    in the daily halt, and not on an exchange holiday.

    A holiday is closed for its whole calendar day, and the evening before one
    is closed too (the session that opens at the halt's end belongs to the
    holiday, so it never starts).
    """
    ct = _ct_of(now)
    open_p, close_p, (halt_a, halt_b), days = _futures_cfg()
    p = ct.weekday() * 1440 + ct.hour * 60 + ct.minute
    inside = (open_p <= p < close_p) if open_p < close_p else (p >= open_p or p < close_p)
    if not inside or halt_a <= ct.time() < halt_b:
        return False
    if ct.time() >= halt_b:
        return not _futures_closed_day(ct.date() + timedelta(days=1), days)
    return not _futures_closed_day(ct.date(), days)


def futures_halt_end() -> time:
    """The halt's end (17:00 CT as shipped): when a new futures session begins.
    For a caller dating many moments at once, read once and passed to
    ``futures_session_date(halt_end=)``."""
    return _futures_cfg()[2][1]


def futures_session_date(now, halt_end=None) -> date:
    """The trading date a Globex moment belongs to: at or after the halt's end
    (17:00 CT) the NEXT trading day, before it today. ``halt_end`` is
    ``futures_halt_end()`` when not given."""
    ct = _ct_of(now)
    halt_b = halt_end if halt_end is not None else _futures_cfg()[2][1]
    return next_trading_day(ct.date()) if ct.time() >= halt_b else ct.date()


def futures_session_bounds(d: date):
    """``(start, end)`` of session ``d``, zone-aware: the calendar day before
    ``d`` at the halt's end (17:00 CT) and ``d`` at the halt's start (16:00)."""
    halt_a, halt_b = _futures_cfg()[2]
    start = datetime.combine(d - timedelta(days=1), halt_b, tzinfo=CT)
    return start, datetime.combine(d, halt_a, tzinfo=CT)


def futures_interval_min(now) -> int:
    """Minutes between futures gamma reads: ``day_interval_min`` from the night's
    end (07:00 CT) to the halt (16:00), else ``night_interval_min``."""
    from shared import feeds_config
    f = feeds_config.section("futures")
    ct = _ct_of(now)
    try:
        hh, mm = str(f["night_end"]).split(":")
        night_end = time(int(hh), int(mm))
    except Exception:
        log.warning("feeds.toml: bad [futures] night_end %r -> 07:00", f["night_end"])
        night_end = time(7, 0)
    halt_a = _futures_cfg()[2][0]
    day = night_end <= ct.time() < halt_a
    return max(1, int(f["day_interval_min" if day else "night_interval_min"]))
