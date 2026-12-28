# Trade Analyzer removal, and what Symbol took from it

Date: 2026-12-28. Status: built.

## Why

The owner asked for an assessment of `/trade`, then for the useful parts to move
to `/symbol` and the rest to be dropped.

What the pages themselves showed on prod that day:

| Reading | Value |
|---|---|
| Out-of-sample rank correlation at the fit | +0.07 |
| Live rank correlation, pooled over 32 readings | -0.23 |
| The same, market up / market down | +0.31 / -0.61 |
| The same with the market's move taken out | about -0.03 |
| Model paper book, long side | 5 closed, 0 won, mean -22% |
| Model paper book, short side | 4 closed, 0 won, mean -22% |
| A typical verdict (TSLA) | "Buy", very low confidence, 50.75% chance of beating SPY |
| Share of the score from volatility factors | about 73% |

The model ranked stocks by how much they move, so it was right when the market
rose and wrong when it fell. That matches the earlier finding that the swing
model is a market bet. The pages were honest about this, which is why the
evidence was easy to read, but a Buy / Sell headline that is a coin toss is not
worth a rail group, a public page, a daily rebuild and two timers.

## What moved to Symbol

| From the Trade Analyzer | On Symbol |
|---|---|
| Deep Dive, AI Query (command bar) | Two buttons on every board, and an **Any ticker** box over the tiles with the same two buttons |
| Typing any ticker | The Any ticker box: the reports work for a symbol with no tile. Tiles and boards still cover only held symbols |
| Trade Plan's "Find strikes" | A **Strategy Finder** link in the board's links row, carrying the symbol |
| The earnings history the analyze pulled | "EPS vs estimate" now reads "beat 3 of 4"; the daily refresh pulls the history itself |

Left behind on purpose: both verdicts, the factor breakdown, the Evidence
screen, the Rank Board, the model paper book and the Trade Plan. Each was a
view of the model.

## Decisions

- **`pages/symbol.py` still sends no command.** The buttons live in
  `pages/symbol_reports.py`, which builds nothing unless `shell.may_enqueue()`.
  The source-level test on `symbol.py` stays as it was, and the website's copy
  of the page cannot grow a command by accident.
- **Reports open in a new tab, as before.** The page notes the view's version
  on click and opens the report route when it moves. The routes moved to
  `/symbol/deepdive` and `/symbol/deepdive-query`.
- **The earnings history needed a new owner.** It was refreshed only inside
  the analyze. `symbol_profile.refresh_eps` now pulls it before the daily
  refresh: at most `[earnings] refresh_per_day` (4) symbols a day, `pause_sec`
  (15) apart, inside the store's own 20-calls-a-day budget and the vendor's
  five a minute. About 150 stocks at 4 a day is five to six weeks for a first
  pass, then each is refreshed when 30 days old.
- **The record is kept, the machinery is not.** `rec_journal.db` and
  `model_book.db` stay on disk and in the backup. The scorer, the board, the
  book, the journal, the labeler and the monitor are deleted.
- **The fit stays as a research tool.** `trade-analyzer/` is also the pattern
  research's home, and the fit is self-contained. Its monthly timer is
  removed: a model nothing reads should not be refitted on a schedule.
- **Retired units are listed.** `label-journal` and `swing-refit` are in
  `generate_units.RETIRED_UNITS`, so the next `--install` stops them and
  deletes their files.
- **An old command is ignored.** `handle_command` has no branch for `analyze`,
  `rank_board` or `model_book`, so one replayed from the stream does nothing.

## Not done

- No redirect from `/trade` or `/rank-board`. Both are a 404.
- `docs/app-screenshots.html` still holds a picture of the old page.
- `services/trade_svc/fundamentals_history.py` and its store are untouched.
  Nothing writes the store now.

## After the promote

1. `tools/promote.sh` runs `generate_units --install` itself, which stops and
   deletes the two retired timers. Check `systemctl --user list-timers` shows
   neither.
2. Open a board on `/symbol`, run Deep Dive and AI Query once, and once from
   the Any ticker box for a symbol with no tile.
3. The next morning, check the trade service's log for the earnings pull and a
   board for "beat N of M".
