"""tastytrade auth: token caching, one shared backoff, secrets never logged."""
import logging
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import tasty_auth as ta  # noqa: E402

SECRET = "csecret-xyz"
REFRESH = "rtoken-abc"
ACCESS = "atoken-111"
QUOTE = "qtoken-222"
URL = "wss://example.invalid/dx"


class Resp:
    def __init__(self, status=200, body=None):
        self.status_code = status
        self._body = body

    def json(self):
        if self._body is None:
            raise ValueError("no body")
        return self._body


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Net:
    """Injected post/get; records calls, answers from queues."""

    def __init__(self):
        self.posts, self.gets = [], []
        self.post_status = 200
        self.post_body = {"access_token": ACCESS, "expires_in": 900}
        self.get_status = 200
        self.get_body = {"data": {"token": QUOTE, "dxlink-url": URL, "level": "api"}}
        self.raise_post = None

    def post(self, url, json=None, headers=None, timeout=None):
        self.posts.append((url, json, headers, timeout))
        if self.raise_post:
            raise self.raise_post
        return Resp(self.post_status, self.post_body)

    def get(self, url, headers=None, timeout=None):
        self.gets.append((url, headers, timeout))
        return Resp(self.get_status, self.get_body)


def make(net=None, clock=None, **kw):
    net = net or Net()
    clock = clock or Clock()
    auth = ta.TastyAuth("cid", SECRET, REFRESH, post=net.post, get=net.get,
                        clock=clock, **kw)
    return auth, net, clock


def test_access_token_cached_until_ten_minutes():
    auth, net, clock = make()
    assert auth.access_token() == ACCESS
    clock.t += 599
    assert auth.access_token() == ACCESS
    assert len(net.posts) == 1
    clock.t += 2
    assert auth.access_token() == ACCESS
    assert len(net.posts) == 2
    url, body, headers, _ = net.posts[0]
    assert url == "https://api.tastyworks.com/oauth/token"
    assert body == {"grant_type": "refresh_token", "refresh_token": REFRESH,
                    "client_secret": SECRET}
    assert headers["Content-Type"] == "application/json"


def test_quote_token_cached_until_twenty_hours():
    auth, net, clock = make()
    assert auth.quote_token() == (QUOTE, URL)
    clock.t += 20 * 3600 - 1
    assert auth.quote_token() == (QUOTE, URL)
    assert len(net.gets) == 1
    clock.t += 2
    assert auth.quote_token() == (QUOTE, URL)
    assert len(net.gets) == 2
    assert net.gets[0][0] == "https://api.tastyworks.com/api-quote-tokens"
    assert net.gets[0][1]["Authorization"] == "Bearer " + ACCESS


def test_force_refreshes_quote_token():
    auth, net, _ = make()
    auth.quote_token()
    auth.quote_token(force=True)
    assert len(net.gets) == 2


def test_failure_backs_off_one_then_two_minutes():
    auth, net, clock = make()
    net.post_status = 500
    assert auth.access_token() is None
    assert len(net.posts) == 1
    clock.t += 59
    assert auth.access_token() is None
    assert len(net.posts) == 1  # inside the backoff: no HTTP call
    assert 0 < auth.state()["next_try_in_sec"] <= 1
    clock.t += 2
    assert auth.access_token() is None
    assert len(net.posts) == 2
    clock.t += 119
    assert auth.access_token() is None
    assert len(net.posts) == 2  # now two minutes
    clock.t += 2
    net.post_status = 200
    assert auth.access_token() == ACCESS
    st = auth.state()
    assert st["ok"] is True and st["failures"] == 0 and st["next_try_in_sec"] == 0


def test_backoff_capped_at_max():
    auth, net, clock = make(backoff_max_min=4)
    net.post_status = 500
    for _ in range(6):
        auth.access_token()
        clock.t += 100000
    assert auth.state()["failures"] == 6
    auth.access_token()
    assert auth.state()["next_try_in_sec"] == 240


def test_alarm_after_three_failures():
    auth, net, clock = make()
    net.post_status = 401
    for n in (1, 2, 3):
        auth.access_token()
        clock.t += 100000
        assert auth.state()["ok"] is (n < 3)
    st = auth.state()
    assert st["reason"] and "401" in st["reason"] and "access" in st["reason"]
    assert st["failures"] == 3


def test_body_without_token_is_a_failure():
    auth, net, _ = make()
    net.post_body = {"expires_in": 900}
    assert auth.access_token() is None
    assert auth.state()["failures"] == 1
    auth2, net2, _ = make()
    net2.get_body = {"data": {}}
    assert auth2.quote_token() is None
    assert auth2.state()["failures"] == 1


def test_exception_is_a_failure_with_class_name_only():
    auth, net, _ = make(alarm_after=1)
    net.raise_post = ConnectionError(f"boom {SECRET} {REFRESH}")
    assert auth.access_token() is None
    st = auth.state()
    assert st["failures"] == 1
    assert "ConnectionError" in (st["reason"] or "")
    assert SECRET not in st["reason"] and REFRESH not in st["reason"]


def test_secrets_never_logged(caplog):
    caplog.set_level(logging.DEBUG)
    auth, net, clock = make()
    auth.access_token()
    auth.quote_token()
    net.post_status = 401
    clock.t += 100000
    auth.access_token()
    net.raise_post = RuntimeError(f"x {SECRET} {REFRESH} {ACCESS}")
    clock.t += 100000
    auth.access_token()
    text = caplog.text + repr(auth.state())
    for s in (SECRET, REFRESH, ACCESS, QUOTE):
        assert s not in text


def test_user_agent_sent_on_every_call():
    auth, net, _ = make()
    auth.quote_token()
    assert net.posts and net.gets
    for call in net.posts:
        assert call[2]["User-Agent"] == "neuralstrike-proxy/1.0"
    for call in net.gets:
        assert call[1]["User-Agent"] == "neuralstrike-proxy/1.0"


def test_config_values_coerced_and_floored():
    auth, net, clock = make(backoff_max_min=0, alarm_after=0.0)
    net.post_status = 500
    auth.access_token()
    assert auth.state()["ok"] is False  # alarm floored at 1


def test_from_env_missing_returns_none(monkeypatch):
    for k in ("TASTY_CLIENT_ID", "TASTY_CLIENT_SECRET", "TASTY_REFRESH_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    assert ta.TastyAuth.from_env() is None
    monkeypatch.setenv("TASTY_CLIENT_ID", "a")
    monkeypatch.setenv("TASTY_CLIENT_SECRET", "b")
    assert ta.TastyAuth.from_env() is None
    monkeypatch.setenv("TASTY_REFRESH_TOKEN", "c")
    assert isinstance(ta.TastyAuth.from_env(), ta.TastyAuth)


@pytest.mark.parametrize("n", [1])
def test_fresh_state_is_ok(n):
    auth, _, _ = make()
    assert auth.state() == {"ok": True, "reason": None, "failures": 0,
                            "stopped": False,
                            "next_try_in_sec": 0.0}


def test_state_does_not_wait_for_a_slow_refresh():
    import threading
    import time
    gate, started = threading.Event(), threading.Event()
    net = Net()
    real = net.post

    def slow_post(*a, **k):
        started.set()
        gate.wait(10)
        return real(*a, **k)

    auth = ta.TastyAuth("cid", SECRET, REFRESH, post=slow_post, get=net.get)
    t = threading.Thread(target=auth.access_token)
    t.start()
    assert started.wait(5)
    t0 = time.monotonic()
    st = auth.state()
    assert time.monotonic() - t0 < 0.5 and st["ok"] is True
    gate.set()
    t.join(5)


def test_quote_failures_not_reset_by_access_success():
    auth, net, clock = make()
    net.get_status = 500
    for _ in range(3):
        assert auth.quote_token() is None
        clock.t += 100000      # access token expires and is refreshed each time
    st = auth.state()
    assert st["ok"] is False and "quote" in st["reason"]
    assert st["failures"] == 3


def test_quote_401_drops_access_token():
    auth, net, clock = make()
    net.get_status = 401
    assert auth.quote_token() is None
    assert len(net.posts) == 1
    clock.t += 61              # past the quote backoff, access still fresh
    net.get_status = 200
    assert auth.quote_token() == (QUOTE, URL)
    assert len(net.posts) == 2  # access token was refreshed
