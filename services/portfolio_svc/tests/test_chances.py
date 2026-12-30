"""The three chances behind the Review thermometer."""
import datetime as dt
import math

import pytest

from services.portfolio_svc import chances as ch
from shared import market_calendar as mc

R = ch.RISK_FREE_RATE
YEARS = 30 / 365
ON = {"enabled": True, "refresh_sec": 30}


def _leg(right, strike, short, vol, spot=100.0, years=YEARS):
    return {"right": right, "strike": strike, "short": short,
            "mark": float(ch.bs_price_v(spot, strike, years, R, vol,
                                        "call" if right == "C" else "put"))}


def _trade(legs, side, entry, underlying="NVDA", expiry="2026-12-18"):
    net = sum((-1 if leg["short"] else 1) * leg["mark"] for leg in legs)
    return {"key": "k", "underlying": underlying, "legs": legs, "side": side,
            "entry": entry, "mark": -net if side == "credit" else net, "expiry": expiry}


def _spread(vol=0.4, **kw):
    return _trade([_leg("P", 95.0, True, vol), _leg("P", 90.0, False, vol)],
                  "credit", 1.2, **kw)


def _touch(spot, level, vol, years):
    """Closed form: a drifting log price touches ``level`` above it by ``years``."""
    b, s, m = math.log(level / spot), vol * math.sqrt(years), R - vol * vol / 2
    return (ch.norm_cdf((m * years - b) / s)
            + math.exp(2 * m * b / vol ** 2) * ch.norm_cdf((-b - m * years) / s))


def test_the_assignment_chance_is_the_short_strike_in_the_money():
    legs = _spread()["legs"]
    d2 = (math.log(100 / 95) + (R - 0.08) * YEARS) / (0.4 * math.sqrt(YEARS))
    assert ch.assign_chance(legs, [0.4, 0.4], 100.0, YEARS) == pytest.approx(ch.norm_cdf(-d2))


def test_a_condors_two_short_sides_add():
    put, call = _leg("P", 95.0, True, 0.4), _leg("C", 105.0, True, 0.4)
    both = ch.assign_chance([put, call], [0.4, 0.4], 100.0, YEARS)
    assert both == pytest.approx(ch.assign_chance([put], [0.4], 100.0, YEARS)
                                 + ch.assign_chance([call], [0.4], 100.0, YEARS))


@pytest.mark.parametrize("level", [104.0, 108.0, 115.0])
def test_a_reached_chance_matches_the_closed_form(level):
    """A deep call with almost no time value is worth the stock less its
    strike, so its target is a stock price and the closed form applies."""
    vol = 0.4
    leg = {**_leg("C", 20.0, False, vol), "qty": 1}
    target = level - 20.0 * math.exp(-R * YEARS)
    _stop, got = ch.first_reached([leg], [vol], 100.0, YEARS, "debit",
                                  leg["mark"], 0.5, target)
    assert got == pytest.approx(_touch(100.0, level, vol, YEARS), abs=0.02)


def test_stop_and_target_never_add_past_one_and_follow_the_price():
    near, far = _spread(), None
    legs = [_leg("P", 95.0, True, 0.4, spot=110.0), _leg("P", 90.0, False, 0.4, spot=110.0)]
    far = _trade(legs, "credit", 1.2)
    a = ch.read(near, [1, 1], 100.0, 2.4, 0.6, YEARS)
    b = ch.read(far, [1, 1], 110.0, 2.4, 0.3, YEARS)
    for got in (a, b):
        assert 0 < got["stop"] + got["target"] <= 101         # each is rounded
    assert b["stop"] < a["stop"] and b["assign"] < a["assign"]


def test_a_level_already_reached_is_100():
    t = _spread()
    assert ch.read(t, [1, 1], 100.0, t["mark"], 0.1, YEARS)["stop"] == 100
    got = ch.read(t, [1, 1], 100.0, 9.0, t["mark"], YEARS)
    assert (got["target"], got["stop"]) == (100, 0)


def test_what_has_not_happened_is_never_100():
    assert ch._percent(0.9999) == 99 and ch._percent(1.0) == 100
    assert ch._percent(0.0) == 0 and ch._percent(None) is None


def test_a_debit_trade_expiring_worthless_has_hit_its_stop():
    t = _trade([_leg("C", 101.0, False, 0.4, years=1 / 365)], "debit", 1.0)
    got = ch.read(t, [1], 100.0, 0.2, 50.0, 1 / 365)
    assert got["stop"] > 50 and got["target"] == 0


def test_no_short_leg_and_an_index_have_no_assignment_chance():
    long_call = _trade([_leg("C", 100.0, False, 0.4)], "debit", 4.0)
    got = ch.read(long_call, [1], 100.0, 2.0, 8.0, YEARS)
    assert got["assign"] is None and got["target"] > 0
    for name in ("SPX", "$SPX"):
        assert ch.read(_spread(underlying=name), [1, 1], 100.0, 2.4, 0.6,
                       YEARS)["assign"] is None


@pytest.mark.parametrize("change", ["spot", "mark", "years", "legs"])
def test_no_usable_reading_is_none_never_zero(change):
    t, spot, years, qtys = _spread(), 100.0, YEARS, [1, 1]
    assert ch.read(t, qtys, spot, 2.4, 0.6, years) is not None      # the partner
    if change == "spot":
        spot = None
    elif change == "mark":
        t["mark"] = None
    elif change == "years":
        years = 0.0
    else:
        qtys = None
    assert ch.read(t, qtys, spot, 2.4, 0.6, years) is None


def test_marks_that_imply_no_volatility_are_none():
    t = _trade([{"right": "C", "strike": 80.0, "short": False, "mark": 19.0}], "debit", 10.0)
    assert ch.read(t, [1], 100.0, 5.0, 30.0, YEARS) is None


def test_a_leg_with_no_volatility_takes_its_neighbours():
    legs = [_leg("P", 95.0, True, 0.4), {"right": "P", "strike": 60.0, "short": False, "mark": None}]
    assert ch.leg_vols(legs, 100.0, YEARS) == pytest.approx([0.4, 0.4], abs=1e-3)


def test_the_largest_wins_and_a_tie_is_the_worse_news():
    assert ch.top({"assign": 41, "stop": 35, "target": 52}) == "target"
    assert ch.top({"assign": 50, "stop": 50, "target": 50}) == "stop"
    assert ch.top({"assign": None, "stop": 0, "target": 0}) == "stop"
    assert ch.top(None) is None and ch.cells(None) == {}


def test_the_reader_keeps_a_reading_until_it_is_old_or_a_level_moves(monkeypatch):
    clock, calls = [0.0], []
    monkeypatch.setattr(ch, "read", lambda *a: calls.append(a) or {"stop": 1})
    r = ch.Reader(clock=lambda: clock[0])
    now = dt.datetime(2026, 12, 1, 10, 0, tzinfo=mc.CT)

    def ask(stop=2.4):
        return r.get(_spread(), [1, 1], 100.0, stop, 0.6, now, ON)
    ask(), ask()
    assert len(calls) == 1
    ask(stop=2.2)
    assert len(calls) == 2
    clock[0] = 31.0
    ask(stop=2.2)
    assert len(calls) == 3
    assert r.get(_spread(), [1, 1], 100.0, 2.4, 0.6, now, {**ON, "enabled": False}) is None


class _Env:
    def __init__(self, ts):
        self.ts = ts
        self.payload = {"quotes": {"$SPX": {"last": 6900.0}, "BAD": {"last": 0}}}


class _Bus:
    def __init__(self, env):
        self.env = env

    def cache_get(self, key):
        assert key == ch.QUOTES_VIEW
        return self.env


def test_an_index_price_comes_from_the_macro_boards_quotes():
    now = dt.datetime(2026, 12, 1, 10, 0, tzinfo=mc.CT)
    limits = {"price_max_age_sec": 900}
    fresh = ch.index_prices(_Bus(_Env(now.isoformat())), now, limits)
    assert fresh == {"$SPX": 6900.0}
    assert ch.price_of("SPX", None, fresh) == 6900.0
    assert ch.price_of("NVDA", 180.0, fresh) == 180.0
    assert ch.price_of("NVDA", None, fresh) is None
    old = (now - dt.timedelta(hours=1)).isoformat()
    assert ch.index_prices(_Bus(_Env(old)), now, limits) == {}
    assert ch.index_prices(_Bus(None), now, limits) == {}
