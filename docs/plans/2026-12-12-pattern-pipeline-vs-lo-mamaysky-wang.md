# Pattern pipeline against Lo, Mamaysky and Wang (2000): variances

**Date:** 2026-12-12 · **Status:** comparison only. Nothing is designed or built.
**Compares:** the operator's pipeline spec, as scoped in the
[integration assessment](2026-12-12-pattern-regime-trend-pipeline-assessment.md)
(several patterns, volume profiles), against Lo, Mamaysky and Wang,
"Foundations of Technical Analysis: Computational Algorithms, Statistical
Inference, and Empirical Implementation", *Journal of Finance* 55(4), 2000
(below: "the paper").
**Source caution:** the paper's details below are stated from knowledge of it.
It was not re-read in this session. The parameters marked *(check)* should be
confirmed against the text before a design copies them.

## Summary

The two ask different questions. The paper asks whether a chart pattern carries
any information: does the distribution of returns after a pattern differ from
the distribution on any day. The pipeline asks whether a pattern can be traded
at a profit after costs, in a given market regime, over and above trend and
market drift. The paper answers its question with "yes, for several patterns"
and says plainly that this is not evidence of trading profit. The pipeline
starts where the paper stops.

The paper's largest contribution to this project is its method for defining
patterns objectively. The spec has no equivalent and can adopt it.

## What the paper does

- **Smoothing.** Fits a kernel regression (a weighted moving average with a
  Gaussian weight) to closing prices inside a rolling window. The bandwidth is
  chosen by cross-validation and then multiplied by 0.3 *(check)*, because the
  cross-validated value smooths away the patterns.
- **Extrema.** Finds the local highs and lows of the smoothed curve, then maps
  each back to the raw high or low next to it.
- **Patterns.** Ten, each a set of inequalities on five consecutive extrema:
  head and shoulders and its inverse, broadening top and bottom, triangle top
  and bottom, rectangle top and bottom, double top and bottom. Tolerances are
  fixed numbers, for example the shoulders within 1.5% of their average, a
  rectangle's tops within 0.75% *(check)*.
- **Window and lag.** A window of 35 trading days plus 3 *(check)*. The pattern
  must complete inside the window, and the return is measured only after the
  3-day lag, so the pattern is one a trader could have seen by then.
- **Data.** CRSP daily data for NYSE/AMEX and Nasdaq stocks, 1962 to 1996, in
  five-year subperiods. Ten stocks drawn at random from each of five size
  groups per subperiod. CRSP includes stocks that were later delisted.
- **Outcome.** The one-day return after the lag, standardised per stock.
- **Test.** Goodness of fit across return deciles, and a Kolmogorov-Smirnov
  test, of the after-pattern distribution against the unconditional one.
- **Volume.** Repeats the test split by whether volume was rising or falling
  through the window.
- **Null check.** Counts the same patterns in simulated random-walk prices, to
  show how often they appear by chance.

## Variances

| Dimension | The paper | The pipeline (spec and assessment) | Consequence |
|---|---|---|---|
| Question | Does a pattern carry information? | Does it make money after costs, by regime? | The paper's positive result does not carry over. A pattern can shift the return distribution and still not pay. |
| Pattern definition | Extrema of a kernel-smoothed price, then fixed inequalities | Hand-written numeric rules per pattern (pole, retracement, duration) on raw bars | The spec has no stated way to find swing highs and lows. The paper supplies one. |
| Pattern set | Ten reversal and consolidation shapes. No flags or pennants | Bull flag first; flags, pennants, triangles, double tops, head and shoulders, base breakouts as candidates | The spec's lead pattern has no counterpart in the paper. A flag needs a pole, which is a size-of-move rule the paper's method does not have. |
| Trigger | Completion of the shape plus a fixed lag | A breakout close through the pattern's boundary, with a volume condition | The paper tests the shape; the spec tests the shape and its breakout. Results are not comparable one to one. |
| Outcome | One-day standardised return | A managed trade: stop, target, time limit, in R multiples | The paper says nothing about a holding period of days or weeks, which is what the pipeline trades. |
| Statistic | Whole-distribution difference | Expectancy, win rate, drawdown, excess over the index | A distribution test can find a change in spread with no change in the average. Expectancy needs the average to move. |
| Costs | None | Commission and slippage on every variant | The paper's result is before costs. |
| Market regime | Not conditioned. Subperiods only | Central: gate and expectancy per pattern x regime | No published support from the paper for the regime split. It is the pipeline's own hypothesis. |
| Stock trend | Not conditioned | Trend alignment and relative strength per stock | Same. |
| Volume | Rising or falling volume through the window, as a split | Breakout volume above average, volume contraction, and volume profiles | The paper found the volume split changed results for some patterns. That is mild support for volume features, none for volume by price, which it does not use. |
| Market benchmark | Standardised returns per stock, no index comparison | Index return over each trade's holding window | The pipeline is stricter. |
| Ablation | None | Pattern only, trend only, regime plus trend, all three | The pipeline is stricter. |
| Out-of-sample | Subperiods reported side by side; rules fixed in advance | Walk-forward with purged boundaries | Different protections. The paper avoids fitting by never tuning; the pipeline tunes and so needs the walk-forward. |
| Multiple testing | Ten patterns, fixed parameters, no correction | Trial log across patterns and regime definitions | The pipeline is stricter, and needs to be, since it tunes. |
| Universe | Random draw across size groups, delisted stocks included | A hand-picked list of large, liquid survivors | The pipeline is weaker here. This is the assessment's survivorship point; the paper shows the standard to meet. |
| Period | 1962 to 1996, 35 years | About five years through Schwab | Seven times less history. The paper's pattern effects were strongest in Nasdaq stocks and varied by subperiod. |
| Lookahead | Pattern must complete in the window; return taken after a lag | Data to bar `t` only; entry next bar; truncation test | Same intent. The paper's lag is a specific, usable rule for the swing-point finder. |
| Chance baseline | Pattern counts in simulated random-walk prices | None | The spec has no check on how often a detector fires on noise. |
| Sides | Tops and bottoms, both tested | Long only by default; shorts an open decision | The paper covers the bearish shapes the assessment lists as optional. |
| Sizing and exits | None | Fixed-fractional risk, ATR or pattern stop, regime time limit | Outside the paper. |
| Machine learning | None | Meta-label classifier on pattern quality, later | Outside the paper. |

## What the pipeline could adopt from the paper

1. **Kernel-smoothed extrema as the shared swing-point finder.** The assessment
   names this primitive as the piece most exposed to lookahead. The paper's
   version is objective, has one main parameter (the bandwidth), and comes with
   a rule for when an extremum counts as known.
2. **The ten definitions as written.** Head and shoulders, double top and
   bottom, triangle and rectangle are already numeric there. Using them
   unchanged spends no trials on tuning and lets the first result be checked
   against a published one.
3. **A cheap first screen before the trade simulator.** Compare the forward
   return distribution after a pattern with the unconditional one, per regime.
   A pattern that shows no difference at any horizon is unlikely to survive
   stops and costs, and can be dropped before the expensive stage.
4. **A chance baseline.** Run each detector on simulated or shuffled prices and
   report how often it fires. A detector that fires as often on noise is
   describing noise.
5. **Standardised returns per stock**, so a volatile stock's patterns do not
   dominate a cell.
6. **Sampling across size groups**, if a wider universe is bought, so the result
   is not a large-cap result only.

## What the paper does not support

- **Flags, pennants and base breakouts.** Not in its ten.
- **Conditioning on market regime or stock trend.** Not tested.
- **Profit.** The authors say the information they find does not by itself
  mean a trading profit. The published discussion of the paper (Jegadeesh, same
  journal issue) argued the effects on average returns were small; stated from
  memory, to be checked.
- **Volume profiles.** The paper's volume variable is a trend in turnover, not
  volume by price.
- **Any horizon past one day.**

## The Nadaraya-Watson estimator and where it applies

The paper's smoother is the Nadaraya-Watson estimator. This section looks at it
on its own terms, because adopting the paper's method means adopting its
weaknesses too. Stated from knowledge of the method; nothing was run.

### What it is

A weighted average of the observations, where the weight falls off with
distance from the point being estimated:

```
m(x) = sum( K((x - x_i) / h) * y_i ) / sum( K((x - x_i) / h) )
```

`K` is the kernel (the paper uses a Gaussian), `h` is the bandwidth. With time
as `x` and price as `y`, it is a moving average with bell-shaped weights,
centred on each bar. It fits a constant locally, which is the simplest member
of the local-polynomial family.

It needs no library: about twenty lines of numpy, in keeping with `shared/ml`.
On a 38-bar window the cost is negligible for any universe this project would
use.

### Properties that matter here

1. **It is two-sided, so it repaints.** The smoothed value at bar `t` uses bars
   after `t`. As new bars arrive, the curve near the right edge moves, and an
   extremum found there can shift or vanish. This is the known fault of the
   "Nadaraya-Watson envelope" indicators on charting platforms. Used naively it
   breaks the spec's hard rule on lookahead.
2. **It is biased at the edges.** At the last bar the kernel has data on one
   side only, so the estimate is pulled toward the interior and lags a trending
   price. The most recent bars are where a signal is decided, and that is where
   the estimator is weakest. A local linear fit (a line, not a constant, fitted
   with the same weights) removes most of this edge bias for the same cost.
3. **A one-sided version is only a moving average.** Restricting the kernel to
   past bars makes it causal, and turns it into a Gaussian-weighted moving
   average with the usual lag. There is no causal version that keeps the
   two-sided curve's shape.
4. **The bandwidth decides the answer.** A small `h` finds many small patterns,
   a large `h` few big ones. Cross-validation assumes independent errors, which
   prices do not have, and the paper's own correction (a fixed multiple of the
   cross-validated value) was chosen by eye. The bandwidth is a tuning
   parameter and belongs in the trial log.
5. **The bandwidth is in bars, not in price.** It does not adapt to
   volatility. A quiet stock and a volatile one get the same smoothing in
   time, and a flag's pole is defined by size of move, which this cannot see.
6. **Smoothing a random walk manufactures shapes.** Averaging random steps
   produces smooth waves with highs and lows that look like structure. The
   model behind the estimator (price is a smooth function of time plus noise)
   is not how prices behave. This is why the chance baseline above is a
   requirement and not an extra.

### Applicability by use

| Use in the pipeline | Applicable? | Why |
|---|---|---|
| Swing-point finder for the pattern library | Yes, with a confirmation lag | An extremum at bar `s` is emitted only at `s + d`, computed from the window ending there, and never revised afterwards. The same extremum will appear in several overlapping windows at slightly different bars, so a first-detection-wins rule is needed. The spec's truncation test is the check that this was done correctly. |
| Reproducing the paper's ten patterns | Yes | It is the paper's own method; using anything else is no longer a reproduction. |
| Flags, pennants and base breakouts | Partly | It can locate the flag's highs and lows. It cannot define the pole. A price-based finder (a swing counted once price reverses by a set ATR multiple) fits these better, because it is in the same units as the pole. |
| Per-stock trend feature | Marginal | The slope of a local linear fit at the last bar is a weighted regression slope. The momentum cascade already has one (`trend_strength`, slope times R squared). Little is gained. |
| Market regime | No | On the index it is a moving average with different weights. It lags like one and adds a parameter. The existing 50- and 200-day rules are easier to explain. |
| Bands or envelopes around the smoothed price | No | The two-sided band repaints; the one-sided band is a Bollinger-style band under another name. |
| Volume profile | Yes, in its sibling form | Kernel density smoothing (the same idea applied to a histogram, not the regression estimator itself) turns a binned volume-by-price profile into a smooth curve. High and low volume nodes then come from the curve's peaks and troughs, not from where the bin edges happened to fall. The bandwidth can be set in ATR units, which does adapt to volatility. No lookahead arises, since the profile only uses bars up to `t`. |
| Edge model diagnostics | Yes, one feature at a time | As a smooth curve of win rate or average R against one quality feature (retracement depth, say), it shows the shape of a relationship without assuming a line. It does not scale past two or three features at these sample sizes, so it is a diagnostic, not the classifier. |
| Intraday bars | No | The app has measured no usable direction edge intraday, and the edge bias is worst where an intraday signal is decided. |

### Assessment

The estimator is fit for one main job here: finding swing points objectively,
after the fact, with a lag. That is exactly how the paper uses it. It is not a
live indicator, and the lag it needs (the paper uses three bars) is a real cost
on a breakout entry.

Two recommendations follow, both for the design to confirm:

- **Make the swing-point finder swappable**, and run at least two: the kernel
  version for comparability with the paper, and an ATR-reversal version for
  flags. Compare them on the chance baseline and on how many bars each takes to
  confirm a swing.
- **Prefer the local linear form** wherever the estimate at or near the last
  bar is used.

## Additions to the open decisions

- **Swing-point finder**: kernel-smoothed, ATR-reversal, or both behind one
  interface.
- **Confirmation lag `d`**: fixed at the paper's value, or a logged trial
  parameter. It trades fewer false swings for a later entry.
- **Kernel-smoothed volume profile**: whether node detection uses a smoothed
  curve from the start, and its bandwidth in ATR units.

- **Hand-written pattern rules, or kernel-smoothed extrema with the paper's
  inequalities.** They can coexist: the paper's finder for the swing points,
  hand-written rules for the pole and breakout it lacks.
- **Bandwidth.** Fixed at the paper's value, or a logged trial parameter.
- **Whether to reproduce the paper first.** Running its ten patterns and its
  test on the stored daily bars would validate the detector against a known
  result before anything new is tested. It costs little and gives a reference
  point.
