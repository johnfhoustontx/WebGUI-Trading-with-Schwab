# Website vs App: the screens compared

> Written 2026-12-04 from the code on `main` (7e217e2), and corrected the same
> day for the one frame both origins now wear (`webgui/frame.py`) and for the
> read-only screens published after it (Symbol, Opening Scalp, Rank Board, then
> Income, Captured Signals, Paper Ledger and Shares), and on 2026-12-05 for Net
> Premium & Flow, which took Flow, Net Prem and Open Interest out of Dealer
> Positioning on both origins. A living
> reference: correct it in place when a screen changes, as `CLAUDE.md` asks.

**The App** is the private NiceGUI app behind the login (`app.neuralstrike.co`,
`webgui/main.py`). **The Website** is the public, unauthenticated screens
(`live.neuralstrike.co`, `webgui/live_main.py`), reached from the site's
**Go to App** button (`live.neuralstrike.co/desk`). The published set is
`webgui/live_screens.py`: **twenty-seven screens**, every one of which renders
the App's own page module. Twenty-two render that module as-is, and the page itself
hides what a visitor must not see. Five (Strategy Finder, Rescue, Calculator,
Simulator, Expected Move) are told `public=True` and hand off to a separate
public page before the App page builds anything, so those five are really two
different pages that share their builders.

**How this was checked.** By reading the code and the shipped `config/*.toml`.
Nothing was rendered in a browser. ⚠ The operator's `config/local/*.toml`
overrides on the server are not in git, so wherever this says "shown today"
for a `public` switch, it means "shown under the shipped config". A local
override to `false` hides that item on the Website.

Background: [the public live screens](public-live-screens.md) (why the Website
is read-only, the four layers, the write paths).

**One look (audit UI-03, 2026-12-06).** The static site (`neuralstrike.co`),
the Website and the App share one palette, one typeface and one wordmark: the
App's, as shipped in `config/theme.toml`. The site reads them from
`deploy/site/assets/tokens.css`, which `tools/build_site_tokens.py` generates
from the TRACKED `theme.toml` and never from the operator's `config/local/`
override, so a Settings → Appearance change restyles the App only. Fonts
(IBM Plex Sans and Mono, Montserrat for the wordmark) are self-hosted twice:
`webgui/static/fonts/` for the App and the Website, `deploy/site/assets/fonts/`
for the site. The raster icons and the link-preview image are drawn by
`tools/build_site_icons.py`. Design:
[one visual system](../plans/2026-12-06-one-visual-system-design.md).

---

## At a glance

| Screen | App | Website | How the Website builds it | The biggest difference |
|---|---|---|---|---|
| The Desk | `/desk` | `/desk` | same page | No spoken alerts; links go to Website screens |
| Macro Board | `/market` | `/macro` | same page, skin pinned | Always opens on Instrument; skin choice not saved |
| Symbol | `/symbol` | `/ticker` | same page | Covered symbols only; no look-up, Refresh, Find trades, Expected Move or Your position |
| Opportunity Board | `/options/matrix` | `/opportunity` | same page | Symbols open the Website's Symbol page |
| Flow Alerts | `/options/flow` | `/flow` | same page | Type-chip choices not saved; non-public alerts dropped |
| Dealer Positioning | `/options/gamma` | `/gamma` | same page, `public=True` | The same 4 subtabs; no Refresh / Explain / Analyze / Briefings / History; per-symbol public data |
| Net Premium & Flow | `/options/net-premium-flow` | `/net-premium-flow` | same page, `public=True, family="flow"` | 2 subtabs not 3 (no Open Interest); Net Prem selection pinned, not saved |
| Option Signals | `/options/scanner` | `/signals` | same page | No Run scan, Paper, Calculator, live order; single-option prices and Greeks withheld |
| Strategy Finder | `/options/swing` | `/finder` | separate public page | One fixed filter set; top 5 per type; 10 scans an hour |
| Rescue | `/options/rescue` | `/rescue` | separate public page | No At-Risk Board; ad-hoc form only, advice only |
| Calculator | `/options/calculator` | `/calculator` | separate public page | No priced chain grid; visitor types each leg price |
| Simulator | `/options/simulator` | `/simulator` | separate public page | Price & Time tab only; no Delta / Theta tiles |
| Expected Move | `/options/expected-move` | `/expected-move` | separate public page | Strike left blank; reads the Calculator's position only |
| Opening Scalp | `/options/scalp` | `/opening-scalp` | same page | No Refresh; context shows the report link only |
| Rank Board | `/trade/board` | `/rank-board` | same page | No Rebuild, Symbol box, Deep Dive or AI Query; the other three Trade Analyzer screens are not published |
| Income | `/options/income` | `/income` | same page | No open-in-account button |
| Captured Signals | `/options/captured` | `/captured-signals` | same page | No Refresh, Reprice now, Close signal or Expected Move; no stop / target toasts |
| Paper Ledger | `/options/paper` | `/paper-ledger` | same page | No Refresh, Delete, Delete all closed, Close trade, Analyze or Expected Move; a row click asks for no live analysis |
| Shares | `/options/shares` | `/shares` | same page | None: the page has no controls |
| Sentiment | `/sentiment` | `/sentiment` | same page | No Refresh |
| Bull / Bear Map | `/sentiment/bullbear` | `/bullbear` | same page | No Refresh |
| Sector & Industry | `/sentiment/sectors` | `/sectors` | same page | No Refresh |
| Sector Rotation | `/sentiment/rotation` | `/rotation` | same page | No Refresh |
| RRG | `/sentiment/rrg` | `/rrg` | same page | No Refresh |
| Momentum | `/sentiment/momentum` | `/momentum` | same page, level pinned | No Refresh; always opens on Industry |
| Headlines | `/news` | `/news` | separate public page | Public feeds only; no Refresh; tickers filter rather than link |
| X Feed | `/news/x` | `/x-feed` | separate public page | Public accounts only; no filters, Load older or account controls |

Eight retired Website addresses (`/gamma/spy`, `/gamma/qqq`, `/charm`, `/dex`,
`/vanna`, `/term`, `/premium-divergence/spy`, `/premium-divergence/qqq`)
redirect to `/gamma`, which opens on $SPX GEX.

---

## What differs on every screen

These come from the two shells (`main._layout` against `live_main._render`),
not from any one page. Since 2026-12-04 both build the ONE frame
(`webgui/frame.py`), so the first four rows below describe one frame in its two
modes.

| | App | Website |
|---|---|---|
| Top of the page | Logo (pins the menu; on a phone opens it), brand, breadcrumb, session countdown, market-status pill | The same header; the logo is a link to the site's Home, and on a phone a menu button opens the rail |
| Left menu | The full rail: Desk, Symbol, Markets, Strategy, Account, System Status, Settings, Stop All Services, Sign out | The same rail with only the published pages; no Account section, data-feed card or System rows (those routes do not exist in the Website process); the public site's menu at its foot |
| Group tab strips | Trend & Sentiment, Options, Strategy Tools, Market News, Trade Analyzer, More | The same strips, with only the published tabs; a group with one published page (Trade Analyzer: the Rank Board) has no strip |
| Page title in the body | Drawn | Not drawn (the header's breadcrumb carries it) |
| Hover help guides (`page_help.py`) | On the rail and the tab strip | The same, on the rows and tabs the Website shows |
| New-signal, flow and service-health toasts, chimes and desktop notifications | Every 2 seconds on every page | None |
| Menu badges and alert dots | Yes | None |
| Status card in the menu foot | Yes | None |
| "schwab-proxy is not reachable" banner | Yes, when the proxy is down | None |
| "New trade idea → Open order ticket" banner | Yes | None |
| Market-summary ticker at the bottom | Follows the owner's Settings (on/off, speed) | Always on, at the default 60 s speed |
| Saved preferences (`settings.json`) | Read and written | Not read; every page uses the defaults plus the Website's pins, and a change made by a visitor lasts only until reload |
| Commands | Every button that asks a service to do something works | Refused, except the five public request paths (Finder, Rescue, the three tools, the Gamma symbol pick) |
| Browser tab icon | A colour per page | One icon for every screen |
| Links to unpublished pages (Paper Account, Settings…) | Work | Not drawn, or drawn as plain text |

---

## Markets

### The Desk

App `/desk` · Website `/desk` · same page module (`pages/desk.py`).

- **Spoken alerts.** Website: silent. `voice_enabled` is pinned off for the
  whole Website, so the Desk never speaks a flow alert or a board arrival,
  never prepares voice clips, and never shows the "audio blocked, click to
  enable" notice. The owner's voice, volume and per-section switches are not
  read there. App: as the owner set them.
- **Session countdown.** In the frame's header on both, on every page (the
  Desk drew its own on the Website until the one frame, 2026-12-04).
- **Headlines panel.** Website: reads `cache:news:feed_public` (public feeds
  only) instead of `cache:news:feed`. In the shipped `config/news.toml` every
  feed is public, so the stories match today.
- **Market read button and dialog.** Website: removed unless the service marks
  the reading public; a non-public Flow row inside it reads "Not shown on this
  screen" and the tailwind / headwind tally is recounted without it. Shipped
  `config/market_read.toml` has `public = true`, so it shows today.
- **Flow alerts panel.** Website: drops alerts marked non-public (the two HIRO
  "Hedging" kinds) and shows the bought / sold bars only if that estimate is
  marked public. Both ship public in `config/flow_alerts.toml`, so they show
  today.
- **Click-throughs** go to the Website's own screens: board rows → `/opportunity`,
  flow rows → `/flow`, Bull / Bear chips → `/bullbear`, Regime and Sentiment
  tiles → `/sentiment`, More headlines → `/news`.
- **Dealer Positioning row.** App: opens Dealer Positioning on that symbol and
  asks for a fresh fetch. Website: opens `/gamma` on that symbol only if it is
  in the public dropdown, otherwise on $SPX; no fetch is asked for.
- **The same on both:** the Market report button, its dialog and "Open in a
  new tab", the four gauges, the Bull / Bear strip, the Opportunity panel and
  the Dealer panel.

### Macro Board

App `/market` (Macro Board) · Website `/macro` · same page (`pages/market.py`).

- **Starting skin.** Website: always Instrument (skin A, pinned 2026-12-04).
  App: whichever skin the owner last picked.
- **Instrument / Heat Lattice toggle.** Drawn on both. Website: switches that
  tab only and is forgotten on reload. App: saved.
- **New highs / new lows group.** Website: hidden, with its sector pop-ups and
  stock lists, if `config/new_highs.toml [public] show` is false. Ships true.
- **The same on both:** the tiles, the advancing / declining meter, the hover
  description and holdings cards, the TradingView chart pop-up and its Expand
  link, and the cache views read.

### Symbol

App `/symbol` · Website `/ticker` · same page module (`pages/symbol.py`). The
ticker rides in the address (`?symbol=MU`) on both.

- **Look-ups.** App: opening or refreshing a ticker the app does not already
  cover asks `options_svc` for a dossier (Schwab calls). Website: nothing is
  looked up. A ticker the app scans or collects shows what the app already
  publishes; any other reads **NOT COVERED** ("isn't one of the symbols this
  site follows"), and **NO DATA** while the options feed is cold.
- **What it reads.** Website: no dossier (each one is a ticker the owner looked
  up), no paper book and the news feed's public pair (`news:feed_public`,
  `news:sec_public`). App: all of them.
- **Controls.** Website: no Refresh, no Find trades and no Expected Move link
  (both hand-offs go through a stash every visitor would share), and no **Your
  position** band. The Dealer Positioning link stays (its hand-off is per
  browser tab).
- **The same on both:** the Ticker box, the Structure, Volatility, Context,
  Today's signals, Flow alerts and In the news bands, and their links to pages
  this origin serves.

### Opportunity Board

App `/options/matrix` · Website `/opportunity` · same page (`pages/options/matrix.py`).

- **Symbols.** Both: a dotted-underline link to that symbol's Symbol page,
  `/symbol?symbol=MU` in the App and `/ticker?symbol=MU` on the Website.
- **The same on both:** the data, every column, the Buy / Neutral / Sell
  counts, the ETH badge, sorting and the Updated stamp.

### Flow Alerts

App `/options/flow` · Website `/flow` · same page (`pages/options/flow.py`).

- **HIRO alerts.** Website: alerts marked non-public are dropped and left out
  of the "N alerts today" count, and a HIRO type chip (Hedging reversal, Big
  delta) is withheld only when the service actually held that type's alerts
  back today (`flow.held_kinds`). On a quiet day every chip is offered, as in
  the App, reading 0. Ships public, so they show today. App: always shown, all
  six type chips always offered.
- **Alert-type chips.** App: the owner's choice of hidden types is saved
  (`flow_hidden_kinds`) and survives a reload. Website: every visit starts with
  all types shown; clicking filters that tab only.
- **Bought / sold (estimate) column and the folded Previous session panel.**
  Website: filled only if the estimate is marked public; otherwise the cells
  are empty and the panel is not drawn. Ships public.
- **Clicking a symbol.** Both link to Dealer Positioning. Website: `/gamma`,
  on that symbol only if it is in the public dropdown (otherwise $SPX), and
  with no fetch asked for.
- **The same on both:** the Symbol filter, the columns, the ticking Age.

### Dealer Positioning (Gamma)

App `/options/gamma` · Website `/gamma` · same page (`pages/options/gamma.py`),
`render(public=True)` on the Website.

- **Subtabs.** GEX, Charm, DEX and Vanna on both. Flow, Net Prem and Open
  Interest moved to Net Premium & Flow (below) on 2026-12-05.
- **Address bar.** App: `?tab=` opens a subtab and the address follows your
  clicks. Website: takes no parameters.
- **Where the data comes from.** App: the one shared slot `cache:options:gamma`
  (whatever symbol the owner last looked at) and its history keys. Website: one
  key per symbol, `cache:options:gamma_pub:<SYMBOL>`, and its own history keys.
- **The symbol dropdown.** Both offer the same list (options_svc writes it to
  two keys). App: a symbol handed over from elsewhere that is not on the list
  is added to it. Website: refused, and the page opens on $SPX.
- **Picking a symbol.** App: asks for a fresh Schwab chain fetch for it.
  Website: asks options_svc to keep that symbol live (no Schwab call of its
  own), renews the ask every 5 minutes while the page is open, and holds at
  most **8** symbols live at once (`config/gamma_public.toml cap`).
- **Per-visitor limit.** Website only: **30** symbol changes an hour per
  address, then "Too many symbol changes from here this hour".
- **Website-only status line** for the symbol on screen: live and updating
  every minute, loading, every live slot in use, live updates only while the
  market is open, or the request could not be sent.
- **Controls missing on the Website:** Refresh, Explain, Analyze (a paid Claude
  call), the Briefings menu, the History row (date / slot / open), the
  120-second auto-refresh and its countdown, and the windows those open.
- **Updated stamp.** App: fixed when the page is built. Website: refreshed
  every 5 seconds from the symbol on screen.
- **Empty-state wording.** App: "Fetch a symbol… try Refresh during market
  hours". Website: the status line.
- **Chart settings.** Drawn and usable on both, but the Website starts from the
  defaults, not the owner's choices, and forgets a change on reload: level
  tracks off, spot as a line every 5 minutes, heatmap net / level / locked
  scale / strike frame / medium smoothing / contours off, gravity well off,
  ridge plot off.
- **The same on both:** the controls row (level movement, spot, bar, heatmap
  pickers, gravity well, ridge plot), the 0-DTE close projection panel, the
  collector status strip, the subtab help tooltips, the colours.

### Net Premium & Flow

App `/options/net-premium-flow` · Website `/net-premium-flow` · the same page
module as Dealer Positioning (`pages/options/gamma.py`), `render(family="flow")`,
with `public=True` on the Website. The Website's old `/net-premium` screen
answers 308 here.

- **Subtabs.** App: Net Prem, Flow, Open Interest. Website: Net Prem and Flow.
  Open Interest is left out because its wider chain costs Schwab calls (the
  owner's call, 2026-12-04). Both open on Net Prem.
- **Flow** follows the Dealer Positioning notes above: the symbol dropdown,
  the per-symbol public data, the 8-symbol live cap and the 30-changes-an-hour
  limit, and the controls missing on the Website.
- **Net Prem starting selection.** Website: pinned to the filter "all", SPY, QQQ
  and BIG10, in Skew %, for the whole process (`gamma_netprem_*`). App: the
  owner's saved filter, symbols and mode (defaults all, $SPX / SPY / QQQ,
  Skew %). It reads the published net-premium view, so it costs nothing.
- **Changing the selection.** The board's rows and filter, Plot this group,
  Clear, Reset and the Skew % / Dollars control work on both. Website: forgotten
  on reload, and Reset returns to its pins. App: saved.
- **Open SPX flow.** Website: a symbol pick like any other, so it counts against
  the visitor's hourly limit, and only a published symbol is taken.
- **Updated stamp.** Website: the age of the net-premium view itself. App: the
  age of the Gamma snapshot, even on this subtab (a documented quirk).
- **Website: no refresh countdown and no History row**; the App shows both on
  the Net Prem subtab although they do nothing useful there.

### Option Signals

App `/options/scanner` · Website `/signals` · same page
(`pages/options/scanner.py` with `detail.py`, `checks_feed.py`). The page
decides by which process it runs in, not by an argument, so it cannot be
published by mistake as the owner's page.

- **Missing on the Website:** Run scan; the Paper trade, Calculator and
  Expected Move buttons in the detail panel; Copy ThinkorSwim order and Send
  Live Order; the Paper-result toasts; the blue "new" badges.
- **The owner's risk limits are never shown.** Website: the ledger caps are
  never read, so the checklist has no Paper book line (absent, not greyed); no
  Max contracts row in Score factors; "Why no trade?" shows no dollar figure
  for the per-trade cap.
- **Theta and vega** are never printed on the Website, whatever the quotes
  switch says.
- **While the quotes switch is off** (`config/finder_public.toml [display]
  show_leg_quotes = false`, shipped off pending Schwab's redistribution terms):
  - no Greeks section in the detail panel;
  - the cost-to-trade line reads "Bid-ask not measured";
  - single-option rows show dashes for debit / credit, max loss, R:R and
    breakeven, and the panel says "The price of a single option is not shown
    on this page".
- **Knock-on effect (inferred from `checks.py`):** with the cost line not
  measured and no Paper book line, a row's chip can read Clear on the Website
  where the App flags a wide bid-ask or a book cap, so **Only clear** can keep
  different rows on the two.
- **How rows are built.** App: per tab, re-checked every 300 seconds. Website:
  one build shared by every visitor, rebuilt when the scan is republished or
  at about 150 seconds old.
- **The same on both:** the data (`scan_day`, `scan`), the 0-DTE / Swing /
  Directional tabs, family checkboxes, paging, the "Why no trade?" dialog, a
  credit spread's probability of profit, a multi-leg row's net debit or
  credit, and the "Signals like this" line.

---

## Strategy tools

These five hand off to a separate public page on the Website. Rules shared by
all five:

- **Per-visitor hourly limits**, counted by address in memory and forgotten on
  a restart (`webgui/visitor_limit.py`).
- **Opening a page costs nothing**; it shows the last cached result where
  there is one (SPY on the Finder).
- **Windows** (`config/sessions.toml`): 08:40–15:00 CT. The Finder refuses
  outside it. Rescue and the three tools run anyway (`after_hours = true`) and
  warn that bid, ask and mark may be stale.
- **Daily budgets:** the Finder has its own **200** scans a day; Rescue,
  Calculator, Simulator and Expected Move share **600** requests a day that
  cost Schwab calls (`config/rescue_public.toml [budget]`).
- **No owner state:** nothing reads or writes the App's shared position, saved
  page state or settings.
- **No Paper, no Apply, no ThinkorSwim copy, no Send Live Order.**
- **Theta, vega and gamma are never shown**; delta and per-contract quotes
  follow the quotes switch (off).

### Strategy Finder

App `/options/swing` · Website `/finder` (`pages/options/finder_live.py`).

- **Filters.** App: expiry presets and day range, risk style, and Advanced put
  / call delta bands and minimum credit. Website: a symbol box and Scan; one
  fixed set — 0–90 days, short legs at 10–20 delta, credit at least 10% of
  width (`config/finder_public.toml [scan]`).
- **Large chains.** App: asks which expirations to scan above 30. Website:
  never asks; scans every expiration up to 90 days.
- **Results.** App: 25 per strategy type. Website: the best 5 per type, the
  rest counted as "not shown".
- **Limits.** Website: 10 scans an hour per visitor, 200 a day in all; a
  result is reused for 15 minutes; the same symbol does not re-run within 60
  seconds; a symbol with no options is remembered 4 hours; a request queued
  over 180 seconds is dropped; results expire after 24 hours. App: none.
- **Website status messages:** waiting, scanning N s, scans left today, and
  the refusal reasons (closed, budget used, duplicate, invalid).
- **Morning warm-up.** Website: SPY and QQQ are scanned at 09:08 CT from the
  daily budget.
- **Missing on the Website:** the Checks column and Only clear; the Trade
  detail panel; the Calculator, Paper and Expected Move buttons on rows and
  top-pick cards; a symbol handed over from the Trade Plan; reopening on the
  owner's last scan and settings.
- **How it travels.** App: `swing_scan` on `cmd:options`. Website:
  `cmd:finder_public`, read on a separate loop.
- **The same on both:** the summary strip, strategy chips, top-pick cards,
  list columns and paging (same builders).

### Rescue

App `/options/rescue` · Website `/rescue` (`pages/options/rescue_live.py`).

- **At-Risk Board.** App: reads the owner's paper account and captured
  signals, shows heat and risk, reprices, and offers Apply on paper positions.
  Website: not there at all.
- **Ad-hoc Trade form.** On both; on the Website every answer card is advice
  only.
- **Strikes list.** App: the full priced chain. Website: expirations and
  strikes, no bid / ask / mark; per-leg fill prices ("@1.20") on the answer
  cards are hidden while quotes are off.
- **Limits.** Website: 20 rescue computes and 60 symbol / expiry loads an hour
  per visitor; a menu reused for 5 minutes, a strikes list for 60; no re-run
  within 60 seconds; one trade structure at most 3 times per 5 minutes with
  different prices; a request queued over 120 seconds is dropped.
- **Input checks.** Website: every field re-checked before sending — at most 4
  legs, 1–100 contracts, no past expiry, strikes must be on the listed ladder.
- **Website additions:** the after-hours warning, wait / timeout messages, a
  layout that stacks on a phone.
- **The same on both:** the 14 supported strategies (no stock strategies),
  the leg editor and the answer cards.

### Calculator

App `/options/calculator` · Website `/calculator` (`pages/options/calc_live.py`).

- **Option chain.** App: a priced grid — click a bid to sell, an ask to buy,
  Bid / Mark / Ask fill, a delta column. Website with quotes off: no grid, no
  fill choice, no delta; the visitor types each leg's price.
- **Missing on the Website:** the Expected move header button; restoring the
  last inputs and the position shared with Simulator and Expected Move; hand-
  ins from the Finder and Scanner.
- **Website addition:** Open in Simulator, which passes the position through
  this browser tab only (kept 60 minutes).
- **Rate my trade.** Website: no Paper book line, no ThinkorSwim / live-order
  buttons, no theta / vega / gamma, no delta or friction while quotes are off,
  and a rating is refused until every option leg has a typed price.
- **Limits.** Website: 60 loads and ratings an hour and 600 repricings an hour
  per visitor; a price reused 5 minutes, a rating 15; at most 3 ratings per
  structure per 15 minutes; at most 16 public chains held at once. Repricing a
  loaded position works at any hour.
- **Input limits (Website):** 8 legs, a 5–60 strike matrix, IV up to 500%,
  rate up to 20%, 1–100 contracts.
- **The same on both:** stock strategies (covered call, collar, protective
  put), the six metric cards, the P&L matrix.

### Simulator

App `/options/simulator` · Website `/simulator` (`pages/options/sim_live.py`).

- **Tabs.** App: Price & Time, Volatility (IV multiplier and IV-shock table),
  History (a replay with price, P&L and Greek panels). Website: Price & Time
  only.
- **Position tiles.** App: 6. Website: 4 (no Delta, no Theta).
- **No chain grid and no delta column** on the Website.
- **Loading.** Website: at most 2 expirations per request; at most 8 snapshots
  held across all visitors, 15 minutes each; shares the Calculator's limits
  and the 600-a-day budget.
- **Position.** App: two-way with the Calculator and Expected Move, with saved
  sliders. Website: reads the Calculator's position once from the same tab and
  drops share legs ("Share legs aren't simulated here").
- **The same on both:** ±20% price slider, 0–30 day slider (default 5), the
  what-if chart.

### Expected Move

App `/options/expected-move` · Website `/expected-move` (`pages/options/em_live.py`).

- **Default strike.** App: the strike nearest the price is preselected.
  Website: blank until the visitor picks one.
- **Arriving with a position.** App: from the Scanner, Paper, Captured and the
  Calculator, two-way. Website: only the Calculator's, from the same tab.
- **Limits.** Website: counts against the Calculator's 60 an hour and the
  600-a-day budget; a cone is reused 5 minutes.
- **Website addition:** the after-hours warning. ⚠ Its intro still says
  loading runs 08:40–15:00 although after-hours requests are allowed.
- **The same on both:** the chart, the cone and its arithmetic, the summary
  line with ATM IV, the look-back choices, the put / call toggle, Draw.

---

## Strategy

### Opening Scalp

App `/options/scalp` · Website `/opening-scalp` · same page module
(`pages/options/scalp.py`).

- **Refresh.** Website: not drawn. App: rebuilds the call.
- **Context fold.** Website: "Context: the report", the report link only. The
  App's headlines come from the private news feed and its flow alerts lose the
  flag that keeps a HIRO alert off the Website, so neither list is shown there.
- **The same on both:** the call, its countdown, the per-symbol detail, the
  15-minute calls and the Scorecard.

### Rank Board (Trade Analyzer)

App `/trade/board` · Website `/rank-board` · same page module
(`pages/trade_board.py`). The only Trade Analyzer screen on the Website; the
other three show the owner's last analysis.

- **Controls.** Website: no Rebuild, and no command bar: no Symbol box (Enter is
  an analyze), no model stamp, no Deep Dive or AI Query (a paid Claude call
  each). No tab strip, since it is the group's one published page.
- **The same on both:** the long and short candidate tables, Hide gated, the
  exposure notice and the model paper book (the model's, not the owner's).

### Income, Captured Signals, Paper Ledger and Shares (Options)

Website `/income`, `/captured-signals`, `/paper-ledger`, `/shares` · the App's
`/options/income`, `/options/captured`, `/options/paper`, `/options/shares` ·
same page modules. Published read-only on 2026-12-04 at the owner's request;
the Paper Account stays private. They join Option Signals and Rescue in the
Website's Options tab strip. No grid tile.

- **Income.** Website: no Actions column and no open-in-account button, and the
  answer to the owner's clicks (`options:income_open`) is never read.
- **Captured Signals.** Website: no Refresh or Reprice now, and the detail
  panel has no Close signal or Expected Move. The stop / target toasts
  ("consider closing") are the owner's advice and are not shown.
- **Paper Ledger.** Website: no Refresh or Delete all closed, and the detail
  panel has no Delete, Expected Move, Analyze or Close trade. A row click opens
  the detail panel and asks the service for nothing (in the App it asks for a
  live analysis). P&L by account shows the book labels (My trades, Trade idea,
  SPY condor, Shadow idea), never a brokerage account.
- **Shares.** The same on both: the page has no controls.
- **The same on all four:** the tables, the summary lines, the detail panels,
  the tracked structures, sorting and the Updated stamp.

---

## Trend & Sentiment

All six render the App page as-is. None reads the owner's settings and none
links to another page, so the differences are the common ones plus these.

| Screen | Difference |
|---|---|
| Sentiment | Website: no Refresh button (and its handler refuses). Components, Trend Detail and the "Proxy: connected / down" line are on both. |
| Bull / Bear Map | Website: no Refresh. Expand / collapse rows works on both. |
| Sector & Industry | Website: no Refresh. Expand all, Collapse and row clicks work on both; both open collapsed. |
| Sector Rotation | Website: no Refresh. |
| RRG | Website: no Refresh. |
| Momentum | Website: no Refresh; always opens on Industry and ignores `?level=` (the App honours it). The Level picker and the click-a-name-to-drill work on both. |

These six share the Trend & Sentiment tab strip on both, since 2026-12-04 (the
Website's strip holds the published tabs). Market Dashboard left that strip on
2026-12-05 for a rail row of its own under Desk, on both.

---

## Market News

### Headlines

App `/news` · Website `/news` (`pages/news_live.py`).

- **Data.** Website: only `feed_public`, `sec_public` and `calendar_public`:
  headlines and SEC filings from feeds marked public in `config/news.toml`, a
  calendar without the dividends of the owner's extra symbols, tickers and
  impact scored on the public list. App: the full feed, filings and calendar.
- **No Refresh** on the Website.
- **No "Watchlist only" chip** on the Website.
- **Tickers on rows.** App: a link to the Symbol page. Website: a chip that
  filters the list.
- **Website only:** `?symbol=` presets the ticker filter (checked against the
  shared ticker allow-list). App: `/news` takes no parameters.
- **App only:** each update records a "news last seen" time in the owner's
  settings.
- **Tab strip.** Headlines | X Feed, the frame's Market News strip, on both
  (since 2026-12-04; the Website's pages drew their own before).
- **The same on both:** search, the band picker, source chips, trending
  chips, both Show more buttons, SEC kind chips.

### X Feed

App `/news/x` · Website `/x-feed` (`pages/xfeed_live.py`). The address differs
on purpose: a public route equal to a private one would shadow it.

- **Data.** Website: `xfeed:latest_public` and `xfeed:accounts_public`, only the
  accounts `config/xfeed.toml [public]` names and no account error text. App:
  every watched account.
- **Missing on the Website:** the Filters card (group tabs, search, post type,
  account chips); Load older posts and load-on-scroll (latest posts only); Add
  account, change group, stop watching and their confirmations; the "Checking
  every N s · change in Settings" line.
- **Tickers.** App: a cashtag opens Filter the feed by $X and, where it is
  reachable, Open Symbol page. Website: Most Mentioned chips and post ticker
  chips do not respond; a cashtag is plain text.
- **Empty feed.** Website: "No X accounts are published here yet." App: "No
  accounts yet — add one in the panel."
- **The same on both:** the account list (handles link to x.com), the status
  dot and line, post detail with Open on X, the Updated stamp.

---

## App screens with no Website version

These are not published, by design: each is the owner's book, a control, or a
cost a stranger must not drive.

| Area | App screens |
|---|---|
| Options | Paper Account |
| Trade Analyzer | Overview, Evidence, Trade Plan (each shows the owner's last analysis) |
| Account | Portfolio (`/portfolio`) |
| More | EOD Report (and its detail and weekly pages), Blog (authoring), Social Cards, Model Health, User Manuals |
| Orders | Send Order ticket (`/send-order`), Live Orders (`/live-orders`) |
| System | System Status, Settings, Stop All Services, Sign out, the login and sign-in approval pages |

## Website pages with no App screen

The static site at `neuralstrike.co` (`deploy/site/`) has pages the App never
renders: the home page, trade ideas (`ideas.html` and a page per posted idea under
`/t/`), the market report (`report.html` and a page per posted report under
`/r/`), the Blog reader, and the glossary. The App's Blog page writes the
Blog; the site reads it.

---

## Open points found while comparing

- **Quotes switch (decision D2).** Shipped off. While it is off, Option Signals
  withholds single-option prices but the public Finder still prints them on
  request; derived values (implied volatility, the Simulator's model prices)
  can still be worked back toward quotes.
- **Operator overrides.** Every "shows today" above assumes the shipped
  `public` switches (`flow_alerts.toml` HIRO and sides, `market_read.toml`,
  `new_highs.toml`, `news.toml` feed flags, `xfeed.toml [public]`). Check
  `config/local/` on the server to know what visitors actually see.
- **Expected Move intro wording** says "Loading and drawing run 08:40–15:00 CT"
  although the page runs after hours with a warning. The Calculator's intro
  already switches to "Prices are live 08:40–15:00" when after hours is on
  (`calc_live.intro_text`); `em_live.intro_text` takes no such flag.
- **Rescue's ad-hoc cards on the App** are drawn with a do-nothing Apply
  handler (`rescue._noop_apply`). Whether that leaves a visible Apply button
  that does nothing was not checked.
