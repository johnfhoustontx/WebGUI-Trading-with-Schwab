# Pattern, regime and trend pipeline: design

**Date:** 2026-12-12 · **Status:** slice 1 built and run on 2026-12-12. Trial 1: **no measured
edge for the bull flag** ([result](#result-of-trial-1-2026-12-12)).
**Source:** the operator's spec "Pattern, regime and trend strategy pipeline:
implementation spec" (kept outside the repo; its rules are restated here so this
document stands alone).
**Background:** the [integration assessment](2026-12-12-pattern-regime-trend-pipeline-assessment.md)
and the [comparison with Lo, Mamaysky and Wang](2026-12-12-pattern-pipeline-vs-lo-mamaysky-wang.md).

Four things were decided by the operator in conversation on 2026-12-12:

1. The pattern layer takes several patterns, and volume profiles are in scope.
2. Price data is Schwab first, behind a loader that bought data can replace.
3. The build is one thin thread end to end, then widened.
4. Slice 1 uses five years of history.

Everything else below is a proposal. Each one is marked *(my call)*.

## Intent

Find out, honestly, whether a chart pattern has an edge that is worth trading,
in which market regime, and whether that edge is the pattern's own or only the
trend's and the market's.

The app's earlier measurements set the expectation: direction edges here have
been thin and mostly market beta. So the pipeline's job is as much to refuse a
false edge as to find a real one.

## Goals

- One command runs the four ablation variants on identical data and writes a
  comparison report.
- Every trade in the ledger carries its regime, its features and the index
  return over the same holding window.
- No lookahead, proven by a test on every input layer.
- Every threshold comes from one config file.
- Same data and config give the same ledger, byte for byte.
- The pattern interface, the data loader and the stop and target rules are
  built so later slices add to them without rework.

## Non-goals

- No live or paper orders. Nothing is booked to the Paper Ledger, the Account or
  the model book.
- No page, no cache view, no service import, no scheduler slot. It is a
  research tool run by hand, like `fit_swing_model.py`.
- No Claude call.
- Slice 1 does not build: any pattern but the bull flag, short trades, the
  swing-point finder, volume profiles, the expectancy table, the meta-label
  classifier. They are outlined under "Later slices" and each gets its own
  short design before it is built.
- No new dependency in slice 1. numpy and pandas only.

## Anti-goals (a failure even if it "works")

- **A market move credited to the pattern.** Every headline figure is excess
  over the index, never raw return alone.
- **Tuning until something passes.** The decision rule below is fixed before the
  first run, and every run is logged.
- **A result read as trustworthy on survivor data.** Every report states its
  data source and, on Schwab data, that its figures are an upper bound.
- **A regime label that reaches a screen.** These four labels are research
  labels. The app already has four regime vocabularies; a fifth on a page would
  repeat the Sector & Industry / Sector Rotation disagreement.

## Constraints

- **Where it runs.** The proxy is on the prod box, so the data fetch runs
  there, outside the scan windows (the proxy's 5 requests a second are shared).
  The fetch writes one frozen snapshot file. Every later run reads that file
  and needs no proxy, so it can run on the box or on a copy elsewhere.
- **Code reaches the box only through a promote**, as always.
- **Tier rules.** Research code is never imported by a service or by `webgui/`.
- **Config rule.** Values live in `config/pattern_lab.toml`, read through
  `shared/config_toml.toml_loader`, with the path in `repo_paths`. The builder
  checks what `webgui/tests/test_config_schema.py` requires of a new file.
- **Tests** go under `trade-analyzer/tests/research/patterns/`, which the
  existing trade-analyzer CI row should already cover; the builder confirms
  with `tests/test_ci_covers_every_suite.py`. The network and store guards
  apply: no test may reach the proxy.
- **Generated files** (snapshot, ledgers, reports, trial log) go in
  `trade-analyzer/data/research/patterns/`, which is gitignored. The builder
  checks the backup file-list test.

## Approaches

Three build orders were considered.

| Approach | What it is | Trade-off |
|---|---|---|
| Spec order | Each layer finished before the next: data, regime, trend, pattern, simulator, validation | First usable result only at the sixth step; a flaw found late reworks an early layer |
| Screen first | Pattern library first, then the paper's cheap distribution test; simulator only for patterns that pass | Early answer across many patterns, but the app's measured edge is in cutting losses, so a test with no stops can discard a pattern that only pays when managed |
| **Thin thread** | Bull flag, four-state regime, trend flag, simulator and full ablation first; then widen | Reaches the hardest test soonest; later slices add patterns and features to proven machinery |

**Chosen by the operator: thin thread.**

## Slice 1: the thin thread

### Layout

All under `trade-analyzer/research/patterns/` *(my call: the home and the name)*.

| Module | Holds |
|---|---|
| `bars.py` | The bar source interface, the Schwab source, the frozen snapshot |
| `causal.py` | The lookahead test harness |
| `indicators.py` | Moving averages, ATR, realised volatility, all causal |
| `regime.py` | The four-state market regime |
| `trend.py` | Per-stock trend features and `aligned_long` |
| `signals.py` | The signal record and the pattern registry |
| `bull_flag.py` | The first pattern |
| `simulate.py` | Entries, stops, targets, time limits, the trade ledger |
| `variants.py` | The four ablation variants and the matched control |
| `report.py` | Metrics, the comparison report, the regime plot, the trial log |
| `run.py` | The command line: `fetch`, `regime-plot`, `ablation` |

It reuses, by import: `research/universe.py` (the universe and its sector map),
`src/analysis/factors.py` (relative strength), `shared/market_calendar.py`
(trading days).

### Data

**The interface.** A bar source returns, per symbol, a daily frame indexed by
date with `open`, `high`, `low`, `close`, `volume`, plus a small description:

| Field | Meaning |
|---|---|
| `source` | `schwab`, later the bought source's name |
| `survivorship_free` | `false` for Schwab |
| `adjusted` | `split`, `split_and_dividend`, `none` or `unknown` |
| `fetched` | The date of the fetch |
| `symbols_requested`, `symbols_returned` | So a silent shortfall is visible |

The pipeline reads only this interface. A bought source is a second class that
returns the same thing; nothing downstream changes.

**The Schwab source** makes the same `/pricehistory` call
`fit_swing_model.fetch_daily` makes, for the universe, SPY and the sector ETFs.

**The snapshot.** `fetch` writes one file, keyed by a hash of the symbols and
the window, as `panel_cache.py` does (pickle, for the same reason: no new
dependency). Every run names the snapshot it used. A comparison across two
snapshots is not a comparison: the swing study measured a 44% swing in its
headline figure from a refetch alone.

**Checks at fetch time, written into the snapshot's description:**

- A scan for suspected unadjusted splits: any one-day close-to-close move past
  `split_suspect_pct` (default 45%). A flagged symbol is listed and left out.
- The first and last date per symbol, and how many symbols fall short of
  `min_bars`.

**Two facts to establish on the box before the first real run** (a one-off
check, recorded in the snapshot description, not assumed):

1. Whether Schwab's daily bars are split-adjusted and dividend-adjusted.
2. How many years a daily request returns. The fetch asks for `years`
   (default 5, the operator's decision) and records what came back.

**This check comes first, before anything else is built.** It needs no code
from this design: one daily request to the proxy for a stock with a known
split (NVDA, 10 for 1 on 2024-06-10) answers both. What follows from it:

| Finding | Then |
|---|---|
| Split-adjusted, five years returned | Build as designed |
| Split-adjusted, fewer years | Build as designed with the shorter window; the report states that the 100-trade floor may be out of reach |
| Not split-adjusted | Stop and ask the operator. Dropping every stock that split would remove most large winners, which is a worse bias than the one being avoided. A split adjuster is not built without a decision |

**Why five years and not more.** The verdict needs 100 trades overall, not
per cell, and long bull flags are not traded in a downtrend, so extra down
markets add little to slice 1. A longer window would deepen the survivor bias:
the universe was picked as today's large, liquid names with five clean years,
and testing long breakouts on them further back means testing stocks chosen
because they went on to win. Five years also matches the swing study on this
universe. A longer window is deferred to slice 4 and to bought data that
includes delisted stocks; the check above still records how much history Schwab
returns, for that later decision.

**Older bars warm up, and never trade (changed 2026-12-12, before trial 1).** The
first real fetch held five years and nothing before them. The market label needs
272 sessions (a 20-day volatility ranked in its last 252 values) plus its
confirming close, so it was blank until 2023-01-12: 2022 could not be traded and
its bear market never tested the regime filter. The fetch now asks for longer
(Schwab serves 1, 2, 3, 5, 10, 15 or 20 years, so ten) and keeps, for each stock,
`warmup_bars` (300) before the five-year start. Every variant's signals before
that start are left out, so the argument above still holds: no older year
produces a trade. Bars older than the warm-up are cut before the split check, so
an old price jump cannot remove a stock. A run warns if any session in the traded
years has no label.

**Universe:** `research/universe.py`'s expanded map, about 170 names
*(my call)*. **Index:** SPY. **VIX:** not used in slice 1 *(my call)*; its
history through the proxy is unverified, and realised volatility does the job.

### The lookahead harness

`causal.assert_causal(fn, bars, cuts, seed)`: for each of `cuts` random bars,
run `fn` on the full data and on the data truncated at that bar, and require
every output row dated at or before the cut to be identical.

It is applied to the regime layer, the trend layer and the pattern layer as
unit tests, on synthetic bars. This is acceptance criterion 1.

### Regime layer

One label per trading day, from SPY and the universe.

Inputs, all causal:

- SPY close against its 50-day and 200-day simple averages.
- The 50-day average's slope over `slope_lookback` days.
- SPY 20-day realised volatility against its own trailing 252-day percentile.
  The percentile is trailing, never full-sample, as in the existing
  `src/analysis/regime.py`.
- Breadth: the percent of universe stocks above their own 50-day average.

Rules, first match wins *(my call: the exact rules; the four labels are the spec's)*:

| Label | Rule |
|---|---|
| `trend_down` | Close below the 200-day average, and the 50-day slope negative |
| `trend_up_volatile` | Close above the 200-day average, 50-day slope positive, breadth at or above `breadth_min`, volatility above its `vol_hi_q` percentile |
| `trend_up_quiet` | The same, with volatility at or below it |
| `range` | Everything else |

A label is NaN through the warm-up. A raw label must hold for `confirm_days`
closes (default 2) before it becomes the day's label, to stop one-day flips
from firing the regime-flip exit.

**Sanity plot.** `regime-plot` writes one self-contained HTML file with an SVG
of SPY, coloured by label, and a table of days per label per year. Hand-built
SVG: no plotting library is added.

### Trend layer

One row per stock per day:

| Feature | Definition |
|---|---|
| `above_50`, `above_200` | Close against its own averages |
| `stack_up` | 50-day average above the 200-day |
| `rs_spy`, `rs_sector` | From `factors.py`, unchanged |
| `dist_atr` | (Close minus 50-day average) divided by 14-day ATR |

`aligned_long` is true when `above_50`, `stack_up` and `rs_spy` above
`rs_min` (default 0) all hold *(my call)*.

The spec allows the weekly timeframe or the daily 50/200 relationship; slice 1
uses the daily one *(my call)*, because a weekly bar that includes the current
unfinished week is a lookahead trap not worth opening for the first slice.

### Pattern layer

**The signal record**, the same for every pattern, now and later:

| Field | Meaning |
|---|---|
| `date` | The trigger bar. The signal is known at this bar's close |
| `symbol`, `pattern`, `family`, `side` | `bull_flag`, `continuation`, `long` |
| `entry_ref` | The trigger bar's close |
| `invalidation` | The price that proves the pattern wrong; the stop reference |
| `measured_move` | The pattern's own target distance, when it has one |
| `features` | The pattern's quality features, as named numbers |

A pattern is a function from one stock's bars to a list of signals, registered
by name with its family. Slice 2 adds patterns by adding functions.

**The bull flag**, evaluated at each bar `t` using bars up to `t` only:

- **Flag:** the `f` bars ending at `t - 1`, for `f` from `flag_min_bars` to
  `flag_max_bars`.
- **Pole:** the run ending at the bar before the flag. Its high is the highest
  high of that run; its low is the lowest low within `pole_max_bars` before
  that high. The gain from low to high must be at least `pole_min_pct`.
- **Retracement:** the flag's lowest low must sit no more than `max_retrace`
  (default 0.5) of the pole's height below the pole's high.
- **Boundary:** the highest high of the flag bars *(my call: a level line, not
  a fitted sloping one; simpler and has no fitting step)*.
- **Trigger:** bar `t` closes above the boundary, on volume above the 20-day
  average volume measured through `t - 1`.

When several (pole, flag) pairs qualify at one bar, the builder picks one by a
fixed, documented tie-break. After a trigger, the same stock cannot trigger
again for `cooldown_bars`.

Features: pole gain, pole length, retracement depth, flag length, volume
contraction (average flag volume over average pole volume), range tightness
(average true range of the last `tight_bars` flag bars over ATR), and the gap
between the trigger bar's open and the prior close.

`invalidation` is the flag's lowest low. `measured_move` is the pole's height.

### Sizing and exits

One simulator serves every variant.

- **Entry:** the next bar's open after the signal, plus entry slippage. If
  that open is already at or below the stop, the trade is skipped and logged.
  If it is above `entry_ref` by more than `max_gap_atr` ATRs, the same.
- **Stop:** `stop.mode` is `pattern` (the invalidation level) or `atr`
  (entry minus `atr_mult` times ATR). A variant with no pattern always uses
  `atr`.
- **Target:** `target.mode` is `r_multiple` (entry plus `r_mult` times the
  risk) or `measured_move`.
- **Inside one bar:** if the bar's range touches both stop and target, the
  stop is taken. A bar that opens through the stop fills at the open.
- **Time limit:** `time_limit_bars` per regime at entry, shorter in `range`.
  Exit at that bar's close.
- **Regime flip while open:** `on_flip` is `hold`, `tighten_stop` (raise the
  stop to close minus `tighten_atr` ATRs, never lower it) or `exit` (next
  open).
- **Size:** risk per trade is a fixed fraction of a fixed notional equity, so
  shares = risk budget / (entry minus stop). Equity does not compound
  *(my call)*: every trade risks the same amount, so results do not depend on
  the order trades happen to come in.
- **One open trade per stock.** A signal on a stock already held is skipped
  and counted.
- **Costs:** `commission_per_share` (default 0, Schwab's stock rate),
  `slippage_bps` per side, and a larger `breakout_entry_slippage_bps` for the
  entry *(my call: the split; the figures are assumptions, since the app has no
  measured stock slippage)*.
- **Dividends** are ignored in slice 1. If the data turns out not to be
  dividend-adjusted, returns are price returns and the report says so.

**The ledger**, one row per trade: symbol, pattern, variant, signal date, entry
date and price, exit date and price, exit reason, shares, R multiple net of
costs, return, regime at entry, every trend and pattern feature, the SPY return
over the same window (matched to the entry and exit timing as closely as daily
bars allow), and the excess return. Sorted by entry date then symbol. This is
acceptance criterion 3.

### Validation

**The four variants** (the spec's), on one snapshot and one config:

| Variant | Enters when |
|---|---|
| Pattern only | Any bull flag signal |
| Trend only | `aligned_long` turns from false to true |
| Regime plus trend | The same, and the day's regime is in the allowed list |
| All three | A bull flag signal, `aligned_long` true, regime allowed |

**Allowed regimes for the bull flag:** `trend_up_quiet` and
`trend_up_volatile`. The spec says continuation patterns trade in trending
states; `trend_down` is out for a long trade and `range` is not a trend. The
list is in config.

**A fifth, the matched control** *(my call; it is the most direct form of the
spec's key test)*. "All three" against its control answers: on a day the trend
and regime already favour, does waiting for the flag add anything?

- **The candidates** for a real trade are *other* stocks on the *same signal
  date*, with `aligned_long` true and no flag trigger on that day or in the
  `cooldown_bars` before it. The regime is the market's, so it is the same for
  both. Everything used is known on the date.
- **The pool** is the `nearest` (default 20) candidates by ATR as a percent of
  price, so a quiet stock is not compared with a wild one. Candidates that
  cannot fill at the next open are left out.
- A real trade with fewer than `min_matches` (default 5) left is **unmatched**:
  it is counted and reported, and neither side of the comparison uses it.
- **A control set** is one stock drawn at random per matched trade, each
  simulated on its own with the ATR stop and the same target, time and flip
  rules. Control trades may overlap each other.
- **`control_draws` sets are drawn** (default 200), from one seed. The report
  gives the spread of the control sets' mean R. One draw would make the verdict
  depend on the seed; many draws make it a distribution to compare against.

**Why the same date and not the same stock.** The first version of this design
drew random days from the same stock and calendar year, away from any trigger.
The branch review showed that was unfair in two ways. Keeping away from triggers
*ahead* uses the future, and those days are mostly just before a rally (+0.80 R
on simulated stocks with no edge). And real flags cluster on the same market days
while the random days were spread over the year, so the control sets varied too
little: the 95th percentile check passed 12.7% of the time with no edge present.
With same-date matching it passes 5.0% of the time (300 simulated markets of 170
stocks, zero costs; real minus control -0.002 R, standard error 0.004).

**The primary run** *(my call; this is the one configuration the decision rule
judges, fixed here so it is not chosen after seeing results)*:

| Setting | Primary value |
|---|---|
| `stop.mode` | `atr`, `atr_mult` 2.0 |
| `target.mode` | `r_multiple`, `r_mult` 2.0 |
| `time_limit_bars` | 20, and 10 when the regime at entry is `range` |
| `on_flip` | `hold` |

The ATR stop is primary because the control can only use an ATR stop, so R is
like for like. The pattern stop and the measured-move target are also run and
reported, as secondary rows that the decision rule does not read. One
`ablation` command is one trial in the log, whatever rows it prints. A change
to any primary value is a new trial and is visible as one.

**Per variant, overall and by regime:** trade count, win rate, average R,
expectancy net of costs, maximum drawdown, mean excess return over SPY, and the
skipped-signal counts. Maximum drawdown is on cumulative realised R ordered by
exit date *(my call; a portfolio curve with position limits is a later
question)*.

**Rolling windows.** Slice 1 fits nothing, so there is no model to walk
forward. The report still breaks every metric out by calendar year, so a result
that comes from one year is visible. The purge helper (drop training trades
whose holding window crosses the split) is added to `shared/ml/walkforward.py`
with tests now, and first used by the expectancy table in slice 4.

**The decision rule, fixed before the first run** *(my call; the operator
should confirm or replace it)*. On the primary run, the bull flag "adds edge"
only if all hold:

1. "All three" has positive expectancy net of costs.
2. Its mean excess return over SPY is positive.
3. The mean R of its matched trades is above the 95th percentile of the control
   sets' mean R.
4. At least `min_trades` (default 100) matched trades.

Anything less is reported as "no measured edge".

**Trial log.** Every `ablation` run appends one line to `trials.jsonl`: time,
git commit, config hash, snapshot key, and each variant's headline figures. The
report prints how many trials precede it. This is the guard against choosing
the best of many runs.

**Reproducibility.** The report prints a hash of the ledger. A test runs the
pipeline twice on synthetic bars and requires equal hashes.

### Command line

```
python trade-analyzer/research/patterns/run.py fetch         # on the box, proxy up
python trade-analyzer/research/patterns/run.py regime-plot
python trade-analyzer/research/patterns/run.py ablation
```

`ablation` writes the ledgers (CSV), the comparison report (Markdown) and the
trial-log line.

### Done when

The spec's five acceptance criteria hold: the lookahead test passes for the
three layers; one command produces the comparison report; every ledger row has
its regime, features and index return; no threshold is hard-coded; two runs
give the same ledger. And the first real run's report is in the operator's
hands, with the two data facts recorded.

## Later slices

Outlines only. Each gets a short design of its own, informed by slice 1's result.

**Slice 2: more patterns, both sides.**
- A swing-point finder behind one interface, with two versions: kernel-smoothed
  extrema with a confirmation lag (the paper's method, local linear form), and
  ATR-reversal. A swing is emitted only once confirmed and never revised.
- The paper's ten patterns as written, plus the bear flag.
- A chance baseline: each detector run on shuffled or simulated prices.
- Shorts: `aligned_short`, and `market_filter`'s rule that a short in a rising
  market is a relative trade. Short results carry a note that borrow cost is
  not modelled.
- A rule for two patterns firing on one stock on one day.
- The paper's distribution test, used to order patterns for study, never to
  discard one.

**Slice 3: volume profiles.**
- A causal profile per stock per day from daily bars (each day's volume spread
  across its range), smoothed with a kernel whose bandwidth is in ATR units,
  labelled as an approximation.
- Features (price against value area, nodes above and below), node-based stop
  and target modes, and one more ablation variant with and without them.

**Slice 4: the edge model.**
- The gate: config maps each pattern family to its allowed regimes.
- The expectancy table per pattern x regime cell, recomputed on training data
  inside each purged walk-forward fold, with `min_trades_per_cell`.
- The meta-label classifier only on the operator's request, and only if the
  table shows the regime separates good signals from bad.
- A window longer than five years, which the per-cell counts and the
  walk-forward folds need. Best done on bought data.

**Data swap, whenever data is bought:** a second bar source class. Every
earlier result is rerun on it, and the upper-bound note comes off.

## Left to the builder

- Function signatures and internal structure of each module.
- The bull flag's tie-break among qualifying (pole, flag) pairs.
- The exact matching of the SPY window to entry and exit timing.
- The SVG's look.
- Default values not stated above, chosen sensibly and placed in config.
- Whether `indicators.py` can import an existing ATR. The repo has three, each
  inside a hyphenated app folder; a private one here is acceptable, with a note.

## Decision: Trade Ideas does not use this yet (2026-12-12)

Trade Ideas posts the best-scoring Strong or Good trade from the Market Scanner.
Nothing in it, or anywhere else in the app, reads this study, and that stays so for
now:

- The bull flag is unproven, and the ideas are public (X, Discord, Telegram, the
  website).
- The study measures a stock held for up to 20 trading days. An idea is an options
  trade, where volatility, time decay and the strikes matter too, so a pass here is
  not evidence for options.
- The universe holds only survivors, so even a pass is an upper bound.
- Changing how ideas are picked breaks the weekly review's comparison with earlier
  weeks.

It is reconsidered in this order, each step only if the one before it holds:

1. The first real run passes all four checks of the decision rule.
2. A "bull flag present" tag is recorded beside each idea without changing which
   are picked, and tagged ideas are compared with untagged ones in the Paper Ledger.
3. Only if tagged ideas do better, the flag may influence the pick, for bullish
   trades (call debit spreads, put credit spreads), as a tie-breaker or a small
   addition to the score.

Step 1 failed on 2026-12-12 (below), so the bull flag stays out. Another pattern
starts again at step 1.

## Result of trial 1 (2026-12-12)

**No measured edge.** The primary run, with the shipped settings (config
`fbeb32c26559b806`, code `b314d65`, snapshot `93ee00a6b40d510a`): 182 of 186
symbols, trades from 2021-12-12 to 2026-12-11.

| Check, fixed before the run | Result | Passed |
|---|---|---|
| Positive expectancy after costs | -0.08 R per trade | no |
| Positive mean excess over the index | -0.23% per trade | no |
| Beats the matched control | -0.08 R; the bar was 0.03 R, the control's median -0.07 R | no |
| At least 100 matched trades | 296 | yes |

| Variant | Trades | Win rate | Net R | Excess over index |
|---|---:|---:|---:|---:|
| pattern_only | 823 | 43% | -0.03 | -0.24% |
| trend_only | 3,021 | 45% | 0.01 | -0.30% |
| regime_trend | 1,629 | 41% | -0.01 | -0.39% |
| all_three | 296 | 39% | -0.08 | -0.23% |

Checked outside the study's code, the same day:

- All 296 trades were replayed independently and agree.
- 62 of about 228,000 traded-window bars have an open outside their own high and
  low, nearly all on 2023-01-24 and 2023-06-05. None of the 296 was bought then.
- The flag pays 10 bps more to enter than the control. With equal costs it makes
  about -0.06 R, ahead of 58% of the control sets: still no pass.
- Resampling whole months puts the mean between -0.23 and 0.07 R. That rules out a
  large edge, not a tiny one.

**What follows.**

- Do not tune the flag's settings on this data until a version passes. Each try is
  a trial, and enough of them pass by chance.
- Flags in a falling market made 0.18 R over 140 trades. That is the best of many
  cells, its interval spans zero (-0.12 to 0.42 R), most of it is the second half
  of 2022, and trend_only made 0.11 R there too, so it may only be rebounds. It is
  a hypothesis for new data, not a finding.
- A different pattern may be tested on the same setup, with its rules written down
  before its first run.

## Calls made here, for the operator to check

1. Home and name: `trade-analyzer/research/patterns/`, `config/pattern_lab.toml`.
2. Universe of about 170; no VIX in slice 1. (The five-year window is the
   operator's decision.)
3. The exact regime rules, and the two-close confirmation.
4. `aligned_long` from the daily 50/200 relationship, not the weekly bar.
5. The flag's boundary as a level line.
6. Fixed, non-compounding risk per trade; drawdown on cumulative R.
7. Slippage split into a normal and a breakout-entry figure; both assumed.
8. The matched control as a fifth variant, drawn 200 times. *(The operator
   approved same-date matching on 2026-12-12, before any run on real data.)*
9. The primary run: ATR stop at 2 ATRs, target at 2R, 20 bars (10 in range),
   hold through a regime flip.
10. The four-part decision rule, fixed in advance and read on the primary run.
11. Stop and ask if Schwab's bars are not split-adjusted.
12. Long only in slice 1; shorts in slice 2.
