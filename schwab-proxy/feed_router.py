"""Which feed answers each ``/chains`` request, and failover both ways.

``route_chain`` runs on every request: it only reads (``warm``, ``fresh``
and the feeds' health AS THE LAST TICK SAW IT) and never calls ``ensure`` or
anything that can block. ``tick`` runs once a minute off the request path and
is the only thing that changes a symbol's effective owner (a "switch"), so
between ticks a symbol keeps its feed: a blip one request sees cannot flip
its readings from one feed to the other. When the last tick saw a symbol's
owner feed down, a request may still be answered by the other feed (past the
switch cap a healthy feed still answers); each such fallback is counted per
symbol in ``state()["fallbacks"]`` and logged once per symbol per tick. The
cap on switches governs owner changes and notifications, not whether a
request is answered. Every ``now`` passed in must be ``time.monotonic()``
(the health ``healthy_since`` is).
"""
import logging
import threading
from datetime import timedelta

from shared import feeds_config
from shared.numeric import parsed_finite

log = logging.getLogger("feed_router")

SCHWAB = "schwab"
TASTY = "tastytrade"


def _floor1(cfg, key, default):
    try:
        return max(1, int(float(cfg.get(key, default))))
    except (TypeError, ValueError, OverflowError, AttributeError):
        return default


def _pos_float(cfg, key, default):
    try:
        v = float(cfg.get(key, default))
        return v if v >= 0 and v == v and v != float("inf") else default
    except (TypeError, ValueError, OverflowError, AttributeError):
        return default


class FeedRouter:
    def __init__(self, cfg, schwab_health, tasty_health, subs, *,
                 today, on_switch,
                 owner_of=feeds_config.owner_of,
                 to_tasty=feeds_config.failover_to_tasty,
                 assigned=feeds_config.assigned_to_tasty):
        tasty = cfg.get("tasty") or {}
        window = cfg.get("window") or {}
        fo = cfg.get("failover") or {}
        self._fresh_sec = _pos_float(tasty, "fresh_sec", 5.0)
        self._days = _floor1(window, "days", 7)
        self._failback_sec = _floor1(fo, "failback_after_min", 15) * 60
        self._max_switches = _floor1(fo, "max_switches_per_session", 2)
        self._sh = schwab_health
        self._th = tasty_health
        self._subs = subs
        self._today = today
        self._on_switch = on_switch
        self._owner_of = owner_of
        self._to_tasty = to_tasty
        self._assigned = assigned
        self._lock = threading.Lock()
        self._owners = {}
        self._homes = {}             # symbol -> configured owner last seen
        self._counts = {}
        self._fallbacks = {}
        self._warned = set()
        self._day = None
        self._reserved = set()
        self._last = {"schwab": (False, None), "tastytrade": (False, None)}

    def _effective(self, symbol):
        with self._lock:
            got = self._owners.get(symbol)
            if got is None:
                got = self._owners[symbol] = self._owner_of(symbol)
                self._homes[symbol] = got
        return got

    def _tasty_fits(self, symbol, params, max_age, now):
        """Whether the stream holds what this request asks for: an end date
        inside the window, every strike (no ``strikeCount``, ``range`` ALL),
        and data no older than the caller accepts."""
        if not self._subs.warm(symbol):
            return False
        params = params if isinstance(params, dict) else {}
        to = params.get("toDate")
        if not to:
            return False
        try:
            end = _date(str(to))
        except ValueError:
            return False
        if end > self._today() + timedelta(days=self._days):
            return False
        if params.get("strikeCount") not in (None, ""):
            return False
        rng = params.get("range")
        if rng not in (None, "") and str(rng).upper() != "ALL":
            return False
        age = parsed_finite(max_age)
        if age is not None and age >= 0:
            limit = self._fresh_sec if age == 0 else float(age)
            if not self._subs.fresh(symbol, now, limit):
                return False
        return True

    def _fell_back(self, symbol, owner, to_feed):
        with self._lock:
            self._fallbacks[symbol] = self._fallbacks.get(symbol, 0) + 1
            first = symbol not in self._warned
            self._warned.add(symbol)
        if first:
            log.warning("feed fallback %s: %s was down at the last check; "
                        "answered by %s", symbol, owner, to_feed)

    def route_chain(self, symbol, params, max_age, now):
        owner = self._effective(symbol)
        with self._lock:
            schwab_down = self._last[SCHWAB][0]
            tasty_down = self._last[TASTY][0]
        if owner == SCHWAB:
            if not schwab_down:
                return SCHWAB
            if not tasty_down and self._tasty_fits(symbol, params, max_age, now):
                self._fell_back(symbol, SCHWAB, TASTY)
                return TASTY
            return "none"
        if not tasty_down:
            if self._tasty_fits(symbol, params, max_age, now):
                return TASTY
            return SCHWAB if not schwab_down else "none"
        if not schwab_down:
            self._fell_back(symbol, TASTY, SCHWAB)
            return SCHWAB
        return "none"

    def schwab_down(self):
        """Schwab's health as the last tick saw it."""
        with self._lock:
            return self._last[SCHWAB][0]

    # -- tick --------------------------------------------------------------

    def _can_switch(self, symbol):
        with self._lock:
            return self._counts.get(symbol, 0) < self._max_switches

    def _switch(self, symbol, to_feed, reason):
        with self._lock:
            frm = self._owners.get(symbol) or self._homes.get(symbol) or SCHWAB
            self._owners[symbol] = to_feed
            self._counts[symbol] = self._counts.get(symbol, 0) + 1
        log.warning("feed switch %s: %s -> %s (%s)", symbol, frm, to_feed, reason)
        try:
            self._on_switch(symbol, frm, to_feed, reason)
        except Exception as exc:
            log.warning("on_switch failed: %s", type(exc).__name__)

    def tick(self, now):
        schwab_down = bool(self._sh.down())
        tasty_down = bool(self._th.down(now))
        s_reason, t_reason = self._sh.reason(), self._th.reason()
        with self._lock:
            self._last = {"schwab": (schwab_down, s_reason),
                          "tastytrade": (tasty_down, t_reason)}
        today = self._today()
        with self._lock:
            self._warned = set()
            if self._day != today:
                self._day = today
                self._counts = {}
                self._fallbacks = {}
        assigned = list(self._assigned())
        standby = list(self._to_tasty())
        self._sync_homes(assigned + standby)
        switched = set()

        if not tasty_down:
            for sym in assigned:
                self._subs.ensure(sym, today, reserve=False)

        if tasty_down:
            with self._lock:
                owned = [s for s, f in self._owners.items() if f == TASTY]
            for sym in owned:
                if self._can_switch(sym):
                    self._switch(sym, SCHWAB, self._th.reason())
                    switched.add(sym)

        if schwab_down and not tasty_down:
            for sym in standby:
                if self._effective(sym) != SCHWAB:
                    continue
                if self._home(sym) == TASTY:
                    continue
                with self._lock:
                    self._reserved.add(sym)
                self._subs.ensure(sym, today, reserve=True)
                if self._subs.warm(sym) and self._can_switch(sym):
                    self._switch(sym, TASTY, self._sh.reason())
                    switched.add(sym)

        self._failback(now, switched, schwab_down, tasty_down)
        self._release_standby(now)

    def _home(self, symbol):
        with self._lock:
            got = self._homes.get(symbol)
        return got if got is not None else self._owner_of(symbol)

    def _sync_homes(self, extra):
        """Re-read each symbol's configured owner. A symbol whose assignment
        was edited and that is not failed over moves to its new owner at once,
        with no switch counted and no push: an edit is not an outage."""
        with self._lock:
            names = set(self._owners) | set(extra)
        for sym in sorted(names):
            home = self._owner_of(sym)
            with self._lock:
                old = self._homes.get(sym)
                owner = self._owners.get(sym)
                self._homes[sym] = home
                if owner is None:
                    self._owners[sym] = home
                    continue
                if old is None or old == home:
                    continue
                moved = owner == old
                if moved:
                    self._owners[sym] = home
                reserved = sym in self._reserved
            if moved:
                log.info("feed assignment changed %s: %s -> %s", sym, old, home)
            if home == SCHWAB and not reserved:
                try:
                    self._subs.release(sym)
                except Exception as exc:
                    log.warning("release failed: %s", type(exc).__name__)

    def _release_standby(self, now):
        """Give back reserve subscriptions of symbols that are on Schwab once
        Schwab has been healthy as long as a failback needs."""
        since = self._sh.healthy_since()
        with self._lock:
            held = sorted(self._reserved)
        for sym in held:
            if self._home(sym) == TASTY:
                with self._lock:
                    self._reserved.discard(sym)
                continue
            if self._effective(sym) != SCHWAB:
                continue
            if since is None or now - since < self._failback_sec:
                continue
            try:
                self._subs.release(sym)
            except Exception as exc:
                log.warning("release failed: %s", type(exc).__name__)
            with self._lock:
                self._reserved.discard(sym)

    def _failback(self, now, switched, schwab_down, tasty_down):
        with self._lock:
            away = sorted(s for s, f in self._owners.items()
                          if f != self._homes.get(s, f))
        for sym in away:
            if sym in switched or not self._can_switch(sym):
                continue
            home = self._home(sym)
            health = self._sh if home == SCHWAB else self._th
            since = health.healthy_since()
            if since is None or now - since < self._failback_sec:
                continue
            if home == TASTY and not self._subs.warm(sym):
                continue
            self._switch(sym, home, "recovered")
            if home == SCHWAB:
                with self._lock:
                    self._reserved.discard(sym)
                try:
                    self._subs.release(sym)
                except Exception as exc:
                    log.warning("release failed: %s", type(exc).__name__)
            return

    def state(self):
        with self._lock:
            (sd, sr), (td, tr) = self._last["schwab"], self._last["tastytrade"]
            return {"schwab": {"down": sd, "reason": sr},
                    "tastytrade": {"down": td, "reason": tr},
                    "owners": dict(self._owners),
                    "switches": dict(self._counts),
                    "fallbacks": dict(self._fallbacks)}


def _date(text):
    from datetime import date
    return date.fromisoformat(text[:10])
