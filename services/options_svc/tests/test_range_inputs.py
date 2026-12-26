"""Would another input make the range forecast closer? (ML roadmap Group B)
Design: docs/plans/2026-12-26-range-inputs-study-design.md."""
import datetime as dt
import json
import random
import sqlite3

from services.options_svc import range_forecast as rf
from services.options_svc import range_inputs as ri


def day(i):
    return (dt.date(2026, 1, 5) + dt.timedelta(days=i)).isoformat()


def rows(n_days, effect, seed=1):
    """Rows whose range moves with a hidden reading ``z`` of the day before."""
    rnd = random.Random(seed)
    z = {day(i): rnd.uniform(-1, 1) for i in range(-1, n_days)}
    out = []
    for i in range(n_days):
        for k in range(4):
            inputs = {c: rnd.uniform(-1, 1) for c in rf.FORECAST}
            y = 0.3 * inputs["rv_30"] + effect * z[day(i - 1)] + rnd.gauss(0, 0.05)
            out.append(rf.Row(day(i), 600 + k, 30, y, inputs))
    return out, {d: {"z": v} for d, v in z.items()}


def test_attach_reads_the_day_before_never_the_day_itself():
    r = [rf.Row(day(3), 600, 30, 0.0, {"gap": 1.0}), rf.Row(day(0), 600, 30, 0.0, {"gap": 1.0})]
    got = ri.attach(r, {day(0): {"z": 1.0}, day(2): {"z": 2.0}, day(3): {"z": 3.0}})
    assert [(x.day, x.inputs) for x in got] == [(day(3), {"gap": 1.0, "z": 2.0})]
    assert r[0].inputs == {"gap": 1.0}                   # the caller's row is untouched


def test_attach_drops_a_reading_that_is_too_old():
    r = [rf.Row(day(9), 600, 30, 0.0, {})]
    assert ri.attach(r, {day(3): {"z": 1.0}}) == []


def test_an_input_that_matters_beats_the_forecast_without_it():
    r, by_day = rows(60, effect=0.6)
    out = ri.compare(ri.attach(r, by_day), ("z",), min_train_days=20, lam=1.0, n_boot=300)
    assert out["days"] == 40 and out["diff"]["hi"] < 0


def test_an_input_that_is_noise_does_not():
    r, by_day = rows(60, effect=0.0)
    out = ri.compare(ri.attach(r, by_day), ("z",), min_train_days=20, lam=1.0, n_boot=300)
    assert out["diff"]["hi"] >= 0


def test_too_little_history_scores_nothing():
    r, by_day = rows(10, effect=0.6)
    out = ri.compare(ri.attach(r, by_day), ("z",), min_train_days=20, lam=1.0)
    assert out == {"days": 0, "rows": 0, "loss": None, "loss_base": None, "diff": None}


def test_sentiment_reads_the_stored_close_and_skips_a_partial_day(tmp_path):
    path = tmp_path / "market_state.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE market_state (date TEXT, direction_score REAL, components TEXT)")
    subs = {"price": 30, "breadth": 60, "sector": 40, "vix": 70}
    conn.executemany("INSERT INTO market_state VALUES (?,?,?)", [
        ("2026-11-02", 41.0, json.dumps({"sub_scores": subs})),
        ("2026-11-03", 41.0, json.dumps({"sub_scores": {"price": 1}})),
        ("2026-11-04", None, json.dumps({"sub_scores": subs})), ("2026-11-05", 41.0, "bad")])
    conn.commit()
    conn.close()
    assert ri.sentiment(path) == {"2026-11-02": {
        "sent_direction": 41.0, "sent_extreme": 9.0, "sent_price": 30.0,
        "sent_breadth": 60.0, "sent_sector": 40.0, "sent_vix": 70.0}}
    assert ri.sentiment(tmp_path / "absent.db") == {}


def test_the_report_says_each_result_in_words():
    from tools import range_inputs_report as tool
    e = {"symbol": "SPY", "horizon": 0, "group": "Sentiment direction", "days": 47,
         "loss_base": 0.1, "diff": {"mean": 0.004, "lo": 0.001, "hi": 0.006}}
    text = tool.report([e], 40)
    assert "| SPY | rest of session | Sentiment direction | Worse with it |" in text
    assert "Dealer positioning: waits for" in text


def test_dealer_positioning_is_not_offered_while_the_declared_study_is_unread():
    """A model fitted on those sessions first would spoil the declared test."""
    assert not [n for g in ri.GROUPS.values() for n in g if "gex" in n or "gamma" in n]
    assert "gamma regime study" in ri.WAITING["Dealer positioning"]
