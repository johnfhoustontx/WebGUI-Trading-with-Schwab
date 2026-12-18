"""feeds_runtime fixes from the final review: F5 (sessions with a reserve),
F7 (a bounded feeds-health lane), the 429 on a "none" route, and what
``/health`` shows to watch shadow for flapping."""
import asyncio
import logging
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import dxlink_feed as dx  # noqa: E402
import feeds_runtime as fr  # noqa: E402
import market_store as ms  # noqa: E402
from shared import feeds_config as fc  # noqa: E402
from test_feeds_runtime import (Env, FakeGateway, _schwab_down,  # noqa: F401,E402
                                _warm_on, schwab_chain)
from test_feeds_runtime import _clean  # noqa: F401,E402 - autouse fixture


# -- F5 -------------------------------------------------------------------

def test_reserve_subscribe_with_no_reserve_sessions_is_empty(caplog):
    class Auth:
        def quote_token(self, force=False):
            return None

    feed = dx.DxlinkFeed(Auth(), 5, 10)
    with caplog.at_level(logging.WARNING, logger="dxlink_feed"):
        got = asyncio.run(feed._subscribe([("Quote", "SPX")], True))  # noqa: SLF001
    assert got == []
    assert "reserve" in caplog.text


def test_five_sessions_with_a_standby_list_are_clamped_to_four(monkeypatch, caplog):
    with caplog.at_level(logging.WARNING):
        env = Env(monkeypatch, "shadow", tasty={**fc.DEFAULTS["tasty"], "sessions": 5})
    assert env.feed.sessions == 4
    assert caplog.text.count("reserve") == 1


def test_five_sessions_without_a_standby_list_stay_five(monkeypatch):
    env = Env(monkeypatch, "shadow", tasty={**fc.DEFAULTS["tasty"], "sessions": 5},
              failover={**fc.DEFAULTS["failover"], "to_tasty": []})
    assert env.feed.sessions == 5


def test_normal_sessions_helper():
    assert fr.normal_sessions(5, ["$SPX"]) == 4
    assert fr.normal_sessions(4, ["$SPX"]) == 4
    assert fr.normal_sessions(5, []) == 5
    assert fr.normal_sessions(2, ["$SPX"]) == 2


# -- F7 -------------------------------------------------------------------

def test_health_lane_drops_the_oldest_parse_never_a_record():
    lane = fr._HealthLane(threaded=True, maxsize=2)  # noqa: SLF001
    gate = threading.Event()
    ran = []
    try:
        lane.later(lambda: (gate.wait(5), ran.append("p0")))
        assert lane.wait_busy(2.0)
        lane.later(lambda: ran.append("p1"))
        lane.now(lambda: ran.append("r1"))
        lane.later(lambda: ran.append("p2"))
        lane.later(lambda: ran.append("p3"))    # p1 is dropped (oldest parse)
        lane.now(lambda: ran.append("r2"))
        lane.later(lambda: ran.append("p4"))    # p2 is dropped
        assert lane.dropped == 2
        gate.set()
        assert lane.drain(5.0)
    finally:
        lane.stop()
    assert ran == ["p0", "r1", "p3", "r2", "p4"]


def test_health_lane_unthreaded_runs_in_line():
    lane = fr._HealthLane(threaded=False, maxsize=1)  # noqa: SLF001
    ran = []
    lane.later(lambda: ran.append(1))
    lane.now(lambda: ran.append(2))
    assert ran == [1, 2] and lane.dropped == 0


def test_health_queue_max_from_config(monkeypatch):
    assert fc.DEFAULTS["runtime"]["health_queue_max"] == 256
    env = Env(monkeypatch, "shadow",
              runtime={**fc.DEFAULTS["runtime"], "health_queue_max": 7})
    assert fr._health_queue_max() == 7  # noqa: SLF001
    assert env.rt.state()["health_dropped"] == 0


# -- the 429 on a "none" route --------------------------------------------

def test_none_route_reraises_a_schwab_429(monkeypatch):
    env = Env(monkeypatch, "on", assign={"tastytrade": ["XLE"]},
              gateway=FakeGateway(error=ms.UpstreamError(429, "slow down")))
    _schwab_down(env)
    env.rt.tick_once()
    with pytest.raises(ms.UpstreamError) as err:
        env.rt.chains({"symbol": "SPY"}, "x", None)
    assert err.value.status_code == 429


# -- F2 through the runtime -------------------------------------------------

def test_route_uses_the_last_tick_not_a_fresh_health_read(monkeypatch):
    env = Env(monkeypatch, "on", assign={"tastytrade": ["XLE"]},
              gateway=FakeGateway(error=ms.UpstreamError(500, "down")))
    _schwab_down(env)                 # no tick since: the router still sees Schwab up
    with pytest.raises(ms.UpstreamError) as err:
        env.rt.chains({"symbol": "SPY"}, "x", None)
    assert err.value.status_code == 500
    env.rt.tick_once()
    with pytest.raises(ms.UpstreamError) as err:
        env.rt.chains({"symbol": "SPY"}, "x", None)
    assert err.value.status_code == 503


# -- /health ----------------------------------------------------------------

def test_state_shows_fallbacks_and_bad_greeks(monkeypatch):
    env = _warm_on(monkeypatch)
    bad = schwab_chain("$SPX")
    for rows in bad["callExpDateMap"].values():
        for contracts in rows.values():
            for c in contracts:
                c["gamma"] = -999.0
    env.rt.after_schwab({"symbol": "$SPX"}, ms.Served("miss", 0.0, data=bad))
    st = env.rt.state()
    assert st["health"]["schwab"]["bad_greeks_events"] == 1
    assert st["router"]["fallbacks"] == {}
    assert st["health_dropped"] == 0
