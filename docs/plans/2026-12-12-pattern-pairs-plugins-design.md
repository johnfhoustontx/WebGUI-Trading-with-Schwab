# Chart patterns in pairs, as plug-ins

**Date:** 2026-12-12 · **Status:** APPROVED 2026-12-12 · [plan](2026-12-12-pattern-pairs-plugins-plan.md).
**Builds on:** the [pattern pipeline](2026-12-12-pattern-regime-trend-pipeline-design.md),
the [pullback](2026-12-12-pullback-pattern-design.md) and the
[double bottom and top](2026-12-12-double-top-bottom-design.md). Trials 1 to 3 found no
measured edge.

## Intent

The operator asked for two things: chart patterns built as bullish and bearish pairs
(a bullish triangle and a bearish triangle, and so on), and code that takes a new pattern
as a plug-in with as little work as possible.

It stays the offline study it is: run by hand, no orders, nothing on a page and nothing in
Trade Ideas unless a pattern passes on both sets of years.

## What a new pattern takes

Today a pattern touches eight places: its detector, the imports in `run.py`, `rules.py`,
`config.py` twice, the settings file, the Settings page, and its own test files. After
this it takes **two new files and no edits**:

```
research/patterns/plugins/triangle.py     how to find the shape, and how it is traded
config/patterns/triangle.toml             its settings, with the words Settings shows
```

The plug-in describes only the **bullish** half:

```python
PAIR = Pair(
    bullish="bullish_triangle", bearish="bearish_triangle", family="continuation",
    find=find,                  # (bars, settings) -> the shapes, bullish way up
    ordinary=breaks,            # optional: the same event without the shape
    rules=Rules(trend="with", hold="hold_bars", entry="breakout"),
    found=[...], not_found=[...],       # small drawn examples
)
```

The bearish half comes from the same code on the price chart turned upside down
(1 / price, so a 5% rise becomes a 5% fall). It is checked against the trend the other
way and sold short on the real prices. A new pattern is picked up because its file is
there.

**The tests come with the folder too.** One shared set runs on every plug-in, both halves:
its examples are found and its near misses are not; it sees nothing after its own date; a
flat or very short stock gives nothing; its settings change only its own hash; a full run
works; and on made-up markets with no edge it does not beat its comparison too often.

## Approaches

| | What a new pattern takes | Trade-off |
|---|---|---|
| **A. Two files, bearish half by turning the chart over (recommended)** | Two files | One definition to get right, and the halves cannot drift apart |
| B. Two files, author writes both halves | Two files, twice the detector | Allows halves that differ on purpose, which textbooks rarely ask for |
| C. Patterns described only in a settings file | One file, no code | Enough for "two highs, two lows" shapes; cannot express a flag's volume rule or a dip |

With A, a plug-in can still supply a bearish half of its own if it ever needs one.

Turning the chart over was tried on the saved bars: it finds 2,532 double tops, where the
detector run directly on highs finds 2,598, and 2,223 are the same stock and day. The rest
differ because a range in dollars shifts a little when the chart is inverted. The inverted
chart becomes the definition; no double top has been run, so no result changes.

## The first pairs

| Pair | State | Signals found, five years | In the pattern's trend |
|---|---|---:|---:|
| Bull flag / **bear flag** | Bullish half run: no edge | 865 / 756 | 461 / 323 |
| Pullback / **rally** | Bullish half run: no edge | not recounted / 14,879 | 2,264 / 1,714 |
| Double bottom / **double top** | Bullish half run: no edge | 2,392 / 2,532 | 491 / 451 |
| **Bullish triangle / bearish triangle** | New | 432 / 366 | 196 / 148 |

Counts only, on trial 1's saved bars. **No price after a signal was looked at.** The
triangle is no more common than luck makes it: with each stock's days shuffled the counts
were 404 to 427 and 334 to 376.

The existing three move into plug-ins unchanged, and their bearish halves come with them.
The triangle is the first pair written as a plug-in from nothing, and proves the two-file
claim. Later pairs, one at a time and each with its own short design: wedges, head and
shoulders, rectangles, symmetrical triangles, cup and handle.

## The triangle's rules

Bullish way up; the bearish half is the same upside down.

- **Shape:** the last two confirmed highs within 1.5% of their average (a flat top), and
  the last two confirmed lows rising by more than that. Highs and lows use the same
  1.5 ATR turn as the double bottom.
- **Length:** 15 to 126 sessions from its first point to the break.
- **Signal:** the first close above the higher of the two highs, within 20 sessions of the
  last low being confirmed and before a new high is confirmed below the line.
- **Trend:** bullish in a rising stock, bearish in a falling one. No market filter: with
  one, only 127 and 33 signals are left, too few to judge.
- **Trade:** next open, 2 ATR stop, held 20 sessions, no target. Both sides of the
  comparison pay the higher breakout slippage (0.15%), because both enter on a break.
- **Compared with:** stocks in the same trend that broke an **ordinary** recent high that
  day or in the five sessions before, with no triangle of their own. Otherwise a gap could
  come from the break alone. 167 and 107 signals have at least five such stocks.
- **Also reported, not judged:** a target at the triangle's own height.

**The bearish triangle may end without a verdict.** It has 107 comparable signals and the
test needs 100 trades; a few skipped ones could drop it below.

## Selling short

- Sold at the next open less slippage, bought back at the exit plus slippage. The stop is
  2 ATR above; an open above it fills at that open.
- A short is measured against shorting the index over the same days.
- Bear flag and rally trade only when the market is **not rising** (falling or range). In
  a falling market alone the bear flag would have 96 signals. The double top, like the
  double bottom, has no market filter.
- The fee to borrow shares and dividends owed are not charged, so a short's profit is
  overstated. Missing failed companies work the other way. The report says both.

## What must not change

- The trades of trials 1 to 3: pinned files, byte for byte, the double bottom's added first.
- The settings hashes of the bull flag, pullback (`1d9499b44b25d9ef`) and double bottom
  (`5e44c83ea677fd5d`). The sealed years stay shut for all three by those. New shared
  settings go in a new `[short]` table that only bearish halves are hashed with.
- Verdict, control, stop and costs: the same for every pattern, and not a plug-in's to set.
- The trial log, and the one opening of the sealed years per pattern. Each half counts as
  its own pattern.

## The price of testing many

Each test has about an 8% chance of passing on the recent years by luck. Five more make
it about 34% that at least one does. So a pass on the recent years alone will mean little;
only a pass on the sealed years as well counts, which luck does less than 1% of the time
for a given pattern. The report will print how many passes luck would be expected to have
given so far.

Trials 1 to 3 each found that the shape added nothing to the trend or the turn it sits
on. The triangle could differ, but the likeliest result is the same again.

## What gets built

1. Pin the double bottom's trades; then the plug-in folder, the settings folder and the
   Settings page reading it, with the three existing patterns moved in.
2. Selling short in the simulator, hand-worked cases first.
3. The shared plug-in tests, then the three bearish halves.
4. The triangle pair, as two files.
5. A one-page guide to writing a plug-in, and one independent review.

Then, on the operator's word: merge, promote, confirm trials 1 to 3 are unchanged, and run
trials 4 to 8 (both triangles, bear flag, rally, double top).

## Calls made here, for the operator to check

1. One definition per pair, turned upside down for the bearish half.
2. "Bullish triangle" is the ascending one and "bearish triangle" the descending one; the
   symmetrical triangle is a later pair.
3. Bear flag and rally trade in any market that is not rising.
4. The triangle has no market filter, and both sides pay breakout slippage.
5. Settings live beside the pattern in `config/patterns/`, and still show on the Settings page.
6. A pass counts only with the sealed years.
