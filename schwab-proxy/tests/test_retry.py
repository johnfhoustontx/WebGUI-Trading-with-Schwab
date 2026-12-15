"""Bounded-retry behavior for the proxy's Schwab calls.

Reads (TokenManager.api_request and trader_request GET) retry transient
failures up to MAX_RETRIES with backoff. Order POSTs do NOT retry — a lost
response on a submitted order must never be re-sent. time.sleep is patched out
so these run instantly.
"""
import sys
import pathlib

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import schwab_proxy  # noqa: E402


class _FakeResp:
    def __init__(self, status=200, data=None, text=""):
        self.status_code = status
        self._data = data if data is not None else {}
        self.text = text

    def json(self):
        return self._data


class _FakeSession:
    """session.get returning a scripted sequence of responses."""

    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = 0

    def get(self, url, headers=None, params=None, timeout=None):
        self.calls += 1
        # Repeat the last scripted response if the sequence runs short.
        idx = min(self.calls - 1, len(self._responses) - 1)
        r = self._responses[idx]
        if isinstance(r, Exception):
            raise r
        return r


class _FakeTokenMgr:
    """Minimal stand-in for TokenManager to drive api_request directly."""

    def __init__(self, session):
        self.session = session
        self.tokens = {"AccessToken": "tok"}
        self._lock = __import__("threading").Lock()

    def ensure_valid_token(self):
        pass

    def _rate_limit(self):
        pass

    def _refresh(self):
        pass


def _no_sleep(monkeypatch):
    monkeypatch.setattr(schwab_proxy.time, "sleep", lambda *_a, **_k: None)


# ---------------------------------------------------------------- api_request

def test_api_request_recovers_after_transient(monkeypatch):
    _no_sleep(monkeypatch)
    sess = _FakeSession([
        _FakeResp(502, text="bad gateway"),
        _FakeResp(502, text="bad gateway"),
        _FakeResp(200, data={"ok": True}),
    ])
    mgr = _FakeTokenMgr(sess)
    res = schwab_proxy.TokenManager.api_request(mgr, "/quotes", params={"symbols": "SPY"})
    assert res["status_code"] == 200
    assert res["data"] == {"ok": True}
    assert sess.calls == 3


def test_api_request_gives_up_and_returns_last_error(monkeypatch):
    """A 5xx server error still retries MAX_RETRIES times, then returns."""
    _no_sleep(monkeypatch)
    sess = _FakeSession([_FakeResp(500, text="server error")])
    mgr = _FakeTokenMgr(sess)
    res = schwab_proxy.TokenManager.api_request(mgr, "/quotes", params={"symbols": "ZZZZ"})
    assert res["status_code"] == 500
    assert res["data"] is None
    assert "server error" in res["error"]
    assert sess.calls == schwab_proxy.MAX_RETRIES


def test_api_request_no_retry_on_4xx(monkeypatch):
    """Deterministic 4xx (404/400) returns after ONE attempt — no retries."""
    for status, text in ((404, "not found"), (400, "bad request")):
        _no_sleep(monkeypatch)
        sess = _FakeSession([_FakeResp(status, text=text)])
        mgr = _FakeTokenMgr(sess)
        res = schwab_proxy.TokenManager.api_request(mgr, "/quotes", params={"symbols": "ZZZZ"})
        assert res["status_code"] == status
        assert res["data"] is None
        assert text in res["error"]
        assert sess.calls == 1, f"{status} should not retry"


def _refusals(monkeypatch, retries=1, wait=5.0):
    """Pin the 429 settings and record each sleep."""
    slept = []
    monkeypatch.setattr(schwab_proxy.time, "sleep", lambda s: slept.append(s))
    monkeypatch.setattr(schwab_proxy._marketdata_config, "rate_limited_retry",
                        lambda: (retries, wait))
    return slept


def test_a_429_is_tried_once_more_after_a_wait(monkeypatch):
    slept = _refusals(monkeypatch)
    sess = _FakeSession([_FakeResp(429, text="busy"), _FakeResp(200, data={"ok": 1})])
    res = schwab_proxy.TokenManager.api_request(_FakeTokenMgr(sess), "/chains")
    assert res["status_code"] == 200
    assert sess.calls == 2
    assert len(slept) == 1 and 3.75 <= slept[0] <= 6.25


def test_a_second_429_is_answered_not_retried_again(monkeypatch):
    slept = _refusals(monkeypatch)
    sess = _FakeSession([_FakeResp(429, text="busy")])
    res = schwab_proxy.TokenManager.api_request(_FakeTokenMgr(sess), "/chains")
    assert res["status_code"] == 429
    assert "busy" in res["error"]
    assert sess.calls == 2
    assert len(slept) == 1


def test_no_429_retry_when_the_setting_is_zero(monkeypatch):
    slept = _refusals(monkeypatch, retries=0)
    sess = _FakeSession([_FakeResp(429, text="busy")])
    res = schwab_proxy.TokenManager.api_request(_FakeTokenMgr(sess), "/chains")
    assert res["status_code"] == 429
    assert sess.calls == 1 and slept == []


def test_no_429_retry_the_caller_would_not_wait_for(monkeypatch):
    slept = _refusals(monkeypatch, wait=5.0)
    monkeypatch.setattr(schwab_proxy, "_time_left", lambda: 4.0)
    sess = _FakeSession([_FakeResp(429, text="busy")])
    res = schwab_proxy.TokenManager.api_request(_FakeTokenMgr(sess), "/chains")
    assert res["status_code"] == 429
    assert sess.calls == 1 and slept == []


def test_a_429_retry_does_not_use_up_a_transient_attempt(monkeypatch):
    _refusals(monkeypatch)
    sess = _FakeSession([_FakeResp(429, text="busy"),
                         _FakeResp(502, text="bad"), _FakeResp(502, text="bad"),
                         _FakeResp(200, data={"ok": 1})])
    res = schwab_proxy.TokenManager.api_request(_FakeTokenMgr(sess), "/chains")
    assert res["status_code"] == 200
    assert sess.calls == 4


def test_the_429_settings_are_read_from_config(monkeypatch):
    from shared import marketdata_config as mc
    monkeypatch.setattr(mc, "section", lambda name: {
        "rate_limited_retries": 2, "rate_limited_wait_sec": 8.0})
    assert mc.rate_limited_retry() == (2, 8.0)
    for bad_n, bad_w in ((9, 8.0), (2, 0.1), (2, 99.0), (1.5, 8.0)):
        monkeypatch.setattr(mc, "section", lambda name, n=bad_n, w=bad_w: {
            "rate_limited_retries": n, "rate_limited_wait_sec": w})
        n, w = mc.rate_limited_retry()
        assert (n, w) != (bad_n, bad_w)


def test_api_request_retries_5xx_then_succeeds(monkeypatch):
    """A 503 retries and can then recover on a later attempt."""
    _no_sleep(monkeypatch)
    sess = _FakeSession([
        _FakeResp(503, text="unavailable"),
        _FakeResp(200, data={"ok": True}),
    ])
    mgr = _FakeTokenMgr(sess)
    res = schwab_proxy.TokenManager.api_request(mgr, "/quotes")
    assert res["status_code"] == 200
    assert sess.calls == 2


def test_api_request_timeout_still_retries(monkeypatch):
    """Network timeouts remain retryable (not a client error)."""
    _no_sleep(monkeypatch)
    sess = _FakeSession([
        schwab_proxy.requests.exceptions.Timeout(),
        schwab_proxy.requests.exceptions.Timeout(),
        _FakeResp(200, data={"ok": True}),
    ])
    mgr = _FakeTokenMgr(sess)
    res = schwab_proxy.TokenManager.api_request(mgr, "/quotes")
    assert res["status_code"] == 200
    assert sess.calls == 3


def test_api_request_401_refreshes_and_retries(monkeypatch):
    """The 401 → refresh → retry path is unchanged: one refresh, then success."""
    _no_sleep(monkeypatch)
    sess = _FakeSession([
        _FakeResp(401, text="expired"),
        _FakeResp(200, data={"ok": True}),
    ])
    mgr = _FakeTokenMgr(sess)
    refreshes = {"n": 0}

    def _refresh():
        refreshes["n"] += 1

    mgr._refresh = _refresh
    res = schwab_proxy.TokenManager.api_request(mgr, "/quotes")
    assert res["status_code"] == 200
    # Both gets happen inside the SAME attempt (401 then the post-refresh retry).
    assert sess.calls == 2
    assert refreshes["n"] == 1


def test_api_request_no_retry_on_success(monkeypatch):
    _no_sleep(monkeypatch)
    sess = _FakeSession([_FakeResp(200, data={"ok": True})])
    mgr = _FakeTokenMgr(sess)
    res = schwab_proxy.TokenManager.api_request(mgr, "/quotes")
    assert res["status_code"] == 200
    assert sess.calls == 1


# -------------------------------------------------------------- trader_request

class _TraderSession:
    """Stand-in for token_mgr.session (trader_request now uses the pooled session)."""

    def __init__(self, counters, get_responses, post_responses):
        self._c = counters
        self._get = get_responses
        self._post = post_responses

    def get(self, url, headers=None, timeout=None):
        self._c["get"] += 1
        seq = self._get or [_FakeResp(200, data=[{"hashValue": "h"}], text="x")]
        return seq[min(self._c["get"] - 1, len(seq) - 1)]

    def post(self, url, headers=None, json=None, timeout=None):
        self._c["post"] += 1
        seq = self._post or [_FakeResp(201, data={"ok": True}, text="x")]
        return seq[min(self._c["post"] - 1, len(seq) - 1)]


class _TraderTokenMgr:
    tokens = {"AccessToken": "tok"}
    _lock = __import__("threading").Lock()

    def ensure_valid_token(self):
        pass

    def _refresh(self):
        pass


def _wire_trader(monkeypatch, get_responses=None, post_responses=None):
    counters = {"get": 0, "post": 0}
    tm = _TraderTokenMgr()
    tm.session = _TraderSession(counters, get_responses, post_responses)
    monkeypatch.setattr(schwab_proxy, "token_mgr", tm, raising=False)
    return counters


def test_trader_get_recovers_after_transient(monkeypatch):
    _no_sleep(monkeypatch)
    counters = _wire_trader(monkeypatch, get_responses=[
        _FakeResp(503, text="unavailable"),
        _FakeResp(200, data=[{"hashValue": "h"}], text="x"),
    ])
    res = schwab_proxy.trader_request("GET", "/accounts/accountNumbers")
    assert res["status_code"] == 200
    assert counters["get"] == 2


def test_trader_get_no_retry_on_4xx(monkeypatch):
    """A deterministic 4xx on the idempotent GET path returns after one attempt."""
    _no_sleep(monkeypatch)
    counters = _wire_trader(monkeypatch, get_responses=[_FakeResp(404, text="not found")])
    res = schwab_proxy.trader_request("GET", "/accounts/accountNumbers")
    assert res["status_code"] == 404
    assert counters["get"] == 1  # no wasted retries on a client error


def test_trader_post_is_never_sent(monkeypatch):
    """This pinned "a POST is attempted exactly once" until 2026-10-03. The
    application is paper-only and the order route is gone (audit SE-02), so the
    right number of attempts is zero: the call is refused before any request."""
    _no_sleep(monkeypatch)
    counters = _wire_trader(monkeypatch, post_responses=[_FakeResp(502, text="bad gateway")])
    with pytest.raises(ValueError):
        schwab_proxy.trader_request("POST", "/accounts/h/orders", json_body={"x": 1})
    assert counters["post"] == 0 and counters["get"] == 0


# ---------------------------------------------------------------- log rotation

def test_info_log_handler_is_rotating():
    """The INFO stream (schwab_proxy.log) must be size-rotated, not unbounded."""
    h = schwab_proxy._info_handler
    assert isinstance(h, schwab_proxy.RotatingFileHandler), (
        "schwab_proxy.log must use RotatingFileHandler, not a plain FileHandler")
    assert h.baseFilename.endswith("schwab_proxy.log")
    assert h.maxBytes > 0 and h.backupCount > 0
