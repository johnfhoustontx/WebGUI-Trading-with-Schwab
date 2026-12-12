"""The double bottom: a second low at about the price of an earlier one. Long, reversal.

``shapes`` finds it either way up. Only the bottom is registered: the simulator can only
buy, so a double top would be traded the wrong way round.
"""
from dataclasses import replace

from research.patterns import indicators as ind
from research.patterns import swings
from research.patterns.signals import Signal, register

LOW, HIGH = -1, 1


def shapes(close, atr, kind, p):
    """``(first, second, known)`` bars of every double of ``kind``. The first is the
    nearest earlier swing that fits, and no close between the two goes beyond both."""
    out, same = [], []
    for swing in swings.find(close, atr, p["swing_atr"]):
        if swing.kind != kind:
            continue
        for first in reversed(same):
            apart = swing.pos - first
            if apart > p["max_apart"]:
                break
            a, b = close[first], close[swing.pos]
            if apart <= p["min_apart"] or abs(a - b) / (a + b) > p["tolerance_pct"] / 100:
                continue
            if (kind * close[first:swing.pos + 1]).max() > max(kind * a, kind * b):
                continue
            out.append((first, swing.pos, swing.known))
            break
        same.append(swing.pos)
    return out


def _arrays(frame, cfg):
    return frame["close"].to_numpy(), ind.atr(frame, cfg["trend"]["atr_period"]).to_numpy()


def _lows(frame, cfg):
    close, atr = _arrays(frame, cfg)
    return [frame.index[s.known] for s in swings.find(close, atr, cfg["double"]["swing_atr"])
            if s.kind == LOW]


@register("double_bottom", family="reversal", side="long", turns=_lows)
def detect(symbol, frame, cfg):
    close, atr = _arrays(frame, cfg)
    out = []
    for first, second, known in shapes(close, atr, LOW, cfg["double"]):
        low, peak = min(close[first], close[second]), close[first:second + 1].max()
        out.append(Signal(
            date=frame.index[known], symbol=symbol, pattern="double_bottom",
            family="reversal", side="long", entry_ref=float(close[known]),
            invalidation=float(low), measured_move=float(peak - low),
            features={"apart": second - first,
                      "gap_pct": float((close[second] / close[first] - 1) * 100),
                      "depth_atr": float((peak - low) / atr[known]),
                      "peak": float(peak)}))
    return out


def after_break(entries, bars, cfg):
    """The textbook's later entry: each signal moved to the first close above the middle
    peak, from its own close to ``break_limit`` sessions on, or dropped. The trend was
    judged on the signal's date and is not judged again."""
    out = []
    for entry in entries:
        close = bars[entry.symbol]["close"]
        pos = close.index.get_loc(entry.date)
        near = close.iloc[pos:pos + cfg["double"]["break_limit"] + 1]
        above = near[near > entry.features["pat_peak"]]
        if len(above):
            out.append(replace(entry, date=above.index[0], entry_ref=float(above.iloc[0])))
    return out
