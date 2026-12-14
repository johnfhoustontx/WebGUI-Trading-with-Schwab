"""tools/overnight_study.py - what the night has said about the day."""
import datetime as dt

import pytest

from shared import market_calendar as mc
from tools import overnight_study as st

CT = mc.CT


def _bar(at, close, high=None, low=None):
    return {"datetime": int(at.timestamp() * 1000), "open": close, "close": close,
            "high": high or close, "low": low or close}


def _day(session, night_width, day_width):
    """The bars from the previous close through this session's, 5 minutes apart in
    the session and hourly in the night."""
    prev = mc.prev_trading_day(session)
    out = [_bar(mc.session_close_on(prev) - dt.timedelta(minutes=5), 7000.0)]
    t = dt.datetime.combine(session - dt.timedelta(days=1), dt.time(17, 0), CT)
    while t < mc.regular_open_on(session):
        out.append(_bar(t, 7000.0, 7000 + night_width / 2, 7000 - night_width / 2))
        t += dt.timedelta(minutes=5)
    t = mc.regular_open_on(session)
    while t < mc.session_close_on(session):
        out.append(_bar(t, 7000.0, 7000 + day_width / 2, 7000 - day_width / 2))
        t += dt.timedelta(minutes=5)
    return out


def _bars(n, last=dt.date(2026, 11, 13)):
    """``n`` sessions whose day is exactly as wide as its night."""
    out, s = [], last
    for i in range(n):
        out += _day(s, 10 + (i * 7) % 60, 10 + (i * 7) % 60)
        s = mc.prev_trading_day(s)
    return sorted({b["datetime"]: b for b in out}.values(), key=lambda b: b["datetime"])


def test_a_night_is_paired_with_the_day_after_it():
    rows = st.pair(_bars(30), dt.time(3, 0))
    assert len(rows) == 30
    assert rows == sorted(rows, key=lambda r: r["session"])
    assert all(r["night_range"] == pytest.approx(r["day_range"], rel=1e-6) for r in rows)
    assert st.corr([r["night_range"] for r in rows],
                   [r["day_range"] for r in rows]) == pytest.approx(1.0)


def test_a_roll_night_keeps_its_range_and_has_no_move():
    rows = st.pair(_bars(5, last=dt.date(2026, 9, 16)), dt.time(3, 0))
    assert len(rows) == 5
    assert [r["session"] for r in rows if r["move"] is None] == [dt.date(2026, 9, 14)]


def test_a_session_with_holes_is_left_out():
    bars = [b for b in _bars(3)
            if not (dt.datetime.fromtimestamp(b["datetime"] / 1000, CT).date()
                    == dt.date(2026, 11, 12)
                    and dt.datetime.fromtimestamp(b["datetime"] / 1000, CT).hour in (10, 11))]
    assert dt.date(2026, 11, 12) not in [r["session"] for r in st.pair(bars, dt.time(3, 0))]


def test_the_table_ranks_each_night_against_the_ones_before_it():
    rows = st.pair(_bars(60), dt.time(3, 0))
    table = st.by_word(rows)
    assert sum(r["nights"] for r in table.values()) == len(rows) - 20   # no past yet
    assert table["Wide"]["median_day_range"] > table["Quiet"]["median_day_range"]
    assert table["Wide"]["wider_than_usual"] > 0.9 > 0.1 > table["Quiet"]["wider_than_usual"]


def test_same_way_counts_only_nights_that_moved():
    rows = [{"move": 0.5, "day_change": 1.0}, {"move": -0.5, "day_change": 1.0},
            {"move": 0.1, "day_change": 1.0}, {"move": None, "day_change": 1.0}]
    assert st.same_way(rows, 0.25) == (1, 2)
