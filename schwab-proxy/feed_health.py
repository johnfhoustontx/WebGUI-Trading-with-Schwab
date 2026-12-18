"""When Schwab or tastytrade counts as down.

Pure bookkeeping: no I/O, no secrets. Request threads call ``record_*``, so
state is guarded by a lock. Times are monotonic.
"""
import logging
import math
import threading
import time

log = logging.getLogger("feed_health")


def _floor1(cfg, key, default):
    try:
        return max(1, int(float(cfg.get(key, default))))
    except (TypeError, ValueError, OverflowError, AttributeError):
        return default


def _bad_gamma(contract):
    g = contract.get("gamma") if isinstance(contract, dict) else None
    if isinstance(g, bool) or not isinstance(g, (int, float)):
        return True
    return g == -999 or not math.isfinite(g)


def _count_contracts(chain):
    total = bad = 0
    for side in ("callExpDateMap", "putExpDateMap"):
        for strikes in ((chain or {}).get(side) or {}).values():
            for contracts in (strikes or {}).values():
                for c in contracts or []:
                    total += 1
                    bad += _bad_gamma(c)
    return total, bad


class SchwabHealth:
    def __init__(self, cfg, *, clock=time.monotonic):
        self._streak_limit = _floor1(cfg, "schwab_fail_streak", 5)
        self._bad_pct = _floor1(cfg, "bad_greeks_pct", 50)
        self._clock = clock
        self._lock = threading.Lock()
        self._streak = 0
        self._token_ok = True
        self._token_reason = None
        self._greeks_reason = None
        self._since = clock()
        self._was_down = False

    def _reason_locked(self):
        if not self._token_ok:
            return self._token_reason or "token rejected"
        if self._streak >= self._streak_limit:
            return f"{self._streak} failed requests in a row"
        return self._greeks_reason

    def _settle_locked(self):
        reason = self._reason_locked()
        is_down = reason is not None
        if is_down != self._was_down:
            self._was_down = is_down
            if is_down:
                self._since = None
                log.info("Schwab feed down: %s", reason)
            else:
                self._since = self._clock()
                log.info("Schwab feed up again")

    def record_chain(self, ok, *, status, chain):
        with self._lock:
            if status == 429:
                return
            if not ok:
                if status is None or status >= 500:
                    self._streak += 1
                self._settle_locked()
                return
            total, bad = _count_contracts(chain)
            if total:
                pct = 100.0 * bad / total
                if pct > self._bad_pct:
                    sym = (chain or {}).get("symbol") or "a symbol"
                    self._greeks_reason = (
                        f"Greeks unusable on {pct:.0f}% of {sym}'s contracts")
                    self._settle_locked()
                    return
                self._greeks_reason = None
            self._streak = 0
            self._settle_locked()

    def record_token(self, ok, reason):
        with self._lock:
            self._token_ok = bool(ok)
            self._token_reason = None if ok else (reason or "token rejected")
            self._settle_locked()

    def down(self):
        with self._lock:
            return self._reason_locked() is not None

    def reason(self):
        with self._lock:
            return self._reason_locked()

    def healthy_since(self):
        with self._lock:
            return None if self._reason_locked() is not None else self._since


class TastyHealth:
    def __init__(self, cfg, auth_state, feed_state, newest_event_for, *,
                 in_session, clock=time.monotonic):
        self._grace = _floor1(cfg, "tasty_grace_sec", 60)
        self._stale = _floor1(cfg, "tasty_stale_sec", 30)
        self._auth_state = auth_state
        self._feed_state = feed_state
        self._newest = newest_event_for
        self._in_session = in_session
        start = clock()
        self._lock = threading.Lock()
        self._last_connected = start      # last time seen connected (or start)
        self._connected_since = start     # start of the current connected run
        self._was_connected = True
        self._reason = None
        self._since = start
        self._was_down = False

    def _evaluate(self, now):
        auth = self._auth_state() or {}
        if not auth.get("ok", False):
            return f"tastytrade sign-in failing: {auth.get('reason') or 'unknown'}"
        connected = bool((self._feed_state() or {}).get("connected"))
        if connected:
            if not self._was_connected:
                self._connected_since = now
            self._last_connected = now
        self._was_connected = connected
        if not connected:
            gone = now - self._last_connected
            if gone > self._grace:
                return f"all tastytrade sessions disconnected for {gone:.0f} s"
            return None
        if not self._in_session():
            return None
        worst, worst_age = None, 0.0
        warm = (now - self._connected_since) > self._grace
        for sym, t in (self._newest() or {}).items():
            if t is None:
                if warm and worst_age < float("inf"):
                    worst, worst_age = sym, float("inf")
                continue
            age = now - t
            if age > self._stale and age > worst_age:
                worst, worst_age = sym, age
        if worst is None:
            return None
        if worst_age == float("inf"):
            return f"no data for {worst} yet"
        return f"no data for {worst} for {worst_age:.0f} s"

    def down(self, now):
        with self._lock:
            reason = self._evaluate(now)
            self._reason = reason
            is_down = reason is not None
            if is_down != self._was_down:
                self._was_down = is_down
                if is_down:
                    self._since = None
                    log.info("tastytrade feed down: %s", reason)
                else:
                    self._since = now
                    log.info("tastytrade feed up again")
            return is_down

    def reason(self):
        with self._lock:
            return self._reason

    def healthy_since(self):
        with self._lock:
            return self._since
