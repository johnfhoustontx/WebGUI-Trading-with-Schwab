"""The entry chance: what was known at entry, against the shared replay's label."""
import random
import sqlite3
from datetime import datetime, timedelta

import pytest

from services.options_svc import entry_chance as en

T0 = datetime(2030, 1, 7, 9, 0, tzinfo=en.CENTRAL)


def _idea(**kw):
    row = {"trade_id": "a", "source": "trade_idea", "symbol": "SPY", "strategy": "BEAR_PUT",
           "expiration": "2030-01-14", "dte_at_entry": 7, "quantity": 2,
           "entry_time": T0.isoformat(), "exit_time": (T0 + timedelta(days=1)).isoformat(),
           "exit_reason": "STOP", "realized_pnl": -400.0, "mfe_pnl": 20.0,
           "mfe_at": T0.isoformat(), "target_pnl": 100.0, "idea_score": 80.0,
           "max_profit_total": 400.0, "max_loss_total": 200.0, "unbounded": 0}
    return {**row, **kw}


# ── the ideas' label ────────────────────────────────────────────────────────
def test_idea_wins_when_its_best_mark_reached_half_the_target():
    assert en.idea_label(_idea(mfe_pnl=50.0), 0.5) == 1
    assert en.idea_label(_idea(mfe_pnl=49.0), 0.5) == 0


def test_idea_settlement_counts_per_contract():
    row = _idea(exit_reason="EXPIRED", mfe_pnl=10.0)
    assert en.idea_label({**row, "realized_pnl": 100.0}, 0.5) == 1    # $50 a contract
    assert en.idea_label({**row, "realized_pnl": 80.0}, 0.5) == 0


def test_idea_without_a_recorded_best_or_closed_by_hand_has_no_label():
    assert en.idea_label(_idea(mfe_pnl=None), 0.5) is None
    assert en.idea_label(_idea(exit_reason="MANUAL_CLOSE"), 0.5) is None
    assert en.idea_label(_idea(target_pnl=None), 0.5) is None


def test_ideas_entered_before_best_marks_were_kept_are_left_out():
    """Their early marks went unrecorded, so a low best is not a low best."""
    old = _idea(trade_id="old", entry_time=(T0 - timedelta(days=3)).isoformat())
    new = _idea(trade_id="new", symbol="QQQ", entry_time=(T0 + timedelta(hours=1)).isoformat())
    assert [r.trade for r in en.idea_rows([old, new], {}, {}, frac=0.5)] == ["new"]


def test_the_same_idea_booked_twice_counts_once():
    posted = _idea(trade_id="p")
    shadow = _idea(trade_id="s", source="idea_shadow")
    assert [r.trade for r in en.idea_rows([shadow, posted], {}, {}, frac=0.5)] == ["p"]


# ── the ideas' inputs ───────────────────────────────────────────────────────
def test_market_inputs_are_signed_by_the_ideas_side_and_from_a_prior_session():
    up = {"2030-01-04": 0.8, "2030-01-07": 0.1}
    pct = {("2030-01-04", "SPY"): 90.0, ("2030-01-07", "SPY"): 5.0}
    (bear,) = en.idea_rows([_idea()], up, pct, frac=0.5)
    (bull,) = en.idea_rows([_idea(strategy="BULL_CALL")], up, pct, frac=0.5)
    (flat,) = en.idea_rows([_idea(strategy="LONG_STRADDLE")], up, pct, frac=0.5)
    assert bear.x["breadth_with"] == pytest.approx(-0.6)
    assert bear.x["momentum_with"] == pytest.approx(-0.8)
    assert bull.x["breadth_with"] == pytest.approx(0.6)
    assert flat.x["breadth_with"] == 0.0 and flat.x["momentum_with"] == 0.0


def test_missing_market_readings_stay_none():
    (r,) = en.idea_rows([_idea()], {}, {}, frac=0.5)
    assert r.x["breadth_with"] is None and r.x["momentum_with"] is None


def test_an_unbounded_idea_has_no_reward_to_risk():
    (r,) = en.idea_rows([_idea(unbounded=1)], {}, {}, frac=0.5)
    assert r.x["reward_risk"] is None
    (r,) = en.idea_rows([_idea()], {}, {}, frac=0.5)
    assert r.x["reward_risk"] == pytest.approx(2.0)


# ── the walk-forward ────────────────────────────────────────────────────────
def _rows(n_days, rule, per_day=6, seed=3):
    rng, out = random.Random(seed), []
    for d in range(n_days):
        start = T0 + timedelta(days=d)
        for k in range(per_day):
            score, other, y = rule(rng)
            out.append(en.Row(day=start.date().isoformat(), trade=f"d{d}k{k}", y=y,
                              closed=start + timedelta(hours=5),
                              x={"score": score, "other": other}))
    return out


INPUTS = ("score", "other")


def test_a_trade_still_open_is_not_trained_on(monkeypatch):
    rows = _rows(20, lambda r: (r.random(), r.random(), r.randint(0, 1)))
    rows.append(en.Row(day=(T0 + timedelta(days=1)).date().isoformat(), trade="late", y=1,
                       closed=T0 + timedelta(days=19, hours=1), x={"score": 1.0, "other": 1.0}))
    seen, real = {}, en._fit

    def spy(train, *a, **kw):
        seen.setdefault(kw["test_day"], {r.trade for r in train})
        return real(train, *a, **kw)

    monkeypatch.setattr(en, "_fit", spy)
    en.walk_forward(rows, INPUTS, min_train_days=15, penalty=1.0)
    last = (T0 + timedelta(days=19)).date().isoformat()
    assert "late" not in seen[last] and "d18k0" in seen[last]


def test_beats_both_baselines_when_another_input_decides():
    def rule(r):
        other = r.choice([0.0, 1.0])
        return r.random(), other, int(other)
    out = en.score(en.walk_forward(_rows(50, rule), INPUTS, min_train_days=15, penalty=1.0),
                   n_boot=300)
    assert out["days"] == 35
    assert out["diff_usual"]["hi"] < 0 and out["diff_score"]["hi"] < 0


def test_does_not_beat_the_score_when_only_the_score_decides():
    def rule(r):
        s = r.choice([0.0, 1.0])
        return s, r.random(), int(s)
    out = en.score(en.walk_forward(_rows(50, rule), INPUTS, min_train_days=15, penalty=1.0),
                   n_boot=300)
    assert out["diff_usual"]["hi"] < 0
    assert not out["diff_score"]["hi"] < 0


def test_too_little_history_scores_nothing():
    out = en.score(en.walk_forward(_rows(5, lambda r: (1.0, 1.0, 1)), INPUTS,
                                   min_train_days=15, penalty=1.0), n_boot=100)
    assert out["days"] == 0 and out["diff_usual"] is None and out["diff_score"] is None


# ── the stores ──────────────────────────────────────────────────────────────
def test_signal_rows_carry_entry_facts_only(tmp_path):
    import signal_db
    path = tmp_path / "signals.db"
    signal_db.init_db(path)
    conn = sqlite3.connect(path)
    conn.execute(
        "INSERT INTO signals(signal_id, scanner_type, symbol, strategy, short_strike, "
        "long_strike, width, expiration, dte_at_entry, entry_credit, entry_score, "
        "entry_short_delta, entry_iv_rank, entry_spread_bid, entry_spread_ask, "
        "entry_underlying, first_seen_ts, first_seen_date, dedup_key, status) "
        "VALUES ('s','SWING','SPY','PCS',500,495,5,'2030-01-17',10,1.0,70,-0.2,55,0.9,"
        "1.1,510,?,'2030-01-07','s','CLOSED')", (T0.isoformat(),))
    conn.execute("INSERT INTO signal_outcomes(signal_id, close_ts, close_date, realized_pnl, "
                 "exit_reason) VALUES ('s',?,'2030-01-09',50,'TARGET_HIT')",
                 ((T0 + timedelta(days=2)).isoformat(),))
    for i, pct in enumerate((5.0, 30.0)):
        conn.execute("INSERT INTO signal_marks(signal_id, mark_ts, mark_date, unrealized_pnl, "
                     "pnl_pct_of_credit) VALUES ('s',?,'2030-01-07',?,?)",
                     ((T0 + timedelta(minutes=5 * i)).isoformat(), pct, pct))
    conn.commit()
    conn.close()
    (row,) = en.signal_rows(path)["SWING"]
    assert row.y == 1
    assert set(row.x) == set(en.SIGNAL_INPUTS)
    assert row.x["credit_width"] == pytest.approx(0.2)
    assert row.x["quote_width"] == pytest.approx(0.2)
    assert row.x["cushion"] == pytest.approx(10 / 510 * 100)
    assert row.x["short_delta"] == pytest.approx(0.2)


def test_a_missing_trade_book_is_no_ideas(tmp_path):
    assert en.load_ideas(tmp_path / "none.db") == []


def test_evaluate_names_each_population_and_ideas_follow_the_switch(monkeypatch):
    rows = _rows(3, lambda r: (1.0, 1.0, 1))
    for r in rows:
        r.x = {k: 1.0 for k in set(en.SIGNAL_INPUTS) | set(en.IDEA_INPUTS)}
    monkeypatch.setattr(en, "signal_rows", lambda db=None: {"SWING": rows, "OTHER": rows})
    monkeypatch.setattr(en, "stored_idea_rows", lambda *a: rows)
    out = en.evaluate()
    assert [e["type"] for e in out] == ["SWING", "IDEAS"]
    assert out[0]["trades_known"] == 18 and out[0]["wins"] == 18 and out[0]["inputs"]
    monkeypatch.setattr(en.cfg, "entry_ideas", lambda: False)
    assert [e["type"] for e in en.evaluate()] == ["SWING"]
