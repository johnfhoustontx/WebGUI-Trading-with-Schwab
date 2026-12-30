"""The Symbol page tiles' price lines."""
import datetime as dt

import pytest

from services.market_svc import held_lines as hl
from shared import market_calendar as mc
from shared.bus import Bus

STEP = 900


def at(day, hhmm):
    return dt.datetime.fromisoformat(f"{day}T{hhmm}").replace(tzinfo=mc.CT)


def quote(last, change, traded, post=None):
    q = {"lastPrice": last, "netChange": change, "netPercentChange": 1.0,
         "tradeTime": traded.timestamp() * 1000}
    if post is not None:
        q["postMarketChange"] = post
    return {"assetMainType": "EQUITY", "quote": q}


def bar(when, close):
    return {"datetime": when.timestamp() * 1000, "close": close}


@pytest.mark.parametrize("now,phase,left,right", [
    (at("2026-12-30", "06:10"), "pre", ("2026-12-29", "08:30", "15:00"),
     ("2026-12-30", "06:00", "08:30")),
    (at("2026-12-30", "04:00"), "pre", ("2026-12-29", "08:30", "15:00"),
     ("2026-12-30", "03:00", "08:30")),
    (at("2026-12-30", "10:00"), "session", ("2026-12-29", "08:30", "15:00"),
     ("2026-12-30", "08:30", "15:00")),
    (at("2026-12-30", "15:30"), "post", ("2026-12-30", "08:30", "15:00"),
     ("2026-12-30", "15:00", "19:00")),
    (at("2026-12-30", "01:00"), "post", ("2026-12-29", "08:30", "15:00"),
     ("2026-12-29", "15:00", "19:00")),
    (at("2027-01-02", "12:00"), "post", ("2026-12-31", "08:30", "15:00"),
     ("2026-12-31", "15:00", "19:00")),          # a Saturday after a holiday
    (at("2026-12-24", "12:30"), "post", ("2026-12-24", "08:30", "12:00"),
     ("2026-12-24", "12:00", "19:00")),          # a half day
])
def test_which_two_stretches_a_tile_draws(now, phase, left, right):
    got = hl.layout(now)
    assert got["phase"] == phase
    for name, (day, a, b) in (("left", left), ("right", right)):
        assert got[name] == (at(day, a), at(day, b)), name


def _seeded(now, extra=()):
    lines = hl.Lines()
    lines.observe({"TSLA": quote(102.0, 2.0, now)}, ["TSLA"], now, STEP)
    lines.seed("TSLA", [bar(at("2026-12-29", "08:30"), 98.0),
                        bar(at("2026-12-29", "14:45"), 100.5), *extra], now, STEP)
    return lines


def test_a_line_is_the_last_session_and_then_this_morning():
    now = at("2026-12-30", "06:10")
    view = _seeded(now, [bar(at("2026-12-29", "16:00"), 101.0)]).view(now)
    assert view["phase"] == "pre" and view["ends"] == "8:30"
    line = view["lines"]["TSLA"]
    assert line["close"] == 100.0                 # last less its change, not a bar
    assert line["left"] == [98.0, 100.5]          # last evening's bar is not drawn
    assert line["right"] == [[0.0, 102.0]]


def test_last_evenings_price_is_not_this_mornings_market():
    now = at("2026-12-30", "06:10")
    lines = hl.Lines()
    lines.observe({"TSLA": quote(102.0, 2.0, at("2026-12-29", "17:00"))},
                  ["TSLA"], now, STEP)
    assert lines.view(now)["lines"]["TSLA"]["right"] == []


def test_after_the_close_the_close_is_the_regular_one():
    now = at("2026-12-30", "15:40")
    lines = hl.Lines()
    lines.observe({"TSLA": quote(103.0, 4.0, now, post=0.5)}, ["TSLA"], now, STEP)
    assert lines.view(now)["lines"]["TSLA"]["close"] == 102.5


def test_bars_are_owed_once_per_left_session_and_a_failure_waits():
    now = at("2026-12-30", "06:10")
    lines = hl.Lines()
    held = ["TSLA", "$SPX", "/ES"]
    lines.observe({}, held, now, STEP)
    assert lines.owed(now, 600) == ["TSLA"]       # no index and no future
    lines.seed("TSLA", None, now, STEP)
    assert lines.owed(now, 600) == []
    assert lines.owed(now + dt.timedelta(minutes=10), 600) == ["TSLA"]
    lines.seed("TSLA", [], now, STEP)
    assert lines.owed(at("2026-12-30", "10:00"), 600) == []     # the same left session
    assert lines.owed(at("2026-12-30", "15:10"), 600) == ["TSLA"]


def test_an_unreadable_matrix_forgets_nothing_and_a_dropped_symbol_goes():
    now = at("2026-12-30", "06:10")
    lines = _seeded(now)
    lines.observe({}, [], now, STEP)
    assert "TSLA" in lines.view(now)["lines"]
    lines.observe({}, ["NVDA"], now, STEP)
    assert lines.view(now)["lines"] == {}


def test_a_fetch_keeps_off_the_scans_minutes():
    assert [m for m in range(60) if not hl.quiet(at("2026-12-30", f"10:{m:02d}"))] == [
        0, 2, 3, 4, 5, 17, 18, 19, 20, 30, 32, 33, 34, 35, 47, 48, 49, 50]


def test_refresh_fetches_a_few_publishes_and_then_waits(monkeypatch):
    from services.market_svc import compute
    now, asked = at("2026-12-30", "06:10"), []
    monkeypatch.setattr(hl, "LINES", hl.Lines())
    monkeypatch.setattr(compute, "fetch_bars", lambda s, **k: asked.append((s, k)) or [
        bar(at("2026-12-29", "10:00"), 100.0)])
    held = [f"S{c}" for c in "ABCDEF"]
    hl.LINES.observe({}, held, now, STEP)
    bus, state = Bus(), {}
    hl.refresh(bus, state, now)
    assert len(asked) == 4 and asked[0][1]["extended"] is True
    assert len(bus.cache_get(hl.CACHE).payload["lines"]) == 4
    hl.refresh(bus, state, now)
    assert len(asked) == 6
    assert len(bus.cache_get(hl.CACHE).payload["lines"]) == 4    # not due again yet


def test_refresh_never_raises(monkeypatch):
    def boom(*_a):
        raise RuntimeError("x")
    monkeypatch.setattr(hl.LINES, "owed", boom)
    hl.refresh(Bus(), {}, at("2026-12-30", "06:10"))


def test_a_quote_that_fell_back_to_the_close_draws_nothing():
    now = at("2026-12-30", "06:37")
    lines = _seeded(now)
    fell = quote(100.0, 0.0, now, post=0.0)
    fell["quote"]["closePrice"] = 100.0
    lines.observe({"TSLA": fell}, ["TSLA"], now, STEP)
    line = lines.view(now)["lines"]["TSLA"]
    assert line["right"][-1][1] == 102.0 and line["close"] == 100.0
