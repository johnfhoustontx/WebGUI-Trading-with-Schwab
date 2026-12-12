"""The pullback: the first close of a sharp dip of a few days. Long, reversal.

A signal is a close whose short relative strength index is below ``rsi_max`` when the
day before's was not. Every fresh dip is reported, even in a stock already held: the
simulator skips what it cannot trade, and the control must know the stock is dipping.
"""
import numpy as np

from research.patterns import indicators as ind
from research.patterns.signals import Signal, register

HIGH_BARS = 10       # the fall, a feature only, is measured from the high of these bars


@register("pullback", family="reversal", side="long")
def detect(symbol, frame, cfg):
    p, close = cfg["pullback"], frame["close"]
    rsi = ind.rsi(close, p["rsi_period"])
    fresh = (rsi < p["rsi_max"]) & (rsi.shift(1) >= p["rsi_max"])
    atr = ind.atr(frame, cfg["trend"]["atr_period"]).to_numpy()
    high = frame["high"].rolling(HIGH_BARS, min_periods=1).max().to_numpy()
    falling = (close.diff() < 0).to_numpy()
    price, low, out = close.to_numpy(), frame["low"].to_numpy(), []
    for t in np.flatnonzero(fresh.to_numpy()):
        run = 0
        while falling[t - run]:              # bar 0 never falls, so this ends
            run += 1
        out.append(Signal(
            date=frame.index[t], symbol=symbol, pattern="pullback", family="reversal",
            side="long", entry_ref=float(price[t]), invalidation=float(low[t]),
            measured_move=None,
            features={"rsi": float(rsi.iloc[t]),
                      "fall_atr": (float((high[t] - price[t]) / atr[t])
                                   if atr[t] > 0 else float("nan")),
                      "down_closes": run}))
    return out
