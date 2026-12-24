"""The second market-data feed (tastytrade), wired behind config/feeds.toml.

``start`` reads the mode ONCE: ``off`` (or no tastytrade credentials) builds
nothing and returns None, and the proxy is exactly what it was. For
``shadow`` / ``on`` it builds the auth, the DXLink feed, the subscriptions,
both feeds' health and the router, and starts two daemon threads: the
minute tick (``feeds-tick``) and a small worker for the work that need not
hold up a response (``feeds-work``). After that the mode is read on every
request, so shadow and on switch without a restart, and a runtime that reads
``off`` answers as off.

The Schwab path is untouchable. Any exception raised by this module's own
work on a request is counted (``_degrade.degraded("feeds")``) and the request
is answered by Schwab exactly as without it. The request path never blocks
on tastytrade: it reads the router, the subscriptions and the in-memory book;
``ensure``, ``subscribe`` and the REST fetch run on the tick thread only.

Design: docs/plans/2026-12-18-dual-feed-market-data-design.md
"""
import json
import logging
import math
import queue
import threading
import time
from collections import deque
from datetime import datetime, time as _dtime, timedelta
from urllib.parse import quote as _url_quote
from zoneinfo import ZoneInfo

import requests

import chain_subscriptions
import dxlink_feed
import feed_health
import feed_router
import market_store
import shadow_compare
import tasty_auth
import tasty_chain
import tasty_futures
from services import _degrade
from shared import feeds_config
from shared import market_calendar
from shared import quotes as _quotes
from shared import symbols as _symbols
from shared.numeric import finite, parsed_finite

log = logging.getLogger("feeds_runtime")

CT = ZoneInfo("America/Chicago")
SCHWAB = feed_router.SCHWAB
TASTY = feed_router.TASTY
#: ``Served.kind`` of an answer built from the tastytrade stream.
TASTY_KIND = "tastytrade"
#: ``Served.kind`` values that mean Schwab was actually called. A stored
#: answer (hit / subset / coalesced / composed) says nothing about Schwab.
SCHWAB_CALLED = frozenset({"miss", "partial", "pass"})


def _work_queue_max():
    """``[runtime] work_queue_max``: shadow jobs waiting at most; past it a job
    is dropped and counted."""
    return _floor1(feeds_config.section("runtime")["work_queue_max"], 64)


def _health_queue_max():
    """``[runtime] health_queue_max``: stored-body parses waiting at most on
    the feeds-health lane; past it the OLDEST parse is dropped and counted."""
    return _floor1(feeds_config.section("runtime")["health_queue_max"], 256)


def normal_sessions(sessions, standby):
    """DXLink sessions for the assigned symbols. With a failover standby list
    one of the five is kept back as the reserve the cold standby subscribes
    on, so at most four are normal."""
    n = max(1, int(sessions))
    if standby and n >= dxlink_feed.MAX_SESSIONS:
        return dxlink_feed.MAX_SESSIONS - 1
    return n


def _nested_timeout_sec():
    return _floor1(feeds_config.section("tasty")["nested_timeout_sec"], 15)


def _floor1(value, default):
    try:
        return max(1, int(float(value)))
    except (TypeError, ValueError, OverflowError):
        return default


def _band_roll_days():
    """``[futures] band_roll_days``: calendar days before expiry, measured on
    the futures session date (weekends and holidays not skipped), the BAND's
    front contract rolls (0: at the end of the expiry session, 17:00
    Central on the expiry day), held to 0..30. Not the Macro Board's
    ``roll_days_before_expiry``: the window's options sit on the expiring
    contract until it expires."""
    try:
        days = int(feeds_config.section("futures")["band_roll_days"])
    except (KeyError, TypeError, ValueError):
        days = 0
    return min(max(days, 0), 30)


def _today_ct():
    return datetime.now(CT).date()


def _in_session():
    from shared import market_calendar
    return market_calendar.is_session_open(datetime.now(CT))


def _push(title, lines):
    from shared.notify import system_alert
    system_alert.send(title, lines)


def _tasty_getter(auth, get, path_of, what):
    """``fetch(name) -> dict`` for one tastytrade REST path. Raises on no token
    or a non-200, naming only the status: the token and the response body are
    never logged or put in an error."""
    get = get or requests.get

    def fetch(name):
        token = auth.access_token()
        if not token:
            raise RuntimeError("no tastytrade access token")
        r = get(tasty_auth.BASE_URL + path_of(name),
                headers={"User-Agent": tasty_auth.USER_AGENT,
                         "Authorization": "Bearer " + token},
                timeout=_nested_timeout_sec())
        if r.status_code == 401:
            # The cached access token was refused: drop it so the next try
            # signs in afresh instead of failing with it until it ages out.
            invalidate = getattr(auth, "invalidate_access", None)
            if invalidate is not None:
                invalidate()
        if r.status_code != 200:
            raise RuntimeError("%s HTTP %s" % (what, r.status_code))
        return r.json()
    return fetch


def _code(name):
    """tastytrade's product code for a futures symbol: "/ES" -> "ES"."""
    return _url_quote(str(name).lstrip("/"), safe="")


def _nested_path(name):
    if str(name).startswith("/"):
        return "/futures-option-chains/%s/nested" % _code(name)
    return "/option-chains/%s/nested" % _url_quote(str(name), safe="")


def nested_fetcher(auth, *, get=None):
    """``fetch(name) -> dict``: tastytrade's nested option chain for ``name``
    (a name starting with "/" is a future: its futures option chain)."""
    return _tasty_getter(auth, get, _nested_path, "nested chain")


def instruments_fetcher(auth, *, get=None):
    """``fetch(symbol) -> dict``: tastytrade's futures instruments for the
    product behind ``symbol`` ("/ES" -> ``product-code=ES``)."""
    return _tasty_getter(
        auth, get,
        lambda name: "/instruments/futures?product-code=%s" % _code(name),
        "futures instruments")


class _Worker:
    """One daemon thread running submitted jobs in order. ``maxsize`` 0 never
    drops; otherwise a full queue drops the job and counts it."""

    def __init__(self, maxsize, name):
        self._q = queue.Queue(maxsize=maxsize)
        self.dropped = 0
        self._thread = threading.Thread(target=self._run, name=name,
                                        daemon=True)
        self._thread.start()

    def submit(self, fn):
        try:
            self._q.put_nowait(fn)
        except queue.Full:
            self.dropped += 1

    def stop(self):
        try:
            self._q.put_nowait(None)
        except queue.Full:
            pass

    def _run(self):
        while True:
            fn = self._q.get()
            if fn is None:
                return
            try:
                fn()
            except Exception:  # noqa: BLE001 - a job's failure is counted, not fatal
                _degrade.degraded("feeds")


class _HealthLane:
    """Schwab-health records, applied in the order they arrived. A record
    runs at once on the request thread unless a body parse is still queued
    ahead of it; parsing a stored body runs on its own thread
    (``feeds-health``). Records are never dropped. At most ``maxsize`` parses
    wait: past it the OLDEST waiting parse is dropped and counted
    (``dropped``), so a stuck worker cannot grow memory without bound."""

    def __init__(self, threaded, maxsize=256):
        self._cond = threading.Condition()
        self._jobs = deque()            # (is_parse, fn)
        self._parses = 0                # parses waiting in _jobs
        self._pending = 0               # jobs waiting + the one running
        self._max = max(1, int(maxsize))
        self._stopped = False
        self.dropped = 0
        self._thread = None
        if threaded:
            self._thread = threading.Thread(target=self._run, name="feeds-health",
                                            daemon=True)
            self._thread.start()

    def now(self, fn):
        with self._cond:
            if self._thread is None or self._pending == 0:
                fn()
                return
            self._jobs.append((False, fn))
            self._pending += 1
            self._cond.notify()

    def later(self, fn):
        with self._cond:
            if self._thread is None:
                fn()
                return
            if self._parses >= self._max:
                for i, (is_parse, _fn) in enumerate(self._jobs):
                    if is_parse:
                        del self._jobs[i]
                        self._parses -= 1
                        self._pending -= 1
                        self.dropped += 1
                        break
            self._jobs.append((True, fn))
            self._parses += 1
            self._pending += 1
            self._cond.notify()

    def _run(self):
        while True:
            with self._cond:
                while not self._jobs and not self._stopped:
                    self._cond.wait()
                if self._stopped:
                    return
                is_parse, fn = self._jobs.popleft()
                if is_parse:
                    self._parses -= 1
            try:
                fn()
            except Exception:  # noqa: BLE001 - a job's failure is counted, not fatal
                _degrade.degraded("feeds")
            finally:
                with self._cond:
                    self._pending -= 1
                    self._cond.notify_all()

    def wait_busy(self, timeout):
        """For tests: wait until a job is running and none is waiting."""
        end = time.monotonic() + timeout
        with self._cond:
            while not (self._pending == 1 and not self._jobs):
                left = end - time.monotonic()
                if left <= 0:
                    return False
                self._cond.wait(left)
            return True

    def drain(self, timeout):
        """For tests and shutdown: wait until nothing is waiting or running."""
        end = time.monotonic() + timeout
        with self._cond:
            while self._pending:
                left = end - time.monotonic()
                if left <= 0:
                    return False
                self._cond.wait(left)
            return True

    def stop(self):
        with self._cond:
            self._stopped = True
            self._cond.notify_all()


def _payload(served):
    """The JSON object of a gateway answer (parsing a stored body)."""
    if served.body is not None:
        return json.loads(served.body)
    return served.data


class FeedsRuntime:
    def __init__(self, gateway, *, auth, feed, subs, router, schwab_health,
                 tasty_health, compare_every_sec, today, clock, notify,
                 fresh_sec=5.0, failure_dedupe_sec=1.0, submit=None,
                 get_instruments=None, now_ct=None):
        self._gateway = gateway
        self.auth = auth
        self.feed = feed
        self.subs = subs
        self.router = router
        self.schwab_health = schwab_health
        self.tasty_health = tasty_health
        self._compare_every = float(compare_every_sec)
        self._today = today
        self._clock = clock
        self._notify = notify
        self._worker = None
        self._submit = submit
        self._health = _HealthLane(threaded=False)
        self._fresh_sec = float(fresh_sec)
        self._dedupe_sec = float(failure_dedupe_sec)
        self._failed_at = {}         # symbol -> monotonic time of the last counted failure
        self._lock = threading.Lock()
        self._get_instruments = get_instruments
        self._fronts = {}            # futures symbol -> (futures session date, Front)
        self._instr_fail = {}        # futures symbol -> (wait sec, retry at)
        self._now_ct = now_ct or (lambda: datetime.now(CT))
        self._shadow = {}            # symbol -> result (with "at": monotonic)
        self._compared_at = {}       # symbol -> monotonic time of last compare
        self._warm = {}
        self._stop = threading.Event()
        self._tick_thread = None
        self._restart_lock = threading.Lock()
        self._restarted_at = None    # monotonic time of the last restart asked for

    # -- lifecycle ---------------------------------------------------------
    def run_threads(self):
        if self._submit is None:
            self._worker = _Worker(_work_queue_max(), "feeds-work")
            self._submit = self._worker.submit
        self._health = _HealthLane(threaded=True, maxsize=_health_queue_max())
        self.feed.start()
        self._tick_thread = threading.Thread(target=self._tick_loop,
                                             name="feeds-tick", daemon=True)
        self._tick_thread.start()

    def stop(self):
        self._stop.set()
        if self._worker is not None:
            self._worker.stop()
        self._health.stop()
        try:
            self.feed.stop()
        except Exception as exc:  # noqa: BLE001 - shutting down anyway
            log.warning("feed stop failed: %s", type(exc).__name__)

    def restart(self):
        """Sign in to tastytrade again and rebuild its connections:
        ``{"ok": True}``, or ``{"ok": False, "error"}`` (with ``wait_sec`` when
        asked again too soon).

        The sign-in comes FIRST, and a refused one changes nothing: during a
        tastytrade outage the open connections can still be streaming and could
        not be opened again. The cooldown is for tastytrade's own limit:
        repeated failed sign-ins get this address blocked for hours."""
        if feeds_config.mode() not in ("shadow", "on"):
            return {"ok": False, "error": "The tastytrade feed is switched off."}
        least = _floor1(feeds_config.section("tasty")["restart_min_sec"], 60)
        with self._restart_lock:
            now = self._clock()
            if self._restarted_at is not None:
                left = math.ceil(self._restarted_at + least - now)
                if left > 0:
                    return {"ok": False, "wait_sec": left, "error":
                            "It was restarted a moment ago. Try again in "
                            f"{left} seconds."}
            self._restarted_at = now
        ok, reason = self.auth.sign_in_again()
        if not ok:
            log.warning("tastytrade restart: the sign-in failed (%s); "
                        "connections kept", reason)
            return {"ok": False, "error":
                    f"tastytrade did not accept the sign-in ({reason}). Any open "
                    "connections were left as they are."}
        self._forget_waits()
        self.feed.reconnect()
        log.info("tastytrade restart: signed in, reconnecting")
        return {"ok": True}

    def _forget_waits(self):
        """What failed for want of a sign-in is asked again at once."""
        self.subs.retry_now()
        with self._lock:
            self._instr_fail.clear()

    def _keep_signed_in(self):
        """Try a failed sign-in again (it keeps its own backoff). Never raises.
        Everything else that would sign in is skipped while the feed is down."""
        try:
            if (feeds_config.mode() in ("shadow", "on")
                    and not (self.auth.state() or {}).get("ok")
                    and self.auth.retry_failing()):
                log.info("tastytrade sign-in works again")
                self._forget_waits()
        except Exception:  # noqa: BLE001 - the tick must outlive any bug
            _degrade.degraded("feeds")

    def _run_job(self, fn):
        submit = self._submit
        if submit is None:
            fn()
        else:
            submit(fn)

    # -- the minute tick ---------------------------------------------------
    def _tick_loop(self):
        while not self._stop.is_set():
            wait = 60.0 - (time.time() % 60.0)
            if self._stop.wait(wait):
                return
            self.tick_once()

    def tick_once(self):
        """One minute's work: keep the subscriptions, poll tastytrade's
        health, and (mode on) let the router switch. Never raises.

        The futures go LAST: the equity chains take the ``[assign]`` room first,
        so after a restart or a takeover a futures band that does not fit is
        the one refused, never an assigned equity symbol."""
        self._keep_signed_in()
        try:
            mode = feeds_config.mode()
            now = self._clock()
            if mode == "on":
                self.router.tick(now)
            elif mode == "shadow":
                if not self.tasty_health.down(now):
                    today = self._today()
                    for sym in feeds_config.assigned_to_tasty():
                        self.subs.ensure(sym, today, reserve=False)
            if mode in ("on", "shadow"):
                names = set(feeds_config.assigned_to_tasty())
                names.update(feeds_config.failover_to_tasty())
                warm = {s: bool(self.subs.warm(s)) for s in sorted(names)}
                with self._lock:
                    self._warm = warm
        except Exception:  # noqa: BLE001 - the tick must outlive any bug
            _degrade.degraded("feeds")
        self._tick_futures()

    # -- /ES and /NQ ---------------------------------------------------------
    def _front(self, symbol, session):
        """The front contract of ``symbol`` for the futures session dated
        ``session`` (``market_calendar.futures_session_date``, which moves at
        17:00 Central, not at midnight): the instruments are fetched once a
        session and the answer kept. A failed fetch is not asked again until
        its wait is over: 60 s, doubling up to ``[tasty] nested_backoff_max_sec``;
        one success clears it.

        The band follows the SESSION (Ruling L): a contract is kept while its
        expiry date is on or after the session date less ``band_roll_days``,
        so the expiring contract holds the band for its whole expiry session
        (Thu 17:00 -> Fri 16:00) and the band rolls at the next session's
        start (Fri 17:00). ``futures.front_month`` keeps a contract while
        ``day < expiry - roll_days``; asked for the day BEFORE the session,
        that is ``session <= expiry - roll_days``. Its meaning for its other
        callers (the Macro Board's calendar-day roll) is unchanged."""
        with self._lock:
            got = self._fronts.get(symbol)
            failed = self._instr_fail.get(symbol)
        if got is not None and got[0] == session:
            return got[1]
        if failed is not None and self._clock() < failed[1]:
            return None
        try:
            payload = self._get_instruments(symbol)
        except Exception as exc:  # noqa: BLE001 - an expected HTTP refusal
            self._instruments_failed(symbol, failed, str(exc)[:80])
            return None
        front = tasty_futures.front(symbol, payload,
                                    session - timedelta(days=1),
                                    roll_days=_band_roll_days())
        if front is None:
            # A good answer that names no front contract waits like a failure:
            # asking again next minute would find the same list.
            self._instruments_failed(symbol, failed, "no front contract")
            return None
        with self._lock:
            self._instr_fail.pop(symbol, None)
            self._fronts[symbol] = (session, front)
        return front

    def _instruments_failed(self, symbol, failed, why):
        top = float(_floor1(
            feeds_config.section("tasty")["nested_backoff_max_sec"], 1800))
        wait = (chain_subscriptions.FAIL_BACKOFF_SEC if failed is None
                else min(failed[0] * 2.0, top))
        with self._lock:
            self._instr_fail[symbol] = (wait, self._clock() + wait)
        # the message names a status only, never a token or a body
        log.warning("futures instruments for %s unavailable (%s); next "
                    "try in %.0f s", symbol, why, wait)

    def _futures_day(self):
        """``(session date, settled_on, settle_time)`` for futures now: the
        trading date the Globex moment belongs to (rolls at 17:00 Central), the
        expiry date whose options have settled (the Central date from the
        settle time on, else None) and the settle time itself."""
        ct = self._now_ct()
        sec = feeds_config.section("futures")
        try:
            hh, mm = str(sec["settle_time"]).split(":")
            settle = _dtime(int(hh), int(mm))
        except (KeyError, ValueError, TypeError):
            settle = _dtime(15, 0)
        settled_on = ct.date() if ct.time() >= settle else None
        return market_calendar.futures_session_date(ct), settled_on, settle

    def _tick_futures(self):
        """Hold (or release) the futures' bands. Never raises."""
        try:
            symbols = _symbols.futures_gamma_symbols()
            held = set(self.subs.symbols())
            if (feeds_config.mode() not in ("shadow", "on")
                    or feeds_config.futures_gamma() == "off"):
                for sym in symbols:
                    if sym in held:
                        self.subs.release(sym)
                return
            if self.tasty_health.down(self._clock()):
                return
            session, settled_on, _settle = self._futures_day()
            for sym in symbols:
                try:
                    front = self._front(sym, session)
                    if front is None:
                        continue
                    price = tasty_futures.live_price(
                        self.feed.book.get(front.streamer),
                        float(feeds_config.section("futures")["stale_sec"]))
                    self.subs.ensure_futures(sym, session, front, price,
                                             settled_on=settled_on)
                except Exception as exc:  # noqa: BLE001 - one symbol's failure is counted
                    log.warning("futures %s not kept: %s", sym,
                                type(exc).__name__)
                    _degrade.degraded("feeds")
        except Exception:  # noqa: BLE001 - the tick must outlive any bug
            _degrade.degraded("feeds")

    def _futures_chain(self, params):
        """The chain of /ES or /NQ from the stream, or a 503 saying why.
        Never asks Schwab."""
        symbol = str(params.get("symbol") or "").strip().upper()

        def refuse(reason):
            raise market_store.UpstreamError(503, {
                "error": "futures chain unavailable", "reason": reason})

        if feeds_config.futures_gamma() == "off":
            refuse("futures gamma is off")
        if feeds_config.mode() not in ("shadow", "on"):
            refuse("the tastytrade feed is off")
        session, settled_on, settle = self._futures_day()
        with self._lock:
            got = self._fronts.get(symbol)
        # The front kept, whatever calendar day it was looked up on: the band
        # check below is what says it is current. At 00:00 the calendar day
        # moves while the session does not, and the minute's request can come
        # before the minute's tick.
        front = got[1] if got is not None else None
        if front is None or not self.subs.serving(symbol, front, session):
            refuse("not warm: today's strikes are not held yet")
        newest = self.feed.book.newest([front.streamer])
        limit = float(feeds_config.section("futures")["stale_sec"])
        if newest is None or self._clock() - newest > limit:
            refuse("stale: the future has sent nothing in the last %d seconds"
                   % int(limit))
        chain = tasty_chain.build_chain(
            symbol, params, self.subs.contracts(symbol), self.feed.book,
            underlying_streamer=front.streamer, today=session,
            multiplier=front.multiplier, settle_time=settle,
            settled_on=settled_on,
            price=tasty_futures.live_price(
                self.feed.book.get(front.streamer), limit))
        if chain is None:
            refuse("not warm: no price for the future yet")
        return market_store.Served(
            TASTY_KIND, max(0.0, self._clock() - newest), data=chain)

    def _futures_state(self):
        session = self._futures_day()[0]
        held = set(self.subs.symbols())
        off = (feeds_config.futures_gamma() == "off"
               or feeds_config.mode() not in ("shadow", "on"))
        out = {}
        for sym in _symbols.futures_gamma_symbols():
            with self._lock:
                got = self._fronts.get(sym)
            front = got[1] if got is not None else None
            if off:
                out[sym] = {"state": "off", "centre": None, "contracts": 0,
                            "front": None}
                continue
            if front is not None and self.subs.serving(sym, front, session):
                st = "subscribed"
            elif sym in held:
                st = "waiting"
            else:
                st = "not subscribed"
            out[sym] = {"state": st, "centre": self.subs.band_centre(sym),
                        "contracts": len(self.subs.contracts(sym)),
                        "front": front.code if front else None}
        return out

    def on_switch(self, symbol, from_feed, to_feed, reason):
        """The router's switch hook. The router has already logged the
        WARNING line; this pushes it. A failed push is logged, never raised."""
        try:
            self._notify("Market data feed switch",
                         [f"{symbol}: {from_feed} -> {to_feed}",
                          reason or "no reason given"])
        except Exception as exc:  # noqa: BLE001 - an alert must not become a failure
            log.warning("feed switch push failed: %s", type(exc).__name__)

    def newest_events(self):
        """``{symbol: newest monotonic event time of its underlying}`` for
        every symbol held; what TastyHealth calls stale or missing."""
        book = self.feed.book
        # A future is not an equity the router owns: it has its own
        # staleness gate (``[futures] stale_sec``) and must not make
        # tastytrade look dead before its first event arrives.
        futures = set(_symbols.futures_gamma_symbols())
        return {s: book.newest([self.subs.underlying_streamer(s)])
                for s in self.subs.symbols() if s not in futures}

    # -- chains ------------------------------------------------------------
    def chains(self, params, caller, max_age):
        if str(params.get("symbol") or "").strip().upper() in \
                _symbols.futures_gamma_symbols():
            return self._futures_chain(params)
        mode = feeds_config.mode()
        if mode not in ("shadow", "on"):
            return self._gateway.chains(params, caller, max_age)
        route = SCHWAB
        if mode == "on":
            try:
                route, served = self._from_stream(params, max_age)
            except Exception:  # noqa: BLE001 - never costs the Schwab answer
                _degrade.degraded("feeds")
                route, served = SCHWAB, None
            if served is not None:
                return served
        try:
            served = self._gateway.chains(params, caller, max_age)
        except Exception as exc:
            self.after_schwab(params, exc)
            if route == "none":
                if (isinstance(exc, market_store.UpstreamError)
                        and exc.status_code == 429):
                    # Schwab's own rate refusal, as the gateway raises it: the
                    # collector carries a stored chain on a 429.
                    raise
                raise market_store.UpstreamError(503, {
                    "error": "no market-data feed can answer",
                    "reason": self._none_reason()}) from exc
            raise
        self.after_schwab(params, served)
        if mode == "shadow":
            self._maybe_shadow(params, served)
        return served

    def _from_stream(self, params, max_age):
        """``(route, Served or None)``: the stream's answer when the router
        picks tastytrade and the book can build it."""
        symbol = str(params.get("symbol") or "")
        route = self.router.route_chain(symbol, params, max_age, self._clock())
        if route != TASTY:
            return route, None
        underlying = self.subs.underlying_streamer(symbol)
        chain = tasty_chain.build_chain(
            symbol, params, self.subs.contracts(symbol), self.feed.book,
            underlying_streamer=underlying, today=self._today())
        if chain is None:
            return ("none" if self.router.schwab_down() else SCHWAB), None
        newest = self.feed.book.newest([underlying])
        age = max(0.0, self._clock() - newest) if newest is not None else 0.0
        return TASTY, market_store.Served(TASTY_KIND, age, data=chain)

    def _none_reason(self):
        s = self.schwab_health.reason() or "unavailable"
        t = self.tasty_health.reason() or "no warm chain for this symbol"
        return f"Schwab: {s}; tastytrade: {t}"

    # -- Schwab's health -------------------------------------------------
    def after_schwab(self, params, served_or_error):
        """Feed one Schwab chain call's outcome to SchwabHealth. A 429 is
        ignored; an answer the proxy's store gave says nothing about Schwab.

        Requests waiting on one fetch are all handed its failure, so failures
        of one symbol within ``[health] failure_dedupe_sec`` count once: one
        blip must not reach the streak and trip a failover. Records keep
        their arrival order (``_HealthLane``); only parsing a stored body is
        moved off the request thread."""
        try:
            result = served_or_error
            symbol = str((params or {}).get("symbol") or "") or None
            if isinstance(result, market_store.Served):
                if result.kind not in SCHWAB_CALLED:
                    return
                if result.body is None:
                    self._health.now(lambda: self._record_answer(result, symbol))
                else:
                    self._health.later(lambda: self._record_answer(result, symbol))
                return
            if isinstance(result, market_store.UpstreamError):
                status = result.status_code
                if status == 429:
                    return
                status = status if isinstance(status, int) else None
            else:
                status = None
            if not self._first_failure(params):
                return
            self._health.now(lambda: self.schwab_health.record_chain(
                False, status=status, chain=None))
        except Exception:  # noqa: BLE001 - health bookkeeping never costs an answer
            _degrade.degraded("feeds")

    def _first_failure(self, params):
        """Whether this failure is a new one, not one shared with requests
        that waited on the same fetch. Counted failures only start a window."""
        symbol = str((params or {}).get("symbol") or "")
        now = self._clock()
        with self._lock:
            last = self._failed_at.get(symbol)
            if last is not None and now - last < self._dedupe_sec:
                return False
            self._failed_at[symbol] = now
            return True

    def _record_answer(self, served, symbol=None):
        try:
            chain = _payload(served)
            good = (isinstance(chain, dict) and chain.get("status") == "SUCCESS"
                    and (isinstance(chain.get("callExpDateMap"), dict)
                         or isinstance(chain.get("putExpDateMap"), dict)))
            if good:
                self.schwab_health.record_chain(True, status=200, chain=chain,
                                                symbol=symbol)
            else:
                self.schwab_health.record_chain(False, status=500, chain=None)
        except Exception:  # noqa: BLE001 - a malformed chain is counted, not raised
            _degrade.degraded("feeds")

    # -- shadow -------------------------------------------------------------
    def _maybe_shadow(self, params, served):
        try:
            if served.kind not in SCHWAB_CALLED:
                return
            symbol = str(params.get("symbol") or "")
            if symbol not in feeds_config.assigned_to_tasty():
                return
            now = self._clock()
            with self._lock:
                last = self._compared_at.get(symbol)
                if last is not None and now - last < self._compare_every:
                    return
                self._compared_at[symbol] = now
            p = dict(params)
            self._run_job(lambda: self._compare(symbol, p, served, now))
        except Exception:  # noqa: BLE001 - shadow never alters the answer
            _degrade.degraded("feeds")

    def _compare(self, symbol, params, served, at):
        try:
            if not self.subs.warm(symbol):
                result = {"warm": False}
            else:
                tasty = tasty_chain.build_chain(
                    symbol, params, self.subs.contracts(symbol), self.feed.book,
                    underlying_streamer=self.subs.underlying_streamer(symbol),
                    today=self._today())
                if tasty is None:
                    result = {"warm": True, "error": "no underlying price"}
                else:
                    result = {"warm": True,
                              **shadow_compare.compare(_payload(served), tasty)}
            result["at"] = at
            with self._lock:
                self._shadow[symbol] = result
        except Exception:  # noqa: BLE001 - shadow never alters the answer
            _degrade.degraded("feeds")

    # -- quotes -------------------------------------------------------------
    def quotes(self, symbols_csv, caller, max_age):
        """Schwab's, unless mode is on and Schwab is down: then each symbol the
        stream holds an underlying for is built from the book, and Schwab is
        asked for the rest (best effort)."""
        try:
            symbols = list(dict.fromkeys(
                s for s in (p.strip() for p in str(symbols_csv).split(",")) if s))
            held, oldest = {}, 0.0
            now = self._clock()
            if (feeds_config.mode() == "on" and self.schwab_health.down()
                    and not self.tasty_health.down(now)):
                limit = self._fresh_sec
                asked = parsed_finite(max_age)
                if asked is not None and asked >= 0:
                    limit = min(limit, asked)
                held, oldest = self._held_quotes(symbols, now, limit)
        except Exception:  # noqa: BLE001 - never costs the Schwab answer
            _degrade.degraded("feeds")
            held = {}
        if not held:
            return self._gateway.quotes(symbols_csv, caller, max_age)
        rest = [s for s in symbols if s not in held]
        schwab = {}
        if rest:
            try:
                got = _payload(self._gateway.quotes(",".join(rest), caller, max_age))
                schwab = got if isinstance(got, dict) else {}
            except Exception as exc:  # noqa: BLE001 - Schwab is down: best effort
                log.warning("quotes failover: Schwab did not answer for the "
                            "rest: %s", type(exc).__name__)
        merged = {}
        for s in symbols:
            if s in held:
                merged[s] = held[s]
            elif s in schwab:
                merged[s] = schwab[s]
        merged.update((k, v) for k, v in schwab.items() if k not in merged)
        return market_store.Served(TASTY_KIND, oldest, data=merged)

    def _held_quotes(self, symbols, now, limit):
        """``({symbol: Schwab-shaped entry}, age of the oldest)`` for the
        symbols whose underlying's newest event is within ``limit`` seconds."""
        have = set(self.subs.symbols())
        futures = set(_symbols.futures_gamma_symbols())
        book = self.feed.book
        out, oldest = {}, 0.0
        for s in symbols:
            if s not in have or s in futures:
                continue
            name = self.subs.underlying_streamer(s)
            newest = book.newest([name])
            if newest is None or now - newest > limit:
                continue
            q = _quote_from_book(book.get(name))
            if q is not None:
                out[s] = {"symbol": s, "quote": q, "feed": TASTY}
                oldest = max(oldest, now - newest)
        return out, oldest

    # -- /health ------------------------------------------------------------
    def state(self):
        """For ``/health``: non-blocking reads only, no secret. Never raises."""
        mode = feeds_config.mode()
        try:
            auth = self.auth.state() or {}
            feed = self.feed.state() or {}
            now = self._clock()
            sessions = []
            for row in feed.get("sessions") or []:
                last = row.get("last_event_at")
                sessions.append({
                    "id": row.get("id"), "connected": bool(row.get("connected")),
                    "used": row.get("used"),
                    "waiting": row.get("waiting"),
                    "last_event_age_sec": (round(now - last, 1)
                                           if last is not None else None)})
            with self._lock:
                warm = dict(self._warm)
                shadow = {}
                for sym, res in self._shadow.items():
                    res = dict(res)
                    res["age_sec"] = round(now - res.pop("at"), 1)
                    shadow[sym] = res
            return {
                "mode": mode,
                "router": self.router.state(),
                "health": {
                    "schwab": {"down": self.schwab_health.down(),
                               "reason": self.schwab_health.reason(),
                               "bad_greeks_events":
                                   self.schwab_health.bad_greeks_events()},
                    "tastytrade": {"reason": self.tasty_health.reason()}},
                "feed": {"connected": bool(feed.get("connected")),
                         "sessions": sessions},
                "auth": {"ok": bool(auth.get("ok")),
                         "reason": auth.get("reason"),
                         "stopped": bool(auth.get("stopped")),
                         "next_try_in_sec": auth.get("next_try_in_sec")},
                "warm": warm,
                "shadow": shadow,
                "dropped": self._worker.dropped if self._worker else 0,
                "health_dropped": self._health.dropped,
                "futures": self._futures_state(),
            }
        except Exception:  # noqa: BLE001 - /health must answer
            _degrade.degraded("feeds")
            return {"mode": mode, "error": "unavailable"}


def _quote_from_book(row):
    """Schwab's ``quote`` block for one underlying, from what the stream
    holds. A field the stream has no event for is left out, never zero."""
    if not row:
        return None
    q, t, s = row.get("Quote") or {}, row.get("Trade") or {}, row.get("Summary") or {}
    bid, ask = finite(q.get("bidPrice")), finite(q.get("askPrice"))
    mid = _quotes.mid(bid, ask)
    last = finite(t.get("price"))
    if last is None:
        last = mid
    if last is None:
        return None
    out = {"lastPrice": last, "mark": mid if mid is not None else last}
    if bid is not None:
        out["bidPrice"] = bid
    if ask is not None:
        out["askPrice"] = ask
    vol = finite(t.get("dayVolume"))
    if vol is not None:
        out["totalVolume"] = int(vol)
    close = finite(s.get("prevDayClosePrice"))
    if close:
        out["closePrice"] = close
        out["netChange"] = last - close
        out["netPercentChange"] = (last - close) / close * 100.0
    for key, name in (("dayHighPrice", "highPrice"), ("dayLowPrice", "lowPrice"),
                      ("dayOpenPrice", "openPrice")):
        v = finite(s.get(key))
        if v is not None:
            out[name] = v
    return out


def start(gateway, log_=None, *, auth_factory=None, feed_factory=None,
          get_nested=None, get_instruments=None, notify=None, today=None, in_session=None,
          clock=time.monotonic, submit=None, run_threads=True):
    """The runtime, or None when mode is off or tastytrade has no credentials.
    Never raises: a failure to build is logged and the proxy stays Schwab-only."""
    out = log_ or log
    try:
        mode = feeds_config.mode()
        if mode == "off":
            return None
        tasty = feeds_config.section("tasty")
        health_cfg = feeds_config.section("health")
        shadow_cfg = feeds_config.section("shadow")
        auth_factory = auth_factory or tasty_auth.TastyAuth.from_env
        auth = auth_factory(backoff_max_min=tasty["auth_backoff_max_min"],
                            alarm_after=tasty["auth_failures_alarm"])
        if auth is None:
            out.warning("feeds.toml mode is %s but tastytrade credentials are "
                        "missing: Schwab serves everything", mode)
            return None
        feed_factory = feed_factory or dxlink_feed.DxlinkFeed
        sessions = normal_sessions(tasty["sessions"],
                                   feeds_config.failover_to_tasty())
        if sessions < int(tasty["sessions"]):
            out.warning("feeds.toml [tasty] sessions = %s leaves no reserve "
                        "session for the failover standby: using %d",
                        tasty["sessions"], sessions)
        feed = feed_factory(auth, sessions,
                            tasty["max_subscriptions_per_session"],
                            healthy_cycle_sec=_floor1(tasty["healthy_cycle_sec"], 300),
                            changes_per_min=_floor1(
                                tasty["subscription_changes_per_min"], 9000))
        subs = chain_subscriptions.ChainSubscriptions(
            feed, get_nested or nested_fetcher(auth),
            days=_floor1(feeds_config.section("window")["days"], 7), clock=clock,
            refusal_backoff_sec=float(_floor1(tasty["refusal_backoff_sec"], 900)),
            nested_backoff_max_sec=float(
                _floor1(tasty["nested_backoff_max_sec"], 1800)))
        today = today or _today_ct
        schwab_health = feed_health.SchwabHealth(health_cfg, clock=clock)
        holder = {}
        tasty_health = feed_health.TastyHealth(
            health_cfg, auth.state, feed.state,
            lambda: holder["rt"].newest_events(),
            in_session=in_session or _in_session, clock=clock)
        cfg = {name: feeds_config.section(name)
               for name in ("tasty", "window", "failover")}
        router = feed_router.FeedRouter(
            cfg, schwab_health, tasty_health, subs, today=today,
            on_switch=lambda *a: holder["rt"].on_switch(*a))
        rt = FeedsRuntime(
            gateway, auth=auth, feed=feed, subs=subs, router=router,
            schwab_health=schwab_health, tasty_health=tasty_health,
            compare_every_sec=_floor1(shadow_cfg["compare_every_sec"], 60),
            today=today, clock=clock, notify=notify or _push,
            fresh_sec=float(tasty["fresh_sec"]),
            failure_dedupe_sec=float(health_cfg["failure_dedupe_sec"]),
            submit=submit,
            get_instruments=get_instruments or instruments_fetcher(auth))
        holder["rt"] = rt
        if run_threads:
            rt.run_threads()
        out.info("market-data feeds: mode %s, tastytrade runtime started", mode)
        return rt
    except Exception:  # noqa: BLE001 - the proxy must start Schwab-only
        _degrade.degraded("feeds")
        out.warning("tastytrade runtime failed to start: Schwab serves everything")
        return None
