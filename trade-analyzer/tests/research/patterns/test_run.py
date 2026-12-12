"""The whole pipeline from the command line, on made-up stocks."""
import datetime
import json
import pathlib
import re
import subprocess

import pandas as pd
import pytest

from research.patterns import bars, config, report, run
from tests.research.patterns.conftest import bars_frame
from tests.research.patterns.test_bars import FakeSource

UNI = {s: "XLK" for s in ("AAA", "BBB", "CCC", "DDD", "EEE", "FFF")}
ROOT = pathlib.Path(run.__file__).parent
TODAY = datetime.date(2025, 10, 20)           # the day after the made-up bars end
START = "2023-10-20"                          # two traded years, so there is a warm-up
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
    for name in ("report.md", "controls.csv", "trials.jsonl", *VARIANT_LEDGERS):
        assert (out / name).exists(), name
    text = (out / "report.md").read_text(encoding="utf-8")
    assert "upper bound" in text and "on the primary run." in text
    assert "pattern stop" in text and "measured move" in text


def test_two_runs_give_the_same_ledger_and_log_two_trials(out):
    names = [*VARIANT_LEDGERS, "controls.csv"]
    first = {n: (out / n).read_bytes() for n in names}
    assert run.main(["ablation"], out_dir=out, universe=UNI) == 0
    assert {n: (out / n).read_bytes() for n in names} == first
    assert report.count_trials(out / "trials.jsonl") == 2
    trial = json.loads((out / "trials.jsonl").read_text(encoding="utf-8").splitlines()[1])
    assert {"time", "git_commit", "config_hash", "snapshot", "variants", "adds_edge"} <= set(trial)
    assert set(trial["variants"]["all_three"]) == {"n", "expectancy_r", "mean_excess_ret"}
    assert "1 earlier trials" in (out / "report.md").read_text(encoding="utf-8")


def test_every_ledger_row_has_regime_features_and_index_return(out):
    led = pd.read_csv(out / "ledger-all_three.csv")
    assert len(led) > 0, "the walks must give gated trades for this to mean anything"
    assert led[["regime_at_entry", "index_ret", "excess_ret"]].notna().all().all()
    assert {"trend_rs_spy", "trend_rs_sector", "pat_retrace"} <= set(led.columns)
    assert led["trend_rs_sector"].notna().all()
    assert set(led["symbol"]) <= set(UNI), "the index and sector funds are never traded"


def test_the_ledger_holds_only_gated_trades(out, loose):
    led = pd.read_csv(out / "ledger-all_three.csv")
    assert led["trend_aligned_long"].all()
    assert set(led["regime_at_entry"]) <= set(loose["regime"]["allowed_long"])


def test_no_variant_trades_before_the_start_and_the_labels_are_ready_by_then(out):
    for name in VARIANT_LEDGERS:
        led = pd.read_csv(out / name)
        assert len(led) > 0 and led["signal_date"].min() >= START, name
    snap = bars.load_snapshot(bars.latest_snapshot(out))
    assert snap.bars["SPY"].index[0] < pd.Timestamp(START)
    labels = run._layers(snap, config.load(), UNI)[2]
    assert labels[START:].notna().all()
    text = (out / "report.md").read_text(encoding="utf-8")
    assert f"Trades are taken from {START}" in text
    assert "no_regime" not in text


def test_an_early_signal_exists_and_is_left_out(out):
    """Without this the test above could pass on a stretch that had no signals."""
    snap, cfg = bars.load_snapshot(bars.latest_snapshot(out)), config.load()
    dates = [s.date for sym in UNI
             for s in run.signals.detect(run.PATTERN, sym, snap.bars[sym], cfg)]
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
    for p in ROOT.glob("*.py"):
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
