# Opening Scalp: the net-gamma regime study (read once, 2026-12-26)

Design: [2026-10-25-scalp-gamma-regime-study-design.md](../plans/2026-10-25-scalp-gamma-regime-study-design.md),
which declared the test, its settings and its pass rule before any of these outcomes were
read. The printed report is at the end, unedited.

## The question

Do the 15-minute calls' long options reach their target more often when dealers' net gamma
is negative than when it is positive?

## The answer

| Block | Result | Effect at the current volatility setting | p |
|---|---|---|---|
| Afternoon | **Pass** | +7.01 points | 0.0199 |
| Midday | **Pass** | +7.68 points | 0.0018 |
| Morning | **Fail** | -0.60 points | 0.5279 |

40 sessions, 2026-10-21 to 2026-12-17; outcomes read 2026-12-26 from prod's 2026-12-25
backup. The precondition passed first: 562 of 563 slots (99.82%) had the same sign live and
rebuilt, over 7 sessions (2026-12-15 to 2026-12-23).

## How to read it

- **It is a difference between two win rates, not a profit.** The report does not print the
  win rates themselves, and nothing here says buying options on a negative-gamma afternoon
  makes money. The intraday study's verdict (no usable edge) stands.
- **It is about how far price moves, not which way.** Both long trades, with and against the
  move, did better on negative gamma in the afternoon and at midday.
- **The afternoon effect is about half the +13.3 points first seen** (August to October). That
  is the usual fate of an effect found by looking. Plan on the smaller figure.
- **Midday was not predicted to be as large as the afternoon.** The first look had it at +4.2
  points. It passed the declared test, but the "0-DTE gamma peaks late" story does not
  explain it.
- **The morning fail** means no effect as large as it first looked, not proof of none.
- The per-symbol, credit and timeout figures are printed beside the result and decide nothing.

## What it allows

- Phase 2 of the design (section 4): an unsigned regime factor in the chance model for the
  afternoon and midday blocks only. Morning gets none. It needs its own plan.
- The study's sessions are no longer reserved. A dealer group may be tested in the range
  forecast (`range_inputs.py`) once the Gamma Archive holds about 80 sessions.
- Running this again with other settings is a new study, declared and run as one.

## The report, unedited

~~~markdown
# Gamma regime study - 2026-12-26 (Python 3.11.9)

Settings: as declared.
Early-close days left out: 2026-11-27, 2026-12-24, 2027-11-26.

Sessions: 2026-10-21 to 2026-12-17 (40).

Precondition: passed (99.82% of slots agree over 7 sessions).

**afternoon: PASS**

| Multiplier | Negative minus positive gamma |
|---|---|
| x0.8 | +5.14 pp |
| x1.0 | +7.01 pp |
| x1.25 | +4.80 pp |
| x1.5 | +6.42 pp |

p-value: 0.0199. Pairs (day and symbol): 79 negative gamma, 51 positive.

Reported, never decided

| Figure | Value |
|---|---|
| $SPX alone | +9.09 pp |
| SPY alone | +7.00 pp |
| QQQ alone | +5.41 pp |
| /ES alone | - |
| /NQ alone | - |
| Credit trades | +3.19 pp |
| Long, with the move | +9.69 pp |
| Long, against the move | +4.33 pp |
| Timeouts, negative gamma | 1.55% |
| Timeouts, positive gamma | 6.70% |

**midday: PASS**

| Multiplier | Negative minus positive gamma |
|---|---|
| x0.8 | +4.50 pp |
| x1.0 | +7.68 pp |
| x1.25 | +9.32 pp |
| x1.5 | +8.45 pp |

p-value: 0.0018. Pairs (day and symbol): 82 negative gamma, 57 positive.

Reported, never decided

| Figure | Value |
|---|---|
| $SPX alone | +8.50 pp |
| SPY alone | +7.39 pp |
| QQQ alone | +8.02 pp |
| /ES alone | - |
| /NQ alone | - |
| Credit trades | +5.51 pp |
| Long, with the move | +9.93 pp |
| Long, against the move | +5.43 pp |
| Timeouts, negative gamma | 6.09% |
| Timeouts, positive gamma | 16.32% |

**morning: FAIL** (p above alpha; effect below the floor; not above 0 at every multiplier)

A fail does not show there is no effect, only that it is not as large as it first looked.

| Multiplier | Negative minus positive gamma |
|---|---|
| x0.8 | +0.33 pp |
| x1.0 | -0.60 pp |
| x1.25 | +0.92 pp |
| x1.5 | +1.50 pp |

p-value: 0.5279. Pairs (day and symbol): 84 negative gamma, 59 positive.

Reported, never decided

| Figure | Value |
|---|---|
| $SPX alone | -1.01 pp |
| SPY alone | -1.49 pp |
| QQQ alone | +1.68 pp |
| /ES alone | - |
| /NQ alone | - |
| Credit trades | +0.25 pp |
| Long, with the move | -7.81 pp |
| Long, against the move | +6.61 pp |
| Timeouts, negative gamma | 3.83% |
| Timeouts, positive gamma | 5.30% |
~~~
