"""The bull flag: a sharp rise (pole), a shallow pause (flag), then a close above
the pause on heavier volume. Long, continuation.

At bar ``t`` the flag is the ``f`` bars ending at ``t - 1`` and the pole's top is
the bar before them, for every ``f`` in the configured range. When several
lengths qualify, the largest pole wins, then the longest flag.
"""
from research.patterns.indicators import true_range
from research.patterns.pairs import Example, Other, Pair, Rules, Shape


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


def find(chart, b):
    open_, high, low, close, volume = (chart.open, chart.high, chart.low, chart.close,
                                       chart.volume)
    tr = true_range(chart.frame).to_numpy()
    lengths = range(b["flag_min_bars"], b["flag_max_bars"] + 1)
    out, t = [], b["volume_ma"]
    while t < len(chart):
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
        out.append(Shape(
            at=t, stop=float(flag_low), move=float(pole_high - pole_low),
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


_POLE = ((0, 100), (30, 100), (35, 115), (40, 111))

PAIR = Pair(
    bullish="bull_flag", bearish="bear_flag", family="continuation", find=find,
    # No ``hold``: a 2 R target, and a time limit by the market's label at entry.
    rules=Rules(trend="with", hold=None, entry="breakout", quiet="cooldown_bars"),
    other=(Other("pattern stop", stop="pattern"), Other("measured move", target="height")),
    found=(Example("a rise of 15%, a five-day pause, then a close above it on volume",
                   (*_POLE, (41, 118)), at=41, volume=((41, 3e6),)),),
    not_found=(
        Example("no extra volume on the break", (*_POLE, (41, 118)), volume=((41, 9e5),)),
        Example("the pause gives back most of the rise",
                ((0, 100), (30, 100), (35, 115), (40, 104), (41, 118)), volume=((41, 3e6),)),
        Example("the rise is too small",
                ((0, 100), (30, 100), (35, 106), (40, 104), (41, 108)), volume=((41, 3e6),))),
    loosened={"pole_min_pct": 6.0, "max_retrace": 0.7})
