"""The signal record every pattern emits, and the registry patterns join."""
from dataclasses import dataclass
from typing import Callable

import pandas as pd


@dataclass(frozen=True)
class Signal:
    date: pd.Timestamp           # the trigger bar; known at its close
    symbol: str
    pattern: str
    family: str                  # "continuation" | "reversal" | "base_breakout"
    side: str
    entry_ref: float             # the trigger bar's close
    invalidation: float          # the price that proves the pattern wrong
    measured_move: float | None  # the pattern's own target distance
    features: dict


@dataclass(frozen=True)
class Pattern:
    name: str
    family: str
    side: str
    fn: Callable                 # (symbol, frame, cfg) -> list[Signal]
    turns: Callable | None = None    # (frame, cfg) -> dates of every turn it looks at


REGISTRY: dict = {}
FIELDS = ("date", "symbol", "pattern", "family", "side", "entry_ref",
          "invalidation", "measured_move")


def register(name, family, side, turns=None):
    def add(fn):
        REGISTRY[name] = Pattern(name, family, side, fn, turns)
        return fn
    return add


def detect(name, symbol, frame, cfg):
    return REGISTRY[name].fn(symbol, frame, cfg)


def turns(name, frame, cfg):
    """The dates on which a stock made the kind of turn the pattern is built on, signal
    or not; None for a pattern that is not built on one."""
    fn = REGISTRY[name].turns
    return None if fn is None else fn(frame, cfg)


def signals_frame(sigs):
    """One row per signal, its features as columns."""
    out = pd.DataFrame([{**{k: getattr(s, k) for k in FIELDS}, **s.features}
                        for s in sigs], columns=None if sigs else list(FIELDS))
    out["date"] = pd.to_datetime(out["date"])
    return out
