"""shared.ml.metrics.ranks / spearman: the one pure-Python rank correlation.

Until 2026-11-28 sentiment-dashboard/scoring/daily_direction.py and
services/trade_svc/live_ic.py each held a byte-identical ``_ranks`` and their
own ``_spearman``. Measured that day over 3,000 random inputs: the ranks agreed
on every one, and the correlations differed by at most 2.2e-16 (the last step
was ``cov / (sqrt(va) * sqrt(vb))`` in one, ``sxy / sqrt(sxx * syy)`` in the
other). Each caller keeps its own rule for "too few" and for "cannot compute".

The pandas Spearman in trade-analyzer/src/analysis/backtest.py is the fit's own
statistic and is deliberately not moved: changing its floats moves the refit.
"""
import ast
import pathlib
import random

import pytest

from shared.ml import metrics

ROOT = pathlib.Path(__file__).resolve().parents[2]


def test_ranks_average_ties():
    assert metrics.ranks([10, 30, 20]) == [1.0, 3.0, 2.0]
    assert metrics.ranks([5, 5, 1, 9]) == [2.5, 2.5, 1.0, 4.0]
    assert metrics.ranks([7, 7, 7]) == [2.0, 2.0, 2.0]
    assert metrics.ranks([]) == []


def test_spearman_known_values():
    assert metrics.spearman([1, 2, 3, 4, 5], [2, 4, 6, 8, 10]) == pytest.approx(1.0)
    assert metrics.spearman([1, 2, 3, 4, 5], [5, 4, 3, 2, 1]) == pytest.approx(-1.0)
    # Monotone but not linear: rank correlation is exactly 1.
    assert metrics.spearman([1, 2, 3, 4], [1, 8, 27, 1000]) == pytest.approx(1.0)
    # scipy.stats.spearmanr([1, 2, 3, 4, 5], [5, 6, 7, 8, 7]) = 0.8207826816681233
    assert metrics.spearman([1, 2, 3, 4, 5], [5, 6, 7, 8, 7]) == pytest.approx(
        0.8207826816681233)


@pytest.mark.parametrize("xs, ys", [([], []), ([1, 2], [1]), ([3, 3, 3], [1, 2, 3]),
                                    ([1, 2, 3], [4, 4, 4])])
def test_spearman_none_when_it_cannot_be_computed(xs, ys):
    assert metrics.spearman(xs, ys) is None


def test_the_callers_keep_their_own_rules():
    import sys
    sys.path.insert(0, str(ROOT / "sentiment-dashboard"))
    from scoring import daily_direction as dd
    from services.trade_svc import live_ic as li
    assert dd._spearman([1, 1, 1], [1, 2, 3]) == 0.0      # its "cannot" is 0.0
    assert li._spearman([(1, 1), (2, 2), (3, 3)]) is None   # under five pairs
    assert li._spearman([(1, "x")] * 6) is None             # nothing parsed
    random.seed(11)
    xs = [random.gauss(0, 1) for _ in range(50)]
    ys = [x + random.gauss(0, 1) for x in xs]
    r = metrics.spearman(xs, ys)
    assert dd._spearman(xs, ys) == r == li._spearman(list(zip(xs, ys)))


@pytest.mark.parametrize("rel", ["sentiment-dashboard/scoring/daily_direction.py",
                                 "services/trade_svc/live_ic.py"])
def test_no_private_ranks_grows_back(rel):
    tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
    names = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    assert "_ranks" not in names, f"{rel}: use shared.ml.metrics.ranks"
    assert "_spearman" in names, f"{rel}: the pin no longer sees its caller"
