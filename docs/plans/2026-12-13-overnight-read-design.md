# Overnight trend and regime: proposed scope

**Status: proposed, 2026-12-13. Nothing is built.** All times are Central.

## What was asked

Stocks have traded overnight (20:00 to 03:00) since 2026-12-06. The Market Trend and the
market regime stay at the close until 08:30. The operator asked for an overnight version of
both, designed only on inputs the probe shows to move overnight.

## What the night of 2026-12-06 showed

From `tools/overnight_probe.py --report` (323 samples, 84 of them overnight), and a check of
more symbols at 21:35 on 2026-12-13.

| Input | Overnight |
|---|---|
| SPY, QQQ, NVDA `lastPrice` | **Frozen** at the last 18:59 trade until between 02:25 and 02:30, then live |
| The same quotes' `extended` block | **Live** from before 20:00 to 03:00, then frozen |
| `totalVolume` | Still the previous day's until the same moment, then restarts from zero |
| SPY 5-minute bars | None overnight. They start at 06:00 and end at 18:55 |
| `/ES` 5-minute bars | **All night**, with volume |
| `$SPX`, `$NDX` | Frozen until the open |
| `$VIX`, `$VIX9D`, `$VIX1D`, `$VIX3M` | Frozen at 21:35. When `$VIX` restarts is not yet measured |
| NYSE advancers, decliners, `$TICK` | Zero |
| Sector funds | 6 of 11 had an overnight price at 21:35. XLI, XLY, XLP, XLB and XLC had none |
| Index option open interest | Zero all night |

Two consequences:

1. **No code reads the `extended` block.** From 20:00 to about 02:30 every stock price in the
   app is the evening's last trade. On 2026-12-07 NVDA read 133.63 while it traded near 137.
2. **The composite starts too early.** `scheduler.live_window` opens at midnight, so for
   about two and a half hours it scores sector funds on frozen prices as if they were live.

The switch was seen on one night only, a Sunday into a Monday.

## Does the night say anything about the day?

`/ES` 5-minute bars, 139 sessions, 2026-05-26 to 2026-12-11. With 139 sessions, a
correlation inside about +/-0.17 is indistinguishable from zero.

| Overnight reading at 03:00 | Against | Correlation |
|---|---|---:|
| Move since the 15:00 close | the opening gap | 0.87 |
| Move since the 15:00 close | open to close | 0.04 |
| Move since the 15:00 close | the first hour | 0.00 |
| High-low range | the regular session's range | **0.44** |
| High-low range, yesterday's range held equal | the regular session's range | **0.31** (0.28 and 0.32 in the two halves) |
| How directly it moved | the regular session's range | 0.02 |

- **Direction: no.** After an overnight move of 0.25% or more, the regular session went the
  same way 34 times in 65 (52%). The move shows where the open will be and nothing after it.
- **Range: yes, modestly.** Ranked against the 20 nights before it:

| The night was | Nights | Middle day's range | Wider than its 20-day median |
|---|---:|---:|---:|
| Quiet | 40 | 0.72% | 30% |
| Usual | 39 | 0.87% | 44% |
| Wide | 40 | 1.03% | 75% |

At 08:25 the link is weaker (0.22 with yesterday held equal), and only "quiet" still
separates. These are in-sample figures from one span of seven months. All but the last week
predate overnight trading in stocks.

## Ways to build it

| | What | For | Against |
|---|---|---|---|
| A | Run today's trend and regime all night | One number, one name | Most inputs are dead: no breadth, VIX, dealer structure or SPY bars. Their weight would fall on what is left, under a name that means something else by day |
| **B** | **A separate overnight read from `/ES`, SPY and QQQ** | Every input is live, and the closing readings stay what they are | A second reading to learn |
| C | Only fix the frozen prices | Smallest | Does not answer the request |

**Recommended: B, after a small fix first.**

## Proposed work

**Slice 1: stop scoring frozen prices.** The composite holds the closing reading until the
pre-market start (03:00, `[day_phases] premarket_start`) instead of midnight. Small, and
worth doing whatever is decided about the rest.

**Slice 2: the overnight read**, shown from 20:00 to 08:30 beside the closing trend and
regime, which do not change:

- **Move**: `/ES` against its price at the 15:00 close, with SPY and QQQ from the `extended`
  block until 03:00 and `lastPrice` after.
- **Night's range**: Quiet, Usual or Wide against the 20 nights before. The only part with
  measured meaning, so its hover gives the table above.
- **Path**: Rising, Falling or Sideways, from the same bars. Its hover says that overnight
  direction has not carried into the day.

One pure module in `market_svc`, which already follows the futures at night, and one cache
view. Thresholds and times go in a config file. The contract roll needs care:
`futures_ref.py` records that Schwab's bars ignore the contract month.

**Slice 3, optional: overnight prices on other screens.** The Symbol page and the Portfolio
would show the overnight price, labelled, beside the close. Option prices do not move
overnight, so no option is repriced from it.

## What it must not do

- Feed the composite, the trend, the five regime names, the sentiment bridge, alerts or any
  paper trade.
- Say or imply that the overnight direction predicts the day.
- Show a sector line that hides how many funds have traded. It is left out of slice 2; the
  night of 2026-12-13 is being sampled to see whether it deserves a place.

## To settle before slice 2

1. The 02:25 to 02:30 switch on an ordinary weeknight, and when `$VIX` restarts.
2. Where it appears. Proposed: the Desk and the Market Trend page.
3. Whether the public website shows it. Proposed: not at first.

The `/ES` study was a one-off script. Slice 2 would keep it under `tools/`, so the table can
be rerun once more nights with overnight stock trading exist.
