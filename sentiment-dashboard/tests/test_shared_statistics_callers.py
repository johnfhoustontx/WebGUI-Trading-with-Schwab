"""The sentiment scorers that bind shared.ml.metrics (2026-11-28), each keeping
its own rule for what is missing and how few is too few.

The shared functions themselves are pinned in shared/tests/test_shared_statistics.py
and shared/tests/test_ml_rank_correlation.py; these are the callers, here
because this package's `scoring` collides with options-scanner's in one process.
"""
from scoring import daily_direction, momentum, momentum_regime, volatility
from shared.ml import metrics


def test_daily_direction_spearman_cannot_is_zero():
    assert daily_direction._spearman([1, 1, 1], [1, 2, 3]) == 0.0
    xs, ys = [1, 2, 3, 4, 5], [5, 6, 7, 8, 7]
    assert daily_direction._spearman(xs, ys) == metrics.spearman(xs, ys)


def test_percentile_of_last_filters_then_ranks():
    assert volatility.percentile_of_last([1.0, None, 3.0, float("nan"), 2.0],
                                         min_n=3) == 0.5
    assert volatility.percentile_of_last([1.0, 2.0], min_n=3) is None


def test_dispersion_percentile_waits_for_its_history():
    short = [1.0] * (momentum_regime.DISPERSION_MIN_HISTORY - 1)
    assert momentum_regime.dispersion_percentile(1.0, short) is None
    full = [float(i) for i in range(momentum_regime.DISPERSION_MIN_HISTORY)]
    assert momentum_regime.dispersion_percentile(full[0], full) == \
        metrics.share_at_or_below(full[0], full)


def test_momentum_percentile_rank_keeps_none_slots():
    assert momentum.percentile_rank([None, 1.0, 3.0]) == [None, 25.0, 75.0]
