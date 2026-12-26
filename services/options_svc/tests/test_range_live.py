"""The live range forecast (``range_live``): made from closed bars only, equal
to what the nightly row builder would have fitted and predicted for the same
moment, kept write-once, and scored once the session is complete.
Design: docs/plans/2026-12-26-range-forecast-live-design.md.
"""
import datetime as dt

import pytest

from services.options_svc import range_forecast as rf
from services.options_svc import range_live as live
from services.options_svc import scalp_store
from shared import market_calendar as mc
from shared import model_health_config

from services.options_svc.tests.test_range_forecast import seed, trading_days


class Bus:
    def __init__(self):
        self.sets = []

    def cache_set(self, key, payload, **kw):
        self.sets.append((key, payload))


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "scalp.db"
    scalp_store.connect(path).close()
    model_health_config.reset_cache()
    monkeypatch.setattr(model_health_config, "range_symbols", lambda: {"SPY": "$VIX"})
    monkeypatch.setattr(model_health_config, "range_volume_from", lambda: {})
    monkeypatch.setattr(model_health_config, "range_min_train_days", lambda: 10)
    monkeypatch.setattr(model_health_config, "bootstrap_draws", lambda: 100)
    return path


def at(day, hh, mm):
    return dt.datetime(day.year, day.month, day.day, hh, mm, tzinfo=mc.CT)


def cut_after(db, day, hh, mm):
    """Delete every bar of ``day`` that starts at or after hh:mm, as the store
    stands at that moment of a live session."""
    ts = int(at(day, hh, mm).timestamp())
    conn = scalp_store.connect(db)
    with conn:
        conn.execute("DELETE FROM bars WHERE ts >= ?", (ts,))
    conn.close()


def test_the_live_forecast_is_the_nightly_fit_for_the_same_moment(db):
    days = trading_days(20)
    seed(db, days, seed_=4)
    last = days[-1]
    # What the nightly builder makes of the COMPLETE day, on the live grid.
    s, v = rf.sessions("SPY", db), rf.sessions("$VIX", db)
    full = rf.rows(s, v, s, [30, 60, 0], first=545)
    want = {r.horizon: r for r in full if r.day == last.isoformat() and r.t_min == 605}
    earlier = [r for r in full if r.day < last.isoformat()]

    cut_after(db, last, 10, 10)             # the 10:05 bar is still forming
    got = live.build(at(last, 10, 6), db)["symbols"]["SPY"]
    assert got["t_min"] == 605
    assert [h["horizon"] for h in got["horizons"]] == [30, 60, 0]
    for h in got["horizons"]:
        mine = [r for r in earlier if r.horizon == h["horizon"]]
        assert h["q"] == rf.fit_predict(mine, want[h["horizon"]].inputs)
        assert h["low"] < h["mid"] < h["high"]
        assert h["minutes"] == (295 if h["horizon"] == 0 else h["horizon"])


def test_a_bar_still_forming_is_never_read(db):
    days = trading_days(20)
    seed(db, days, seed_=4)
    last = days[-1]
    cut_after(db, last, 10, 10)
    a = live.build(at(last, 10, 6), db)
    # The forming 10:05 bar is rewritten; the forecast must not move.
    ts = int(at(last, 10, 5).timestamp())
    scalp_store.upsert_bars([("SPY", 5, ts, 500.0, 900.0, 1.0, 700.0, 9e9)], db_path=db)
    b = live.build(at(last, 10, 6), db)
    assert a["symbols"] == b["symbols"]


def test_stale_bars_make_no_forecast(db):
    days = trading_days(20)
    seed(db, days)
    last = days[-1]
    cut_after(db, last, 10, 5)
    assert live.build(at(last, 10, 6), db) is not None
    assert live.build(at(last, 10, 40), db) is None        # newest bar 35 minutes old


def test_a_gap_in_todays_bars_ends_the_run(db):
    days = trading_days(20)
    seed(db, days)
    last = days[-1]
    cut_after(db, last, 10, 5)
    conn = scalp_store.connect(db)
    with conn:
        conn.execute("DELETE FROM bars WHERE symbol = 'SPY' AND ts = ?",
                     (int(at(last, 8, 40).timestamp()),))
    conn.close()
    assert len(live.closed_bars("SPY", last, at(last, 10, 6).timestamp(), db)) == 2
    assert live.build(at(last, 10, 6), db) is None


def test_no_forecast_early_in_the_session_or_off_a_trading_day(db):
    days = trading_days(20)
    seed(db, days)
    last = days[-1]
    cut_after(db, last, 8, 50)
    assert live.build(at(last, 8, 51), db) is None          # four closed bars
    saturday = last + dt.timedelta(days=(5 - last.weekday()) % 7 or 7)
    assert live.build(at(saturday, 10, 6), db) is None


def test_too_little_history_makes_no_forecast(db, monkeypatch):
    days = trading_days(20)
    seed(db, days)
    monkeypatch.setattr(model_health_config, "range_min_train_days", lambda: 40)
    cut_after(db, days[-1], 10, 5)
    assert live.build(at(days[-1], 10, 6), db) is None


def test_run_publishes_and_keeps_the_first_word(db):
    days = trading_days(20)
    seed(db, days, seed_=2)
    last = days[-1]
    cut_after(db, last, 10, 5)
    bus = Bus()
    payload = live.run(bus, at(last, 10, 6), db)
    assert bus.sets == [(live.VIEW, payload)]
    stored = scalp_store.range_live_all(db)
    assert [(d, t, s, h) for d, t, s, h, _ in stored] == [
        (last.isoformat(), 605, "SPY", 0), (last.isoformat(), 605, "SPY", 30),
        (last.isoformat(), 605, "SPY", 60)]
    # A second run in the same slot changes nothing already stored.
    scalp_store.upsert_bars([("SPY", 5, int(at(last, 9, 55).timestamp()),
                              100.0, 180.0, 60.0, 150.0, 5.0)], db_path=db)
    live.run(bus, at(last, 10, 7), db)
    assert scalp_store.range_live_all(db) == stored


def test_run_is_silent_when_switched_off_and_never_raises(db, monkeypatch):
    days = trading_days(20)
    seed(db, days)
    cut_after(db, days[-1], 10, 5)
    monkeypatch.setattr(model_health_config, "range_live_enabled", lambda: False)
    bus = Bus()
    assert live.run(bus, at(days[-1], 10, 6), db) is None and not bus.sets
    monkeypatch.setattr(model_health_config, "range_live_enabled", lambda: True)
    monkeypatch.setattr(live, "build", lambda *a, **k: 1 / 0)
    assert live.run(bus, at(days[-1], 10, 6), db) is None and not bus.sets


def test_evaluate_scores_what_was_said_once_the_day_is_complete(db):
    days = trading_days(22)
    seed(db, days, seed_=6)
    said = {}
    # Two live days: replay each from a copy of the store cut at 10:05.
    for day in days[-2:]:
        bars = {sym: scalp_store.bars(sym, 5, int(at(day, 10, 5).timestamp()), 2 ** 40,
                                      db_path=db) for sym in ("SPY", "$VIX")}
        cut_after(db, day, 10, 5)
        payload = live.run(Bus(), at(day, 10, 6), db)
        said[day.isoformat()] = payload["symbols"]["SPY"]
        scalp_store.upsert_bars([(sym, 5, *b) for sym, rows in bars.items() for b in rows],
                                db_path=db)
    out = live.evaluate(db)
    assert set(out) == {("SPY", 30), ("SPY", 60), ("SPY", 0)}
    e = out[("SPY", 30)]
    assert e["days"] == 2 and e["rows"] == 2
    # The loss is the pinball loss of the stored percentiles against the range
    # the complete session then showed.
    s = rf.sessions("SPY", db)
    total = 0.0
    for day, entry in said.items():
        k = (605 - 510) // 5
        y = rf.realised(s[day].bars, k, 30, 390, 1e-8)
        q = next(h["q"]["forecast"] for h in entry["horizons"] if h["horizon"] == 30)
        total += rf._row_loss(q, y)
    assert e["loss"] == pytest.approx(total / 2)


def test_a_day_still_running_is_not_scored(db):
    days = trading_days(20)
    seed(db, days)
    cut_after(db, days[-1], 10, 5)
    live.run(Bus(), at(days[-1], 10, 6), db)
    assert live.evaluate(db) == {}


def test_model_health_carries_the_live_score_beside_the_nightly_one(db):
    from services.options_svc import model_health

    days = trading_days(22)
    seed(db, days, seed_=6)
    day = days[-1]
    later = {sym: scalp_store.bars(sym, 5, int(at(day, 10, 5).timestamp()), 2 ** 40,
                                   db_path=db) for sym in ("SPY", "$VIX")}
    cut_after(db, day, 10, 5)
    live.run(Bus(), at(day, 10, 6), db)
    scalp_store.upsert_bars([(sym, 5, *b) for sym, rows in later.items() for b in rows],
                            db_path=db)
    entries = model_health.range_entries(db)
    said = {e["horizon"]: e["live"] for e in entries}
    assert said[30]["days"] == 1 and said[30]["verdict_implied"] == "too_few_days"
    assert "Said live" in model_health.report_markdown(
        {"models": [], "range": entries, "data_date": None})


def test_model_health_has_no_live_score_before_anything_was_said(db):
    from services.options_svc import model_health

    seed(db, trading_days(14))
    assert all(e["live"] is None for e in model_health.range_entries(db))


def test_the_view_carries_finished_sentences_for_the_reports(db):
    days = trading_days(20)
    seed(db, days, seed_=4)
    cut_after(db, days[-1], 10, 5)
    payload = live.build(at(days[-1], 10, 6), db)
    rest = next(h for h in payload["symbols"]["SPY"]["horizons"] if h["horizon"] == 0)
    assert payload["statements"] == [
        live.UNDER_TEST,
        f"The S&P 500 fund (SPY) is likely to travel about {rest['mid']:,.2f} points from "
        f"high to low over the rest of the session, most probably between "
        f"{rest['low']:,.2f} and {rest['high']:,.2f}, where the volatility index implies "
        f"about {rest['implied_mid']:,.2f} (forecast from the bars closed by 10:05 Central)."]


def test_statements_fall_back_to_the_longest_horizon_and_a_bare_symbol():
    entry = {"t_min": 845, "horizons": [
        {"horizon": 30, "minutes": 30, "low": 1.0, "mid": 2.0, "high": 3.0, "implied_mid": 2.5},
        {"horizon": 60, "minutes": 60, "low": 2.0, "mid": 3.0, "high": 4.0, "implied_mid": 3.5}]}
    out = live.statements({"$RUT": entry})
    assert out[1].startswith("RUT is likely to travel about 3.00 points from high to low "
                             "over the next 60 minutes")
    assert out[1].endswith("(forecast from the bars closed by 14:05 Central).")
    assert live.statements({"SPY": {"t_min": 600, "horizons": []}}) == []
