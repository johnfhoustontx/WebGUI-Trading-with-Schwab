"""tastytrade comes back by itself after an outage, and on the Restart button.

The outage of 2026-12-22: tastytrade answered 503 to the token refresh, the feed
was marked down, and everything that signed in was skipped while it was down. So
nothing signed in again, and the feed would have stayed down after tastytrade
returned. These use the REAL TastyAuth: a fake whose state never changes cannot
show the loop.
"""
import asyncio
import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import dxlink_feed  # noqa: E402
import feeds_runtime as fr  # noqa: E402
import market_store as ms  # noqa: E402
import schwab_proxy  # noqa: E402
import tasty_auth as ta  # noqa: E402
from shared import feeds_config as fc  # noqa: E402
from test_feeds_runtime import (TODAY, Clock, FakeFeed,  # noqa: E402
                                FakeGateway, nested, schwab_chain, set_config)
from test_tasty_auth import Net  # noqa: E402


class Feed(FakeFeed):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.reconnects = 0

    def reconnect(self):
        self.reconnects += 1


class Stack:
    """A runtime with the real auth over a fake tastytrade, and no threads."""

    def __init__(self, monkeypatch, mode="shadow", **tasty):
        set_config(monkeypatch, mode, assign={"tastytrade": ["XLE"]},
                   tasty={**fc.DEFAULTS["tasty"], **tasty})
        self.clock, self.net = Clock(), Net()
        self.nested_error = None
        self.nested_calls = 0

        def feed_factory(*a, **kw):
            self.feed = Feed(*a, **kw)
            return self.feed

        def get_nested(name):
            self.nested_calls += 1
            if self.nested_error:
                raise self.nested_error
            return nested(name)

        def auth_factory(**kw):
            self.auth = ta.TastyAuth("cid", "secret", "refresh", clock=self.clock,
                                     post=self.net.post, get=self.net.get, **kw)
            return self.auth

        self.rt = fr.start(
            FakeGateway(served=ms.Served("miss", 0.0, data=schwab_chain())), None,
            auth_factory=auth_factory, feed_factory=feed_factory,
            get_nested=get_nested, notify=lambda *a: None, today=lambda: TODAY,
            in_session=lambda: False, clock=self.clock, submit=lambda fn: fn(),
            run_threads=False)

    def go_down(self):
        """Fail the sign-in until the feed is marked down."""
        self.net.post_status = 503
        for _ in range(3):
            self.auth.access_token()
            self.clock.t += 3600
        assert self.auth.state()["ok"] is False


@pytest.fixture(autouse=True)
def _clean():
    fc.reset()
    yield
    fc.reset()


# -- recovering without anyone's help ---------------------------------------

@pytest.mark.parametrize("mode", ["shadow", "on"])
def test_the_feed_signs_in_again_once_tastytrade_is_back(monkeypatch, mode):
    s = Stack(monkeypatch, mode)
    s.go_down()
    s.net.post_status = 200
    s.rt.tick_once()
    assert s.auth.state()["ok"] is True
    # and the same minute keeps the subscriptions it had been skipping
    assert s.nested_calls == 1


def test_a_quote_token_failure_recovers_too(monkeypatch):
    s = Stack(monkeypatch)
    s.net.get_status = 503
    for _ in range(3):
        s.auth.quote_token()
        s.clock.t += 3600
    assert s.auth.state()["ok"] is False
    s.net.get_status = 200
    s.rt.tick_once()
    assert s.auth.state()["ok"] is True


def test_retries_keep_the_backoff(monkeypatch):
    """A failed sign-in every minute can get this address blocked."""
    s = Stack(monkeypatch)
    s.go_down()
    before = len(s.net.posts)
    for _ in range(60):
        s.rt.tick_once()
        s.clock.t += 60
    # 3 failures in: the next waits are 8, 16 and 32 minutes, then an hour
    assert 1 <= len(s.net.posts) - before <= 4


def test_a_working_sign_in_is_left_alone(monkeypatch):
    s = Stack(monkeypatch)
    s.rt.tick_once()
    assert s.net.posts == []


# -- the restart -------------------------------------------------------------

def test_restart_signs_in_past_the_backoff_and_reconnects(monkeypatch):
    s = Stack(monkeypatch)
    s.net.post_status = 503
    for _ in range(3):
        s.auth.access_token()
        s.clock.t += 3600
    s.auth.access_token()                       # an hour's wait starts now
    s.net.post_status = 200
    assert s.auth.state()["next_try_in_sec"] > 0
    assert s.rt.restart() == {"ok": True}
    assert s.feed.reconnects == 1
    assert s.auth.state()["ok"] is True


def test_restart_during_an_outage_keeps_the_connections(monkeypatch):
    s = Stack(monkeypatch)
    s.go_down()
    got = s.rt.restart()
    assert got["ok"] is False
    assert "HTTP 503" in got["error"] and "left as they are" in got["error"]
    assert s.feed.reconnects == 0


def test_restart_keeps_the_old_quote_token_when_it_fails(monkeypatch):
    s = Stack(monkeypatch)
    held = s.auth.quote_token()
    s.net.get_status = 503
    assert s.rt.restart()["ok"] is False
    assert s.auth.quote_token() == held


def test_restart_asks_again_for_a_chain_that_was_waiting(monkeypatch):
    s = Stack(monkeypatch)
    s.nested_error = RuntimeError("nested chain HTTP 503")
    s.rt.tick_once()
    s.nested_error = None
    s.rt.tick_once()
    assert s.nested_calls == 1                  # still waiting
    s.rt.restart()
    s.rt.tick_once()
    assert s.nested_calls == 2


def test_restart_has_a_cooldown(monkeypatch):
    s = Stack(monkeypatch, restart_min_sec=60)
    s.go_down()
    s.rt.restart()
    before = len(s.net.posts)
    got = s.rt.restart()
    assert got["ok"] is False and got["wait_sec"] == 60
    assert len(s.net.posts) == before
    s.clock.t += 61
    s.rt.restart()
    assert len(s.net.posts) == before + 1


def test_restart_does_nothing_once_the_feed_is_switched_off(monkeypatch):
    s = Stack(monkeypatch)
    set_config(monkeypatch, "off")
    assert s.rt.restart()["ok"] is False
    assert s.net.posts == [] and s.feed.reconnects == 0


# -- the connections ---------------------------------------------------------

def test_reconnect_closes_each_socket_and_keeps_the_subscriptions():
    feed = dxlink_feed.DxlinkFeed(object(), 2, 100)

    class Socket:
        closed = 0

        async def close(self):
            Socket.closed += 1

    for sid in (0, 1):
        feed._sessions[sid]._ws = Socket()
        feed._ledger.add(sid, [("Quote", "S%d" % sid)])
    asyncio.run(feed._reconnect())
    assert Socket.closed == 2
    assert feed._ledger.used(0) == feed._ledger.used(1) == 1
    assert not any(s.stopped for s in feed._sessions)


# -- the route ---------------------------------------------------------------

@pytest.fixture
def client():
    return TestClient(schwab_proxy.app)


@pytest.mark.parametrize("answer, status", [
    ({"ok": True}, 200),
    ({"ok": False, "error": "refused"}, 502),
    ({"ok": False, "error": "wait", "wait_sec": 30}, 429)])
def test_route_passes_the_answer_on(monkeypatch, client, answer, status):
    class Rt:
        def restart(self):
            return dict(answer)

    monkeypatch.setattr(schwab_proxy, "_FEEDS", Rt())
    r = client.post("/feeds/tastytrade/restart")
    assert r.status_code == status and r.json() == answer


def test_route_with_no_feed_running(monkeypatch, client):
    monkeypatch.setattr(schwab_proxy, "_FEEDS", None)
    r = client.post("/feeds/tastytrade/restart")
    assert r.status_code == 409 and r.json()["ok"] is False


def test_route_never_leaks_a_failure(monkeypatch, client):
    class Rt:
        def restart(self):
            raise RuntimeError("Bearer secret-token")

    monkeypatch.setattr(schwab_proxy, "_FEEDS", Rt())
    r = client.post("/feeds/tastytrade/restart")
    assert r.status_code == 502 and "secret-token" not in json.dumps(r.json())
