"""The signal record every pattern emits, made from what its plug-in finds."""
from dataclasses import dataclass

import pandas as pd

from research.patterns import pairs


@dataclass(frozen=True)
class Signal:
    date: pd.Timestamp           # the trigger bar; known at its close
    symbol: str
    pattern: str
    family: str                  # "continuation" | "reversal"
    side: str                    # "long" | "short"
    entry_ref: float             # the trigger bar's close
    invalidation: float          # the price that proves the pattern wrong
    measured_move: float | None  # the pattern's own target distance
    features: dict


FIELDS = ("date", "symbol", "pattern", "family", "side", "entry_ref",
          "invalidation", "measured_move")


def _chart(half, frame, cfg):
    return pairs.Chart(frame if half.side > 0 else pairs.turn_over(frame),
                       cfg["trend"]["atr_period"])


def _real(frame, at, stop, move):
    """``stop`` and ``move`` of a find on the chart turned over, in real prices."""
    close = float(frame["close"].iloc[at])
    k = float(frame["close"].iloc[0]) ** 2
    return k / stop, None if move is None else close - k / (k / close + move)


def detect(name, symbol, frame, cfg):
    """Signals in real prices. The ``features`` of a bearish half are left as they were
    found, on the chart turned over: a "peak" there is a real low."""
    half, out = pairs.halves()[name], []
    for s in half.pair.find(_chart(half, frame, cfg), cfg[half.table]):
        stop, move = ((s.stop, s.move) if half.side > 0
                      else _real(frame, s.at, s.stop, s.move))
        out.append(Signal(
            date=frame.index[s.at], symbol=symbol, pattern=name, family=half.pair.family,
            side="long" if half.side > 0 else "short",
            entry_ref=float(frame["close"].iloc[s.at]), invalidation=stop,
            measured_move=move, features=s.features))
    return out


def turns(name, frame, cfg):
    """The dates of the pattern's kind of event with or without the shape; None for a
    pattern that names no such event."""
    half = pairs.halves()[name]
    if half.pair.ordinary is None:
        return None
    return [frame.index[t] for t in half.pair.ordinary(_chart(half, frame, cfg),
                                                      cfg[half.table])]


def signals_frame(sigs):
    """One row per signal, its features as columns."""
    out = pd.DataFrame([{**{k: getattr(s, k) for k in FIELDS}, **s.features}
                        for s in sigs], columns=None if sigs else list(FIELDS))
    out["date"] = pd.to_datetime(out["date"])
    return out
