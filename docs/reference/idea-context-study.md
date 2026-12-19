# Trade-idea context study: first replay

Source: `prod_2026-12-17_2002` backup (stores copied to a scratch folder; nothing opened for writing). Command: `python tools/idea_context_compare.py replay --backup <copy>`. Design: [the market-context design](../plans/2026-12-19-trade-idea-market-context-design.md).

Read this before the table: the replay judges the rules on prior-session readings only. The Opportunity Board and dealer layers need `gex_history.db` (about 3 GB) and were left out, so `board_trend_opposes` and `short_premium_below_flip` are `absent` throughout, as are the regime filter, market read and regime key. Of 504 trades, 454 are bearish put debit spreads (`BEAR_PUT`) and 467 are bearish in all, only 16 bullish, entered on 41 days that were nearly all one market regime (below). Days overlap heavily (one rule fires on 13-14 days), so read `t (day)`, not the raw `n`. No fired group reaches |t| of 2; only some "passed" groups do, which says the kept trades were positive, not that a rule works.

---

# Idea context replay

Trades: 504 closed ideas, entry days 2026-10-21 to 2026-12-17 (41 days).

SPY (prior session) was below its 20-day average on 36 of 41 readable entry days, so every rule is judged in one market regime.

Not reconstructible from a backup, so these report `absent`: the Opportunity Board and dealer positioning, the regime filter, the market read, the regime key, and contract-alert sides (a uoa / big_delta alert is no reading; only crossovers read). Sector day move is the prior session's.

Switched on in this config: regime_opposes, state_leans_against, stressed_no_short_premium, broad_market_opposes, breadth_opposes, board_trend_opposes, short_premium_below_flip, flow_opposes.

| rule | state | n | days | mean R | win % | t (day) |
|---|---|---:|---:|---:|---:|---:|
| regime_opposes | fired | 0 | 0 | - | - | - |
| regime_opposes | passed | 0 | 0 | - | - | - |
| regime_opposes | absent | 504 | 41 | +0.095 | 66 | +1.92 |
| state_leans_against | fired | 167 | 14 | -0.011 | 62 | -0.85 |
| state_leans_against | passed | 316 | 30 | +0.166 | 69 | +2.17 |
| state_leans_against | absent | 21 | 14 | -0.124 | 52 | -0.76 |
| stressed_no_short_premium | fired | 0 | 0 | - | - | - |
| stressed_no_short_premium | passed | 0 | 0 | - | - | - |
| stressed_no_short_premium | absent | 504 | 41 | +0.095 | 66 | +1.92 |
| broad_market_opposes | fired | 0 | 0 | - | - | - |
| broad_market_opposes | passed | 0 | 0 | - | - | - |
| broad_market_opposes | absent | 504 | 41 | +0.095 | 66 | +1.92 |
| breadth_opposes | fired | 119 | 13 | -0.071 | 50 | -1.00 |
| breadth_opposes | passed | 364 | 32 | +0.162 | 72 | +2.20 |
| breadth_opposes | absent | 21 | 14 | -0.124 | 52 | -0.76 |
| sector_opposes | fired | 140 | 29 | +0.139 | 67 | +0.42 |
| sector_opposes | passed | 218 | 37 | +0.051 | 65 | +1.63 |
| sector_opposes | absent | 146 | 35 | +0.118 | 66 | +1.09 |
| board_trend_opposes | fired | 0 | 0 | - | - | - |
| board_trend_opposes | passed | 0 | 0 | - | - | - |
| board_trend_opposes | absent | 504 | 41 | +0.095 | 66 | +1.92 |
| short_premium_below_flip | fired | 0 | 0 | - | - | - |
| short_premium_below_flip | passed | 0 | 0 | - | - | - |
| short_premium_below_flip | absent | 504 | 41 | +0.095 | 66 | +1.92 |
| flow_opposes | fired | 1 | 1 | +0.259 | 100 | - |
| flow_opposes | passed | 104 | 22 | -0.028 | 62 | +0.49 |
| flow_opposes | absent | 399 | 41 | +0.127 | 67 | +2.09 |

| shipped rules | n | days | mean R | win % | t (day) |
|---|---:|---:|---:|---:|---:|
| vetoed | 286 | 26 | -0.033 | 57 | -0.91 |
| kept | 218 | 28 | +0.263 | 78 | +1.68 |
| all | 504 | 41 | +0.095 | 66 | +1.92 |
