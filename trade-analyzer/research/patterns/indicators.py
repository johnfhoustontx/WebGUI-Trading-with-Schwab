"""Causal indicators. Each is absent (NaN) until its window is full.

The repo's other average-true-range functions live in hyphenated app folders that
cannot be imported together, so this package carries its own.
"""
import numpy as np
import pandas as pd


def sma(s, n):
    return s.rolling(n, min_periods=n).mean()


def true_range(frame):
    """High less low, widened by any gap from the prior close."""
    prev = frame["close"].shift(1)
    return pd.concat([frame["high"] - frame["low"],
                      (frame["high"] - prev).abs(),
                      (frame["low"] - prev).abs()], axis=1).max(axis=1)


def atr(frame, n):
    """Wilder's average true range, seeded with the mean of the first ``n``."""
    tr = true_range(frame).to_numpy(dtype="float64")
    out = np.full(len(tr), np.nan)
    if len(tr) >= n:
        out[n - 1] = tr[:n].mean()
        for i in range(n, len(tr)):
            out[i] = (out[i - 1] * (n - 1) + tr[i]) / n
    return pd.Series(out, index=frame.index)


def realized_vol(close, n):
    return close.pct_change().rolling(n, min_periods=n).std()


def trailing_quantile(s, window, q):
    return s.rolling(window, min_periods=window).quantile(q)
