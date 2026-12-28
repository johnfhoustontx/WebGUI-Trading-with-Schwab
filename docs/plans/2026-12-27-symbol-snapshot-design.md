# Symbol Snapshot: design

Date: 2026-12-27. Status: awaiting the owner's approval. Nothing is built.

## Intent

Replace the Symbol Dossier (`/symbol`, public `/ticker`) with a one-screen
snapshot of a stock: who the company is, what it earns, and what the options
market says about it right now, with a bull case, a bear case and a verdict.
The owner supplied the look as a finished HTML page
(`Tesla stock analysis.html`, a 16:9 board in Barlow type); that file is the
design, and the page must match it.

Why: the current page lists live options facts but says nothing about the
company. The owner wants one page per held symbol that reads like an
infographic and stays current.

## What the owner decided

1. The page opens on **tiles**, one per symbol in scope. Clicking a tile opens
   that symbol's board.
2. Scope is **the symbols the app already holds**. No lookup of other tickers.
3. Live figures update **on a cadence like the Macro Board's**.
4. Mostly static figures live **in a database** and are read without a Schwab call.
5. The bull and bear case come from **one Claude call a day**, after hours,
   using the stored figures, the options read, and that symbol's news and X posts.
6. The **verdict is a check mark** on the winning card.
7. The top bar's second line is the **sector and industry**.
8. **No slider.** The price stage shows the levels as they stand, with the time
   of the reading.
9. **No portfolio positions**, on either origin.
10. **No analyst consensus** for now.
11. Built as **one template with live figures** (approach 3 below).

## Goals

- The board matches the supplied file: same grid, type, cards and graphics.
- Opening a board makes no Schwab call and no Claude call.
- One build serves the app and the public site.
- Every figure that is missing or stale says so. It never shows as zero.

## Non-goals

- Analyst ratings and price targets, revenue by segment, company milestones.
- tastytrade market metrics. The IV rank row uses the app's own IV history
  (`shared/iv_history.py`). tastytrade can be added later, once its terms for
  public display are read.
- A social image card of the board.
- Any ticker the app does not hold.

## Anti-goals

- A number in the bull or bear case that code did not supply.
- Text shaped by the owner's private X accounts appearing on the public site.
- A new Schwab request on a seconds-long clock for each symbol.
- A verdict that names a winner when the case is close.

## Approaches considered

| Approach | Outcome |
|---|---|
| 1. Rebuild the board from the app's page components | Rejected. Follows every convention, but the glass-pane stage and the fixed canvas cannot be matched inside the page kit and the `ui.html` sanitizer. |
| 2. A service writes a full HTML file per symbol each cycle | Rejected. Faithful, but every update reloads the frame. |
| 3. **One template, live figures** | **Chosen by the owner.** The app serves the design as a document filled from stored data; a script in the document asks for new figures and redraws only what changed. |

## Design

### Pages and routes

| Route (app / public) | What it is |
|---|---|
| `/symbol` / `/ticker` | The tile grid. An ordinary NiceGUI page built from the page kit. |
| `/symbol?symbol=TSLA` / `/ticker?symbol=TSLA` | The same page holding a frame with the board, a Back to tiles control, and (app only) a thin row of links to Dealer Positioning, Scanner, Flow Alerts and Market News for that symbol. |
| a board document route | The raw HTML document, served as the report routes are (`HTMLResponse`). Out of scope of the Tailwind rule, like the other raw documents. |
| a board data route | JSON: the board's figures and a version. The document's script polls it. |

The public routes for the document and the data need names that differ from
the private ones (the auth sweep rule in `live_screens.py`). The symbol
parameter goes through `shared.symbols.clean_symbol` and must be in the held
set; anything else gets the Not covered state. Neither origin enqueues a
command for this page: the on-demand `dossier` fetch leaves the page.

### The tile grid

One tile per held symbol: logo, ticker, name, price, day change, and the
verdict (a check with the word Bull or Bear; nothing for Mixed or no case).
Tiles sort by the configured order of the held list. Held means the collected
set of `config/symbols.toml` plus the watchlist, less a configured exclude list
(shipped: `$VIX`, which has no board worth drawing).

### The board

The supplied file's layout, with these changes:

- Second line of the top bar: `Sector / Industry`. The Sector row leaves the
  stage's top-right list.
- The slider row is removed. In its place: `As of 10:42:05 CT`.
- Bull or bear card: a check mark beside the winning title, the one-line
  reason under it, and the other card slightly dimmed. Mixed: no check, both
  cards at full strength, the reason shown under neither title but in a small
  line between them. Each card carries the date of the case.
- A small line under the cases: the read is a model's, not advice.

Graphics:

| Graphic | How it is made |
|---|---|
| Bull and bear statues | The two images from the supplied file, saved once as static files and used for every symbol. |
| Price stage | Drawn in the document as SVG from the levels, using the projection matrix the supplied file already carries. |
| Revenue bars, volatility gauge, flow spheres | Drawn in the document as SVG from the figures. |

The drawn graphics match the shapes, colours and glass panes. They do not
reproduce a rendered image's reflections and floor shadows.

Type is Barlow and Barlow Semi Condensed, self-hosted from the app. Green and
red come from the theme's `[semantic]` pair, written into the document when it
is built.

Card titles ("Price holds above the gamma flip", "Volatility runs high",
"Calls lead the flow", "Revenue reaches $103.57B") are written by fixed rules
from the numbers. No Claude call.

Funds and indexes (SPY, QQQ, SPX, the sector funds) have no revenue or
earnings. Their bottom-left card shows price performance over set periods, and
their case is built from the options read and headlines alone.

### Live figures

The data route builds the live part from views the app already publishes,
through the existing pure builders in `webgui/pages/symbol.py` and
`symbol_facts.py` (`structure_band`, `volatility_band`, `context_band`,
`signal_band`, `flow_band`). Those stay; the old page's rendering goes.

How fresh each part is, stated on the page where it matters:

| Part | Moves |
|---|---|
| Price and day change | On the Macro Board's cadence (3 s in the session, 15 s outside it) |
| Walls, flip, net gamma, volatility | Each collected minute |
| Signals | Each scan |
| Flow alerts | As they fire |

The price is the one new live input. The rule: it must ride a request the
stack already makes (the Macro Board's batched quote poll, or the streamed
quotes), never a new request per symbol. The script polls the data route on a
configured interval; the route probes `:ver` counters and answers "unchanged"
without reading payloads when nothing moved.

On the public site, signals and flow alerts pass the existing public filters
(`flow._shown`, `public_scan.show_leg_quotes`).

### Stored figures

A new SQLite store owned by `trade_svc`, kept in the nightly backup:

| Table | Holds | Source | Refreshed |
|---|---|---|---|
| profile | name, exchange, sector, industry, market cap, P/E, EPS, beta, 52-week high and low, shares, margins, short interest | Schwab fundamentals, the existing short-interest source, the listed-stocks file | Daily, before the open |
| financials | revenue, net income, free cash flow, cash, debt, by year and trailing twelve months; last EPS against its estimate | SEC EDGAR company facts (extends `edgar_fundamentals.py`) | Weekly, and the day after a report |
| performance | price change over set periods, for funds and indexes | Daily price history | Daily |
| cases | date, three bull lines, three bear lines, verdict, reason, the facts given | The nightly Claude call | Trading days |

`trade_svc` publishes each symbol's stored figures to a cache view after a
refresh and again at start, because a restore does not bring Redis back.
`trade_svc` already holds `fundamentals_history.py`; the builder decides
whether to extend it or add a store beside it.

### The nightly case

Runs on `trade_svc`'s scheduler at a configured time after the close, trading
days only, on its own thread. It goes through `services/_claude_cli`, the same
runner the scheduled briefings use, so it bills the subscription and is not a
metered API call. Model tier: Sonnet. One call per symbol.

Code writes the inputs: a list of fact sentences with their numbers (stored
figures and the closing options read), the symbol's headlines from the news
feed's public view, and posts naming the symbol from the X accounts marked
public. Claude returns three bull lines, three bear lines, a verdict of bull,
bear or mixed, and a one-line reason.

Code then checks the answer: every number in a line must be one of the numbers
supplied, each line must fit its card, and the verdict must be one of the
three words. A failed answer is not stored; the board keeps the last good case
with its date. A symbol with no case yet shows the cards without lines.

### States

- Not covered: a symbol outside the held set.
- No reading: a figure the stores do not hold. Shown as a dash with the words.
- Stale: a live part older than its limit shows its own time in grey.
- Feed cold: the options service is not publishing; the stage says so.

### Configuration

A new `config/symbol_snapshot.toml`, with every key in
`webgui/config_schema.py`: the exclude list, tile order, poll interval, stale
limits, refresh times, the case's run time, model tier, headline and post
windows, line length limits, and the performance periods.

## Build order

1. The store, its daily refresh and its cache view.
2. The tile grid and the board with stored and live figures, no case.
3. The nightly case and the verdict.
4. The public origin.

Each slice ships on its own. The old page stays until slice 2 lands.

## Also changes

`webgui/page_help.py`, the User Guide and Reference Guide entries for the
Symbol page, `docs/webgui-routes.md`, the CHANGELOG, `test_shell.py`, the
public screen's note in `live_screens.py`, and CLAUDE.md only for the new
store's "kept in the backup" line.

## Left to the builder

- Which existing request carries the held symbols' prices.
- Where company logos come from for Tier 1 (the pictures service finds them;
  Tier 1 cannot import it). Fallback: the ticker's letters.
- Whether the `dossier` command has another caller; if none, it is removed.
- Whether the app's IV history is deep enough for a 1-year rank on every held
  symbol; where it is not, the row reads No reading.
- The exact SVG for the stage, checked against the supplied file side by side.

## Not verified

No Schwab, EDGAR or Claude call was made for this design. The EDGAR tags for
revenue, net income, cash and debt differ between companies and need a check
across the held stocks before slice 1 is called done.
