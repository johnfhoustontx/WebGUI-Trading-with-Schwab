# Publish Symbol, Opening Scalp and the Rank Board — read-only (design)

Date: 2026-12-04. Phase 3 of [one site](2026-12-04-one-site-design.md), Section 4.

## Intent

The operator asked for Symbol, Opening Scalp and Trade Analyzer on the website
(`live.neuralstrike.co`), in keeping with "one version of code and view": the
public copy is the app's own page, read-only, with the controls that belong to
the operator left out.

## Approaches

1. **Read-only now (chosen).** Publish the app's modules as they are, gated on
   the process: nothing looked up, nothing sent. Symbol covers only the tickers
   the app already scans or collects; Trade Analyzer publishes the Rank Board
   only. No new visitor write path, so no new stream, ACL selector or cap.
2. **Capped public lookups.** A `cmd:symbol_public` / `cmd:trade_public` stream
   like the Finder's, so a visitor could look up any ticker or run an analysis.
   Costs Schwab calls (and Claude, for Trade Analyzer) per stranger, a rate cap
   and a worker each. Left for a later design.

## What is published

| Screen | Website route | App route | Left out on the website |
|---|---|---|---|
| Symbol | `/ticker?symbol=` | `/symbol?symbol=` | the look-up and Refresh, Find trades, the Expected Move link, *Your position*, every dossier read, the paper books, the private news keys |
| Opening Scalp | `/opening-scalp` | `/options/scalp` | Refresh; the Context fold's headlines and flow rows |
| Rank Board | `/rank-board` | `/trade/board` | Rebuild; the command bar (Symbol box, Deep Dive, AI Query) |

## Rulings

- **Routes differ from the private ones.** A public route equal to a private one
  shadows it in the auth sweep (`test_auth_covers_every_route.py` pins the three
  that already do); `/ticker`, `/opening-scalp` and `/rank-board` add none.
- **No grid tile** (`tile=False`): none is a picture worth a thumbnail on the
  Live Desk; the rail reaches each.
- **Symbol takes one query parameter.** `Screen.symbol_param` registers a page
  function with `symbol` alone, allow-listed by `clean_symbol`; every other
  public page still takes none.
- **No dossier read on the website.** A dossier exists only for a ticker the
  operator looked up, so reading one would publish what the operator is looking
  at. An uncovered ticker reads NOT COVERED; NO DATA while the feed is cold.
- **Find trades and Expected Move are not drawn.** Their hand-offs go through
  `pages/options/handoff.py`'s module-level stash, which every visitor of the
  process would share. Dealer Positioning stays: its hand-off is per tab.
- **The scalp's context lists are hidden.** Its headlines are the private news
  feed and its flow rows carry no HIRO flag for `flow._shown`; the report link
  stays.
- **The other Trade Analyzer screens stay unpublished.** Overview, Evidence and
  Trade Plan show the operator's last analysis. The model's paper book on the
  Rank Board is the model's, so it stays.
- **A group with one published page draws no tab strip** (`frame.build`).
- **`shell.navigate_to` keeps a query string**, so the Opportunity Board's
  symbol links reach `/ticker?symbol=…` on the website (the Rank Board's symbols
  are plain text in the app too). Market News and X Feed keep their dossier
  links off, as before.

## Verification

Unit tests on each gate (`test_live_commands.py`, `test_symbol_page.py`,
`test_scalp_page.py`, `test_live_screens.py`, `test_live_main.py`,
`test_live_navigation.py`, `test_frame.py`); the three pages rendered in
`tools/ui_harness.py --public --frame` on an empty fake bus (empty states only).
