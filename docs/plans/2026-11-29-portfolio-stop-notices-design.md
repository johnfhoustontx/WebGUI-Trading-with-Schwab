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
- **Where a stop comes from.** A Schwab position carries none, and the app
  reads no working orders. The one place the operator has stated a stop for a
  real trade is `config/tos_order.toml`: the percentages the ThinkorSwim paste
  order and the live ticket use. The monitor computes the stop from the
  position's own opening price and those percentages, so there is one set of
  stop percentages in the app.

## Decisions

- **Fixed or trailing follows ThinkorSwim** (`stop = "thinkorswim"`), because a
  fixed notice on a trade whose real stop trails fires late on a trade that
  first went the right way. The trailing level is an ESTIMATE: the monitor
  knows the marks since it first watched the trade, not since the fill, and
  not while the stream was down. The notice says "estimated".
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

- Reading the working stop orders at Schwab (the true stop, including a
  trailing one's current level). It needs the account's orders read on a
  schedule and the JSON of a ThinkorSwim-placed stop on a spread, which has
  not been captured.
- A Stop column on the Holdings cards.
- Notices for shares.
