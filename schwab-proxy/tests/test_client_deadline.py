"""The proxy stops working for a caller that has given up (audit API-06).

A client waited 30 s while the proxy could spend a gate wait plus three
attempts of 30 s each, so the work went on long after the answer had nowhere to
go, and a retry storm lined the requests up on the same beats. The client now
sends ``X-Deadline-Sec`` (its own timeout); the proxy starts no attempt past it,
caps each attempt's timeout at what is left, and jitters its backoff.
"""
import sys
import pathlib

import pytest
import requests

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import schwab_proxy  # noqa: E402
import proxy_client  # noqa: E402


class _FakeResp:
    def __init__(self, status=200, text=""):
        self.status_code, self.text = status, text

    def json(self):
        return {}


class _FakeTokenMgr:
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


class _Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class _TimedSession:
    """Each call takes ``cost`` seconds of the fake clock and times out."""

    def __init__(self, clock, cost):
        self.clock, self.cost, self.timeouts = clock, cost, []

    def get(self, url, headers=None, params=None, timeout=None):
        self.timeouts.append(timeout)
        self.clock.t += self.cost
        raise requests.exceptions.Timeout()


@pytest.fixture
def clock(monkeypatch):
    c = _Clock()
    monkeypatch.setattr(schwab_proxy.time, "monotonic", c)
    monkeypatch.setattr(schwab_proxy.time, "sleep", lambda s: setattr(c, "t", c.t + s))
    return c


@pytest.mark.parametrize("raw, left", [("30", 30.0), ("2.5", 2.5), (" 10 ", 10.0)])
def test_the_header_is_read_as_seconds_left(clock, raw, left):
    assert schwab_proxy._deadline_from(raw) == clock.t + left


@pytest.mark.parametrize("raw", [None, "", "abc", "0", "-5", "nan", "inf", "100000"])
def test_a_bad_header_sets_no_deadline(clock, raw):
    assert schwab_proxy._deadline_from(raw) is None


def test_no_attempt_starts_after_the_callers_deadline(clock):
    sess = _TimedSession(clock, cost=20)
    token = schwab_proxy._DEADLINE.set(clock.t + 30)
    try:
        res = schwab_proxy.TokenManager.api_request(_FakeTokenMgr(sess), "/quotes")
    finally:
        schwab_proxy._DEADLINE.reset(token)
    assert res["status_code"] == 504
    assert len(sess.timeouts) == 2                 # 20 s, then 10 s left: no third
    assert sess.timeouts[0] == 30 and sess.timeouts[1] <= 10


def test_without_a_deadline_all_three_attempts_run(clock):
    sess = _TimedSession(clock, cost=20)
    res = schwab_proxy.TokenManager.api_request(_FakeTokenMgr(sess), "/quotes")
    assert res["status_code"] == 504 and len(sess.timeouts) == 3
    assert sess.timeouts == [30, 30, 30]


def test_both_limits_are_read_from_config(clock, monkeypatch):
    md = schwab_proxy._marketdata_config
    monkeypatch.setattr(md, "load", lambda: {"retry": {
        "attempt_timeout_sec": 12.0, "max_client_deadline_sec": 20.0}})
    assert schwab_proxy._attempt_timeout(None) == 12.0
    assert schwab_proxy._deadline_from("20") == clock.t + 20
    assert schwab_proxy._deadline_from("21") is None


@pytest.mark.parametrize("bad", [0.5, 500.0, -1.0, "x", True])
def test_an_attempt_timeout_out_of_range_reads_as_30(monkeypatch, bad):
    md = schwab_proxy._marketdata_config
    monkeypatch.setattr(md, "load", lambda: {"retry": {"attempt_timeout_sec": bad}})
    assert schwab_proxy._attempt_timeout(None) == 30.0


def test_the_backoff_is_jittered(monkeypatch):
    waits = []
    monkeypatch.setattr(schwab_proxy.time, "sleep", waits.append)
    seq = iter([0.0, 1.0])
    monkeypatch.setattr(schwab_proxy.random, "random", lambda: next(seq))

    class _Sess:
        def get(self, *a, **k):
            return _FakeResp(502, text="x")
    schwab_proxy.TokenManager.api_request(_FakeTokenMgr(_Sess()), "/quotes")
    base = schwab_proxy.RETRY_BACKOFF_BASE
    assert waits == [pytest.approx(base * 0.5), pytest.approx(base * 2 * 1.5)]


class _RecordingSession:
    def __init__(self, headers):
        self.headers, self.timeouts = headers, []

    def get(self, url, params=None, timeout=None, **kw):
        self.timeouts.append(timeout)
        raise requests.exceptions.ConnectionError()


@pytest.mark.parametrize("cls, call", [
    (proxy_client.SchwabPyProxyClient, lambda c: c._get("/quotes")),
    (proxy_client.SchwabProxyClient, lambda c: c._proxy_get("/quotes")),
])
def test_each_client_sends_its_own_timeout_as_the_deadline(cls, call):
    c = cls("http://x")
    assert c.session.headers["X-Deadline-Sec"] == "30"
    c.session = _RecordingSession(c.session.headers)
    call(c)
    assert c.session.timeouts == [float(c.session.headers["X-Deadline-Sec"])]


def test_the_middleware_sets_the_deadline_for_one_request_only(clock):
    import asyncio
    seen = []

    async def app(scope, receive, send):
        seen.append(schwab_proxy._DEADLINE.get())
    mw = schwab_proxy._DeadlineMiddleware(app)
    asyncio.run(mw({"type": "http", "headers": [(b"x-deadline-sec", b"12")]}, None, None))
    asyncio.run(mw({"type": "http", "headers": []}, None, None))
    assert seen == [clock.t + 12, None]
    assert schwab_proxy._DEADLINE.get() is None


class _HeaderSession:
    def __init__(self):
        self.headers, self.sent = {}, []

    def get(self, url, params=None, timeout=None, **kw):
        self.sent.append(kw)
        raise requests.exceptions.ConnectionError()


def test_a_chain_request_may_name_its_own_caller():
    """Audit API-04: the mark passes are counted apart at the proxy."""
    c = proxy_client.SchwabPyProxyClient("http://x")
    c.session = _HeaderSession()
    c.get_option_chain("SPY", caller="options_svc.marks", priority=True)
    c.get_option_chain("SPY")
    assert c.session.sent[0]["headers"] == {"X-Priority": "1",
                                            "X-Caller": "options_svc.marks"}
    assert "headers" not in c.session.sent[1]          # an ordinary request: none
