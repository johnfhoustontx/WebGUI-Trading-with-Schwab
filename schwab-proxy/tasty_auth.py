"""tastytrade auth: an access token and a DXLink quote token, one shared backoff.

Secrets (client secret, refresh token, any token value) are never logged and
never put in ``state()``: a failure is reported by HTTP status or exception
class name only.
"""
import logging
import os
import threading
import time

import requests

log = logging.getLogger("tasty_auth")

BASE_URL = "https://api.tastyworks.com"
USER_AGENT = "neuralstrike-proxy/1.0"
HTTP_TIMEOUT_SEC = 15
ACCESS_RENEW_SEC = 10 * 60        # lives 15 minutes; renew at 10
QUOTE_RENEW_SEC = 20 * 60 * 60    # lives 24 hours; renew at 20
BACKOFF_START_SEC = 60.0


def _floor1(value, default):
    try:
        return max(1, int(value))
    except (TypeError, ValueError, OverflowError):
        return default


class TastyAuth:
    def __init__(self, client_id, client_secret, refresh_token, *, post=None,
                 get=None, clock=time.monotonic, backoff_max_min=60,
                 alarm_after=3):
        self._client_id = client_id
        self._secret = client_secret
        self._refresh = refresh_token
        self._post = post or requests.post
        self._get = get or requests.get
        self._clock = clock
        self._max_backoff = _floor1(backoff_max_min, 60) * 60.0
        self._alarm_after = _floor1(alarm_after, 3)
        self._lock = threading.Lock()
        self._access = None
        self._access_at = 0.0
        self._quote = None          # (token, url)
        self._quote_at = 0.0
        self._failures = 0
        self._reason = None
        self._backoff = 0.0
        self._retry_at = 0.0

    @classmethod
    def from_env(cls, **kw):
        cid = os.environ.get("TASTY_CLIENT_ID")
        sec = os.environ.get("TASTY_CLIENT_SECRET")
        ref = os.environ.get("TASTY_REFRESH_TOKEN")
        if not (cid and sec and ref):
            return None
        return cls(cid, sec, ref, **kw)

    # -- backoff -----------------------------------------------------------
    def _blocked(self):
        return self._failures > 0 and self._clock() < self._retry_at

    def _fail(self, what, reason):
        self._failures += 1
        self._reason = reason
        self._backoff = (BACKOFF_START_SEC if self._backoff <= 0
                         else min(self._backoff * 2, self._max_backoff))
        self._backoff = min(self._backoff, self._max_backoff)
        self._retry_at = self._clock() + self._backoff
        log.warning("tastytrade %s failed (%s); failures=%d, next try in %ds",
                    what, reason, self._failures, int(self._backoff))

    def _succeed(self):
        self._failures = 0
        self._reason = None
        self._backoff = 0.0
        self._retry_at = 0.0

    # -- calls -------------------------------------------------------------
    def _headers(self, extra=None):
        h = {"User-Agent": USER_AGENT}
        if extra:
            h.update(extra)
        return h

    def _refresh_access(self):
        """Caller holds the lock. Returns the token or None."""
        if self._blocked():
            return None
        try:
            r = self._post(
                BASE_URL + "/oauth/token",
                json={"grant_type": "refresh_token",
                      "refresh_token": self._refresh,
                      "client_secret": self._secret},
                headers=self._headers({"Content-Type": "application/json"}),
                timeout=HTTP_TIMEOUT_SEC)
            if not 200 <= r.status_code < 300:
                self._fail("token refresh", f"HTTP {r.status_code}")
                return None
            tok = (r.json() or {}).get("access_token")
        except Exception as exc:
            self._fail("token refresh", type(exc).__name__)
            return None
        if not tok or not isinstance(tok, str):
            self._fail("token refresh", "no access token in response")
            return None
        self._access, self._access_at = tok, self._clock()
        self._succeed()
        return tok

    def _access_locked(self):
        if (self._access
                and self._clock() - self._access_at < ACCESS_RENEW_SEC):
            return self._access
        return self._refresh_access()

    def access_token(self):
        with self._lock:
            return self._access_locked()

    def quote_token(self, force=False):
        with self._lock:
            if (not force and self._quote
                    and self._clock() - self._quote_at < QUOTE_RENEW_SEC):
                return self._quote
            if self._blocked():
                return None
            access = self._access_locked()
            if not access:
                return None
            try:
                r = self._get(
                    BASE_URL + "/api-quote-tokens",
                    headers=self._headers(
                        {"Authorization": "Bearer " + access}),
                    timeout=HTTP_TIMEOUT_SEC)
                if not 200 <= r.status_code < 300:
                    self._fail("quote token", f"HTTP {r.status_code}")
                    return None
                data = (r.json() or {}).get("data") or {}
                tok, url = data.get("token"), data.get("dxlink-url")
            except Exception as exc:
                self._fail("quote token", type(exc).__name__)
                return None
            if not tok or not url:
                self._fail("quote token", "no quote token in response")
                return None
            self._quote, self._quote_at = (tok, url), self._clock()
            self._succeed()
            return self._quote

    def state(self):
        with self._lock:
            ok = self._failures < self._alarm_after
            wait = max(0.0, self._retry_at - self._clock()) if self._failures else 0.0
            return {"ok": ok,
                    "reason": None if ok else self._reason,
                    "failures": self._failures,
                    "next_try_in_sec": float(wait)}
