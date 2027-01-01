"""shared/stock_review.py: the weekly stock-call review's arithmetic."""
import datetime as dt
import importlib

from shared import stock_review as sr

CFG = {**sr.DEFAULTS["score"], **sr.DEFAULTS["windows"]}
D0 = dt.date(2026, 1, 5)


def _bars(closes, lows=None):
    days = [D0 + dt.timedelta(days=i) for i in range(len(closes))]
    lows = lows or closes
    return [(d, float(c), float(lo)) for d, c, lo in zip(days, closes, lows)]


def _call(kind="buy", day=D0, **kw):
    return {"symbol": "ABC", "date": day, "kind": kind, "zone_high": None,
            "zone_low": None, "post": "P", "slug": "p", "note": "", **kw}


FLAT = _bars([100] * 80)


def test_a_flat_stock_against_a_flat_benchmark_is_neutral():
    got = sr.score(_call(), FLAT, FLAT, CFG)
    assert got["confidence"] == 50.0 and got["band"] == "mixed"


def test_a_buy_that_beat_the_benchmark_scores_high_and_an_avoid_low():
    up = _bars([100 + i for i in range(80)])
    buy = sr.score(_call("buy"), up, FLAT, CFG)
    avoid = sr.score(_call("avoid"), up, FLAT, CFG)
    assert buy["confidence"] > 90 and buy["band"] == "holding"
    assert avoid["confidence"] < 10 and avoid["band"] == "failing"
    assert round(buy["confidence"] + avoid["confidence"], 6) == 100.0


def test_the_score_is_bounded_by_its_points():
    up = _bars([100 * 1.05 ** i for i in range(80)])
    assert sr.score(_call("buy"), up, FLAT, CFG)["confidence"] == 100.0
    half = {**CFG, "since_points": 10.0, "month_points": 5.0, "trend_points": 5.0}
    assert sr.score(_call("buy"), up, FLAT, half)["confidence"] == 70.0


def test_only_the_return_against_the_benchmark_counts():
    up = _bars([100 + i for i in range(80)])
    got = sr.score(_call("buy"), up, up, CFG)
    assert got["vs_bench_pct"] == 0.0
    # The trend term is the stock's own, so the score is above neutral by it alone.
    assert 50.0 < got["confidence"] <= 60.0


def test_a_wait_call_is_an_avoid_until_the_zone_is_reached():
    bars = _bars([100] * 80)
    got = sr.score(_call("wait", zone_high=90.0), bars, FLAT, CFG)
    assert got["direction"] == -1 and got["filled"] is None


def test_a_wait_call_becomes_a_buy_from_the_zone_once_a_low_reaches_it():
    closes = [100] * 10 + [92] + [95] * 69
    lows = [100] * 10 + [89] + [95] * 69
    got = sr.score(_call("wait", zone_high=90.0), _bars(closes, lows), FLAT, CFG)
    assert got["direction"] == 1
    assert got["filled"] == D0 + dt.timedelta(days=10)
    assert got["base_price"] == 90.0
    assert round(got["since_pct"], 2) == round((95 / 90 - 1) * 100, 2)


def test_a_gap_under_the_zone_is_bought_at_that_close_not_at_the_zone():
    closes = [100] * 10 + [70] * 70
    got = sr.score(_call("wait", zone_high=90.0), _bars(closes), FLAT, CFG)
    assert got["base_price"] == 70.0 and got["since_pct"] == 0.0


def test_the_call_days_own_low_does_not_fill_the_zone():
    lows = [80] + [100] * 79
    got = sr.score(_call("wait", zone_high=90.0), _bars([100] * 80, lows), FLAT, CFG)
    assert got["filled"] is None


def test_a_call_not_yet_made_has_no_reading():
    late = _call(day=D0 + dt.timedelta(days=200))
    assert sr.score(late, FLAT, FLAT, CFG) is None
    assert sr.score(_call(), [], FLAT, CFG) is None


def test_review_reads_now_a_week_ago_and_a_month_ago_from_the_same_bars():
    up = _bars([100 + i for i in range(80)])
    out = sr.review([_call("buy")], {"ABC": up}, FLAT, CFG)
    row = out["rows"][0]
    assert out["day"] == FLAT[-1][0]
    assert out["week_day"] == FLAT[-6][0] and out["month_day"] == FLAT[-22][0]
    # A week ago is exactly what the score says on the bars cut at that day.
    then = sr.score(_call("buy"), sr.cut(up, out["week_day"]),
                    sr.cut(FLAT, out["week_day"]), CFG)
    assert row["week"] == then
    assert round(row["week_pct"], 4) == round((179 / 174 - 1) * 100, 4)
    assert out["bands"] == {"holding": 1, "mixed": 0, "failing": 0}
    assert out["mean"]["now"] == row["now"]["confidence"]


def test_a_symbol_with_no_bars_is_listed_unpriced_and_never_scored():
    out = sr.review([_call("buy")], {}, FLAT, CFG)
    assert out["rows"] == [] and [c["symbol"] for c in out["unpriced"]] == ["ABC"]
    assert out["mean"]["now"] is None
    assert sr.review([_call("buy")], {"ABC": FLAT}, [], CFG) is None


def test_a_call_newer_than_a_week_is_new_and_has_no_earlier_reading():
    new = _call("buy", day=FLAT[-2][0])
    row = sr.review([new], {"ABC": FLAT}, FLAT, CFG)["rows"][0]
    assert row["new"] is True and row["week"] is None and row["month"] is None


def test_unusable_call_rows_are_dropped():
    raw = [{"symbol": "abc", "date": D0, "kind": "Buy"},
           {"symbol": "X", "date": "2026-01-05", "kind": "wait", "zone_high": 10},
           {"symbol": "X", "date": D0, "kind": "wait"},            # no zone
           {"symbol": "X", "date": D0, "kind": "wait", "zone_high": True},
           {"symbol": "", "date": D0, "kind": "buy"},
           {"symbol": "X", "date": "soon", "kind": "buy"},
           {"symbol": "X", "date": D0, "kind": "hold"}, "junk"]
    got = sr.parse_calls(raw)
    assert [(c["symbol"], c["kind"]) for c in got] == [("ABC", "buy"), ("X", "wait")]
    assert got[1]["date"] == D0 and got[1]["zone_high"] == 10.0
    assert sr.parse_calls(None) == []


def test_the_shipped_calls_all_parse():
    import tomllib
    with open(sr.CALLS_TOML, "rb") as fh:
        raw = tomllib.load(fh)["call"]
    assert raw and len(sr.parse_calls(raw)) == len(raw)


def test_settings_are_read_from_the_config(monkeypatch):
    monkeypatch.setattr(sr, "load", lambda: {
        "score": {"holding": 80.0, "trend_days": True, "since_cap_pct": 0},
        "windows": {"week_sessions": 3}, "fetch": {"benchmark": " qqq "}})
    s = sr.settings()
    assert s["holding"] == 80.0 and s["week_sessions"] == 3
    assert s["trend_days"] == 50              # a bool is refused
    assert s["since_cap_pct"] == 30.0         # zero would divide
    assert sr.fetch_settings()["benchmark"] == "QQQ"
    assert sr.band(79.0, s) == "mixed"


def test_the_module_is_pure():
    import ast
    import pathlib
    tree = ast.parse(pathlib.Path(sr.__file__).read_text(encoding="utf-8"))
    mods = {n.module if isinstance(n, ast.ImportFrom) else a.name
            for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))
            for a in n.names}
    assert mods == {"__future__", "datetime", "repo_paths", "shared.config_toml"}
    importlib.reload(sr)


def test_week_key():
    assert sr.week_key(dt.date(2026, 12, 31)) == "2026-W53"
