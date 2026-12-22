"""feeds_runtime: /ES and /NQ answered from tastytrade's stream only.

A futures symbol is never sent to Schwab and never routed; it is served from
the held band, or refused with a 503 and a plain reason.
"""
import json
import sys
from datetime import date, datetime, time
from zoneinfo import ZoneInfo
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
CT = ZoneInfo("America/Chicago")
STREAMER = "/ESH27:XCME"
PRICE = 7370.0


def futures_cfg(gamma="collect", **over):
    """The futures config these runtime tests run under. TODAY is the /ESZ6
    expiry day, and the band now follows the futures SESSION (Ruling L), so
    with the shipped ``band_roll_days = 0`` its front on TODAY is /ESZ6. These
    tests exercise the runtime on a /ESH7 day (STREAMER), so they roll the band
    one day early; the roll itself is pinned in test_feeds_runtime_final_fixes
    under the shipped default."""
    return {"futures": {**fc.DEFAULTS["futures"], "band_roll_days": 1,
                        "gamma": gamma, **over}}


class FEnv(Env):
    """An Env whose tastytrade fetches answer for /ES and /NQ."""

    def __init__(self, monkeypatch, mode="shadow", gamma="collect", **tables):
        self.instr_calls = []
        self.nested_payload = NESTED
        self.fut_nested = []
        super().__init__(monkeypatch, mode, **{**futures_cfg(gamma), **tables})
        self.rt.subs._get_nested = self._nested
        self.rt._get_instruments = self._instruments
        self.ct_time = time(10, 0)
        self.rt._now_ct = lambda: datetime.combine(
            self.rt._today(), self.ct_time, tzinfo=CT)

    def _nested(self, name):
        self.fut_nested.append(name)
        return self.nested_payload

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


# -- fix round 1 --------------------------------------------------------------

def test_futures_do_not_count_against_tasty_health(monkeypatch):
    env = FEnv(monkeypatch, "on", gamma="off", **{})
    env.rt.tick_once()                       # equities held, fresh
    fill_now = env.clock()
    for sym in ("XLE",):
        env.feed.book.apply("Trade", {"eventSymbol": sym, "price": 100.0,
                                      "dayVolume": 1}, fill_now)
    monkeypatch.setattr(fc, "load", lambda: {
        **fc.DEFAULTS, "mode": "on", **futures_cfg("collect")})
    env.rt.tick_once()                       # /ES subscribed, no event yet
    assert "/ES" in env.rt.subs.symbols()
    assert "/ES" not in env.rt.newest_events()
    assert env.pushes == []
    assert not env.rt.tasty_health.down(env.clock())


def test_held_quotes_skip_futures(monkeypatch):
    env = FEnv(monkeypatch, "on")
    env.warm_up()
    held, _ = env.rt._held_quotes(["/ES"], env.clock(), 5.0)
    assert held == {}


def _at(env, day, hh, mm):
    env.rt._today = lambda: day
    env.ct_time = time(hh, mm)


def _expiries(chain):
    return {k.split(":")[0] for k in chain["callExpDateMap"]}


def test_expiry_day_contract_gone_after_settlement(monkeypatch):
    env = FEnv(monkeypatch)
    env.nested_payload = _with_same_day_expiry()
    env.warm_up()                                       # Friday 10:00
    ex = {c.expiration for c in env.rt.subs.contracts("/ES")}
    assert TODAY in ex                                  # fixture has today's
    assert TODAY.isoformat() in _expiries(_es(env).data)
    env.ct_time = time(15, 30)
    env.price()
    env.rt.tick_once()
    got = _es(env).data
    assert TODAY.isoformat() not in _expiries(got) and got["callExpDateMap"]


def test_after_the_session_rolls_the_next_trading_day_is_today(monkeypatch):
    env = FEnv(monkeypatch)
    env.nested_payload = _with_same_day_expiry()
    env.warm_up()
    env.ct_time = time(17, 30)                          # Friday evening
    env.price()
    env.rt.tick_once()                                  # re-cut for Monday
    env.rt.tick_once()
    now = env.clock()
    for c in env.rt.subs.contracts("/ES"):
        s = c.streamer_symbol
        env.feed.book.apply("Quote", {"eventSymbol": s, "bidPrice": 5.0,
                                      "askPrice": 5.5}, now)
        env.feed.book.apply("Summary", {"eventSymbol": s, "openInterest": 1,
                                        "prevDayClosePrice": 5.0}, now)
        env.feed.book.apply("Greeks", {
            "eventSymbol": s, "price": 5.2, "volatility": 0.2, "delta": 0.5,
            "gamma": 0.001, "theta": -1.0, "vega": 2.0, "rho": 0.1}, now)
    keys = list(_es(env).data["callExpDateMap"])
    assert all(k.split(":")[0] >= "2026-12-21" for k in keys)
    monday = [k for k in keys if k.startswith("2026-12-21")]
    assert monday and monday[0].endswith(":0")          # DTE 0 on Monday


def test_expiration_date_is_zone_aware_at_settle_time(monkeypatch):
    env = FEnv(monkeypatch)
    env.nested_payload = _with_same_day_expiry()
    env.warm_up()
    dates = {}
    for k, strikes in _es(env).data["callExpDateMap"].items():
        row = next(iter(strikes.values()))[0]
        dates[k.split(":")[0]] = row["expirationDate"]
    winter = dates["2026-12-18"]
    assert winter == "2026-12-18T21:00:00.000+00:00"    # 15:00 CST
    import tasty_chain
    july = tasty_chain.parse_nested(
        {"data": {"items": [{"underlying-symbol": "/ESU6", "expirations": [{
            "expiration-date": "2026-07-17", "strikes": [{
                "strike-price": "1", "call": "X C",
                "call-streamer-symbol": "./XC"}]}]}]}})[0]
    row = tasty_chain._contract_row(
        july,
        {"Greeks": {"price": 1, "volatility": 0.2, "delta": 0.5,
                    "gamma": 0.1, "theta": -1, "vega": 1}},
        7000.0, date(2026, 7, 1), 50.0, settle_time=time(15, 0))
    assert row["expirationDate"].endswith("T20:00:00.000+00:00")  # 15:00 CDT only for a July expiry


def test_equity_expiration_date_unchanged():
    import tasty_chain
    c = tasty_chain.parse_nested(
        {"data": {"items": [{"underlying-symbol": "X", "expirations": [{
            "expiration-date": "2026-07-17", "strikes": [{
                "strike-price": "1", "call": "X C", "call-streamer-symbol": ".XC"}]}]}]}})[0]
    row = tasty_chain._contract_row(
        c, {"Greeks": {"price": 1, "volatility": 0.2, "delta": 0.5,
                       "gamma": 0.1, "theta": -1, "vega": 1}}, 10.0,
        date(2026, 7, 1))
    assert row["expirationDate"] == "2026-07-17T21:00:00.000+00:00"


def test_settle_time_comes_from_config(monkeypatch):
    env = FEnv(monkeypatch, **futures_cfg(settle_time="11:00"))
    env.nested_payload = _with_same_day_expiry()
    env.ct_time = time(11, 30)
    env.warm_up()
    assert TODAY.isoformat() not in _expiries(_es(env).data)


def test_instruments_failure_backs_off_and_resets(monkeypatch):
    env = FEnv(monkeypatch)
    calls = []

    def boom(symbol):
        calls.append(symbol)
        raise RuntimeError("futures instruments HTTP 401")

    env.rt._get_instruments = boom
    env.rt.tasty_health.down = lambda now: False    # the clock jumps here
    for _ in range(5):
        env.rt.tick_once()                    # same clock: inside the wait
    assert calls.count("/ES") == 1
    env.clock.t += 61
    env.rt.tick_once()
    assert calls.count("/ES") == 2
    env.clock.t += 61                         # wait is now 120
    env.rt.tick_once()
    assert calls.count("/ES") == 2
    env.clock.t += 60
    env.rt.tick_once()
    assert calls.count("/ES") == 3
    assert _degrade.counts().get("feeds", 0) == 0
    env.rt._get_instruments = env._instruments
    env.clock.t += 5000
    env.rt.tick_once()
    assert env.rt.state()["futures"]["/ES"]["state"] == "waiting"
    assert env.rt._instr_fail.get("/ES") is None


def _with_same_day_expiry():
    """The fixture's Friday-18th weekly is on the back contract; put it on
    the front one, as a real Friday weekly is."""
    import copy
    p = copy.deepcopy(NESTED)
    for it in p["data"]["option-chains"]:
        for e in it["expirations"]:
            if e["expiration-date"] == "2026-12-18":
                e["underlying-symbol"] = "/ESH7"
    return p


def test_chain_price_follows_the_quotes_when_trades_stop(monkeypatch):
    """2026-12-22: /ES served 7415.75, the last trade of the evening before,
    beside a live 7377.75 / 7378.00 quote."""
    env = FEnv(monkeypatch)
    env.warm_up()
    env.clock.t += 61.0                        # past [futures] stale_sec = 60
    bid, ask = PRICE - 37.75, PRICE - 37.25
    env.feed.book.apply("Quote", {"eventSymbol": STREAMER, "bidPrice": bid,
                                  "askPrice": ask}, env.clock())
    chain = _es(env).data
    assert chain["underlyingPrice"] == chain["underlying"]["last"] == PRICE - 37.5
