"""The Globex window, session date and cadence for the /ES and /NQ gamma."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from shared import market_calendar as mc

CT = ZoneInfo("America/Chicago")


def ct(y, m, d, hh=0, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=CT)


@pytest.fixture(autouse=True)
def _clean():
    mc.reset_config_cache()
    yield
    mc.reset_config_cache()


def test_futures_window_sunday_open():
    assert not mc.in_futures_window(ct(2026, 12, 20, 16, 59))  # Sunday
    assert mc.in_futures_window(ct(2026, 12, 20, 17, 0))


def test_futures_window_daily_halt():
    assert not mc.in_futures_window(ct(2026, 12, 21, 16, 30))
    assert mc.in_futures_window(ct(2026, 12, 21, 17, 0))
    assert mc.in_futures_window(ct(2026, 12, 21, 3, 0))


def test_futures_window_friday_close_and_saturday():
    assert mc.in_futures_window(ct(2026, 12, 18, 15, 59))
    assert not mc.in_futures_window(ct(2026, 12, 18, 16, 0))
    assert not mc.in_futures_window(ct(2026, 12, 18, 18, 0))
    assert not mc.in_futures_window(ct(2026, 12, 19, 12, 0))


def test_futures_window_holiday():
    assert not mc.in_futures_window(ct(2026, 12, 25, 10, 0))


def test_futures_window_holiday_eve_evening_is_closed():
    assert not mc.in_futures_window(ct(2026, 12, 24, 18, 0))


def test_futures_window_reopens_the_sunday_after_a_holiday():
    assert mc.in_futures_window(ct(2026, 12, 27, 17, 0))


def test_futures_window_naive_time_is_central():
    assert mc.in_futures_window(datetime(2026, 12, 21, 17, 0))


def test_futures_window_bad_config_falls_back(monkeypatch):
    cfg = {"windows": {"futures_collection": {"open_day": "xyz", "open": "bad",
                                              "close_day": 7, "holidays": "no"}}}
    monkeypatch.setattr(mc, "load_config",
                        lambda: mc._merge(mc._DEFAULTS, cfg))
    assert mc.in_futures_window(ct(2026, 12, 20, 17, 0))
    assert not mc.in_futures_window(ct(2026, 12, 19, 12, 0))


def test_futures_session_date_after_17_is_next_trading_day():
    assert mc.futures_session_date(ct(2026, 12, 20, 18, 0)) == date(2026, 12, 21)
    assert mc.futures_session_date(ct(2026, 12, 18, 17, 30)) == date(2026, 12, 21)
    assert mc.futures_session_date(ct(2026, 12, 21, 9, 0)) == date(2026, 12, 21)


def test_futures_session_bounds_monday():
    a, b = mc.futures_session_bounds(date(2026, 12, 21))
    assert (a.weekday(), a.hour, b.hour) == (6, 17, 16)
    assert a.tzinfo is not None and b.tzinfo is not None
    assert b.date() == date(2026, 12, 21)


def test_futures_session_bounds_midweek():
    a, b = mc.futures_session_bounds(date(2026, 12, 22))
    assert a == ct(2026, 12, 21, 17, 0) and b == ct(2026, 12, 22, 16, 0)


def test_futures_interval():
    assert mc.futures_interval_min(ct(2026, 12, 21, 7, 0)) == 1
    assert mc.futures_interval_min(ct(2026, 12, 21, 15, 59)) == 1
    assert mc.futures_interval_min(ct(2026, 12, 21, 17, 0)) == 5
    assert mc.futures_interval_min(ct(2026, 12, 22, 6, 59)) == 5


def test_futures_sunday_before_a_monday_holiday():
    # 2027-01-18 is Martin Luther King Day.
    assert not mc.in_futures_window(ct(2027, 1, 17, 18, 0))
    assert mc.in_futures_window(ct(2027, 1, 18, 18, 0))
    assert mc.futures_session_date(ct(2027, 1, 17, 18, 0)) == date(2027, 1, 19)


def test_futures_window_across_the_spring_dst_change():
    from datetime import timezone
    # 2027-03-14: Central time moves to daylight time at 02:00.
    assert mc.in_futures_window(ct(2027, 3, 14, 17, 0))
    assert not mc.in_futures_window(datetime(2027, 3, 14, 21, 59, tzinfo=timezone.utc))
    assert mc.in_futures_window(datetime(2027, 3, 14, 22, 0, tzinfo=timezone.utc))
    a, b = mc.futures_session_bounds(date(2027, 3, 15))
    assert a.utcoffset().total_seconds() == -5 * 3600
    assert (a.date(), a.hour, b.hour) == (date(2027, 3, 14), 17, 16)


def test_a_bad_night_end_warning_names_feeds_toml(monkeypatch, caplog):
    from shared import feeds_config
    monkeypatch.setattr(feeds_config, "load", lambda: {
        **feeds_config.DEFAULTS,
        "futures": {**feeds_config.DEFAULTS["futures"], "night_end": "xx"}})
    with caplog.at_level("WARNING"):
        assert mc.futures_interval_min(ct(2026, 12, 21, 8, 0)) == 1
    assert "feeds.toml" in caplog.text and "sessions.toml" not in caplog.text
