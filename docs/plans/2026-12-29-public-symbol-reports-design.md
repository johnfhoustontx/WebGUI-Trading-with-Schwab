# The website's Symbol page gets the app's buttons and links

Date: 2026-12-29. Status: built, not promoted.

## Why

The owner asked for `app.neuralstrike.co/symbol` and the website's `/ticker` to
be the same, buttons included. The board itself already was. The website lacked
the five links beside **Back to tiles**, **Deep Dive**, **AI Query** and the
**Any ticker** box.

## The links

The app hands a symbol to the next page through a stash in
`pages/options/handoff.py`. That stash is one value for the whole process: one
reader in the app, every visitor on the website. So on the website the symbol
rides in the address (`?symbol=TSLA`), read back by `pages/address.py` through
the shared ticker allow-list. Dealer Positioning already used per-tab storage
and is unchanged. The Strategy Finder opens with the symbol typed in and shows
its last public result; it never scans by itself.

`pages/address.py` is apart from `handoff.py` because the public Finder may not
import the owner's hand-offs (`test_finder_live.py`).

## The reports

A report spends about four Schwab calls, and Redis is read-only to the website,
so they follow the pattern of the other public tools:

| Part | Where |
|---|---|
| Request, validator, keys, limits | `shared/public_reports.py`, `config/reports_public.toml` |
| The one write | `bus_client.request_public_report(symbol)` on `cmd:reports_public` |
| The worker, on a consumer loop of its own | `services/trade_svc/reports_public.py` |
| The pages that serve the answers | `webgui/report_pages.py`: `/ticker/deepdive`, `/ticker/deepdive-query` |

Decisions:

- **One run builds both reports.** They are two renderings of one analysis, so
  the second button on a symbol is answered at once.
- **Results are per symbol**, never the owner's `trade:deepdive`, which holds
  whatever the owner last asked for.
- **Limits:** 150 runs a day over all visitors, 20 clicks an hour each, a
  symbol's reports reused for 15 minutes, a symbol with no data not retried for
  15. Every refusal is decided before a Schwab call.
- **A visitor writes nothing to `iv_history.db`.** The engine records a symbol
  as it ranks it; here it gets an in-memory copy of that symbol's rows.
- **The one quotes switch is followed.** With `show_leg_quotes` off, the
  at-the-money straddle price and the implied move read n/a.
- **A link is left beside the buttons**, in the app too. A report can take over
  a minute, and a browser blocks a tab opened that long after the click. Each
  report has its own link, and it names its symbol, because the ticker box may
  have moved on.

## Also asked for the same day

- The closing "Data: Schwab market data API…" line is gone from the AI Query
  text (`deepdive/chat_query_template.md`, used by both origins).
- The page tour explains the controls in a recording of their own: one line
  for the tiles page (`ticker-lookup`) and one for a board (`ticker-controls`).
  The player skips the one that is not on screen.

## Before it can work on prod

The `live` Redis user needs a sixth write selector: runbook step 4h.
