"""Server-side options auto-scan scheduler (Task 2.4).

The Tier-2 analog of the page's former ``_autoscan_loop`` in
``webgui/pages/options/scanner.py``. The schedule helpers (constants +
``_is_trading_day``/``_is_market_hours``/``_slot_key``/``autoscan_due``/
``_market_now``) are ported VERBATIM from that page — replicated here (not
imported from the legacy ``scanner`` CLI) to avoid dragging its heavy import
chain — and the cross-app module-name collisions — in.

Cadence: check the current slot every 30 s and run at most one rescan per
trading-day 15-min slot within the 08:00–15:15 CT window. Passed to the
scaffold as ``make_app(scheduler=loop)``; the scaffold runs it once and the
loop+sleep here own the cadence. The BLOCKING rescan runs in the default
executor so the event loop stays responsive.
"""
import asyncio
import logging
from datetime import timedelta
from zoneinfo import ZoneInfo

from services import _heartbeat
from services.options_svc import live_order_handlers as fill_watch  # the live orders' fill watch
from services.options_svc import compute, finder_public, flow_stream, handlers, ledger_live, model_health, range_live, scalp_call, scalp_fetch, scalp_grade, scalp_intraday_call, scalp_intraday_grade, scalp_intraday_study, scalp_prob_fit, scalp_study
from shared import feeds_config as _feeds_config
from shared import market_calendar as mc
from shared import paper_limits as _paper_limits
from shared import scalp_config
from shared import trade_mgmt as _trade_mgmt
from shared.market_calendar import is_trading_day as _cal_is_trading_day

log = logging.getLogger(__name__)

# ── Schedule logic (ported verbatim from scanner.py) ───────────────────────
_CT = ZoneInfo("America/Chicago")
# The 08:00–15:15 CT auto-scan window now lives in config/sessions.toml as the
# named ``scan`` window (see shared/market_calendar.py); the former
# ``_SCAN_START``/``_SCAN_END`` tuples are gone.
# NYSE full-closure holidays come from shared/market_calendar.py (derived, not
# a literal — no yearly edit). Everything here goes through the year-general
# ``is_trading_day`` predicate; the module's former bounded 2026-27 ``HOLIDAYS``
# set is gone, so ``active_session_date`` can no longer disagree with
# ``_is_trading_day`` about a 2028 holiday.


def _is_trading_day(now):
    return _cal_is_trading_day(now.date())


def _is_market_hours(now):
    """True inside the ``scan`` window (08:00–15:15 CT, INCLUSIVE both ends).

    ``mc.in_window`` also gates on the trading day, which the former literal
    comparison did not — harmless, because every caller already ANDs this with
    ``_is_trading_day``. The name and signature are kept: ``compute.py`` and
    several call sites below reference it directly."""
    return mc.in_window("scan", now)


def _slot_key(now):
    return (now.date().isoformat(), now.hour, now.minute // 15)


def autoscan_due(now, last_slot):
    """(should_scan, slot_key): True at most once per 15-min slot, only on a
    trading day within the 08:00–15:15 CT window.

    A slot's scan starts ``windows.scan.offset_min`` minutes after its quarter
    hour (config/sessions.toml; 2 as shipped, so 09:02, 09:17, ...). The slots
    are the same ones, each started late: the clock is read ``offset`` minutes
    back, so the window and the slot key both belong to the slot's own quarter
    hour and the day holds the same number of scans whatever the offset.

    Why: Schwab's "429 Too Many Requests" fall in the first minute after the
    hour and half hour and almost never at :15 or :45, although the scan's
    burst is the same at every quarter hour (measured 2026-10-02: 4,944
    requests in the first two minutes of the twelve hour/half-hour scans, 5,051
    in the twelve quarter scans, all 41 refusals in the first group). A refusal
    there costs the one-minute collector its chains for that minute."""
    nominal = now - timedelta(minutes=mc.scan_offset_min())
    if not (_is_trading_day(nominal) and _is_market_hours(nominal)):
        return (False, last_slot)
    slot = _slot_key(nominal)
    return (slot != last_slot, slot)


def _market_now():
    import datetime as _dt
    return _dt.datetime.now(_CT)


# ── GEX history-collection cadence (mirrors options-scanner/gex_collector.py) ─
# The options service is now the Tier-2 owner of intraday GEX history collection
# (the standalone gex_collector.py window was fragile — when it died, the Gamma
# heatmap froze at the first snapshots).
#
# The WINDOW is now the named ``collection`` window in config/sessions.toml (see
# shared/market_calendar.py). ``_GEX_START``/``_GEX_STOP`` survive only as the
# (hour, minute) form ``compute._gex_next_scan`` unpacks — DERIVED from that one
# source rather than re-stated as literals, so the two can no longer drift.
# They are resolved at import (a window edit needs a service restart, as it
# always has). The ``eth_start`` widening is deliberately NOT applied here: it is
# per-symbol, and this is the service-wide slot gate.
#
# The INTERVAL is a cadence, not a window, so it stays a local literal mirroring
# gex_collector.POLL_INTERVAL_MIN (pinned by test_gex_interval_mirrors_collector).
_gex_start_t, _gex_stop_t = mc.window_bounds("collection")
_GEX_START = (_gex_start_t.hour, _gex_start_t.minute)
_GEX_STOP = (_gex_stop_t.hour, _gex_stop_t.minute)
_GEX_INTERVAL_MIN = 1    # gex_collector.POLL_INTERVAL_MIN


def _in_gex_window(now):
    """True inside the WIDEST collection window a symbol could be due in.

    ``eth_eligible=True`` because this is the service-wide SLOT gate: it decides
    whether a tick fires at all, so it must not exclude the 06:30–08:00 CT GTH
    stretch that ETH-eligible symbols collect in. Which SYMBOLS that tick
    actually polls is decided in ``compute.collect_gex_snapshots`` — polling the
    full ~45-name universe through GTH would burn ~4,050 calls/day on symbols
    that are not quoting.

    Inert before ``mc.activation_date()``: until then ``in_collection_window``
    ignores ``eth_eligible`` entirely and this is the legacy 08:00–15:20 CT
    window (stop EXCLUSIVE), byte-for-byte.

    ``mc.in_collection_window`` also gates on the trading day, which the bare
    tuple comparison did not — harmless, since ``gex_due`` already ANDs this
    with ``_is_trading_day``."""
    return mc.in_collection_window(now, eth_eligible=True)


# ── Gamma display persistence (the last session shows until the next one starts) ─
# The Gamma charts show the most-recent-available session 24/7 — the by-strike
# charts come from the live chain and the heatmap from the ACTIVE SESSION DATE, so
# both stay visible PRE- and POST-market (there is no overnight blanking):
#   • weekday after close → today's data persists through the night;
#   • Fri/holiday-eve → persists through the weekend/holiday;
#   • premarket (before the 08:00 CT collection start) → the PRIOR session shows,
#     then today's data takes over once its first snapshots land.
def _prev_trading_day(d):
    """Most recent trading day strictly before date ``d`` (skips weekends/holidays)."""
    import datetime as _dtmod
    d = d - _dtmod.timedelta(days=1)
    while not _cal_is_trading_day(d):
        d -= _dtmod.timedelta(days=1)
    return d


def active_session_date(now=None):
    """The trading day whose Gamma data should be displayed now: today once
    collection has started (>= 08:00 CT on a trading day), else the most recent
    prior trading day.

    Drives heatmap persistence so the display shows the last completed session
    PRE- and POST-market: Friday's data stays shown all weekend, and on a trading
    day BEFORE 08:00 CT (premarket) the prior session shows until today's snapshots
    begin — at which point today's data takes over.

    The pivot is ``mc.session_flip_time()`` (the named ``session_flip`` window),
    NOT the collection start. They happen to be the same 08:00 CT today, but they
    are held apart on purpose: widening GTH collection to 06:30 for ETH-eligible
    symbols must NOT drag the display flip with it, or the Gamma page would swap
    to a near-empty "today" two hours early for every symbol. See hazard H2 in
    the ETH design doc, pinned by
    ``test_session_flip_is_independent_of_collection_start``."""
    now = now or _market_now()
    d = now.date()
    is_td = _cal_is_trading_day(d)
    flip = mc.session_flip_time()
    if is_td and (now.hour, now.minute) >= (flip.hour, flip.minute):
        return d
    return _prev_trading_day(d)


def _gex_slot_key(now):
    return (now.date().isoformat(), now.hour, now.minute // _GEX_INTERVAL_MIN)


def gex_due(now, last_slot):
    """(should_collect, slot): True at most once per 1-min slot, only on a
    trading day within the GEX-collection window (08:00–15:20 CT; from the
    activation date the start widens to 06:30 so the GTH session can be
    collected for ETH-eligible symbols). Mirrors ``autoscan_due`` on the
    gex_collector cadence/window.

    The widening is a SLOT gate only — the per-symbol restriction lives in
    ``compute.collect_gex_snapshots``."""
    if not equity_gex_open(now):
        return (False, last_slot)
    slot = _gex_slot_key(now)
    return (slot != last_slot, slot)


def equity_gex_open(now) -> bool:
    """True while the equity collection runs (``gex_due``'s gate). Its branch
    then publishes the matrix and refreshes the Gamma snapshot every minute, so
    the futures branch leaves both to it (``handlers.collect_futures_gex``)."""
    return bool(_is_trading_day(now) and _in_gex_window(now))


def _futures_slot_key(now, interval):
    """The clock-aligned slot of ``now`` at ``interval`` minutes (:00, :05, ...
    at 5). The interval is in the key, so the switch between cadences opens a
    new slot rather than reusing one."""
    return (now.date().isoformat(), (now.hour * 60 + now.minute) // interval,
            interval)


def futures_gex_due(now, last_slot):
    """(should_collect, slot) for the /ES and /NQ gamma poll: False while
    ``config/feeds.toml [futures] gamma`` is ``off`` or Globex is shut
    (``mc.in_futures_window``: the daily halt, the weekend, a holiday). Else
    True at most once per ``mc.futures_interval_min(now)``-minute slot, aligned
    to the clock: every minute 07:00-16:00 CT, every five minutes at night.

    Beside ``gex_due``, never inside it: the equity collection's window, slot
    and symbols are not touched by the futures switch."""
    if _feeds_config.futures_gamma() == "off" or not mc.in_futures_window(now):
        return (False, last_slot)
    slot = _futures_slot_key(now, mc.futures_interval_min(now))
    return (slot != last_slot, slot)


# ── Captured-signal auto-manage cadence ─────────────────────────────────────
# The OPEN captured signals (signals.db) are repriced, break-even-armed, and
# auto-closed every 5 min within market hours (trading days only), gated by the
# Settings auto-close toggle (read in the loop, default ON). A captured signal's
# stops don't need sub-minute reaction and the cycle fetches up to ~45 chains, so
# 5 min balances freshness vs Schwab-API cost (``_CAPTURED_MANAGE_INTERVAL_MIN`` is the lever).
_CAPTURED_MANAGE_INTERVAL_MIN = 5


def _captured_manage_slot_key(now):
    return (now.date().isoformat(), now.hour, now.minute // _CAPTURED_MANAGE_INTERVAL_MIN)


def captured_manage_due(now, last_slot):
    """(should_manage, slot): True at most once per 5-min slot, only on a trading
    day within the 08:00–15:15 CT window. Drives the captured auto-manage cycle
    (break-even trailing + auto-close); the loop ALSO gates it on the auto-close
    toggle."""
    if not (_is_trading_day(now) and _is_market_hours(now)):
        return (False, last_slot)
    slot = _captured_manage_slot_key(now)
    return (slot != last_slot, slot)


# ── The posted trade ideas' marks ([idea_trades] mark_interval_min) ─────────
# Minutes of the hour in which the idea cycle fetches no chain. Every service
# shares the proxy's 5 requests a second: the autoscan starts offset_min (2 as
# shipped) minutes after each quarter hour and fetches for about two minutes,
# which the burst below covers as that minute and the three after it (:02-:05,
# :17-:20, :32-:35, :47-:50 at the shipped offset), and Schwab refuses calls
# (429) in the first minute after the hour and the half hour (:00, :30) whatever
# the rate (root CLAUDE.md, "Every service shares the proxy's 5 requests a
# second"). The burst minutes follow the configured offset, read per tick the
# way ``autoscan_due`` reads it, so moving the scan moves them too. A slot that
# lands in one marks at its first clear minute; a slot with none is skipped and
# the next slot catches up - a mark a minute or two late is fine.
_SCAN_BURST_MINUTES = 4          # the scan's start minute and the three after it
_REFUSED_MINUTES = (0, 30)       # the first minute after the hour and half hour


def idea_mark_forbidden_minutes(offset_min=None) -> frozenset:
    """The minutes of the hour the idea cycle keeps clear of, for an autoscan that
    starts ``offset_min`` minutes after each quarter hour (the configured
    ``windows.scan.offset_min`` when not given)."""
    offset = mc.scan_offset_min() if offset_min is None else int(offset_min)
    burst = {(q + offset + k) % 60 for q in (0, 15, 30, 45)
             for k in range(_SCAN_BURST_MINUTES)}
    return frozenset(burst | set(_REFUSED_MINUTES))


#: The set at import, for readers that want a value; the gate re-reads the offset.
IDEA_MARK_FORBIDDEN_MINUTES = idea_mark_forbidden_minutes()


def idea_marks_due(now, last_slot, interval_min):
    """(should_mark, slot): True at most once per ``interval_min``-minute slot, on a
    trading day inside the session (08:30 CT to the day's close, 15:00 or a half
    day's early close: ``mc.is_session_open``), never in a forbidden minute
    (``idea_mark_forbidden_minutes``). A tick that does not fire hands back
    ``last_slot`` unchanged, so the slot is still open at its next clear minute."""
    if not mc.is_session_open(now) or now.minute in idea_mark_forbidden_minutes():
        return (False, last_slot)
    step = max(1, int(interval_min))
    slot = (now.date().isoformat(), (now.hour * 60 + now.minute) // step)
    return (slot != last_slot, slot)


# ── Tracked structures: the manage cadence ──────────────────────────────────
# The structures the scanner records to be MEASURED (``tracked.py``) are marked,
# exited and settled on a slower clock than the captured signals, offset off the
# quarter hour so their chain fetches stay clear of the autoscan's
# (config/trade_mgmt.toml [tracked]: every 15 minutes at :10, :25, :40, :55).
# A slot fires only inside its first minutes: a service that starts mid-slot
# waits for the next one rather than fetching on top of whatever is running.
_TRACKED_GRACE_MIN = 4


def tracked_manage_due(now, last_slot):
    """(should_manage, slot): True at most once per tracked slot, only on a
    trading day inside the scan window and within the slot's first minutes."""
    if not (_is_trading_day(now) and _is_market_hours(now)):
        return (False, last_slot)
    cfg = _trade_mgmt.tracked()
    interval = cfg["mark_interval_min"]
    since = now.hour * 60 + now.minute - cfg["mark_offset_min"]
    if since < 0 or since % interval >= min(_TRACKED_GRACE_MIN, interval):
        return (False, last_slot)
    slot = (now.date().isoformat(), since // interval)
    return (slot != last_slot, slot)


# ── Manual Paper Portfolio hourly entry+manage cadence ──────────────────────
# The MANUAL Paper Portfolio (the user's own paper account) runs its entry cycle
# (open new paper trades from the current captured signals) + manage cycle
# (reprice open positions + auto-close target/stop hits) once at the TOP OF THE
# HOUR, 09:00–14:00 CT — the last run at 14:00 (2pm), with NO run at 15:00 (3pm)
# when the regular session closes. On a half day no hour at or after the early
# close runs (12:00 CT: the last run is 11:00). Trading days only. This REPLACED the manual
# account's former 5-min manage cadence. Each hour fires ONCE within a grace
# window (mirrors analyze_slot_due) so a missed 30 s tick / mid-window service
# start still fires without backfilling a long-stale hour.
_PAPER_HOURS = (9, 10, 11, 12, 13, 14)   # CT top-of-hour run hours (no 15:00)
_PAPER_GRACE_MIN = 20  # fire within this many minutes of the top of the hour, else skip


def paper_cycle_due(now, ran_slots):
    """The CT hour whose manual Paper Portfolio entry+manage cycle is due now, or None.

    Fires each listed hour (09:00–14:00 CT) ONCE per trading day, when
    ``:00 <= now < :00 + grace`` and that ``(date, hour)`` isn't already in
    ``ran_slots``. The caller records the returned ``(date, hour)`` so it won't
    refire. Mirrors ``analyze_slot_due`` — the grace window tolerates a missed
    tick / mid-window start without backfilling a long-stale hour. An hour at
    or after the day's close (``mc.session_close_on``: a half day's early close)
    never fires: its entries and exits would trade a closed market's quotes."""
    if not _is_trading_day(now):
        return None
    import datetime as _dt
    day = now.date().isoformat()
    close = mc.session_close_on(now.date())
    if now.tzinfo is None:              # a naive clock is Central
        close = close.replace(tzinfo=None)
    for h in _PAPER_HOURS:
        if (day, h) in ran_slots:
            continue
        target = now.replace(hour=h, minute=0, second=0, microsecond=0)
        if target >= close:
            continue
        if target <= now < target + _dt.timedelta(minutes=_PAPER_GRACE_MIN):
            return h
    return None


# ── Paper expiry settlement (see config/sessions.toml [slots.paper_settle]) ──
# The hourly cycle above stops at 14:00 CT and an option settles at the 15:00 CT
# close, so nothing could settle a paper position on its own expiry day: it
# waited for the next trading morning and (until 2026-10-03) was then settled
# against THAT morning's quote (audit AC-02). This slot runs a settle-ONLY pass
# over the Account and the Ledger a few minutes after the close - no entry, no
# reprice, no exit rule, since an after-close option quote is not a market.
# Each slot is a time AFTER THE REGULAR CLOSE, and it moves with the day's actual
# close: on a half day "15:05" fires at 12:05 (the same five minutes after the
# early close), with the same grace.
_SETTLE_SLOTS = {k: (t.hour, t.minute)
                 for k, t in mc.slot_times("paper_settle").items()}
_SETTLE_GRACE_MIN = mc.slot_grace_min("paper_settle")


def paper_settle_due(now, ran_slots):
    """Name of the paper expiry-settlement slot due now, or None.

    Once per trading day when ``target <= now < target + grace`` and that
    ``(date, slot)`` is not already in ``ran_slots``; the caller records it.
    The grace is long on purpose: a settlement is the same answer at 15:05 and
    at 16:30, so a service restarted after the close should still run it rather
    than leave the day's expiries for the morning. Mirrors ``income_slot_due``.

    On a half day each slot is shifted by however much earlier the day closes
    (``mc.session_close_on`` against ``mc.regular_close_on``), so the pass runs
    just after the early close, when the day's expiries are due."""
    if not _is_trading_day(now):
        return None
    import datetime as _dt
    day = now.date().isoformat()
    shift = mc.session_close_on(now.date()) - mc.regular_close_on(now.date())
    for name, (h, m) in _SETTLE_SLOTS.items():
        if (day, name) in ran_slots:
            continue
        target = now.replace(hour=h, minute=m, second=0, microsecond=0) + shift
        if target <= now < target + _dt.timedelta(minutes=_SETTLE_GRACE_MIN):
            return name
    return None


# ── Per-tick refresh gating (matrix live spots + GEX status) ────────────────
# refresh_matrix_spots (a proxy quotes call) and publish_gex_status (a
# SQLite read + cache write) used to run on EVERY 30 s tick, 24/7 — making proxy
# calls + DB opens + Redis writes all night and all weekend with no browser open.
# Gate them: every tick during market hours (their natural ~30 s cadence), but
# only once per _OFFHOURS_INTERVAL_MIN slot off-hours/weekends/holidays — enough
# to keep the live spots/status current for a service started off-hours, without the
# round-the-clock churn.
_OFFHOURS_INTERVAL_MIN = 5


def periodic_refresh_due(now, last_slot):
    """(should_refresh, slot) for the per-tick matrix-spot + GEX-status refreshes.

    Trading day within market hours → always True (refresh every tick), slot
    unchanged. Otherwise → True at most once per _OFFHOURS_INTERVAL_MIN-minute
    slot (so the first off-hours tick still refreshes, then throttles)."""
    if _is_trading_day(now) and _is_market_hours(now):
        return (True, last_slot)
    slot = (now.date().isoformat(), now.hour, now.minute // _OFFHOURS_INTERVAL_MIN)
    return (slot != last_slot, slot)


# ── The public site's trade idea results ([site] refresh_min) ───────────────
def site_results_due(now, last_slot, interval_min):
    """(should_refresh, slot): once per ``interval_min``-minute slot on a trading
    day inside the scan window (08:00-15:15 CT), which also covers the 15:05
    expiry-day settlement. The refresh is one batched stock-quote call."""
    if not (_is_trading_day(now) and _is_market_hours(now)):
        return (False, last_slot)
    step = max(1, int(interval_min))
    slot = (now.date().isoformat(), (now.hour * 60 + now.minute) // step)
    return (slot != last_slot, slot)


def site_live_due(now, last_slot, interval_sec):
    """(should_run, slot): once per ``interval_sec``-second slot in the REGULAR
    session only, to the day's actual close (the Paper Ledger's live marks exist
    only then; ``mc.is_session_open``). 0 is off. The pass fetches nothing: it
    re-reads the Ledger and its live marks."""
    step = int(interval_sec or 0)
    if step <= 0 or not mc.is_session_open(now):
        return (False, last_slot)
    slot = (now.date().isoformat(), (now.hour * 3600 + now.minute * 60 + now.second) // step)
    return (slot != last_slot, slot)


# ── Scheduled $SPX/SPY/QQQ Gamma Analyze (Claude briefing) cadence ──────────
# The Gamma Analyze button is ALSO auto-run at four fixed points on each trading
# day so the day's index dealer-positioning briefings are generated unattended (in
# addition to ad-hoc button use). Times are in CT (this module's clock); the ET
# reference is in the comment. Each slot fires ONCE per day, within a grace window
# after its target — so a missed 30 s tick or a mid-window service start still fires
# it, but a long-late start does NOT backfill a stale slot.
# From config/sessions.toml [slots.analyze] — each firing is a PAID Claude call,
# so the schedule is an operator control, not a code constant.
_ANALYZE_SLOTS = {k: (t.hour, t.minute) for k, t in mc.slot_times("analyze").items()}
_ANALYZE_GRACE_MIN = mc.slot_grace_min("analyze")  # fire within this many min, else skip


def analyze_slot_due(now, ran_slots):
    """Name of the scheduled-analyze slot due now, or None.

    Fires each slot ONCE per trading day, when ``target <= now < target + grace`` and
    that ``(date, slot)`` isn't already in ``ran_slots``. The grace window tolerates a
    missed tick / mid-window service start without backfilling a long-stale slot. The
    caller records the returned ``(date, slot)`` in ``ran_slots`` so it won't refire."""
    if not _is_trading_day(now):
        return None
    import datetime as _dt
    day = now.date().isoformat()
    for name, (h, m) in _ANALYZE_SLOTS.items():
        if (day, name) in ran_slots:
            continue
        target = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if target <= now < target + _dt.timedelta(minutes=_ANALYZE_GRACE_MIN):
            return name
    return None


# ── Scheduled "trades needing action" digest cadence (10/1/3 CT) ────────────
# A thrice-daily push (Telegram/Discord) summarizing open trades that need a
# human decision. Times are CT (this module's clock). Each slot fires ONCE per
# trading day within a grace window (mirrors analyze_slot_due) so a missed 30 s
# tick / mid-window start still fires it without backfilling a long-stale slot.
# From config/sessions.toml [slots.action_alert] — how often the phone buzzes.
_ACTION_ALERT_SLOTS = {k: (t.hour, t.minute)
                       for k, t in mc.slot_times("action_alert").items()}
_ACTION_ALERT_GRACE_MIN = mc.slot_grace_min("action_alert")


def action_alert_due(now, ran_slots):
    """Name of the action-alert slot due now, or None.

    Fires each slot ONCE per trading day when ``target <= now < target + grace``
    and that ``(date, slot)`` isn't already in ``ran_slots``. The caller records
    the returned ``(date, slot)`` so it won't refire. Mirrors ``analyze_slot_due``."""
    if not _is_trading_day(now):
        return None
    import datetime as _dt
    day = now.date().isoformat()
    for name, (h, m) in _ACTION_ALERT_SLOTS.items():
        if (day, name) in ran_slots:
            continue
        target = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if target <= now < target + _dt.timedelta(minutes=_ACTION_ALERT_GRACE_MIN):
            return name
    return None


# ── Income-window scan cadence (see config/sessions.toml [slots.income]) ────
# ONE pass a day, by design. A 30-45 DTE candidate does not meaningfully
# re-rank inside fifteen minutes, so putting this on the autoscan's cadence
# would change nothing in the ranking and cost ~690 extra /chains calls a day
# against ~23 — the single largest lever on this service's Schwab budget.
# Mirrors analyze_slot_due / action_alert_due: each slot fires once per trading
# day inside the grace window, never backfilling a long-stale one.
_INCOME_SLOTS = {k: (t.hour, t.minute)
                 for k, t in mc.slot_times("income").items()}
_INCOME_GRACE_MIN = mc.slot_grace_min("income")


# The public Strategy Finder's morning warm-up ([slots.finder_public]): queues
# the [warm] symbols from config/finder_public.toml onto cmd:finder_public, so
# the page's default symbol has a fresh result. Queued, not scanned here: the
# worker applies the same window, budget and cache rules as to a visitor.
_FINDER_WARM_SLOTS = {k: (t.hour, t.minute)
                      for k, t in mc.slot_times("finder_public").items()}
_FINDER_WARM_GRACE_MIN = mc.slot_grace_min("finder_public")


def finder_warm_due(now, ran_slots):
    """Name of the public-Finder warm-up slot due now, or None. Once per trading
    day inside the grace window; mirrors ``income_slot_due``."""
    if not _is_trading_day(now):
        return None
    import datetime as _dt
    day = now.date().isoformat()
    for name, (h, m) in _FINDER_WARM_SLOTS.items():
        if (day, name) in ran_slots:
            continue
        target = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if target <= now < target + _dt.timedelta(minutes=_FINDER_WARM_GRACE_MIN):
            return name
    return None


def income_slot_due(now, ran_slots):
    """Name of the income-scan slot due now, or None.

    Fires each slot ONCE per trading day when ``target <= now < target + grace``
    and that ``(date, slot)`` isn't already in ``ran_slots``. The caller records
    the returned ``(date, slot)`` so it won't refire. Mirrors ``action_alert_due``."""
    if not _is_trading_day(now):
        return None
    import datetime as _dt
    day = now.date().isoformat()
    for name, (h, m) in _INCOME_SLOTS.items():
        if (day, name) in ran_slots:
            continue
        target = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if target <= now < target + _dt.timedelta(minutes=_INCOME_GRACE_MIN):
            return name
    return None


# ── Opening Scalp morning call (see config/sessions.toml [slots.scalp]) ──
# ONE pass at 08:36 CT (scalp_call.run): today's bars topped up, then three
# symbols, one 0DTE chain each, through the proxy; the call is published.
# Mirrors ``income_slot_due``.
_SCALP_CALL_SLOTS = {k: (t.hour, t.minute)
                     for k, t in mc.slot_times("scalp").items()}
_SCALP_CALL_GRACE_MIN = mc.slot_grace_min("scalp")


def scalp_call_due(now, ran_slots):
    """Name of the Opening Scalp capture slot due now, or None.

    Fires once per trading day when ``target <= now < target + grace`` and that
    ``(date, slot)`` is not in ``ran_slots``; the caller records it. Mirrors
    ``income_slot_due``."""
    if not _is_trading_day(now):
        return None
    import datetime as _dt
    day = now.date().isoformat()
    for name, (h, m) in _SCALP_CALL_SLOTS.items():
        if (day, name) in ran_slots:
            continue
        target = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if target <= now < target + _dt.timedelta(minutes=_SCALP_CALL_GRACE_MIN):
            return name
    return None


# ── Opening Scalp nightly bar top-up (see config/sessions.toml [slots.scalp_bars]) ──
# ONE pass a day after the close, 16:20 CT: about 13 symbols x 2 intervals, one
# price-history call each, through the proxy. Mirrors ``income_slot_due``.
_SCALP_BARS_SLOTS = {k: (t.hour, t.minute)
                     for k, t in mc.slot_times("scalp_bars").items()}
_SCALP_BARS_GRACE_MIN = mc.slot_grace_min("scalp_bars")


def scalp_bars_due(now, ran_slots):
    """Name of the Opening Scalp bar top-up slot due now, or None.

    Fires once per trading day when ``target <= now < target + grace`` and that
    ``(date, slot)`` is not in ``ran_slots``; the caller records it. Mirrors
    ``income_slot_due``."""
    if not _is_trading_day(now):
        return None
    import datetime as _dt
    day = now.date().isoformat()
    for name, (h, m) in _SCALP_BARS_SLOTS.items():
        if (day, name) in ran_slots:
            continue
        target = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if target <= now < target + _dt.timedelta(minutes=_SCALP_BARS_GRACE_MIN):
            return name
    return None


# ── Opening Scalp weekly refit of the chance's weights (see config/sessions.toml
# [slots.scalp_prob]) ──
# ONE pass a week, on ``[prob] refit_weekday`` (Saturday), at 08:00 CT. Unlike every
# other slot it is NOT gated on a trading day: the week's studies are graded by
# Friday evening, and nothing here fetches from Schwab.
_SCALP_PROB_SLOTS = {k: (t.hour, t.minute)
                     for k, t in mc.slot_times("scalp_prob").items()}
_SCALP_PROB_GRACE_MIN = mc.slot_grace_min("scalp_prob")


def scalp_prob_due(now, ran_slots):
    """Name of the weekly refit slot due now, or None.

    Fires once on the configured weekday (``scalp_config.prob_refit_weekday()``)
    when ``target <= now < target + grace`` and that ``(date, slot)`` is not in
    ``ran_slots``; the caller records it. Deliberately NOT gated on a trading
    day (the default weekday is a Saturday)."""
    if now.weekday() != scalp_config.prob_refit_weekday():
        return None
    import datetime as _dt
    day = now.date().isoformat()
    for name, (h, m) in _SCALP_PROB_SLOTS.items():
        if (day, name) in ran_slots:
            continue
        target = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if target <= now < target + _dt.timedelta(minutes=_SCALP_PROB_GRACE_MIN):
            return name
    return None


# ── Opening Scalp intraday calls ([intraday] in config/scalp.toml) ──
# Every 15 minutes 08:51-13:51 CT (21 slots; the 08:36 call records its own):
# scalp_intraday_call.run_slot makes a new call for the three scalp symbols,
# publishes and saves it, then records the confirmation reading's raw inputs.
def scalp_intraday_due(now, ran_slots):
    """Name (``"HH:MM"``) of the intraday call slot due now, or None.

    Fires each slot once per trading day when ``target <= now < target + grace``
    (``[intraday] grace_min``) and that ``(date, slot)`` is not in ``ran_slots``;
    the caller records it. Mirrors ``scalp_call_due``. On a half day no slot at
    or after the early close fires (``scalp_config.intraday_slot_after_close``)."""
    if not _is_trading_day(now):
        return None
    import datetime as _dt
    day = now.date()
    for name in scalp_config.intraday_slots(day):
        if (day.isoformat(), name) in ran_slots:
            continue
        if scalp_config.intraday_slot_after_close(day, name):
            continue
        target = scalp_config.intraday_slot_time(day, name).astimezone(now.tzinfo) \
            if now.tzinfo else scalp_config.intraday_slot_time(day, name).replace(tzinfo=None)
        if target <= now < target + _dt.timedelta(minutes=scalp_config.intraday_grace_min()):
            return name
    return None


# ── Scheduled end-of-day summary cadence (~15:10 CT) ─────────────────────────
# A once-daily push AFTER the regular-session close (15:00 CT / 4pm ET) + 0-DTE
# settlement, summarizing the day's result for the paper account. The wide grace tolerates a late/mid-window
# service start. Fires ONCE per trading day within the grace (mirrors action_alert_due).
_EOD_SUMMARY_SLOTS = {
    "close": (15, 10),   # 15:10 CT — post-close daily result
}
_EOD_SUMMARY_GRACE_MIN = 30


def eod_summary_due(now, ran_slots):
    """Name of the EOD-summary slot due now, or None.

    Fires each slot ONCE per trading day when ``target <= now < target + grace`` and that
    ``(date, slot)`` isn't already in ``ran_slots``. The caller records the returned
    ``(date, slot)`` so it won't refire. Mirrors ``action_alert_due``."""
    if not _is_trading_day(now):
        return None
    import datetime as _dt
    day = now.date().isoformat()
    for name, (h, m) in _EOD_SUMMARY_SLOTS.items():
        if (day, name) in ran_slots:
            continue
        target = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if target <= now < target + _dt.timedelta(minutes=_EOD_SUMMARY_GRACE_MIN):
            return name
    return None


# ── 30-min Market Snapshot cadence (:00 & :30, 08:30–15:00 CT) ───────────────
# The BOUNDS are the named ``market_snapshot`` window in config/sessions.toml
# (see shared/market_calendar.py), resolved at import — a window edit needs a
# service restart, as it always has. They are the *ends of the slot list*, not a
# containment predicate, so ``_market_snapshot_slots`` still walks them rather
# than calling ``mc.in_window``: the gate below fires on a slot TARGET plus a
# grace, which is a different question from "is now inside the window".
_MKT_SNAP_START, _MKT_SNAP_END = mc.window_bounds("market_snapshot")  # last slot fires at the end (15:00)
_MKT_SNAP_GRACE_MIN = 10         # < 30 so a slot can't bleed into the next


def _market_snapshot_slots():
    """The (h, m) :00/:30 slot targets within [start, end], inclusive."""
    out = []
    cur, end = _MKT_SNAP_START, _MKT_SNAP_END
    h, m = cur.hour, cur.minute
    while (h, m) <= (end.hour, end.minute):
        out.append((h, m))
        m += 30
        if m >= 60:
            m -= 60
            h += 1
    return out


def market_snapshot_due(now, ran_slots):
    """The "HH:MM" market-snapshot slot due now, or None. Once per slot per trading
    day within a 10-min grace (mirrors ``action_alert_due``). The caller records the
    returned ``(date, "HH:MM")`` in ``ran_slots`` so it won't refire."""
    if not _is_trading_day(now):
        return None
    import datetime as _dt
    day = now.date().isoformat()
    for h, m in _market_snapshot_slots():
        name = f"{h:02d}:{m:02d}"
        if (day, name) in ran_slots:
            continue
        target = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if target <= now < target + _dt.timedelta(minutes=_MKT_SNAP_GRACE_MIN):
            return name
    return None


# ── Hourly trade idea (see config/sessions.toml [slots.trade_idea]) ──────────
_TRADE_IDEA_SLOTS = {k: (t.hour, t.minute)
                     for k, t in mc.slot_times("trade_idea").items()}
_TRADE_IDEA_GRACE_MIN = mc.slot_grace_min("trade_idea")


def trade_idea_due(now, ran_slots):
    """Name of the trade-idea slot due now, or None. Mirrors ``action_alert_due``:
    once per slot per trading day, within the grace window, never backfilled."""
    if not _is_trading_day(now):
        return None
    import datetime as _dt
    day = now.date().isoformat()
    for name, (h, m) in _TRADE_IDEA_SLOTS.items():
        if (day, name) in ran_slots:
            continue
        target = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if target <= now < target + _dt.timedelta(minutes=_TRADE_IDEA_GRACE_MIN):
            return name
    return None


def idea_shadow_due(scan_ver, last_ver) -> bool:
    """True when a scan has been published since the shadow idea check last ran
    (``config/paper.toml [idea_shadow]``). No version yet (no scan) is never due."""
    return scan_ver is not None and scan_ver != last_ver


# ── Daily 0-DTE condor (see config/sessions.toml [slots.daily_condor]) ───────
_DAILY_CONDOR_SLOTS = {k: (t.hour, t.minute)
                       for k, t in mc.slot_times("daily_condor").items()}
_DAILY_CONDOR_GRACE_MIN = mc.slot_grace_min("daily_condor")


def daily_condor_due(now, ran_slots):
    """Name of the daily-condor slot due now, or None. Mirrors ``trade_idea_due``:
    once per trading day, within the grace window, never backfilled - a service
    started after the grace skips the day rather than entering late."""
    if not _is_trading_day(now):
        return None
    import datetime as _dt
    day = now.date().isoformat()
    for name, (h, m) in _DAILY_CONDOR_SLOTS.items():
        if (day, name) in ran_slots:
            continue
        target = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if target <= now < target + _dt.timedelta(minutes=_DAILY_CONDOR_GRACE_MIN):
            return name
    return None


# ── Scheduler loop ─────────────────────────────────────────────────────────
POLL_INTERVAL_SEC = 30  # check the slot every 30s (mirrors the page's autoscan loop cadence)

# A sleep shorter than this is stretched by one interval: the tick that asked
# for it already stands for that boundary (a sleep can end a hair early).
_MIN_TICK_SLEEP_SEC = 1.0


def tick_sleep_sec(now, start_sec=None, interval=POLL_INTERVAL_SEC, mark=None):
    """Seconds to sleep so the next tick lands on ``start_sec`` of the minute
    (or ``interval`` seconds after it).

    The one-minute collection poll starts on the first tick of each minute, so
    the tick's phase is the second the poll starts on. Sleeping a flat interval
    left that phase wherever the last restart put it, and it drifted later all
    day; on the days it fell in the first seconds of the minute Schwab refused
    about twice as many chain requests (measured 2026-12-14). ``start_sec`` is
    ``[collection] start_sec`` in config/marketdata.toml when not given, read on
    every tick, so a saved change applies within a minute.

    ``mark`` is ``(every, second)``, ``[collection] mark_every_min`` and
    ``mark_start_sec`` when not given: on a minute that is a multiple of
    ``every`` the first tick is at ``second`` instead. Three quarters of
    Schwab's refusals fell on the 5-minute marks, in their first twenty
    seconds (2026-11-15 to 2026-12-14). The minute's second tick stays at
    ``start_sec + interval``. ``every`` 0 is no marks."""
    from shared import marketdata_config
    if start_sec is None:
        start_sec = marketdata_config.poll_start_sec()
    if mark is None:
        mark = marketdata_config.poll_mark()
    every, mark_sec = mark
    base = now.replace(second=0, microsecond=0)
    best = None
    for k in range(3):
        minute = base + timedelta(minutes=k)
        first = mark_sec if every and minute.minute % every == 0 else start_sec
        seconds = [first]
        second = start_sec + interval
        if second < 60 and second > first:
            seconds.append(second)
        for sec in seconds:
            wait = (minute - now).total_seconds() + sec
            if wait >= _MIN_TICK_SLEEP_SEC and (best is None or wait < best):
                best = wait
    return best


def launch_branches(running, branches, create_task):
    """Launch the tick's due (key, coro) branches as BACKGROUND tasks.

    Supersedes the old ``_gather_due`` (A4): gathering ran the branches
    concurrently but made the TICK wait for all of them — so a 30-90s rescan
    stalled the next tick's slot gates, and (measured 2026-07-17) ~37% of 1-min
    GEX-collection slots were silently dropped. Launching keyed tasks returns to
    the sleep immediately; the 1-min gate keeps firing on time.

    Anti-stacking: a branch whose PREVIOUS instance is still running is skipped
    for this slot (its fresh coroutine is closed, a warning logged) — a branch
    can only ever delay ITSELF, never the others. ``running`` maps key → last
    task and is bounded by the fixed branch-key set (~7). Each branch carries
    its own try/except, so a task never raises. Returns the launched keys."""
    launched = []
    for key, coro in branches:
        prev = running.get(key)
        if prev is not None and not prev.done():
            log.warning("scheduler branch %r still running; skipping this slot", key)
            coro.close()
            continue
        running[key] = create_task(coro)
        launched.append(key)
    return launched


# config/sessions.toml [slots.calibration] -- the nightly realized-outcome rebuild.
_CALIBRATION_AT = (lambda t: (t.hour, t.minute))(mc.slot_times("calibration")["at"])


def calibration_due(now, last_session):
    """(should_run, session) -- the ONE nightly calibration slot.

    Nightly because the bucket table moves on CLOSED trades, which arrive a
    handful per day; a per-tick rebuild would re-read the whole database for a
    number that changes daily. Fires at/after _CALIBRATION_AT on a trading day,
    once per session date -- ``last_session`` is the sentinel, so a late start
    still catches the day and a restart cannot re-run it. Pure; the caller owns
    the clock. Mirrors ``sentiment_svc.scheduler.momentum_due``.
    """
    if not mc.is_trading_day(now.date()):
        return (False, last_session)
    import datetime as _dt          # local, matching this module's convention
    if now.time() < _dt.time(*_CALIBRATION_AT):
        return (False, last_session)
    session = now.date().isoformat()
    return (session != last_session, session)


async def loop(bus):
    """Server-side 15-min auto-scan + gated live-spot/GEX-status refresh.

    Each 30 s tick: overlay live spots onto the Opportunity Board matrix
    + refresh the GEX-status view — every tick during market hours, throttled
    to every _OFFHOURS_INTERVAL_MIN off-hours (see periodic_refresh_due) so the
    service stops the round-the-clock proxy/SQLite/Redis churn — then, on each
    trading-day 15-min slot within 08:00-15:15 CT, run one rescan (plus 1-min GEX
    collection; the MANUAL Paper Portfolio runs entry+manage hourly at the top of
    the hour 09:00–14:00 CT — see paper_cycle_due — with no 15:00 run). Mirrors
    the page's former _autoscan_loop. The BLOCKING calls run in an executor so the
    event loop stays responsive. Each is independently guarded so one failure can't
    kill the loop or skip the others."""
    loop_ = asyncio.get_event_loop()
    last_slot = None
    # R6: one-shot startup self-heal — reconcile buying_power_reserved against open
    # positions for the manual account, correcting any BP
    # orphaned by a crash between reserve_buying_power and insert_position in a
    # prior run (a non-atomic open sequence). Idempotent/defensive; guarded so a
    # cold DB never stops the loop from starting.
    try:
        drift = await loop_.run_in_executor(None, compute.reconcile_paper_buying_power)
        if drift and abs(drift.get("manual", 0.0)) >= 0.01:
            log.warning("startup BP reconcile corrected drift: %s", drift)
    except Exception:
        log.exception("startup buying-power reconcile degraded")
    # Stream each flagged flow-alert contract after its alert (the bought/sold
    # estimate; docs/plans/2026-10-04-flow-alert-sides-design.md). A daemon
    # thread that idles until a contract is flagged. Started HERE because this
    # loop only runs when schedulers are enabled, which keeps the worker out of
    # the dev profile and out of pytest. Best-effort: never stops the loop.
    try:
        flow_stream.start()
    except Exception:
        log.exception("flow stream failed to start")
    # The Paper Ledger marked live from the option stream, and the operator's own
    # stops and targets checked on those marks ([live_marks] in config/paper.toml;
    # docs/plans/2026-11-24-ledger-live-marks-design.md). Started here for the
    # same reason as the flow stream. A live close republishes the Ledger view.
    try:
        ledger_live.start(bus, on_close=lambda: handlers.refresh_paper_trades(
            bus, reprice=False, keep_live_pnl=True))
    except Exception:
        log.exception("ledger live marks failed to start")
    # The live orders' fill watch (2026-12-19): a sent order is read until it
    # fills, and the fill (its price, for the ThinkorSwim exits) is published.
    # Its own thread, idle but for one small query while nothing is working.
    try:
        fill_watch.start_fill_watch(bus)
    except Exception:
        log.exception("live order fill watch failed to start")
    # The social cards view starts out as the site has it, so the Social page is
    # not empty until the next idea posts. Guarded like its neighbours.
    try:
        await loop_.run_in_executor(None, handlers.publish_idea_cards, bus)
    except Exception:
        log.exception("startup social cards publish degraded")
    try:
        await loop_.run_in_executor(None, handlers.write_site_sitemaps)
    except Exception:
        log.exception("startup site sitemaps degraded")
    try:
        await loop_.run_in_executor(None, handlers.start_report_pictures, bus)
    except Exception:
        log.exception("startup report pictures degraded")
    last_gex_slot = None  # 1-min GEX history-collection slot (see gex_due)
    last_futures_gex_slot = None  # /ES and /NQ gamma slot (see futures_gex_due)
    last_captured_manage_slot = None  # 5-min captured auto-manage slot (see captured_manage_due)
    last_idea_marks_slot = None  # the trade ideas' mark slot (see idea_marks_due)
    last_tracked_slot = None  # tracked structures' manage slot (see tracked_manage_due)
    paper_ran = set()  # (date, hour) of fired hourly manual paper cycles (see paper_cycle_due)
    settle_ran = set()  # (date, slot) of fired paper expiry settlements (see paper_settle_due)
    last_periodic_slot = None  # matrix spots + gex_status throttle slot (see periodic_refresh_due)
    calibration_session = None  # nightly calibration session sentinel (see calibration_due)
    analyze_ran = set()  # (date, slot) of fired scheduled Gamma Analyze runs (see analyze_slot_due)
    action_alert_ran = set()  # (date, slot) of fired action-alert pushes (see action_alert_due)
    income_ran = set()  # (date, slot) of fired income-window scans (see income_slot_due)
    finder_warm_ran = set()  # (date, slot) of fired public-Finder warm-ups
    scalp_call_ran = set()  # (date, slot) of fired Opening Scalp morning calls (see scalp_call_due)
    scalp_bars_ran = set()  # (date, slot) of fired Opening Scalp bar top-ups (see scalp_bars_due)
    scalp_intraday_ran = set()  # (date, slot) of recorded intraday slots (see scalp_intraday_due)
    scalp_prob_ran = set()  # (date, slot) of fired weekly chance refits (see scalp_prob_due)
    eod_summary_ran = set()  # (date, slot) of fired EOD-summary pushes (see eod_summary_due)
    market_snapshot_ran = set()  # (date, "HH:MM") of fired market-snapshot pushes (see market_snapshot_due)
    trade_idea_ran = set()  # (date, slot) of fired hourly trade-idea posts (see trade_idea_due)
    daily_condor_ran = set()  # (date, slot) of fired daily-condor entries (see daily_condor_due)
    last_shadow_scan_ver = None  # the scan version the shadow idea check last saw (see idea_shadow_due)
    last_site_results_slot = None  # public-site trade idea results slot (see site_results_due)
    last_site_live_slot = None  # public-site open idea P&L slot (see site_live_due)
    # One-shot startup refresh so the Paper Portfolio page has data on first
    # load. The paper account only changes on user actions (entry/manage/reset
    # commands re-publish it), so it is NOT polled every tick. Guarded so a
    # cold DB / missing account never stops the loop from starting.
    try:
        await loop_.run_in_executor(None, handlers.refresh_paper_account, bus)
    except Exception:
        log.exception("startup refresh_paper_account degraded")
    # One-shot startup rebuild of the realized-outcome calibration so the Trade
    # detail panel has buckets on first load instead of waiting for 16:30 CT.
    # Reads signals.db only -- no Schwab call, no Claude call. Guarded so a
    # missing DB never stops the loop from starting.
    try:
        await loop_.run_in_executor(None, handlers.refresh_calibration, bus)
    except Exception:
        log.exception("startup refresh_calibration degraded")
    # One-shot startup refresh of the paper-trade ledger so the Paper Trades page
    # has data on first load. The ledger only changes on user actions
    # (reload/close/delete/delete-all commands re-publish it), so it is NOT polled
    # every tick. Guarded so a cold DB never stops the loop from starting.
    try:
        await loop_.run_in_executor(None, handlers.refresh_paper_trades, bus)
    except Exception:
        log.exception("startup refresh_paper_trades degraded")
    # The Ledger's book for the Paper dialog preview. refresh_paper_trades above
    # republishes it in a ``finally``; this independent call is the backstop so
    # the preview has a book before the first Ledger change whatever happened
    # above. An unchanged book is a skipped write (no version bump, no event).
    try:
        await loop_.run_in_executor(None, handlers.refresh_ledger_caps, bus)
    except Exception:
        log.exception("startup refresh_ledger_caps degraded")
    # One-shot startup refresh of the open captured-signals view so the Captured
    # Signals page has data on first load. The signal set only changes on user
    # actions (reload/reprice/close commands re-publish it), so it is NOT polled
    # every tick. Guarded so a cold DB never stops the loop from starting.
    try:
        await loop_.run_in_executor(None, handlers.refresh_captured, bus)
    except Exception:
        log.exception("startup refresh_captured degraded")
    # One-shot startup publish of the closed-today captured view so the EOD page's
    # "Captured — closed today" section has data on first load. Read-only (manual
    # closes populate it too); the 5-min captured-manage tick republishes it.
    # Guarded so a cold DB never stops the loop from starting.
    try:
        await loop_.run_in_executor(None, handlers.publish_captured_closed, bus)
        await loop_.run_in_executor(
            None, handlers.publish_captured_performance, bus)
    except Exception:
        log.exception("startup publish_captured_closed degraded")
    # One-shot startup publish of the tracked structures' view, so the Captured
    # Signals page's tracked section has data before the first tracked slot.
    # Reads signals.db only.
    try:
        await loop_.run_in_executor(None, handlers.publish_tracked, bus)
    except Exception:
        log.exception("startup publish_tracked degraded")
    # One-shot startup refresh of the Gamma snapshot ($SPX default) so the Gamma
    # page has data on first load. The page drives subsequent refreshes by
    # enqueuing ``gamma_refresh`` with the current symbol (its own 120s timer), so
    # it is NOT polled here. Guarded so a cold proxy never stops the loop starting.
    _seed_symbol = "$SPX"
    try:
        await loop_.run_in_executor(None, handlers.refresh_gamma, bus,
                                    _seed_symbol)
    except Exception:
        log.exception("startup refresh_gamma degraded")
    # ...and the OTHER published symbols, one-shot in the same way. The seed above
    # already writes $SPX's published key (it is one of them), but SPY and QQQ have
    # no private page to seed them: on a cold Redis their public screens would read
    # a key nobody has written until the first collection tick — which, started
    # outside market hours, means until the next trading day. Two extra chain
    # fetches per service restart, bounded and one-shot. Same guard per symbol, so
    # one cold symbol never stops the loop starting.
    for _sym in handlers.PUBLISHED_GAMMA_SYMBOLS:
        if _sym == _seed_symbol:
            continue
        try:
            await loop_.run_in_executor(
                None, handlers.refresh_gamma_published, bus, _sym)
        except Exception:
            log.exception("startup refresh_gamma_published degraded (%s)", _sym)
    # One-shot startup publish of the Gamma dropdown symbol universe (collected
    # symbols minus $VIX) so the Gamma page's dropdown is populated on first load.
    # The watchlist rarely changes mid-session; a service restart republishes.
    try:
        await loop_.run_in_executor(None, handlers.publish_gamma_symbols, bus)
    except Exception:
        log.exception("startup publish_gamma_symbols degraded")
    # One-shot startup publish of the GEX-collector status view so the Gamma
    # page's status bar has data on first load. Refreshed every tick below.
    # Guarded so a cold DB never stops the loop from starting.
    try:
        await loop_.run_in_executor(None, handlers.publish_gex_status, bus)
    except Exception:
        log.exception("startup publish_gex_status degraded")
    # One-shot startup publish of the stored-briefings index so the Gamma page's
    # history picker is populated on first load (refreshed after each new briefing).
    try:
        await loop_.run_in_executor(None, handlers.publish_gamma_briefing_index, bus)
    except Exception:
        log.exception("startup publish_gamma_briefing_index degraded")
    running = {}  # branch key → last launched task (see launch_branches)
    while True:
        _heartbeat.tick()
        now = _market_now()  # one clock read per tick, reused by every gate below
        # Decide which branches are DUE this tick (synchronous slot-gating,
        # unchanged), then LAUNCH their blocking work as keyed background tasks
        # (launch_branches) — the tick returns to its 30s sleep immediately, so a
        # slow branch (a 30-90s rescan, a slow Claude briefing) can never stall
        # the next tick's slot gates (the old gather did, dropping ~37% of the
        # 1-min GEX slots — measured 2026-07-17). A branch whose previous
        # instance is still running is skipped for the slot, so it can only ever
        # delay ITSELF. Each branch is its OWN coroutine carrying its OWN
        # try/except, so a failure in one can't affect the others.
        branches = []

        # Header + GEX-status refresh: every tick during market hours (their natural
        # ~30s cadence), throttled to every _OFFHOURS_INTERVAL_MIN off-hours so the
        # service stops making proxy/SQLite/Redis calls round the clock. Each is
        # independently guarded so one hiccup never stalls the other or the loop.
        try:
            p_due, p_slot = periodic_refresh_due(now, last_periodic_slot)
            last_periodic_slot = p_slot
        except Exception:
            log.exception("periodic_refresh_due gate degraded")
            p_due = False

        async def _periodic_branch():
            try:
                await loop_.run_in_executor(None, handlers.refresh_matrix_spots, bus)
            except Exception:
                log.exception("refresh_matrix_spots branch degraded")
            try:
                await loop_.run_in_executor(None, handlers.publish_gex_status, bus)
            except Exception:
                log.exception("publish_gex_status branch degraded")

        if p_due:
            branches.append(("periodic", _periodic_branch()))

        try:
            due, slot = autoscan_due(now, last_slot)
            if due:
                last_slot = slot
        except Exception:
            log.exception("autoscan_due gate degraded")
            due = False

        async def _rescan_branch():
            try:
                await loop_.run_in_executor(None, handlers.rescan, bus)
            except Exception:
                log.exception("rescan branch degraded")  # never let the scheduler die

        if due:
            branches.append(("rescan", _rescan_branch()))

        # Intraday GEX history collection — write a snapshot round on each 2-min
        # slot within market hours so the Gamma heatmap keeps populating all
        # session (replaces the standalone gex_collector window). The blocking
        # poll (~4 chains) runs in the executor; independently guarded so a poll
        # failure never skips the autoscan above or kills the loop.
        try:
            g_due, g_slot = gex_due(now, last_gex_slot)
            if g_due:
                last_gex_slot = g_slot
        except Exception:
            log.exception("gex_due gate degraded")
            g_due = False

        async def _gex_branch():
            try:
                await loop_.run_in_executor(None, handlers.collect_gex_history, bus)
            except Exception:
                log.exception("collect_gex_history branch degraded")
            # Republish the Gamma snapshot for the currently-viewed symbol right after
            # collection so the intraday heatmap + candles stay current server-side —
            # otherwise the gamma cache only refreshes while a page is open (its 120 s
            # timer) and shows a stale, cut-off session on the next load after a gap.
            # It also writes the per-symbol keys the public live screens read, and it
            # must run HERE rather than on a branch of its own: the chains it reuses
            # were stashed by the collection above and the stash is consume-once.
            try:
                await loop_.run_in_executor(None, handlers.refresh_gamma_current, bus)
            except Exception:
                log.exception("refresh_gamma_current branch degraded")

        if g_due:
            branches.append(("gex", _gex_branch()))

        # /ES and /NQ gamma on the Globex cadence: its own gate and its own
        # branch, so the equity collection above never waits on it. The proxy
        # answers a futures chain from tastytrade, never Schwab.
        fg_due = False
        try:
            fg_due, fg_slot = futures_gex_due(now, last_futures_gex_slot)
            if fg_due:
                last_futures_gex_slot = fg_slot
        except Exception:
            log.exception("futures_gex_due gate degraded")
            fg_due = False

        async def _futures_gex_branch():
            try:
                await loop_.run_in_executor(None, handlers.collect_futures_gex, bus)
            except Exception:
                log.exception("collect_futures_gex branch degraded")

        if fg_due:
            branches.append(("futures_gex", _futures_gex_branch()))

        # Captured-signal auto-manage — reprice + break-even-arm + auto-close the
        # OPEN captured signals every 5 min within market hours, GATED by the
        # Settings auto-close toggle (read off the loop inside the branch, default
        # ON). Paper-only (writes signal outcomes, never a broker order). The
        # blocking cycle (~45 chain reprices) runs in the executor; independently
        # guarded so a failure never skips the work above or kills the loop.
        cm_due = False
        try:
            cm_due, cm_slot = captured_manage_due(now, last_captured_manage_slot)
            if cm_due:
                last_captured_manage_slot = cm_slot
        except Exception:
            log.exception("captured_manage_due gate degraded")
            cm_due = False

        async def _captured_manage_branch():
            try:
                enabled = await loop_.run_in_executor(None, handlers.autoclose_enabled, bus)
                if enabled:
                    await loop_.run_in_executor(
                        None, handlers.run_captured_manage_and_publish, bus)
            except Exception:
                log.exception("run_captured_manage_and_publish branch degraded")

        if cm_due:
            branches.append(("captured_manage", _captured_manage_branch()))

        # The posted trade ideas' rows in the Paper Ledger - settle, mark from real
        # quotes, record the worst point, close at stop / target - every
        # [idea_trades] mark_interval_min in the regular session. Gated by neither
        # the auto-close switch nor [idea_trades] enabled (that stops booking only).
        im_due = False
        try:
            im_due, im_slot = idea_marks_due(
                now, last_idea_marks_slot,
                _paper_limits.idea_trades()["mark_interval_min"])
            if im_due:
                last_idea_marks_slot = im_slot
        except Exception:
            log.exception("idea_marks_due gate degraded")
            im_due = False

        async def _idea_marks_branch():
            try:
                await loop_.run_in_executor(
                    None, handlers.run_idea_marks_and_publish, bus)
            except Exception:
                log.exception("run_idea_marks_and_publish branch degraded")

        if im_due:
            branches.append(("idea_marks", _idea_marks_branch()))

        # Tracked structures — settle, mark and exit the rows the scanner records
        # to be measured. Not gated by the auto-close switch: nothing here is a
        # position, and a row left unmanaged is a row with no outcome.
        tm_due = False
        try:
            tm_due, tm_slot = tracked_manage_due(now, last_tracked_slot)
            if tm_due:
                last_tracked_slot = tm_slot
        except Exception:
            log.exception("tracked_manage_due gate degraded")
            tm_due = False

        async def _tracked_manage_branch():
            try:
                await loop_.run_in_executor(
                    None, handlers.run_tracked_manage_and_publish, bus)
            except Exception:
                log.exception("run_tracked_manage_and_publish branch degraded")

        if tm_due:
            branches.append(("tracked_manage", _tracked_manage_branch()))

        # Manual Paper Portfolio hourly entry+manage — open new paper trades from
        # the current captured signals AND reprice/auto-close existing ones, once
        # at the top of each hour 09:00–14:00 CT (last run 14:00 / 2pm; NO 15:00
        # run at the regular-session close). Replaces the manual account's former
        # 5-min manage cadence. The hour is latched in paper_ran BEFORE the blocking
        # cycle so a slow cycle can't double-fire on the next tick. Independently
        # guarded so a failure never skips the work above or kills the loop.
        try:
            paper_h = paper_cycle_due(now, paper_ran)
            if paper_h is not None:
                paper_ran.add((now.date().isoformat(), paper_h))
        except Exception:
            log.exception("paper_cycle_due gate degraded")
            paper_h = None

        async def _paper_cycle_branch():
            try:
                await loop_.run_in_executor(
                    None, handlers.run_paper_entry_and_manage, bus)
            except Exception:
                log.exception("run_paper_entry_and_manage branch degraded")

        if paper_h is not None:
            branches.append(("paper_cycle", _paper_cycle_branch()))

        # Paper expiry settlement - a settle-ONLY pass over the Account and the
        # Ledger just after the close (15:00 CT, or a half day's early close; the
        # hourly cycle's last run is 14:00, or the last hour before it). Latched before the blocking pass, like the hourly cycle;
        # independently guarded so a failure never skips the work above or kills
        # the loop.
        try:
            settle_slot = paper_settle_due(now, settle_ran)
            if settle_slot:
                settle_ran.add((now.date().isoformat(), settle_slot))
        except Exception:
            log.exception("paper_settle_due gate degraded")
            settle_slot = None

        async def _paper_settle_branch():
            try:
                await loop_.run_in_executor(None, handlers.run_paper_settle, bus)
            except Exception:
                log.exception("run_paper_settle branch degraded")

        if settle_slot:
            branches.append(("paper_settle", _paper_settle_branch()))

        # Scheduled $SPX/SPY/QQQ Gamma Analyze — auto-run the Analyze command at
        # premarket / ~18 min after the open / midday / close on each trading day
        # (in addition to ad-hoc button use). Each slot fires once per day within a
        # grace window; the result is cached under its OWN slot key (NOT the ad-hoc
        # key) so no browser tab auto-opens. The slot is latched in analyze_ran
        # BEFORE the blocking Claude call so a slow call can't double-fire on the
        # next tick. Independently guarded so a failure never skips the work above
        # or kills the loop.
        try:
            a_slot = analyze_slot_due(now, analyze_ran)
            if a_slot:
                analyze_ran.add((now.date().isoformat(), a_slot))
        except Exception:
            log.exception("analyze_slot_due gate degraded")
            a_slot = None

        async def _analyze_branch(slot_name):
            try:
                await loop_.run_in_executor(
                    None, handlers.run_scheduled_gamma_analyze, bus, slot_name)
            except Exception:
                log.exception("run_scheduled_gamma_analyze branch degraded")

        if a_slot:
            branches.append(("analyze", _analyze_branch(a_slot)))

        # Scheduled "trades needing action" digest — push a Telegram/Discord
        # summary at 10:00 / 13:00 / 15:00 CT on each trading day. The slot is
        # latched in action_alert_ran BEFORE the blocking collect+push so a slow
        # push can't double-fire on the next tick. Independently guarded.
        try:
            aa_slot = action_alert_due(now, action_alert_ran)
            if aa_slot:
                action_alert_ran.add((now.date().isoformat(), aa_slot))
        except Exception:
            log.exception("action_alert_due gate degraded")
            aa_slot = None

        async def _action_alert_branch(slot_name):
            try:
                await loop_.run_in_executor(
                    None, handlers.run_action_alert, bus, slot_name)
            except Exception:
                log.exception("run_action_alert branch degraded")

        if aa_slot:
            branches.append(("action_alert", _action_alert_branch(aa_slot)))

        # INCOME window — one 30-45 DTE pass a day over the watchlist. The slot is
        # latched in income_ran BEFORE the blocking scan so a slow pass can't
        # double-fire on the next tick (launch_branches' still-running skip means a
        # slow scan only ever delays ITSELF — but only once the slot is marked).
        # The ~23 chain fetches run in the executor; independently guarded so a
        # failure never skips the work above or kills the loop.
        try:
            inc_slot = income_slot_due(now, income_ran)
            if inc_slot:
                income_ran.add((now.date().isoformat(), inc_slot))
        except Exception:
            log.exception("income_slot_due gate degraded")
            inc_slot = None

        async def _income_branch():
            try:
                await loop_.run_in_executor(None, handlers.publish_income, bus)
            except Exception:
                log.exception("publish_income branch degraded")

        if inc_slot:
            branches.append(("income", _income_branch()))

        # Opening Scalp morning call - tops up today's bars, captures the three
        # 0DTE chains into scalp.db, builds the call and publishes
        # cache:options:scalp (scalp_call.run). Latched BEFORE it runs, like
        # income.
        try:
            call_slot = scalp_call_due(now, scalp_call_ran)
            if call_slot:
                scalp_call_ran.add((now.date().isoformat(), call_slot))
        except Exception:
            log.exception("scalp_call_due gate degraded")
            call_slot = None

        async def _scalp_branch():
            try:
                await loop_.run_in_executor(None, scalp_call.run, bus)
                log.info("scalp morning call published")
            except Exception:
                log.exception("scalp morning call branch degraded")

        if call_slot:
            branches.append(("scalp", _scalp_branch()))

        # Opening Scalp intraday call - every 15 minutes a new, frozen call for
        # the three symbols (scalp_intraday_call.run_slot): today's bars topped
        # up, the 0DTE chains of the symbols with a direction fetched (normal
        # lane, about 26 requests), the call published into cache:options:scalp
        # beside the 08:36 call and saved, then the confirmation reading's raw
        # inputs recorded (scalp_record.record, inside run_slot). Runs under the
        # 08:36 call's lock, so the two never fetch side by side. Latched BEFORE
        # it runs, like the call, in its own branch: a failed slot loses only
        # itself.
        try:
            intraday_slot = scalp_intraday_due(now, scalp_intraday_ran)
            if intraday_slot:
                scalp_intraday_ran.add((now.date().isoformat(), intraday_slot))
        except Exception:
            log.exception("scalp_intraday_due gate degraded")
            intraday_slot = None

        async def _scalp_intraday_branch(slot=intraday_slot, at=now):
            # ``at`` is this tick's time, the moment the slot was found due:
            # run_slot judges the slot's window by it, not by when the executor
            # (or the 08:36 call's lock) let it start.
            try:
                published = await loop_.run_in_executor(None, scalp_intraday_call.run_scheduled, bus, slot, at)
                log.info("scalp intraday slot %s %s", slot,
                         "published" if published else "not published")
            except Exception:
                log.exception("scalp intraday call branch degraded")
            # The live range forecast (shadow) reads the bars that slot just
            # topped up, so it makes no request of its own. range_live.run
            # guards itself; it is guarded here as well.
            try:
                said = await loop_.run_in_executor(None, range_live.run, bus, at)
                if said:
                    log.info("range forecast (live): %s", ", ".join(said["symbols"]))
            except Exception:
                log.exception("live range forecast degraded")

        if intraday_slot:
            branches.append(("scalp_intraday", _scalp_intraday_branch()))

        # Opening Scalp bar top-up - the nightly price-history fetch into
        # scalp.db, then the study rebuild over it, then the grading of each
        # published call. Latched BEFORE it runs, like income: a slow pass can
        # only delay itself. Nothing is published; a failure leaves a degrade
        # count and the next night starts from the store's latest bar.
        try:
            bars_slot = scalp_bars_due(now, scalp_bars_ran)
            if bars_slot:
                scalp_bars_ran.add((now.date().isoformat(), bars_slot))
        except Exception:
            log.exception("scalp_bars_due gate degraded")
            bars_slot = None

        async def _scalp_bars_branch():
            try:
                written = await loop_.run_in_executor(None, scalp_fetch.top_up)
                failed = sorted(k for k, n in written.items() if n == scalp_fetch.FAILED)
                log.info("scalp bar top-up wrote %d row(s)",
                         sum(n for n in written.values() if n > 0))
                if failed:
                    log.warning("scalp bar top-up failed for %s", ", ".join(failed))
            except Exception:
                log.exception("scalp bar top-up branch degraded")
            # The study replays every stored morning from the bars just topped
            # up. Guarded on its own: a failed top-up still rebuilds from what
            # the store holds, and a failed rebuild leaves the previous study.
            try:
                counts = await loop_.run_in_executor(None, scalp_study.rebuild)
                log.info("scalp study rebuilt: %d morning(s), %d outcome row(s) in %.1fs",
                         counts["mornings"], counts["outcomes"], counts["seconds"])
            except Exception:
                log.exception("scalp study rebuild degraded")
            # Then every published call whose day's bars are now in is graded
            # (idempotent; a day with a hole is left for the next night).
            # Guarded on its own: a failed rebuild still grades.
            try:
                graded = await loop_.run_in_executor(None, scalp_grade.grade_pending)
                log.info("scalp grading: %d day(s) tried, %d grade row(s) written",
                         graded["days"], graded["rows"])
            except Exception:
                log.exception("scalp grading degraded")
            # The intraday slot calls are graded the same way, write-once, right
            # after the 08:36 ones and before the scorecard republish that
            # shows them. Guarded on its own: a failed 08:36 grading still
            # grades them, and a failure here still republishes.
            try:
                graded = await loop_.run_in_executor(None, scalp_intraday_grade.grade_pending)
                log.info("scalp intraday grading: %d day(s) tried, %d grade row(s) written",
                         graded["days"], graded["rows"])
            except Exception:
                log.exception("scalp intraday grading degraded")
            # Then the current view is republished with the fresh scorecard
            # (only that field: no build, no fetch), so tonight's grades show
            # tonight. Guarded on its own: a failed grading still republishes
            # what is graded.
            try:
                await loop_.run_in_executor(None, scalp_call.republish_scorecard, bus)
            except Exception:
                log.exception("scalp scorecard republish degraded")
            # Last, the intraday study replays every stored slot (minutes, not
            # seconds), after the 08:36 study so nothing above waits on it.
            # Guarded on its own: a failed rebuild leaves the previous study.
            try:
                counts = await loop_.run_in_executor(None, scalp_intraday_study.rebuild)
                log.info("scalp intraday study rebuilt: %d outcome row(s) in %.1fs",
                         counts["outcomes"], counts["seconds"])
            except Exception:
                log.exception("scalp intraday study rebuild degraded")
            # Last of all, Model Health scores the stated chances against
            # tonight's outcomes (report only; skipped when [model_health]
            # enabled is false). After the rebuild, so it reads tonight's study.
            # model_health.nightly degrades itself; guarded here as well.
            try:
                await loop_.run_in_executor(None, model_health.nightly, bus)
            except Exception:
                log.exception("model health step degraded")

        if bars_slot:
            branches.append(("scalp_bars", _scalp_bars_branch()))

        # Opening Scalp weekly refit - the chance-of-target weights fitted from
        # the stored history and kept as a new version (scalp_prob_fit.refit;
        # it never raises and degrades itself). Fires on the refit weekday
        # (Saturday), so it is NOT behind any trading-day check: this loop ticks
        # every day. Latched BEFORE it runs, like the bar top-up: a slow fit can
        # only delay itself. Nothing is published; the next call reads the new
        # weights.
        try:
            prob_slot = scalp_prob_due(now, scalp_prob_ran)
            if prob_slot:
                scalp_prob_ran.add((now.date().isoformat(), prob_slot))
        except Exception:
            log.exception("scalp_prob_due gate degraded")
            prob_slot = None

        async def _scalp_prob_branch():
            try:
                out = await loop_.run_in_executor(None, scalp_prob_fit.refit)
                log.info("scalp prob refit: version %s, rows %s, %.1fs",
                         out.get("version"), out.get("rows"), out.get("seconds") or 0.0)
            except Exception:
                log.exception("scalp prob refit degraded")

        if prob_slot:
            branches.append(("scalp_prob", _scalp_prob_branch()))

        # Public Strategy Finder warm-up - queues a few requests on
        # cmd:finder_public and returns; the scans themselves run on that
        # stream's own consumer loop. Latched before it runs, like income.
        try:
            warm_slot = finder_warm_due(now, finder_warm_ran)
            if warm_slot:
                finder_warm_ran.add((now.date().isoformat(), warm_slot))
        except Exception:
            log.exception("finder_warm_due gate degraded")
            warm_slot = None

        async def _finder_warm_branch():
            try:
                n = await loop_.run_in_executor(None, finder_public.warm, bus)
                log.info("public Strategy Finder warm-up queued %d symbol(s)", n)
            except Exception:
                log.exception("finder warm-up branch degraded")

        if warm_slot:
            branches.append(("finder_warm", _finder_warm_branch()))

        # Nightly realized-outcome calibration -> cache:options:calibration, the
        # EV the Trade detail panel shows. The session is latched BEFORE the
        # blocking rebuild so a slow read can't double-fire on the next tick.
        # Independently guarded; reads signals.db only (no Schwab, no Claude).
        try:
            cal_run, calibration_session = calibration_due(now, calibration_session)
        except Exception:
            log.exception("calibration_due gate degraded")
            cal_run = False

        async def _calibration_branch():
            try:
                await loop_.run_in_executor(None, handlers.refresh_calibration, bus)
            except Exception:
                log.exception("refresh_calibration branch degraded")

        if cal_run:
            branches.append(("calibration", _calibration_branch()))

        # Scheduled end-of-day summary — push a per-book day-P&L digest at ~15:10 CT on
        # each trading day. Latched in eod_summary_ran BEFORE the blocking collect+push so
        # a slow push can't double-fire on the next tick. Independently guarded.
        try:
            eod_slot = eod_summary_due(now, eod_summary_ran)
            if eod_slot:
                eod_summary_ran.add((now.date().isoformat(), eod_slot))
        except Exception:
            log.exception("eod_summary_due gate degraded")
            eod_slot = None

        async def _eod_summary_branch(slot_name):
            try:
                await loop_.run_in_executor(
                    None, handlers.run_eod_summary, bus, slot_name)
            except Exception:
                log.exception("run_eod_summary branch degraded")

        if eod_slot:
            branches.append(("eod_summary", _eod_summary_branch(eod_slot)))

        # Scheduled market-snapshot push — render + push the Market Snapshot PNG on the
        # :00/:30 slots within the RTH window on each trading day. The slot is latched in
        # market_snapshot_ran BEFORE the blocking render+push so a slow render can't
        # double-fire on the next tick. Independently guarded.
        try:
            ms_slot = market_snapshot_due(now, market_snapshot_ran)
            if ms_slot:
                market_snapshot_ran.add((now.date().isoformat(), ms_slot))
        except Exception:
            log.exception("market_snapshot_due gate degraded")
            ms_slot = None

        async def _market_snapshot_branch(slot_name):
            try:
                await loop_.run_in_executor(
                    None, handlers.run_market_snapshot, bus, slot_name)
            except Exception:
                log.exception("run_market_snapshot branch degraded")

        if ms_slot:
            branches.append(("market_snapshot", _market_snapshot_branch(ms_slot)))

        # Hourly trade idea - one graded trade off the live scan, posted as an
        # image. Latched BEFORE the render+push so a slow render cannot refire.
        try:
            ti_slot = trade_idea_due(now, trade_idea_ran)
            if ti_slot:
                trade_idea_ran.add((now.date().isoformat(), ti_slot))
        except Exception:
            log.exception("trade_idea_due gate degraded")
            ti_slot = None

        async def _trade_idea_branch(slot_name):
            try:
                await loop_.run_in_executor(None, handlers.run_trade_idea, bus, slot_name)
            except Exception:
                log.exception("run_trade_idea branch degraded")

        if ti_slot:
            branches.append(("trade_idea", _trade_idea_branch(ti_slot)))

        # Quality-triggered trade ideas, in shadow: one check per published scan
        # (its version moved). Latched before the check; the check itself skips a
        # scan it has already seen, so a restart re-books nothing.
        try:
            scan_ver = bus.cache_version("cache:options:scan")
            shadow_due = idea_shadow_due(scan_ver, last_shadow_scan_ver)
            if shadow_due:
                last_shadow_scan_ver = scan_ver
        except Exception:
            log.exception("idea_shadow_due gate degraded")
            shadow_due = False

        async def _idea_shadow_branch():
            try:
                await loop_.run_in_executor(None, handlers.run_idea_shadow, bus)
            except Exception:
                log.exception("run_idea_shadow branch degraded")

        if shadow_due:
            branches.append(("idea_shadow", _idea_shadow_branch()))

        # The daily 0-DTE condor's entry into the Paper Ledger: one chain fetch.
        # Latched BEFORE the fetch, so a slow chain cannot refire the slot; the
        # booking itself also refuses a second condor the same day.
        try:
            dc_slot = daily_condor_due(now, daily_condor_ran)
            if dc_slot:
                daily_condor_ran.add((now.date().isoformat(), dc_slot))
        except Exception:
            log.exception("daily_condor_due gate degraded")
            dc_slot = None

        async def _daily_condor_branch():
            try:
                await loop_.run_in_executor(None, handlers.run_daily_condor, bus)
            except Exception:
                log.exception("run_daily_condor branch degraded")

        if dc_slot:
            branches.append(("daily_condor", _daily_condor_branch()))

        # The public site's trade idea results - how each posted idea has done,
        # from the stock price only. One batched quote call per [site] refresh_min.
        try:
            from shared.notify import switches as _switches
            sr_due, last_site_results_slot = site_results_due(
                now, last_site_results_slot, _switches.site_settings()["refresh_min"])
        except Exception:
            log.exception("site_results_due gate degraded")
            sr_due = False

        async def _site_results_branch():
            try:
                await loop_.run_in_executor(
                    None, lambda: handlers.refresh_site_idea_results(bus=bus))
            except Exception:
                log.exception("refresh_site_idea_results branch degraded")

        if sr_due:
            branches.append(("site_results", _site_results_branch()))

        # The same results' open P&L brought up to the Paper Ledger's live marks
        # every [site] live_sec in the regular session: a re-read of the Ledger
        # and the live view, no Schwab call. Skipped on a tick the full refresh
        # runs, which folds the live marks in itself.
        try:
            from shared.notify import switches as _switches
            sl_due, last_site_live_slot = site_live_due(
                now, last_site_live_slot, _switches.site_settings()["live_sec"])
        except Exception:
            log.exception("site_live_due gate degraded")
            sl_due = False

        async def _site_live_branch():
            try:
                await loop_.run_in_executor(
                    None, lambda: handlers.refresh_site_idea_live(bus))
            except Exception:
                log.exception("refresh_site_idea_live branch degraded")

        if sl_due and not sr_due:
            branches.append(("site_live", _site_live_branch()))

        # Launch all DUE branches as keyed background tasks (bounded by the fixed
        # key set). The tick does NOT wait for them — see launch_branches.
        launch_branches(running, branches, asyncio.create_task)
        await asyncio.sleep(tick_sleep_sec(_market_now()))
