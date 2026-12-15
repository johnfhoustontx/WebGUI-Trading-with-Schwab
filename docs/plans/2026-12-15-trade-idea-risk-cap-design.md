# Trade idea risk cap: swap within the scan — design

**Date:** 2026-12-15 · **Status:** approved by the operator the same day.

## Why

The hourly trade idea (and the shadow ideas) pick from the Market Scanner's last
scan with no cost limit. Long calls and puts often cost $15-$33 a share
($1,500-$3,300 a contract), and the picked idea is booked into the Paper Ledger
with no cap. The operator will not risk more than $1,500 on one trade
(`config/paper.toml max_risk_per_trade = 1500`), so an idea over that is not one
they would take.

## What it does

After the normal pick (`trade_idea.pick`), when the picked idea's **maximum loss
per contract** (commission included — the card's figure) is above the cap:

1. **Swap on the same stock.** Among the scan's other postable ideas, those on the
   same symbol with the same bias (bullish / bearish / neutral) and a maximum loss
   at or under the cap are ranked by the ordinary `pick` rules; the best goes out.
2. **Otherwise the next-best idea under the cap**, on any stock, by the same rules.
3. **Otherwise nothing posts**, reason `nothing under the $1,500 risk cap`.

Every swapped-in trade has passed every existing gate (grade, score, earnings,
days to expiration, not posted today): it is a graded scanner row, never a
trade built at post time.

## Decisions

- **Cost = maximum loss**, for every structure. A long option or debit spread's
  maximum loss is what it costs; a credit spread's is width minus credit.
- **One line, $1,500**, not "over $20 triggers, under $15 target": a gap between
  the two would still post a $1,800 idea.
- **Setting:** `config/notify.toml [trade_idea] max_risk = 1500.0`, read at run
  time through `shared/notify/switches.py` (no restart); Settings → Configuration.
  `0` turns the cap off. A bad value reads as the default.
- **Shadow ideas get the same cap**: their pool drops ideas over it, and
  `hourly_next_key` predicts the hourly's capped pick, so the shadow record stays
  comparable with the posted ideas.
- **Recorded, not shown:** `cache:options:trade_idea` carries `swapped_from`
  (the over-cap trade's id, symbol, label and maximum loss) and the log names it.
  The card and caption show only the trade that posts.
- **Not changed:** the scanner, the Scanner page, the paper Account.

## Approaches considered

1. **Swap within the scan** — chosen. Graded trades only, no Schwab call.
2. Search the live chain at post time for cheaper strikes — rejected: the
   replacement is ungraded yet would post under the original's grade, and every
   hour adds proxy calls.
3. Cap cost in the scanner itself — rejected for now: it changes the Scanner page
   and the paper Account, which were not asked about.
