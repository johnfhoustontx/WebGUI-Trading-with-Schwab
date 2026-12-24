"""tastytrade auth: an access token and a DXLink quote token, one shared backoff.

Secrets (client secret, refresh token, any token value) are never logged and
never put in ``state()``: a failure is reported by HTTP status, tastytrade's own
error words once ``_words`` has passed them, or the exception class name.
"""
import logging
import os
import re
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
# The OAuth codes that mean the client secret or the grant itself is no longer
# accepted, so trying again cannot help. Anything else may be an outage.
REFUSED_CODES = frozenset({"invalid_grant", "invalid_client",
                           "unauthorized_client"})
_PLAIN = re.compile(r"[A-Za-z0-9 _.,'()-]{1,80}")
_LONGEST_WORD = 24                # a longer run could be a token


def _floor1(value, default):
    try:
        return max(1, int(value))
    except (TypeError, ValueError, OverflowError):
        return default


def _refusal(resp):
    """``(code, description)`` of a failed OAuth answer; "" for a part that is
    missing or not text. Never raises."""
    try:
        body = resp.json()
    except Exception:  # noqa: BLE001 - an outage page is not JSON
        return "", ""
    if not isinstance(body, dict):
        return "", ""
    code = body.get("error_code") or body.get("error")
    words = body.get("error_description")
    return (code if isinstance(code, str) else "",
            words if isinstance(words, str) else "")


class _Call:
    """Failure and backoff bookkeeping for one kind of call."""

    def __init__(self):
        self.failures = 0
        self.reason = None
        self.backoff = 0.0
        self.retry_at = 0.0
        self.refused = 0          # credential refusals in a row
        self.stopped = False      # refused too often: no automatic try


class TastyAuth:
    """Two locks: ``_http`` serialises refreshes (held across the HTTP call);
    ``_lock`` only guards the fields and is never held across HTTP, so
    ``state()`` never waits on a slow refresh."""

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
        self._http = threading.Lock()
        self._lock = threading.Lock()
        self._access = None
        self._access_at = 0.0
        self._quote = None          # (token, url)
        self._quote_at = 0.0
        self._calls = {"access": _Call(), "quote": _Call()}

    @classmethod
    def from_env(cls, **kw):
        cid = os.environ.get("TASTY_CLIENT_ID")
        sec = os.environ.get("TASTY_CLIENT_SECRET")
        ref = os.environ.get("TASTY_REFRESH_TOKEN")
        if not (cid and sec and ref):
            return None
        return cls(cid, sec, ref, **kw)

    # -- backoff (each helper takes self._lock itself) ----------------------
    def _blocked(self, name):
        with self._lock:
            c = self._calls[name]
            return c.stopped or (c.failures > 0
                                 and self._clock() < c.retry_at)

    def _words(self, *texts):
        """The first text that is safe to show and log: short, plain, holding
        none of our secrets and no run long enough to be a token. Else ""."""
        for text in texts:
            if (_PLAIN.fullmatch(text)
                    and all(len(w) <= _LONGEST_WORD for w in text.split())
                    and self._secret not in text
                    and self._refresh not in text):
                return text
        return ""

    def _fail(self, name, what, reason, refused=False):
        with self._lock:
            c = self._calls[name]
            c.failures += 1
            c.reason = reason
            c.backoff = (BACKOFF_START_SEC if c.backoff <= 0
                         else min(c.backoff * 2, self._max_backoff))
            c.backoff = min(c.backoff, self._max_backoff)
            c.retry_at = self._clock() + c.backoff
            c.refused = c.refused + 1 if refused else 0
            c.stopped = c.refused >= self._alarm_after
            n, b, stopped = c.failures, int(c.backoff), c.stopped
        if stopped:
            log.warning("tastytrade %s failed (%s); failures=%d: the credentials "
                        "are refused, not trying again until a restart",
                        what, reason, n)
            return
        log.warning("tastytrade %s failed (%s); failures=%d, next try in %ds",
                    what, reason, n, b)

    def _succeed(self, name):
        with self._lock:
            c = self._calls[name]
            c.failures, c.reason, c.backoff, c.retry_at = 0, None, 0.0, 0.0
            c.refused, c.stopped = 0, False

    # -- calls -------------------------------------------------------------
    def _headers(self, extra=None):
        h = {"User-Agent": USER_AGENT}
        if extra:
            h.update(extra)
        return h

    def _cached_access(self):
        with self._lock:
            if (self._access
                    and self._clock() - self._access_at < ACCESS_RENEW_SEC):
                return self._access
        return None

    def _access_http(self):
        """Caller holds ``_http``. Returns the token or None."""
        tok = self._cached_access()
        if tok:
            return tok
        if self._blocked("access"):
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
                code, text = _refusal(r)
                words = self._words(text, code)
                self._fail("access", "token refresh",
                           f"HTTP {r.status_code}" + (f", {words}" if words else ""),
                           refused=(r.status_code in (400, 401)
                                    and code in REFUSED_CODES))
                return None
            tok = (r.json() or {}).get("access_token")
        except Exception as exc:
            self._fail("access", "token refresh", type(exc).__name__)
            return None
        if not tok or not isinstance(tok, str):
            self._fail("access", "token refresh", "no access token in response")
            return None
        with self._lock:
            self._access, self._access_at = tok, self._clock()
        self._succeed("access")
        return tok

    def invalidate_access(self):
        """Drop the cached access token (a call was refused with 401), so the
        next ``access_token`` refreshes it. Logs nothing about the token."""
        with self._lock:
            self._access = None
            self._access_at = 0.0

    def access_token(self):
        tok = self._cached_access()
        if tok:
            return tok
        with self._http:
            return self._access_http()

    def quote_token(self, force=False):
        def cached():
            with self._lock:
                if (not force and self._quote
                        and self._clock() - self._quote_at < QUOTE_RENEW_SEC):
                    return self._quote
            return None

        hit = cached()
        if hit:
            return hit
        with self._http:
            hit = cached()
            if hit:
                return hit
            if self._blocked("quote"):
                return None
            access = self._access_http()
            if not access:
                return None
            try:
                r = self._get(
                    BASE_URL + "/api-quote-tokens",
                    headers=self._headers(
                        {"Authorization": "Bearer " + access}),
                    timeout=HTTP_TIMEOUT_SEC)
                if r.status_code == 401:
                    with self._lock:       # the access token is stale
                        self._access = None
                if not 200 <= r.status_code < 300:
                    self._fail("quote", "quote token", f"HTTP {r.status_code}")
                    return None
                data = (r.json() or {}).get("data") or {}
                tok, url = data.get("token"), data.get("dxlink-url")
            except Exception as exc:
                self._fail("quote", "quote token", type(exc).__name__)
                return None
            if not tok or not url:
                self._fail("quote", "quote token",
                           "no quote token in response")
                return None
            with self._lock:
                self._quote, self._quote_at = (tok, url), self._clock()
            self._succeed("quote")
            return self._quote

    def retry_failing(self):
        """Try again whatever is failing, once its backoff has passed. Returns
        whether nothing is past the alarm now.

        While the feed counts as down nothing else asks for a token: the chain
        lists are not fetched and an open connection needs none. Without this
        the sign-in is never tried again and the feed stays down for good (the
        2026-12-22 outage). Refused credentials are the exception: after
        ``alarm_after`` refusals in a row only ``sign_in_again`` tries."""
        with self._lock:
            failing = {n for n, c in self._calls.items() if c.failures}
        if "access" in failing:
            self.access_token()
        if "quote" in failing:
            self.quote_token(force=True)
        return self.state()["ok"]

    def sign_in_again(self):
        """Sign in afresh NOW, past the backoff and a stop: a new access token
        and a new quote token. ``(ok, reason)``. A failure keeps the quote token
        held, and one more refusal of stopped credentials stops them again."""
        with self._lock:
            self._access, self._access_at = None, 0.0
            for c in self._calls.values():
                c.retry_at = 0.0
                c.stopped = False
        if self.quote_token(force=True):
            return True, None
        with self._lock:
            why = [c.reason for c in self._calls.values() if c.failures]
        return False, why[0] if why else "no token"

    def state(self):
        with self._lock:
            now = self._clock()
            bad = [(n, c) for n, c in self._calls.items()
                   if c.failures >= self._alarm_after]
            failing = [c for c in self._calls.values() if c.failures]
            wait = max((max(0.0, c.retry_at - now) for c in failing),
                       default=0.0)
            stopped = any(c.stopped for c in failing)
            return {"ok": not bad,
                    "reason": ("; ".join(f"{n}: {c.reason}" for n, c in bad)
                               if bad else None),
                    "failures": max((c.failures for c in failing), default=0),
                    "stopped": stopped,
                    "next_try_in_sec": None if stopped else float(wait)}
