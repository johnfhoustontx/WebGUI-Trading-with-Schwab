"""feeds_runtime: /ES and /NQ answered from tastytrade's stream only.

A futures symbol is never sent to Schwab and never routed; it is served from
the held band, or refused with a 503 and a plain reason.
"""
import json
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import feeds_runtime as fr  # noqa: E402
import market_store as ms  # noqa: E402
from services import _degrade  # noqa: E402
from shared import feeds_config as fc  # noqa: E402
from test_feeds_runtime import (  # noqa: E402
    Env, FakeAuth, FakeGateway, Resp, schwab_chain)

FIX = Path(__file__).parent / "fixtures" / "tasty"
TODAY = date(2026, 12, 18)
NESTED = json.loads((FIX / "nested_futures_ES.json").read_text())
INSTR = json.loads((FIX / "instruments_futures_ES.json").read_text())
STREAMER = "/ESH27:XCME"
PRICE = 7370.0


def futures_cfg(gamma="collect", **over):
    return {"futures": {**fc.DEFAULTS["futures"], "gamma": gamma, **over}}


class FEnv(Env):
    """An Env whose tastytrade fetches answer for /ES and /NQ."""

    def __init__(self, monkeypatch, mode="shadow", gamma="collect", **tables):
        self.instr_calls = []
        self.fut_nested = []
        super().__init__(monkeypatch, mode, **{**futures_cfg(gamma), **tables})
        self.rt.subs._get_nested = self._nested
        self.rt._get_instruments = self._instruments

    def _nested(self, name):
        self.fut_nested.append(name)
        return NESTED

    def _instruments(self, symbol):
        self.instr_calls.append(symbol)
        return INSTR

    def price(self, px=PRICE):
        self.feed.book.apply("Trade", {"eventSymbol": STREAMER, "price": px,
                                       "dayVolume": 10}, self.clock())

    def warm_up(self):
        """Two ticks: the first subscribes the future, the second (a price
        in the book) its band; then every held contract gets its events."""
        self.rt.tick_once()
        self.price()
        self.rt.tick_once()
        now = self.clock()
        for c in self.rt.subs.contracts("/ES"):
            s = c.streamer_symbol
            self.feed.book.apply("Quote", {"eventSymbol": s, "bidPrice": 5.0,
                                           "askPrice": 5.5}, now)
            self.feed.book.apply("Summary", {"eventSymbol": s,
                                             "openInterest": 100,
                                             "prevDayClosePrice": 5.0}, now)
            self.feed.book.apply("Greeks", {
                "eventSymbol": s, "price": 5.2, "volatility": 0.2,
                "delta": 0.5, "gamma": 0.001, "theta": -1.0, "vega": 2.0,
                "rho": 0.1}, now)


@pytest.fixture(autouse=True)
def _clean():
    fc.reset()
    _degrade.reset()
    yield
    fc.reset()


def _es(env, **over):
    return env.rt.chains({"symbol": "/ES", "contractType": "ALL",
                          "range": "ALL", **over}, "t", None)


def test_futures_chain_served_from_stream(monkeypatch):
    env = FEnv(monkeypatch)
    env.warm_up()
    served = _es(env)
    assert served.kind == fr.TASTY_KIND
    chain = served.data
    assert chain["feed"] == "tastytrade" and chain["underlyingPrice"] == PRICE
    assert chain["callExpDateMap"] and chain["putExpDateMap"]
    assert env.instr_calls == ["/ES"] or "/ES" in env.instr_calls
    assert env.gateway.seen == []


def test_futures_multiplier_comes_from_instruments(monkeypatch):
    env = FEnv(monkeypatch)
    env.warm_up()
    row = next(iter(next(iter(_es(env).data["callExpDateMap"].values())).values()))[0]
    assert row["multiplier"] == 50.0


def test_futures_never_sent_to_schwab(monkeypatch):
    for mode in ("shadow", "on"):
        for gamma in ("off", "collect"):
            env = FEnv(monkeypatch, mode, gamma)
            with pytest.raises(ms.UpstreamError) as err:
                _es(env)                       # cold: nothing held yet
            assert err.value.status_code == 503
            assert env.gateway.seen == []


def test_futures_503_when_off(monkeypatch):
    env = FEnv(monkeypatch, gamma="collect")
    env.warm_up()
    _es(env)
    fc.reset()
    monkeypatch.setattr(fc, "load", lambda: {
        **fc.DEFAULTS, "mode": "shadow", **futures_cfg("off")})
    with pytest.raises(ms.UpstreamError) as err:
        _es(env)
    assert err.value.status_code == 503
    assert "off" in err.value.detail["reason"]
    assert env.gateway.seen == []


def test_futures_503_when_feed_mode_off(monkeypatch):
    env = FEnv(monkeypatch)
    env.warm_up()
    monkeypatch.setattr(fc, "load", lambda: {
        **fc.DEFAULTS, "mode": "off", **futures_cfg("collect")})
    with pytest.raises(ms.UpstreamError) as err:
        _es(env)
    assert err.value.status_code == 503 and env.gateway.seen == []


def test_futures_503_when_cold_or_stale(monkeypatch):
    env = FEnv(monkeypatch)
    with pytest.raises(ms.UpstreamError) as cold:
        _es(env)
    assert cold.value.status_code == 503
    env.warm_up()
    _es(env)                                   # fine now
    env.clock.t += 61.0                        # past [futures] stale_sec = 60
    with pytest.raises(ms.UpstreamError) as stale:
        _es(env)
    assert stale.value.status_code == 503
    assert "stale" in stale.value.detail["reason"]
    assert env.gateway.seen == []


def test_stale_sec_comes_from_config(monkeypatch):
    env = FEnv(monkeypatch, futures={**fc.DEFAULTS["futures"],
                                     "gamma": "collect", "stale_sec": 5})
    env.warm_up()
    env.clock.t += 6.0
    with pytest.raises(ms.UpstreamError):
        _es(env)


def test_503_detail_carries_no_secret_or_url(monkeypatch):
    env = FEnv(monkeypatch)
    with pytest.raises(ms.UpstreamError) as err:
        _es(env)
    text = json.dumps(err.value.detail).lower()
    assert "fake-access" not in text and "http" not in text


def test_yesterdays_band_is_not_served(monkeypatch):
    env = FEnv(monkeypatch)
    env.warm_up()
    day = {"d": TODAY}
    env.rt._today = lambda: day["d"]
    env.rt.subs._clock = env.clock
    day["d"] = date(2026, 12, 19)              # the CT day moved on
    with pytest.raises(ms.UpstreamError):
        _es(env)


def test_off_mode_unchanged(monkeypatch):
    env = FEnv(monkeypatch, "shadow")
    monkeypatch.setattr(fc, "load", lambda: {
        **fc.DEFAULTS, "mode": "off", **futures_cfg("collect")})
    got = env.rt.chains({"symbol": "SPY"}, "t", None)
    assert got is env.gateway.served
    assert env.gateway.seen[0][1]["symbol"] == "SPY"


def test_equity_answer_unchanged_with_futures_on(monkeypatch):
    env = FEnv(monkeypatch, "shadow")
    env.warm_up()
    got = env.rt.chains({"symbol": "XLE"}, "t", None)
    assert got is env.gateway.served


def test_tick_holds_nothing_when_futures_gamma_off(monkeypatch):
    env = FEnv(monkeypatch, gamma="off")
    env.rt.tick_once()
    env.price()
    env.rt.tick_once()
    assert "/ES" not in env.rt.subs.symbols() and env.instr_calls == []


def test_turning_off_releases_the_subscriptions(monkeypatch):
    env = FEnv(monkeypatch)
    env.warm_up()
    assert "/ES" in env.rt.subs.symbols()
    monkeypatch.setattr(fc, "load", lambda: {
        **fc.DEFAULTS, "mode": "shadow", **futures_cfg("off")})
    env.rt.tick_once()
    assert "/ES" not in env.rt.subs.symbols() and "/NQ" not in env.rt.subs.symbols()
    assert env.rt.state()["futures"]["/ES"]["state"] == "off"


def test_instruments_fetched_once_a_day(monkeypatch):
    env = FEnv(monkeypatch)
    env.warm_up()
    env.rt.tick_once()
    env.rt.tick_once()
    assert env.instr_calls.count("/ES") == 1


def test_a_failed_instruments_fetch_never_raises(monkeypatch):
    env = FEnv(monkeypatch)

    def boom(symbol):
        raise RuntimeError("instruments HTTP 500")

    env.rt._get_instruments = boom
    env.rt.tick_once()
    assert "/ES" not in env.rt.subs.symbols()
    assert env.rt.state()["futures"]["/ES"]["state"] == "not subscribed"


def test_state_reports_futures(monkeypatch):
    env = FEnv(monkeypatch)
    assert env.rt.state()["futures"]["/ES"] == {
        "state": "not subscribed", "centre": None, "contracts": 0, "front": None}
    env.rt.tick_once()
    waiting = env.rt.state()["futures"]["/ES"]
    assert waiting["state"] == "waiting" and waiting["front"] == "/ESH7"
    env.price()
    env.rt.tick_once()
    got = env.rt.state()["futures"]["/ES"]
    assert got["state"] == "subscribed" and got["centre"] == PRICE
    assert got["contracts"] > 0 and got["front"] == "/ESH7"
    assert set(env.rt.state()["futures"]) == {"/ES", "/NQ"}


def test_state_futures_carries_no_secret(monkeypatch):
    env = FEnv(monkeypatch)
    env.warm_up()
    assert "fake-access" not in json.dumps(env.rt.state())


# -- the fetchers -----------------------------------------------------------

def test_nested_fetcher_asks_the_futures_path_for_a_slash_name():
    seen = {}

    def get(url, headers=None, timeout=None):
        seen["url"] = url
        return Resp(200, {"data": {}})

    fr.nested_fetcher(FakeAuth(), get=get)("/ES")
    assert seen["url"].endswith("/futures-option-chains/ES/nested")
    fr.nested_fetcher(FakeAuth(), get=get)("SPY")
    assert seen["url"].endswith("/option-chains/SPY/nested")


def test_instruments_fetcher_path_and_no_body_in_the_error():
    seen = {}

    def get(url, headers=None, timeout=None):
        seen.update(url=url, headers=headers)
        return Resp(200, {"data": {}})

    fr.instruments_fetcher(FakeAuth(), get=get)("/NQ")
    assert seen["url"].endswith("/instruments/futures?product-code=NQ")
    assert seen["headers"]["Authorization"] == "Bearer fake-access"
    with pytest.raises(RuntimeError) as err:
        fr.instruments_fetcher(FakeAuth(), get=lambda *a, **k: Resp(
            500, {"secret": "sekrit"}))("/ES")
    assert "500" in str(err.value) and "sekrit" not in str(err.value)


def test_a_401_invalidates_the_token_on_the_futures_path():
    class A(FakeAuth):
        dropped = False

        def invalidate_access(self):
            self.dropped = True

    a = A()
    with pytest.raises(RuntimeError):
        fr.instruments_fetcher(a, get=lambda *x, **k: Resp(401, {}))("/ES")
    assert a.dropped


# -- the route --------------------------------------------------------------

def test_route_refuses_a_futures_symbol_without_a_runtime(monkeypatch):
    from fastapi.testclient import TestClient

    import schwab_proxy

    class Boom:
        def chains(self, *a, **k):
            raise AssertionError("Schwab was called for a future")

    monkeypatch.setattr(schwab_proxy, "_FEEDS", None)
    monkeypatch.setattr(schwab_proxy, "_GATEWAY", Boom())
    r = TestClient(schwab_proxy.app).get("/chains", params={"symbol": "/ES"})
    assert r.status_code == 503


def test_route_serves_a_futures_chain_with_the_feed_header(monkeypatch):
    from fastapi.testclient import TestClient

    import schwab_proxy

    env = FEnv(monkeypatch)
    env.warm_up()
    monkeypatch.setattr(schwab_proxy, "_FEEDS", env.rt)
    r = TestClient(schwab_proxy.app).get("/chains", params={"symbol": "/ES"})
    assert r.status_code == 200
    assert r.headers["X-Feed"] == "tastytrade"
    assert r.json()["feed"] == "tastytrade"


def test_gateway_unused_fixture_sanity():
    # the Schwab fake in Env is a real answer for equities (guard the helpers)
    assert FakeGateway(served=ms.Served("miss", 0.0, data=schwab_chain())).chains(
        {}, "t").data["status"] == "SUCCESS"
