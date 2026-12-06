"""Server-side portfolio scheduler (Task #21).

Builds the portfolio model, then consumes the proxy's SSE streams on two
background threads (stocks on ``/stream/quotes``, option legs' marks on
``/stream/options``) — replacing the legacy GUI-side ``ui.timer`` stream polling.
Each tick is applied to the shared raw model in memory; this async loop
throttle-publishes the re-formatted display payload (at most every
``PUBLISH_INTERVAL_SEC`` when there are pending ticks) and triggers a full
rebuild periodically — or immediately when the GUI "Refresh" command set the
``rebuild_requested`` flag — restarting the stream on the fresh holdings.

The blocking ``loop`` + ``_stream_worker`` own their sleep/SSE cadence and run
the BLOCKING handlers in the default executor so the event loop stays responsive
(the same shape as the other services' loops). The pure decision helper ``rebuild_due`` and
the tick application ``apply_tick_to_state`` are unit-tested; the loop is wired
into the scaffold as ``make_app(scheduler=loop)``.
"""
import asyncio
import datetime as _dt
import logging
import threading
import time
from zoneinfo import ZoneInfo

from services import _degrade, _heartbeat
from services.portfolio_svc import compute, digest, events, handlers, progress, stop_alerts
from services.portfolio_svc.state import STATE
from shared import market_calendar as mc
from shared import portfolio_config

_log = logging.getLogger("portfolio_svc.scheduler")

PUBLISH_INTERVAL_SEC = 2      # publish at most this often when ticks are pending
# The PERIODIC full rebuild (the positions read again from Schwab) runs every
# ``config/portfolio.toml [refresh] positions_sec`` in the regular session and
# every ``offhours_sec`` outside it, where the model barely changes. Both are
# read each cycle, so a saved change needs no restart. An explicit "Refresh"
# command rebuilds at once (it bypasses this gate).
RECONNECT_WAIT_SEC = 3.0      # base pause before reconnecting a dropped stream
RECONNECT_WAIT_MAX_SEC = 60.0  # cap on the exponential reconnect backoff

# ── Market-hours gate (mirrors options_svc/scheduler.py) ───────────────────
_CT = ZoneInfo("America/Chicago")
# The 08:30-15:00 CT window and the NYSE holiday set both come from
# shared/market_calendar.py now (config-driven + derived — no yearly edit).


def _is_rth(now):
    """Whether ``now`` is within Mon–Fri regular trading hours (holidays excl.).

    INCLUSIVE at both ends, which is exactly ``mc.is_regular_hours`` — unlike
    ``sentiment_svc``'s same-named gate, whose close is exclusive."""
    return mc.is_regular_hours(now)


def _market_now():
    return _dt.datetime.now(_CT)


def rebuild_due(secs_since_rebuild, rebuild_requested, *,
                interval=None, offhours_interval=None, now=None):
    """Whether the loop should do a full PERIODIC rebuild this cycle.

    An explicit ``rebuild_requested`` (a user "Refresh" command) always forces a
    rebuild, bypassing the market gate. Otherwise the periodic rebuild fires at
    ``interval`` during regular trading hours and at ``offhours_interval``
    off-hours/weekends/holidays. Either one left out is read from
    ``config/portfolio.toml [refresh]``. ``now`` defaults to the CT market clock.
    """
    if rebuild_requested:
        return True
    if interval is None or offhours_interval is None:
        settings = portfolio_config.refresh()
        interval = settings["positions_sec"] if interval is None else interval
        offhours_interval = (settings["offhours_sec"] if offhours_interval is None
                             else offhours_interval)
    now = now or _market_now()
    threshold = interval if _is_rth(now) else offhours_interval
    return secs_since_rebuild >= threshold


def reconnect_delay(consecutive_failures, *, base=RECONNECT_WAIT_SEC,
                    cap=RECONNECT_WAIT_MAX_SEC):
    """Capped exponential backoff for stream reconnects (pure).

    ``consecutive_failures`` is the count of failed connect attempts so far (0 =
    the first reconnect). The delay doubles each failure — ``base·2**n`` — capped
    at ``cap`` so a permanently-broken stream (e.g. auth-broken) backs off to a
    slow poll instead of hammering the proxy every ``base`` seconds all day. A
    successful connection resets ``consecutive_failures`` to 0 at the call site.
    """
    n = max(0, int(consecutive_failures))
    return min(base * (2 ** n), cap)


def stop_check_due(secs_since_check, interval_sec) -> bool:
    """Whether the stop monitor's next check is due (pure). The loop wakes
    every ``PUBLISH_INTERVAL_SEC``, so a shorter interval acts as that."""
    return secs_since_check >= interval_sec


def apply_tick_to_state(state, tick, apply=None) -> None:
    """Apply one streamed tick to the shared raw model; mark dirty. ``apply``
    is the rule (``compute.apply_tick`` for a stock tick by default)."""
    apply = apply or compute.apply_tick
    last = tick.get("last") if apply is compute.apply_tick else None
    with state.lock:
        # What events.py reads an option trade's stock price from.
        if isinstance(last, (int, float)) and last > 0 and tick.get("symbol"):
            state.prices[tick["symbol"]] = (float(last), time.monotonic())
        state.raw_model = apply(state.raw_model, tick)
        state.dirty = True


def _stream_spec(kind):
    """``(symbols_fn, data method name, apply_fn, owns_badge)`` for a stream.

    Two streams, one thread each: ``quotes`` is the proxy's EQUITY stream
    (stocks, ETFs, the sector ETFs) and drives the live/manual badge;
    ``options`` is ``/stream/options`` for the option legs, whose ticks carry
    Schwab's MARK (``compute.apply_option_tick``). The equity stream cannot
    quote an option: it answered them with zeros (2026-11-24). Resolved per
    call, so a test's monkeypatch of ``compute`` reaches it."""
    if kind == "options":
        return (compute.option_stream_symbols, "stream_options",
                compute.apply_option_tick, False)
    return compute.stream_symbols, "stream_quotes", compute.apply_tick, True


STREAM_KINDS = ("quotes", "options")


def stream_symbol_sets(state) -> dict:
    """``{kind: frozenset of symbols}`` each stream would subscribe to on the
    current model; ``None`` for a kind whose symbols cannot be read."""
    out = {}
    for kind in STREAM_KINDS:
        symbols_fn = _stream_spec(kind)[0]
        try:
            out[kind] = frozenset(symbols_fn(state.raw_model) or ())
        except Exception:  # noqa: BLE001 - unreadable reads as "changed"
            out[kind] = None
    return out


def streams_need_restart(before, after) -> bool:
    """Whether a rebuild changed what either stream should subscribe to (audit
    API-07). The streams were torn down and reconnected on every 120-second
    rebuild, 639 reconnects a day, while the holdings rarely change. A set that
    could not be read is never "unchanged"."""
    if any(after.get(k) is None or before.get(k) is None for k in STREAM_KINDS):
        return True
    return any(before[k] != after[k] for k in STREAM_KINDS)


def _stream_worker(state, stop, kind="quotes") -> None:
    """Blocking SSE consumer: stream current holdings, apply each tick.

    Reconnects until ``stop`` is set, with CAPPED EXPONENTIAL BACKOFF and a
    per-failure warning log — so a permanently-broken stream (e.g. auth-broken)
    backs off to a slow poll and is diagnosable, instead of silently retrying
    every few seconds all day. The symbol set is read from the current model once
    per (re)connect; a rebuild that changes the symbols restarts this worker
    (the scheduler does that, and keeps it when they did not change), so it
    always streams fresh symbols. Never raises out — a
    connection/parse error is logged, then it pauses and reconnects.
    """
    symbols_fn, method, apply_fn, owns_badge = _stream_spec(kind)
    failures = 0  # consecutive failed connect attempts (for the backoff)
    while not stop.is_set():
        try:
            data = compute.make_data()
            symbols = symbols_fn(state.raw_model)
        except Exception as e:  # noqa: BLE001
            symbols = []
            _log.warning("portfolio %s stream setup failed (attempt %d): %s",
                         kind, failures + 1, e)
        if not symbols:
            if owns_badge:
                state.streaming = False
            failures += 1
            stop.wait(reconnect_delay(failures - 1))
            continue
        if owns_badge:
            state.streaming = True
        connected_ok = True
        try:
            getattr(data, method)(symbols,
                                  lambda t: apply_tick_to_state(state, t, apply_fn),
                                  stop.is_set)
        except Exception as e:  # noqa: BLE001 — never let the stream loop die.
            connected_ok = False
            _log.warning("portfolio %s stream disconnected (attempt %d): %s",
                         kind, failures + 1, e)
        if owns_badge:
            state.streaming = False
        if stop.is_set():
            break
        if connected_ok:
            failures = 0  # a clean stream session resets the backoff
            stop.wait(reconnect_delay(0))
        else:
            failures += 1
            stop.wait(reconnect_delay(failures - 1))


async def loop(bus) -> None:
    """Build once, stream quotes, throttle-publish on ticks, periodic rebuild."""
    state = STATE
    loop_ = asyncio.get_event_loop()

    def _start_stream():
        # One stop for both threads: a rebuild restarts the stocks AND the
        # option legs on the fresh holdings.
        stop = threading.Event()
        for kind in STREAM_KINDS:
            threading.Thread(target=_stream_worker, args=(state, stop, kind),
                             daemon=True, name=f"portfolio-{kind}").start()
        return stop

    # Initial build (defensive — proxy-down publishes an empty model).
    try:
        await loop_.run_in_executor(None, handlers.rebuild, bus, state)
    except Exception:  # noqa: BLE001
        pass
    stop = _start_stream()
    secs_since_rebuild = 0
    secs_since_stop_check = 0
    try:
        while True:
            await asyncio.sleep(PUBLISH_INTERVAL_SEC)
            _heartbeat.tick()
            secs_since_rebuild += PUBLISH_INTERVAL_SEC
            secs_since_stop_check += PUBLISH_INTERVAL_SEC
            try:
                if rebuild_due(secs_since_rebuild, state.rebuild_requested):
                    state.rebuild_requested = False
                    secs_since_rebuild = 0
                    # The streams run on through the rebuild (the model is
                    # swapped under state.lock) and restart only when the
                    # symbols changed (audit API-07).
                    before = stream_symbol_sets(state)
                    await loop_.run_in_executor(None, handlers.rebuild, bus, state)
                    if streams_need_restart(before, stream_symbol_sets(state)):
                        stop.set()  # stop the streams on the old holdings
                        stop = _start_stream()
                elif state.dirty:
                    with state.lock:
                        state.dirty = False
                    await loop_.run_in_executor(None, handlers.publish_current,
                                                bus, state)
                # The stop monitor (notices only; it reads the model the ticks
                # keep current; its one Schwab call is a READ of the orders). It gates itself on
                # its switch and the session, and never raises.
                if stop_check_due(secs_since_stop_check,
                                  portfolio_config.stop_alerts()["interval_sec"]):
                    secs_since_stop_check = 0
                    await loop_.run_in_executor(None, stop_alerts.MONITOR.cycle, state)
                    # After it, so a changed verdict is read against the stop
                    # the monitor has just refreshed.
                    await loop_.run_in_executor(None, progress.NOTIFIER.cycle, state)
                    await loop_.run_in_executor(None, digest.DIGEST.cycle, state)
                    await loop_.run_in_executor(None, events.NOTIFIER.cycle, state)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 — never let the scheduler die.
                _degrade.degraded("portfolio.scheduler")
    finally:
        stop.set()
