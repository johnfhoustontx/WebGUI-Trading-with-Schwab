# Portfolio stop notices: design

**Date:** 2026-11-29. **Code:** `services/portfolio_svc/stop_alerts.py`.

## The request

"In the trading portfolio I need you to continuously monitor the contract
prices for open trades and give me a notification if the Stop is about or has
been breached."

## What the code settled

- **Which book.** The real Schwab positions on Portfolio → Holdings. The two
  paper books already act on their own stops (`ledger_exits`, `ledger_live`,
  `idea_ledger.mark_cycle`). "The trading portfolio" is read as the accounts
  that are not an IRA: `[stop_alerts] skip` ships `["IRA"]`, the same word
  `[holdings] last` ships.
- **What streams the prices.** `portfolio_svc` already holds every account's
  positions in memory and re-values each option leg at Schwab's mark from the
  proxy's `/stream/options` (`scheduler._stream_worker`,
  `live.apply_option_tick`). The monitor reads that model. It adds no stream,
  no poll and no proxy request.
- **Where a stop comes from.** A Schwab position carries none. Two sources
  exist: the working stop orders at Schwab, readable through the proxy's
  `GET /orders/{hash}` (built for the live-order reconcile), and the
  percentages in `config/tos_order.toml` that the ThinkorSwim paste order and
  the live ticket use. **The operator chose the working orders** (2026-11-29);
  the computed stop stays as a setting, and the operator also chose it as the
  fallback for a trade with no working stop order (`fallback = "thinkorswim"`).

## Decisions

- **An order belongs to a trade by its contracts.** Schwab says nothing about
  which position an order closes, so a live stop order whose legs' symbols are
  exactly the trade's legs is that trade's stop. Quantity is not compared: a
  stop on part of the position still marks the level.
- **Unknown is not "no stop".** A trade with no working stop is on the fallback
  (or unjudged with `"none"`); an account whose orders could not be read for five
  intervals is unjudged whatever the fallback says.
- **A trailing order with no stated price** is followed from its own offset
  and the best mark seen, and the notice says "level estimated": the monitor
  knows the marks since it first watched the trade, not since the order was
  placed, and not while the stream was down.
- **One request per watched account per minute**, in the session only. The
  hash is looked up per read and never stored or logged.
- **A trade is a Holdings option row**, so the notice and the page agree on
  the mark. An iron condor is two trades, each against its own side's credit,
  because `grouping` pairs one right at a time.
- **No reading is absent.** A leg with no finite market value, or a net at
  zero or below, resets the timers.
- **Once per trade per session**, after `confirm_sec`, kept on disk. A daily
  reset rather than a re-arm band: a mark sitting on the line cannot flap a
  second notice out, and a trade still through its stop the next morning says
  so once.
- **A push category of its own** (`portfolio_stop`), so it can be routed to a
  channel that is not the signal feed and switched off on Settings → General.

## Not built

- ⚠ Not yet confirmed on prod: the JSON of a ThinkorSwim-placed stop on a
  spread. The API refuses to accept one, so none has been captured; the reader
  takes any live order that states a `stopPrice`. If the first session shows a
  spread's stop is not found, capture one order's JSON and widen
  `working_stops`.
- A notice that a trade has NO stop order, and one when the stop order fills.
- A Stop column on the Holdings cards.
- Notices for shares.

## Trade progress (step 1 of four, 2026-11-29)

The operator then asked for feedback on how each trade is progressing. The
plan, smallest first:

1. **Built:** a "Trade progress" table on each Holdings account card
   (`services/portfolio_svc/progress.py`): a verdict from a fixed set and a
   sentence, from the mark's place between the opening price, the target
   (`tos_order.toml target_pct`) and the stop the stop notice uses. It reads
   only what the service already holds.
2. **Built:** a push when a trade's verdict changes (`progress.Notifier`):
   after it has held a minute, once per verdict per trade per session, never
   on first sight. Its own category, so it can be routed and switched apart
   from the stop notice. Rules only: no Claude call.
3. **Built:** a scheduled summary of every open trade with its verdict and
   open result (`digest.Digest`), twice a session.
4. **Built:** event and assignment checks (`events.py`): earnings, ex-dividend,
   a short leg in the money, a pin. The stock's price comes off the quote stream
   and the dates from the two local calendars.

Decisions made for step 1:

- **The real trades' own percentages, not the paper books' exit rules.** The
  first sketch reused `trade_mgmt.structure_rules`; the target and stop a real
  trade actually carries are the ThinkorSwim order's, and the stop notice
  already reads them, so the table uses the same ones.
- **A table of its own, not a column.** The Options table's widths are pinned
  to the Shares table's so the two line up; a sentence does not fit a column.
- **Describes, never advises.** No "close it" or "take profit": the app gives
  no advice on a real position.
- Step 2 leaves *Past its stop* to the stop notice, and *On track* / *Little
  change* unsent, so the two feeds do not say one thing twice and a quiet
  trade stays quiet. All three are a config list away.
- Step 3 was started before the operator answered the open questions, so it
  takes the smallest answer to each, all changeable: rules only (no Claude
  call), options only, twice a session. The times count from the open and from
  the day's own close rather than being clock times, so a half day needs no
  case of its own.
- The summary never skips a trade whose stop is unknown: it is a snapshot, so
  it falls back to the computed stop and its sentence says so. The change push
  does skip it, because there a changed source would read as a changed trade.
- Step 4 found the earnings calendar a month stale (only a Trade analysis
  pulled it), which would have made every "no earnings" line false, so the pull
  became a daily job of `trade_svc`. A calendar past its age limit answers
  "not known", and so does a symbol with no date listed: the vendor lists a
  report only once it has a date for it.
- `shared/earnings.lookup(recorded_since=)` leaves out a date the recent pulls no
  longer list: the store never deletes, so a moved report keeps its old date.
- Not built: a written comment from Claude, shares, and a long option's
  automatic exercise at expiration.
