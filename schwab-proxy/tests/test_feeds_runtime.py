"""feeds_runtime: the second feed wired behind config/feeds.toml (off / shadow / on).

Real router, health, subscriptions and chain builder; fake auth, feed (a real
LiveBook, no socket), nested-chain fetch and gateway. No thread is started:
the tests drive ``tick_once`` themselves and run background work in-line.
"""
import json
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import dxlink_feed  # noqa: E402
import feeds_runtime as fr  # noqa: E402
import market_store as ms  # noqa: E402
import shadow_compare  # noqa: E402
import tasty_chain  # noqa: E402
from services import _degrade  # noqa: E402
from shared import feeds_config as fc  # noqa: E402

TODAY = date(2026, 12, 18)
EXP = TODAY + timedelta(days=3)


# -- fakes ------------------------------------------------------------------

class Clock:
    def __init__(self):
        self.t = 5000.0

    def __call__(self):
        return self.t


class FakeAuth:
    def __init__(self, ok=True):
        self.ok = ok
        self.kw = None

    def state(self):
        return {"ok": self.ok, "reason": None if self.ok else "access: HTTP 401",
                "failures": 0, "next_try_in_sec": 0.0}

    def access_token(self):
        return "fake-access"

    def retry_failing(self):
        return self.ok


class FakeFeed:
    def __init__(self, auth, sessions, cap, **kw):
        self.auth, self.sessions, self.cap, self.kw = auth, sessions, cap, kw
        self.book = dxlink_feed.LiveBook()
        self.subscribed = []
        self.started = self.stopped = False
        self.connected = True

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True

    def subscribe(self, items, reserve=False):
        self.subscribed.extend(items)
        return list(items)

    def unsubscribe(self, items):
        pass

    def state(self):
        return {"connected": self.connected,
                "sessions": [{"id": 0, "connected": self.connected,
                              "used": len(self.subscribed),
                              "last_event_at": None}],
                "last_event_at": None}


class FakeGateway:
    def __init__(self, served=None, error=None):
        self.served, self.error = served, error
        self.seen = []

    def chains(self, params, caller, max_age=None):
        self.seen.append(("chains", dict(params), caller, max_age))
        if self.error is not None:
            raise self.error
        return self.served

    def quotes(self, symbols, caller, max_age=None):
        self.seen.append(("quotes", symbols, caller, max_age))
        if self.error is not None:
            raise self.error
        return self.served


def nested(name, strikes=(100.0, 101.0)):
    rows = []
    for k in strikes:
        tag = "%s%s" % (EXP.strftime("%y%m%d"), int(k))
        rows.append({"strike-price": str(k),
                     "call": "%s C%s" % (name, tag),
                     "call-streamer-symbol": ".%sC%s" % (name, tag),
                     "put": "%s P%s" % (name, tag),
                     "put-streamer-symbol": ".%sP%s" % (name, tag)})
    return {"data": {"items": [{"underlying-symbol": name, "expirations": [
        {"expiration-date": EXP.isoformat(), "expiration-type": "Weekly",
         "settlement-type": "PM", "strikes": rows}]}]}}


def fill(book, name, now, strikes=(100.0, 101.0), price=100.5):
    """Every event a warm chain needs, for ``name``'s underlying and contracts."""
    book.apply("Quote", {"eventSymbol": name, "bidPrice": price - 0.01,
                         "askPrice": price + 0.01}, now)
    book.apply("Trade", {"eventSymbol": name, "price": price,
                         "dayVolume": 1000}, now)
    for c in tasty_chain.parse_nested(nested(name, strikes)):
        s = c.streamer_symbol
        book.apply("Quote", {"eventSymbol": s, "bidPrice": 1.0, "askPrice": 1.2,
                             "bidSize": 5, "askSize": 6}, now)
        book.apply("Trade", {"eventSymbol": s, "price": 1.1, "dayVolume": 10}, now)
        book.apply("Summary", {"eventSymbol": s, "openInterest": 500,
                               "prevDayClosePrice": 1.0}, now)
        book.apply("Greeks", {"eventSymbol": s, "price": 1.1, "volatility": 0.2,
                              "delta": 0.5, "gamma": 0.05, "theta": -0.1,
                              "vega": 0.2, "rho": 0.01}, now)


def schwab_chain(symbol="XLE", status="SUCCESS"):
    contract = {"putCall": "CALL", "bid": 1.0, "ask": 1.2, "mark": 1.1,
                "delta": 0.5, "gamma": 0.05, "volatility": 20.0,
                "openInterest": 500}
    key = "%s:3" % EXP.isoformat()
    return {"symbol": symbol, "status": status, "underlyingPrice": 100.5,
            "callExpDateMap": {key: {"100.0": [dict(contract)]}},
            "putExpDateMap": {}}


def set_config(monkeypatch, mode, **tables):
    monkeypatch.setattr(fc, "load", lambda: {**fc.DEFAULTS, "mode": mode, **tables})


class Env:
    """A started runtime with no threads, and everything it was built from."""

    def __init__(self, monkeypatch, mode="shadow", gateway=None, **tables):
        set_config(monkeypatch, mode, **tables)
        self.clock = Clock()
        self.auth = FakeAuth()
        self.feeds = []
        self.pushes = []
        self.nested_calls = []
        self.gateway = gateway or FakeGateway(
            served=ms.Served("miss", 0.0, data=schwab_chain()))

        def feed_factory(auth, sessions, cap, **kw):
            f = FakeFeed(auth, sessions, cap, **kw)
            self.feeds.append(f)
            return f

        def get_nested(name):
            self.nested_calls.append(name)
            return nested(name)

        self.rt = fr.start(
            self.gateway, None,
            auth_factory=lambda **kw: self.auth,
            feed_factory=feed_factory, get_nested=get_nested,
            notify=lambda title, lines: self.pushes.append((title, lines)),
            today=lambda: TODAY, in_session=lambda: True,
            clock=self.clock, submit=lambda fn: fn(), run_threads=False)

    @property
    def feed(self):
        return self.feeds[0]


@pytest.fixture(autouse=True)
def _clean():
    fc.reset()
    _degrade.reset()
    yield
    fc.reset()


# -- start ------------------------------------------------------------------

def test_mode_off_constructs_nothing(monkeypatch):
    set_config(monkeypatch, "off")
    made = []
    rt = fr.start(FakeGateway(), None,
                  auth_factory=lambda **kw: made.append("auth"),
                  feed_factory=lambda *a, **kw: made.append("feed"),
                  run_threads=False)
    assert rt is None and made == []


def test_missing_env_keeps_schwab_only(monkeypatch):
    set_config(monkeypatch, "shadow")
    for name in ("TASTY_CLIENT_ID", "TASTY_CLIENT_SECRET", "TASTY_REFRESH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    made = []
    rt = fr.start(FakeGateway(), None,
                  feed_factory=lambda *a, **kw: made.append("feed"),
                  run_threads=False)
    assert rt is None and made == []


def test_start_never_raises(monkeypatch):
    set_config(monkeypatch, "on")

    def boom(**kw):
        raise RuntimeError("broken")

    assert fr.start(FakeGateway(), None, auth_factory=boom,
                    run_threads=False) is None


def test_config_reaches_the_feed_and_the_subscriptions(monkeypatch):
    env = Env(monkeypatch, "shadow",
              tasty={**fc.DEFAULTS["tasty"], "healthy_cycle_sec": 120,
                     "refusal_backoff_sec": 450, "sessions": 3,
                     "max_subscriptions_per_session": 1000,
                     "subscription_changes_per_min": 4000})
    assert env.feed.kw["healthy_cycle_sec"] == 120
    assert env.feed.kw["changes_per_min"] == 4000
    assert (env.feed.sessions, env.feed.cap) == (3, 1000)
    assert env.rt.subs._refusal_backoff == 450.0


def test_nested_timeout_comes_from_config(monkeypatch):
    seen = {}

    def get(url, headers=None, timeout=None):
        seen["timeout"] = timeout
        return Resp(200, {})

    set_config(monkeypatch, "shadow",
               tasty={**fc.DEFAULTS["tasty"], "nested_timeout_sec": 7})
    fr.nested_fetcher(FakeAuth(), get=get)("SPY")
    assert seen["timeout"] == 7


def test_work_queue_size_comes_from_config(monkeypatch):
    set_config(monkeypatch, "shadow", runtime={"work_queue_max": 3})
    w = fr._Worker(fr._work_queue_max(), "t")
    try:
        assert w._q.maxsize == 3
    finally:
        w.stop()


def test_a_zero_cycle_is_floored_at_one(monkeypatch):
    env = Env(monkeypatch, "shadow",
              tasty={**fc.DEFAULTS["tasty"], "healthy_cycle_sec": 0,
                     "refusal_backoff_sec": 0})
    assert env.feed.kw["healthy_cycle_sec"] == 1
    assert env.rt.subs._refusal_backoff == 1.0


# -- shadow -----------------------------------------------------------------

def test_shadow_tick_subscribes_assigned_symbols_without_switching(monkeypatch):
    env = Env(monkeypatch, "shadow", assign={"tastytrade": ["XLE"]})
    env.rt.tick_once()
    assert env.nested_calls == ["XLE"]
    assert env.rt.subs.symbols() == ["XLE"]
    assert env.pushes == []


def test_shadow_answers_schwab_and_records_comparison(monkeypatch):
    env = Env(monkeypatch, "shadow", assign={"tastytrade": ["XLE"]})
    env.rt.tick_once()
    fill(env.feed.book, "XLE", env.clock.t)
    params = {"symbol": "XLE", "contractType": "ALL", "range": "ALL"}
    served = env.rt.chains(params, "options_svc", None)
    assert served is env.gateway.served          # Schwab's answer, untouched
    shadow = env.rt.state()["shadow"]["XLE"]
    assert shadow["both"] == 1                   # the 100 call
    assert shadow["only_tasty"] == 3
    assert shadow["only_schwab"] == 0
    assert shadow["gaps"]["bid"]["median"] == 0.0


def test_shadow_compares_a_symbol_at_most_once_a_minute(monkeypatch):
    env = Env(monkeypatch, "shadow", assign={"tastytrade": ["XLE"]})
    env.rt.tick_once()
    fill(env.feed.book, "XLE", env.clock.t)
    calls = []
    real = shadow_compare.compare
    monkeypatch.setattr(shadow_compare, "compare",
                        lambda a, b: calls.append(1) or real(a, b))
    params = {"symbol": "XLE"}
    env.rt.chains(params, "x", None)
    env.clock.t += 30
    env.rt.chains(params, "x", None)
    assert len(calls) == 1
    env.clock.t += 31
    env.rt.chains(params, "x", None)
    assert len(calls) == 2


def test_shadow_skips_unassigned_and_stored_answers(monkeypatch):
    env = Env(monkeypatch, "shadow", assign={"tastytrade": ["XLE"]})
    env.rt.tick_once()
    fill(env.feed.book, "XLE", env.clock.t)
    env.rt.chains({"symbol": "SPY"}, "x", None)
    env.gateway.served = ms.Served("hit", 3.0, data=schwab_chain())
    env.rt.chains({"symbol": "XLE"}, "x", None)
    assert env.rt.state()["shadow"] == {}


# -- Schwab health ----------------------------------------------------------

def test_after_schwab_counts_5xx_but_not_429_or_stored(monkeypatch):
    env = Env(monkeypatch, "shadow")
    sh = env.rt.schwab_health
    for _ in range(10):
        env.rt.after_schwab({"symbol": "SPY"}, ms.UpstreamError(429, "slow down"))
    assert not sh.down()
    for _ in range(4):
        env.clock.t += 2                          # separate failures, not one shared
        env.rt.after_schwab({"symbol": "SPY"}, ms.UpstreamError(504, "timeout"))
    assert not sh.down()
    # a stored answer says nothing about Schwab
    env.rt.after_schwab({"symbol": "SPY"}, ms.Served("hit", 1.0, data=schwab_chain()))
    assert not sh.down()
    env.clock.t += 2
    env.rt.after_schwab({"symbol": "SPY"}, ms.UpstreamError(502, "bad gateway"))
    assert sh.down()
    env.rt.after_schwab({"symbol": "SPY"}, ms.Served("miss", 0.0, data=schwab_chain()))
    assert not sh.down()


def test_coalesced_failure_counts_once(monkeypatch):
    """Requests waiting on one fetch all get its failure: one blip, one count."""
    env = Env(monkeypatch, "shadow",
              health={**fc.DEFAULTS["health"], "schwab_fail_streak": 2})
    for _ in range(5):
        env.rt.after_schwab({"symbol": "SPY"}, ms.UpstreamError(504, "timeout"))
    assert not env.rt.schwab_health.down()
    env.clock.t += 1.5                            # a later, separate failure
    env.rt.after_schwab({"symbol": "SPY"}, ms.UpstreamError(504, "timeout"))
    assert env.rt.schwab_health.down()


def test_failures_of_different_symbols_each_count(monkeypatch):
    env = Env(monkeypatch, "shadow",
              health={**fc.DEFAULTS["health"], "schwab_fail_streak": 2})
    env.rt.after_schwab({"symbol": "SPY"}, ms.UpstreamError(504, "timeout"))
    env.rt.after_schwab({"symbol": "QQQ"}, ms.UpstreamError(504, "timeout"))
    assert env.rt.schwab_health.down()


def test_a_schwab_success_is_recorded_at_once_not_queued(monkeypatch):
    queued = []
    env = Env(monkeypatch, "shadow",
              health={**fc.DEFAULTS["health"], "schwab_fail_streak": 1})
    env.rt._submit = queued.append                # the shadow queue never runs
    env.rt.after_schwab({"symbol": "SPY"}, ms.UpstreamError(500, "down"))
    assert env.rt.schwab_health.down()
    env.rt.after_schwab({"symbol": "SPY"}, ms.Served("miss", 0.0, data=schwab_chain()))
    assert not env.rt.schwab_health.down()
    assert queued == []


def test_a_failed_200_counts_toward_the_streak(monkeypatch):
    env = Env(monkeypatch, "shadow",
              health={**fc.DEFAULTS["health"], "schwab_fail_streak": 2})
    bad = ms.Served("miss", 0.0, data=schwab_chain(status="FAILED"))
    env.rt.after_schwab({"symbol": "SPY"}, bad)
    env.rt.after_schwab({"symbol": "SPY"}, ms.Served(
        "pass", 0.0, body=json.dumps({"status": "SUCCESS"}).encode()))
    assert env.rt.schwab_health.down()


def test_a_malformed_chain_is_contained(monkeypatch):
    env = Env(monkeypatch, "shadow")
    weird = ms.Served("miss", 0.0, data={"status": "SUCCESS",
                                         "callExpDateMap": {"x": 7}})
    env.rt.after_schwab({"symbol": "SPY"}, weird)        # must not raise
    assert _degrade.counts().get("feeds", 0) >= 1


def test_errors_on_the_request_path_reach_health(monkeypatch):
    env = Env(monkeypatch, "shadow",
              gateway=FakeGateway(error=ms.UpstreamError(500, "boom")),
              health={**fc.DEFAULTS["health"], "schwab_fail_streak": 1})
    with pytest.raises(ms.UpstreamError):
        env.rt.chains({"symbol": "SPY"}, "x", None)
    assert env.rt.schwab_health.down()


# -- on ---------------------------------------------------------------------

def _warm_on(monkeypatch, **kw):
    env = Env(monkeypatch, "on", assign={"tastytrade": ["XLE"]}, **kw)
    env.rt.tick_once()
    fill(env.feed.book, "XLE", env.clock.t)
    return env


def test_on_answers_an_owned_warm_symbol_from_the_stream(monkeypatch):
    env = _warm_on(monkeypatch)
    served = env.rt.chains({"symbol": "XLE", "contractType": "ALL",
                            "toDate": (TODAY + timedelta(days=7)).isoformat()},
                           "x", None)
    assert served.kind == fr.TASTY_KIND
    assert served.data["feed"] == "tastytrade"
    assert served.data["numberOfContracts"] == 4
    assert env.gateway.seen == []                 # Schwab never asked


def test_on_answers_other_symbols_from_schwab(monkeypatch):
    env = _warm_on(monkeypatch)
    served = env.rt.chains({"symbol": "SPY"}, "x", None)
    assert served is env.gateway.served


def test_runtime_exception_falls_back_to_schwab(monkeypatch):
    env = _warm_on(monkeypatch)

    def boom(*a, **kw):
        raise RuntimeError("router bug")

    monkeypatch.setattr(env.rt.router, "route_chain", boom)
    served = env.rt.chains({"symbol": "XLE"}, "x", None)
    assert served is env.gateway.served
    assert _degrade.counts().get("feeds", 0) == 1


def test_a_build_failure_falls_back_to_schwab(monkeypatch):
    env = _warm_on(monkeypatch)
    monkeypatch.setattr(tasty_chain, "build_chain",
                        lambda *a, **kw: 1 / 0)
    served = env.rt.chains({"symbol": "XLE", "toDate": EXP.isoformat()}, "x", None)
    assert served is env.gateway.served
    assert _degrade.counts().get("feeds", 0) == 1


def _schwab_down(env):
    # five separate failures (different symbols: one shared failure counts once)
    for sym in ("F1", "F2", "F3", "F4", "F5"):
        env.rt.after_schwab({"symbol": sym}, ms.UpstreamError(500, "down"))
    assert env.rt.schwab_health.down()


def test_on_none_route_is_503(monkeypatch):
    env = Env(monkeypatch, "on", assign={"tastytrade": ["XLE"]},
              gateway=FakeGateway(error=ms.UpstreamError(500, "still down")))
    _schwab_down(env)
    env.rt.tick_once()               # the router routes on what the last tick saw
    with pytest.raises(ms.UpstreamError) as err:
        env.rt.chains({"symbol": "SPY"}, "x", None)
    assert err.value.status_code == 503
    assert "Schwab" in json.dumps(err.value.detail)


def test_a_none_route_still_probes_schwab_so_it_can_recover(monkeypatch):
    env = Env(monkeypatch, "on", assign={"tastytrade": ["XLE"]})
    _schwab_down(env)
    served = env.rt.chains({"symbol": "SPY"}, "x", None)   # Schwab is back
    assert served is env.gateway.served
    assert not env.rt.schwab_health.down()


def test_mode_off_at_request_time_is_plain_schwab(monkeypatch):
    env = _warm_on(monkeypatch)
    set_config(monkeypatch, "off", assign={"tastytrade": ["XLE"]})
    served = env.rt.chains({"symbol": "XLE"}, "x", None)
    assert served is env.gateway.served


def test_switch_pushes_once(monkeypatch):
    env = Env(monkeypatch, "on", assign={"tastytrade": ["XLE"]},
              failover={**fc.DEFAULTS["failover"], "to_tasty": ["QQQ"]})
    fill(env.feed.book, "QQQ", env.clock.t)       # its events arrive at once
    _schwab_down(env)
    env.rt.tick_once()
    assert env.pushes == [("Market data feed switch",
                           ["QQQ: schwab -> tastytrade",
                            "5 failed requests in a row"])]
    env.clock.t += 60
    for name in ("QQQ", "XLE"):                   # the stream keeps ticking
        fill(env.feed.book, name, env.clock.t)
    env.rt.tick_once()
    assert len(env.pushes) == 1


def test_a_failed_push_is_contained(monkeypatch):
    env = Env(monkeypatch, "on", failover={**fc.DEFAULTS["failover"],
                                           "to_tasty": ["QQQ"]})

    def boom(title, lines):
        raise RuntimeError("telegram down")

    env.rt._notify = boom
    fill(env.feed.book, "QQQ", env.clock.t)
    _schwab_down(env)
    env.rt.tick_once()                            # must not raise
    assert env.rt.router.state()["owners"]["QQQ"] == "tastytrade"


# -- quotes -----------------------------------------------------------------

def test_quotes_are_schwab_while_schwab_is_up(monkeypatch):
    env = _warm_on(monkeypatch)
    env.gateway.served = ms.Served("miss", 0.0, data={"XLE": {}})
    served = env.rt.quotes("XLE,AAPL", "x", None)
    assert served is env.gateway.served


def test_quotes_merge_in_failover(monkeypatch):
    env = _warm_on(monkeypatch)
    _schwab_down(env)
    env.gateway.served = ms.Served("miss", 0.0, data={
        "AAPL": {"symbol": "AAPL", "quote": {"lastPrice": 200.0}}})
    served = env.rt.quotes("XLE,AAPL,NOPE", "x", None)
    assert env.gateway.seen[-1][:2] == ("quotes", "AAPL,NOPE")
    assert list(served.data) == ["XLE", "AAPL"]
    q = served.data["XLE"]["quote"]
    assert q["lastPrice"] == 100.5
    assert q["bidPrice"] == pytest.approx(100.49)
    assert served.data["AAPL"]["quote"]["lastPrice"] == 200.0


def test_quotes_in_failover_survive_a_schwab_error(monkeypatch):
    env = _warm_on(monkeypatch)
    _schwab_down(env)
    env.gateway.error = ms.UpstreamError(500, "down")
    served = env.rt.quotes("XLE,AAPL", "x", None)
    assert list(served.data) == ["XLE"]


def test_quotes_from_a_stale_stream_are_not_served(monkeypatch):
    env = _warm_on(monkeypatch)
    _schwab_down(env)
    env.clock.t += 6                              # past [tasty] fresh_sec (5)
    env.gateway.served = ms.Served("miss", 0.0, data={"AAPL": {}})
    served = env.rt.quotes("XLE,AAPL", "x", None)
    assert served is env.gateway.served           # Schwab's answer, as today
    assert env.gateway.seen[-1][:2] == ("quotes", "XLE,AAPL")


def test_quotes_older_than_the_callers_max_age_are_not_served(monkeypatch):
    env = _warm_on(monkeypatch)
    _schwab_down(env)
    env.clock.t += 3
    env.gateway.error = ms.UpstreamError(500, "down")
    with pytest.raises(ms.UpstreamError):
        env.rt.quotes("XLE", "x", "2")
    assert env.rt.quotes("XLE", "x", "4").data["XLE"]["quote"]["lastPrice"] == 100.5


def test_quotes_from_a_down_tasty_are_not_served(monkeypatch):
    env = _warm_on(monkeypatch)
    _schwab_down(env)
    env.auth.ok = False                           # tastytrade sign-in failing
    env.gateway.error = ms.UpstreamError(500, "down")
    with pytest.raises(ms.UpstreamError):
        env.rt.quotes("XLE", "x", None)


def test_quotes_from_the_stream_carry_their_real_age(monkeypatch):
    env = _warm_on(monkeypatch)
    _schwab_down(env)
    env.clock.t += 2.5
    env.gateway.error = ms.UpstreamError(500, "down")
    assert env.rt.quotes("XLE", "x", None).age == pytest.approx(2.5)


def test_quotes_nobody_holds_raise_schwabs_error(monkeypatch):
    env = _warm_on(monkeypatch)
    _schwab_down(env)
    env.gateway.error = ms.UpstreamError(500, "down")
    with pytest.raises(ms.UpstreamError):
        env.rt.quotes("AAPL", "x", None)


# -- state ------------------------------------------------------------------

def test_state_has_no_secret_and_reports_warm(monkeypatch):
    env = _warm_on(monkeypatch)
    env.rt.tick_once()
    st = env.rt.state()
    assert st["mode"] == "on"
    assert st["auth"] == {"ok": True, "reason": None, "stopped": False,
                          "next_try_in_sec": 0.0}
    assert st["warm"]["XLE"] is True
    assert st["feed"]["connected"] is True
    assert st["feed"]["sessions"][0]["used"] > 0
    assert "router" in st and "shadow" in st
    assert "fake-access" not in json.dumps(st)


def test_state_never_raises(monkeypatch):
    env = Env(monkeypatch, "shadow")

    def boom():
        raise RuntimeError("x")

    monkeypatch.setattr(env.auth, "state", boom)
    st = env.rt.state()
    assert st["mode"] == "shadow" and "error" in st


# -- the nested-chain fetch -------------------------------------------------

class Resp:
    def __init__(self, status, body=None):
        self.status_code, self._body = status, body

    def json(self):
        return self._body


def test_get_nested_sends_token_agent_and_timeout():
    seen = {}

    def get(url, headers=None, timeout=None):
        seen.update(url=url, headers=headers, timeout=timeout)
        return Resp(200, {"data": {}})

    fetch = fr.nested_fetcher(FakeAuth(), get=get)
    assert fetch("SPX") == {"data": {}}
    assert seen["url"] == "https://api.tastyworks.com/option-chains/SPX/nested"
    assert seen["headers"]["Authorization"] == "Bearer fake-access"
    assert seen["headers"]["User-Agent"] == "neuralstrike-proxy/1.0"
    assert seen["timeout"] == 15


def test_get_nested_raises_on_a_refusal_without_the_body():
    fetch = fr.nested_fetcher(
        FakeAuth(), get=lambda *a, **kw: Resp(401, {"secret": "sekrit"}))
    with pytest.raises(RuntimeError) as err:
        fetch("SPY")
    assert "401" in str(err.value) and "sekrit" not in str(err.value)


def test_get_nested_without_a_token_raises():
    auth = FakeAuth()
    auth.access_token = lambda: None
    with pytest.raises(RuntimeError):
        fr.nested_fetcher(auth, get=lambda *a, **kw: Resp(200, {}))("SPY")


# -- shadow_compare ---------------------------------------------------------

def _c(put_call, **kw):
    base = {"putCall": put_call, "bid": 1.0, "ask": 1.2, "mark": 1.1,
            "delta": 0.5, "gamma": 0.05, "volatility": 20.0, "openInterest": 100}
    base.update(kw)
    return [base]


def test_compare_counts_and_gaps():
    schwab = {"callExpDateMap": {"2026-12-21:3": {
                  "100.0": _c("CALL"), "101.0": _c("CALL", bid=2.0),
                  "102.0": _c("CALL")}},
              "putExpDateMap": {"2026-12-21:3": {"100.0": _c("PUT")}}}
    tasty = {"callExpDateMap": {"2026-12-21:3": {
                 "100.0": _c("CALL", bid=1.1), "101.0": _c("CALL", bid=1.0),
                 "103.0": _c("CALL")}},
             "putExpDateMap": {"2026-12-21:3": {"100.0": _c("PUT", gamma=-999)}}}
    out = shadow_compare.compare(schwab, tasty)
    assert (out["both"], out["only_schwab"], out["only_tasty"]) == (3, 1, 1)
    bid = out["gaps"]["bid"]
    assert bid["n"] == 3
    assert bid["median"] == pytest.approx(0.1)
    assert bid["p95"] == pytest.approx(1.0)
    assert out["gaps"]["gamma"]["n"] == 2        # -999 is no reading
    assert set(out["gaps"]) == {"bid", "ask", "mark", "delta", "gamma",
                                "volatility", "openInterest"}


def test_compare_of_empty_chains():
    out = shadow_compare.compare({}, None)
    assert (out["both"], out["only_schwab"], out["only_tasty"]) == (0, 0, 0)
    assert out["gaps"]["bid"] == {"n": 0, "median": None, "p95": None}


def test_compare_matches_strike_keys_by_value():
    a = {"callExpDateMap": {"2026-12-21:3": {"100.0": _c("CALL")}}}
    b = {"callExpDateMap": {"2026-12-21:4": {"100": _c("CALL")}}}
    assert shadow_compare.compare(a, b)["both"] == 1
