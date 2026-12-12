"""The bar source and the frozen snapshot every run is measured on."""
import datetime
import os

import pandas as pd
import pytest

from research.patterns import bars

TODAY = datetime.date(2026, 12, 12)
JAN3, JAN4 = 1704240000000, 1704326400000      # 2024-01-03 and 2024-01-04, UTC ms


def candle(ms, close=1.0, **kw):
    return {"datetime": ms, "open": 2, "high": 3, "low": 1, "close": close,
            "volume": 10, **kw}


class FakeSource:
    NAME = "fake"
    SURVIVORSHIP_FREE = False
    ADJUSTED = "split"

    def __init__(self, frames):
        self.frames = frames

    def fetch(self, symbol, years):
        f = self.frames.get(symbol)
        if f is None or isinstance(f, list):
            return f
        return [{"datetime": int(d.value // 10**6), **row}
                for d, row in zip(f.index, f.to_dict("records"))]


class FakeResponse:
    def __init__(self, body):
        self.body = body

    def json(self):
        return self.body


def test_to_frame_sorts_and_keeps_the_last_duplicate():
    f = bars.to_frame([candle(JAN4, 2), candle(JAN3, 1), candle(JAN4, 9)])
    assert list(f.columns) == list(bars.COLUMNS) and f.index.name == "date"
    assert f.index.is_monotonic_increasing and f.index.is_unique and len(f) == 2
    assert f["close"].iloc[-1] == 9.0
    assert (f.dtypes == "float64").all()


def test_to_frame_dates_are_the_session_whatever_hour_schwab_stamps():
    # Schwab stamps a daily candle at 05:00 or 06:00 UTC (midnight Central).
    f = bars.to_frame([candle(JAN3 + 6 * 3600_000)])
    assert f.index[0] == pd.Timestamp("2024-01-03")


def test_to_frame_refuses_candles_missing_a_column():
    assert bars.to_frame([{"datetime": JAN3, "close": 1}]) is None


def test_to_frame_drops_a_bar_with_an_unusable_price():
    f = bars.to_frame([candle(JAN3, 5), candle(JAN4, None)])
    assert f.index.tolist() == [pd.Timestamp("2024-01-03")]


def test_suspect_splits_flags_a_one_day_halving(make_bars):
    f = make_bars(400)
    f.iloc[200:, :4] *= 0.5
    assert bars.suspect_splits(f, 45.0) == [f.index[200]]
    assert bars.suspect_splits(make_bars(400), 45.0) == []


def test_build_snapshot_drops_and_explains(make_bars, cfg):
    split = make_bars(400, seed=2)
    split.iloc[200:, :4] *= 0.1
    src = FakeSource({"AAA": make_bars(400, seed=1), "BBB": make_bars(100),
                      "CCC": split, "DDD": None,
                      "EEE": [{"datetime": JAN3, "close": 1}]})
    bs = bars.build_snapshot(src, ["AAA", "BBB", "CCC", "DDD", "EEE"], cfg, TODAY)
    assert list(bs.bars) == ["AAA"]
    assert bs.meta["dropped"] == {"BBB": "too_short", "CCC": "suspect_split",
                                  "DDD": "no_data", "EEE": "bad_columns"}
    assert bs.meta["symbols_requested"] == 5 and bs.meta["symbols_returned"] == 1
    assert bs.meta["survivorship_free"] is False and bs.meta["source"] == "fake"
    assert bs.meta["fetched"] == "2026-12-12" and bs.meta["adjusted"] == "split"
    assert bs.meta["first"] == {"AAA": "2021-01-04"}


def test_todays_unfinished_bar_is_not_kept(make_bars, cfg):
    f = make_bars(400)
    last = f.index[-1].date()
    bs = bars.build_snapshot(FakeSource({"AAA": f}), ["AAA"], cfg, last)
    assert bs.bars["AAA"].index[-1] == f.index[-2]


def test_older_bars_are_kept_only_as_warm_up(make_bars, cfg):
    f = make_bars(1800)                                   # from 2021-01-04
    today = f.index[-1].date() + datetime.timedelta(days=1)
    asked = []

    class Source(FakeSource):
        def fetch(self, symbol, years):
            asked.append(years)
            return super().fetch(symbol, years)

    bs = bars.build_snapshot(Source({"AAA": f}), ["AAA"], cfg, today)
    start = pd.Timestamp(today) - pd.DateOffset(years=cfg["data"]["years"])
    assert bs.meta["trade_start"] == start.date().isoformat()
    kept = bs.bars["AAA"].index
    assert (kept < start).sum() == cfg["data"]["warmup_bars"]
    assert (kept >= start).sum() == (f.index >= start).sum()
    assert asked == [7], "five traded years and 300 bars do not fit in six"


def test_a_jump_older_than_the_warm_up_does_not_drop_a_stock(make_bars, cfg):
    f = make_bars(1800)
    f.iloc[:50, :4] *= 10
    today = f.index[-1].date() + datetime.timedelta(days=1)
    bs = bars.build_snapshot(FakeSource({"AAA": f}), ["AAA"], cfg, today)
    assert bs.meta["dropped"] == {}


def long_stock(make_bars):
    return make_bars(3400, start="2014-01-01")             # to January 2027


def test_the_sealed_window_holds_nothing_after_its_end(make_bars, cfg):
    f, asked = long_stock(make_bars), []

    class Source(FakeSource):
        def fetch(self, symbol, years):
            asked.append(years)
            return super().fetch(symbol, years)
    bs = bars.build_snapshot(Source({"AAA": f}), ["AAA"], cfg, TODAY, window="sealed")
    kept, start = bs.bars["AAA"].index, pd.Timestamp("2016-12-12")
    assert kept[-1] == pd.Timestamp("2021-12-10"), "the last session on or before the end"
    assert (kept < start).sum() == cfg["data"]["warmup_bars"]
    assert (bs.meta["window"], bs.meta["trade_start"], bs.meta["trade_end"]) == (
        "sealed", "2016-12-12", "2021-12-11")
    assert asked == [12], "ten years back to the start, and two for the warm-up"


def test_the_recent_window_is_marked_and_has_its_own_key(make_bars, cfg):
    f = long_stock(make_bars)
    recent, sealed = (bars.build_snapshot(FakeSource({"AAA": f}), ["AAA"], cfg, TODAY, window=w)
                      for w in ("recent", "sealed"))
    assert recent.meta["window"] == "recent" and recent.meta["trade_end"] is None
    assert recent.meta["key"] != sealed.meta["key"]
    assert recent.bars["AAA"].index[-1] == pd.Timestamp("2026-12-11")


def test_an_ordinary_run_never_picks_the_sealed_file(tmp_path, make_bars, cfg):
    src = FakeSource({"AAA": long_stock(make_bars)})
    recent = bars.save_snapshot(bars.build_snapshot(src, ["AAA"], cfg, TODAY), tmp_path)
    assert bars.latest_snapshot(tmp_path, "sealed") is None
    sealed = bars.save_snapshot(bars.build_snapshot(
        src, ["AAA"], cfg, TODAY + datetime.timedelta(days=9), window="sealed"), tmp_path)
    assert bars.latest_snapshot(tmp_path) == recent
    assert bars.latest_snapshot(tmp_path, "sealed") == sealed


def test_a_snapshot_from_trial_1_is_a_recent_one(tmp_path):
    (tmp_path / "bars-93ee00a6b40d510a-2026-12-12.pkl").write_bytes(b"")
    assert bars.latest_snapshot(tmp_path).name == "bars-93ee00a6b40d510a-2026-12-12.pkl"
    assert bars.latest_snapshot(tmp_path, "sealed") is None


def test_snapshot_round_trips_and_key_ignores_order(tmp_path, make_bars, cfg):
    bs = bars.build_snapshot(FakeSource({"AAA": make_bars(400)}), ["AAA"], cfg, TODAY)
    path = bars.save_snapshot(bs, tmp_path / "made")
    back = bars.load_snapshot(path)
    pd.testing.assert_frame_equal(back.bars["AAA"], bs.bars["AAA"])
    assert back.meta == bs.meta
    assert bars.latest_snapshot(tmp_path / "made") == path
    assert bars.latest_snapshot(tmp_path / "nowhere") is None
    key = bars.snapshot_key
    assert key(["A", "B"], 5, 300, "x") == key(["B", "A"], 5, 300, "x")
    assert key(["A", "B"], 5, 300, "x") != key(["A", "B"], 6, 300, "x")
    assert key(["A", "B"], 5, 300, "x") != key(["A", "B"], 5, 301, "x")


def test_the_later_of_two_fetches_on_one_day_is_the_latest(tmp_path):
    for name, when in (("bars-ff-2026-12-12.pkl", 1000), ("bars-aa-2026-12-12.pkl", 2000)):
        (tmp_path / name).write_bytes(b"")
        os.utime(tmp_path / name, (when, when))
    assert bars.latest_snapshot(tmp_path).name == "bars-aa-2026-12-12.pkl"


def test_a_refetch_on_another_day_does_not_overwrite_the_snapshot(tmp_path, make_bars, cfg):
    src = FakeSource({"AAA": make_bars(400)})
    one = bars.save_snapshot(bars.build_snapshot(src, ["AAA"], cfg, TODAY), tmp_path)
    two = bars.save_snapshot(bars.build_snapshot(
        src, ["AAA"], cfg, TODAY + datetime.timedelta(days=1)), tmp_path)
    assert one != two and one.exists()
    assert bars.latest_snapshot(tmp_path) == two


def test_schwab_source_makes_the_documented_request():
    seen = {}

    def get(url, params, timeout):
        seen.update(url=url, params=params)
        return FakeResponse({"data": {"candles": [candle(JAN3), candle(JAN4)]}})

    out = bars.SchwabBars(get=get).fetch("SPY", 5)
    assert seen["url"].endswith("/pricehistory")
    assert seen["params"] == {"symbol": "SPY", "periodType": "year", "period": 5,
                              "frequencyType": "daily", "frequency": 1}
    assert len(out) == 2


@pytest.mark.parametrize("years, period", [(1, 1), (4, 5), (5, 5), (7, 10), (20, 20), (25, 20)])
def test_schwab_is_asked_for_a_length_it_serves(years, period):
    seen = {}

    def get(url, params, timeout):
        seen.update(params)
        return FakeResponse({"candles": [candle(JAN3)]})
    bars.SchwabBars(get=get).fetch("SPY", years)
    assert seen["period"] == period


def test_schwab_source_answers_none_when_the_proxy_fails():
    def get(url, params, timeout):
        raise OSError("down")
    assert bars.SchwabBars(get=get).fetch("SPY", 5) is None
