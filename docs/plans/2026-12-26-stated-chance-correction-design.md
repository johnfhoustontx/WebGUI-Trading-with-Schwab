# Stated chances and their correction (ML roadmap Group C)

Date: 2026-12-26. Shadow only.

## The rule it works under

Model Health's design records the operator's words: "Just flag it on the page, don't
change anything", and that no recalibrated figure is shown anywhere, that page included.
That holds. This publishes SCORES: what was said, what happened, and whether a correction
would have been closer. It never publishes a corrected chance, and changes no screen.

## What is scored

Each chance is judged by the event it is about, which the first Model Health table does
not do for signals (it asks whether the trade closed in profit).

| Chance | Event | Outcome from |
|---|---|---|
| Opening Scalp, 08:36 and 15-minute | target reached | the study's outcomes |
| Swing, 0-DTE, Income: 1 - short delta | short strike finishes out of the money | close on expiration |
| Posted trade ideas: probability of profit | worth more than it cost at expiration | close on expiration |

An idea's probability is kept only on its archived caption (whole percent), so it is read
there. Iron condors are left out of the signals: the store holds one combined delta.
Closes come from `rv_history` in `iv_history.db`; `$SPX` from the last 5-minute bar.
`$XSP` has no stored close and is left out.

## The correction

A line on the log-odds (intercept and slope) held towards "change nothing", refitted before
each day on trades SETTLED before it. Two parameters, because the samples hold dozens of
days, not thousands; an isotonic curve would fit the noise. Two opponents: the chance as
stated, and the usual rate. Beating the first but not the second means the chance carried
nothing worth correcting. A verdict needs 40 scored days.

## First run (prod backup of 2026-12-25)

| Chance | Said | Happened | Correction minus stated (Brier) | Correction minus usual rate | Days |
|---|---|---|---|---|---|
| 08:36 scalp | 43% | 47% | -0.032 (-0.055 to -0.011) | +0.005 (-0.006 to +0.016) | 26 |
| 15-minute scalp | 40% | 43% | -0.001 (-0.003 to +0.000) | -0.003 (-0.008 to +0.001) | 27 |
| Swing | 80% | 76% | +0.003 (-0.005 to +0.010) | -0.014 (-0.029 to +0.001) | 61 |
| 0-DTE | 82% | 78% | +0.001 (-0.010 to +0.011) | -0.026 (-0.048 to -0.008) | 44 |
| Income | 77% | 78% | not yet scored | not yet scored | 0 |
| Trade ideas | 50% | 59% | +0.046 (+0.007 to +0.086) | -0.009 (-0.019 to +0.002) | 25 |

No chance has earned a correction. The delta-implied chances are about right. The 08:36
scalp chance can be improved only by flattening it to the usual rate, so it carries no
information. The ideas' gap did not hold from one stretch to the next: correcting for it
made them worse. Do not tune to these figures.
