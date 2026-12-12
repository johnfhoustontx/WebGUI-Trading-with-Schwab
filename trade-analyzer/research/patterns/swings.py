"""Highs and lows in a run of closes, each known only once price has turned.

A high is the highest close before a close at least ``reversal`` ATRs below it, and a
low the mirror. It is reported with the bar that confirmed it and never revised, so
whoever uses ``known`` as the date sees nothing early.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Swing:
    pos: int                     # the bar of the extreme close
    known: int                   # the bar whose close confirmed it
    kind: int                    # +1 a high, -1 a low


def find(close, atr, reversal):
    """Every confirmed swing, in the order it became known. The ATR is the one of the
    confirming bar; a bar without one is passed over."""
    out, direction, hi, lo = [], 0, None, None
    for t in range(len(close)):
        if not atr[t] > 0:
            continue
        if hi is None:
            hi = lo = t
            continue
        if close[t] > close[hi]:
            hi = t
        if close[t] < close[lo]:
            lo = t
        far = reversal * atr[t]
        if direction >= 0 and close[hi] - close[t] >= far:
            out.append(Swing(hi, t, 1))
            direction, hi, lo = -1, t, t
        elif direction <= 0 and close[t] - close[lo] >= far:
            out.append(Swing(lo, t, -1))
            direction, hi, lo = 1, t, t
    return out
