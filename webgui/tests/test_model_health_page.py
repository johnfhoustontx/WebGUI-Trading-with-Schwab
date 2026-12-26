"""The Model Health page's pure builders (pages/model_health.py)."""
from pages import model_health as page
from pages.options.theme import MUTED, TXT_NEG, TXT_POS


def model(**kw):
    base = {"key": "scalp_morning", "label": "08:36 scalp chance",
            "verdict": "beats", "days": 30, "min_days": 20, "rows": 400,
            "brier": 0.2414, "brier_usual": 0.2556,
            "diff": {"mean": -0.0142, "lo": -0.021, "hi": -0.004, "days": 30},
            "reliability": [[0.3, 0.4, 0.36, 0.31, 212], [0.4, 0.5, None, None, 0]],
            "drift_status": "steady", "drift": [], "note": None, "history": None}
    base.update(kw)
    return base


def test_verdict_words_and_fixed_classes():
    r = page.rows({"models": [model()]})[0]
    assert r["verdict"] == "Beats the usual rate" and r["_verdict_class"] == TXT_POS
    r = page.rows({"models": [model(verdict="does_not_beat")]})[0]
    assert r["verdict"] == "Does not beat the usual rate" and r["_verdict_class"] == TXT_NEG
    assert set(page.VERDICT_CLASSES) == set(page.VERDICT_WORDS)


def test_too_few_days_counts_toward_the_floor():
    m = model(verdict="too_few_days", days=19)
    assert page.verdict_text(m) == "Too few days (19 of 20)"
    assert page.rows({"models": [m]})[0]["_verdict_class"] == MUTED


def test_brier_prints_three_decimals():
    r = page.rows({"models": [model()]})[0]
    assert r["brier"] == "0.241" and r["usual"] == "0.256"
    assert r["diff"] == "-0.014 (-0.021 to -0.004)"
    assert page.brier(None) == page._fmt.NO_READING
    assert page.diff_text(None) == page._fmt.NO_READING


def test_history_row_is_labelled_as_the_refits():
    h = {"verdict": "does_not_beat", "brier": 0.277, "brier_usual": 0.243,
         "weeks": 32, "days": 186, "beat_trades": 0, "trades": 4}
    out = page.rows({"models": [model(history=h)]})
    assert [r["model"] for r in out] == ["08:36 scalp chance", "Weekly refit history"]
    assert out[1]["verdict"] == "Does not beat the usual rate (0 of 4 trades)"
    assert out[1]["days"] == "186 (32 weeks)"
    assert out[1]["diff"] == page._fmt.NO_READING


def test_cold_view_and_empty_run_say_different_things():
    assert page.status_text(None) == page.NOT_YET
    assert page.status_text({"data_date": "2026-11-13", "models": []}) == page.NO_MODELS
    assert page.status_text({"data_date": "2026-11-13", "models": [model(), model()]}) \
        == "Results to 2026-11-13 · 2 models"
    assert page.rows(None) == []


def test_drift_summary_and_lines():
    flagged = [{"input": "sentiment", "psi": 1.4, "p": 0.005, "band": "shifted",
                "missing_before": 0.04, "missing_after": 1.0},
               {"input": "slope_5", "psi": 0.14, "p": 0.03, "band": "moved",
                "missing_before": 0.0, "missing_after": 0.0}]
    m = model(drift_status="shifted", drift=flagged)
    assert page.drift_text(m) == "1 shifted, 1 moved"
    assert page.rows({"models": [m]})[0]["_drift_class"] == page.DRIFT_CLASSES["shifted"]
    lines = page.drift_lines(m)
    assert lines[0] == ("sentiment: shifted, stability index 1.40, chance alone 0.5%; "
                        "no reading 4% before, 100% now")
    assert lines[1] == "slope_5: moved, stability index 0.14, chance alone 3.0%"
    assert page.drift_text(model()) == "Steady"
    assert page.drift_text(model(drift_status="too_little_history")) == "Too little history"


def test_reliability_lists_only_filled_slices():
    assert page.reliability_lines(model()) == [
        "30% to 40%: said 36%, happened 31% (212 rows)"]


def range_entry(**kw):
    base = {"symbol": "SPY", "horizon": 30, "days": 114, "min_days": 40,
            "verdict_yardstick": "beats", "verdict_implied": "matches",
            "diff_yardstick": {"mean": -0.0041, "lo": -0.0062, "hi": -0.0019},
            "diff_implied": {"mean": -0.001, "lo": -0.004, "hi": 0.002},
            "coverage": 0.788, "drift_status": "steady", "drift": []}
    base.update(kw)
    return base


def test_range_rows_name_the_horizon_and_both_verdicts():
    out = page.range_rows({"range": [range_entry(), range_entry(horizon=0)]})
    assert [r["horizon"] for r in out] == ["30 min", "Rest of session"]
    r = out[0]
    assert r["vs_yardstick"] == "Beats" and r["_vs_yardstick_class"] == TXT_POS
    assert r["vs_implied"] == "Matches"
    assert r["diff_yardstick"] == "-0.004 (-0.006 to -0.002)"
    assert r["coverage"] == "79%" and r["days"] == "114" and r["drift"] == "Steady"


def test_range_too_few_days_and_no_range():
    out = page.range_rows({"range": [range_entry(days=12, verdict_yardstick="too_few_days",
                                                 verdict_implied="too_few_days")]})
    assert out[0]["vs_yardstick"] == "Too few days (12 of 40)"
    assert out[0]["_vs_implied_class"] == MUTED
    assert page.range_rows({"range": None}) == [] and page.range_rows(None) == []


def test_range_drift_lists_each_symbol_once():
    moved = [{"input": "iv", "psi": 0.3, "p": 0.01, "band": "shifted",
              "missing_before": 0.0, "missing_after": 0.0}]
    payload = {"range": [range_entry(drift_status="shifted", drift=moved),
                         range_entry(horizon=60, drift_status="shifted", drift=moved),
                         range_entry(symbol="QQQ")]}
    assert page.range_drift(payload) == [
        ("SPY", ["volatility index: shifted, stability index 0.30, chance alone 1.0%"])]


# ── the exit chance ─────────────────────────────────────────────────────────
def exit_entry(**kw):
    e = {"type": "SWING", "verdict": "beats", "days": 50, "min_days": 40, "rows": 1500,
         "trades": 200, "brier": 0.2012, "brier_distance": 0.2234,
         "diff": {"mean": -0.022, "lo": -0.04, "hi": -0.005, "days": 50},
         "drift_status": "steady", "drift": []}
    e.update(kw)
    return e


def test_exit_rows():
    (row,) = page.exit_rows({"exit": [exit_entry()]})
    assert row["type"] == "SWING" and row["verdict"] == "Beats"
    assert row["brier"] == "0.201" and row["brier_distance"] == "0.223"
    assert row["difference"].startswith("-0.022")
    assert row["rows"] == "1500" and row["days"] == "50" and row["trades"] == "200"
    assert row["_verdict_class"] == page.VERDICT_CLASSES["beats"]


def test_exit_too_few_days_and_none():
    (row,) = page.exit_rows({"exit": [exit_entry(verdict="too_few_days", days=12)]})
    assert row["verdict"] == "Too few days (12 of 40)"
    assert page.exit_rows({"exit": None}) == [] and page.exit_rows(None) == []


def test_exit_columns_use_whole_words():
    labels = " ".join(c["label"] for c in page.exit_columns())
    for short in ("DTE", "TP", "PnL", "P/L"):
        assert short not in labels


def test_exit_drift_names_inputs_in_words():
    moved = [{"input": "cushion", "band": "moved", "psi": 0.14, "p": 0.01,
              "missing_before": 0.0, "missing_after": 0.0}]
    ((kind, lines),) = page.exit_drift({"exit": [exit_entry(drift=moved), exit_entry(
        type="0DTE")]})
    assert kind == "SWING" and lines[0].startswith("distance from the short strike")


# ── the entry chance ────────────────────────────────────────────────────────
def entry_entry(**kw):
    e = {"type": "SWING", "verdict_usual": "beats", "verdict_score": "matches",
         "days": 50, "min_days": 40, "trades": 95, "trades_known": 155, "wins": 73,
         "brier": 0.157, "diff_usual": {"mean": -0.117, "lo": -0.189, "hi": -0.051},
         "diff_score": {"mean": -0.01, "lo": -0.03, "hi": 0.02},
         "drift_status": "steady", "drift": []}
    e.update(kw)
    return e


def test_entry_rows():
    (row, ideas) = page.entry_rows({"entry": [entry_entry(), entry_entry(type="IDEAS")]})
    assert row["type"] == "SWING" and ideas["type"] == "Trade ideas"
    assert row["vs_usual"] == "Beats" and row["vs_score"] == "Matches"
    assert row["_vs_usual_class"] == page.VERDICT_CLASSES["beats"]
    assert row["diff_usual"].startswith("-0.117") and row["diff_score"].startswith("-0.010")
    assert row["won"] == "73 of 155" and row["trades"] == "95" and row["days"] == "50"


def test_entry_too_few_days_and_none():
    (row,) = page.entry_rows({"entry": [entry_entry(verdict_score="too_few_days", days=12)]})
    assert row["vs_score"] == "Too few days (12 of 40)"
    assert page.entry_rows({"entry": None}) == [] and page.entry_rows(None) == []


def test_entry_inputs_have_words_and_columns_use_whole_words():
    import ast
    import pathlib
    src = pathlib.Path(__file__).resolve().parents[2] / "services/options_svc/entry_chance.py"
    named = {t.id: ast.literal_eval(n.value) for n in ast.parse(
        src.read_text(encoding="utf-8")).body if isinstance(n, ast.Assign)
        for t in n.targets if getattr(t, "id", "") in ("SIGNAL_INPUTS", "IDEA_INPUTS")}
    assert len(named) == 2
    # is_ic and the like are the trade's own shape, still named in words.
    assert not [i for names in named.values() for i in names if i not in page.INPUT_WORDS]
    labels = " ".join(c["label"] for c in page.entry_columns())
    for short in ("DTE", "TP", "PnL", "P/L"):
        assert short not in labels


def test_entry_drift_names_the_population():
    moved = [{"input": "quote_width", "band": "moved", "psi": 0.14, "p": 0.01,
              "missing_before": 0.0, "missing_after": 0.0}]
    ((kind, lines),) = page.entry_drift({"entry": [entry_entry(type="IDEAS", drift=moved)]})
    assert kind == "Trade ideas" and lines[0].startswith(page.INPUT_WORDS["quote_width"])


# ── the stated chances (docs/plans/2026-12-26-stated-chance-correction-design.md) ──
def stated_entry(**kw):
    e = {"type": "scalp_morning", "said": 0.428, "happened": 0.471, "days": 50,
         "min_days": 40, "trades_known": 432, "verdict_stated": "beats",
         "verdict_usual": "matches",
         "diff_stated": {"mean": -0.032, "lo": -0.055, "hi": -0.011},
         "diff_usual": {"mean": 0.005, "lo": -0.006, "hi": 0.016}}
    e.update(kw)
    return e


def test_stated_rows():
    (row, ideas) = page.stated_rows({"stated": [stated_entry(), stated_entry(
        type="IDEAS", days=25, verdict_stated="too_few_days", said=None)]})
    assert row["type"] == "08:36 scalp, target reached"
    assert (row["said"], row["happened"]) == ("42.80%", "47.10%")
    assert row["vs_stated"] == "Beats" and row["vs_usual"] == "Matches"
    assert row["_vs_stated_class"] == page.VERDICT_CLASSES["beats"]
    assert row["diff_stated"].startswith("-0.032") and row["trades"] == "432"
    assert ideas["type"] == "Trade ideas, at expiration"
    assert ideas["vs_stated"] == "Too few days (25 of 40)"
    assert ideas["said"] == page._fmt.NO_READING
    assert page.stated_rows({"stated": None}) == [] and page.stated_rows(None) == []


def test_stated_words_match_the_service():
    import ast
    import pathlib
    src = pathlib.Path(__file__).resolve().parents[2] / "services/options_svc/model_health.py"
    node = next(n.value for n in ast.parse(src.read_text(encoding="utf-8")).body
                if isinstance(n, ast.Assign) and n.targets[0].id == "STATED_WORDS")
    theirs = {getattr(k, "value", "IDEAS") if isinstance(k, ast.Constant) else "IDEAS": v.value
              for k, v in zip(node.keys, node.values)}
    assert theirs == page.STATED_WORDS


def test_no_column_offers_a_corrected_chance():
    """The operator's rule: just flag it on the page, change nothing."""
    assert [c["name"] for c in page.stated_columns()] == [
        "type", "said", "happened", "vs_stated", "diff_stated", "vs_usual", "diff_usual",
        "trades", "days"]


# ── alert quality (docs/plans/2026-11-14-alert-quality-design.md) ───────────
def alert_entry(**kw):
    e = {"type": "uoa", "verdict": "beats", "days": 45, "min_days": 40,
         "alerts": 130, "logged": 140, "hit_rate": 0.61, "base_rate": 0.44,
         "diff": {"mean": -0.17, "lo": -0.25, "hi": -0.09, "days": 45},
         "dropped": {"price": 0, "horizon": 10, "history": 0, "base": 0}}
    e.update(kw)
    return e


def test_alert_rows_read_from_the_alert_side():
    (row,) = page.alert_rows({"alerts": [alert_entry()]})
    assert row["type"] == "Unusual activity" and row["verdict"] == "Beats"
    assert row["_verdict_class"] == TXT_POS
    assert row["wider_after"] == "61.00%" and row["wider_other"] == "44.00%"
    assert row["difference"] == "+17.00 points (+9.00 to +25.00)"
    assert row["alerts"] == "130 of 140" and row["days"] == "45"


def test_alert_rows_too_few_days_unknown_type_and_none():
    (row,) = page.alert_rows({"alerts": [alert_entry(
        type="new_kind", verdict="too_few_days", days=9, hit_rate=None,
        base_rate=None, diff=None)]})
    assert row["type"] == "new_kind"
    assert row["verdict"] == "Too few days (9 of 40)"
    assert row["wider_after"] == page._fmt.NO_READING
    assert row["difference"] == page._fmt.NO_READING
    assert page.alert_rows({"alerts": None}) == [] and page.alert_rows(None) == []


def test_alert_columns_use_whole_words():
    labels = " ".join(c["label"] for c in page.alert_columns())
    for short in ("UOA", "uoa", "vs.", "%ile"):
        assert short not in labels


def test_dropped_text():
    assert page.dropped_text({"dropped": {"horizon": 3, "history": 0, "price": 1,
                                          "base": 0}}) == \
        "3 too late in the session, 1 with no price"
    assert page.dropped_text({"dropped": dict.fromkeys(
        ("price", "horizon", "history", "base"), 0)}) == ""
    assert page.dropped_text({}) == ""


def _service_literal(name):
    import ast
    import pathlib
    src = (pathlib.Path(__file__).resolve().parents[2] / "services" / "options_svc"
           / "model_health.py").read_text(encoding="utf-8")
    for node in ast.parse(src).body:
        if isinstance(node, ast.Assign) and any(
                getattr(t, "id", None) == name for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError(name)


def test_alert_words_match_the_service():
    assert page.ALERT_WORDS == _service_literal("ALERT_WORDS")
    assert page.DROP_WORDS == _service_literal("DROP_WORDS")


def test_range_rows_carry_the_live_score_when_something_was_said():
    said = {"days": 12, "coverage": 0.75, "verdict_implied": "too_few_days"}
    out = page.range_rows({"range": [range_entry(live=said), range_entry(live=None)]})
    assert out[0]["live_implied"] == "Too few days (12 of 40)"
    assert out[0]["live_coverage"] == "75%" and out[0]["live_days"] == "12"
    assert out[1]["live_implied"] == page.LIVE_NONE
    assert {"live_implied", "live_coverage", "live_days"} <= {
        c["name"] for c in page.range_columns()}
