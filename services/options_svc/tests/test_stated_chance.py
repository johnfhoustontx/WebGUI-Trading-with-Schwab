"""The stated chances against what happened at EXPIRATION, and whether a
correction learned on earlier trades would have been closer.
Design: docs/plans/2026-12-26-stated-chance-correction-design.md."""
import datetime as dt
import json
import sqlite3
from zoneinfo import ZoneInfo

import pytest

from services.options_svc import stated_chance as sc
from services.options_svc import trade_idea

CT = ZoneInfo("America/Chicago")
LEGS = [{"side": "long", "kind": "put", "strike": 100.0, "expiration": "2026-11-06", "qty": 1},
        {"side": "short", "kind": "put", "strike": 95.0, "expiration": "2026-11-06", "qty": 1}]


def day(i):
    return (dt.date(2026, 1, 1) + dt.timedelta(days=i)).isoformat()


def rows(n_days, said, came_true, per_day=4):
    """``came_true`` of every ``per_day`` rows a day come true."""
    return [sc.Row(day=day(d), settled=day(d), p=said, y=1 if k < came_true else 0)
            for d in range(n_days) for k in range(per_day)]


# ── the correction ──────────────────────────────────────────────────────────
def test_an_overstated_chance_is_pulled_down():
    out = sc.walk_forward(rows(40, 0.80, 2), min_train_days=15, penalty=1.0)
    first, last = out[0], out[-1]
    assert len({r.day for r, *_ in out}) == 25
    assert last[1] < first[1] < 0.80 and last[1] == pytest.approx(0.5, abs=0.06)


def test_a_chance_that_is_right_is_left_about_where_it_was():
    out = sc.walk_forward(rows(60, 0.75, 3), min_train_days=15, penalty=1.0)
    assert out[-1][1] == pytest.approx(0.75, abs=0.01)


def test_only_trades_settled_before_the_day_are_learned_from():
    early = rows(20, 0.80, 4)
    # Known only long after: these losses must not reach any fit.
    late = [sc.Row(day=day(3), settled=day(300), p=0.80, y=0) for _ in range(500)]
    with_late = sc.walk_forward(early + late, min_train_days=5, penalty=1.0)
    without = sc.walk_forward(early, min_train_days=5, penalty=1.0)
    pick = [p for r, p, *_ in with_late if r.day == day(19)]
    assert pick == pytest.approx([p for r, p, *_ in without if r.day == day(19)])


def test_a_certain_chance_stays_finite():
    out = sc.walk_forward(rows(20, 1.0, 3), min_train_days=5, penalty=1.0)
    assert all(0.0 < p < 1.0 for _r, p, *_ in out)


def test_score_compares_the_correction_with_the_stated_chance_and_the_usual_rate():
    scored = sc.walk_forward(rows(60, 0.80, 2), min_train_days=15, penalty=1.0)
    s = sc.score(scored, n_boot=200)
    assert s["days"] == 45 and s["trades"] == 180
    assert s["diff_stated"]["hi"] < 0                    # 0.8 said, half happened
    assert abs(s["diff_usual"]["mean"]) < 0.01           # one chance: nothing to rank by
    assert s["last_day"] == day(59)
    empty = sc.score([])
    assert empty["days"] == 0 and empty["diff_stated"] is None


def test_the_gap_weighs_each_day_once():
    r = [sc.Row(day(0), day(0), 0.6, 1)] * 9 + [sc.Row(day(1), day(1), 0.4, 0)]
    assert sc.gap(r) == {"said": pytest.approx(0.5), "happened": pytest.approx(0.5)}
    assert sc.gap([]) == {"said": None, "happened": None}


# ── captured signals ────────────────────────────────────────────────────────
@pytest.mark.parametrize("strategy,strikes,price,want", [
    ("PCS", (95.0, None), 96.0, 1), ("PCS", (95.0, None), 95.0, 1),
    ("PCS", (95.0, None), 94.9, 0), ("CSP", (95.0, None), 94.0, 0),
    ("CCS", (105.0, None), 104.0, 1), ("CCS", (105.0, None), 106.0, 0),
    ("CC", (105.0, None), 104.0, 1),
    ("IC", (95.0, 105.0), 100.0, None), ("STRANGLE", (95.0, None), 100.0, None)])
def test_finished_out_of_the_money(strategy, strikes, price, want):
    assert sc.finished_out(strategy, strikes[0], price) == want


def _signals(path, *rows_):
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE signals (signal_id TEXT, scanner_type TEXT, symbol TEXT, "
                 "strategy TEXT, short_strike REAL, expiration TEXT, "
                 "entry_short_delta REAL, first_seen_date TEXT)")
    conn.executemany("INSERT INTO signals VALUES (?,?,?,?,?,?,?,?)", rows_)
    conn.commit()
    conn.close()


def test_signal_rows_use_the_close_on_expiration_and_hide_tracked_rows(tmp_path):
    from shared import structures
    db = tmp_path / "signals.db"
    _signals(db,
             ("a", "SWING", "AAA", "PCS", 95.0, "2026-11-06", -0.20, "2026-10-30"),
             ("b", "SWING", "AAA", "PCS", 99.0, "2026-11-06", -0.30, "2026-10-30"),
             ("open", "SWING", "AAA", "PCS", 95.0, "2026-12-31", -0.20, "2026-10-30"),
             ("t", structures.TRACKED_SCANNER_TYPES[0], "AAA", "PCS", 95.0,
              "2026-11-06", -0.20, "2026-10-30"))
    got = sc.signal_rows(db, {("AAA", "2026-11-06"): 97.0})
    assert list(got) == ["SWING"]
    assert [(r.p, r.y, r.settled) for r in got["SWING"]] == [
        (pytest.approx(0.8), 1, "2026-11-06"), (pytest.approx(0.7), 0, "2026-11-06")]


# ── the trade ideas ─────────────────────────────────────────────────────────
def idea(**kw):
    r = {"trade_id": "t1", "symbol": "$SPX", "strategy": "BEAR_PUT",
         "expiration": "2026-11-06", "entry_time": "2026-11-02T09:40:20-06:00",
         "entry_credit": -2.0, "legs": json.dumps(LEGS), "source": "trade_idea"}
    r.update(kw)
    return r


def _caption(root, symbol="$SPX", text="Trade idea: $SPX Put Debit Spread · POP 46%"):
    now = dt.datetime(2026, 11, 2, 9, 40, tzinfo=CT)
    folder = root / "2026-11-02"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / trade_idea.filename({"symbol": symbol}, now)).with_suffix(".txt").write_text(
        text + "\n", encoding="utf-8")


def test_an_idea_is_judged_at_expiration_net_of_what_it_cost(tmp_path):
    _caption(tmp_path)
    def one(price, **kw):
        return sc.idea_rows([idea(**kw)], tmp_path, {("$SPX", "2026-11-06"): price})
    (won,) = one(97.0)
    assert (won.day, won.settled, won.p, won.y) == ("2026-11-02", "2026-11-06", 0.46, 1)
    assert one(99.0)[0].y == 0                       # worth 1.00, cost 2.00
    assert one(97.0, source="idea_shadow") == []     # never posted, states no chance


def test_an_idea_without_a_readable_chance_or_price_is_left_out(tmp_path):
    prices = {("$SPX", "2026-11-06"): 97.0}
    assert sc.idea_rows([idea()], tmp_path, prices) == []
    _caption(tmp_path, text="Trade idea: $SPX Put Debit Spread · POP -")
    assert sc.idea_rows([idea()], tmp_path, prices) == []
    _caption(tmp_path)
    assert sc.idea_rows([idea()], tmp_path, {}) == []
    two = [dict(LEGS[0]), {**LEGS[1], "expiration": "2026-12-04"}]
    assert sc.idea_rows([idea(legs=json.dumps(two))], tmp_path, prices) == []
    assert sc.idea_rows([idea(legs="not json")], tmp_path, prices) == []


# ── the whole reading ───────────────────────────────────────────────────────
def test_evaluate_lists_each_population_with_its_gap(monkeypatch):
    monkeypatch.setattr(sc, "closes", lambda **kw: {})
    monkeypatch.setattr(sc, "signal_rows", lambda db, prices: {"SWING": rows(20, 0.8, 4)})
    monkeypatch.setattr(sc, "stored_idea_rows", lambda db, prices: [])
    out = sc.evaluate({"scalp_morning": rows(30, 0.6, 2)})
    assert [e["type"] for e in out] == ["scalp_morning", "SWING"]
    assert out[0]["said"] == pytest.approx(0.6) and out[0]["happened"] == pytest.approx(0.5)
    assert out[0]["trades_known"] == 120 and out[0]["days"] == 15
