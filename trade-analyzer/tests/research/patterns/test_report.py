"""Metrics, the fixed verdict, the trial log, the report's words, the regime plot."""
import numpy as np
import pandas as pd
import pytest

from research.patterns import config, pairs, regime, report, rules

GOOD = {"n": 150, "win_rate": 0.5, "avg_r": 0.5, "expectancy_r": 0.40,
        "max_drawdown_r": 5.0, "mean_ret": 0.02, "mean_excess_ret": 0.01}
CONTROLS = pd.DataFrame({"draw": range(200), "n": 150, "mean_r_net": np.linspace(0.0, 0.2, 200),
                         "mean_excess_ret": 0.001, "unmatched": 0})
VCFG = {"min_trades": 100, "control_percentile": 95.0}


def ledger(r_net, r_gross, excess, exit, symbol=None, regime_at_entry="range"):
    return pd.DataFrame({
        "symbol": symbol or ["AAA"] * len(r_net), "r_net": r_net, "r_gross": r_gross,
        "ret": excess, "excess_ret": excess, "exit_date": pd.to_datetime(exit),
        "regime_at_entry": regime_at_entry}).astype({"r_net": float, "r_gross": float})


def test_metrics_on_a_known_ledger():
    led = ledger([1.0, -1.0, 2.0, -0.5], [1.1, -0.9, 2.1, -0.4], [0.02, -0.01, 0.03, 0.0],
                 ["2026-01-05", "2026-01-06", "2026-01-07", "2026-01-08"])
    m = report.metrics(led)
    assert m["n"] == 4 and m["win_rate"] == 0.5
    assert m["expectancy_r"] == pytest.approx(0.375) and m["avg_r"] == pytest.approx(0.475)
    assert m["max_drawdown_r"] == pytest.approx(1.0)
    assert m["mean_excess_ret"] == pytest.approx(0.01)


def test_drawdown_counts_losses_from_the_start_and_follows_exit_order():
    led = ledger([3.0, -1.0, -1.0], [0.0] * 3, [0.0] * 3,
                 ["2026-01-09", "2026-01-05", "2026-01-06"])
    assert report.metrics(led)["max_drawdown_r"] == pytest.approx(2.0)


def test_metrics_of_an_empty_ledger():
    m = report.metrics(ledger([], [], [], []))
    assert m["n"] == 0 and m["expectancy_r"] is None and m["max_drawdown_r"] is None


def test_by_group_splits_by_regime_and_by_exit_year():
    led = ledger([1.0, 2.0], [1.0, 2.0], [0.0, 0.0], ["2025-12-30", "2026-01-02"])
    assert report.by_group(led, "regime_at_entry")["range"]["n"] == 2
    years = report.by_group(led, led["exit_date"].dt.year)
    assert {k: v["expectancy_r"] for k, v in years.items()} == {"2025": 1.0, "2026": 2.0}


def test_the_verdict_passes_only_when_all_four_hold():
    v = report.verdict(GOOD, GOOD, CONTROLS, VCFG)
    assert v["adds_edge"] is True and all(v["checks"].values())
    assert v["control_threshold"] == pytest.approx(0.19)


@pytest.mark.parametrize("change, failed", [
    ({"expectancy_r": -0.01}, {"positive_expectancy", "beats_control"}),
    ({"mean_excess_ret": -0.001}, {"positive_excess"}),
    ({"n": 99}, {"enough_trades"}),
    ({"expectancy_r": 0.10}, {"beats_control"})])
def test_each_check_can_fail_the_verdict(change, failed):
    v = report.verdict({**GOOD, **change}, {**GOOD, **change}, CONTROLS, VCFG)
    assert {k for k, ok in v["checks"].items() if not ok} == failed
    assert v["adds_edge"] is False


def test_the_control_check_and_the_count_read_only_matched_trades():
    v = report.verdict(GOOD, {**GOOD, "expectancy_r": 0.1, "n": 40}, CONTROLS, VCFG)
    assert v["checks"] == {"positive_expectancy": True, "positive_excess": True,
                           "beats_control": False, "enough_trades": False}


def test_no_trades_or_no_controls_is_no_edge():
    empty = report.metrics(ledger([], [], [], []))
    assert report.verdict(empty, empty, CONTROLS, VCFG)["adds_edge"] is False
    v = report.verdict(GOOD, GOOD, CONTROLS.assign(mean_r_net=np.nan), VCFG)
    assert v["checks"]["beats_control"] is False and v["control_threshold"] is None


def test_ledger_hash_changes_with_one_value_and_not_with_a_reload(tmp_path):
    led = ledger([1.0, -1.0], [1.1, -0.9], [0.02, -0.01], ["2026-01-05", "2026-01-06"])
    led.to_pickle(tmp_path / "x.pkl")
    assert report.ledger_hash(pd.read_pickle(tmp_path / "x.pkl")) == report.ledger_hash(led)
    led.loc[0, "r_net"] = 1.001
    assert report.ledger_hash(pd.read_pickle(tmp_path / "x.pkl")) != report.ledger_hash(led)


def test_trial_log_appends_and_counts(tmp_path):
    path = tmp_path / "trials.jsonl"
    assert report.count_trials(path) == 0
    report.append_trial(path, {"b": 1, "a": None})
    report.append_trial(path, {"a": 2})
    assert report.count_trials(path) == 2
    assert path.read_text(encoding="utf-8").splitlines()[0] == '{"a": null, "b": 1}'


def a_run(survivorship_free=False, pattern="bull_flag", window="recent", **change):
    primary, table = {**GOOD, **change}, pairs.halves()[pattern].table
    cell = {"primary": primary, "by_regime": {"range": GOOD}, "by_year": {"2025": GOOD},
            "skipped": {"gap_too_large": 3}}
    empty = {k: None for k in GOOD} | {"n": 0}
    return {
        "pattern": pattern, "window": window,
        "rules": rules.for_pattern(pattern, config.load()),
        "likeness": {"pattern_atr_pct": 2.28, "pool_atr_pct": 2.76, "pool_size": 11},
        "chance": {"found": 2392, "shuffled": [2300, 2360, 2440]},
        "meta": {"source": "schwab", "fetched": "2026-12-12", "adjusted": "split",
                 "survivorship_free": survivorship_free, "years": 5, "key": "abc",
                 "symbols_requested": 180, "symbols_returned": 171,
                 "dropped": {"CTVA": "suspect_split"},
                 "trade_start": "2021-12-12",
                 "first": {"AAA": "2020-10-01"}, "last": {"AAA": "2026-12-11"}},
        "config_hash": "cfg1", "git_commit": "deadbeef", "trials_before": 2, "tests": 3,
        "lucky_pass_pct": 8.0, "support": None, "settings": config.load()[table],
        "variants": {"all_three": cell, "trend_only": {**cell, "primary": empty}},
        "secondary": {"all_three, pattern stop": cell}, "controls": CONTROLS, "matched": primary,
        "verdict": report.verdict(primary, primary, CONTROLS, VCFG),
        "ledger_hashes": {"all_three": "h1"}}


def test_report_states_the_upper_bound_and_the_verdict():
    text = report.render_report(a_run(expectancy_r=0.1))
    assert ("These figures are an upper bound: the universe holds only stocks that "
            "survived.") in text
    assert "**No measured edge for the bull flag.**" in text
    for fact in ("171 of 180", "split", "2026-12-12", "CTVA", "cfg1", "h1",
                 "gap_too_large", "2 earlier trials"):
        assert fact in text, fact


def test_report_drops_the_note_on_survivorship_free_data_and_can_pass():
    text = report.render_report(a_run(survivorship_free=True))
    assert "upper bound" not in text
    assert "upper bound" not in text


SAID = {
    ("recent", False): "No measured edge for the pullback.",
    ("recent", True): "The pullback passed on the recent years. Not confirmed until the "
                      "sealed years are run.",
    ("sealed", False): "Not confirmed: the pullback failed on the sealed years.",
    ("sealed", True): "Edge measured for the pullback on both windows",
}


@pytest.mark.parametrize("window, passed", SAID)
def test_the_headline_names_the_pattern_and_the_window(window, passed):
    for free, bound in ((False, ", as an upper bound."), (True, ".")):
        a = a_run(pattern="pullback", window=window, survivorship_free=free)
        a["verdict"] = {**a["verdict"], "adds_edge": passed}
        want = SAID[window, passed] + (bound if (window, passed) == ("sealed", True) else "")
        text = report.render_report(a)
        assert f"**{want}**" in text and text.startswith("# Pullback ablation")
        assert "flag" not in text
        assert [x for k, x in SAID.items() if x in text] == [SAID[window, passed]]


def test_a_pullback_report_says_its_survivor_bias_is_the_larger_kind():
    note = "A dip that never recovered"
    assert note in report.render_report(a_run(pattern="pullback"))
    assert note not in report.render_report(a_run())
    assert note not in report.render_report(a_run(pattern="pullback", survivorship_free=True))


def test_report_says_when_returns_leave_out_dividends():
    note = "Returns leave out dividends"
    assert note in report.render_report(a_run())
    full = a_run()
    full["meta"]["adjusted"] = "split_and_dividend"
    assert note not in report.render_report(full)


def test_regime_plot_is_self_contained():
    days = pd.bdate_range("2024-01-01", periods=40)
    labels = pd.Series([np.nan] * 4 + [x for x in regime.LABELS for _ in range(9)],
                       index=days, dtype=object)
    page = report.regime_plot_html(pd.Series(np.linspace(100, 120, 40), index=days), labels)
    assert "<svg" in page and "http" not in page and "<script" not in page
    for label in regime.LABELS:
        assert label in page
    assert page.count("<rect") >= 4 and "2024" in page


def test_a_double_bottom_report_says_what_it_was_compared_with():
    text = report.render_report(a_run(pattern="double_bottom"))
    assert text.startswith("# Double bottom ablation")
    assert ("similar stocks that turned up from an ordinary low on that day or in the "
            "5 sessions before it, with no double bottom of their own") in text
    assert ("The market label is not a filter for this pattern, so regime_trend repeats "
            "trend_only.") in text
    assert "A set may also pick the trade itself" in text
    assert "flag" not in text and "dip" not in text.lower()


def test_the_first_two_reports_keep_their_comparison_and_their_filter():
    for pattern, name in (("bull_flag", "bull flag"), ("pullback", "pullback")):
        text = report.render_report(a_run(pattern=pattern))
        assert f"similar stocks with no recent {name}, each on" in text
        assert "not a filter" not in text and "ordinary" not in text
        assert "the trade itself" not in text


def test_every_report_says_how_many_shapes_luck_makes():
    for pattern in ("bull_flag", "pullback", "double_bottom"):
        assert ("Signals found: 2392. With each stock's days shuffled: lowest 2300, average "
                "2367, highest 2440 of 3.") in report.render_report(a_run(pattern=pattern))


def test_the_report_says_how_alike_the_two_sides_were():
    assert ("Average daily range as a percent of price: 2.28 for the matched trades, 2.76 for "
            "the stocks they were compared with, a typical 11 for each trade.") in (
        report.render_report(a_run()))


def test_a_report_without_shuffles_or_matches_still_renders():
    a = a_run()
    a["chance"] = {"found": 7, "shuffled": []}
    a["likeness"] = dict.fromkeys(a["likeness"])
    text = report.render_report(a)
    assert "Signals found: 7." in text and "shuffled" not in text


def test_a_short_report_speaks_of_selling():
    text = report.render_report(a_run(pattern="double_top"))
    assert text.startswith("# Double top ablation")
    for said in ("sold short", "measured against shorting the index",
                 "fee to borrow the shares and the dividends a short seller owes are not "
                 "charged, so the profit shown is overstated",
                 "Companies that failed are missing", "works the other way",
                 "similar stocks that turned down from an ordinary high on that day"):
        assert said in text, said
    assert "upper bound" not in text and "turned up" not in text
    assert "A dip that never" not in report.render_report(a_run(pattern="rally"))
    text = report.render_report(a_run(pattern="bear_flag", survivorship_free=True))
    assert "overstated" in text and "Companies that failed" not in text


def test_no_bullish_report_speaks_of_selling_short():
    for pattern in ("bull_flag", "pullback", "double_bottom"):
        text = report.render_report(a_run(pattern=pattern))
        assert "short seller" not in text and "sold short" not in text


def test_a_short_confirmed_on_both_windows_is_said_without_its_borrowing_costs():
    a = a_run(pattern="rally", window="sealed")
    a["verdict"] = {**a["verdict"], "adds_edge": True}
    assert report.headline(a) == ("Edge measured for the rally on both windows, with "
                                  "borrowing costs left out.")


def test_the_report_says_how_many_passes_luck_would_give():
    text = report.render_report({**a_run(), "tests": 8, "lucky_pass_pct": 8.0})
    assert ("8 different tests have now been run on the recent years. Luck alone would be "
            "expected to pass about 0.6 of them, so a pass counts only if the sealed years "
            "agree.") in text
    assert "1 test has now been run on" in report.render_report({**a_run(), "tests": 1})


def test_a_rerun_on_the_same_settings_is_not_a_new_test(tmp_path):
    log = tmp_path / "trials.jsonl"
    assert report.tests_so_far(log) == set()
    for record in ({"config_hash": "old"},                         # trial 1's short record
                   {"pattern": "bull_flag", "window": "recent",
                    "config_hash": "6d2f2b290217a020"},            # and its repeat
                   {"pattern": "rally", "window": "recent", "config_hash": "a"},
                   {"pattern": "rally", "window": "recent", "config_hash": "a"},
                   {"pattern": "rally", "window": "recent", "config_hash": "b"},
                   {"pattern": "rally", "window": "sealed", "config_hash": "c"}):
        report.append_trial(log, record)
    assert report.tests_so_far(log) == {
        ("bull_flag", "6d2f2b290217a020"), ("rally", "a"), ("rally", "b")}


# ── support: read beside the verdict, never by it ────────────────────────────────────
def test_a_made_up_support_is_found_and_a_random_one_is_not():
    rng = np.random.default_rng(3)
    r, versus = rng.normal(0.0, 1.0, 400), np.full(400, 0.1)
    ratio = rng.uniform(0.5, 1.5, 400)
    got = report.support(r, versus, ratio, 1.0, 500, 95.0)
    assert got["more"] is False and got["strong"]["n"] + got["weak"]["n"] == 400
    got = report.support(r + (ratio >= 1.0), versus, ratio, 1.0, 500, 95.0)
    assert got["more"] is True and got["beats_random_pct"] >= 95
    assert got["strong"]["lead"] == pytest.approx(got["strong"]["r"] - 0.1)
    # The wrong way round is no support, however clear.
    assert report.support(r - 2 * (ratio >= 1.0), versus, ratio, 1.0, 500, 95.0)["more"] is False


def test_support_leaves_out_what_has_no_reading_and_splits_at_the_setting():
    got = report.support(np.array([1.0, 2.0, 3.0, 9.0, 9.0]), np.array([0.0, 0.0, 0.0, 0.0, np.nan]),
                         np.array([0.99, 1.0, 1.4, np.nan, 2.0]), 1.0, 50, 95.0)
    assert (got["weak"]["n"], got["strong"]["n"]) == (1, 2)
    assert got["strong"]["lead"] == 2.5 and got["weak"]["lead"] == 1.0


@pytest.mark.parametrize("ratio", [[2.0, 2.0], [0.5, 0.5], [np.nan, np.nan]])
def test_support_with_one_side_empty_says_nothing(ratio):
    got = report.support(np.ones(2), np.zeros(2), np.array(ratio), 1.0, 50, 95.0)
    assert got["more"] is False and got["beats_random_pct"] is None


SUPPORT = {"words": "volume, as a multiple of usual", "at": 1.0, "more": True, "recent": None,
           "beats_random_pct": 97.0, "needed_pct": 95.0,
           "strong": {"n": 90, "r": 0.3, "versus": 0.1, "lead": 0.2},
           "weak": {"n": 60, "r": 0.1, "versus": 0.1, "lead": 0.0}}


def test_the_report_gives_support_only_to_a_pattern_that_passed():
    good = report.render_report({**a_run(), "support": SUPPORT})
    assert "## What supports a signal (the verdict does not read this)" in good
    assert "| 1.00 or more | 90 | 0.30 | 0.10 | 0.20 |" in good
    assert "counts as support on these years" in good
    bad = report.render_report({**a_run(expectancy_r=-0.1), "support": SUPPORT})
    assert "The pattern failed, so this counts for nothing" in bad
    weak = report.render_report({**a_run(), "support": {**SUPPORT, "more": False}})
    assert "does not count as support" in weak
    assert "What supports a signal" not in report.render_report(a_run())


@pytest.mark.parametrize("here, recent, said", [
    (True, True, "counts as support: it held on the recent years and on these"),
    (True, False, "does not count as support: it did not hold on the recent years"),
    (False, True, "does not count as support"), (False, False, "does not count as support")])
def test_support_must_hold_on_both_windows(here, recent, said):
    text = report.render_report({**a_run(window="sealed"),
                                 "support": {**SUPPORT, "more": here, "recent": recent}})
    assert said in text and "must agree" not in text
    assert ("Volume counts as support" in text) is (here and recent)


def test_a_share_just_short_is_not_rounded_up_to_enough():
    near = {**SUPPORT, "more": False, "beats_random_pct": 94.95}
    text = report.render_report({**a_run(), "support": near})
    assert "94.95% of random splits" in text and "95% is needed" in text


def test_the_words_follow_the_settings():
    run = a_run(pattern="bullish_candle")
    run["settings"] = {**run["settings"], "dip_bars": 8}
    assert "a strong up day off a low of 8 sessions" in report.render_report(run)
