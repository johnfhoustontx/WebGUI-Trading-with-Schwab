"""The statistics consolidated on 2026-11-28, and the callers that bind them.

* ``shared.ml.metrics.share_at_or_below``: iv_percentile.percentile_rank,
  scoring/volatility.percentile_of_last and momentum_regime's two percentiles.
* ``shared.ml.metrics.mid_rank_percentiles``: scoring/momentum.percentile_rank
  and tools/rank_listed_stocks.percentiles.
  Measured over 4,000 inputs with ties: every answer of all four families
  identical, float for float.
* ``shared.iv_history.rolling_realized_vol``: the stored rvol_20d / rvol_60d
  and the Deep Dive's realized volatility (same operations, same floats).
* ``shared.ml.walkforward`` now drives range_forecast.walk_forward: 37,953
  forecast values within 7.9e-15 of the old loop's.

Left apart on purpose: raw_shadow's nearest-rank quantile and
portfolio-analyzer's entry_percentile (different statistics);
trade-analyzer factors._realized_vol (simple returns, unannualised, a fitted
model's input) and momentum_regime's ddof-0 window; exit_chance's walk-forward
(trains on trades CLOSED before the day), scalp_model's running rate and
backtest's sliding windows.
"""
import pathlib

import numpy as np
import pandas as pd
import pytest

from shared.ml import metrics

ROOT = pathlib.Path(__file__).resolve().parents[2]


def test_share_at_or_below():
    assert metrics.share_at_or_below(2, [1, 2, 3, 4]) == 0.5       # tie counts
    assert metrics.share_at_or_below(0, [1, 2]) == 0.0
    assert metrics.share_at_or_below(9, [1, 2], 100.0) == 100.0
    assert metrics.share_at_or_below(1, []) is None


def test_mid_rank_percentiles():
    assert metrics.mid_rank_percentiles([10, 30, 20]) == pytest.approx(
        [100 / 6, 500 / 6, 300 / 6])
    # Ties share one figure; the maximum reads below 100.
    assert metrics.mid_rank_percentiles([5, 5, 1, 9]) == [50.0, 50.0, 12.5, 87.5]
    assert metrics.mid_rank_percentiles([]) == []


def test_the_listed_stocks_rank_keeps_zero_as_missing():
    # The sentiment and options-scanner callers are pinned in their own suites
    # (their `scoring` packages collide in one process).
    from tools import rank_listed_stocks as rls
    assert rls.percentiles([0.0, 2.0, 1.0]) == [0.0, 75.0, 25.0]


def test_rolling_realized_vol_is_the_stored_and_deep_dive_formula():
    from shared import iv_history as ivh
    from services.trade_svc.deepdive import engine
    close = pd.Series(100 * np.exp(np.cumsum(np.random.default_rng(1).normal(0, .01, 90))))
    want = np.log(close / close.shift()).rolling(20).std() * np.sqrt(252) * 100
    pd.testing.assert_series_equal(ivh.rolling_realized_vol(close, 20), want)
    pd.testing.assert_series_equal(engine.realized_vol(close, 20), want)
    assert engine.realized_vol(close.iloc[:20], 20) is None


@pytest.mark.parametrize("rel, banned", [
    ("options-scanner/iv_percentile.py", "below_or_equal"),
    ("sentiment-dashboard/scoring/volatility.py", "for v in prior if v <= last"),
    ("sentiment-dashboard/scoring/momentum_regime.py", "for v in prior if v <="),
    ("sentiment-dashboard/scoring/momentum.py", "0.5 * ties"),
    ("tools/rank_listed_stocks.py", "first.setdefault"),
    ("services/trade_svc/deepdive/engine.py", "np.log(series / series.shift())"),
    ("services/options_svc/range_forecast.py", "train_idx"),
])
def test_no_copy_grows_back(rel, banned):
    assert banned not in (ROOT / rel).read_text(encoding="utf-8"), rel
