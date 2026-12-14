"""The overnight reading: /ES against its price at the close, how wide the night
has been, and which way it went (services/market_svc/overnight.py)."""
import datetime as dt

import pytest

from services.market_svc import overnight as ov
from shared import market_calendar as mc
from shared import overnight_config as oc
from shared.bus import Bus
from shared.bus.client import reset_fake_bus

CT = mc.CT
D = dt.date


def _ct(*a):
    return dt.datetime(*a, tzinfo=CT)


def _bar(at, close, high=None, low=None, open_=None):
    o = close if open_ is None else open_
    return {"datetime": int(at.timestamp() * 1000), "open": o, "close": close,
            "high": max(o, close) if high is None else high,
            "low": min(o, close) if low is None else low, "volume": 1}


def _night(session, *, close=7000.0, width=10.0, end=None, last=None):
    """/ES bars for the night into ``session``: the 14:55 bar, then 5-minute bars
    from the evening's reopen at ``close`` to 08:25 (or ``end``), spanning ``width``
    points round it and trading at ``last``."""
    prev = mc.prev_trading_day(session)
    at = mc.session_close_on(prev)
    out = [_bar(at - dt.timedelta(minutes=5), close)]
    t = dt.datetime.combine(session - dt.timedelta(days=1), dt.time(17, 0), CT)
    stop = end or dt.datetime.combine(session, dt.time(8, 25), CT)
    while t <= stop:
        out.append(_bar(t, last or close, high=close + width / 2, low=close - width / 2,
                        open_=close if t.time() == dt.time(17, 0) else None))
        t += dt.timedelta(minutes=5)
    return out


@pytest.fixture
def cfg():
    return oc.load()


# ── which night ──────────────────────────────────────────────────────────────
@pytest.mark.parametrize("now, want", [
    (_ct(2026, 12, 9, 20, 0), D(2026, 12, 10)),      # an evening
    (_ct(2026, 12, 10, 2, 0), D(2026, 12, 10)),      # after midnight
    (_ct(2026, 12, 10, 8, 29), D(2026, 12, 10)),     # the pre-market
    (_ct(2026, 12, 10, 8, 30), None),                # the open
    (_ct(2026, 12, 9, 19, 30), None),                # between sessions
    (_ct(2026, 12, 11, 21, 0), None),                # Friday night
    (_ct(2026, 12, 6, 21, 0), D(2026, 12, 7)),       # Sunday evening
])
def test_session_ahead(now, want):
    assert ov.session_ahead(now) == want


def test_the_night_starts_at_the_previous_sessions_own_close():
    assert ov.night_start(D(2026, 12, 14)) == _ct(2026, 12, 11, 15, 0)
    # The Friday after Thanksgiving closes at noon.
    assert ov.night_start(D(2026, 11, 30)) == _ct(2026, 11, 27, 12, 0)


def test_the_bars_change_contract_into_the_monday_of_expiry_week(cfg):
    assert ov.rolled(D(2026, 12, 14), cfg) is True
    assert ov.rolled(D(2026, 9, 14), cfg) is True
    assert ov.rolled(D(2026, 6, 15), cfg) is True      # expiry was Thursday the 18th
    assert ov.rolled(D(2026, 12, 15), cfg) is False
    assert ov.rolled(D(2026, 12, 11), cfg) is False


# ── one night ────────────────────────────────────────────────────────────────
def test_the_move_is_from_the_close_and_the_range_covers_the_night(cfg):
    s = D(2026, 12, 10)
    got = ov.night(_night(s, width=70.0, last=7021.0), s, _ct(2026, 12, 10, 3, 0), cfg)
    assert got["move_pct"] == pytest.approx(0.30)
    assert got["range_pct"] == pytest.approx(1.0)
    assert got["rolled"] is False


def test_a_bar_still_forming_at_the_cutoff_is_not_read(cfg):
    s = D(2026, 12, 10)
    bars = _night(s) + [_bar(_ct(2026, 12, 10, 2, 58), 9000.0)]
    assert ov.night(bars, s, _ct(2026, 12, 10, 3, 0), cfg)["move_pct"] == pytest.approx(0)


def test_no_price_at_the_close_is_no_move_and_the_range_stands(cfg):
    s = D(2026, 12, 10)
    got = ov.night(_night(s)[1:], s, _ct(2026, 12, 10, 3, 0), cfg)
    assert got["move_pct"] is None and got["range_pct"] == pytest.approx(10 / 70)


def test_a_night_whose_first_hours_are_missing_is_no_reading(cfg):
    s = D(2026, 12, 10)
    late = [b for b in _night(s) if b["datetime"] >= _ms(2026, 12, 9, 21, 0)]
    assert ov.night(late, s, _ct(2026, 12, 10, 3, 0), cfg) is None
    assert ov.night([], s, _ct(2026, 12, 10, 3, 0), cfg) is None
    assert ov.night(None, s, _ct(2026, 12, 10, 3, 0), cfg) is None


def test_an_old_price_is_not_the_close(cfg):
    s = D(2026, 12, 10)
    bars = [_bar(_ct(2026, 12, 9, 11, 0), 7000.0)] + _night(s)[1:]
    assert ov.night(bars, s, _ct(2026, 12, 10, 3, 0), cfg)["move_pct"] is None


def test_unusable_bars_are_skipped(cfg):
    s = D(2026, 12, 10)
    bars = _night(s) + [{"datetime": None}, "x", {**_bar(_ct(2026, 12, 10, 1, 5), 7000.0),
                                                 "high": float("nan")}]
    assert ov.night(bars, s, _ct(2026, 12, 10, 3, 0), cfg)["range_pct"] == pytest.approx(10 / 70)


def test_a_holidays_own_futures_trading_is_not_part_of_the_night(cfg):
    """Labor Day's /ES session ran from Sunday 17:00 to Monday noon. Counted in, the
    night after it was "Wide" for being longer, whatever it did."""
    s = D(2026, 9, 8)
    bars = _night(s) + [_bar(_ct(2026, 9, 7, 9, 0), 7000.0, high=7300.0, low=6700.0)]
    bars[0] = _bar(_ct(2026, 9, 4, 14, 55), 7000.0)
    got = ov.night(bars, s, _ct(2026, 9, 8, 3, 0), cfg)
    assert got["range_pct"] == pytest.approx(10 / 70) and got["move_pct"] == pytest.approx(0)


def test_a_roll_night_has_no_futures_move_and_is_read_from_the_reopen(cfg):
    """2026-12-13: the bars went from 7082.75 (December) to 7163.50 (March). That
    1.1% is the contract, not the market."""
    s = D(2026, 12, 14)
    bars = [_bar(_ct(2026, 12, 11, 14, 55), 7082.75),
            _bar(_ct(2026, 12, 13, 17, 0), 7163.5, open_=7163.5),
            _bar(_ct(2026, 12, 13, 18, 0), 7170.0, high=7180.0, low=7150.0)]
    got = ov.night(bars, s, _ct(2026, 12, 14, 3, 0), cfg)
    assert got["rolled"] is True and got["move_pct"] is None
    assert got["range_pct"] == pytest.approx(30 / 7163.5 * 100)


# ── which way ────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("change, rng, word", [
    (0.5, 0.8, "Rising"), (-0.5, 0.8, "Falling"),
    (0.3, 0.8, "Sideways"),       # gave back more than half of the night's range
    (0.05, 0.06, "Sideways"),     # direct, but too small to be called a direction
    (0.0, 0.0, "Sideways"),
])
def test_path_word(cfg, change, rng, word):
    assert ov.path_word(change, rng, cfg) == word


# ── how wide, against the nights before ──────────────────────────────────────
def _history(session, widths):
    """``widths[0]`` is the most recent night before ``session``."""
    bars, s = [], session
    for w in widths:
        s = mc.prev_trading_day(s)
        bars += _night(s, width=w)
    return bars


def test_range_word_against_the_twenty_nights_before(cfg):
    s = D(2026, 12, 10)
    past = ov.past_ranges(_history(s, range(10, 210, 10)), s, _ct(2026, 12, 10, 3, 0), cfg)
    assert len(past) == 20
    assert ov.range_word(0.1, past, cfg) == "Quiet"
    assert ov.range_word(sorted(past)[10], past, cfg) == "Usual"
    assert ov.range_word(99, past, cfg) == "Wide"


def test_a_night_that_stops_early_is_not_one_of_the_nights_compared_with(cfg):
    """A hole reads as a quiet night, so tonight would look wide."""
    s, p = D(2026, 12, 10), D(2026, 12, 9)
    bars = _night(p, end=_ct(2026, 12, 8, 22, 0)) + _night(mc.prev_trading_day(p))
    assert len(ov.past_ranges(bars, s, _ct(2026, 12, 10, 3, 0), cfg)) == 1


def test_the_nights_before_are_read_to_the_same_hour(cfg):
    """At 21:00 tonight is compared with the others at 21:00, not at 08:25."""
    s, p = D(2026, 12, 10), D(2026, 12, 9)
    bars = _night(p) + [_bar(_ct(2026, 12, 9, 4, 0), 7700.0)]
    at_nine = ov.past_ranges(bars, s, _ct(2026, 12, 9, 21, 0), cfg)
    assert at_nine[0] < 1 < ov.past_ranges(bars, s, _ct(2026, 12, 10, 5, 0), cfg)[0]
    assert p == mc.prev_trading_day(s)


def test_too_few_nights_is_no_word(cfg):
    assert ov.range_word(1.0, [0.5] * (cfg["range"]["min_nights"] - 1), cfg) is None


# ── stocks ───────────────────────────────────────────────────────────────────
def _ms(*a):
    return int(_ct(*a).timestamp() * 1000)


def _quote(last, at, ext=None, ext_at=None):
    out = {"quote": {"lastPrice": last, "tradeTime": at}}
    if ext is not None:
        out["extended"] = {"lastPrice": ext, "tradeTime": ext_at}
    return out


def test_the_overnight_price_is_the_extended_one_while_last_is_frozen():
    q = _quote(708.17, _ms(2026, 12, 11, 18, 59), 711.59, _ms(2026, 12, 14, 2, 6))
    got = ov.stock_move("SPY", q, 705.29, _ct(2026, 12, 11, 15, 0))
    assert got["pct"] == pytest.approx((711.59 / 705.29 - 1) * 100)


def test_after_three_the_last_price_is_the_newer_trade():
    q = _quote(706.80, _ms(2026, 12, 14, 4, 36), 709.28, _ms(2026, 12, 14, 2, 59))
    got = ov.stock_move("SPY", q, 705.29, _ct(2026, 12, 11, 15, 0))
    assert got["pct"] == pytest.approx((706.80 / 705.29 - 1) * 100)


@pytest.mark.parametrize("q, close", [
    (None, 700.0), ({}, 700.0), (_quote(700.0, None), 700.0),
    (_quote(701.0, _ms(2026, 12, 11, 14, 0)), 700.0),      # nothing since the close
    (_quote(701.0, _ms(2026, 12, 14, 4, 0)), None),
    (_quote(0, _ms(2026, 12, 14, 4, 0)), 700.0),
])
def test_no_trade_since_the_close_is_no_move(q, close):
    assert ov.stock_move("SPY", q, close, _ct(2026, 12, 11, 15, 0)) is None


# ── the refresh ──────────────────────────────────────────────────────────────
class Feed:
    """Schwab's two answers, with a count of each request."""

    def __init__(self, session, width=10.0):
        self.bars = _history(session, range(10, 210, 10)) + _night(session, width=width, last=7021.0)
        self.asked, self.down = [], set()

    def fetch_window(self, symbol, start, end):
        self.asked.append((symbol, start, end))
        if symbol in self.down:
            return None
        if symbol != "/ES":
            return [_bar(end - dt.timedelta(minutes=5), 700.0)]
        lo, hi = start.timestamp() * 1000, end.timestamp() * 1000
        return [b for b in self.bars if lo <= b["datetime"] < hi]

    def fetch_quote(self, symbol):
        return _quote(690.0, _ms(2026, 12, 9, 18, 59), 707.0, _ms(2026, 12, 10, 2, 50))


S = D(2026, 12, 10)


@pytest.fixture
def bus():
    reset_fake_bus()
    return Bus()


@pytest.fixture
def feed(monkeypatch):
    f = Feed(S)
    monkeypatch.setattr(ov.compute, "fetch_window", f.fetch_window)
    monkeypatch.setattr(ov.compute, "fetch_full_quote", f.fetch_quote)
    return f


def _view(bus):
    env = bus.cache_get(ov.CACHE)
    return env.payload if env else None


def test_a_refresh_publishes_the_reading(bus, feed):
    assert ov.refresh(bus, {}, now=_ct(2026, 12, 10, 3, 1, 40)) is True
    v = _view(bus)
    assert v["active"] is True and v["session"] == "2026-12-10"
    assert [m["symbol"] for m in v["moves"]] == ["/ES", "SPY", "QQQ"]
    assert v["moves"][0]["pct"] == pytest.approx(0.30)
    assert v["moves"][1]["pct"] == pytest.approx(1.0)
    assert v["range_word"] == "Quiet" and v["nights"] == 20
    assert v["path"] == "Rising"
    assert v["as_of"] == int(_ct(2026, 12, 10, 3, 0).timestamp())
    assert v["since"] == int(_ct(2026, 12, 9, 15, 0).timestamp())
    assert v["until"] == int(_ct(2026, 12, 10, 8, 30).timestamp())


def test_the_history_is_fetched_once_a_night(bus, feed):
    st = {}
    ov.refresh(bus, st, now=_ct(2026, 12, 10, 3, 1, 40))
    n = len(feed.asked)
    assert ov.refresh(bus, st, now=_ct(2026, 12, 10, 3, 3)) is False      # not due
    assert len(feed.asked) == n
    assert ov.refresh(bus, st, now=_ct(2026, 12, 10, 3, 6, 40)) is True
    assert [a[0] for a in feed.asked[n:]] == ["/ES"]                     # tonight's only


def test_a_feed_that_stopped_is_not_stamped_with_the_clock(bus, feed):
    """The page greys a reading by its age, so the age must be the last bar's."""
    feed.bars = [b for b in feed.bars if b["datetime"] < _ms(2026, 12, 9, 21, 0)]
    ov.refresh(bus, {}, now=_ct(2026, 12, 10, 3, 1, 40))
    v = _view(bus)
    assert v["as_of"] == v["moves"][0]["at"] == int(_ct(2026, 12, 9, 21, 0).timestamp())
    assert v["range_word"] is None


def test_a_short_history_is_used_and_asked_for_again(bus, feed):
    st, whole = {}, feed.bars
    feed.bars = [b for b in whole if b["datetime"] >= _ms(2026, 11, 30, 12, 0)]
    ov.refresh(bus, st, now=_ct(2026, 12, 10, 3, 1, 40))
    assert _view(bus)["nights"] < 10 and _view(bus)["range_word"] is None
    feed.bars = whole
    ov.refresh(bus, st, now=_ct(2026, 12, 10, 3, 6, 40))
    assert _view(bus)["nights"] == 20 and _view(bus)["range_word"] == "Quiet"


def test_a_history_that_stays_short_is_not_asked_for_all_night(bus, feed):
    st = {}
    feed.bars = [b for b in feed.bars if b["datetime"] >= _ms(2026, 11, 30, 12, 0)]
    for m in range(1, 59, 5):
        ov.refresh(bus, st, now=_ct(2026, 12, 10, 3, m, 40))
    long = [a for a in feed.asked if a[0] == "/ES" and a[2] - a[1] > dt.timedelta(days=5)]
    assert len(long) == ov.HISTORY_TRIES


def test_a_refresh_waits_for_the_mark_to_settle(bus, feed):
    st = {}
    assert ov.refresh(bus, st, now=_ct(2026, 12, 10, 3, 0, 5)) is False     # the first too
    assert feed.asked == []
    assert ov.refresh(bus, st, now=_ct(2026, 12, 10, 3, 1, 31)) is True
    assert ov.refresh(bus, st, now=_ct(2026, 12, 10, 3, 5, 5)) is False
    assert ov.refresh(bus, st, now=_ct(2026, 12, 10, 3, 6, 31)) is True


def test_a_long_refresh_interval_does_not_grey_its_own_reading(bus, feed, monkeypatch):
    monkeypatch.setattr(ov.oc, "load", lambda: {**oc.DEFAULTS, "refresh_min": 60})
    ov.refresh(bus, {}, now=_ct(2026, 12, 10, 3, 1, 40))
    assert _view(bus)["stale_after_sec"] >= 2 * 3600


def test_nothing_reads_the_reading_but_its_line():
    """It must feed no score, regime, alert or trade."""
    import pathlib
    root = pathlib.Path(ov.__file__).resolve().parents[2]
    readers = {p.name for d in ("services", "webgui", "shared", "options-scanner",
                                "sentiment-dashboard", "deploy")
               for p in (root / d).rglob("*.py")
               if "tests" not in p.parts and "market:overnight" in p.read_text("utf-8", "ignore")}
    assert readers == {"overnight.py", "overnight_strip.py", "market.py"}   # market.py: contract


def test_a_failed_fetch_publishes_nothing_and_is_tried_again(bus, feed):
    st = {}
    feed.down = {"/ES"}
    assert ov.refresh(bus, st, now=_ct(2026, 12, 10, 3, 1, 40)) is False
    assert _view(bus) is None
    feed.down = set()
    assert ov.refresh(bus, st, now=_ct(2026, 12, 10, 3, 3)) is True


def test_a_stock_with_no_close_is_left_out_and_asked_again(bus, feed):
    st = {}
    feed.down = {"SPY"}
    ov.refresh(bus, st, now=_ct(2026, 12, 10, 3, 1, 40))
    assert [m["symbol"] for m in _view(bus)["moves"]] == ["/ES", "QQQ"]
    feed.down = set()
    ov.refresh(bus, st, now=_ct(2026, 12, 10, 3, 6, 40))
    assert [m["symbol"] for m in _view(bus)["moves"]] == ["/ES", "SPY", "QQQ"]


def test_the_reading_is_taken_down_at_the_open(bus, feed):
    st = {}
    ov.refresh(bus, st, now=_ct(2026, 12, 10, 3, 1, 40))
    assert ov.refresh(bus, st, now=_ct(2026, 12, 10, 8, 30)) is True
    assert _view(bus)["active"] is False
    n = len(feed.asked)
    assert ov.refresh(bus, st, now=_ct(2026, 12, 10, 8, 31)) is False     # once
    assert len(feed.asked) == n


def test_a_restart_after_the_open_takes_down_what_the_old_process_left(bus, feed):
    ov.refresh(bus, {}, now=_ct(2026, 12, 10, 3, 1, 40))
    ov.refresh(bus, {}, now=_ct(2026, 12, 10, 9, 0))
    assert _view(bus)["active"] is False


def test_switched_off_nothing_is_fetched_and_the_reading_is_taken_down(bus, feed, monkeypatch):
    st = {}
    ov.refresh(bus, st, now=_ct(2026, 12, 10, 3, 1, 40))
    n = len(feed.asked)
    monkeypatch.setattr(ov.oc, "load", lambda: {**oc.DEFAULTS, "enabled": False})
    ov.refresh(bus, st, now=_ct(2026, 12, 10, 3, 2))
    assert _view(bus)["active"] is False and len(feed.asked) == n


def test_a_fault_is_counted_and_never_raised(bus, monkeypatch):
    seen = []
    monkeypatch.setattr(ov._degrade, "degraded", lambda area, **k: seen.append(area))
    monkeypatch.setattr(ov.oc, "load", lambda: 1 / 0)
    assert ov.refresh(bus, {}, now=_ct(2026, 12, 10, 3, 0)) is False
    assert seen == ["market.overnight"]
