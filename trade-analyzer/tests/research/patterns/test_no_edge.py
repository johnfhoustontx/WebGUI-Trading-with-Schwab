"""Is the control fair? On stocks where no pattern can have an edge, a pattern must
not look better than its control, on average or too often.

Each made-up market is one shared random market move plus each stock's own noise, so
real signals cluster on the same days as they do in life. Costs are zero, because the
pattern is charged more than the control and that would hide a bias in its favour.

Thirty small markets catch only a gross unfairness. A control that peeks at triggers
still to come passes here; the pool tests in ``test_variants`` are what catch that.
"""
import copy

import numpy as np
import pandas as pd
import pytest

from research.patterns import (bull_flag, config, double, pullback,  # noqa: F401
                               regime, report, rules, signals, trend, variants)     # (patterns register)
from research.patterns.simulate import simulate

STEPS = 8                                    # price steps inside one day


def _frame(rng, moves, vol, days):
    steps = moves + vol / np.sqrt(STEPS) * rng.standard_normal((days, STEPS))
    price = 100 * np.exp(np.cumsum(steps - vol * vol / (2 * STEPS))).reshape(days, STEPS)
    open_ = np.concatenate([[100.0], price[:-1, -1]])
    path = np.column_stack([open_, price])
    return pd.DataFrame({
        "open": open_, "high": path.max(axis=1), "low": path.min(axis=1),
        "close": price[:, -1], "volume": 1e6 * np.exp(0.35 * rng.standard_normal(days))},
        index=pd.bdate_range("2021-12-13", periods=days, name="date"))


def one_market(seed, stocks, days, cfg, pattern="bull_flag"):
    """``(matched real mean R, control sets' mean R, spread, beats, n)`` or None."""
    rng = np.random.default_rng(seed)
    market = (0.0005 / STEPS + 0.009 / np.sqrt(STEPS)
              * rng.standard_normal((days, STEPS)))
    index = _frame(rng, market, 1e-9, days)
    bars = {f"S{i:03d}": _frame(rng, rng.uniform(0.7, 1.4) * market,
                                rng.uniform(0.010, 0.026), days) for i in range(stocks)}
    labels = regime.classify(index, bars, cfg["regime"])
    trends = {s: trend.features(f, index["close"], None, cfg["trend"])
              for s, f in bars.items()}
    found = {s: signals.detect(pattern, s, f, cfg) for s, f in bars.items()}
    turns = {s: signals.turns(pattern, f, cfg) for s, f in bars.items()}
    how = rules.for_pattern(pattern, cfg)
    ledger, _ = simulate(variants.entries_for("all_three", found, trends, labels, bars, cfg,
                                              how),
                         bars, trends, labels, index, cfg, rules=how)
    if len(ledger) == 0:
        return None
    controls, matched = variants.control_sets(ledger, bars, trends, labels, found, index, cfg,
                                              how, turns)
    if not matched.any():
        return None
    real = report.metrics(ledger[matched])
    verdict = report.verdict(report.metrics(ledger), real, controls, cfg["verdict"])
    return (real["expectancy_r"], controls["mean_r_net"].mean(),
            controls["mean_r_net"].std(), verdict["checks"]["beats_control"], real["n"])


def no_cost(cfg):
    cfg["costs"].update(slippage_bps=0.0, breakout_entry_slippage_bps=0.0)
    return cfg


# A double bottom needs many falling stocks that turned on one day, so larger markets.
@pytest.mark.parametrize("pattern, stocks, days", [
    ("bull_flag", 40, 500), ("pullback", 40, 500), ("double_bottom", 80, 600)])
def test_a_pattern_does_not_beat_its_control_when_there_is_no_edge(pattern, stocks, days):
    cfg = no_cost(copy.deepcopy(config.DEFAULTS))
    cfg["bull_flag"].update(pole_min_pct=6.0, max_retrace=0.7)   # more trades per market
    cfg["regime"]["breadth_min"] = 20.0
    runs = [r for seed in range(30) if (r := one_market(seed, stocks, days, cfg, pattern))]
    real, control, spread, beats, _ = map(np.array, zip(*runs))
    gap = real - control
    assert len(runs) >= 20, "most markets must give trades for this to mean anything"
    assert abs(gap.mean()) < 3 * gap.std(ddof=1) / np.sqrt(len(gap))
    # A bar set too low passes far more than one time in twenty.
    assert beats.mean() <= 0.2
    # The control sets must vary about as much as the real result does.
    assert gap.std(ddof=1) < 1.5 * np.sqrt((spread ** 2).mean())
