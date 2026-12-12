"""Purging: a training item whose outcome is not known until the test window has
begun would leak that window into the fit."""
import datetime as dt

from shared.ml.walkforward import purge


def test_purge_drops_training_items_that_end_inside_the_test_window():
    ends = {0: 5, 1: 9, 2: 10, 3: 14}
    assert purge([0, 1, 2, 3], 10, ends.__getitem__) == [0, 1]


def test_purge_keeps_order_and_accepts_dates():
    ends = [dt.date(2026, 1, d) for d in (3, 20, 5)]
    assert purge([2, 0, 1], dt.date(2026, 1, 10), lambda i: ends[i]) == [2, 0]
