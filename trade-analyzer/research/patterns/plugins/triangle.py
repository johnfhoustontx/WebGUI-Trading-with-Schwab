"""The bullish triangle: a flat top over rising lows, then the first close above the top.
Continuation. Its bearish half is a flat bottom under falling highs."""
from research.patterns.pairs import Example, Other, Pair, Rules, Shape

HIGH, LOW = 1, -1


def _windows(chart, p):
    """After each confirmed swing: the last two highs and lows known by then, and the bars
    in which a break still counts, which end when the next swing is confirmed."""
    swings = chart.swings(p["swing_atr"])
    for i, swing in enumerate(swings):
        known = swings[:i + 1]
        following = swings[i + 1].known if i + 1 < len(swings) else len(chart) - 1
        yield (swing, [s.pos for s in known if s.kind == HIGH][-2:],
               [s.pos for s in known if s.kind == LOW][-2:],
               range(swing.known, min(following, swing.known + p["break_limit"]) + 1))


def ordinary(chart, p):
    """The first close above the last confirmed high, whatever came before it."""
    close, out = chart.close, set()
    for _, highs, _, bars in _windows(chart, p):
        if highs:
            top = close[highs[-1]]
            out.update([t for t in bars if close[t] > top and close[t - 1] <= top][:1])
    return sorted(out)


def find(chart, p):
    close, near, out = chart.close, p["tolerance_pct"] / 100, []
    for swing, highs, lows, bars in _windows(chart, p):
        if swing.kind != LOW or len(highs) < 2 or len(lows) < 2:
            continue
        (h1, h2), (l1, l2) = close[highs], close[lows]
        if abs(h1 - h2) / (h1 + h2) > near or not (l2 - l1) / (l1 + l2) > near:
            continue
        line, first = max(h1, h2), min(highs[0], lows[0])
        at = next((t for t in bars if close[t] > line), None)
        if at is None or not p["min_bars"] <= at - first <= p["max_bars"]:
            continue
        out.append(Shape(
            at=at, stop=float(l2), move=float(line - l1),
            features={"length": at - first,
                      "height_atr": float((line - l1) / chart.atr[at]),
                      "rise_pct": float((l2 / l1 - 1) * 100),
                      "top_gap_pct": float((h2 / h1 - 1) * 100)}))
    return out


PAIR = Pair(
    bullish="bullish_triangle", bearish="bearish_triangle", family="continuation", find=find,
    rules=Rules(trend="with", entry="breakout", market_filter=False),
    ordinary=ordinary,
    ordinary_words=("broke above an ordinary recent high", "broke below an ordinary recent low"),
    other=(Other("target at the triangle's height", target="height"),),
    found=(Example("highs at 100, lows at 92 then 96, and a close above the highs",
                   ((0, 90), (15, 100), (23, 92), (31, 100), (38, 96), (45, 103)), at=43),),
    not_found=(
        Example("the second high is 4% above the first",
                ((0, 90), (15, 100), (23, 92), (31, 104), (38, 96), (50, 110))),
        Example("the lows are level",
                ((0, 90), (15, 100), (23, 92), (31, 100), (39, 92), (50, 103))),
        Example("the break comes after the wait is over",
                ((0, 90), (15, 100), (23, 92), (31, 100), (38, 96), (42, 99.5), (66, 99.5),
                 (70, 104))),
        Example("the whole shape is too short",
                ((0, 90), (15, 100), (18, 88), (21, 100), (24, 92), (27, 104))),
        Example("a third, lower high comes before the break",
                ((0, 90), (15, 100), (23, 92), (31, 100), (38, 96), (42, 99), (47, 94),
                 (60, 107)))))
