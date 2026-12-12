"""The lookahead test: cut the data at a bar, and nothing before it may change."""
import numpy as np
import pandas as pd


def truncate_frame(frame, cut):
    return frame[frame.index <= cut]


def truncate_bars(bars, cut):
    return {symbol: truncate_frame(frame, cut) for symbol, frame in bars.items()}


def _upto(out, cut):
    """The rows dated at or before ``cut``, by a ``date`` column or the index."""
    if isinstance(out, pd.DataFrame) and "date" in out.columns:
        return out[out["date"] <= cut].reset_index(drop=True)
    return out[out.index <= cut]


def assert_causal(fn, data, truncate, dates, cuts=5, seed=0):
    """``fn(data)`` and ``fn(truncate(data, cut))`` must agree on every row dated
    at or before ``cut``, for ``cuts`` dates drawn from ``dates``."""
    full = fn(data)
    rng = np.random.default_rng(seed)
    for cut in sorted(rng.choice(np.asarray(dates), size=cuts, replace=False)):
        cut = pd.Timestamp(cut)
        want, got = _upto(full, cut), _upto(fn(truncate(data, cut)), cut)
        if len(want) == 0 and len(got) == 0:
            continue
        check = (pd.testing.assert_frame_equal if isinstance(want, pd.DataFrame)
                 else pd.testing.assert_series_equal)
        try:
            check(got, want, check_exact=True, check_freq=False)
        except AssertionError as e:
            raise AssertionError(f"not causal at {cut.date()}: {e}") from None
