import logging
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import feed_router as fr  # noqa: E402

TODAY = date(2026, 12, 18)
CFG = {"tasty": {"fresh_sec": 5}, "window": {"days": 7},
       "failover": {"failback_after_min": 15, "max_switches_per_session": 2}}
TASTY_OWNED = {"SPY"}
TO_TASTY = ["$SPX", "QQQ"]


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class SH:
    def __init__(self):
        self.is_down = False
        self.why = None
        self.since = 0.0

    def down(self):
        return self.is_down

    def reason(self):
        return self.why

    def healthy_since(self):
        return None if self.is_down else self.since


class TH(SH):
    def down(self, now):
        return self.is_down


class Subs:
    def __init__(self):
        self.warm_set = set()
        self.fresh_set = set()
        self.ensured = []
        self.released = []
        self.ensure_ok = True

    def ensure(self, symbol, today, reserve=False):
        self.ensured.append((symbol, today, reserve))
        if self.ensure_ok:
            self.warm_set.add(symbol)
        return self.ensure_ok

    def release(self, symbol):
        self.released.append(symbol)
        self.warm_set.discard(symbol)

    def warm(self, symbol):
        return symbol in self.warm_set

    def fresh(self, symbol, now, max_sec):
        return symbol in self.fresh_set

    def symbols(self):
        return list(self.warm_set)


class Env:
    def __init__(self, cfg=None, on_switch=None):
        self.clock = Clock()
        self.sh, self.th, self.subs = SH(), TH(), Subs()
        self.day = TODAY
        self.events = []
        self.r = fr.FeedRouter(
            cfg or CFG, self.sh, self.th, self.subs,
            today=lambda: self.day,
            on_switch=on_switch or (lambda *a: self.events.append(a)),
            owner_of=lambda s: "tastytrade" if s in TASTY_OWNED else "schwab",
            to_tasty=lambda: list(TO_TASTY),
            assigned=lambda: list(TASTY_OWNED))

    def route(self, sym, params=None, max_age=None):
        # A request tastytrade can answer: a week ahead, every strike.
        if params is None:
            params = {"toDate": "2026-12-24"}
        return self.r.route_chain(sym, params, max_age, self.clock.t)

    def tick(self, advance=60.0):
        self.clock.t += advance
        self.r.tick(self.clock.t)


def test_unassigned_symbol_goes_to_schwab():
    assert Env().route("IWM") == "schwab"


def test_wide_request_goes_to_schwab():
    e = Env()
    e.subs.warm_set.add("SPY")
    assert e.route("SPY", {"toDate": "2026-12-25"}) == "tastytrade"
    assert e.route("SPY", {"toDate": "2026-12-26"}) == "schwab"


def test_cold_tasty_symbol_is_answered_by_schwab():
    assert Env().route("SPY") == "schwab"


def test_toDate_absent_goes_to_schwab():
    # Schwab answers every expiry when toDate is absent; the stream holds 7 days.
    e = Env()
    e.subs.warm_set.add("SPY")
    assert e.route("SPY", {}) == "schwab"


def test_tasty_down_moves_its_symbols_to_schwab():
    e = Env()
    e.subs.warm_set.add("SPY")
    e.th.is_down, e.th.why = True, "feed stale"
    e.tick()
    assert e.route("SPY") == "schwab"
    assert e.r.state()["owners"]["SPY"] == "schwab"
    assert e.events == [("SPY", "tastytrade", "schwab", "feed stale")]


def test_schwab_down_starts_cold_standby_and_switches_when_warm():
    e = Env()
    e.sh.is_down, e.sh.why = True, "5 failures"
    e.subs.ensure_ok = False
    e.tick()
    assert ("$SPX", TODAY, True) in e.subs.ensured
    assert e.events == []
    e.subs.ensure_ok = True
    e.tick()
    assert ("$SPX", "schwab", "tastytrade", "5 failures") in e.events
    assert e.r.state()["owners"]["$SPX"] == "tastytrade"
    assert e.route("$SPX") == "tastytrade"


def test_schwab_down_and_tasty_cold_answers_none():
    e = Env()
    e.sh.is_down = True
    e.subs.ensure_ok = False
    e.tick()
    assert e.route("IWM") == "none"
    assert e.route("SPY") == "none"


def test_failback_after_fifteen_healthy_minutes_one_per_tick():
    e = Env(cfg={**CFG, "failover": {**CFG["failover"],
                                      "max_switches_per_session": 5}})
    e.sh.is_down = True
    e.tick()
    assert {x[0] for x in e.events} == {"$SPX", "QQQ"}
    e.events.clear()
    e.sh.is_down = False
    e.sh.since = e.clock.t
    e.tick(advance=14 * 60)
    assert e.events == []
    e.tick(advance=2 * 60)
    assert len(e.events) == 1 and e.events[0][2] == "schwab"
    e.tick()
    assert len(e.events) == 2
    assert sorted(e.subs.released) == ["$SPX", "QQQ"]
    assert e.route("$SPX") == "schwab"


def test_max_two_switches_per_session():
    e = Env()
    e.subs.warm_set.add("SPY")
    for _ in range(3):
        e.th.is_down, e.th.why = True, "x"
        e.tick()
        e.th.is_down = False
        e.th.since = 0.0
        e.tick(advance=16 * 60)
    assert len(e.events) == 2
    assert e.r.state()["switches"]["SPY"] == 2


def test_switch_cap_still_answers_from_healthy_feed():
    e = Env()
    e.subs.warm_set.add("SPY")
    for _ in range(2):
        e.th.is_down = True
        e.tick()
        e.th.is_down = False
        e.th.since = 0.0
        e.tick(advance=16 * 60)
    n = len(e.events)
    e.th.is_down = True
    e.tick()
    assert len(e.events) == n
    assert e.route("SPY") == "schwab"


def test_switch_calls_on_switch_with_reason():
    e = Env()
    e.subs.warm_set.add("SPY")
    e.th.is_down, e.th.why = True, "no data for 30s"
    e.tick()
    assert e.events[0] == ("SPY", "tastytrade", "schwab", "no data for 30s")


def test_max_age_zero_needs_fresh_stream():
    e = Env()
    e.subs.warm_set.add("SPY")
    assert e.route("SPY", max_age="0") == "schwab"
    e.subs.fresh_set.add("SPY")
    assert e.route("SPY", max_age="0") == "tastytrade"
    assert e.route("SPY", max_age="30") == "tastytrade"


def test_route_chain_never_calls_ensure():
    e = Env()
    e.sh.is_down = True
    e.route("SPY")
    e.route("$SPX")
    e.route("IWM")
    assert e.subs.ensured == []


def test_on_switch_exception_is_contained(caplog):
    def boom(*a):
        raise RuntimeError("secret detail")
    e = Env(on_switch=boom)
    e.subs.warm_set.add("SPY")
    e.th.is_down = True
    with caplog.at_level(logging.WARNING):
        e.tick()
    assert e.r.state()["owners"]["SPY"] == "schwab"
    assert "RuntimeError" in caplog.text
    assert "secret detail" not in caplog.text


def test_switch_counts_reset_on_new_day():
    e = Env()
    e.subs.warm_set.add("SPY")
    e.th.is_down = True
    e.tick()
    assert e.r.state()["switches"]["SPY"] == 1
    e.day = date(2026, 12, 21)
    e.tick()
    assert e.r.state()["switches"].get("SPY", 0) == 0


def test_tick_keeps_tasty_owned_subscriptions_alive():
    e = Env()
    e.tick()
    assert ("SPY", TODAY, False) in e.subs.ensured


def test_state_reports_health_reasons():
    e = Env()
    e.sh.is_down, e.sh.why = True, "r"
    e.tick()
    s = e.r.state()
    assert s["schwab"] == {"down": True, "reason": "r"}
    assert s["tastytrade"]["down"] is False


def test_standby_never_warm_released_after_schwab_recovers():
    e = Env()
    e.sh.is_down = True
    e.subs.ensure_ok = False
    e.tick()
    assert ("$SPX", TODAY, True) in e.subs.ensured
    e.sh.is_down = False
    e.sh.since = e.clock.t
    e.tick(advance=14 * 60)
    assert e.subs.released == []
    e.tick(advance=2 * 60)
    assert sorted(e.subs.released) == ["$SPX", "QQQ"]
    n = len(e.subs.released)
    e.tick()
    assert len(e.subs.released) == n


def test_tasty_down_return_releases_standby_after_recovery():
    e = Env()
    e.sh.is_down = True
    e.tick()
    assert e.r.state()["owners"]["$SPX"] == "tastytrade"
    e.sh.is_down = False
    e.sh.since = e.clock.t
    e.th.is_down = True
    e.tick()
    assert e.r.state()["owners"]["$SPX"] == "schwab"
    assert e.subs.released == []
    e.th.is_down = False
    e.tick(advance=16 * 60)
    assert sorted(e.subs.released) == ["$SPX", "QQQ"]


def test_standby_kept_while_schwab_down():
    e = Env()
    e.sh.is_down = True
    e.subs.ensure_ok = False
    for _ in range(20):
        e.tick()
    assert e.subs.released == []
