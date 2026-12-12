"""The lookahead harness: it passes a trailing statistic and catches a leaking one."""
import pandas as pd
import pytest

from research.patterns import causal


def check(fn, f, cuts=8):
    causal.assert_causal(fn, f, causal.truncate_frame, f.index[50:], cuts=cuts)


def test_assert_causal_passes_a_trailing_mean(make_bars):
    check(lambda d: d["close"].rolling(20).mean(), make_bars(300))


def test_assert_causal_catches_a_full_sample_statistic(make_bars):
    with pytest.raises(AssertionError):
        check(lambda d: d["close"] - d["close"].mean(), make_bars(300))


def test_assert_causal_catches_a_centred_window(make_bars):
    with pytest.raises(AssertionError):
        check(lambda d: d["close"].rolling(5, center=True).mean(), make_bars(300))


def test_assert_causal_reads_a_date_column(make_bars):
    def rows(d, leak):
        hit = d["close"] > (d["close"].mean() if leak else 100)
        return pd.DataFrame({"date": d.index[hit], "v": 1.0})
    check(lambda d: rows(d, False), make_bars(300, vol=0.02))
    with pytest.raises(AssertionError):
        check(lambda d: rows(d, True), make_bars(300, vol=0.02))


def test_assert_causal_accepts_an_empty_result(make_bars):
    check(lambda d: pd.DataFrame({"date": pd.DatetimeIndex([]), "v": []}), make_bars(300))


def test_no_rows_before_the_cut_agree_whatever_their_columns(make_bars):
    """A cut before the first event: the full run has columns and no rows yet, the
    truncated run never found any to name."""
    def late_event(d):
        if len(d) < 299:
            return pd.DataFrame({"date": pd.DatetimeIndex([])})
        return pd.DataFrame({"date": [d.index[298]], "extra": [1.0]})
    check(late_event, make_bars(300))
