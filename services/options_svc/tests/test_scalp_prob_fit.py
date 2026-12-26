"""The fit of the Opening Scalp's weighted chance (scalp_prob_fit).

The fit tests build ``Row``s directly (no store): a factor drawn at random, the
label drawn from a known logistic model, so the weight the fit should find is
known before it runs. The store tests (``training_rows``, ``refit``) seed a
``tmp_path`` store with hand-built 5-minute bars, rebuild the two studies on it
and read the outcomes back, as ``scalp_intraday_study``'s own tests do.
"""
import datetime as dt
import json
import math
import random
import sqlite3
from collections import defaultdict
from zoneinfo import ZoneInfo

import pytest

from services import _degrade
from services.options_svc import (
    scalp_intraday_study, scalp_prob, scalp_prob_fit, scalp_store, scalp_study)
from services.options_svc.scalp_prob_fit import Row
from shared import market_calendar as mc
from shared import scalp_config
from shared import symbols as _symbols

CT = ZoneInfo("America/Chicago")
PRICES = {"$SPX": 5000.0, "SPY": 500.0, "QQQ": 400.0}
SLOTS = scalp_config.intraday_slots(None)


def trading_days(n, start=dt.date(2026, 2, 2)):
    out, d = [], start
    while len(out) < n:
        if mc.is_trading_day(d):
            out.append(d)
        d += dt.timedelta(days=1)
    return out


def sigmoid(z):
    return 1.0 / (1.0 + math.exp(-z))


def priors():
    return scalp_config.prob_priors()


def prior_sd():
    return scalp_config.prob_prior_sd()


def row(day, factors, win, symbol="SPY", role="long_with", kind="morning",
        slot="08:36", weight=1.0):
    return Row(kind=kind, day=day.isoformat() if isinstance(day, dt.date) else day,
               slot=slot, symbol=symbol, role=role, win=win, weight=weight,
               factors=dict(factors))


def planted(days, weight, seed, per_day=1, kind="morning", role="long_with",
            name="slope_5", symbol="SPY"):
    """Rows whose ``name`` is U(-1, 1) and whose label is drawn from
    sigmoid(weight * x); ``per_day`` independent rows a day, each weighing
    1 / per_day."""
    rng = random.Random(seed)
    out = []
    for d in days:
        for i in range(per_day):
            x = rng.uniform(-1.0, 1.0)
            win = 1 if rng.random() < sigmoid(weight * x) else 0
            slot = SLOTS[i % len(SLOTS)] if kind == "intraday" else "08:36"
            out.append(row(d, {name: x}, win, symbol=symbol, role=role, kind=kind,
                           slot=slot, weight=1.0 / per_day))
    return out


# ── the fit ──────────────────────────────────────────────────────────────────
def test_fit_recovers_a_planted_weight():
    # 200 days x 1 symbol, 21 independent slots a day (each 1/21 of its day, so
    # the evidence is still 200 days'). U(-1, 1) has an interquartile range of
    # about 1, so a scaled unit is about one raw unit and the weight is ~1.2.
    rows = planted(trading_days(200), 1.2, seed=11, per_day=21, kind="intraday")
    model = scalp_prob_fit.fit(rows, "long_with", "intraday", priors(), prior_sd())
    assert model.weights["slope_5"] == pytest.approx(1.2, abs=0.25)
    assert model.n_days == 200
    assert model.days["slope_5"] == 200
    assert set(model.intercepts) == {"SPY"}


def test_fit_recovers_a_planted_weight_across_seeds():
    # The tolerance is not a lucky seed: twenty seeds all land inside it.
    days = trading_days(200)
    for seed in range(20):
        rows = planted(days, 1.2, seed=seed, per_day=21, kind="intraday")
        model = scalp_prob_fit.fit(rows, "long_with", "intraday", priors(), prior_sd())
        assert abs(model.weights["slope_5"] - 1.2) < 0.25, seed


def test_tight_prior_holds_a_thin_source():
    # 200 days of slope_5; netprem read on five of them only, planted at 2.0.
    days = trading_days(200)
    rng = random.Random(5)
    thin = {days[i]: v for i, v in zip((20, 60, 100, 140, 180),
                                       (-0.8, -0.4, 0.4, 0.6, 0.8))}
    rows = []
    for d in days:
        x = rng.uniform(-1.0, 1.0)
        n = thin.get(d)
        z = 1.2 * x + (2.0 * n if n is not None else 0.0)
        win = 1 if rng.random() < sigmoid(z) else 0
        rows.append(row(d, {"slope_5": x, "netprem": n}, win))
    model = scalp_prob_fit.fit(rows, "long_with", "morning", priors(), prior_sd())
    assert model.weights["netprem"] == pytest.approx(0.10, abs=0.05)
    assert model.days["netprem"] == 5
    assert model.days["slope_5"] == 200


def test_data_share_marks_a_thin_source_assumed_however_many_days():
    # 180 days of slope_5 (wide prior) and netprem (tight prior) read on 120 of
    # them, both with a real effect. The day count says netprem is well read;
    # its precision is still mostly the prior's, so it is assumed. slope_5's
    # history decides it.
    days = trading_days(180)
    rng = random.Random(21)
    rows = []
    for i, d in enumerate(days):
        x = rng.uniform(-1.0, 1.0)
        n = rng.uniform(-1.0, 1.0) if i >= 60 else None
        z = 1.2 * x + (0.8 * n if n is not None else 0.0)
        win = 1 if rng.random() < sigmoid(z) else 0
        rows.append(row(d, {"slope_5": x, "netprem": n}, win))
    model = scalp_prob_fit.fit(rows, "long_with", "morning", priors(), prior_sd())
    assert model.days["netprem"] == 120 and model.days["slope_5"] == 180
    assert model.weights["netprem"] == pytest.approx(0.10, abs=0.1)   # near its prior
    assert model.data_share["netprem"] < 0.3
    assert model.data_share["slope_5"] > 0.9
    # a factor no row reads is all prior
    assert model.days["room"] == 0 and model.data_share["room"] == 0.0
    assert set(model.data_share) == set(model.weights)
    assert all(math.isfinite(v) and 0.0 <= v <= 1.0 for v in model.data_share.values())
    # ...and the page reads it that way through the stored body
    body = {"weights": model.weights, "intercepts": model.intercepts,
            "scaling": model.scaling, "days": model.days, "n_days": model.n_days,
            "data_share": model.data_share}
    m = scalp_prob._model("morning", "long_with", body)
    p, pushes = scalp_prob_fit.predict(m, "SPY", {"slope_5": 0.5, "netprem": 0.5})
    by = {q["factor"]: q for q in scalp_prob._pushes(m, p, pushes, {})}
    assert by["netprem"]["assumed"] is True and by["netprem"]["days"] == 120
    assert by["slope_5"]["assumed"] is False and by["slope_5"]["days"] == 180


def test_data_share_is_the_data_hessian_over_the_posterior_precision():
    rows = planted(trading_days(40), 1.0, seed=8)
    model = scalp_prob_fit.fit(rows, "long_with", "morning", priors(), prior_sd())
    scale = model.scaling["slope_5"]
    h = 0.0
    for r in rows:
        p, _ = scalp_prob_fit.predict(model, r.symbol, r.factors)
        h += r.weight * p * (1 - p) * (r.factors["slope_5"] / scale) ** 2
    prec = 1.0 / prior_sd()["wide"] ** 2
    assert model.data_share["slope_5"] == pytest.approx(h / (h + prec), rel=1e-6)


def test_against_role_prior_is_negated():
    # No row carries room: its weight is its prior, negated for a trade against
    # the move, and the data's factor is still fitted.
    rows = planted(trading_days(60), 1.0, seed=3, role="long_against")
    model = scalp_prob_fit.fit(rows, "long_against", "morning", priors(), prior_sd())
    assert model.weights["room"] == pytest.approx(-0.15, abs=1e-9)
    assert model.days["room"] == 0
    with_move = scalp_prob_fit.fit(
        [row(r.day, r.factors, r.win, role="long_with") for r in rows],
        "long_with", "morning", priors(), prior_sd())
    assert with_move.weights["room"] == pytest.approx(0.15, abs=1e-9)


def test_fit_only_reads_its_own_role_and_kind():
    rows = planted(trading_days(60), 1.0, seed=4)
    other = [row(r.day, r.factors, 1 - r.win, role="credit_with") for r in rows]
    alone = scalp_prob_fit.fit(rows, "long_with", "morning", priors(), prior_sd())
    mixed = scalp_prob_fit.fit(rows + other, "long_with", "morning", priors(), prior_sd())
    assert mixed.weights == pytest.approx(alone.weights)
    assert mixed.intercepts == pytest.approx(alone.intercepts)


def test_each_symbol_day_counts_once():
    # Day X's row has no slope_5 reading (a gap), so repeating it 21 times leaves
    # the scaling as it was; what differs is only how much day X weighs.
    days = trading_days(61)
    base = planted(days[:60], 1.0, seed=9)
    special = {"slope_5": None, "block:midday": 1.0, "block:afternoon": 0.0}

    def model_with(copies, weight):
        rows = base + [row(days[60], special, 1, weight=weight) for _ in range(copies)]
        return scalp_prob_fit.fit(rows, "long_with", "morning", priors(), prior_sd())

    one = model_with(1, 1.0)
    split = model_with(21, 1.0 / 21)
    counted = model_with(21, 1.0)           # the day counted 21 times
    for name in one.weights:
        assert split.weights[name] == pytest.approx(one.weights[name], abs=1e-6)
    assert split.intercepts["SPY"] == pytest.approx(one.intercepts["SPY"], abs=1e-6)
    assert split.n_days == one.n_days == 61
    # ...and the test can tell: a day counted 21 times moves the fit.
    assert abs(counted.weights["block:midday"] - one.weights["block:midday"]) > 0.1


def test_fit_with_no_rows_is_empty():
    model = scalp_prob_fit.fit([], "long_with", "morning", priors(), prior_sd())
    assert model.weights == {} and model.intercepts == {} and model.n_days == 0


def test_predict_is_the_intercept_plus_each_push():
    rows = planted(trading_days(80), 1.5, seed=2)
    model = scalp_prob_fit.fit(rows, "long_with", "morning", priors(), prior_sd())
    p, pushes = scalp_prob_fit.predict(model, "SPY", {"slope_5": 0.5, "room": None})
    scale = model.scaling["slope_5"]
    assert pushes["slope_5"] == pytest.approx(model.weights["slope_5"] * 0.5 / scale)
    assert pushes["room"] == 0.0                     # a gap pushes nothing
    z = model.intercepts["SPY"] + sum(pushes.values())
    assert p == pytest.approx(sigmoid(z))
    # An unknown symbol has the prior intercept, 0.
    p2, _ = scalp_prob_fit.predict(model, "IWM", {"slope_5": 0.5})
    assert p2 == pytest.approx(sigmoid(sum(pushes.values())))


# ── the walk-forward check ───────────────────────────────────────────────────
def _week(day):
    return dt.date.fromisoformat(day).isocalendar()[:2]


def test_walk_forward_never_scores_a_fitted_week(monkeypatch):
    rows = planted(trading_days(60), 2.0, seed=1) + planted(
        trading_days(60), 2.0, seed=8, symbol="QQQ")
    weeks = sorted({_week(r.day) for r in rows})
    scored = weeks[scalp_config.prob_min_train_weeks():]
    real_fit = scalp_prob_fit.fit
    seen = []

    def spy(train, *args, **kwargs):
        seen.append({r.day for r in train})
        return real_fit(train, *args, **kwargs)

    monkeypatch.setattr(scalp_prob_fit, "fit", spy)
    out = scalp_prob_fit.walk_forward(rows, "long_with", "morning", priors(), prior_sd())
    assert out["weeks"] == len(scored) == len(seen) > 0
    for week, train_days in zip(scored, seen):
        first = min(r.day for r in rows if _week(r.day) == week)
        assert max(train_days) < first
        assert all(_week(d) < week for d in train_days)


def test_walk_forward_needs_min_train_weeks():
    rows = planted(trading_days(24), 2.0, seed=1)          # five weeks
    assert len({_week(r.day) for r in rows}) == 5
    out = scalp_prob_fit.walk_forward(rows, "long_with", "morning", priors(), prior_sd())
    assert out["weeks"] == 0
    assert out["beats_usual"] is False
    assert out["brier"] is None and out["brier_usual"] is None


def test_walk_forward_beats_the_usual_rate_on_a_real_signal():
    rows = planted(trading_days(100), 3.0, seed=6)
    out = scalp_prob_fit.walk_forward(rows, "long_with", "morning", priors(), prior_sd())
    weeks = len({_week(r.day) for r in rows})
    assert out["weeks"] == weeks - scalp_config.prob_min_train_weeks() > 0
    assert out["brier"] < out["brier_usual"]
    assert out["beats_usual"] is True
    assert len(out["calibration"]) == 10
    assert sum(c[4] for c in out["calibration"]) > 0
    for lo, hi, mean_p, rate, n in out["calibration"]:
        if n:
            assert lo <= mean_p <= hi and 0.0 <= rate <= 1.0


def test_walk_forward_usual_rate_is_the_earlier_days_share(monkeypatch):
    # A factor with no data: the fit's chance is its intercept alone. The usual
    # rate is the share of wins on EARLIER days; the first day has none and is
    # left out of both sums.
    days = trading_days(50)
    rows = [row(d, {}, 1 if i % 2 else 0) for i, d in enumerate(days)]
    n_weeks = len({_week(r.day) for r in rows})
    monkeypatch.setattr(scalp_config, "prob_min_train_weeks", lambda: n_weeks - 1)
    out = scalp_prob_fit.walk_forward(rows, "long_with", "morning", priors(), prior_sd())
    assert out["weeks"] == 1
    last = [r for r in rows if _week(r.day) == _week(rows[-1].day)]
    want = 0.0
    for r in last:
        earlier = [x.win for x in rows if x.day < r.day]
        usual = sum(earlier) / len(earlier)
        want += (usual - r.win) ** 2
    assert out["brier_usual"] == pytest.approx(want / len(last))


def test_walk_forward_usual_rate_never_sees_its_own_day(monkeypatch):
    # Two slots of one block a day: the first always wins, the second always
    # loses. Over earlier days the share is exactly one half, so the usual
    # rate's Brier is 0.25; a rate that let the second slot see the first (same
    # day) would read above a half for it.
    days = trading_days(50)
    n_weeks = len({_week(d.isoformat()) for d in days})
    monkeypatch.setattr(scalp_config, "prob_min_train_weeks", lambda: n_weeks - 1)
    rows = []
    for d in days:
        rows.append(row(d, {}, 1, kind="intraday", slot="08:51", weight=0.5))
        rows.append(row(d, {}, 0, kind="intraday", slot="09:06", weight=0.5))
    out = scalp_prob_fit.walk_forward(rows, "long_with", "intraday", priors(), prior_sd())
    assert out["weeks"] == 1
    assert out["brier_usual"] == pytest.approx(0.25)


def test_walk_forward_usual_rate_is_per_block_for_intraday(monkeypatch):
    # Morning slots always win, afternoon slots always lose: the usual rate of a
    # block knows it, so the usual rate's Brier is 0 once each block has history.
    days = trading_days(50)
    n_weeks = len({_week(d.isoformat()) for d in days})
    monkeypatch.setattr(scalp_config, "prob_min_train_weeks", lambda: n_weeks - 1)
    rows = []
    for d in days:
        for slot in ("08:51", "13:51"):
            win = 1 if scalp_config.intraday_block(slot) == "morning" else 0
            rows.append(row(d, {}, win, kind="intraday", slot=slot, weight=0.5))
    out = scalp_prob_fit.walk_forward(rows, "long_with", "intraday", priors(), prior_sd())
    assert out["weeks"] == 1
    assert out["brier_usual"] == pytest.approx(0.0)


# ── the store: training rows and the refit ───────────────────────────────────
def ts(day, h, m=0):
    return int(dt.datetime(day.year, day.month, day.day, h, m, tzinfo=CT).timestamp())


def seed_day(db, day, seed=0, spx_last=(14, 55)):
    """Bars 08:30 .. 14:55 for the three symbols and a flat $VIX of 20; a seeded
    walk with an upward drift so every morning has a direction."""
    rng = random.Random(seed)
    rets = [0.002] + [rng.gauss(0.0003, 0.0015) for _ in range(77)]
    rows = []
    for sym, p0 in PRICES.items():
        price = p0
        for i, r in enumerate(rets):
            start = ts(day, 8, 30) + 300 * i
            o, c = price, price * (1 + r)
            h, lo = max(o, c) * 1.0004, min(o, c) * 0.9996
            price = c
            if sym == "$SPX" and start > ts(day, *spx_last):
                continue
            rows.append((sym, 5, start, o, h, lo, c, 0.0 if sym == "$SPX" else 1000.0))
    rows += [("$VIX", 5, ts(day, 8, 30) + 300 * i, 20.0, 20.0, 20.0, 20.0, 0.0)
             for i in range(78)]
    scalp_store.upsert_bars(rows, db_path=db)


@pytest.fixture(autouse=True)
def _no_big_ten(monkeypatch):
    monkeypatch.setattr(_symbols, "big10", lambda: ())


@pytest.fixture
def db(tmp_path):
    return tmp_path / "scalp.db"


def _studied(db, days, short=()):
    for i, d in enumerate(days):
        seed_day(db, d, seed=i, spx_last=(11, 55) if d in short else (14, 55))
    scalp_study.rebuild(db_path=db)
    scalp_intraday_study.rebuild(db_path=db)


def _copy_outcomes(db, src_day, dst_day):
    """Stale outcome rows for ``dst_day``: ``src_day``'s, re-dated (as a table
    built before a config change would hold)."""
    conn = sqlite3.connect(db)
    try:
        with conn:
            for table in ("outcomes", "intraday_outcomes"):
                cols = [c[1] for c in conn.execute(f"PRAGMA table_info({table})")]
                got = conn.execute(f"SELECT {', '.join(cols)} FROM {table} WHERE day = ?",
                                   (src_day.isoformat(),)).fetchall()
                at = cols.index("day")
                conn.executemany(
                    f"INSERT OR REPLACE INTO {table} ({', '.join(cols)}) "
                    f"VALUES ({', '.join('?' * len(cols))})",
                    [tuple(dst_day.isoformat() if i == at else v for i, v in enumerate(r))
                     for r in got])
    finally:
        conn.close()


def test_training_rows_skip_what_the_study_skips(db):
    days = trading_days(3, start=dt.date(2026, 9, 1))
    _studied(db, days, short={days[1]})
    _copy_outcomes(db, days[0], days[1])            # a stale table's rows
    for kind in ("morning", "intraday"):
        rows = scalp_prob_fit.training_rows(kind, db_path=db)
        got = {r.day for r in rows}
        assert days[1].isoformat() not in got, kind
        assert {days[0].isoformat(), days[2].isoformat()} <= got, kind


def test_training_rows_skip_slots_an_early_close_cuts(db, monkeypatch):
    days = trading_days(2, start=dt.date(2026, 9, 1))
    _studied(db, days)
    monkeypatch.setattr(scalp_config, "early_close_days", lambda: {days[0]})
    monkeypatch.setattr(scalp_config, "early_close_time", lambda: "12:00")
    rows = scalp_prob_fit.training_rows("intraday", db_path=db)
    half = {r.slot for r in rows if r.day == days[0].isoformat()}
    full = {r.slot for r in rows if r.day == days[1].isoformat()}
    assert half and max(half) <= "10:51"
    assert max(full) > "10:51"


def test_training_rows_are_the_labelled_outcomes_at_the_current_scale(db):
    days = trading_days(2, start=dt.date(2026, 9, 1))
    _studied(db, days)
    scale = scalp_study._scale_key(scalp_config.iv_scale())
    conn = sqlite3.connect(db)
    try:
        morning = conn.execute(
            "SELECT day, symbol, role, result FROM outcomes WHERE interval = 5 "
            "AND iv_scale = ? AND result != 'skip'", (scale,)).fetchall()
        intraday = conn.execute(
            "SELECT day, slot, symbol, role, result FROM intraday_outcomes "
            "WHERE iv_scale = ? AND result != 'skip'", (scale,)).fetchall()
    finally:
        conn.close()
    assert morning and intraday
    m_rows = scalp_prob_fit.training_rows("morning", db_path=db)
    assert sorted((r.day, r.symbol, r.role, r.win) for r in m_rows) == sorted(
        (d, s, ro, 1 if res == "win" else 0) for d, s, ro, res in morning)
    assert {r.slot for r in m_rows} == {"08:36"}
    i_rows = scalp_prob_fit.training_rows("intraday", db_path=db)
    assert sorted((r.day, r.slot, r.symbol, r.role, r.win) for r in i_rows) == sorted(
        (d, sl, s, ro, 1 if res == "win" else 0) for d, sl, s, ro, res in intraday)
    # Each symbol-day weighs one, per trade.
    total = defaultdict(float)
    for r in i_rows + m_rows:
        total[(r.kind, r.day, r.symbol, r.role)] += r.weight
    assert all(v == pytest.approx(1.0) for v in total.values())
    # The trend factors are read, the block indicators are set, and with no
    # source recorded every source factor is a gap.
    one = next(r for r in i_rows if r.slot == "13:51")
    assert one.factors["block:afternoon"] == 1.0
    assert any(one.factors.get(k) is not None for k in ("slope_5", "rsi_5"))
    assert all(one.factors[k] is None for k in
               ("room", "breadth_room", "flip_side", "netprem", "flow", "sentiment"))


def test_training_rows_read_the_recorded_snapshot_first(db):
    days = trading_days(2, start=dt.date(2026, 9, 1))
    _studied(db, days)
    d0, d1 = days[0].isoformat(), days[1].isoformat()

    def snap(call, put):
        return {"matrix": {}, "netprem": {"SPY": {"call": call, "put": put, "ts": 0}},
                "sentiment": None, "flow": None}

    # Day 0: a recorded reading AND a loaded source row: the reading wins.
    scalp_store.save_reading(d0, "08:36", "SPY", {"snapshot": snap(3.0, 1.0)}, db_path=db)
    # Day 1: only the loaded source row.
    scalp_store.save_prob_sources([("morning", d0, "08:36", "SPY", snap(1.0, 3.0)),
                                   ("morning", d1, "08:36", "SPY", snap(1.0, 3.0))],
                                  db_path=db)
    rows = scalp_prob_fit.training_rows("morning", db_path=db)
    by_day = {}
    for r in rows:
        if r.symbol == "SPY":
            by_day[r.day] = r.factors["netprem"]
    m0 = scalp_prob_fit.scalp_inputs.morning("SPY", days[0], 5, db_path=db)
    m1 = scalp_prob_fit.scalp_inputs.morning("SPY", days[1], 5, db_path=db)
    assert by_day[d0] == pytest.approx(0.5 * m0.direction)
    assert by_day[d1] == pytest.approx(-0.5 * m1.direction)
    assert all(r.factors["netprem"] is None for r in rows if r.symbol == "QQQ")


def test_training_rows_win_points_feed_the_room(db):
    # A wall far beyond the target in the call's direction: room / win points is
    # positive and capped, which needs the row's win points.
    days = trading_days(1, start=dt.date(2026, 9, 1))
    _studied(db, days)
    m = scalp_prob_fit.scalp_inputs.morning("SPY", days[0], 5, db_path=db)
    wall = m.entry_spot * (1 + 0.05 * m.direction)
    view = {"spot": m.entry_spot, "call_wall": wall if m.direction > 0 else None,
            "put_wall": wall if m.direction < 0 else None, "flip": None,
            "net_gex": 1.0e9, "walls_untrusted": False}
    scalp_store.save_reading(days[0].isoformat(), "08:36", "SPY",
                             {"snapshot": {"matrix": {"SPY": view}, "netprem": {},
                                           "sentiment": None, "flow": None}},
                             db_path=db)
    rows = [r for r in scalp_prob_fit.training_rows("morning", db_path=db)
            if r.symbol == "SPY"]
    assert rows and all(r.factors["room"] == pytest.approx(
        scalp_config.prob_room_cap()) for r in rows)


def test_refit_stores_eight_models_under_one_version_and_keeps_old(db):
    days = trading_days(3, start=dt.date(2026, 9, 1))
    _studied(db, days)
    now = dt.datetime(2026, 10, 24, 8, 0)
    first = scalp_prob_fit.refit(db_path=db, now=now)
    second = scalp_prob_fit.refit(db_path=db, now=now + dt.timedelta(days=7))
    assert (first["version"], second["version"]) == (1, 2)
    assert first["rows"]["morning"] > 0 and first["rows"]["intraday"] > 0
    assert first["seconds"] >= 0
    conn = sqlite3.connect(db)
    try:
        stored = conn.execute(
            "SELECT version, kind, role, fitted_at, json FROM prob_models").fetchall()
    finally:
        conn.close()
    keys = {(v, k, r) for v, k, r, _f, _j in stored}
    roles = ("long_with", "long_against", "credit_with", "credit_against")
    assert keys == {(v, k, r) for v in (1, 2) for k in ("morning", "intraday")
                    for r in roles}
    assert {f for v, _k, _r, f, _j in stored if v == 1} == {"2026-10-24T08:00:00-05:00"}
    for _v, kind, role, _f, body in stored:
        body = json.loads(body)
        assert set(body) == {"weights", "intercepts", "scaling", "days", "n_days",
                             "data_share", "rows", "priors", "prior_sd",
                             "walk_forward"}
        assert set(body["data_share"]) == set(body["weights"])
        assert all(0.0 <= v <= 1.0 for v in body["data_share"].values())
        assert 1 <= body["n_days"] <= len(days) and body["rows"] > 0
        sign = -1 if role.endswith("against") else 1
        assert body["priors"]["room"] == pytest.approx(sign * 0.15)
        assert body["walk_forward"]["weeks"] == 0
        assert body["walk_forward"]["beats_usual"] is False
        assert set(body["intercepts"]) == set(PRICES)
    latest = scalp_store.latest_prob_models(db_path=db)
    assert latest["version"] == 2 and len(latest["models"]) == 8


def test_refit_with_no_outcomes_stores_empty_models(db):
    out = scalp_prob_fit.refit(db_path=db, now=dt.datetime(2026, 10, 24, 8, 0))
    assert out["version"] == 1
    assert out["rows"] == {"morning": 0, "intraday": 0}
    latest = scalp_store.latest_prob_models(db_path=db)
    assert len(latest["models"]) == 8
    for body in latest["models"].values():
        assert body["weights"] == {} and body["n_days"] == 0
        assert body["walk_forward"]["brier"] is None


def test_refit_failure_stores_nothing_and_counts_a_degrade(db, monkeypatch):
    def boom(kind, db_path=None):
        raise RuntimeError("broken store")

    monkeypatch.setattr(scalp_prob_fit, "training_rows", boom)
    called = []
    monkeypatch.setattr(_degrade, "degraded",
                        lambda area, **kw: called.append(area))
    out = scalp_prob_fit.refit(db_path=db, now=dt.datetime(2026, 10, 24, 8, 0))
    assert out["version"] is None
    assert called == ["options.scalp_prob"]
    assert scalp_store.latest_prob_models(db_path=db) == {}


# ── train / serve parity ─────────────────────────────────────────────────────
@pytest.mark.parametrize("kind,slot", [("morning", "08:36"), ("intraday", "10:51")])
def test_training_row_and_live_chance_agree(db, kind, slot):
    # One stored day read both ways: the fit's training row, and the live chance
    # from the entry fields a built call carries (scalp_call._reading, plus the
    # slot for a 15-minute call) with the same recorded snapshot. Same factors,
    # and through a hand-made model whose scaling is not 1 and clips, the same
    # probability.
    from services.options_svc import scalp_call, scalp_inputs, scalp_intraday_inputs
    days = trading_days(4, start=dt.date(2026, 9, 1))
    _studied(db, days)
    day = days[-1]
    if kind == "morning":
        reading = scalp_inputs.morning("SPY", day, 5, db_path=db)
    else:
        reading = scalp_intraday_inputs.reading("SPY", day, slot, db_path=db)
    d = reading.direction
    assert d in (1, -1)
    spot = reading.entry_spot
    snap = {"matrix": {"SPY": {"spot": spot, "call_wall": spot * 1.004,
                               "put_wall": spot * 0.996, "flip": spot * (1 - 0.002 * d),
                               "net_gex": 1.0e9, "walls_untrusted": False}},
            "netprem": {"SPY": {"call": 3.0, "put": 1.0, "ts": 0}},
            "sentiment": {"state": "bullish", "score": 6.0},
            "flow": {"date": day.isoformat(), "window": {"bull": 2, "bear": 0}}}
    scalp_store.save_reading(day.isoformat(), slot, "SPY", {"snapshot": snap}, db_path=db)

    rows = [r for r in scalp_prob_fit.training_rows(kind, db_path=db)
            if r.day == day.isoformat() and r.slot == slot and r.symbol == "SPY"
            and r.role == "long_with"]
    assert len(rows) == 1
    trained = rows[0].factors
    for name in ("room", "flip_side", "netprem", "flow", "sentiment", "slope_5"):
        assert trained.get(name) is not None, name

    # A model with a weight on every factor: tiny scales that clip, others that don't.
    cap = scalp_config.prob_cap()
    weights, scaling = {}, {}
    for i, name in enumerate(sorted(trained)):
        weights[name] = 0.05 * (1 + i % 5) * (-1 if i % 3 == 0 else 1)
        if name not in scalp_prob_fit.scalp_prob_features.DISCRETE:
            scaling[name] = 1e-4 if i % 2 == 0 else 7.0
    clipped = [n for n, v in trained.items() if n in scaling and v is not None
               and abs(v / scaling[n]) > cap]
    unclipped = [n for n, v in trained.items() if n in scaling and v
                 and abs(v / scaling[n]) < cap]
    assert clipped and unclipped
    body = {"weights": weights, "intercepts": {"SPY": -0.3}, "scaling": scaling,
            "days": {n: 100 for n in weights}, "data_share": {n: 0.9 for n in weights},
            "n_days": 100, "rows": 400, "priors": {}, "prior_sd": {},
            "walk_forward": {"beats_usual": False}}
    stored = {"version": 1, "fitted_at": "2026-10-24T08:00:00-05:00",
              "models": {(kind, role): body for role in
                         ("long_with", "long_against", "credit_with", "credit_against")}}

    entry = scalp_call._reading(reading, None, None)
    if kind == "intraday":
        entry["slot"] = slot
    live = scalp_prob.chance(kind, "SPY", entry, snap, day, db_path=db, models=stored,
                             trend_cache={})
    served = {p["factor"]: p["reading"] for p in live["pushes"]}
    assert set(served) == set(trained)
    for name, value in trained.items():
        if value is None:
            assert served[name] is None, name
        else:
            assert served[name] == pytest.approx(value, rel=1e-12, abs=1e-12), name
    model = scalp_prob._model(kind, "long_with", body)
    expected, _ = scalp_prob_fit.predict(model, "SPY", trained)
    assert live["by_role"]["long_with"] == pytest.approx(expected, rel=1e-12)
    assert 0.0 < expected < 1.0 and expected != pytest.approx(0.5)


# ── the dealer gamma regime (design 2026-10-25-scalp-gamma-regime-study, section 4) ──
def _regime_rows(days, win_negative, win_positive):
    """One afternoon row a day for each long trade, the regime alternating by day;
    the wins are spread evenly so each regime's win rate is exact."""
    out = []
    seen = {1.0: 0, -1.0: 0}
    for i, d in enumerate(trading_days(days)):
        sign = 1.0 if i % 2 == 0 else -1.0
        rate = win_negative if sign > 0 else win_positive
        n = seen[sign]
        seen[sign] += 1
        win = int((n + 1) * rate + 1e-9) - int(n * rate + 1e-9)
        for role in ("long_with", "long_against"):
            out.append(row(d, {"regime:midday": None, "regime:afternoon": sign}, win,
                           role=role, kind="intraday", slot="13:06"))
    return out


def test_regime_weight_is_learned_and_keeps_its_sign_for_both_long_trades():
    rows = _regime_rows(120, 0.7, 0.3)
    for role in ("long_with", "long_against"):
        model = scalp_prob_fit.fit(rows, role, "intraday", priors(), prior_sd())
        assert model.weights["regime:afternoon"] > 0.4
        assert model.data_share["regime:afternoon"] > 0.5
        assert model.weights["regime:midday"] == pytest.approx(0.0, abs=1e-9)


def test_regime_check_scores_the_same_rows_without_the_factor():
    rows = _regime_rows(120, 0.7, 0.3)
    scored = scalp_prob_fit.walk_forward(rows, "long_with", "intraday", priors(), prior_sd())
    got = scalp_prob_fit.regime_check(rows, "long_with", priors(), prior_sd(),
                                      scored["brier"])
    assert got["with"] == scored["brier"] < got["without"]
    assert "regime:afternoon" in rows[0].factors          # the caller's rows are untouched


def test_regime_check_with_no_scored_week_has_no_score():
    rows = _regime_rows(5, 0.7, 0.3)
    assert scalp_prob_fit.regime_check(rows, "long_with", priors(), prior_sd(), None) == {
        "with": None, "without": None}


def _fake_refit(monkeypatch, tmp_path, check):
    rows = _regime_rows(5, 0.7, 0.3)
    monkeypatch.setattr(scalp_prob_fit, "training_rows",
                        lambda kind, db_path=None: rows if kind == "intraday" else [])
    monkeypatch.setattr(scalp_prob_fit, "regime_check", check)
    return scalp_prob_fit.refit(db_path=tmp_path / "s.db")


def test_refit_checks_the_two_long_intraday_trades_only(monkeypatch, tmp_path):
    asked = []

    def check(rows, role, priors, prior_sd, with_brier):
        asked.append(role)
        return {"with": 0.24, "without": 0.25}
    assert _fake_refit(monkeypatch, tmp_path, check)["version"] == 1
    assert asked == ["long_with", "long_against"]


def test_refit_skips_the_check_when_the_factor_is_off(monkeypatch, tmp_path):
    asked = []
    monkeypatch.setattr(scalp_config, "prob_regime_factor", lambda: False)
    out = _fake_refit(monkeypatch, tmp_path, lambda *a: asked.append(a))
    assert out["version"] == 1 and asked == []


def test_a_failed_regime_check_never_stops_the_refit(monkeypatch, tmp_path):
    counted = []
    monkeypatch.setattr(_degrade, "degraded",
                        lambda area, **kw: counted.append((area, kw.get("detail"))))

    def check(*a):
        raise RuntimeError("no")
    assert _fake_refit(monkeypatch, tmp_path, check)["version"] == 1
    assert counted == [("options.scalp_prob", "regime_check")] * 2
