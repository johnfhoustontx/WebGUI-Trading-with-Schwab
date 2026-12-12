"""The bull flag: a sharp rise (pole), a shallow pause (flag), then a close above
the pause on heavier volume. Long, continuation.

At bar ``t`` the flag is the ``f`` bars ending at ``t - 1`` and the pole's top is
the bar before them, for every ``f`` in the configured range. When several
lengths qualify, the largest pole wins, then the longest flag.
"""
from research.patterns.indicators import true_range
from research.patterns.signals import Signal, register


def _candidate(t, f, high, low, b):
    """``(gain, f, top, pole_high, pole_low, pole_low_pos, flag_low)`` for one flag
    length at bar ``t``, or None when the shape is not there."""
    top = t - f - 1
    first = top - b["pole_max_bars"] + 1
    if first < 0:
        return None
    pole_high, flag_low = high[top], low[t - f:t].min()
    # The top is the highest high of the pole's own run, so a lower bar inside the
    # flag can never stand in for it and shorten the flag's boundary.
    if high[first:t].max() > pole_high:
        return None
    window = low[first:top + 1]
    pole_low = window.min()
    pole_low_pos = first + int((window == pole_low).nonzero()[0][-1])
    if not pole_high > pole_low:
        return None
    gain = pole_high / pole_low - 1
    retrace = (pole_high - flag_low) / (pole_high - pole_low)
    if gain < b["pole_min_pct"] / 100 or retrace > b["max_retrace"]:
        return None
    return gain, f, top, pole_high, pole_low, pole_low_pos, flag_low


@register("bull_flag", family="continuation", side="long")
def detect(symbol, frame, cfg):
    b = cfg["bull_flag"]
    open_, high, low, close, volume = (
        frame[c].to_numpy() for c in ("open", "high", "low", "close", "volume"))
    tr = true_range(frame).to_numpy()
    lengths = range(b["flag_min_bars"], b["flag_max_bars"] + 1)
    out, t = [], b["volume_ma"]
    while t < len(frame):
        usual = volume[t - b["volume_ma"]:t].mean()
        best = None
        if usual > 0 and volume[t] > usual:
            found = [c for f in lengths
                     if t - f >= 0 and close[t] > high[t - f:t].max()
                     and (c := _candidate(t, f, high, low, b))]
            best = max(found, key=lambda c: c[:2], default=None)
        if best is None:
            t += 1
            continue
        gain, f, top, pole_high, pole_low, pole_low_pos, flag_low = best
        pole, flag = slice(pole_low_pos, top + 1), slice(t - f, t)
        tight = slice(t - min(f, b["tight_bars"]), t)
        pole_volume, pole_range = volume[pole].mean(), tr[pole].mean()
        out.append(Signal(
            date=frame.index[t], symbol=symbol, pattern="bull_flag",
            family="continuation", side="long", entry_ref=float(close[t]),
            invalidation=float(flag_low), measured_move=float(pole_high - pole_low),
            features={
                "pole_pct": float(gain * 100),
                "pole_bars": top - pole_low_pos + 1,
                "retrace": float((pole_high - flag_low) / (pole_high - pole_low)),
                "flag_bars": f,
                "vol_contraction": (float(volume[flag].mean() / pole_volume)
                                    if pole_volume > 0 else float("nan")),
                "tightness": (float(tr[tight].mean() / pole_range)
                              if pole_range > 0 else float("nan")),
                "gap_pct": float((open_[t] / close[t - 1] - 1) * 100)}))
        t += b["cooldown_bars"] + 1
    return out
