"""The proxy's /chains, /quotes and /health with and without the second feed.

``schwab_proxy._FEEDS`` is None when config/feeds.toml is off (or there are no
tastytrade credentials): then every route must behave exactly as before.
"""
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import market_store as ms  # noqa: E402
import schwab_proxy  # noqa: E402
from test_feeds_runtime import (Env, FakeGateway, fill,  # noqa: E402
                                schwab_chain, _schwab_down)
from shared import feeds_config as fc  # noqa: E402

# A request the stream can answer: an end date inside the 7-day window.
WEEK = "2026-12-24"


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    fc.reset()
    monkeypatch.setattr(schwab_proxy, "_CALLERS_SEEN", {"unknown"})
    yield
    fc.reset()


@pytest.fixture
def client():
    return TestClient(schwab_proxy.app)


def _install(monkeypatch, gateway, runtime=None):
    monkeypatch.setattr(schwab_proxy, "_GATEWAY", gateway)
    monkeypatch.setattr(schwab_proxy, "_FEEDS", runtime)


class FakeTokenMgr:
    tokens = {"AccessToken": "x", "RefreshTokenExpiresAt": None}
    refresh_rejected = False

    def _is_refresh_expired(self):
        return False

    def _is_expired(self):
        return False

    def refresh_hours_left(self):
        return 100.0


def test_off_answers_exactly_as_before(monkeypatch, client):
    g = FakeGateway(served=ms.Served("pass", 0.0, data={"ok": 1}))
    _install(monkeypatch, g, None)
    r = client.get("/chains", params={"symbol": "XLE"})
    assert r.status_code == 200 and r.json() == {"ok": 1}
    assert "x-feed" not in r.headers
    assert r.headers["x-store"] == "pass"
    r = client.get("/quotes", params={"symbols": "XLE"})
    assert r.status_code == 200 and "x-feed" not in r.headers


def test_shadow_answers_schwab_with_its_label(monkeypatch, client):
    env = Env(monkeypatch, "shadow", assign={"tastytrade": ["XLE"]})
    env.rt.tick_once()
    fill(env.feed.book, "XLE", env.clock.t)
    _install(monkeypatch, env.gateway, env.rt)
    r = client.get("/chains", params={"symbol": "XLE"})
    assert r.status_code == 200
    assert r.headers["x-feed"] == "schwab"
    assert r.json() == schwab_chain()
    assert env.rt.state()["shadow"]["XLE"]["both"] == 1


def test_on_answers_tasty_symbol_from_stream_with_header(monkeypatch, client):
    env = Env(monkeypatch, "on", assign={"tastytrade": ["XLE"]})
    env.rt.tick_once()
    fill(env.feed.book, "XLE", env.clock.t)
    _install(monkeypatch, env.gateway, env.rt)
    r = client.get("/chains", params={"symbol": "XLE", "contractType": "CALL",
                                      "toDate": WEEK})
    assert r.status_code == 200
    assert r.headers["x-feed"] == "tastytrade"
    body = r.json()
    assert body["feed"] == "tastytrade" and body["numberOfContracts"] == 2
    assert body["putExpDateMap"] == {}
    assert env.gateway.seen == []


def test_max_age_zero_on_a_book_that_is_not_fresh_goes_to_schwab(monkeypatch, client):
    env = Env(monkeypatch, "on", assign={"tastytrade": ["XLE"]})
    env.rt.tick_once()
    fill(env.feed.book, "XLE", env.clock.t)
    env.clock.t += 10                             # past [tasty] fresh_sec (5)
    _install(monkeypatch, env.gateway, env.rt)
    r = client.get("/chains", params={"symbol": "XLE", "maxAge": "0",
                                      "toDate": WEEK})
    assert r.status_code == 200
    assert r.headers["x-feed"] == "schwab"
    assert env.gateway.seen[-1][3] == "0"
    r = client.get("/chains", params={"symbol": "XLE", "toDate": WEEK})  # no maxAge: the stream
    assert r.headers["x-feed"] == "tastytrade"


def test_on_none_route_is_503(monkeypatch, client):
    env = Env(monkeypatch, "on", assign={"tastytrade": ["XLE"]},
              gateway=FakeGateway(error=ms.UpstreamError(500, "down")))
    _schwab_down(env)
    env.rt.tick_once()               # the router routes on what the last tick saw
    _install(monkeypatch, env.gateway, env.rt)
    r = client.get("/chains", params={"symbol": "SPY"})
    assert r.status_code == 503
    assert "reason" in r.json()["detail"]


def test_quotes_merge_in_failover(monkeypatch, client):
    env = Env(monkeypatch, "on", assign={"tastytrade": ["XLE"]})
    env.rt.tick_once()
    fill(env.feed.book, "XLE", env.clock.t)
    _schwab_down(env)
    env.gateway.served = ms.Served("miss", 0.0, data={
        "AAPL": {"symbol": "AAPL", "quote": {"lastPrice": 200.0}}})
    _install(monkeypatch, env.gateway, env.rt)
    r = client.get("/quotes", params={"symbols": "XLE,AAPL"})
    assert r.status_code == 200
    assert r.headers["x-feed"] == "tastytrade"
    assert r.json()["XLE"]["quote"]["lastPrice"] == 100.5
    assert r.json()["AAPL"]["quote"]["lastPrice"] == 200.0


def test_health_has_feeds_block(monkeypatch):
    monkeypatch.setattr(schwab_proxy, "token_mgr", FakeTokenMgr())
    monkeypatch.setattr(schwab_proxy, "_FEEDS", None)
    assert schwab_proxy.health()["feeds"] == {"mode": "off"}
    env = Env(monkeypatch, "shadow", assign={"tastytrade": ["XLE"]})
    env.rt.tick_once()
    monkeypatch.setattr(schwab_proxy, "_FEEDS", env.rt)
    feeds = schwab_proxy.health()["feeds"]
    assert feeds["mode"] == "shadow"
    assert set(feeds) >= {"router", "feed", "auth", "warm", "shadow", "health"}


def test_health_survives_a_broken_runtime(monkeypatch):
    class Broken:
        def state(self):
            raise RuntimeError("x")

    monkeypatch.setattr(schwab_proxy, "token_mgr", FakeTokenMgr())
    monkeypatch.setattr(schwab_proxy, "_FEEDS", Broken())
    assert schwab_proxy.health()["feeds"] == {"mode": "unknown",
                                              "error": "unavailable"}
