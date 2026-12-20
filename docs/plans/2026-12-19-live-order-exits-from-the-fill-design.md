# Live order: open alone, exits from the fill (2026-12-19)

## The ask (the operator, verbatim in substance)

Option trades only. When the Send Live Order ticket sends a trade, open it
without a stop or a limit. As soon as it fills, refresh the Portfolio page, pop
up a window with a button that gives the ThinkorSwim orders for the stop and the
limit, to enter by hand. On the Portfolio page, the button shows while the trade
lacks a stop or a limit at Schwab, and is hidden once it has both. The stop and
limit follow the existing rules, calculated from the filled price.

## What was there

The ticket sent a TRIGGER order: the opening order plus its take-profit (and, for
a single option, a fixed stop), all priced off the LIMIT. Schwab's API refuses a
stop on a spread, so a spread's stop was always set by hand. The ticket's status
poll ran only while the ticket was open.

## Decisions

1. **`attach_exits = false`** in `config/live_orders.toml` (new, the default).
   `live_order.exit_variant(..., attach=False)` gives `"open"`, the opening order
   alone. `true` brings back the old order, for the operator who wants it.
2. **A server-side fill watch**, not the page's poll: the operator may close the
   ticket the moment it is sent. A daemon thread in `options_svc`
   (`live_order_handlers.start_fill_watch`) reads today's sent, unfinished
   tickets every `[fills] poll_sec` (5 s; one GET per open ticket, so nothing
   between fills). It runs only while live orders are not `off`.
3. **The fill price** is the executed legs' net per unit
   (`orderActivityCollection` → `executionLegs`, signed by each leg's
   instruction), the price the rules mean. With no executions in Schwab's answer
   the limit stands in, and the window says so (`fill_source = "limit"`).
4. **On a fill**: record it on the ticket, publish `cache:live_order:fills`
   (alias, symbol, legs, contracts, fill price; no account), and enqueue
   `refresh` on `cmd:portfolio` (the service's own existing command) so the
   Portfolio page rebuilds at once.
5. **The pop-up** is an app-wide banner (like the New trade idea banner), mounted
   by `main._layout` on every private page, because the operator may be anywhere
   when it fills. It opens the Exit orders window by itself, once per fill per
   process, and stays as a banner until dismissed or `banner_max_age_min` (480).
6. **The exit text** (`pages/options/tos_exits.py`) is two lines, each behind a
   Copy button: the take-profit as `@x.xx LMT GTC [TO CLOSE/...]` and the stop as
   the copy button's own stop type: `STP x.xx MARK GTC` (fixed, the default
   since the same day: a trailing stop pasted after the mark had moved against
   the trade sat off that mark, not the fill) or `TRSTP MARK∓pct% MARK GTC`
   (trailing). Prices from
   `live_order.exit_prices(fill, ...)`, the ticket's own arithmetic and price
   steps, with the `tos_order` percentages.
7. **The Portfolio button** needs to know what exits are working. The stop
   monitor already reads each watched account's orders (`stop_alerts.OrderBook`);
   it now also keeps the working closing limits (`working_limits`).
   `Monitor.exits_of` says `{stop, limit}` for a trade, or `None` when it cannot
   be told; `progress.exits_cells` puts `exits_spec` on a row missing either. No
   button where the orders are not read (the IRA in `[stop_alerts] skip`, or
   `stop` not `schwab`): a button that could not tell would always show.
8. The row's price is Schwab's average cost (fees in); when the app watched the
   same trade (root and legs) fill, the dialog prices off that fill instead.

## Risks, said to the operator

- **Unlinked exits.** Two separate orders; if the take-profit fills, a stop left
  working could open a new position. The window says to make them OCO in
  ThinkorSwim or cancel the other.
- **Unverified paste shape.** The lines are the verified bracket's closing lines
  without the trigger; `STP 1.20 MARK` (fixed, at a price) has not been pasted.
- **A trade with no protection** between the fill and the operator's paste. That
  is the ask; the window opening by itself is the mitigation.
