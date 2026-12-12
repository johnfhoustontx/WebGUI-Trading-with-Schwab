"""How many signals does luck make? The same stocks, each with its days in random order.

A shape found as often on shuffled days as on real ones is no sign of anything by itself.
The count goes into the report; the verdict does not read it.
"""
import numpy as np
import pandas as pd

from research.patterns import signals

PRICES = ("open", "high", "low", "close")


def shuffled(frame, seed):
    """Whole days after the first in random order. Each keeps its own shape, its change
    from the day before and its volume."""
    order = 1 + np.random.default_rng(seed).permutation(len(frame) - 1)
    close = frame["close"].to_numpy()
    before = close[order - 1]
    level = close[0] * np.exp(np.cumsum(np.log(close[order] / before)))
    prior = np.concatenate([close[:1], level[:-1]])
    out = {c: frame[c].to_numpy()[np.concatenate([[0], order])] for c in frame.columns}
    for c in PRICES:
        out[c] = np.concatenate([out[c][:1], out[c][1:] / before * prior])
    return pd.DataFrame(out, index=frame.index)


def counts(pattern, stocks, start, cfg):
    """Signals dated ``start`` or later over every stock, one total per shuffle."""
    out = []
    for i in range(cfg["chance"]["shuffles"]):
        out.append(sum(
            s.date >= start for symbol, frame in stocks.items()
            for s in signals.detect(pattern, symbol, shuffled(
                frame, [i, len(frame), sum(map(ord, symbol))]), cfg)))
    return out
