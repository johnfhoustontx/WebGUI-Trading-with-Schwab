"""Which option contracts of a symbol the proxy streams from tastytrade.

Every strike of every expiry from today to today + ``days``, plus the
underlying. All-or-nothing per symbol: if the feed refuses any item the
symbol stays as it was and ``ensure`` says False, so the router keeps the
whole symbol on Schwab rather than serving half a chain. The nested chain
is fetched once per symbol per day (a newly listed expiry is picked up by
that daily re-fetch). Freshness uses the feed's monotonic clock.
"""
import logging
import math
import threading
import time
from datetime import timedelta

import tasty_chain
from shared import feeds_config

log = logging.getLogger("chain_subscriptions")

OPTION_EVENTS = ("Quote", "Trade", "Summary", "Greeks")
#: Summary carries the underlying's previous close (the chain's ``close``).
UNDERLYING_EVENTS = ("Quote", "Trade", "Summary")
#: First wait after a failed fetch; it doubles on each failure in a row up to
#: ``nested_backoff_max_sec`` and is reset by a success.
FAIL_BACKOFF_SEC = 60.0


class _State:
    def __init__(self, day, contracts, underlying, items, code=None,
                 centre=None, pool=None):
        self.day = day
        self.contracts = contracts
        self.underlying = underlying
        self.items = items
        # futures only: the contract code, the price the band was cut
        # around, and the day's whole window (re-cut without a re-fetch)
        self.code = code
        self.centre = centre
        self.pool = pool


class ChainSubscriptions:
    def __init__(self, feed, get_nested, *, days, clock=time.monotonic,
                 refusal_backoff_sec=900.0, nested_backoff_max_sec=1800.0):
        self._feed = feed
        self._get_nested = get_nested
        self._days = int(days)
        self._clock = clock
        self._refusal_backoff = float(refusal_backoff_sec)
        self._fail_max = max(FAIL_BACKOFF_SEC, float(nested_backoff_max_sec))
        self._fail_wait = {}
        self._lock = threading.Lock()
        self._state = {}
        self._guards = {}
        self._retry_at = {}

    def _guard(self, symbol):
        with self._lock:
            return self._guards.setdefault(symbol, threading.Lock())

    def ensure(self, symbol, today, reserve=False):
        with self._guard(symbol):
            with self._lock:
                st = self._state.get(symbol)
                if st is not None and st.day == today:
                    return True
                if self._clock() < self._retry_at.get(symbol, float("-inf")):
                    return False
            underlying = feeds_config.tasty_name(symbol)
            try:
                contracts = tasty_chain.parse_nested(
                    self._get_nested(underlying),
                    roots=feeds_config.option_roots(symbol))
            except Exception as exc:
                return self._failed(symbol, type(exc).__name__)
            end = today + timedelta(days=self._days)
            window = [c for c in contracts if today <= c.expiration <= end]
            if not window:
                return self._failed(symbol, "NoContracts")
            want = {(t, underlying) for t in UNDERLYING_EVENTS}
            for c in window:
                want.update((t, c.streamer_symbol) for t in OPTION_EVENTS)
            return self._apply(symbol, want, st, _State(
                today, window, underlying, want), reserve)

    def _apply(self, symbol, want, st, final, reserve):
        """Move the symbol's subscriptions from what ``st`` holds to ``want``,
        all-or-nothing for the additions, then record ``final``. Shared by the
        equity chain and the banded futures chain."""
        held = st.items if st is not None else set()
        new = sorted(want - held)
        drop = sorted(held - want)
        if new:
            try:
                accepted = list(self._feed.subscribe(new, reserve=reserve))
            except Exception as exc:
                self._undo(new)
                return self._failed(symbol, "subscribe " + type(exc).__name__)
            if len(accepted) < len(new):
                self._undo(accepted)
                log.warning("chain subscribe refused for %s (%d items)",
                            symbol, len(new))
                with self._lock:
                    self._retry_at[symbol] = self._clock() + self._refusal_backoff
                return False
        if drop:
            try:
                self._feed.unsubscribe(drop)
            except Exception as exc:
                # keep the undropped items in state so they are retried
                with self._lock:
                    if st is not None:
                        st.items = want | set(drop)
                    else:
                        self._state[symbol] = _State(
                            None, [], final.underlying, want | set(drop))
                return self._failed(symbol, "unsubscribe " + type(exc).__name__)
        with self._lock:
            self._state[symbol] = final
            self._retry_at.pop(symbol, None)
            self._fail_wait.pop(symbol, None)
        return True

    def serving(self, symbol, front, today):
        """Whether the band held for ``symbol`` is today's, for ``front``'s
        contract, and was cut around a price."""
        return self._serving(self._get(symbol), front, today)

    def band_centre(self, symbol):
        st = self._get(symbol)
        return st.centre if st else None

    def ensure_futures(self, symbol, today, front, price, settled_on=None):
        """Subscribe a future's own events always and, once ``price`` is a
        finite number above 0, its options inside ``band_pct`` of the price
        over the window, on the normal connections. Re-cut when the day or the
        contract changed or the price moved more than ``recentre_pct`` from the
        centre; only the strikes that left the band are dropped."""
        sec = feeds_config.section("futures")
        band = _positive(sec.get("band_pct"), 5.0)
        recentre = _positive(sec.get("recentre_pct"), 2.0)
        px = _price(price)
        with self._guard(symbol):
            with self._lock:
                st = self._state.get(symbol)
            same = (st is not None and st.code == front.code
                    and st.day == today)
            with self._lock:
                waiting = self._clock() < self._retry_at.get(symbol, float("-inf"))
            if px is None:
                if waiting:
                    # a refused subscribe waits out its backoff, logged once
                    return self._serving(st, front, today)
                if st is not None and st.code == front.code:
                    # yesterday's band is not today's: keep it held until a
                    # price arrives and the re-cut runs, but do not serve it
                    return self._serving(st, front, today)
                self._futures_underlying(symbol, front, today, st)
                return False
            if st is not None and st.code != front.code:
                # a roll: the old contract's options go at once, whatever the
                # new chain turns out to hold
                if waiting:
                    return False
                if not self._futures_underlying(symbol, front, today, st):
                    return False
                st = self._get(symbol)
            if (same and st.centre is not None and
                    abs(px - st.centre) / st.centre * 100.0 <= recentre):
                return True
            if waiting:
                return self._serving(st, front, today)
            pool = st.pool if same and st.pool is not None else None
            if pool is None:
                try:
                    pool = tasty_chain.parse_nested(
                        self._get_nested(feeds_config.tasty_name(symbol)),
                        underlying=front.code)
                except Exception as exc:
                    return self._failed(symbol, type(exc).__name__)
                end = today + timedelta(days=self._days)
                pool = [c for c in pool if today <= c.expiration <= end]
                if not pool:
                    return self._failed(symbol, "NoContracts")
            lo, hi = px * (1 - band / 100.0), px * (1 + band / 100.0)
            cut = [c for c in pool if lo <= c.strike <= hi
                   and (settled_on is None or c.expiration > settled_on)]
            if not cut:
                return self._failed(symbol, "NoStrikesInBand")
            want = {(t, front.streamer) for t in UNDERLYING_EVENTS}
            for c in cut:
                want.update((t, c.streamer_symbol) for t in OPTION_EVENTS)
            if self._futures_apply(symbol, want, st, _State(
                    today, cut, front.streamer, want, front.code, px, pool)):
                return True
            if self._serving(st, front, today):
                log.warning("futures band for %s is off-centre: centre %s, "
                            "price %s", symbol, st.centre, px)
                return True
            return False

    @staticmethod
    def _serving(st, front, today):
        """Whether the band held is today's, for this contract, and complete."""
        return (st is not None and st.centre is not None
                and st.code == front.code and st.day == today)

    def _futures_underlying(self, symbol, front, today, st):
        want = {(t, front.streamer) for t in UNDERLYING_EVENTS}
        return self._futures_apply(symbol, want, st, _State(
            today, [], front.streamer, want, front.code))

    def _futures_apply(self, symbol, want, st, final):
        # futures always take the normal ([assign]) connections
        return self._apply(symbol, want, st, final, False)

    def _undo(self, items):
        if not items:
            return
        try:
            self._feed.unsubscribe(list(items))
        except Exception as exc:
            log.warning("chain rollback failed: %s", type(exc).__name__)

    def _failed(self, symbol, kind):
        with self._lock:
            last = self._fail_wait.get(symbol)
            wait = (FAIL_BACKOFF_SEC if last is None
                    else min(last * 2.0, self._fail_max))
            self._fail_wait[symbol] = wait
            self._retry_at[symbol] = self._clock() + wait
        log.warning("nested chain unavailable for %s: %s; next try in %.0f s",
                    symbol, kind, wait)
        return False

    def retry_now(self):
        """Forget every wait after a failure: the next ``ensure`` asks at once."""
        with self._lock:
            self._retry_at.clear()
            self._fail_wait.clear()

    def release(self, symbol):
        with self._guard(symbol):
            with self._lock:
                st = self._state.pop(symbol, None)
            if st is not None and st.items:
                self._feed.unsubscribe(sorted(st.items))

    def _get(self, symbol):
        with self._lock:
            return self._state.get(symbol)

    def contracts(self, symbol):
        st = self._get(symbol)
        return list(st.contracts) if st else []

    def underlying_streamer(self, symbol):
        st = self._get(symbol)
        return st.underlying if st else feeds_config.tasty_name(symbol)

    def warm(self, symbol):
        st = self._get(symbol)
        if st is None:
            return False
        for c in st.contracts:
            row = self._feed.book.get(c.streamer_symbol)
            if not row or "Greeks" not in row or "Summary" not in row:
                return False
        return True

    def fresh(self, symbol, now, max_sec):
        st = self._get(symbol)
        if st is None:
            return False
        names = [st.underlying] + [c.streamer_symbol for c in st.contracts]
        for n in names:
            t = self._feed.book.newest([n])
            if t is None or now - t > max_sec:
                return False
        return True

    def symbols(self):
        with self._lock:
            return list(self._state)


def _price(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) and value > 0 else None


def _positive(value, default):
    p = _price(value)
    return p if p is not None else default
