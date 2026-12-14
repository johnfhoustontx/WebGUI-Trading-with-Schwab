"""Server-side sentiment refresher (Task 1.3).

The Tier-2 analog of the page's former ``_bg_loop``: run a **full** refresh
(with sectors) once at startup, then a composite-only refresh every 120 s —
plus a **with-sectors refresh once per RTH hour** (``sectors_due``) so the
sector P/C (a live option-volume ratio, empty premarket) populates after the
open even when the service started premarket. The blocking ``handlers.refresh``
runs in the default executor so the event loop stays responsive. Passed to the
scaffold as ``make_app(scheduler=loop)``; the scaffold runs it once and the
loop+sleep here own the cadence.
"""
import asyncio
import datetime as _dt
import logging
from datetime import time as _time
from zoneinfo import ZoneInfo

from services import _heartbeat
from services.sentiment_svc import handlers, order_flow_consumer
from shared import market_calendar as mc

log = logging.getLogger(__name__)

REFRESH_INTERVAL_SEC = 120
TREND_INTERVAL_SEC = 900   # 15 minutes — directional Market Trend recompute cadence
REGIME_INTERVAL_MIN = 5    # 5 minutes — blended market-regime recompute cadence
ORDER_FLOW_PUBLISH_SEC = 30   # publish cache:sentiment:order_flow at this cadence
BULLBEAR_PUBLISH_SEC = 30     # publish cache:sentiment:bullbear at this cadence
# Closed-tape throttle for that publish. Its OWN knob, not
# _OFFHOURS_INTERVAL_MIN: see bullbear_due for the cost asymmetry. Held well
# under status.py's 600 s staleness threshold, which is all a closed tick
# is for.
BULLBEAR_CLOSED_INTERVAL_MIN = 5

# ── Off-hours refresh gating (P4) ────────────────────────────────────────────
# The 120 s refresh used to run UNCONDITIONALLY 24/7 — ~30-40 proxy→Schwab calls
# (a full backfill + live composite + sector fan-out) every 2 minutes, nights and
# weekends. Gate it like options_svc.periodic_refresh_due: every tick during RTH
# (so the intraday graphs stay live at the 120 s cadence), but only once per
# _OFFHOURS_INTERVAL_MIN slot off-hours/weekends/holidays. The RTH window matches
# the intraday-recording window (handlers._is_rth_now) so the RTH-gated 2-min
# recording keeps firing every cycle while the market is open.
_CT = ZoneInfo("America/Chicago")
_OFFHOURS_INTERVAL_MIN = 15  # off-hours throttle: refresh at most once per 15 min
# The window itself now comes from shared/market_calendar.py (config-driven, and
# NYSE holidays are derived there — no yearly edit).
# The 15:00 CT close is read from the ``market_snapshot`` window,
# whose end is the same regular-session close — so it is config, never a fresh
# literal. ``config/sessions.toml`` drift is caught by
# ``test_config_windows_still_match_the_legacy_constants``.
_, _RTH_END_T = mc.window_bounds("market_snapshot")   # 15:00 CT

# Momentum cascade: one nightly run, ~80 min after the 15:00 CT cash close so the
# day's daily bars are settled at the proxy. See momentum_due.
_MOMENTUM_AT = ((lambda t: (t.hour, t.minute))(mc.slot_times("momentum")["at"]))
# config/sessions.toml [slots.momentum]


def _is_rth(now):
    """Mon-Fri, not a holiday, 08:30 <= t < 15:00 CT, or < the early close on a
    half day (mirrors handlers._is_rth_now).

    **The close is EXCLUSIVE, and that is deliberate** — do NOT simplify this to
    a bare ``mc.is_regular_hours(now)``, which is INCLUSIVE at both ends and would
    widen the gate by the 15:00:00 instant (one extra 2-min composite refresh +
    intraday recording per day). The divergence is pinned minute-by-minute in
    ``shared/tests/test_market_calendar_equivalence.py`` by
    ``test_sentiment_rth_is_one_minute_narrower_than_is_regular_hours`` (and its
    two siblings), which must keep passing after any change here.
    """
    ct = _ct(now)
    return mc.is_regular_hours(now) and ct < _session_close(ct)


def _ct(now):
    """``now`` on the Central clock; a naive ``now`` is Central already."""
    return now.replace(tzinfo=_CT) if now.tzinfo is None else now.astimezone(_CT)


def _session_close(ct):
    """The close of ``ct``'s session: 15:00 CT (the ``market_snapshot`` window's
    end, exclusive), or the early close on a half day. Until 2026-11-30 this
    gate read 15:00 on a half day too, so on 2026-11-27 the composite and the
    trend were recorded for three hours after the noon close."""
    regular = _dt.datetime.combine(ct.date(), _RTH_END_T, tzinfo=_CT)
    return min(regular, mc.session_close_on(ct.date()))


def live_window(now) -> bool:
    """True from the pre-market start (03:00 Central, ``[day_phases]
    premarket_start`` in ``config/sessions.toml``) on a trading day until that
    session's close: the hours in which the composite is scored from live
    quotes. Outside it the closing reading is held - see
    ``handlers._held_composite``.

    Not from midnight, as it was until 2026-12-14: overnight Schwab leaves a
    stock's ``lastPrice`` at the evening's last trade until about 02:30, so the
    sector funds were scored on frozen prices as if they were live (measured on
    the nights of 2026-12-06 and 2026-12-13)."""
    ct = _ct(now)
    return (mc.is_trading_day(ct.date()) and ct.time() >= mc.day_phase_bounds()[0]
            and ct < _session_close(ct))


def last_session(now) -> str:
    """ISO date of the most recent session that has closed."""
    ct = _ct(now)
    d = ct.date()
    if mc.is_trading_day(d) and ct >= _session_close(ct):
        return d.isoformat()
    return mc.prev_trading_day(d).isoformat()


def refresh_interval_sec(now) -> int:
    """Seconds until the next composite refresh is due at ``now``."""
    return (REFRESH_INTERVAL_SEC if _is_rth(now)
            else _OFFHOURS_INTERVAL_MIN * 60)


def refresh_due(now, last_slot):
    """(should_refresh, slot) for the periodic sentiment refresh.

    ``now`` is a CT-aware datetime. During RTH → always True (refresh every tick,
    keeping the intraday graphs live at the 120 s cadence), ``last_slot``
    unchanged. Off-hours/weekends/holidays → True at most once per
    _OFFHOURS_INTERVAL_MIN slot (the first off-hours tick still refreshes, then it
    throttles). Pure so the gate is unit-testable; the loop owns the clock."""
    if _is_rth(now):
        return (True, last_slot)
    slot = (now.date().isoformat(), now.hour, now.minute // _OFFHOURS_INTERVAL_MIN)
    return (slot != last_slot, slot)


def bullbear_due(now, last_slot):
    """(should_publish, slot) — the gate on the Bull/Bear live day-move publish.

    Gated on whether the TAPE IS OPEN, not on RTH, and deliberately NOT delegating
    to ``refresh_due``. The reason to throttle is cost, and these two pollers'
    costs are ~35x apart: ``_OFFHOURS_INTERVAL_MIN`` was sized for the 120 s
    composite refresh at 30-40 proxy->Schwab calls a run (its justification is the
    "Off-hours refresh gating (P4)" comment at the top of this module), where this
    one costs a single batched ``/quotes``. So the two want the same answer during
    RTH and different answers outside it, and sharing a gate would be a false
    economy dressed as drift protection.

    Concretely: extended hours are live (``config/sessions.toml``,
    ``extended_hours_from = 2026-08-17``), and a 15-minute off-hours gate would
    leave the Today column that stale right through GTH and curb — the sessions a
    reader most wants current. Every OPEN session therefore publishes on every
    tick; only a genuinely closed tape throttles.

    ``BULLBEAR_CLOSED_INTERVAL_MIN`` can be generous because a closed tick buys
    almost nothing: the quotes are frozen, so the payload is byte-identical and
    ``cache_set(skip_unchanged=True)`` drops it without a version bump. What it
    does buy is the ``{key}:ts`` freshness stamp, and session-open latency is
    unaffected — the gate flips on the next 30 s tick whatever the slot says.

    Pure so the gate is unit-testable; the loop owns the clock."""
    if mc.session_at(now) is not mc.Session.CLOSED:
        return (True, last_slot)
    slot = (now.date().isoformat(), now.hour,
            now.minute // BULLBEAR_CLOSED_INTERVAL_MIN)
    return (slot != last_slot, slot)


# Minute past each RTH hour at which the sector/industry recompute fires. NOT
# the hour's first tick: that burst is ~80 NTM /chains calls (11 sectors plus
# every industry ETF), and at :00 it landed on options_svc's :00 rescan, hourly
# paper cycle and market snapshot. Measured 2026-09-16 from the proxy access
# log, the shared 5 req/s budget halved the 1-min GEX poll's fetch rate and it
# overran its slot at 09:01, 11:01, 12:01, 13:01 and 14:03 (and 08:31 at the
# open). :38 sits between the :30 and :45 rescans (each ~3 min of fetches), after
# the :30 snapshot, and still inside the last RTH hour (14:38).
SECTORS_MINUTE = 38


def sectors_due(now, last_slot):
    """(should_refresh_sectors, slot) — hourly RTH sector-fan-out recompute.

    The sector view (quotes/trends/**P/C**/RRG) used to be computed ONLY at
    service startup + the manual Refresh button. A premarket start (the normal
    morning routine) meant every ETF's chain had zero option volume, so
    ``pcr_from_chain`` returned None for all 11 sectors and the P/C column
    stayed BLANK all day (2026-07-09). Fire once per RTH hour, on the first tick
    at/after ``SECTORS_MINUTE`` past it (08:38 is the first), which heals the
    blank and keeps P/C (a live volume ratio) current. Each fire is ~80 option
    chains plus the price histories behind the trends — see ``SECTORS_MINUTE``
    for why it is kept off the top of the hour. A tick before the minute leaves
    ``last_slot`` unchanged, as does any tick that is not due."""
    if not _is_rth(now) or now.minute < SECTORS_MINUTE:
        return (False, last_slot)
    slot = (now.date().isoformat(), now.hour)
    return (slot != last_slot, slot)


def momentum_due(now, last_session):
    """(should_run, session) — the ONE nightly momentum slot.

    Nightly, not on the 120 s tick: daily bars change once a day, so
    recomputing ~390 regressions every two minutes would be pure waste and
    would load the proxy during RTH for no signal. Fires at/after
    _MOMENTUM_AT on a trading day, once per session date — ``last_session``
    is the sentinel, so a late start still catches the day and a restart
    cannot re-run it. Pure; the caller owns the clock.

    The trading-day test comes from ``shared.market_calendar`` (holidays are
    DERIVED there, so this stays correct past 2027 with no yearly edit) — it
    replaced a local ``_HOLIDAYS`` copy during the calendar consolidation."""
    if not mc.is_trading_day(now.date()):
        return (False, last_session)
    if now.time() < _time(*_MOMENTUM_AT):
        return (False, last_session)
    session = now.date().isoformat()
    return (session != last_session, session)


def regime_due(now, last_slot):
    """(should_recompute, slot) — the 5-min RTH gate for the blended market regime.

    Its OWN slot, deliberately NOT a speedup of the 15-min trend recompute: 5-min
    bars only finalize every 5 minutes, so sampling faster just re-reads an
    unfinished bar. RTH only — off-hours the last committed regime PERSISTS (its
    ``as_of`` shows the age) rather than being recomputed on stale bars, so
    ``last_slot`` passes through unchanged. Mirrors ``sectors_due``: pure, the
    caller owns the clock and holds the slot.

    The gate is polled from the 120 s refresh, so a 5-min slot actually fires
    within <=2 min of its boundary — accepted in the design (the one place where
    latency is expensive, crisis onset, has its own per-refresh fast path in
    ``handlers.run_crisis_check``)."""
    if not _is_rth(now):
        return (False, last_slot)
    slot = (now.date().isoformat(), now.hour, now.minute // REGIME_INTERVAL_MIN)
    return (slot != last_slot, slot)


def _market_now():
    return _dt.datetime.now(_CT)


def trend_due(now, last):
    """True when the 15-min directional-trend recompute is due.

    ``last`` is the monotonic timestamp of the last recompute (None on cold
    start). Pure so the gate is unit-testable; the refresh path owns the clock."""
    return last is None or (now - last) >= TREND_INTERVAL_SEC


async def loop(bus):
    """Full refresh (with sectors) once, then a GATED composite-only refresh.

    Mirrors the page's former ``_bg_loop`` but throttles off-hours: the 120 s
    refresh runs every tick during RTH (keeping the intraday graphs live) and at
    most once per _OFFHOURS_INTERVAL_MIN slot off-hours/weekends (see
    ``refresh_due``) — cutting the round-the-clock ~30-40-proxy-call churn. The
    30-day history backfill is additionally cached once per session-day inside
    ``handlers.refresh`` (see ``handlers._load_snapshots_cached``), so even an
    RTH tick no longer re-fetches ~6 months of history + rescores 35 days. Runs
    the BLOCKING refresh in an executor so the event loop stays responsive.
    """
    loop_ = asyncio.get_event_loop()
    await loop_.run_in_executor(None, handlers.refresh, bus, True)
    # One-shot rotation refresh at startup so the (manual-refresh-only) Sector
    # Rotation page has data on first load. Guarded so a failure can't kill the
    # loop; NOT polled (rotation is static-ish).
    try:
        await loop_.run_in_executor(None, handlers.refresh_rotation, bus)
    except Exception:  # noqa: BLE001
        pass

    # Streaming aggressor order-flow (aggression axis input). Start the blocking
    # SSE consumer on a daemon thread + a ~30 s publish task, both guarded so a
    # consumer/publish failure can NEVER break the main refresh loop below.
    of_stop = None
    of_opt_stop = None
    of_task = None
    bb_task = None
    try:
        # Created FIRST: start_consumer is the statement that can realistically
        # raise here, and the map has nothing to do with order-flow — it must not
        # lose its publish loop because a streaming consumer failed to start.
        bb_task = asyncio.create_task(_bullbear_publish_loop(bus, loop_))
        of_stop = order_flow_consumer.start_consumer(bus)
        of_opt_stop = order_flow_consumer.start_option_consumer(bus)
        of_task = asyncio.create_task(_order_flow_publish_loop(bus, loop_))
    except Exception:  # noqa: BLE001 — order-flow is best-effort; refresh must go on.
        log.exception("order-flow consumer failed to start")

    last_slot = None       # off-hours throttle slot (see refresh_due)
    sectors_slot = None    # hourly RTH sector-recompute slot (see sectors_due)
    momentum_slot = None   # nightly momentum session sentinel (see momentum_due)
    try:
        while True:
            await asyncio.sleep(REFRESH_INTERVAL_SEC)
            _heartbeat.tick()
            now = _market_now()
            # The nightly momentum slot is checked BEFORE the off-hours refresh
            # throttle — it fires after the close, when refresh_due is mostly
            # saying "not yet", and it must not be gated behind that.
            momentum, momentum_slot = momentum_due(now, momentum_slot)
            if momentum:
                try:
                    await loop_.run_in_executor(None, handlers.refresh_momentum, bus)
                except Exception:  # noqa: BLE001 — never let the scheduler die.
                    log.exception("momentum slot failed")
            due, last_slot = refresh_due(now, last_slot)
            if not due:
                continue
            # Hourly RTH sector recompute rides the same tick: with_sectors=True
            # once per RTH hour so the P/C column (live option-volume ratio)
            # populates after the open even when the service started premarket.
            with_sectors, sectors_slot = sectors_due(now, sectors_slot)
            try:
                await loop_.run_in_executor(None, handlers.refresh, bus, with_sectors)
            except Exception:  # noqa: BLE001 — never let the scheduler die.
                pass
    finally:
        if of_stop is not None:
            of_stop.set()
        if of_opt_stop is not None:
            of_opt_stop.set()
        if of_task is not None:
            of_task.cancel()
        if bb_task is not None:
            bb_task.cancel()


async def _bullbear_publish_loop(bus, loop_):
    """Publish ``cache:sentiment:bullbear`` every ~30 s off the event loop.

    Its own loop, like the order-flow one, so a publish failure can never break
    the composite refresh cadence — and so the map's fast cadence is not gated
    behind the 120 s composite tick."""
    slot = None
    while True:
        await asyncio.sleep(BULLBEAR_PUBLISH_SEC)
        due, slot = bullbear_due(_market_now(), slot)
        if not due:
            continue
        try:
            await loop_.run_in_executor(None, handlers.publish_bullbear, bus)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 — best-effort publish.
            log.debug("bullbear publish tick failed", exc_info=True)


async def _order_flow_publish_loop(bus, loop_):
    """Publish ``cache:sentiment:order_flow`` every ~30 s off the event loop.

    Fully isolated from the main refresh loop — any publish failure is swallowed
    (``order_flow_consumer.publish`` is itself defensive) so streaming order-flow
    can never break the composite refresh cadence."""
    while True:
        await asyncio.sleep(ORDER_FLOW_PUBLISH_SEC)
        try:
            await loop_.run_in_executor(None, order_flow_consumer.publish, bus)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 — best-effort publish.
            log.debug("order-flow publish tick failed", exc_info=True)
