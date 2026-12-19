"""tools/idea_context_compare.py: the replay of the idea-context rules over a backup."""
import sqlite3
from pathlib import Path

import pytest

from shared import paper_limits
from tools import idea_context_compare as C

TRADE_COLS = ("trade_id TEXT, status TEXT, symbol TEXT, strategy TEXT, entry_time TEXT, "
              "realized_pnl REAL, max_loss_total REAL, entry_vega REAL, source TEXT, expiration TEXT")


def _db(path: Path, ddl: str, rows=(), table=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(path)
    c.execute(ddl)
    for sql, args in rows:
        c.execute(sql, args)
    c.commit()
    c.close()


def _backup(tmp_path, trades):
    """A backup laid out like the real one, holding only what the replay reads."""
    root = tmp_path / "bk"
    p = root / "options-scanner/data/trades.db"
    _db(p, f"CREATE TABLE trades ({TRADE_COLS})",
        [("INSERT INTO trades VALUES (?,?,?,?,?,?,?,?,?,?)", t) for t in trades])
    _db(root / "sentiment-dashboard/data/market_state.db",
        "CREATE TABLE market_state (date TEXT PRIMARY KEY, committed_state TEXT)",
        [("INSERT INTO market_state VALUES (?,?)", ("2026-11-02", "lack_of_bullishness")),
         ("INSERT INTO market_state VALUES (?,?)", ("2026-11-03", "lack_of_bearishness"))])
    m = root / "sentiment-dashboard/data/momentum.db"
    _db(m, "CREATE TABLE momentum_scores (session_date TEXT, level TEXT, symbol TEXT, "
           "percentile REAL)",
        [("INSERT INTO momentum_scores VALUES (?,?,?,?)", ("2026-11-02", "stock", "AAPL", 90.0))])
    c = sqlite3.connect(m)
    c.execute("CREATE TABLE daily_bars (symbol TEXT, date TEXT, close REAL)")
    c.executemany("INSERT INTO daily_bars VALUES (?,?,?)",
                  [("XLK", "2026-10-30", 100.0), ("XLK", "2026-11-02", 98.0)])
    c.commit()
    c.close()
    _db(root / "shared/data/breadth.db",
        "CREATE TABLE daily (series TEXT, day TEXT, value REAL, source TEXT)",
        [("INSERT INTO daily VALUES (?,?,?,?)", ("nyse_up_share", "2026-11-02", 0.3, "x")),
         ("INSERT INTO daily VALUES (?,?,?,?)", ("spy_close", "2026-11-02", 100.0, "x"))])
    _db(root / "services/options_svc/data/alert_log.db",
        "CREATE TABLE alerts (alert_id TEXT, session_date TEXT, ts INTEGER, symbol TEXT, "
        "type TEXT, side TEXT, detail_json TEXT, source TEXT)")
    (root / "config").mkdir(parents=True, exist_ok=True)
    (root / "config/sectors.toml").write_text(
        '[sectors]\n"AAPL" = "Information Technology"\n', encoding="utf-8")
    return root


def test_prior_session_not_same_day():
    days = ["2026-11-02", "2026-11-03", "2026-11-05"]
    assert C.prior_session(days, "2026-11-03") == "2026-11-02"
    assert C.prior_session(days, "2026-11-04") == "2026-11-03"   # a gap day
    assert C.prior_session(days, "2026-11-02") is None           # nothing before


def test_bias_from_strategy():
    assert C.bias_of("BEAR_PUT") == C.bias_of("LONG_PUT") == "bearish"
    assert C.bias_of("BULL_CALL") == C.bias_of("LONG_CALL") == "bullish"
    assert C.bias_of("IRON_BUTTERFLY") == "neutral"


def test_rule_table_day_clustered():
    def row(day, r, fired):
        return {"trade_id": day + str(r), "entry_day": day, "R": r,
                "verdict": {"fired": [{"rule": x} for x in fired],
                            "layers": {}, "vetoed": bool(fired)},
                "absent": set()}
    rows = [row("2026-11-03", 0.5, ["sector_opposes"]),
            row("2026-11-03", -0.5, ["sector_opposes"]),
            row("2026-11-04", 0.2, ["sector_opposes"])]
    t = {(r["rule"], r["state"]): r for r in C.rule_table(rows)}
    fired = t[("sector_opposes", "fired")]
    assert fired["n"] == 3 and fired["days"] == 2
    assert fired["mean_r"] == pytest.approx(0.2 / 3)
    assert fired["t_day"] is None          # under three days: no t
    assert t[("sector_opposes", "passed")]["n"] == 0


def test_t_day_needs_three_days():
    rows = [{"entry_day": f"2026-11-0{d}", "R": r}
            for d, r in [(1, 0.1), (2, 0.2), (3, 0.3)]]
    assert C.t_day(rows) == pytest.approx(0.2 / (0.1 / 3 ** 0.5))
    assert C.t_day(rows[:2]) is None


def test_unreconstructible_layers_absent(tmp_path):
    bk = _backup(tmp_path, [
        ("t1", "CLOSED", "AAPL", "BEAR_PUT", "2026-11-03T09:35:00-06:00", 50.0, 100.0, None,
         "trade_idea", "2026-11-06"),
        ("t2", "OPEN", "AAPL", "BEAR_PUT", "2026-11-03T09:35:00-06:00", None, 100.0, None,
         "trade_idea", "2026-11-06"),
        ("t3", "CLOSED", "AAPL", "BEAR_PUT", "2026-11-03T09:35:00-06:00", 5.0, 100.0, None,
         "daily_condor", "2026-11-06")])
    rows = C.replay(bk, paper_limits.idea_context())
    assert [r["trade_id"] for r in rows] == ["t1"]       # closed idea rows only
    r = rows[0]
    assert r["R"] == pytest.approx(0.5) and r["entry_day"] == "2026-11-03"
    v = r["verdict"]
    for layer in ("board", "dealer"):
        assert v["layers"][layer] == "absent"
    # prior session (11-02): lack_of_bullishness does not oppose a bearish idea,
    # breadth 0.30 is not strong, sector fell -2% which agrees with a bearish idea
    assert v["fired"] == []
    t = {(x["rule"], x["state"]): x for x in C.rule_table(rows)}
    for rule in ("board_trend_opposes", "short_premium_below_flip", "regime_opposes",
                 "stressed_no_short_premium", "broad_market_opposes", "flow_opposes"):
        assert t[(rule, "absent")]["n"] == 1, rule
    for rule in ("state_leans_against", "breadth_opposes", "sector_opposes"):
        assert t[(rule, "passed")]["n"] == 1, rule


def test_sector_opposes_uses_the_prior_sessions_move(tmp_path):
    # the XLK bar for 11-02 is -2%: against a bullish idea it fires
    bk = _backup(tmp_path, [
        ("t1", "CLOSED", "AAPL", "BULL_CALL", "2026-11-03T09:35:00-06:00", -20.0, 100.0, None,
         "idea_shadow", "2026-11-06")])
    r = C.replay(bk, paper_limits.idea_context())[0]
    assert [f["rule"] for f in r["verdict"]["fired"]].count("sector_opposes") == 1


def test_a_shadow_copy_of_a_posted_idea_is_counted_once(tmp_path):
    same = ("AAPL", "BEAR_PUT", "2026-11-03T09:35:00-06:00", 50.0, 100.0, None)
    bk = _backup(tmp_path, [
        ("shadow", "CLOSED", *same, "idea_shadow", "2026-11-06"),
        ("posted", "CLOSED", *same, "trade_idea", "2026-11-06"),
        ("other", "CLOSED", "AAPL", "BEAR_PUT", "2026-11-03T09:35:00-06:00", 5.0, 100.0,
         None, "idea_shadow", "2026-11-13")])
    rows, dropped = C.replay_counted(bk, paper_limits.idea_context())
    assert dropped == 1
    assert sorted(r["trade_id"] for r in rows) == ["other", "posted"]
