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


def rsi(close, n):
    """Wilder's relative strength index, seeded with the mean of the first ``n``
    changes. No reading while nothing has moved."""
    change = close.diff().to_numpy(dtype="float64")
    up, down = np.maximum(change, 0.0), np.maximum(-change, 0.0)
    out = np.full(len(change), np.nan)
    if len(change) > n:
        gain, loss = up[1:n + 1].mean(), down[1:n + 1].mean()
        for i in range(n, len(change)):
            if i > n:
                gain, loss = (gain * (n - 1) + up[i]) / n, (loss * (n - 1) + down[i]) / n
            if gain + loss > 0:
                out[i] = 100.0 * gain / (gain + loss)
    return pd.Series(out, index=close.index)


def realized_vol(close, n):
    return close.pct_change().rolling(n, min_periods=n).std()


def trailing_quantile(s, window, q):
    return s.rolling(window, min_periods=window).quantile(q)
