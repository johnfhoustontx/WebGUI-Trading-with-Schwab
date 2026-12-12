"""Per-stock trend features and ``aligned_long``, from daily bars, and its mirror.

The names say 50 and 200; the lengths come from ``[trend]``. A yes/no feature is
1.0 / 0.0, and NaN while its average does not exist yet.
"""
import pandas as pd

from research.patterns import indicators as ind
from src.analysis import factors


def as_factor_frame(frame):
    """The shape ``factors.py`` reads: dates in a ``datetime`` column."""
    return frame.rename_axis("datetime").reset_index()


def _flag(condition, *needs):
    known = pd.concat(needs, axis=1).notna().all(axis=1)
    return condition.astype(float).where(known)


def features(frame, index_close, sector_close, tcfg):
    close = frame["close"]
    fast, slow = ind.sma(close, tcfg["fast_ma"]), ind.sma(close, tcfg["slow_ma"])
    atr = ind.atr(frame, tcfg["atr_period"])
    ff = as_factor_frame(frame)
    out = pd.DataFrame({
        "above_50": _flag(close > fast, fast),
        "above_200": _flag(close > slow, slow),
        "stack_up": _flag(fast > slow, fast, slow),
        "rs_spy": factors.rs_spy(ff, index_close).to_numpy(),
        "rs_sector": factors.rs_sector(ff, sector_close).to_numpy(),
        "dist_atr": (close - fast) / atr.where(atr > 0),
        "atr": atr,
    }, index=frame.index)
    out["aligned_long"] = ((out["above_50"] == 1) & (out["stack_up"] == 1)
                           & (out["rs_spy"] > tcfg["rs_min"]))
    return out


def gate(name, feats, tcfg):
    """The days the trend ``name`` holds. ``aligned_short`` is the mirror of
    ``aligned_long``; it is no column of ``features``, because every column there is
    written to every ledger and the earlier patterns' ledgers are pinned."""
    if name == "aligned_long":
        return feats["aligned_long"]
    if name == "aligned_short":
        return ((feats["above_50"] == 0) & (feats["stack_up"] == 0)
                & (feats["rs_spy"] < -tcfg["rs_min"]))
    raise ValueError(f"no trend called {name}")
