"""The pullback: the first close of a sharp dip of a few days. Long, reversal.

A signal is a close whose short relative strength index is below ``rsi_max`` when the
day before's was not. Every fresh dip is reported, even in a stock already held: the
simulator skips what it cannot trade, and the control must know the stock is dipping.
"""
import numpy as np

from research.patterns import indicators as ind
from research.patterns.pairs import Example, Other, Pair, Rules, Shape

HIGH_BARS = 10       # the fall, a feature only, is measured from the high of these bars


def find(chart, p):
    close = chart.frame["close"]
    rsi = ind.rsi(close, p["rsi_period"])
    fresh = (rsi < p["rsi_max"]) & (rsi.shift(1) >= p["rsi_max"])
    high = chart.frame["high"].rolling(HIGH_BARS, min_periods=1).max().to_numpy()
    falling = (close.diff() < 0).to_numpy()
    price, atr, out = chart.close, chart.atr, []
    for t in np.flatnonzero(fresh.to_numpy()):
        run = 0
        while falling[t - run]:              # bar 0 never falls, so this ends
            run += 1
        out.append(Shape(
            at=int(t), stop=float(chart.low[t]),
            features={"rsi": float(rsi.iloc[t]),
                      "fall_atr": (float((high[t] - price[t]) / atr[t])
                                   if atr[t] > 0 else float("nan")),
                      "down_closes": run}))
    return out


_RISE = ((0, 100), (30, 130))

PAIR = Pair(
    bullish="pullback", bearish="rally", family="reversal", find=find,
    rules=Rules(trend="with"),       # bought at an ordinary open, like its comparison
    other=(Other("first close above the {exit_ma}-day average", hold="exit_ma_limit",
                 exit_ma="exit_ma",
                 bearish_title="first close below the {exit_ma}-day average"),),
    note="A dip that never recovered is the kind of stock most likely to be missing, and the "
         "control shares only part of that bias.",
    found=(Example("three sharp falls after a long rise", (*_RISE, (33, 115)), at=32),),
    not_found=(Example("a rise with no dip", ((0, 100), (40, 140))),
               Example("one small down day", (*_RISE, (31, 129.5), (35, 134)))))
