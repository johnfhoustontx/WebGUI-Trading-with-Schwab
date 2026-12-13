# Bullish and bearish candles: design for the fifth pattern pair

**Date:** 2026-12-13 · **Status:** APPROVED by the operator on 2026-12-13, with
one change: volume supports the decision and is never a rule ("Volume" below).
**Builds on:** the [pattern pairs design](2026-12-12-pattern-pairs-plugins-design.md) and the
[plug-in guide](../reference/pattern-plugins.md). Eight patterns have been tested. None has
a confirmed edge.

## Intent

Ask one question, twice:

- **Bullish candle (bought):** when a rising stock has a strong up day off a five-day low, does
  it do better if that day is a bullish engulfing candle or a hammer?
- **Bearish candle (sold short):** when a falling stock has a strong down day off a five-day
  high, does it do worse if that day is a bearish engulfing candle or a shooting star?

Each half gets its own verdict. Research only: no orders, no page, no change to Trade Ideas.

## What was counted first

Candles were counted on the recent years' snapshot (170 stocks, 2021-12-12 to 2026-12-11).
**No price after a signal's own day was read.** "Can be compared" means at least 5 other
stocks had the same kind of day without the candle. The verdict needs 100.

| Rules | Bullish: in trend · can be compared | Bearish: in trend · can be compared |
|---|---:|---:|
| First idea: at an earlier low, volume 1.5 times usual or more | 24 · 15 | 23 · 16 |
| The same, volume 1.2 times usual or more | 45 · 29 | 41 · 28 |
| The same, any volume | 116 · 73 | 138 · 88 |
| Five-day low, volume 1.2 times usual or more | 188 · 123 | 120 · 46 |
| Five-day low, volume above usual | 328 · 253 | 226 · 115 |
| **Five-day low, any volume (chosen)** | **606 · 550** | **444 · 352** |

The first three rows use a low within 1 ATR of an earlier confirmed low. In them the volume
rule is asked of the candle only; in the next two it is asked of the comparison stocks too.

**The first idea cannot be tested.** It leaves at most 29 trades to compare in five years.

**Candles are no more common than chance.** With each stock's days shuffled, and volume above
usual, the bullish count was 1,342 to 1,449, average 1,391; the real count was 1,392. The
bearish candle was rarer than chance: 1,463 against 1,660 to 1,757. That is not a test of what
comes next, but it is a reason to expect "no measured edge".

## Approaches

| Approach | Trade-off |
|---|---|
| A. The first idea, with the earlier low and heavy volume | What a chart book says, but too rare to give an answer |
| B. Five-day low, volume above usual on both sides | Keeps volume. The bearish half has 115 to compare, and overlapping trades could take it under 100 |
| **C. Five-day low, no volume rule (chosen)** | Two to three times the trades of B, and a gap can come from little but the candle. Volume is read beside the result |

## The rules of the primary run

Written for the bullish half. The bearish half is the same on the chart turned over.

| Part | Rule |
|---|---|
| Trend | Close above its 50-day average, 50-day above 200-day, 3-month return ahead of SPY (unchanged) |
| The dip | The low of the signal day or the day before is the lowest of the last 5 sessions |
| The day | Closes above the day before, and its range (high less low) is at least 1 ATR |
| Engulfing | The day before closed below its open. This day opens at or below that close and closes at or above that open |
| Hammer | This day's own low is the lowest of the 5 sessions; the shadow below the body is at least twice the body; the shadow above is at most 10% of the range. Its body may be either colour |
| Signal | Trend, dip, day, and either candle. Known at the close |
| Market label | Not a filter. Results are shown by label |
| Enter | Next open; skipped if it opens more than 1 ATR past the signal's close |
| Exit | The close of the 10th session held |
| Stop | 2 × ATR from the fill |
| Profit target | None |
| Costs | 5 basis points each way, the same for both sides |

The two candles are one test, because the hammer is too rare alone: 100 bullish and 42
bearish. **The result will mostly be about engulfing candles,** which are 84% and 91% of the
signals. The ledger says which candle each trade had.

**One extra row, which the verdict does not read:** the textbook stop, under the low of the
candle (for an engulfing candle, of its two days).

## The comparison

The same trend, dip and day, without the candle, on the signal's date or in the five sessions
before it. The stock must have had no candle signal in those sessions. The rest is the
pipeline's: the 20 nearest by volatility, at least 5, 200 random sets, and the same exit,
stop and costs. The typical number of stocks to compare with is 12 for the bullish half and
8 for the bearish.

## Volume

Volume never decides whether a trade is taken, in the study or after it. It says how much
weight a signal deserves.

Each signal carries its volume as a multiple of the average of the 20 sessions before it. The
report splits the matched trades in two, at 1.0: **above usual** and **below usual**. For
each part it gives the trades, their average R, the average R of the stocks they were
compared with, and the difference, called the **lead**.

Fixed now, before any result, volume counts as support only if all of these hold:

1. the candle itself passes the verdict below;
2. the lead is larger above usual than below; and
3. the difference between the two leads is larger than in 95% of 2,000 random splits of the
   same trades.

Then the same must hold in the sealed years. If the candle fails, a good-looking volume
split is not a rescue: it would be a new idea, found by looking. The lead shows whether
volume and the candle work better together. It cannot say how much is volume's alone, since
the comparison stocks are not split.

## The verdict

The same four checks, unchanged: a profit after costs, better than SPY, better than 95% of
the comparison sets, and at least 100 matched trades. The sealed years open once for a half,
and only after its own recent pass.

## What would limit the answer

- **Only a fairly large edge will show.** I estimate about 0.1 R a trade; a smaller real one
  would probably be missed.
- **More tries.** This makes ten tests on the recent years. Luck alone would be expected to
  pass about 0.8 of them.
- **The sealed years are not wholly unseen.** Trials 9 and 10 showed that buying strength in
  rising stocks paid in them. The comparison stocks share that, so the third check is fair,
  but the first two are easier for the bullish half.
- **An engulfing day is often a bigger up day** than an ordinary one, so part of any gap may
  be the size of the move.
- **As before:** failed companies are missing, earnings dates are not known, and a short's
  borrowing fee and dividends are not charged.

## What gets built

| Piece | Change |
|---|---|
| `plugins/candle.py` (new) | `bullish_candle` and `bearish_candle`, from one `find` and one `ordinary` |
| `config/patterns/candle.toml` (new) | `dip_bars` 5, `min_range_atr` 1.0, `shadow_to_body` 2.0, `max_upper_shadow` 0.1, `volume_ma` 20, `strong_volume` 1.0, `hold_bars` 10, `quiet_bars` 5 |
| `pairs.Support`, `variants.py`, `report.py` | A plug-in may name one feature that supports the decision. The report splits the result by it; the verdict does not read it |
| `pairs.Example`, `draw.py` | An example may give a day's open, high and low. Today a drawn day always opens at the last close, so neither candle can be drawn |
| Plug-in guide, CHANGELOG | The new example field; the pair |

No earlier pattern's settings, signals or results may change. The golden files and the three
pinned settings marks prove it.

## Tests that matter

- Drawn examples found: an engulfing candle and a hammer, each on its day. Near misses not
  found: a body that stops short of the day before's open; a shadow 1.9 times the body; a
  long shadow above; a candle with no dip; a candle under 1 ATR.
- The shared plug-in tests on both halves, including nothing seen after a signal's date.
- A comparison stock never has a candle of its own in its window.
- On made-up markets with no edge, neither half beats its comparison.
- The volume split: a made-up support is found, a random one is not, and it never moves the
  verdict.
- The signal counts match the chosen row of the table above.

## Trials 11 and 12: the recent years

Run 2026-12-13. **Neither half has a measured edge, and the sealed years stay shut for both.**

| | Trades | Net R a trade | Over SPY | Matched | Matched net R | Bar |
|---|---:|---:|---:|---:|---:|---:|
| Bullish candle | 559 | 0.00 | -0.14% | 509 | 0.01 | 0.10 |
| Bearish candle (short) | 416 | -0.09 | -0.06% | 328 | -0.11 | -0.07 |

Volume did not support either half. The lead above usual volume was -0.08 R against +0.06
below it (bullish), and -0.03 against +0.08 (bearish). By call 5 below, no second set of
candle rules is tried on these years.

## Calls made here, for the operator to check

1. The earlier low is dropped, because too few trades are left. Volume is support, not a rule.
2. The engulfing candle and the hammer are one test.
3. Held 10 sessions, not 20: a one-day or two-day pattern is a short-term signal.
4. The 2-to-1 shadow is the usual textbook rule. The 10% upper shadow, the 1 ATR range and the
   five-day low are my choices, made from counts and the shape alone.
5. If neither half passes, no second set of candle rules is tried on these years.
