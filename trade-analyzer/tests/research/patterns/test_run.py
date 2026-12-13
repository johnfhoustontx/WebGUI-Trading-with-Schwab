"""The whole pipeline from the command line, on made-up stocks."""
import datetime
import json
import pathlib
import re
import subprocess

import pandas as pd
import pytest

from research.patterns import bars, config, pairs, report, rules, run, variants
from tests.research.patterns.conftest import bars_frame
from tests.research.patterns.test_bars import FakeSource

UNI = {s: "XLK" for s in ("AAA", "BBB", "CCC", "DDD", "EEE", "FFF")}
ROOT = pathlib.Path(run.__file__).parent
TODAY = datetime.date(2025, 10, 20)           # the day after the made-up bars end
START = "2023-10-20"                          # two traded years, so there is a warm-up
FIRST = "trial-001-bull_flag-recent"
VARIANT_LEDGERS = [f"ledger-{v}.csv" for v in (
    "pattern_only", "trend_only", "regime_trend", "all_three")]


def frames():
    out = {s: bars_frame(1250, seed=i, drift=0.0015, vol=0.025) for i, s in enumerate(UNI)}
    out["SPY"] = bars_frame(1250, seed=50, drift=0.0006, vol=0.006)
    out["XLK"] = bars_frame(1250, seed=51, drift=0.0006, vol=0.008)
    return out


@pytest.fixture
def loose(monkeypatch):
    """Pattern thresholds a random walk can meet, and few draws, so the run has
    trades to report and stays quick."""
    cfg = config.load()
    cfg = {**cfg, "data": {**cfg["data"], "years": 2},
           "bull_flag": {**cfg["bull_flag"], "pole_min_pct": 5.0, "max_retrace": 0.9},
           "control": {**cfg["control"], "draws": 20},
           "regime": {**cfg["regime"], "breadth_min": 20.0}}
    monkeypatch.setattr(config, "load", lambda: cfg)
    return cfg


@pytest.fixture
def out(tmp_path, loose):
    assert run.main(["fetch"], source=FakeSource(frames()), out_dir=tmp_path, universe=UNI,
                    today=TODAY) == 0
    assert run.main(["ablation"], out_dir=tmp_path, universe=UNI) == 0
    return tmp_path


def test_fetch_then_ablation_writes_everything(out):
    for name in ("report.md", "controls.csv", *VARIANT_LEDGERS):
        assert (out / FIRST / name).exists(), name
    assert (out / "trials.jsonl").exists()
    text = (out / FIRST / "report.md").read_text(encoding="utf-8")
    assert "upper bound" in text and "No measured edge for the bull flag." in text
    assert "pattern stop" in text and "measured move" in text


def test_two_runs_give_the_same_ledger_and_log_two_trials(out):
    names = [*VARIANT_LEDGERS, "controls.csv"]
    first = {n: (out / FIRST / n).read_bytes() for n in names}
    assert run.main(["ablation"], out_dir=out, universe=UNI) == 0
    second = out / "trial-002-bull_flag-recent"
    assert {n: (second / n).read_bytes() for n in names} == first
    assert report.count_trials(out / "trials.jsonl") == 2
    trial = json.loads((out / "trials.jsonl").read_text(encoding="utf-8").splitlines()[1])
    assert {"time", "git_commit", "config_hash", "snapshot", "variants", "adds_edge", "pattern",
            "window"} <= set(trial)
    assert set(trial["variants"]["all_three"]) == {"n", "expectancy_r", "mean_excess_ret"}
    assert "1 earlier trials" in (second / "report.md").read_text(encoding="utf-8")


def test_every_ledger_row_has_regime_features_and_index_return(out):
    led = pd.read_csv(out / FIRST / "ledger-all_three.csv")
    assert len(led) > 0, "the walks must give gated trades for this to mean anything"
    assert led[["regime_at_entry", "index_ret", "excess_ret"]].notna().all().all()
    assert {"trend_rs_spy", "trend_rs_sector", "pat_retrace"} <= set(led.columns)
    assert led["trend_rs_sector"].notna().all()
    assert set(led["symbol"]) <= set(UNI), "the index and sector funds are never traded"


def test_the_ledger_holds_only_gated_trades(out, loose):
    led = pd.read_csv(out / FIRST / "ledger-all_three.csv")
    assert led["trend_aligned_long"].all()
    assert set(led["regime_at_entry"]) <= set(loose["regime"]["allowed_long"])


def test_no_variant_trades_before_the_start_and_the_labels_are_ready_by_then(out):
    for name in VARIANT_LEDGERS:
        led = pd.read_csv(out / FIRST / name)
        assert len(led) > 0 and led["signal_date"].min() >= START, name
    snap = bars.load_snapshot(bars.latest_snapshot(out))
    assert snap.bars["SPY"].index[0] < pd.Timestamp(START)
    labels = run._layers(snap, config.load(), UNI)[2]
    assert labels[START:].notna().all()
    text = (out / FIRST / "report.md").read_text(encoding="utf-8")
    assert f"Trades are taken from {START}" in text
    assert "no_regime" not in text


def test_an_early_signal_exists_and_is_left_out(out):
    """Without this the test above could pass on a stretch that had no signals."""
    snap, cfg = bars.load_snapshot(bars.latest_snapshot(out)), config.load()
    dates = [s.date for sym in UNI
             for s in run.signals.detect("bull_flag", sym, snap.bars[sym], cfg)]
    assert min(dates) < pd.Timestamp(START) < max(dates)


def test_a_warm_up_too_short_for_the_labels_is_said(out, loose, capsys):
    loose["regime"]["vol_ref_window"] = 400
    assert run.main(["regime-plot"], out_dir=out, universe=UNI) == 0
    assert "no market label" in capsys.readouterr().out


def test_a_snapshot_from_before_the_warm_up_is_refused(out, capsys):
    path = bars.latest_snapshot(out)
    old = bars.load_snapshot(path)
    del old.meta["trade_start"]
    bars.save_snapshot(old, out)
    assert run.main(["ablation"], out_dir=out, universe=UNI) == 1
    assert "fetch again" in capsys.readouterr().out
    assert report.count_trials(out / "trials.jsonl") == 1


def test_fetch_fails_when_the_index_is_missing(tmp_path, capsys):
    short = frames()
    del short["SPY"]
    assert run.main(["fetch"], source=FakeSource(short), out_dir=tmp_path, universe=UNI) == 1
    assert "SPY" in capsys.readouterr().out
    assert bars.latest_snapshot(tmp_path) is None, "a snapshot nothing can run on is not kept"


def test_ablation_without_a_snapshot_says_to_fetch(tmp_path, capsys):
    assert run.main(["ablation"], out_dir=tmp_path, universe=UNI) == 1
    assert "fetch" in capsys.readouterr().out


def test_regime_plot_writes_a_page_and_logs_no_trial(out):
    before = report.count_trials(out / "trials.jsonl")
    assert run.main(["regime-plot"], out_dir=out, universe=UNI) == 0
    assert "<svg" in (out / "regime.html").read_text(encoding="utf-8")
    assert report.count_trials(out / "trials.jsonl") == before


@pytest.mark.parametrize("status, want", [("", "abc"), (" M x.py\n", "abc-dirty")])
def test_the_commit_shows_uncommitted_code(monkeypatch, status, want):
    def git(args, **kw):
        out = "abc\n" if "rev-parse" in args else status
        return subprocess.CompletedProcess(args, 0, stdout=out)
    monkeypatch.setattr(run.subprocess, "run", git)
    assert run._git_commit() == want


def test_the_package_imports_nothing_from_services_or_webgui():
    for p in ROOT.rglob("*.py"):
        assert not re.search(r"^\s*(from|import)\s+(services|webgui)\b",
                             p.read_text(encoding="utf-8"), re.M), p.name


def test_every_setting_is_read_by_the_code():
    src = "".join(p.read_text(encoding="utf-8") for p in ROOT.glob("*.py")
                  if p.name != "config.py")
    for table, keys in config.DEFAULTS.items():
        assert f'"{table}"' in src, table
        if table == "time_limit_bars":       # keyed by the regime label itself
            continue
        for key in keys:
            assert f'"{key}"' in src, f"{table}.{key} is never read"


def test_every_pattern_s_setting_is_read_by_its_own_plug_in():
    for half in pairs.halves().values():
        src = (ROOT / "plugins" / f"{half.table}.py").read_text(encoding="utf-8")
        named = {half.pair.rules.hold, half.pair.rules.quiet}
        for key in config.load()[half.table]:
            assert f'"{key}"' in src or key in named, f"{half.table}.{key} is never read"


def test_each_run_writes_its_own_folder(out):
    before = {p.name: p.read_bytes() for p in (out / FIRST).iterdir()}
    assert run.main(["ablation", "--pattern", "pullback"], out_dir=out, universe=UNI) == 0
    second = out / "trial-002-pullback-recent"
    assert {p.name for p in second.iterdir()} == set(before) == {
        "report.md", "controls.csv", *VARIANT_LEDGERS}
    assert {p.name: p.read_bytes() for p in (out / FIRST).iterdir()} == before
    trials = [json.loads(x) for x in
              (out / "trials.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [(t["pattern"], t["window"]) for t in trials] == [
        ("bull_flag", "recent"), ("pullback", "recent")]


def test_the_pullback_runs_end_to_end(out):
    assert run.main(["ablation", "--pattern", "pullback"], out_dir=out, universe=UNI) == 0
    folder = out / "trial-002-pullback-recent"
    for name in VARIANT_LEDGERS:
        led = pd.read_csv(folder / name)
        assert len(led) > 0 and led["bars_held"].max() == 5, name
        assert set(led["target_mode"]) == {"none"}
    text = (folder / "report.md").read_text(encoding="utf-8")
    assert "all_three, first close above the 5-day average" in text
    assert "bull flag" not in text.lower() and "pullback" in text


class NeverAsked(FakeSource):
    def fetch(self, symbol, years):
        raise AssertionError("the sealed years must not be asked for")


def test_sealed_fetch_and_run_are_refused_without_a_pass(out, capsys):
    sealed = ["--pattern", "pullback", "--window", "sealed"]
    files = sorted(p.name for p in out.iterdir())
    for command in ("fetch", "ablation", "regime-plot"):
        assert run.main([command, *sealed], source=NeverAsked({}), out_dir=out,
                        universe=UNI, today=TODAY) == 1, command
        assert "sealed" in capsys.readouterr().out
    assert sorted(p.name for p in out.iterdir()) == files
    assert report.count_trials(out / "trials.jsonl") == 1


@pytest.fixture
def opened(out, loose):
    """A log that says the pullback passed, and a sealed file made for it."""
    loose["sealed"] = {"start": "2022-06-01", "end": "2023-10-19"}
    report.append_trial(out / "trials.jsonl", {
        "pattern": "pullback", "window": "recent", "adds_edge": True,
        "config_hash": config.config_hash(loose, "pullback")})
    assert run.main(["fetch", "--pattern", "pullback", "--window", "sealed"],
                    source=FakeSource(frames()), out_dir=out, universe=UNI, today=TODAY) == 0
    return out


SEALED = ["ablation", "--pattern", "pullback", "--window", "sealed"]


def test_the_sealed_years_run_once(opened, capsys):
    assert run.main(SEALED, out_dir=opened, universe=UNI) == 0
    led = pd.read_csv(opened / "trial-003-pullback-sealed" / "ledger-trend_only.csv")
    assert len(led) > 0 and led["exit_date"].max() <= "2023-10-19"
    assert led["signal_date"].min() >= "2022-06-01"
    capsys.readouterr()
    assert run.main(SEALED, out_dir=opened, universe=UNI) == 1
    assert "once" in capsys.readouterr().out
    assert report.count_trials(opened / "trials.jsonl") == 3


def test_a_sealed_run_that_fails_partway_is_not_logged(opened, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(report, "render_report", lambda r: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            run.main(SEALED, out_dir=opened, universe=UNI)
    assert report.count_trials(opened / "trials.jsonl") == 2
    assert run.main(SEALED, out_dir=opened, universe=UNI) == 0


def test_a_snapshot_of_the_wrong_window_is_refused(opened, capsys):
    sealed, recent = (str(bars.latest_snapshot(opened, w)) for w in ("sealed", "recent"))
    for command in ("ablation", "regime-plot"):
        assert run.main([command, "--snapshot", sealed], out_dir=opened, universe=UNI) == 1
        assert "sealed" in capsys.readouterr().out
    assert run.main([*SEALED, "--snapshot", recent], out_dir=opened, universe=UNI) == 1
    assert report.count_trials(opened / "trials.jsonl") == 2


def test_a_recent_window_that_reaches_the_sealed_years_is_refused(out, loose, capsys):
    """More years of trades, from Settings, must not open the sealed ones by the back door."""
    files = sorted(p.name for p in out.iterdir())
    loose["sealed"]["end"] = START                        # the first recent trade date
    assert run.main(["fetch"], source=NeverAsked({}), out_dir=out, universe=UNI,
                    today=TODAY) == 1
    assert "sealed" in capsys.readouterr().out
    # A file fetched with other settings is refused too, whatever the settings say now.
    for command in ("ablation", "regime-plot"):
        assert run.main([command], out_dir=out, universe=UNI) == 1
        assert "sealed" in capsys.readouterr().out
    assert sorted(p.name for p in out.iterdir()) == files
    loose["sealed"]["end"] = "2023-10-19"                 # the day before is fine
    assert run.main(["ablation"], out_dir=out, universe=UNI) == 0


def test_the_shipped_windows_do_not_touch():
    cfg = config.DEFAULTS
    start = bars.trade_window("recent", cfg, datetime.date(2026, 12, 12))[0]
    assert start > bars.trade_window("sealed", cfg, datetime.date(2026, 12, 12))[1]


def test_the_run_trades_the_control_by_the_pattern_s_own_rules(out, loose, monkeypatch):
    loose["control"]["min_matches"] = 1                   # six stocks never give five
    seen, real = {}, variants.control_sets
    traded, simulate = [], run.simulate

    def control_spy(*args, **kw):
        seen["rules"], seen["out"] = args[-1], real(*args, **kw)
        return seen["out"]

    def simulate_spy(*args, **kw):
        traded.append(kw["rules"])
        return simulate(*args, **kw)
    monkeypatch.setattr(run.variants, "control_sets", control_spy)
    monkeypatch.setattr(run, "simulate", simulate_spy)
    assert run.main(["ablation", "--pattern", "pullback"], out_dir=out, universe=UNI) == 0
    own = rules.for_pattern("pullback", loose)
    assert seen["rules"] == own and (seen["out"][0]["n"] > 0).all()
    other = rules.secondary("pullback", loose)["first close above the 5-day average"]["rules"]
    assert traded.count(own) == 4 and traded.count(other) == 2 and len(traded) == 6


def test_the_double_bottom_runs_end_to_end(out, loose, monkeypatch):
    loose["double"] = {**loose["double"], "tolerance_pct": 8.0}      # six stocks, few shapes
    loose["control"]["min_matches"] = 1
    seen, real, real_verdict = {}, variants.control_sets, report.verdict

    def spy(*args, **kw):
        controls, kept = real(*args, **kw)
        kept[:] = [i % 2 == 0 for i in range(len(kept))]   # six stocks rarely match
        seen.update(ledger=args[0], found=args[4], turns=kw["turns"], out=(controls, kept))
        return seen["out"]

    def verdict_spy(everyone, matched, *args):
        seen.update(everyone=everyone, matched=matched)
        return real_verdict(everyone, matched, *args)
    monkeypatch.setattr(run.report, "verdict", verdict_spy)
    monkeypatch.setattr(run.variants, "control_sets", spy)
    assert run.main(["ablation", "--pattern", "double_bottom"], out_dir=out, universe=UNI) == 0
    folder = out / "trial-002-double_bottom-recent"
    led = {n: pd.read_csv(folder / n) for n in VARIANT_LEDGERS}
    assert len(led["ledger-all_three.csv"]) > 0 and len(led["ledger-pattern_only.csv"]) > 0
    for name, rows in led.items():
        assert (rows["bars_held"] <= 20).all() and set(rows["target_mode"]) <= {"none"}, name
    gated = led["ledger-all_three.csv"]
    assert ((gated["trend_above_50"] == 0) & (gated["trend_stack_up"] == 0)
            & (gated["trend_rs_spy"] < 0)).all()
    drop = {"variant"}
    pd.testing.assert_frame_equal(led["ledger-trend_only.csv"].drop(columns=drop),
                                  led["ledger-regime_trend.csv"].drop(columns=drop))
    # What the comparison was given, worked out again from the snapshot.
    snap = bars.load_snapshot(bars.latest_snapshot(out))
    _, stocks, _ = run._layers(snap, loose, UNI)
    found = {s: run.signals.detect("double_bottom", s, f, loose) for s, f in stocks.items()}
    assert seen["found"] == found
    assert seen["turns"] == {s: run.signals.turns("double_bottom", f, loose)
                             for s, f in stocks.items()}
    start = pd.Timestamp(START)
    late = sum(s.date >= start for sigs in found.values() for s in sigs)
    luck = run.chance.counts("double_bottom", stocks, start, loose)
    assert 0 < late < sum(map(len, found.values()))
    assert (f"Signals found: {late}. With each stock's days shuffled: lowest {min(luck)}, "
            ) in (folder / "report.md").read_text(encoding="utf-8")
    # The verdict reads every trade for two checks and the matched ones for the others.
    kept = seen["out"][1]
    assert 0 < kept.sum() < len(kept)
    assert seen["everyone"] == report.metrics(seen["ledger"])
    assert seen["matched"] == report.metrics(seen["ledger"][kept])
    text = (folder / "report.md").read_text(encoding="utf-8")
    assert "pattern_only, after the break of the middle peak" in text
    assert re.search(r"Signals found: [1-9]\d*\. With each stock's days shuffled", text)
    assert json.loads((out / "trials.jsonl").read_text().splitlines()[-1])[
        "pattern"] == "double_bottom"


def test_the_other_row_really_enters_at_the_break(out, loose, monkeypatch):
    loose["double"] = {**loose["double"], "tolerance_pct": 8.0}
    entered, simulate = [], run.simulate

    def spy(entries, *args, **kw):
        assert "move" not in kw
        entered.append([(e.symbol, e.date) for e in entries])
        return simulate(entries, *args, **kw)
    monkeypatch.setattr(run, "simulate", spy)
    run.main(["ablation", "--pattern", "double_bottom"], out_dir=out, universe=UNI)
    # pattern_only, its other row, trend_only, regime_trend, all_three, its other row
    assert len(entered) == 6
    assert 0 < len(entered[1]) <= len(entered[0]) and set(entered[1]) != set(entered[0])


def test_a_run_counts_itself_among_the_tests_once(out):
    """The fixture has run the bull flag."""
    def said(number, *command):
        assert run.main(["ablation", *command], out_dir=out, universe=UNI) == 0
        (folder,) = out.glob(f"trial-{number:03d}-*")
        return (folder / "report.md").read_text(encoding="utf-8")
    assert "1 test has now been run on the recent years" in said(2)
    assert "2 different tests have now been run" in said(3, "--pattern", "rally")


def test_a_sealed_run_whose_report_breaks_leaves_no_result_to_read(opened, monkeypatch):
    """Not logged means the sealed years open again, so nothing of them may be on disk."""
    monkeypatch.setattr(report, "render_report", lambda r: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        run.main(SEALED, out_dir=opened, universe=UNI)
    assert not [p for p in opened.rglob("*") if p.is_file() and "-sealed" in p.parent.name]


def test_a_run_with_the_shuffled_count_turned_off_is_still_logged(out, loose):
    loose["chance"] = {**loose["chance"], "shuffles": 0}
    assert run.main(["ablation"], out_dir=out, universe=UNI) == 0
    assert report.count_trials(out / "trials.jsonl") == 2
