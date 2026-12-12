"""Highs and lows, each known only once price has turned far enough."""
import numpy as np
import pytest

from research.patterns.swings import Swing, find


def finds(close, atr=None, reversal=1.5):
    close = np.array(close, dtype=float)
    atr = np.ones(len(close)) if atr is None else np.array(atr, dtype=float)
    return [(s.pos, s.known, s.kind) for s in find(close, atr, reversal)]


def walk(seed, n=400):
    return 200 + np.cumsum(np.random.default_rng(seed).standard_normal(n))


def test_a_low_is_known_on_the_first_close_far_enough_above_it():
    assert finds([10, 9, 8, 9, 9.5, 11]) == [(0, 2, 1), (2, 4, -1)]


def test_the_turn_is_measured_in_the_atr_of_the_day_it_is_confirmed():
    assert finds([10, 9, 8, 9, 9.5, 11], [1, 1, 1, 1, 2, 2]) == [(0, 2, 1), (2, 5, -1)]


def test_a_swing_is_a_record():
    assert find(np.array([10.0, 8.0]), np.ones(2), 1.5) == [Swing(pos=0, known=1, kind=1)]


@pytest.mark.parametrize("seed", range(20))
def test_highs_and_lows_alternate_and_are_the_extremes_of_their_stretch(seed):
    close = walk(seed)
    out = finds(close)
    assert len(out) > 20
    for (p, t, k), (p2, t2, k2) in zip(out, out[1:]):
        assert k2 == -k and p <= t <= p2 <= t2
        stretch = close[t:t2 + 1]
        assert close[p2] == (stretch.max() if k2 > 0 else stretch.min())
        assert abs(close[t2] - close[p2]) >= 1.5


def test_upside_down_prices_give_the_mirror_image():
    close = walk(3)
    assert finds(400 - close) == [(p, t, -k) for p, t, k in finds(close)]


def test_an_unconfirmed_low_at_the_end_is_not_reported():
    assert finds([10, 9, 8, 9]) == [(0, 2, 1)]


def test_no_atr_yet_or_a_flat_stock_gives_no_swing():
    assert finds([5, 10, 9, 8], [np.nan] * 2 + [1, 1]) == []
    assert finds([100.0] * 50, [0.0] * 50) == [] == finds([], [])


def test_a_swing_never_changes_as_bars_are_added():
    close = walk(7, 150)
    full = finds(close)
    for n in range(len(close) + 1):
        assert finds(close[:n]) == [s for s in full if s[1] < n]
