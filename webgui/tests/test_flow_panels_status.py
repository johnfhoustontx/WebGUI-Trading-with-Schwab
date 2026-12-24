"""Tests for the flow panels' status pill.

It comes from one defect — the panel HEADER was derived from the clock while the
BODY is the last collected session. They agree during
market hours and diverge the moment the page outlives its session, which is
exactly when a reader most needs to be told.
"""
import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from pages.options import flow_panels as F
from pages.options import flow_parts as P

CT = ZoneInfo("America/Chicago")


def _ts(y, m, d, hh, mm):
    return int(dt.datetime(y, m, d, hh, mm, tzinfo=CT).timestamp())


# --------------------------------------------------------------- status pill
def test_a_fresh_sample_reads_live():
    now = _ts(2026, 8, 14, 10, 0)
    s = F.session_pill([now - 60], now=now)
    assert s["live"] is True and s["text"] == "Live"


def test_friday_data_on_saturday_names_the_session():
    """The reported bug: 'LIVE' at 9pm Saturday over Friday's series."""
    s = F.session_pill([_ts(2026, 8, 14, 15, 0)], now=_ts(2026, 8, 15, 20, 54))
    assert s["live"] is False
    assert s["text"] == "Last session: Fri Aug 14"
    assert s["short"] == "Fri Aug 14"


def test_after_the_close_on_the_same_day_says_closed_not_live():
    """Collection stops at 15:20 CT; the page keeps showing the session. Between
    the close and midnight it is neither streaming nor a previous session."""
    s = F.session_pill([_ts(2026, 8, 14, 15, 0)], now=_ts(2026, 8, 14, 19, 0))
    assert s["live"] is False and s["text"] == "Closed 15:00"


def test_a_fresh_sample_after_a_half_day_close_is_not_live():
    """Collection runs all afternoon on a half day, by design, so the sample is
    seconds old over a flat line."""
    now = _ts(2026, 12, 24, 12, 54)
    s = F.session_pill([now - 20], now=now)
    assert s == {"text": "Closed 12:00", "short": "Closed 12:00", "live": False}


def test_a_collector_that_stopped_mid_session_is_not_called_closed():
    s = F.session_pill([_ts(2026, 8, 14, 10, 0)], now=_ts(2026, 8, 14, 11, 0))
    assert s["live"] is False and s["text"] == "No reading since 10:00 CT"


def test_the_boundary_is_the_documented_age():
    now = _ts(2026, 8, 14, 10, 0)
    assert F.session_pill([now - F.LIVE_MAX_AGE_SEC], now=now)["live"] is True
    assert F.session_pill([now - F.LIVE_MAX_AGE_SEC - 1], now=now)["live"] is False


def test_the_pill_reads_the_NEWEST_sample_not_the_first():
    now = _ts(2026, 8, 14, 10, 0)
    s = F.session_pill([now - 86_400, now - 30], now=now)
    assert s["live"] is True


@pytest.mark.parametrize("times", [None, [], ["x"], [None]])
def test_no_usable_timestamps_is_not_live(times):
    s = F.session_pill(times, now=_ts(2026, 8, 14, 10, 0))
    assert s["live"] is False and s["text"] == "No data"


def test_a_stale_pill_drops_the_green_and_the_pulse():
    """The dot is an assertion of its own — a pulsing green light says 'arriving
    now' whatever the words beside it say."""
    now = _ts(2026, 8, 14, 10, 0)
    live = P.status(F.session_pill([now], now=now))
    stale = P.status(F.session_pill([now - 3600], now=now))
    assert "fx-pulse" in live and "fx-pulse" not in stale
    assert F.C["live"] in live and F.C["live"] not in stale
