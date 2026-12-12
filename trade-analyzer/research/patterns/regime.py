"""The four-state market regime, one label per session, from SPY and the universe.

Research labels only: the app already shows other regime words, so these never
reach a screen.
"""
import numpy as np
import pandas as pd

from research.patterns import indicators as ind

LABELS = ("trend_up_quiet", "trend_up_volatile", "range", "trend_down")


def breadth(bars, ma):
    """Percent of stocks above their own ``ma``-day average, counting only the
    stocks that have one that day; NaN when none does."""
    above = {}
    for symbol, frame in bars.items():
        avg = ind.sma(frame["close"], ma)
        above[symbol] = (frame["close"] > avg).astype(float).where(avg.notna())
    return pd.DataFrame(above).sort_index().mean(axis=1) * 100.0


def raw_labels(index_frame, breadth_series, rcfg):
    close = index_frame["close"]
    fast, slow = ind.sma(close, rcfg["fast_ma"]), ind.sma(close, rcfg["slow_ma"])
    then = fast.shift(rcfg["slope_lookback"])
    vol = ind.realized_vol(close, rcfg["vol_window"])
    vol_ref = ind.trailing_quantile(vol, rcfg["vol_ref_window"], rcfg["vol_hi_q"])
    wide = breadth_series.reindex(close.index)

    ready = pd.concat([slow, then, vol_ref, wide], axis=1).notna().all(axis=1)
    down = (close < slow) & (fast < then)
    up = (close > slow) & (fast > then) & (wide >= rcfg["breadth_min"])
    out = pd.Series(np.nan, index=close.index, dtype=object)
    out[ready] = "range"
    out[ready & up & (vol <= vol_ref)] = "trend_up_quiet"
    out[ready & up & (vol > vol_ref)] = "trend_up_volatile"
    out[ready & down] = "trend_down"
    return out


def confirm(raw, days):
    """A new label takes over on the ``days``-th consecutive close that shows it.
    A day with no raw label has none, and breaks the count."""
    out, current, last, run = [], np.nan, None, 0
    for label in raw:
        if pd.isna(label):
            last, run = None, 0
            out.append(np.nan)
            continue
        run = run + 1 if label == last else 1
        last = label
        if run >= days:
            current = label
        out.append(current)
    return pd.Series(out, index=raw.index, dtype=object)


def classify(index_frame, bars, rcfg):
    return confirm(raw_labels(index_frame, breadth(bars, rcfg["breadth_ma"]), rcfg),
                   rcfg["confirm_days"])
