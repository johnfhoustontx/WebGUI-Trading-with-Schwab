import datetime as dt
from datetime import date, timedelta
from zoneinfo import ZoneInfo

import pytest

import repo_paths
from shared import market_calendar as mc


def _t(h, m):
    return dt.time(h, m)

CT = ZoneInfo("America/Chicago")
ET = ZoneInfo("America/New_York")


def _ct(y, m, d, hh, mm):
    return dt.datetime(y, m, d, hh, mm, tzinfo=CT)


def _et(y, m, d, hh, mm):
    return dt.datetime(y, m, d, hh, mm, tzinfo=ET)


@pytest.fixture(autouse=True)
def _clean_config_cache():
    """Every test starts from the real sessions.toml, not a neighbour's stub."""
    mc.reset_config_cache()
    yield
    mc.reset_config_cache()


def test_sessions_toml_path_declared():
    assert repo_paths.SESSIONS_TOML.name == "sessions.toml"
    assert repo_paths.SESSIONS_TOML.parent.name == "config"


def test_no_bounded_holidays_alias():
    """The 2026-27 ``HOLIDAYS`` union is gone on purpose. While it existed the
    module answered two different ways from 2028 on -- ``is_holiday()`` was
    year-general, the set was not -- so a consumer's answer depended on which it
    happened to touch. Every consumer now calls the predicates."""
    assert not hasattr(mc, "HOLIDAYS")


def test_is_holiday():
    assert mc.is_holiday(date(2026, 12, 25)) is True
    assert mc.is_holiday(date(2026, 12, 24)) is False


def test_is_trading_day_excludes_weekends_and_holidays():
    assert mc.is_trading_day(date(2026, 7, 6)) is True    # Monday
    assert mc.is_trading_day(date(2026, 7, 4)) is False   # Saturday
    assert mc.is_trading_day(date(2026, 7, 5)) is False   # Sunday
    assert mc.is_trading_day(date(2026, 7, 3)) is False   # holiday (observed)


def test_prev_trading_day_skips_weekend_and_holiday():
    # Monday 2026-07-06 -> Thursday 2026-07-02 (Fri 7/3 is the observed holiday)
    assert mc.prev_trading_day(date(2026, 7, 6)) == date(2026, 7, 2)


def test_next_trading_day_skips_weekend_and_holiday():
    assert mc.next_trading_day(date(2026, 7, 2)) == date(2026, 7, 6)


def test_prev_trading_day_is_strictly_before():
    d = date(2026, 7, 7)                       # a plain Tuesday
    assert mc.prev_trading_day(d) < d


def test_next_trading_day_is_strictly_after():
    d = date(2026, 7, 7)
    assert mc.next_trading_day(d) > d


def test_derivation_matches_the_dates_every_live_site_uses():
    """The 8 duplicated holiday sets across the services, webgui and scanner all
    contain EXACTLY these 20 dates (verified by the Task A1 gate). The algorithmic
    derivation must reproduce them exactly -- this is what keeps the Phase A/B
    migration behavior-preserving. If this fails, the derivation is wrong, not
    this list."""
    expected = {
        date(2026, 1, 1), date(2026, 1, 19), date(2026, 2, 16), date(2026, 4, 3),
        date(2026, 5, 25), date(2026, 6, 19), date(2026, 7, 3), date(2026, 9, 7),
        date(2026, 11, 26), date(2026, 12, 25),
        date(2027, 1, 1), date(2027, 1, 18), date(2027, 2, 15), date(2027, 3, 26),
        date(2027, 5, 31), date(2027, 6, 18), date(2027, 7, 5), date(2027, 9, 6),
        date(2027, 11, 25), date(2027, 12, 24),
    }
    assert mc.nyse_holidays(2026) | mc.nyse_holidays(2027) == expected


def test_no_holiday_falls_on_a_weekend():
    """Catches a broken _observed shift -- the NYSE is already closed on
    weekends, so an observed holiday must always land on a weekday."""
    for year in range(2022, 2041):
        for d in mc.nyse_holidays(year):
            assert d.weekday() < 5, f"{d} ({year} set) falls on a weekend"


def test_derivation_works_for_a_year_outside_2026_2027():
    """Proves the yearly maintenance edit is genuinely gone."""
    h2028 = mc.nyse_holidays(2028)
    assert 9 <= len(h2028) <= 10
    assert date(2028, 6, 19) in h2028      # Juneteenth (Monday)
    assert date(2028, 7, 4) in h2028       # Independence Day (Tuesday)
    assert date(2028, 12, 25) in h2028     # Christmas (Monday)
    assert date(2028, 4, 14) in h2028      # Good Friday
    assert date(2028, 11, 23) in h2028     # Thanksgiving


def test_a_saturday_new_year_is_not_observed():
    """NYSE's published calendar for 1 Jan 2028, a Saturday: "no New Year's Day
    holiday is observed". Friday 2027-12-31 is a full session. (31 Dec 2021 was
    one too, for the same reason.)"""
    assert date(2028, 1, 1).weekday() == 5              # Saturday -- the trigger
    for d in (date(2027, 12, 31), date(2021, 12, 31)):
        assert mc.is_holiday(d) is False
        assert mc.is_trading_day(d) is True
    assert mc.prev_trading_day(date(2028, 1, 3)) == date(2027, 12, 31)
    assert len(mc.nyse_holidays(2028)) == 9


def test_a_sunday_new_year_is_observed_on_monday():
    assert date(2023, 1, 1).weekday() == 6
    assert mc.is_trading_day(date(2023, 1, 2)) is False


def test_2027_has_exactly_the_published_closures_and_one_half_day():
    """The whole year walked day by day, through the predicates callers use."""
    days = [date(2027, 1, 1) + timedelta(days=i) for i in range(365)]
    closed = {d for d in days if d.weekday() < 5 and not mc.is_trading_day(d)}
    assert closed == {
        date(2027, 1, 1), date(2027, 1, 18), date(2027, 2, 15), date(2027, 3, 26),
        date(2027, 5, 31), date(2027, 6, 18), date(2027, 7, 5), date(2027, 9, 6),
        date(2027, 11, 25), date(2027, 12, 24),
    }
    assert {d for d in days if mc.early_close_on(d)} == {date(2027, 11, 26)}


def test_every_holiday_is_in_its_own_year():
    """``is_holiday`` looks up only the date's own year."""
    for year in range(2022, 2041):
        assert {d.year for d in mc.nyse_holidays(year)} == {year}


def test_juneteenth_absent_before_2022():
    """The derivation encodes today's rules; Juneteenth is the one historical
    change it models. Everything else pre-2022 is out of the documented
    validity range."""
    assert date(2021, 6, 18) not in mc.nyse_holidays(2021)
    assert date(2022, 6, 20) in mc.nyse_holidays(2022)


@pytest.mark.parametrize("year, month, expected", [
    (2026, 9, date(2026, 9, 18)),     # month opens on a Tuesday
    (2026, 5, date(2026, 5, 15)),     # month opens on a Friday: 1, 8, 15
    (2026, 8, date(2026, 8, 21)),     # month opens on a Saturday: 7, 14, 21
    (2027, 3, date(2027, 3, 19)),
])
def test_third_friday(year, month, expected):
    assert mc.third_friday(year, month) == expected
    assert expected.weekday() == 4


def test_third_friday_is_a_weekday_rule_not_a_session_rule():
    """It answers "which Friday", nothing more. June 2026's third Friday is
    Juneteenth, a closure, and this still returns it; a caller that needs a
    session asks ``is_trading_day`` / ``prev_trading_day``."""
    assert mc.third_friday(2026, 6) == date(2026, 6, 19)
    assert mc.is_holiday(date(2026, 6, 19)) is True


# -- activation gate --------------------------------------------------------
def test_extended_hours_inactive_before_activation():
    assert mc.extended_hours_active(dt.date(2026, 8, 14)) is False   # Friday
    assert mc.extended_hours_active(dt.date(2026, 8, 16)) is False   # Sunday


def test_extended_hours_active_on_and_after_activation():
    assert mc.extended_hours_active(dt.date(2026, 8, 17)) is True    # Monday
    assert mc.extended_hours_active(dt.date(2026, 9, 1)) is True


# -- sessions BEFORE activation: ETH windows must read CLOSED ---------------
def test_gth_is_closed_before_activation():
    assert mc.session_at(_ct(2026, 8, 14, 7, 0)) is mc.Session.CLOSED


def test_curb_is_closed_before_activation():
    assert mc.session_at(_ct(2026, 8, 14, 15, 5)) is mc.Session.CLOSED


def test_regular_session_unaffected_by_activation():
    assert mc.session_at(_ct(2026, 8, 14, 10, 0)) is mc.Session.REGULAR


# -- sessions ON/AFTER activation -------------------------------------------
def test_gth_session_after_activation():
    assert mc.session_at(_ct(2026, 8, 17, 7, 0)) is mc.Session.GTH


def test_curb_session_after_activation():
    assert mc.session_at(_ct(2026, 8, 17, 15, 5)) is mc.Session.CURB


# -- boundaries -------------------------------------------------------------
def test_session_boundaries_after_activation():
    d = (2026, 8, 17)
    assert mc.session_at(_ct(*d, 6, 29)) is mc.Session.CLOSED
    assert mc.session_at(_ct(*d, 6, 30)) is mc.Session.GTH
    assert mc.session_at(_ct(*d, 8, 25)) is mc.Session.GTH
    assert mc.session_at(_ct(*d, 8, 26)) is mc.Session.CLOSED   # 5-min gap
    assert mc.session_at(_ct(*d, 8, 30)) is mc.Session.REGULAR
    assert mc.session_at(_ct(*d, 15, 0)) is mc.Session.REGULAR  # regular wins overlap
    assert mc.session_at(_ct(*d, 15, 1)) is mc.Session.CURB
    assert mc.session_at(_ct(*d, 15, 15)) is mc.Session.CURB
    assert mc.session_at(_ct(*d, 15, 16)) is mc.Session.CLOSED


def test_non_trading_day_is_always_closed():
    assert mc.session_at(_ct(2026, 8, 22, 10, 0)) is mc.Session.CLOSED  # Saturday
    assert mc.session_at(_ct(2026, 9, 7, 10, 0)) is mc.Session.CLOSED   # Labor Day


def test_is_regular_hours_matches_session_at():
    assert mc.is_regular_hours(_ct(2026, 8, 17, 10, 0)) is True
    assert mc.is_regular_hours(_ct(2026, 8, 17, 7, 0)) is False


def test_mins_to_close_counts_down_to_the_regular_close():
    # The regular session ends 15:00 CT == 16:00 ET, the cash close.
    assert mc.mins_to_close(_ct(2026, 8, 17, 14, 0)) == 60.0
    assert mc.mins_to_close(_ct(2026, 8, 17, 8, 30)) == 390.0
    # 15:00 is INSIDE the regular session (it owns the minute it shares with
    # the curb open), so the last reading is 0.0 -- not None, and never negative.
    assert mc.mins_to_close(_ct(2026, 8, 17, 15, 0)) == 0.0


def test_mins_to_close_is_none_outside_the_regular_session():
    # None, NOT 0.0 or a negative: it gates the afternoon/late dealer setups,
    # and 0.0 would read as "the close is upon us" all weekend long.
    assert mc.mins_to_close(_ct(2026, 8, 17, 7, 0)) is None    # GTH
    assert mc.mins_to_close(_ct(2026, 8, 17, 15, 5)) is None   # curb
    assert mc.mins_to_close(_ct(2026, 8, 22, 12, 0)) is None   # Saturday
    assert mc.mins_to_close(_ct(2026, 9, 7, 12, 0)) is None    # Labor Day


def test_mins_to_close_converts_a_non_ct_datetime():
    # 18:00 UTC on a summer weekday == 13:00 CT -> two hours left.
    utc = dt.datetime(2026, 8, 17, 18, 0, tzinfo=dt.timezone.utc)
    assert mc.mins_to_close(utc) == 120.0


def test_next_regular_open_is_today_when_the_open_is_still_ahead():
    # 2026-08-17 is a Monday. Before 08:30 CT the next open is today's.
    assert mc.next_regular_open(_ct(2026, 8, 17, 6, 45)) == _ct(2026, 8, 17, 8, 30)


def test_next_regular_open_rolls_to_tomorrow_once_the_open_has_passed():
    # Strictly after: mid-session and post-close both answer the NEXT day, so a
    # countdown can never stall on the instant it just passed.
    assert mc.next_regular_open(_ct(2026, 8, 17, 8, 30)) == _ct(2026, 8, 18, 8, 30)
    assert mc.next_regular_open(_ct(2026, 8, 17, 12, 0)) == _ct(2026, 8, 18, 8, 30)
    assert mc.next_regular_open(_ct(2026, 8, 17, 16, 0)) == _ct(2026, 8, 18, 8, 30)


def test_next_regular_open_skips_the_weekend():
    # Friday evening and Saturday both answer Monday -- the roll goes through
    # next_trading_day, so it is the calendar's answer, not a +1 day.
    assert mc.next_regular_open(_ct(2026, 8, 21, 17, 0)) == _ct(2026, 8, 24, 8, 30)
    assert mc.next_regular_open(_ct(2026, 8, 22, 12, 0)) == _ct(2026, 8, 24, 8, 30)


def test_next_regular_open_skips_a_holiday():
    # Labor Day 2026 is Monday 7 Sep, so Sunday answers Tuesday the 8th -- and
    # the holiday itself answers the same, rather than its own dead open.
    assert mc.is_trading_day(date(2026, 9, 7)) is False
    assert mc.next_regular_open(_ct(2026, 9, 6, 12, 0)) == _ct(2026, 9, 8, 8, 30)
    assert mc.next_regular_open(_ct(2026, 9, 7, 6, 0)) == _ct(2026, 9, 8, 8, 30)


def test_next_regular_open_converts_a_non_ct_datetime():
    # 11:00 UTC on a summer weekday == 06:00 CT -> today's open is still ahead.
    utc = dt.datetime(2026, 8, 17, 11, 0, tzinfo=dt.timezone.utc)
    assert mc.next_regular_open(utc) == _ct(2026, 8, 17, 8, 30)


def test_next_regular_open_reads_the_configured_regular_start(monkeypatch):
    """It adds no time literal of its own -- move sessions.regular.start and the
    answer moves with it, exactly as ``session_at`` does."""
    monkeypatch.setattr(mc, "_session_bounds",
                        lambda name: (dt.time(9, 5), dt.time(15, 0)))
    assert mc.next_regular_open(_ct(2026, 8, 17, 6, 0)) == _ct(2026, 8, 17, 9, 5)


def test_regular_close_on_is_the_15_00_ct_close_of_that_date():
    # 15:00 CT == 16:00 ET in both halves of the year: the zones shift together.
    assert mc.regular_close_on(date(2026, 9, 10)) == _ct(2026, 9, 10, 15, 0)
    assert mc.regular_close_on(date(2026, 1, 15)) == _ct(2026, 1, 15, 15, 0)


def test_regular_close_on_is_the_instant_mins_to_close_counts_down_to():
    close = mc.regular_close_on(date(2026, 8, 17))
    assert mc.mins_to_close(close) == 0.0
    assert mc.mins_to_close(close - dt.timedelta(minutes=30)) == 30.0


def test_regular_close_on_reads_the_configured_regular_end(monkeypatch):
    """No time literal of its own, like ``next_regular_open``."""
    monkeypatch.setattr(mc, "_session_bounds",
                        lambda name: (dt.time(8, 30), dt.time(12, 0)))
    assert mc.regular_close_on(date(2026, 11, 27)) == _ct(2026, 11, 27, 12, 0)


def test_regular_open_on_is_the_08_30_ct_open_of_that_date():
    # 08:30 CT == 09:30 ET in both halves of the year: the zones shift together.
    assert mc.regular_open_on(date(2026, 9, 10)) == _ct(2026, 9, 10, 8, 30)
    assert mc.regular_open_on(date(2026, 1, 15)) == _ct(2026, 1, 15, 8, 30)
    assert mc.regular_open_on(date(2026, 9, 10)) == _et(2026, 9, 10, 9, 30)
    assert mc.regular_open_on(date(2026, 1, 15)) == _et(2026, 1, 15, 9, 30)


def test_regular_open_on_is_the_instant_the_regular_session_opens():
    opened = mc.regular_open_on(date(2026, 8, 17))
    assert mc.regular_session_has_opened(opened) is True
    assert mc.regular_session_has_opened(opened - dt.timedelta(minutes=1)) is False
    # ... and the same instant next_regular_open counts down to.
    assert mc.next_regular_open(opened - dt.timedelta(hours=2)) == opened


def test_regular_open_on_reads_the_configured_regular_start(monkeypatch):
    """No time literal of its own, like ``regular_close_on``."""
    monkeypatch.setattr(mc, "_session_bounds",
                        lambda name: (dt.time(9, 5), dt.time(15, 0)))
    assert mc.regular_open_on(date(2026, 11, 27)) == _ct(2026, 11, 27, 9, 5)


def test_regular_open_on_does_not_ask_whether_the_date_trades():
    # Like regular_close_on: a Saturday still answers the clock mark.
    assert mc.is_trading_day(date(2026, 10, 3)) is False
    assert mc.regular_open_on(date(2026, 10, 3)) == _ct(2026, 10, 3, 8, 30)


def test_is_extended_hours_only_after_activation():
    assert mc.is_extended_hours(_ct(2026, 8, 17, 7, 0)) is True
    assert mc.is_extended_hours(_ct(2026, 8, 14, 7, 0)) is False
    assert mc.is_extended_hours(_ct(2026, 8, 17, 10, 0)) is False


def test_naive_datetime_is_treated_as_ct():
    naive = dt.datetime(2026, 8, 17, 10, 0)
    assert mc.session_at(naive) is mc.Session.REGULAR


def test_aware_non_ct_datetime_is_converted():
    """17:00 UTC on a summer weekday == 12:00 CT -> regular hours."""
    utc_noon_ct = dt.datetime(2026, 8, 17, 17, 0, tzinfo=dt.timezone.utc)
    assert mc.session_at(utc_noon_ct) is mc.Session.REGULAR


# -- config loading ---------------------------------------------------------
def test_load_config_reads_the_real_sessions_toml():
    cfg = mc.load_config()
    assert cfg["activation"]["extended_hours_from"] == "2026-08-17"
    assert cfg["sessions"]["gth"]["start"] == "06:30"
    assert cfg["windows"]["collection"]["eth_start"] == "06:30"


def test_alerts_fire_in_extended_hours_defaults_off():
    assert mc.alerts_fire_in_extended_hours() is False


def test_missing_sessions_toml_falls_back_to_defaults(monkeypatch, tmp_path):
    monkeypatch.setattr(mc, "_TOML_PATH", tmp_path / "nope.toml")
    mc.reset_config_cache()
    assert mc.load_config() == mc._DEFAULTS
    assert mc.activation_date() == dt.date(2026, 8, 17)
    assert mc.session_at(_ct(2026, 8, 17, 7, 0)) is mc.Session.GTH


def test_corrupt_sessions_toml_falls_back_to_defaults(monkeypatch, tmp_path):
    bad = tmp_path / "sessions.toml"
    bad.write_text("this is not [ valid toml", encoding="utf-8")
    monkeypatch.setattr(mc, "_TOML_PATH", bad)
    mc.reset_config_cache()
    assert mc.load_config() == mc._DEFAULTS
    assert mc.session_at(_ct(2026, 8, 17, 10, 0)) is mc.Session.REGULAR


def test_malformed_time_value_falls_back_to_the_default_time(monkeypatch, tmp_path):
    bad = tmp_path / "sessions.toml"
    bad.write_text('[sessions.gth]\nstart = "half past six"\n', encoding="utf-8")
    monkeypatch.setattr(mc, "_TOML_PATH", bad)
    mc.reset_config_cache()
    # The bad start silently reverts to 06:30 rather than raising.
    assert mc.session_at(_ct(2026, 8, 17, 6, 30)) is mc.Session.GTH


def test_malformed_activation_date_falls_back(monkeypatch, tmp_path):
    bad = tmp_path / "sessions.toml"
    bad.write_text('[activation]\nextended_hours_from = "soon"\n', encoding="utf-8")
    monkeypatch.setattr(mc, "_TOML_PATH", bad)
    mc.reset_config_cache()
    assert mc.activation_date() == dt.date(2026, 8, 17)


def _write_cfg(monkeypatch, tmp_path, body):
    bad = tmp_path / "sessions.toml"
    bad.write_text(body, encoding="utf-8")
    monkeypatch.setattr(mc, "_TOML_PATH", bad)
    mc.reset_config_cache()


@pytest.mark.parametrize("body", [
    'sessions = "oops"',
    'windows = "oops"',
    '[windows]\nscan = "oops"',          # nested: bad value one level down
    '[sessions]\ngth = "oops"',          # nested
    'activation = "soon"',
    'alerts = "yes"',
])
def test_malformed_shape_degrades_to_defaults(monkeypatch, tmp_path, body):
    """A SCALAR where a table belongs is a different failure class from a bad
    value: _merge would store it verbatim and it would then blow up on a
    scheduler tick, not at load time. Every accessor must survive it."""
    _write_cfg(monkeypatch, tmp_path, body)
    now = _ct(2026, 8, 17, 10, 0)
    assert mc.load_config() == mc._DEFAULTS
    assert mc.session_at(now) is mc.Session.REGULAR
    assert mc.in_window("scan", now) is True
    assert mc.in_collection_window(now) is True
    assert mc.session_flip_time() == dt.time(8, 0)
    assert mc.window_bounds("scan") == (dt.time(8, 0), dt.time(15, 15))
    assert mc.activation_date() == dt.date(2026, 8, 17)
    assert mc.alerts_fire_in_extended_hours() is False


def test_malformed_shape_does_not_disturb_a_sibling_key(monkeypatch, tmp_path):
    """Rejecting one bad table must not discard the valid keys beside it."""
    _write_cfg(monkeypatch, tmp_path,
               '[windows]\nscan = "oops"\n\n[windows.collection]\nstop = "15:30"\n')
    assert mc.window_bounds("scan") == (dt.time(8, 0), dt.time(15, 15))   # default
    assert mc.window_bounds("collection")[1] == dt.time(15, 30)           # honoured


def test_load_config_result_is_the_cached_object(monkeypatch, tmp_path):
    """Documents why load_config's result must be treated as read-only: it is
    the cached dict itself, so a mutating caller would poison every other."""
    assert mc.load_config() is mc.load_config()


# -- named operating windows ------------------------------------------------
def test_in_window_scan():
    assert mc.in_window("scan", _ct(2026, 8, 17, 8, 0)) is True
    assert mc.in_window("scan", _ct(2026, 8, 17, 7, 59)) is False
    assert mc.in_window("scan", _ct(2026, 8, 17, 15, 15)) is True
    assert mc.in_window("scan", _ct(2026, 8, 17, 15, 16)) is False


def test_in_window_false_on_non_trading_day():
    assert mc.in_window("scan", _ct(2026, 8, 22, 10, 0)) is False   # Saturday


def test_window_bounds_reads_start_and_end():
    assert mc.window_bounds("scan") == (dt.time(8, 0), dt.time(15, 15))
    # collection names its close `stop`, not `end`.
    assert mc.window_bounds("collection") == (dt.time(8, 0), dt.time(15, 20))


def test_end_exclusive_does_not_leak_to_other_windows():
    """A window WITHOUT the flag keeps the default INCLUSIVE close."""
    assert mc.in_window("scan", _ct(2026, 8, 17, 15, 15)) is True
    assert mc.in_window("market_snapshot", _ct(2026, 8, 17, 15, 0)) is True


def test_collection_window_ineligible_symbol_starts_at_0800():
    assert mc.in_collection_window(_ct(2026, 8, 17, 7, 0), eth_eligible=False) is False
    assert mc.in_collection_window(_ct(2026, 8, 17, 8, 0), eth_eligible=False) is True


def test_collection_window_eligible_symbol_starts_at_0630_after_activation():
    assert mc.in_collection_window(_ct(2026, 8, 17, 6, 30), eth_eligible=True) is True
    assert mc.in_collection_window(_ct(2026, 8, 17, 6, 29), eth_eligible=True) is False


def test_collection_window_eligible_symbol_is_inert_before_activation():
    """THE critical regression guard: pre-activation an eligible symbol must
    behave exactly like today -- 08:00 start, no GTH collection."""
    assert mc.in_collection_window(_ct(2026, 8, 14, 7, 0), eth_eligible=True) is False
    assert mc.in_collection_window(_ct(2026, 8, 14, 8, 0), eth_eligible=True) is True


def test_collection_window_defaults_to_ineligible():
    assert mc.in_collection_window(_ct(2026, 8, 17, 7, 0)) is False


def test_collection_window_stop_is_exclusive():
    assert mc.in_collection_window(_ct(2026, 8, 17, 15, 19)) is True
    assert mc.in_collection_window(_ct(2026, 8, 17, 15, 20)) is False


def test_collection_window_false_on_non_trading_day():
    assert mc.in_collection_window(_ct(2026, 8, 22, 10, 0), eth_eligible=True) is False


def test_session_flip_time_is_independent_of_collection_start():
    """Widening GTH collection to 06:30 must NOT move the Gamma display flip."""
    assert mc.session_flip_time() == dt.time(8, 0)


def test_unknown_window_name_raises():
    """A typo'd window name is a programming error, not a config degrade."""
    with pytest.raises(KeyError):
        mc.in_window("nope", _ct(2026, 8, 17, 10, 0))


# --- scheduled slot times ([slots] in sessions.toml) -------------------------
# The scheduled Claude-analyze briefings and the thrice-daily action digest were
# hard-coded dicts in services/options_svc/scheduler.py, and the nightly momentum
# cascade a tuple in sentiment_svc. They are named clock times - the same thing
# [windows] already models - and two of the three cost real money per firing
# (each analyze slot is a paid Claude call), so they belong where an operator can
# see and change them.

def test_analyze_slots_match_the_pre_extraction_times():
    assert mc.slot_times("analyze") == {
        "premarket": _t(8, 0),
        "open": _t(8, 48),
        "midday": _t(11, 30),
        "close": _t(15, 15),
    }
    assert mc.slot_grace_min("analyze") == 20


def test_action_alert_slots_match_the_pre_extraction_times():
    assert mc.slot_times("action_alert") == {
        "morning": _t(10, 0),
        "midday": _t(13, 0),
        "close": _t(15, 0),
    }
    assert mc.slot_grace_min("action_alert") == 20


def test_momentum_is_a_single_nightly_slot():
    assert mc.slot_times("momentum") == {"at": _t(16, 20)}


def test_unknown_slot_group_raises():
    """A typo'd group is a programming error, not something to degrade past -
    mirrors _window()."""
    import pytest as _pytest
    with _pytest.raises(KeyError):
        mc.slot_times("nope")


def test_a_malformed_slot_time_falls_back_rather_than_crashing(monkeypatch):
    monkeypatch.setattr(mc, "load_config",
                        lambda: {"slots": {"analyze": {"midday": "half past"}}})
    assert mc.slot_times("analyze")["midday"] == _t(11, 30)


def test_a_malformed_grace_falls_back(monkeypatch):
    monkeypatch.setattr(mc, "load_config",
                        lambda: {"slots": {"analyze": {"grace_min": "soon"}}})
    assert mc.slot_grace_min("analyze") == 20


def test_grace_min_is_not_returned_as_a_slot(monkeypatch):
    """grace_min shares the table with the times; treating it as one would
    schedule a briefing at a nonsense hour."""
    assert "grace_min" not in mc.slot_times("analyze")


def test_regular_session_has_opened_is_false_before_the_open():
    """08:00 CT on a Tuesday, before the 08:30 open."""
    assert mc.regular_session_has_opened(dt.datetime(2026, 9, 8, 8, 0)) is False


def test_regular_session_has_opened_is_true_during_the_session():
    """09:30 CT on a Tuesday, an hour into the regular session."""
    assert mc.regular_session_has_opened(dt.datetime(2026, 9, 8, 9, 30)) is True


def test_regular_session_has_opened_stays_true_after_the_cash_close():
    """15:45 CT is the ONE moment the two predicates disagree, and the whole
    reason this function exists: past the 15:00 close ``is_regular_hours`` goes
    False, while the day's move does not stop being a fact. Both are asserted
    together so a degrade into an ``is_regular_hours`` alias fails loudly here
    rather than passing every other test in this group."""
    after_close = dt.datetime(2026, 9, 8, 15, 45)
    assert mc.regular_session_has_opened(after_close) is True
    assert mc.is_regular_hours(after_close) is False


def test_regular_session_has_opened_is_false_at_the_weekend():
    """2026-09-05 is a Saturday -- asserted, not merely commented, so the
    fixture cannot quietly become a weekday and take the test's meaning with
    it (the holiday case below does the same)."""
    assert dt.date(2026, 9, 5).weekday() == 5
    assert mc.regular_session_has_opened(dt.datetime(2026, 9, 5, 12, 0)) is False


def test_regular_session_has_opened_is_false_on_a_holiday():
    """2026-09-07 is Labor Day -- and a MONDAY, so this fixture also proves the
    guard is ``is_trading_day`` and not a bare weekday check. Noon is well past
    the 08:30 open, so nothing but the trading-day guard can answer False. The
    weekend case alone would leave a broken holiday branch undetected."""
    labor_day = date(2026, 9, 7)
    assert labor_day.weekday() == 0            # Monday -- the point of the fixture
    assert mc.is_holiday(labor_day) is True
    assert mc.regular_session_has_opened(dt.datetime(2026, 9, 7, 12, 0)) is False


def test_regular_session_has_opened_is_true_at_the_opening_bell():
    """08:30 itself is INSIDE: the bell opens the session, it does not precede
    it. The pair straddles the boundary, so a ``>`` in place of the ``>=``
    fails here, at the REAL configured boundary -- the config-reuse test below
    also catches it, but only at its stubbed 09:05 one."""
    assert mc.regular_session_has_opened(_ct(2026, 9, 8, 8, 29)) is False
    assert mc.regular_session_has_opened(_ct(2026, 9, 8, 8, 30)) is True


def test_regular_session_has_opened_converts_a_non_ct_datetime():
    """13:00 UTC == 08:00 CDT -> before the open; 14:00 UTC == 09:00 -> after.
    A caller handing this an aware non-CT clock must not read the raw hour."""
    assert mc.regular_session_has_opened(
        dt.datetime(2026, 9, 8, 13, 0, tzinfo=dt.timezone.utc)) is False
    assert mc.regular_session_has_opened(
        dt.datetime(2026, 9, 8, 14, 0, tzinfo=dt.timezone.utc)) is True


def test_regular_session_has_opened_reads_the_configured_regular_start(monkeypatch):
    """It carries no time literal of its own -- move sessions.regular.start and
    the boundary moves with it, exactly as ``next_regular_open`` does."""
    monkeypatch.setattr(mc, "_session_bounds",
                        lambda name: (dt.time(9, 5), dt.time(15, 0)))
    assert mc.regular_session_has_opened(_ct(2026, 9, 8, 9, 0)) is False
    assert mc.regular_session_has_opened(_ct(2026, 9, 8, 9, 5)) is True


# --- every slot name a service reads must exist in the built-in defaults -----
def test_every_slot_name_read_in_the_tree_has_a_builtin_default():
    """``_slot_group`` does a bare ``_DEFAULTS["slots"][name]``, so a name that
    lives only in sessions.toml raises KeyError.

    That is not a degraded tick: the services resolve their slot tables at
    MODULE level (``_ANALYZE_SLOTS = ... mc.slot_times("analyze")``), so the
    KeyError lands at import and the service will not start at all. It is also
    the repo's config contract stated plainly -- the built-in defaults are the
    real values and the TOML only overrides -- which means a TOML-only slot is
    broken even when the file is perfectly well-formed.

    This scans SOURCE rather than importing anything: pulling a service module in
    here would put a hyphenated app dir on ``sys.path`` and re-trigger the
    documented ``scoring``/``notifier`` module-name collisions (same reason
    ``test_cross_tier_mirrors.py`` parses instead of imports).
    """
    import re

    call = re.compile(r"""\bslot_(?:times|grace_min)\(\s*["']([A-Za-z_]\w*)["']""")
    known = set(mc._DEFAULTS["slots"])
    seen = {}
    for path in (repo_paths.REPO_ROOT / "services").rglob("*.py"):
        if "test" in path.name:          # tests legitimately probe unknown names
            continue
        for name in call.findall(path.read_text(encoding="utf-8", errors="replace")):
            seen.setdefault(name, path)

    assert seen, "found no slot lookups at all - has the call site been renamed?"
    missing = {n: str(p) for n, p in seen.items() if n not in known}
    assert not missing, (
        f"slot names read with no _DEFAULTS['slots'] entry: {missing}. "
        "Add the default in shared/market_calendar.py; the TOML only overrides.")


# ── after-hours public tools ────────────────────────────────────────────────

def test_after_hours_needs_a_literal_true(monkeypatch):
    for raw, want in ((True, True), (False, False), ("true", False), (1, False)):
        monkeypatch.setattr(mc, "_window",
                            lambda name, raw=raw: {"after_hours": raw})
        assert mc.after_hours_allowed("tools_public") is want


def test_open_for_is_the_window_or_after_hours(monkeypatch):
    late = dt.datetime(2026, 9, 21, 16, 30, tzinfo=mc.CT)
    monkeypatch.setattr(mc, "after_hours_allowed", lambda n: False)
    assert mc.open_for("tools_public", late) is False
    monkeypatch.setattr(mc, "after_hours_allowed", lambda n: True)
    assert mc.open_for("tools_public", late) is True


def test_opened_since_only_when_now_is_live_and_then_was_not():
    ct = mc.CT
    pre = dt.datetime(2026, 9, 21, 8, 30, tzinfo=ct)
    live = dt.datetime(2026, 9, 21, 9, 0, tzinfo=ct)
    late = dt.datetime(2026, 9, 21, 16, 0, tzinfo=ct)
    assert mc.opened_since("tools_public", pre, live) is True
    assert mc.opened_since("tools_public", live, live) is False
    assert mc.opened_since("tools_public", late, late) is False
    assert mc.opened_since("tools_public", None, live) is False


def test_the_after_hours_default_matches_the_file():
    for name in ("rescue_public", "tools_public"):
        assert mc._DEFAULTS["windows"][name]["after_hours"] is True
        assert mc.after_hours_allowed(name) is True


# ── a window with its own tz and an exclusive end ────────────────────────────
# No shipped window sets ``tz`` or ``end_exclusive`` today (the autonomous
# driver's entry window did, and went with it on 2026-09-22), so the mechanism is
# tested on a synthetic window added to the built-in defaults.
_PROBE = {"tz": "America/New_York", "start": "09:45", "end": "15:30",
          "end_exclusive": True}


@pytest.fixture
def probe_window(monkeypatch):
    monkeypatch.setitem(mc._DEFAULTS["windows"], "probe", dict(_PROBE))


def test_a_window_with_its_own_tz_is_evaluated_in_that_zone(probe_window):
    """09:45 ET == 08:45 CT."""
    assert mc.in_window("probe", _ct(2026, 8, 17, 8, 45)) is True
    assert mc.in_window("probe", _ct(2026, 8, 17, 8, 44)) is False
    assert mc.in_window("probe", _ct(2026, 8, 17, 14, 29)) is True
    assert mc.in_window("probe", _ct(2026, 8, 17, 14, 31)) is False


def test_end_exclusive_puts_the_whole_end_minute_outside(probe_window):
    """15:29 ET is in, the whole 15:30 ET minute is OUT."""
    assert mc.in_window("probe", _et(2026, 8, 17, 15, 29)) is True
    assert mc.in_window("probe", _et(2026, 8, 17, 15, 30)) is False
    assert mc.in_window("probe", _et(2026, 8, 17, 15, 31)) is False


def test_end_exclusive_survives_a_partial_user_toml(probe_window, monkeypatch,
                                                    tmp_path):
    """A flag in ``_DEFAULTS`` survives a config that overrides only ``start``."""
    _write_cfg(monkeypatch, tmp_path,
               '[windows.probe]\ntz = "America/New_York"\nstart = "09:45"\n')
    assert mc.window_bounds("probe") == (dt.time(9, 45), dt.time(15, 30))
    assert mc.in_window("probe", _et(2026, 8, 17, 15, 29)) is True
    assert mc.in_window("probe", _et(2026, 8, 17, 15, 30)) is False


# ── the scan's start offset ────────────────────────────────────────────────

def test_the_scan_offset_ships_as_two_minutes_and_matches_the_built_in():
    assert mc.scan_offset_min() == 2
    assert mc._DEFAULTS["windows"]["scan"]["offset_min"] == 2


def test_the_scan_offset_comes_from_the_settings_file(monkeypatch, tmp_path):
    _write_cfg(monkeypatch, tmp_path, "[windows.scan]\noffset_min = 5\n")
    assert mc.scan_offset_min() == 5
    assert mc.window_bounds("scan") == (dt.time(8, 0), dt.time(15, 15))   # siblings kept


def test_a_scan_offset_of_zero_is_a_real_setting(monkeypatch, tmp_path):
    # 0 means "on the quarter hour", not "unset".
    _write_cfg(monkeypatch, tmp_path, "[windows.scan]\noffset_min = 0\n")
    assert mc.scan_offset_min() == 0


@pytest.mark.parametrize("bad", ["-1", "11", "14", "2.5", "true", '"2"', '"soon"'])
def test_an_unusable_scan_offset_means_the_built_in(monkeypatch, tmp_path, bad):
    # A scan takes a few minutes and must finish inside its own quarter hour,
    # so the offset is a whole number of minutes from 0 to 10.
    _write_cfg(monkeypatch, tmp_path, f"[windows.scan]\noffset_min = {bad}\n")
    assert mc.scan_offset_min() == 2


def test_the_scan_offset_survives_a_malformed_file(monkeypatch, tmp_path):
    _write_cfg(monkeypatch, tmp_path, '[windows]\nscan = "oops"')
    assert mc.scan_offset_min() == 2


# --- half days (early closes) -------------------------------------------------
# A configured list, not derived like the holidays: the NYSE's July rule varies
# with the weekday the 4th falls on. [early_close] in config/sessions.toml.

def _sessions(monkeypatch, over):
    monkeypatch.setattr(mc, "load_config", lambda: mc._merge(mc._DEFAULTS, over))


def test_the_shipped_half_days_close_at_noon_central():
    assert mc.early_close_days() >= {date(2026, 11, 27), date(2026, 12, 24)}
    assert mc.early_close_time() == dt.time(12, 0)
    assert mc.early_close_on(date(2026, 11, 27)) == _ct(2026, 11, 27, 12, 0)
    assert mc.early_close_on(date(2026, 11, 27)) == _et(2026, 11, 27, 13, 0)


def test_an_ordinary_day_has_no_early_close():
    assert mc.early_close_on(date(2026, 11, 20)) is None


def test_session_close_on_is_the_early_close_on_a_half_day_and_the_regular_one_otherwise():
    assert mc.session_close_on(date(2026, 11, 27)) == _ct(2026, 11, 27, 12, 0)
    assert mc.session_close_on(date(2026, 11, 20)) == mc.regular_close_on(date(2026, 11, 20))


def test_regular_close_on_is_unchanged_on_a_half_day():
    """Narrow on purpose (2026-11-19): only the callers moved to session_close_on
    learn about half days; every other caller keeps the 15:00 close for now."""
    assert mc.regular_close_on(date(2026, 11, 27)) == _ct(2026, 11, 27, 15, 0)


# is_session_open: is_regular_hours ending at the day's ACTUAL close. The paper
# books gate on it (docs/plans/2026-11-27-half-day-paper-books-design.md).
@pytest.mark.parametrize("hh, mm, ss, want", [
    (8, 29, 59, False), (8, 30, 0, True), (11, 59, 59, True),
    (12, 0, 0, True),            # the close instant, as 15:00:00 is on a regular day
    (12, 0, 1, False), (13, 0, 0, False), (15, 0, 0, False)])
def test_a_half_day_session_ends_at_the_early_close(hh, mm, ss, want):
    now = _ct(2026, 11, 27, hh, mm).replace(second=ss)
    assert mc.is_session_open(now) is want
    assert mc.is_regular_hours(_ct(2026, 11, 27, 13, 0)) is True     # unchanged


@pytest.mark.parametrize("hh, mm, ss", [
    (8, 29, 59), (8, 30, 0), (12, 0, 0), (12, 30, 0), (14, 59, 59), (15, 0, 0),
    (15, 0, 1), (15, 10, 0)])
def test_on_a_regular_day_is_session_open_is_is_regular_hours(hh, mm, ss):
    now = _ct(2026, 11, 20, hh, mm).replace(second=ss)
    assert mc.is_session_open(now) is mc.is_regular_hours(now)


def test_is_session_open_reads_a_naive_time_as_central_and_is_shut_on_a_holiday():
    assert mc.is_session_open(dt.datetime(2026, 11, 27, 11, 0)) is True
    assert mc.is_session_open(dt.datetime(2026, 11, 27, 12, 30)) is False
    assert mc.is_session_open(_ct(2026, 11, 26, 10, 0)) is False       # Thanksgiving


def test_a_listed_day_that_does_not_trade_has_no_early_close(monkeypatch):
    # 2027-12-24 is the observed Christmas holiday; 2026-11-28 is a Saturday.
    _sessions(monkeypatch, {"early_close": {"days": ["2027-12-24", "2026-11-28"]}})
    assert mc.early_close_on(date(2027, 12, 24)) is None
    assert mc.early_close_on(date(2026, 11, 28)) is None


def test_the_half_days_are_read_and_may_be_empty(monkeypatch):
    _sessions(monkeypatch, {"early_close": {"days": ["2027-07-02"], "time": "11:30"}})
    assert mc.early_close_days() == frozenset({date(2027, 7, 2)})
    assert mc.early_close_on(date(2027, 7, 2)) == _ct(2027, 7, 2, 11, 30)
    _sessions(monkeypatch, {"early_close": {"days": []}})
    assert mc.early_close_days() == frozenset()
    assert mc.early_close_on(date(2026, 11, 27)) is None


@pytest.mark.parametrize("raw", ["2026-11-27", ["2026-13-01"], [20261127], [True], None])
def test_an_unusable_half_day_list_is_the_defaults_whole(monkeypatch, raw):
    _sessions(monkeypatch, {"early_close": {"days": raw}})
    want = frozenset(date.fromisoformat(d) for d in mc._DEFAULTS["early_close"]["days"])
    assert mc.early_close_days() == want


@pytest.mark.parametrize("raw", ["08:30", "08:00", "15:30", "noon", "", 12, True])
def test_an_unusable_early_close_time_is_the_default(monkeypatch, raw):
    """Strictly after the open and not after the regular close."""
    _sessions(monkeypatch, {"early_close": {"time": raw}})
    assert mc.early_close_time() == dt.time(12, 0)


def test_a_half_day_s_session_close_is_inside_the_regular_session():
    close = mc.session_close_on(date(2026, 11, 27))
    assert mc.is_regular_hours(close) is True


# --- the day in phases (the header's market pill) ------------------------------
# [day_phases] in config/sessions.toml. Mon 2026-12-07 is an ordinary session.
P = mc.DayPhase


def test_the_phases_start_on_the_overnight_session_s_first_sunday():
    assert mc.day_phases_from() == date(2026, 12, 6)
    assert mc.day_phases_active(date(2026, 12, 5)) is False
    assert mc.day_phases_active(date(2026, 12, 6)) is True
    assert mc.day_phase_bounds() == (dt.time(3, 0), dt.time(19, 0), dt.time(20, 0))


@pytest.mark.parametrize("hh, mm, ss, want", [
    (0, 0, 0, P.OVERNIGHT), (2, 59, 59, P.OVERNIGHT),
    (3, 0, 0, P.PREMARKET), (8, 29, 59, P.PREMARKET),
    (8, 30, 0, P.REGULAR), (12, 0, 0, P.REGULAR),
    (15, 0, 0, P.REGULAR),             # the close instant, as is_session_open has it
    (15, 0, 1, P.POSTMARKET), (18, 59, 59, P.POSTMARKET),
    (19, 0, 0, P.CLOSED), (19, 59, 59, P.CLOSED),
    (20, 0, 0, P.OVERNIGHT), (23, 59, 59, P.OVERNIGHT)])
def test_an_ordinary_trading_day_runs_through_all_five_phases(hh, mm, ss, want):
    assert mc.day_phase(_ct(2026, 12, 7, hh, mm).replace(second=ss)) is want


@pytest.mark.parametrize("y, m, d, hh, want", [
    (2026, 12, 6, 12, P.CLOSED),       # Sunday midday
    (2026, 12, 6, 19, P.CLOSED),
    (2026, 12, 6, 20, P.OVERNIGHT),    # Sunday evening: Monday trades
    (2026, 12, 11, 16, P.POSTMARKET),  # Friday
    (2026, 12, 11, 21, P.CLOSED),      # Friday evening: Saturday does not trade
    (2026, 12, 12, 1, P.CLOSED),       # Saturday, small hours
    (2026, 12, 12, 21, P.CLOSED),      # Saturday evening: Sunday does not trade
    (2026, 12, 24, 21, P.CLOSED),      # the evening before Christmas Day
    (2026, 12, 25, 10, P.CLOSED),      # the holiday itself
    (2026, 12, 25, 21, P.CLOSED),      # holiday Friday evening
    (2026, 11, 26, 21, P.OVERNIGHT)])  # Thanksgiving evening: Friday trades
def test_overnight_needs_tomorrow_to_trade(y, m, d, hh, want):
    assert mc.day_phase(_ct(y, m, d, hh, 0)) is want


def test_a_half_day_s_post_market_starts_at_its_early_close():
    assert mc.day_phase(_ct(2026, 12, 24, 12, 0)) is P.REGULAR
    assert mc.day_phase(_ct(2026, 12, 24, 12, 1)) is P.POSTMARKET
    assert mc.day_phase(_ct(2026, 12, 24, 18, 59)) is P.POSTMARKET


def test_a_naive_time_is_central_and_another_zone_is_converted():
    assert mc.day_phase(dt.datetime(2026, 12, 7, 4, 0)) is P.PREMARKET
    assert mc.day_phase(_et(2026, 12, 7, 4, 0)) is P.PREMARKET      # 03:00 CT
    assert mc.day_phase(_et(2026, 12, 7, 3, 59)) is P.OVERNIGHT     # 02:59 CT


def test_the_phase_times_are_read(monkeypatch):
    _sessions(monkeypatch, {"day_phases": {
        "from": "2027-01-04", "premarket_start": "06:00",
        "postmarket_end": "17:00", "overnight_start": "18:00"}})
    assert mc.day_phases_from() == date(2027, 1, 4)
    assert mc.day_phase(_ct(2026, 12, 7, 5, 0)) is P.OVERNIGHT
    assert mc.day_phase(_ct(2026, 12, 7, 6, 0)) is P.PREMARKET
    assert mc.day_phase(_ct(2026, 12, 7, 17, 0)) is P.CLOSED
    assert mc.day_phase(_ct(2026, 12, 7, 18, 0)) is P.OVERNIGHT


@pytest.mark.parametrize("over", [
    {"premarket_start": "09:00"},                      # after the open
    {"postmarket_end": "14:00"},                       # before the close
    {"overnight_start": "18:00"},                      # before post-market ends
    {"premarket_start": "three"}, {"postmarket_end": 19}, {"overnight_start": None}])
def test_phase_times_out_of_order_are_the_defaults_whole(monkeypatch, over):
    _sessions(monkeypatch, {"day_phases": over})
    assert mc.day_phase_bounds() == (dt.time(3, 0), dt.time(19, 0), dt.time(20, 0))


@pytest.mark.parametrize("raw", ["soon", "", 20261206, None])
def test_an_unusable_start_date_is_the_default(monkeypatch, raw):
    _sessions(monkeypatch, {"day_phases": {"from": raw}})
    assert mc.day_phases_from() == date(2026, 12, 6)


def test_a_malformed_day_phases_table_degrades_to_the_defaults(monkeypatch, tmp_path):
    _write_cfg(monkeypatch, tmp_path, 'day_phases = "oops"')
    assert mc.day_phases_from() == date(2026, 12, 6)
    assert mc.day_phase(_ct(2026, 12, 7, 4, 0)) is P.PREMARKET


# --- the next phase (the pill's "what starts next, and when") ------------------
@pytest.mark.parametrize("now, phase, at", [
    ((2026, 12, 6, 19, 27), P.OVERNIGHT, (2026, 12, 6, 20, 0)),    # Sunday's gap
    ((2026, 12, 6, 12, 0), P.OVERNIGHT, (2026, 12, 6, 20, 0)),
    ((2026, 12, 6, 20, 0), P.PREMARKET, (2026, 12, 7, 3, 0)),
    ((2026, 12, 7, 1, 0), P.PREMARKET, (2026, 12, 7, 3, 0)),
    ((2026, 12, 7, 3, 0), P.REGULAR, (2026, 12, 7, 8, 30)),
    ((2026, 12, 7, 8, 30), P.POSTMARKET, (2026, 12, 7, 15, 0)),
    ((2026, 12, 7, 15, 0), P.POSTMARKET, (2026, 12, 7, 15, 0)),    # the close instant
    ((2026, 12, 7, 15, 1), P.CLOSED, (2026, 12, 7, 19, 0)),
    ((2026, 12, 7, 19, 0), P.OVERNIGHT, (2026, 12, 7, 20, 0)),
    ((2026, 12, 11, 16, 0), P.CLOSED, (2026, 12, 11, 19, 0)),      # Friday
    ((2026, 12, 11, 19, 30), P.OVERNIGHT, (2026, 12, 13, 20, 0)),  # to Sunday evening
    ((2026, 12, 12, 10, 0), P.OVERNIGHT, (2026, 12, 13, 20, 0)),   # Saturday
    ((2026, 12, 24, 10, 0), P.POSTMARKET, (2026, 12, 24, 12, 0)),  # a half day
    ((2026, 12, 24, 19, 30), P.OVERNIGHT, (2026, 12, 27, 20, 0)),  # over Christmas
])
def test_the_next_phase_and_when_it_starts(now, phase, at):
    assert mc.next_day_phase(_ct(*now)) == (phase, _ct(*at))


def test_the_next_phase_follows_the_configured_times(monkeypatch):
    _sessions(monkeypatch, {"day_phases": {
        "premarket_start": "06:00", "postmarket_end": "17:00",
        "overnight_start": "18:00"}})
    assert mc.next_day_phase(_ct(2026, 12, 7, 15, 30)) == (
        P.CLOSED, _ct(2026, 12, 7, 17, 0))
    assert mc.next_day_phase(_ct(2026, 12, 7, 17, 30)) == (
        P.OVERNIGHT, _ct(2026, 12, 7, 18, 0))


def test_the_pill_s_next_time_settings_ship_on_and_degrade(monkeypatch):
    assert mc.day_phase_next_shown() is True
    assert mc.day_phase_weekday_after_h() == 12.0
    _sessions(monkeypatch, {"day_phases": {"show_next": False,
                                           "weekday_after_h": 6}})
    assert mc.day_phase_next_shown() is False
    assert mc.day_phase_weekday_after_h() == 6.0
    _sessions(monkeypatch, {"day_phases": {"show_next": "yes",
                                           "weekday_after_h": -1}})
    assert mc.day_phase_next_shown() is True
    assert mc.day_phase_weekday_after_h() == 12.0
