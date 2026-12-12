# Pullback in an uptrend: design for the second pattern test

**Date:** 2026-12-12 · **Status:** APPROVED by the operator on 2026-12-12 ([plan](2026-12-12-pullback-pattern-plan.md)).
Built and run on 2026-12-12. Trial 2: **no measured edge for the pullback**
([result](#result-of-trial-2-2026-12-12)).
**Builds on:** the [pattern pipeline design](2026-12-12-pattern-regime-trend-pipeline-design.md),
whose trial 1 found no measured edge for the bull flag.

## Intent

Ask one question: **when a strong stock dips sharply for a few days, does buying it
do better than buying a similar strong stock that did not dip, on the same day?**

The bull flag bought strength. This buys short-term weakness inside a longer
uptrend, so it is a different bet and not a second try at the same one. Short-term
reversal is well documented in published research, has weakened over time, and is
eaten into by costs, so "no measured edge" is a likely answer and a useful one.

## Goals

- A yes or no on rules fixed here, before any result is seen.
- A fair comparison: the dip is the only planned difference between the two sides.
- Five older years kept sealed, and opened once, only if the first run passes.

## Non-goals

- No live or paper orders, no page, no change to Trade Ideas.
- No shorts, no options, no second pattern in the same build.
- No fitting. Every number below is a textbook value or copied from trial 1.

## What was already known when this was written

Stated so a later reader can discount for it:

- Trial 1 showed that trades entered in a *falling* market did best on this window
  (flag only +0.18 R, trend only +0.11 R). This test trades only in the two rising
  labels, but the choice of a "buy weakness" pattern was made after seeing that.
- **Signals were counted, outcomes were not.** On trial 1's snapshot the rules below
  fire 1,327 times on 436 dates. Every one of those dates has at least 13 uptrend
  stocks that are not dipping, so the comparison can always be made.

| Year | 2021 (from Dec 13) | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---:|---:|---:|---:|---:|---:|
| Signals | 9 | 43 | 220 | 509 | 277 | 269 |

Some signals will not trade, because the stock is already held. With about four
times trial 1's trades, the uncertainty should be roughly half as wide.

## The rules of the primary run

| Part | Rule |
|---|---|
| Universe, uptrend test, market labels | Unchanged from trial 1 |
| Signal | 2-day RSI (Wilder) closes below 10, having closed at or above 10 the day before |
| Buy | The next session's open; skipped if it opens more than 1 ATR above the signal's close, as in trial 1 |
| Sell | **The close of the 5th session held**, counting the entry session as the first |
| Stop | 2 × ATR below the fill |
| Profit target | None |
| Market label changes while held | Keep holding, as in trial 1 |
| Costs | 5 basis points each way, **the same for both sides** |
| Comparison | 200 sets of similar uptrend stocks on the same dates, matched on volatility as in trial 1, with the same sell rule and stop |

Two consequences of the unchanged uptrend test are accepted. It requires a close
above the 50-day average, so this tests shallow dips, not deep ones. And it allows
buying only in the two rising labels, so 2022 contributes little.

### Why the sell rule is not the textbook one

The textbook sells at the first close above the 5-day average. That would break the
comparison: a stock that has *not* dipped is usually already above its 5-day
average, so it would be sold on its first day while the dipped stock was held for
several. The two sides would differ in time in the market, not only in the dip.

| Approach | Trade-off |
|---|---|
| A. Textbook exit for both sides | Faithful to the source; the comparison is unfair as above |
| **B. Both sides held 5 sessions (chosen)** | Like for like; may sell a little early or late |
| C. Textbook exit for the dip, 5 sessions for the control | Different rules on each side, so a gap could come from either |

The textbook exit (with a 10-session limit) is still run and printed for the dip
trades as a secondary row. The verdict does not read it.

### Why costs are now equal

Trial 1 charged the flag 15 basis points to enter, because a breakout is bought into
a rush, and its control 5. A dip is bought at an ordinary open, so both sides pay 5. Both read
the one setting, `costs.slippage_bps`, so they cannot drift apart.

### Which stocks may be a control

An uptrend stock with no pullback signal that day or in the five sessions before it.
Every fresh cross below 10 counts as a signal here, including one on a stock already
held, so a stock in the middle of a dip is not mistaken for a quiet one.

## The verdict

The same four checks and thresholds as trial 1, on each window separately:

1. Positive expectancy after costs.
2. Positive mean excess return over SPY.
3. Matched trades' mean R above the 95th percentile of the control sets.
4. At least 100 matched trades.

**Two windows, in this order:**

1. **Recent:** trades from 2021-12-12 to 2026-12-11, on the snapshot trial 1 used.
2. **Sealed:** trades from 2016-12-12 to 2021-12-11. Fetched and run **only if the
   recent window passes all four checks**, and run once.

| Outcome | Reported as |
|---|---|
| Recent fails | No measured edge. The sealed years stay unopened, for a later pattern |
| Recent passes, sealed fails | Not confirmed. Treated as no edge |
| Both pass | Edge measured, as an upper bound |

A recent run whose trades would reach the sealed years is refused, so raising the
years of trades cannot open them. A pattern's settings are compared without the
other patterns' tables, so adding a pattern does not make an earlier fail forgotten.

Requiring both makes a lucky pass much rarer. It also makes it easier to miss a small
real edge, which is the side to err on here.

The sealed window is feasible: Schwab serves it, and 177 of the 186 symbols have
bars by October 2015, early enough for the 300-day warm-up. XLC and XLRE start too
late for a full one, which only blanks a sector figure the uptrend test does not use.

## What would still limit a pass

- **Survivors.** The universe holds only stocks that are still listed and large. That
  flatters a dip-buying rule more than a breakout rule: a stock that dipped and never
  recovered is the one most likely to be missing. The control shares part of this
  bias, **not all of it**. The sealed window has more of it. A pass would need
  checking on data that includes delisted stocks before anything acts on it.
- **Earnings.** A dip caused by a bad report may behave differently. There are no past
  earnings dates in the study, so the two kinds are mixed.
- **Dividends** are left out of returns, as in trial 1.
- **The 5% bar is nearer 7%.** On about 1,500 made-up markets with no edge the pullback
  beat its control 7% of the time, with no lean either way. Read a narrow pass so.
- **To settle before the sealed years are fetched:** a stock whose close moves more
  than 45% in a day is left out as a suspected split. March 2020 may have real falls
  that large, and leaving those stocks out would flatter a dip rule.

A pass leads only to step 2 of the parent design's Trade Ideas decision (tag ideas
and compare them). It does not change how ideas are picked.

## What gets built

| Piece | Change |
|---|---|
| `indicators.py` | `rsi(close, n)`, Wilder, absent until its window is full. No gains and no losses is absent, not 50 |
| `pullback.py` (new) | The detector, registered beside `bull_flag`. Features kept per signal: the RSI, the fall from the 10-day high in ATRs, and the number of down closes in a row |
| `simulate.py` | Per-pattern sell rule: hold length, no target, optional "close above the n-day average". Entry cost comes from the pattern, not from "has a pattern" |
| `variants.py` | The control's quiet period comes from the pattern under test |
| `bars.py` | A window with an end date. The sealed snapshot holds no bar after 2021-12-11, and is never picked as "the newest" by an ordinary run |
| `run.py` | `fetch --window sealed`, `ablation --pattern pullback --window recent`. The sealed window is refused unless the trial log holds a recent-window pass for the same pattern and settings, and refused a second time once it has been run |
| `report.py` | Title and wording from the pattern's name; the trial log records the pattern and the window |
| Output | Each run writes to its own folder, `trial-002-pullback-recent/`, so it cannot overwrite an earlier report. Trial 1's files stay where they are |
| `config/pattern_lab.toml` | A `[pullback]` table: `rsi_period` 2, `rsi_max` 10, `hold_bars` 5, `quiet_bars` 5, `exit_ma` 5, `exit_ma_limit` 10; `[sealed] start` and `end` |
| Settings → Configuration | The new values under "Pattern research" |

## Tests that matter

- **Trial 1 is untouched.** With the bull flag selected, the ledgers are identical
  before and after the change: on made-up data in the suite, and once against trial
  1's recorded hashes on the server, writing to a scratch folder so no trial is
  logged.
- The detector and the RSI see nothing after their own date (`assert_causal`).
- A hand-worked trade for each way out: the 5th close, the stop, a gap through the
  stop, and the textbook exit.
- Both sides are held equally long when neither is stopped.
- A dipping stock is never a control, including on the days after its signal.
- **No false edge:** on made-up markets with no edge, pullbacks do not beat their
  control, with the same test trial 1 uses.
- The sealed window is refused before a recent pass, after a fail, when the settings
  differ, and after it has been run once.
- The sealed snapshot contains nothing dated after its end.

## Calls made here, for the operator to check

1. The 5-session hold in place of the textbook exit. This differs from the draft the
   operator saw.
2. The sealed years are opened only after a pass, and only once.
3. Equal entry costs.
4. The uptrend test stays as it was, so only shallow dips are tested.
5. The 2 × ATR stop stays, though published versions of this idea often use none.
   Without it R would have no meaning and the two trials could not be compared.

## Left to the builder

- Function signatures, and how the per-pattern settings are carried.
- The wording of the refusals.
- The layout of the trial folders beyond their names.

## Result of trial 2 (2026-12-12)

**No measured edge.** The primary run, with the shipped settings (config
`1d9499b44b25d9ef`, code `e58a626`, snapshot `93ee00a6b40d510a`, the one trial 1
used): 182 of 186 symbols, trades from 2021-12-12 to 2026-12-11. Of 1,327 signals,
1,201 traded; 106 came while the stock was already held and 20 opened too far up.

| Check, fixed before the run | Measured | Passed |
|---|---|---|
| Positive expectancy after costs | +0.037 R a trade | yes |
| Positive mean excess return over SPY | +0.02% a trade | yes |
| Beats the 95th percentile of the matched control | 0.037 R against 0.067 | **no** |
| At least 100 trades | 1,201 | yes |

- **The dip adds almost nothing to the uptrend.** The middle control set made 0.032 R,
  and the pullback beat 60.5% of the 200 sets.
- **The profit is within noise.** Resampling the 420 entry dates gives a 95% range of
  -0.035 to +0.111 R for the mean.
- **The other exit is no better.** Selling at the first close above the 5-day average
  won 65.3% of 1,219 trades and made 0.01 R each. The verdict does not read it.
- **By exit year,** net R: 2021 +0.69 (9 trades), 2022 -0.70 (43), 2023 +0.12 (201),
  2024 +0.04 (455), 2025 +0.01 (228), 2026 +0.09 (265). Reported, not tested.
- These figures are an upper bound: stocks that failed are missing.

**Checks.** Before the run, the bull flag on the same snapshot gave trial 1's four
ledgers and its control file byte for byte, and the signal count matched the 1,327
counted while building. After it, a separate replay of all 1,201 trades, with its own
RSI, ATR and exits, matched every one.

**What follows.** The sealed years stay shut for the pullback, and the gate was checked
to refuse it. The pullback stays out of Trade Ideas. Its settings are not to be tuned
on these years: repeated tries on the same data pass by chance in the end.
