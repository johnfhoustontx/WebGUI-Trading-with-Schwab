# Double bottom and double top: design for the third and fourth pattern tests

**Date:** 2026-12-12 · **Status:** APPROVED by the operator on 2026-12-12, the
double bottom first ([plan](2026-12-12-double-bottom-plan.md)). The double
bottom was built and run on 2026-12-12: **trial 3, no measured edge** (below). The double
top moves to the [pattern pairs design](2026-12-12-pattern-pairs-plugins-design.md).
**Builds on:** the [pattern pipeline design](2026-12-12-pattern-regime-trend-pipeline-design.md)
and the [pullback design](2026-12-12-pullback-pattern-design.md). Trials 1 and 2 found
no measured edge.

## Intent

Ask one question, twice:

- **Double bottom (bought):** when a falling stock turns up from a low it has already
  turned up from once, does it do better than a falling stock turning up from an
  ordinary low on the same day?
- **Double top (sold short):** when a rising stock turns down from a high it has already
  turned down from once, does it do worse than a rising stock turning down from an
  ordinary high on the same day?

The two are mirror images, and each gets its own verdict. The first two trials followed
an uptrend; these bet on one ending.

## What was counted before writing this

Shapes were counted on trial 1's snapshot (170 stocks). **No price after a signal was
looked at.**

| Rules below, 2021-12-12 to 2026-12-11 | Double bottom | Double top |
|---|---:|---:|
| Shapes found | 2,392 | 2,598 |
| The same count after shuffling each stock's days (10 shuffles: lowest, average, highest) | 2,294 · 2,366 · 2,447 | 2,339 · 2,414 · 2,459 |
| In the trend they would reverse | 491 on 307 dates | 506 on 333 dates |
| Of those, with at least 5 fair comparisons | **307 on 173 dates** | **405 on 263 dates** |

| Matched signals by year | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---:|---:|---:|---:|---:|---:|
| Double bottom | 2 | 65 | 86 | 28 | 54 | 72 |
| Double top | 6 | 66 | 77 | 89 | 64 | 103 |

**Shuffled prices make about as many of these shapes as real prices do.** Double bottoms
are no more common than chance, and double tops only about 8% more. That does not prove
the shape says nothing about what comes next, which is what the trial measures. It is a
reason to expect "no measured edge" and to distrust a narrow pass.

## Goals and non-goals

- A yes or no for each pattern, on rules fixed here.
- The repeated level is the only planned difference between the two sides.
- The bull flag's and the pullback's results stay byte-identical.
- No orders, no page, no change to Trade Ideas, no options, no fitting.
- No head and shoulders, triangles or other shapes in this build.

## Finding the highs and lows

| Approach | Trade-off |
|---|---|
| A. The paper's method (Lo, Mamaysky and Wang, 2000), as written | Published, nothing to choose. But its smoothing rule barely smooths here |
| **B. A turn counts once the close has reversed by 1.5 ATR (chosen)** | Known the day it happens and never revised; adapts to each stock's volatility. The 1.5 is mine |
| C. The paper's method with more smoothing | Closer to its pictures, but the amount would be my choice, and it is harder to check by hand |

A was read in the paper and tried. It smooths each 38-day window by a fitted width times
0.3. On our bars the median result is 0.09 of a day, which gives the next day's price
almost no weight, so it finds nearly every wiggle: 3,735 bottoms and 4,207 tops, against
3,676 and 3,816 on shuffled prices. The paper, on 1962 to 1996 data, found about four
times as many on real prices as on simulated ones. That does not repeat here.

**The 1.5 was chosen from counts alone.** At 2 ATR, 149 bottoms and 181 tops have enough
comparisons; at 3 ATR, 15 and 6. Real and shuffled counts were close at every setting
tried.

## The rules of the primary run

Written for the double bottom. The double top is the mirror image in every row.

| Part | Rule |
|---|---|
| A low | The lowest close of a fall, confirmed on the first close at least 1.5 ATR above it |
| Two lows | Their closes are within 1.5% of their average *(the paper's)* |
| Apart | More than 22 sessions *(the paper's)* and at most 126, about six months *(my call)* |
| Between them | No close below the lower of the two |
| Signal | The close that confirms the second low |
| Trend being reversed | On the signal's date: close below its 50-day average, 50-day below 200-day, 3-month return behind SPY. Exactly the mirror of the uptrend test; the double top uses that uptrend test unchanged |
| Market label | Not a filter. Results are shown by label |
| Enter | Next open; skipped if it opens more than 1 ATR past the signal's close |
| Exit | The close of the 20th session held, for both sides |
| Stop | 2 × ATR from the fill |
| Profit target | None |
| Costs | 5 basis points each way, the same for both sides |

**Waiting for the break of the middle peak** is the textbook's confirmation. It is
reported as a second row (entry after the first close above the highest close between the
two lows, within 20 sessions of the signal), and the verdict does not read it. It is not
the primary because it adds a breakout, so a gap could come from the breakout instead of
the double bottom.

**Why there is no market filter.** A bottom is sought when things are falling, and a
filter would remove much of the sample. The comparison is on the same day, so the market
is the same on both sides.

## The comparison

This is the main change from trials 1 and 2. A stock at a double bottom has just turned
up by 1.5 ATR. Compared with any falling stock, a gap could come from that turn alone.

So a control must, on the same date:

- be in the same trend;
- have confirmed an **ordinary** low on the signal's date or in the five sessions
  before it; and
- have had no double bottom of its own in those sessions.

The rest is unchanged: the 20 nearest by volatility, at least 5 or the trade is
unmatched, 200 random sets, same exit, stop and costs. One thing was corrected while
building, before any result: **a set may also pick the trade itself**, as a shuffle test
does. With so few comparison stocks the sets varied too little, and a pattern with no
edge passed this check 12% of the time (300 made-up markets). With the correction it is
8.2% (1,600 markets), and the pattern's average lead is 0.008 R, standard error 0.004. The controls turned up to five
sessions earlier than the signal; requiring the same day would leave too few.

## The verdict

The same four checks as before, for each pattern separately. For a double top, "return"
is what the short seller makes, and "excess over SPY" is against being short SPY for the
same days.

1. Positive expectancy after costs.
2. Positive mean excess return over SPY.
3. Matched trades' mean R above the 95th percentile of the control sets.
4. At least 100 matched trades.

The sealed years open for a pattern only after its own recent pass, once, as before. A
pass by one says nothing about the other.

**What this can and cannot see.** There are fewer matched trades than in trial 2, and
each is held four times as long, so the uncertainty will be wider than trial 2's ±0.07 R.
I expect only a large edge to show; a small real one would probably be missed.

**Two more tries.** With no edge at all, a pattern beats its control about 7% of the
time (8% here), so about 15% for at least one of the two. The sealed years guard against that.

## What would still limit a pass

- **Missing failed stocks** flatter the double bottom, so its figures are an upper bound.
  For the double top they work the other way: the best shorts are the ones missing.
- **Shorting costs more than this study charges.** The fee to borrow shares and the
  dividends a short seller owes are left out, and not every stock can be borrowed. They
  fall on both sides of check 3 alike, but flatter checks 1 and 2. A double top's
  report says this in place of "upper bound".
- **Earnings** are not known to the study, so a turn on a report is mixed with the rest.
- **Splits:** the 45% rule must be settled before any sealed years are fetched, as the
  pullback design records.

**The two sides are not equally volatile.** Few stocks qualify on a given day, so the
"nearest 20" is usually every one that qualifies, and the 1.5% tolerance favours calm
stocks. R is measured in ATRs, so a calm stock earns more R in a rising market with no
edge at all. On made-up markets with a wide range of volatility that came to about
0.02 R. The report prints both sides' average daily range and the typical number of
comparison stocks; a narrow pass with the two far apart is not to be trusted. On the real
data (volatility only, no result): 2.73% against 2.93%, and typically 9 stocks.

## What gets built, in two steps

**Step 1, the double bottom.** It is a buy, so it needs no short selling.

| Piece | Change |
|---|---|
| `swings.py` (new) | Confirmed highs and lows, each with the date it became known |
| `double.py` (new) | Both patterns from one function with a direction, registered as `double_bottom` and `double_top` |
| `trend.py` | `aligned_short`, the mirror of `aligned_long` |
| `rules.py` | Each pattern's trend test, whether the market label filters, and which stocks may be controls |
| `variants.py` | The control pool can require an ordinary turn |
| `run.py`, `report.py` | Names and wording, and the shuffled count printed in every report |
| `config/pattern_lab.toml` | `[double]`: `swing_atr` 1.5, `tolerance_pct` 1.5, `min_apart` 22, `max_apart` 126, `hold_bars` 20, `quiet_bars` 5, `break_limit` 20; shown under "Pattern research" |

**Step 2, the double top.** Adds selling short to `simulate.py`: the stop above, the
open-gap rule, costs and returns reversed, and the report's note on borrowing. Any new
setting goes in a table of its own, never in `[double]` or a shared one: either would
change the hash by which the seal finds a double bottom that failed.

Both are designed now so neither can be adjusted after seeing the other's result. **I
recommend running step 1 before building step 2.** If the double bottom fails, the
mirrored shape is unlikely to do better, and the short-selling work could be saved.

## Tests that matter

- The bull flag's golden files and the pullback's ledgers are unchanged. The pullback
  gets golden files of its own first.
- The swing finder and both detectors see nothing after their own date, and a confirmed
  swing never changes as bars are added.
- Hand-drawn shapes: a clean one; lows 1.6% apart; exactly 22 sessions apart; a lower
  close in between; a third touch of the same level.
- A price series turned upside down gives the same signals on the other side.
- A hand-worked short for each way out: the 20th close, the stop, a gap through the stop.
- A control never has a double signal, and always has an ordinary turn, in its window.
- **No false edge:** on made-up markets with no edge, neither pattern beats its control
  more often than the earlier ones did.
- The signal counts match the table above.

## Trial 3: the double bottom, recent years

475 trades, +0.12 R each after costs and +0.16% over the index. 295 had enough similar
stocks; those made +0.06 R. The 200 comparison sets had a median of 0.11 R and a 95th
percentile of 0.21, so the pattern beat only about 20% of them. Three of the four checks passed;
the comparison failed. A separate replay of all 475 trades agreed on every one. Waiting
for the break of the middle peak did no better (+0.12 R, 125 trades). **The sealed years
stay shut for it, and it must not be tuned on these years.**

## Calls made here, for the operator to check

1. Turns found by a 1.5 ATR reversal, not by the paper's method.
2. Compared with ordinary turns, not with any stock in the trend.
3. Entry on the turn; waiting for the break is a second row only.
4. No market filter.
5. Held 20 sessions, with no profit target.
6. The double bottom is run before short selling is built.

## Source

A. W. Lo, H. Mamaysky and J. Wang, "Foundations of Technical Analysis", Journal of
Finance 55(4), 2000: Definition 5 (the 1.5% and 22-day rules), section II.B (35-day
window, 3-day lag) and section I.C (the 0.3 multiple). It tests whether the next day's
returns look different, not whether a trade pays. On its NYSE and AMEX stocks the double
bottom was **not** significant in either of its tests; the double top was in both. On
Nasdaq both were.
