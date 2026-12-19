# Trade-idea context study: first replay

Source: `prod_2026-12-17_2002` backup (stores copied to a scratch folder; nothing opened for writing). Command: `python tools/idea_context_compare.py replay --backup <copy>`. Design: [the market-context design](../plans/2026-12-19-trade-idea-market-context-design.md).

Read this before the table: the replay judges the rules on prior-session readings only. The Opportunity Board and dealer layers need `gex_history.db` (about 3 GB) and were left out, so `board_trend_opposes` and `short_premium_below_flip` are `absent` throughout, as are the regime filter, market read and regime key. The first version of this study counted 504 trades; 97 were an `idea_shadow` row booked as a copy of a posted `trade_idea` (same symbol, strategy, expiration and entry day), so the table below counts the 407 distinct trades. Nearly all are bearish (bearish-only result under the last table), entered on 41 days that were nearly all one market regime. Days overlap heavily (one rule fires on 13-14 days), so read `t (day)`, not the raw `n`. A "kept" group being positive says the book did well on those trades, not that a rule works; compare fired with passed.

---

# Idea context replay

Trades: 407 distinct closed ideas (97 `idea_shadow` duplicates of a posted `trade_idea` removed: same symbol, strategy, expiration and entry day), entry days 2026-10-21 to 2026-12-17 (41 days).

SPY (prior session) was below its 20-day average on 36 of 41 readable entry days, so every rule is judged in one market regime.

Not reconstructible from a backup, so these report `absent`: the Opportunity Board and dealer positioning, the regime filter, the market read, the regime key, and contract-alert sides (a uoa / big_delta alert is no reading; only crossovers read). Sector day move is the prior session's.

Switched on in this config: regime_opposes, state_leans_against, stressed_no_short_premium, broad_market_opposes, breadth_opposes, board_trend_opposes, short_premium_below_flip, flow_opposes.

| rule | state | n | days | mean R | win % | t (day) |
|---|---|---:|---:|---:|---:|---:|
| regime_opposes | fired | 0 | 0 | - | - | - |
| regime_opposes | passed | 0 | 0 | - | - | - |
| regime_opposes | absent | 407 | 41 | +0.081 | 65 | +1.75 |
| state_leans_against | fired | 130 | 14 | +0.002 | 62 | -0.70 |
| state_leans_against | passed | 257 | 30 | +0.141 | 67 | +2.00 |
| state_leans_against | absent | 20 | 14 | -0.178 | 50 | -0.94 |
| stressed_no_short_premium | fired | 0 | 0 | - | - | - |
| stressed_no_short_premium | passed | 0 | 0 | - | - | - |
| stressed_no_short_premium | absent | 407 | 41 | +0.081 | 65 | +1.75 |
| broad_market_opposes | fired | 0 | 0 | - | - | - |
| broad_market_opposes | passed | 0 | 0 | - | - | - |
| broad_market_opposes | absent | 407 | 41 | +0.081 | 65 | +1.75 |
| breadth_opposes | fired | 96 | 13 | -0.089 | 49 | -1.07 |
| breadth_opposes | passed | 291 | 32 | +0.155 | 71 | +2.13 |
| breadth_opposes | absent | 20 | 14 | -0.178 | 50 | -0.94 |
| sector_opposes | fired | 124 | 29 | +0.135 | 67 | +0.43 |
| sector_opposes | passed | 181 | 37 | +0.044 | 64 | +1.44 |
| sector_opposes | absent | 102 | 35 | +0.081 | 64 | +0.82 |
| board_trend_opposes | fired | 0 | 0 | - | - | - |
| board_trend_opposes | passed | 0 | 0 | - | - | - |
| board_trend_opposes | absent | 407 | 41 | +0.081 | 65 | +1.75 |
| short_premium_below_flip | fired | 0 | 0 | - | - | - |
| short_premium_below_flip | passed | 0 | 0 | - | - | - |
| short_premium_below_flip | absent | 407 | 41 | +0.081 | 65 | +1.75 |
| flow_opposes | fired | 0 | 0 | - | - | - |
| flow_opposes | passed | 79 | 22 | -0.032 | 62 | +0.17 |
| flow_opposes | absent | 328 | 41 | +0.108 | 66 | +1.81 |

| shipped rules | n | days | mean R | win % | t (day) |
|---|---:|---:|---:|---:|---:|
| vetoed | 225 | 25 | -0.034 | 57 | -0.99 |
| kept | 182 | 28 | +0.224 | 75 | +1.39 |
| all | 407 | 41 | +0.081 | 65 | +1.75 |

| bearish ideas only | n | days | mean R | win % | t (day) |
|---|---:|---:|---:|---:|---:|
| vetoed | 219 | 22 | -0.018 | 58 | +0.06 |
| kept | 152 | 19 | +0.314 | 81 | +4.94 |
