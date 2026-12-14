"""The after-close hold: once a session has closed, the composite and the trend
stay at its last reading until the next trading day's pre-market start, 03:00
Central (``config/sentiment.toml [after_close] hold``).

Found 2026-11-30: forty-five minutes after the close the composite had moved
4.76 to 4.67 and the trend 65 to 59, the trend under a label that read "AT MON
CLOSE". On the 2026-11-27 half day both were recorded until 14:58, three hours
after the noon close.
"""
import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from shared.bus import Bus
from services.sentiment_svc import handlers, scheduler
from services.sentiment_svc.tests.test_handlers import (
    _fake_live, _patch_compute, _reset_trend)

_CT = ZoneInfo("America/Chicago")


def _ct(y, mo, d, h, mi):
    return dt.datetime(y, mo, d, h, mi, tzinfo=_CT)


# --- the clock gates (pure) --------------------------------------------------

def test_rth_ends_at_the_early_close_on_a_half_day():
    assert scheduler._is_rth(_ct(2026, 11, 27, 11, 59)) is True
    assert scheduler._is_rth(_ct(2026, 11, 27, 12, 0)) is False
    assert scheduler._is_rth(_ct(2026, 11, 27, 14, 58)) is False


def test_rth_on_a_regular_day_is_unchanged():
    assert scheduler._is_rth(_ct(2026, 11, 30, 8, 29)) is False
    assert scheduler._is_rth(_ct(2026, 11, 30, 8, 30)) is True
    assert scheduler._is_rth(_ct(2026, 11, 30, 14, 59)) is True
    assert scheduler._is_rth(_ct(2026, 11, 30, 15, 0)) is False


def test_rth_reads_a_naive_clock_as_central():
    assert scheduler._is_rth(dt.datetime(2026, 11, 30, 10, 0)) is True


def test_live_window_runs_from_the_premarket_start_to_the_close_of_a_trading_day():
    assert scheduler.live_window(_ct(2026, 11, 30, 3, 0)) is True      # premarket
    assert scheduler.live_window(_ct(2026, 11, 30, 14, 59)) is True
    assert scheduler.live_window(_ct(2026, 11, 30, 15, 0)) is False
    assert scheduler.live_window(_ct(2026, 11, 30, 23, 59)) is False
    assert scheduler.live_window(_ct(2026, 11, 28, 10, 0)) is False    # Saturday
    assert scheduler.live_window(_ct(2026, 11, 26, 10, 0)) is False    # Thanksgiving
    assert scheduler.live_window(_ct(2026, 11, 27, 12, 0)) is False    # half day


def test_live_window_is_shut_overnight_while_stock_quotes_are_frozen():
    # Schwab's lastPrice stays at the evening's last trade until about 02:30.
    assert scheduler.live_window(_ct(2026, 12, 14, 0, 0)) is False
    assert scheduler.live_window(_ct(2026, 12, 14, 2, 59)) is False


def test_live_window_start_is_the_configured_premarket_start(monkeypatch):
    import datetime as dt
    monkeypatch.setattr(scheduler.mc, "day_phase_bounds",
                        lambda: (dt.time(4, 0), dt.time(19, 0), dt.time(20, 0)))
    assert scheduler.live_window(_ct(2026, 12, 14, 3, 30)) is False
    assert scheduler.live_window(_ct(2026, 12, 14, 4, 0)) is True


def test_last_session_names_the_session_that_last_closed():
    assert scheduler.last_session(_ct(2026, 11, 30, 15, 0)) == "2026-11-30"
    assert scheduler.last_session(_ct(2026, 11, 30, 10, 0)) == "2026-11-27"
    assert scheduler.last_session(_ct(2026, 11, 29, 10, 0)) == "2026-11-27"
    assert scheduler.last_session(_ct(2026, 11, 27, 12, 30)) == "2026-11-27"
    assert scheduler.last_session(_ct(2026, 11, 27, 11, 0)) == "2026-11-25"


def test_refresh_interval_is_the_fast_one_only_in_session():
    assert scheduler.refresh_interval_sec(_ct(2026, 11, 30, 10, 0)) == 120
    assert scheduler.refresh_interval_sec(_ct(2026, 11, 30, 16, 0)) == 900


# --- the composite ------------------------------------------------------------

@pytest.fixture
def hold(monkeypatch):
    """Turn the hold on (the suite's conftest turns it off) and hand back a
    function that sets the clock's three answers."""
    monkeypatch.setattr(handlers.composite_config, "hold_after_close",
                        lambda: True)

    def _set(*, in_session, live_window, last_session="2026-11-30"):
        monkeypatch.setattr(handlers, "_is_rth_now", lambda *a: in_session)
        monkeypatch.setattr(handlers.scheduler, "live_window",
                            lambda now: live_window)
        monkeypatch.setattr(handlers.scheduler, "last_session",
                            lambda now: last_session)
    return _set


def _refresh_in_session(bus, monkeypatch, hold, total="4.76"):
    """One refresh inside the 2026-11-30 session. Returns the payload."""
    hold(in_session=True, live_window=True)
    monkeypatch.setattr(handlers, "_session_date_iso", lambda: "2026-11-30")
    _patch_compute(monkeypatch, live=_fake_live(total=total), snaps=[], spy=[])
    handlers.refresh(bus)
    payload = bus.cache_get(handlers.CACHE_COMPOSITE).payload
    # ``session`` is stamped from the wall clock's date; pin it for the test.
    payload["session"] = "2026-11-30"
    bus.cache_set(handlers.CACHE_COMPOSITE, payload)
    return payload


def test_an_in_session_reading_is_stamped_with_its_session(monkeypatch, hold):
    _reset_trend()
    bus = Bus(fake=True)
    hold(in_session=True, live_window=True)
    _patch_compute(monkeypatch, live=_fake_live(), snaps=[], spy=[])
    handlers.refresh(bus)
    payload = bus.cache_get(handlers.CACHE_COMPOSITE).payload
    assert payload["session"] == dt.datetime.now(_CT).date().isoformat()
    assert payload["held"] is False


def test_a_reading_outside_the_session_carries_no_session(monkeypatch, hold):
    _reset_trend()
    bus = Bus(fake=True)
    hold(in_session=False, live_window=True)          # premarket
    _patch_compute(monkeypatch, live=_fake_live(), snaps=[], spy=[])
    handlers.refresh(bus)
    assert bus.cache_get(handlers.CACHE_COMPOSITE).payload["session"] is None


def test_after_the_close_the_closing_reading_is_kept(monkeypatch, hold):
    _reset_trend()
    bus = Bus(fake=True)
    closing = _refresh_in_session(bus, monkeypatch, hold, total="4.76")

    hold(in_session=False, live_window=False)
    fetched = []
    monkeypatch.setattr(handlers.compute, "load_live",
                        lambda *a, **k: fetched.append(1) or _fake_live("4.67"))
    before = bus.cache_get(handlers.CACHE_COMPOSITE).version
    handlers.refresh(bus)

    env = bus.cache_get(handlers.CACHE_COMPOSITE)
    assert fetched == []                               # no after-hours scoring
    assert env.payload["live"]["composite"]["total_score"] == "4.76"
    assert env.payload["composite_at"] == closing["composite_at"]
    assert env.payload["derived"] == closing["derived"]
    assert env.payload["held"] is True
    assert env.version > before                        # a Refresh still repaints
    _reset_trend()


def test_the_partner_case_scores_live_before_the_close(monkeypatch, hold):
    """The test above would pass on a refresh that never scored at all."""
    _reset_trend()
    bus = Bus(fake=True)
    _refresh_in_session(bus, monkeypatch, hold, total="4.76")
    monkeypatch.setattr(handlers.compute, "load_live",
                        lambda *a, **k: _fake_live("4.67"))
    handlers.refresh(bus)
    payload = bus.cache_get(handlers.CACHE_COMPOSITE).payload
    assert payload["live"]["composite"]["total_score"] == "4.67"
    assert payload["held"] is False
    _reset_trend()


def test_the_hold_switched_off_scores_around_the_clock(monkeypatch, hold):
    _reset_trend()
    bus = Bus(fake=True)
    _refresh_in_session(bus, monkeypatch, hold, total="4.76")
    hold(in_session=False, live_window=False)
    monkeypatch.setattr(handlers.composite_config, "hold_after_close",
                        lambda: False)
    monkeypatch.setattr(handlers.compute, "load_live",
                        lambda *a, **k: _fake_live("4.67"))
    handlers.refresh(bus)
    payload = bus.cache_get(handlers.CACHE_COMPOSITE).payload
    assert payload["live"]["composite"]["total_score"] == "4.67"
    _reset_trend()


@pytest.mark.parametrize("stored_session", [None, "2026-11-27"])
def test_a_reading_that_is_not_the_closing_one_is_not_held(
        monkeypatch, hold, stored_session):
    """Scored off-hours, or in an older session (the service was down at the
    close): there is no closing reading to keep, so score live."""
    _reset_trend()
    bus = Bus(fake=True)
    payload = _refresh_in_session(bus, monkeypatch, hold, total="4.76")
    payload["session"] = stored_session
    bus.cache_set(handlers.CACHE_COMPOSITE, payload)

    hold(in_session=False, live_window=False)
    monkeypatch.setattr(handlers.compute, "load_live",
                        lambda *a, **k: _fake_live("4.67"))
    handlers.refresh(bus)
    out = bus.cache_get(handlers.CACHE_COMPOSITE).payload
    assert out["live"]["composite"]["total_score"] == "4.67"
    assert out["held"] is False
    _reset_trend()


def test_a_held_reading_keeps_feeding_the_bridge(monkeypatch, hold):
    """regime_filter calls the bridge stale at 36 hours; a weekend is longer."""
    _reset_trend()
    bus = Bus(fake=True)
    _refresh_in_session(bus, monkeypatch, hold)
    hold(in_session=False, live_window=False)
    seen = {}

    def _bridge(snaps, spy, live, sector, **kw):
        seen["live"] = live

    monkeypatch.setattr(handlers.compute, "build_and_write_bridge", _bridge)
    asked = []
    monkeypatch.setattr(handlers, "_live_closes",
                        lambda before=None: asked.append(before) or [])
    handlers.refresh(bus)
    assert seen["live"]["composite"]["total_score"] == "4.76"
    # ... measured against the sessions BEFORE the held one, on any later day.
    assert asked == ["2026-11-30"]
    _reset_trend()


# --- the trend ----------------------------------------------------------------

def _count_trend(monkeypatch, score):
    calls = []

    def _intraday(*a, **k):
        calls.append(1)
        return {"state": "bullish", "smoothed_score": score, "confidence": 0.9,
                "state_history": ["bullish"]}

    monkeypatch.setattr(handlers.compute, "compute_intraday_trend", _intraday)
    return calls


def test_the_trend_is_not_recomputed_after_the_close(monkeypatch, hold):
    _reset_trend()
    bus = Bus(fake=True)
    hold(in_session=True, live_window=True)
    _patch_compute(monkeypatch, live=_fake_live(), snaps=[], spy=[])
    calls = _count_trend(monkeypatch, 65.0)
    clock = [1000.0]
    monkeypatch.setattr(handlers.time, "monotonic", lambda: clock[0])
    handlers.refresh(bus)
    assert len(calls) == 1

    hold(in_session=False, live_window=True)           # the gate is the session
    clock[0] += 10_000                                 # long past the 15 minutes
    handlers.refresh(bus)
    assert len(calls) == 1
    assert handlers._TREND["smoothed"] == 65.0
    _reset_trend()


def test_the_trend_is_recomputed_in_session(monkeypatch, hold):
    _reset_trend()
    bus = Bus(fake=True)
    hold(in_session=True, live_window=True)
    _patch_compute(monkeypatch, live=_fake_live(), snaps=[], spy=[])
    calls = _count_trend(monkeypatch, 65.0)
    clock = [1000.0]
    monkeypatch.setattr(handlers.time, "monotonic", lambda: clock[0])
    handlers.refresh(bus)
    clock[0] += 10_000
    handlers.refresh(bus)
    assert len(calls) == 2
    _reset_trend()


def test_a_restart_after_the_close_takes_the_trend_back_from_the_view(
        monkeypatch, hold):
    _reset_trend()
    bus = Bus(fake=True)
    held_trend = {"state": "lack_of_bullishness", "smoothed_score": 65.0,
                  "confidence": 0.9, "state_history": ["lack_of_bullishness"]}
    bus.cache_set(handlers.CACHE_COMPOSITE, {
        "live": _fake_live(), "session": None,
        "derived": {"trend": held_trend, "trend_7d": {"score": 52.0},
                    "trend_30d_ago": {"score": 43.0}}})
    hold(in_session=False, live_window=True)
    _patch_compute(monkeypatch, live=_fake_live(), snaps=[], spy=[])
    calls = _count_trend(monkeypatch, 10.0)
    handlers.refresh(bus)
    assert calls == []
    assert handlers._TREND["trend"] == held_trend
    assert handlers._TREND["committed"] == "lack_of_bullishness"
    assert handlers._TREND["smoothed"] == 65.0
    assert handlers._TREND["trend_7d"] == {"score": 52.0}
    assert handlers._TREND["trend_30d"] == {"score": 43.0}
    _reset_trend()


def test_with_no_trend_anywhere_one_is_computed_off_hours(monkeypatch, hold):
    """An empty cache, or one holding the neutral placeholder (confidence 0)."""
    _reset_trend()
    bus = Bus(fake=True)
    bus.cache_set(handlers.CACHE_COMPOSITE, {
        "live": _fake_live(), "session": None,
        "derived": {"trend": {"state": "neutral", "confidence": 0.0}}})
    hold(in_session=False, live_window=True)
    _patch_compute(monkeypatch, live=_fake_live(), snaps=[], spy=[])
    calls = _count_trend(monkeypatch, 55.0)
    handlers.refresh(bus)
    handlers.refresh(bus)
    assert len(calls) == 1                             # once, then held
    _reset_trend()


# --- the popup's sector figure ------------------------------------------------

def test_the_sector_figure_comes_from_the_quotes_the_score_read():
    from services.sentiment_svc import compute
    live = {"_sector_runtime": {
        "sector_data": [
            {"kind": "sector", "etf": "XLK", "sp_weight": 30.0},
            {"kind": "sector", "etf": "XLF", "sp_weight": 10.0},
            {"kind": "industry", "etf": "SMH", "sp_weight": 0.0}],
        "quotes": {"XLK": {"change_pct": 1.0}, "XLF": {"change_pct": -1.0},
                   "SMH": {"change_pct": 9.0}}}}
    assert compute._live_sector_pct(live) == pytest.approx(0.5)


@pytest.mark.parametrize("live", [
    None, {}, {"_sector_runtime": None},
    {"_sector_runtime": {"sector_data": [], "quotes": {}}},
    {"_sector_runtime": {"sector_data": None, "quotes": {"XLK": {}}}},
])
def test_no_sector_quotes_is_no_figure(live):
    from services.sentiment_svc import compute
    assert compute._live_sector_pct(live) is None


# --- the Momentum word ----------------------------------------------------------

def test_the_momentum_word_is_published_from_the_three_session_change(monkeypatch):
    from services.sentiment_svc import compute
    live = {"composite": {"total_score": "4.66", "aggregate_confidence": 0.9}}
    out = compute.derive_composite_extras(
        live, [], [], live_closes=[1.0, 3.0, 3.51, 3.18, 5.5])
    assert out["velocity"]["values"]["roc_3d"] == pytest.approx(1.15)
    assert out["momentum"] == "Rising"
    monkeypatch.setattr(compute.composite_config, "momentum_bands",
                        lambda: (2.0, 3.0))
    out = compute.derive_composite_extras(
        live, [], [], live_closes=[1.0, 3.0, 3.51, 3.18, 5.5])
    assert out["momentum"] == "Flat"


def test_too_little_history_publishes_no_momentum_word():
    from services.sentiment_svc import compute
    live = {"composite": {"total_score": "4.66", "aggregate_confidence": 0.9}}
    out = compute.derive_composite_extras(live, [], [], live_closes=[5.5])
    assert out["momentum"] is None


def test_the_momentum_bands_come_from_config_and_refuse_a_bad_pair(monkeypatch):
    import composite_config as cc
    assert cc.momentum_bands() == (0.5, 1.5)
    for bad in ({"flat": 2.0, "fast": 1.0}, {"flat": 0, "fast": 1.0},
                {"flat": True, "fast": "x"}, "nonsense"):
        monkeypatch.setattr(cc, "load", lambda bad=bad: {"momentum": bad})
        assert cc.momentum_bands() == (0.5, 1.5), bad
    monkeypatch.setattr(cc, "load", lambda: {"momentum": {"flat": 1, "fast": 2.5}})
    assert cc.momentum_bands() == (1.0, 2.5)


def test_the_momentum_position_is_published_beside_the_word():
    """The Desk's Momentum gauge needle: worked out in the service, because
    the bands are this tier's config."""
    from services.sentiment_svc import compute
    live = {"composite": {"total_score": "4.66", "aggregate_confidence": 0.9}}
    out = compute.derive_composite_extras(
        live, [], [], live_closes=[1.0, 3.0, 3.51, 3.18, 5.5])
    # +1.15 against bands of 0.5 and 1.5: 65% of the way through Rising.
    assert out["momentum_pos"] == pytest.approx((3 + 0.65) / 5)
    cold = compute.derive_composite_extras(live, [], [], live_closes=[5.5])
    assert cold["momentum_pos"] is None
