"""The double bottom: a second low at about the price of an earlier one, in a falling
stock. Reversal. Its bearish half is the double top."""
from research.patterns.pairs import Example, Other, Pair, Rules, Shape

LOW = -1


def shapes(close, turns, p):
    """``(first, second, known)`` bars of every double low among ``turns``. The first is
    the nearest earlier low that fits, and no close between the two goes below both."""
    out, same = [], []
    for swing in turns:
        if swing.kind != LOW:
            continue
        for first in reversed(same):
            apart = swing.pos - first
            if apart > p["max_apart"]:
                break
            a, b = close[first], close[swing.pos]
            if apart <= p["min_apart"] or abs(a - b) / (a + b) > p["tolerance_pct"] / 100:
                continue
            if close[first:swing.pos + 1].min() < min(a, b):
                continue
            out.append((first, swing.pos, swing.known))
            break
        same.append(swing.pos)
    return out


def ordinary(chart, p):
    """Every confirmed low, whether it repeats an earlier one or not."""
    return [s.known for s in chart.swings(p["swing_atr"]) if s.kind == LOW]


def find(chart, p):
    close, out = chart.close, []
    for first, second, known in shapes(close, chart.swings(p["swing_atr"]), p):
        low, peak = min(close[first], close[second]), close[first:second + 1].max()
        out.append(Shape(
            at=known, stop=float(low), move=float(peak - low),
            features={"apart": second - first,
                      "gap_pct": float((close[second] / close[first] - 1) * 100),
                      "depth_atr": float((peak - low) / chart.atr[known]),
                      "peak": float(peak)}))
    return out


_FIRST = ((0, 120), (20, 100), (40, 110))

PAIR = Pair(
    bullish="double_bottom", bearish="double_top", family="reversal", find=find,
    rules=Rules(trend="against", market_filter=False),
    ordinary=ordinary,
    ordinary_words=("turned up from an ordinary low", "turned down from an ordinary high"),
    other=(Other("after the break of the middle peak", above="peak", wait="break_limit",
                 bearish_title="after the break of the middle low"),),
    found=(Example("two lows at the same price, 40 sessions apart",
                   (*_FIRST, (60, 100), (65, 115)), at=61),),
    not_found=(
        Example("the second low is 5% higher", (*_FIRST, (60, 105), (65, 120))),
        Example("the lows are 16 sessions apart",
                ((0, 120), (20, 100), (28, 110), (36, 100), (41, 115))),
        Example("a lower low in between",
                ((0, 120), (20, 100), (30, 110), (40, 97), (50, 110), (60, 100), (65, 115)))))
