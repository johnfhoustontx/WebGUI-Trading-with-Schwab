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
    side: str                    # "long"
    entry_ref: float             # the trigger bar's close
    invalidation: float          # the price that proves the pattern wrong
    measured_move: float | None  # the pattern's own target distance
    features: dict


FIELDS = ("date", "symbol", "pattern", "family", "side", "entry_ref",
          "invalidation", "measured_move")


def _chart(frame, cfg):
    return pairs.Chart(frame, cfg["trend"]["atr_period"])


def detect(name, symbol, frame, cfg):
    half = pairs.halves()[name]
    return [Signal(date=frame.index[s.at], symbol=symbol, pattern=name,
                   family=half.pair.family, side="long",
                   entry_ref=float(frame["close"].iloc[s.at]), invalidation=s.stop,
                   measured_move=s.move, features=s.features)
            for s in half.pair.find(_chart(frame, cfg), cfg[half.table])]


def turns(name, frame, cfg):
    """The dates of the pattern's kind of event with or without the shape; None for a
    pattern that names no such event."""
    half = pairs.halves()[name]
    if half.pair.ordinary is None:
        return None
    return [frame.index[t] for t in half.pair.ordinary(_chart(frame, cfg), cfg[half.table])]


def signals_frame(sigs):
    """One row per signal, its features as columns."""
    out = pd.DataFrame([{**{k: getattr(s, k) for k in FIELDS}, **s.features}
                        for s in sigs], columns=None if sigs else list(FIELDS))
    out["date"] = pd.to_datetime(out["date"])
    return out
