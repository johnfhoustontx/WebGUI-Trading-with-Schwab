[TOC]

# Introduction

**NeuralStrike** is a single, browser-based control center for a Charles Schwab
options-and-equities trading workflow. It replaces a collection of older desktop
and dashboard tools with one web app you open in your browser at
**https://app.neuralstrike.co**, behind a password and an authenticator code.

From this one interface you can:

- **Scan** for 0-DTE and swing options credit-spread opportunities and see each
  candidate scored 0–100 for quality.
- **Analyze** a single ticker for a position (1–8 week) and investor (months+)
  Buy / Hold / Sell verdict.
- **Model** options trades — a P/L calculator, an expected-move chart, a
  Black-Scholes "what-if" simulator, and a dealer-gamma (GEX) view.
- **Track** paper trades and captured signals, with automatic management.
- **Read the market's mood** through a sentiment composite, Day/Week/Month trend
  rings, a market-regime console, and a sector-rotation map.
- **Review** your live brokerage portfolio and an end-of-day report.
- **Send** a trade to your Schwab account as a real order, from an order ticket
  that asks for your authenticator code. This is switched off as shipped; until
  you turn it on, every trade in the app is paper.

> **This is a single-user application.** It runs on your own server and talks
> to Schwab through a local gateway. Reaching it from anywhere else goes through
> a sign-in — your password and an authenticator code — and the app itself still
> listens only on the host.

---

# Prerequisites

Before the app will run, a few things need to be in place on your machine. This is
the plain-English checklist — the *Technical Reference* has the full detail
(exact package versions, environment variables, etc.).

## The essentials (required)

- **A Linux host.** The stack runs on Ubuntu Server 24.04 LTS as `systemd` user
  services. You do not need a desktop on it — you reach the app from any
  browser at its web address (see *Opening the app*, below).
- **Python 3.11 or newer.** Install it from python.org if you don't have it.
- **A one-time setup** in the project folder, which creates the virtual
  environment the units expect and installs everything:

  ```bash
  uv venv --python 3.11 .venv && uv pip install -r requirements.lock
  ```

  Use the **lock**, not `requirements.txt` — the lock is what the host installs,
  and a package present in one but not the other ships missing.

- **Redis running.** The local "backbone" the app's parts talk through, on port
  6379. `sudo systemctl enable --now redis-server`. **Nothing works without it** —
  every page shows a "Waiting for … service" placeholder.
- **A modern web browser** to open the app at **https://app.neuralstrike.co**
  (or `http://127.0.0.1:8500` if you are sitting at the machine itself).

## Schwab account (required for live data)

The app reads market data and your positions from Schwab, so you need:

- A **Schwab developer account** with a registered app, which gives you an **App
  Key** and **App Secret** (register the callback URL as `https://127.0.0.1:8182`).
- Those keys saved into **`shared/appsettings.json`** (copy the provided
  `shared/appsettings.example.json` and fill in your keys).
- A **Schwab login**: after starting the app, open **System Status** and press
  **Authorize** on the Schwab gateway card. This creates your token file. The
  button opens a dialog in the app with three steps: log in at Schwab (a new
  tab), copy the address of the page Schwab then sends you to (it will not
  load, which is expected), and paste it into the dialog. It works from any
  browser signed in to the app; Tailscale is not needed.

> **Good to know:** the Schwab login lasts **7 days** from the day you sign in,
> and only you can renew it. The gateway card on **System Status** counts down
> what is left, and a push reaches your phone when two days or fewer remain.
> Press **Re-authorize** there (or **Authorize** once it has lapsed) to renew it.

## Nice-to-have (optional)

- **An Anthropic (Claude) API key** — only needed for the AI features, such as
  Dealer Positioning's **Analyze** and **Explain** infographics.
  Set it as the `ANTHROPIC_API_KEY` environment variable
  (or in a `shared/anthropic_key.txt` file). Without it, those features simply stay
  quiet — nothing else is affected.
- **Push notifications** (Telegram / Discord / text message) — configured in
  `shared/notifications.json` if you want alerts on your phone. Skip it and the app
  is silent on those channels. Each **new scanner signal** (a put or call credit
  spread, or an iron condor) goes to Discord and Telegram as an image: the same card
  as the trade idea below, headed *Scanner signal*, with a one-line caption. A signal
  the card cannot draw is sent as the older text message, and
  Settings → Configuration → Push notifications → *New scanner signals* → *Post as an
  image* switched off sends them all as text. Every 30 minutes in the session the
  **Market Snapshot** image shows the Macro Board and the Sentiment page's three
  dials and five regime slabs, drawn by the same code as the page; its caption's
  second line links the Sentiment page, where the regime share and tags are
  (Settings → Configuration → Push notifications → *Market snapshot* sets the
  address, for example the public `live.` copy). Once they are set, the app also posts a **trade idea**
  ten times a session — every 30 minutes from 08:40 to 11:40 CT, then hourly at
  12:40, 13:40 and 14:40: the best Strong or Good trade
  on the Option Signals screen, drawn as an image with its legs, grade, risk, profit,
  probability of profit and payoff chart. It picks from every Scanner table: the
  credit spreads, the Directional tab's single options, and the **Other structures**
  (debit spreads, butterflies and condors, long straddles and strangles,
  backspreads). Three kinds never post: a calendar or diagonal (two expirations,
  so no single payoff to draw), a short straddle or strangle (no limit on the
  loss), and anything that would be open through an earnings report. To go back to
  credit spreads and single options only, set `"other_structures": false` in the
  same block. Among the eligible trades it prefers, in order: a symbol it has
  not posted today, the higher score, the better grade, and only then a
  different kind of trade from the last post. It skips an hour rather than post a weak,
  stale or same-day trade. Turn it off with `"trade_idea": {"enabled": false}`.
  Which channels each kind of alert goes to is set in **Settings → General → Push
  notifications**, and the trade idea can also pop up as a **Google Calendar**
  event (see *Google Calendar popup for the trade idea* under Settings).
  Every trade idea that posts also appears on the public site: the newest three on
  the home page, and every card of the last six posting days on **neuralstrike.co/ideas.html**.
  Under the home page heading, one line gives the record for those days — how many
  hit their target, were stopped out or are still open, and the dollar result of the
  ones that have closed.
  Settings → Configuration → Push notifications → *Public site* turns that off or
  changes how many days are kept; nothing that already posted is taken down by it.
  Each card also shows **how the idea did, exactly as the Paper Ledger has it**:
  every posted idea is booked there, valued every five minutes from option quotes,
  and closed at its profit target or stop, by hand, or at expiry. The card shows the
  Ledger row's Open or Closed state and its P/L per contract (an open idea's P/L
  beside its target), marked *Paper Ledger*. A **single-option** idea (a long call
  or put) shows its state and exit but no dollar result while the public quotes
  switch (`config/finder_public.toml [display] show_leg_quotes`) is off, because its
  P/L is that one option's price; it also stays out of the record's dollar total. An
  idea the Ledger does not hold (posted before the Ledger booked ideas, or with idea
  booking off) is still *modelled* from the stock price under the app's exit rules,
  and says so. It refreshes every 15 minutes during the session (*Result refresh* in
  the same section).
  **An open idea's P/L keeps pace with the Paper Ledger** (since 2026-11-25). In
  the regular session (08:30–15:00 CT) the Ledger prices open trades from the
  option stream every few seconds, and the site takes that same figure every 30
  seconds (*Open P/L update* in the same section; 0 turns it off). A page you have
  open re-reads it on the same cadence while a trade on it is open, so its P/L,
  its *as of* time and its Open or Closed badge change without a reload. The
  stock price beside the P/L still moves with the 15-minute refresh. Outside the
  session, or when the live prices stop, the card shows the Ledger's own
  five-minute figure, as before.
  **Each trade also has a page of its own**, at
  `neuralstrike.co/t/<date>-<time>-<symbol>/` (for example
  `neuralstrike.co/t/2026-11-23-1035-SPY/`): the card, the trade's details in
  words and its result, which follows the Ledger the same way while the trade is
  open and stays as it closed afterwards. The pages are never taken down, so a link
  to one keeps working after the card has left `ideas.html`. Clicking a card on
  the home page or `ideas.html` opens its page, and the post on X links it.
  **Each market report has one too**, at `neuralstrike.co/r/<date>-<n>-<slot>/`
  (for example `neuralstrike.co/r/2026-11-23-4-midday/`): a lasting copy of that
  report, where `report.html` always shows the newest. It is written when the
  report is posted to X, and that post links it.
- **The watchlist workbook** `options-scanner/data/Top 20.xlsx` — sets which stocks
  the scanner watches. Without it, the app falls back to the core index symbols.

## Ports the app uses

The app runs entirely on your own server and needs these local ports free:
**6379** (Redis), **8100** (Schwab gateway), **8210–8213**, **8215–8217** and **8219** (the eight services),
**8500** (the web app) and **8501** (the public live screens). If another program
is already using one of them, the matching piece won't start.

---

# Getting Started

## Starting the application

The app is made of several background services plus the web interface. They run
as `systemd` user units behind one target, so one command starts them all, in
order (Redis, then the gateway, then the services, then the web app):

| Command | What it does |
|----------|--------------|
| `systemctl --user start trading-prod.target` | Starts the gateway, the eight services, the web app and the public live screens. |
| `systemctl --user list-units 'trading-prod*'` | Shows what is running. |
| `journalctl --user -u trading-prod-options_svc -f` | Follows one service's log. |

They also start **automatically when the machine boots** — you do not normally
run anything by hand.

**Opening the app.** From any browser, go to:

```
https://app.neuralstrike.co
```

The app itself still listens **only on the host**, on `127.0.0.1:8500`. What
makes that address reachable is a small web server on the same machine which
terminates the certificate and passes the request through — the app is never
exposed to the network directly.

**You will be asked to sign in**: your password, then the current 6-digit code
from your authenticator app. Without anything ticked, a sign-in lasts 12 hours.
Tick **Keep me signed in on this device for 30 days** and that browser stays
signed in for 30 days from that sign-in, with no password and no code; using the
app does not extend it, so once a month it asks again. A new browser, or a
private window, always asks. **Sign out** on that browser ends it at once.

**Approving from your phone instead of typing the code.** Once it is set up,
leave the code box empty and press Sign in. The page shows a two-digit number
and your phone gets an ntfy notification with three numbers. Tap the one the
page shows; the app opens on your phone asking "Approve the one showing 47?";
press **Approve** and the waiting page signs itself in within a few seconds.
**Not me**, a wrong number, or two minutes with no answer stop that sign-in.
The page's "Type the authenticator code instead" link always works, so a phone
out of reach never locks you out.

The approval happens inside the app on your phone, which must itself be signed
in (tick **Keep me signed in** there once). That is deliberate: anyone who
learns the ntfy channel name can read the notifications, so tapping a number
in the notification approves nothing by itself.

Setting it up, once:

1. Make a channel name nobody can guess. On the server:
   `python -c "import secrets; print(secrets.token_urlsafe(24))"`
2. Add `NTFY_TOPIC=<that name>` to the server's `.env` and restart the web app.
3. In the ntfy app on each phone: **Subscribe to topic**, enter the name, server
   `ntfy.sh`.
4. On each phone, sign in to the app once in its browser with **Keep me signed
   in** ticked.

The settings (how long an approval waits, the ntfy server, the notification's
priority) are under Settings → Configuration → *Sign-in from the phone*.

Two things worth knowing when it refuses you:

- The message is deliberately the same for a wrong password, a wrong code and
  too many attempts. It will not tell you which one you got wrong.
- A code can only be used **once**. If you have just signed in and immediately
  hit something that asks for a code again — stopping the stack does — wait for
  your authenticator to roll to the next one.

**Sitting at the machine itself?** `http://127.0.0.1:8500` asks for the same
sign-in; there is no exception for the machine's own browser.

## The public live screens

Twenty-eight of the app's screens are also published **without any sign-in** on
a second address, `https://live.neuralstrike.co` — the Desk, **Macro Board**,
**Symbol**, **Dealer Positioning**, **Net Premium & Flow**, Opportunity Board,
Flow Alerts, **Market News** (Headlines) and the **X Feed**, Sentiment, Bull /
Bear Map, Sector & Industry, Sector Rotation, RRG, Momentum, the **Calculator**,
the **Simulator**, the **Expected Move**, **Option Signals**, the Options
**Income Window**, **Captured Signals**, **Paper Ledger** and **Shares** pages,
the Rescue ad-hoc form (published as **Rescue my Sh\*tty trade**), the
**Opening Scalp**, the **Strategy Finder**, Trade Analyzer's **Rank Board**, and
**How to Use This App**. Each keeps the name it has in the app. Dealer
Positioning shows its four views there, and Net Premium & Flow shows Net
Premium and Flow: Open Interest is left out because its wider chain costs
Schwab calls.

They wear the **same menu and header as the app**: the rail on the left, the
breadcrumb, the session countdown and the market status at the top, and the tab
strip under it. A visitor sees only the published pages in it. Your Account pages,
the data-feed card, System Status, Settings, Stop All Services and Sign out are not
there at all. The logo goes to the site's Home page, and the site's own pages
(Market report, Trade ideas, Blog and the rest) are listed at the foot of the rail.

Seven of them are your pages to read only:

- **Symbol** (`/ticker?symbol=MU`) shows what the app already has for a ticker
  it scans or collects; any other ticker reads **NOT COVERED**. A visitor's
  ticker is never looked up, and the page shows no Refresh, no Find trades, no
  Expected Move link and no *Your position* band. A dossier you fetched is never
  shown there.
- **Opening Scalp** (`/opening-scalp`) has no Refresh, and its Context fold
  shows only the report link, not your headlines or flow alerts.
- **Rank Board** (`/rank-board`) has no Rebuild, no Symbol box and no Deep Dive
  or AI Query. Trade Analyzer's Overview, Evidence and Trade Plan show your last
  analysis, so they are not published, and the Rank Board has no tab strip there.
- **Income Window** (`/income`), **Captured Signals** (`/captured-signals`), **Paper
  Ledger** (`/paper-ledger`) and **Shares** (`/shares`) show your books as they
  stand, under an Options tab strip with Option Signals and Rescue. Nothing on
  them changes anything: no Refresh, Reprice now, Close, Delete, Delete all
  closed, Analyze, Expected Move or open-in-account button, and no stop or
  target toasts. Clicking a Paper Ledger row opens its detail and asks for no
  live analysis. Your **Paper Account** is not published.

The public **X Feed** (`/x-feed`, beside Market News on a Headlines | X Feed strip) is
your X Feed to read only: the newest posts, a click opens one, and the accounts panel
lists who is shown. A visitor gets no filters, no **Load older posts** and no account
controls, and never sees an account's error. It shows only the groups you name in
**Settings → Configuration → X feed → Public site** (every account as shipped; turn
**Publish posts** off to show none). A change applies on the service's next poll, with
no restart.

**Option Signals** (`/signals`, under Strategy in the website's menu) is your
Option Signals screen with nothing of yours on it. A visitor sees the 0-DTE, Swing and
Directional tabs, the family tick boxes on 0-DTE and Swing, the Checks
column, **Only clear**, **Why no trade?** and the Trade detail panel. They do
not get **Run scan**, the **Paper trade**, **Calculator** or **Expected Move**
buttons, the "new" badges, the checklist's **Paper book** line, the panel's
**Max contracts** row, or the dollar figure of your per-trade risk cap. While
**Show per-leg bid and ask** is off (Settings → Configuration → Public Strategy
Finder) the panel also leaves out its Greeks section, the checklist's
**Cost to trade** line reads *Bid-ask not measured*, and a trade made of one
option (a long call or put, a naked short) shows no debit, credit, max profit,
max loss, reward to risk or breakeven: those are that option's price. Its
probability and score still show. The page spends no Schwab
call: it shows the scans your stack already runs every 15 minutes.

The public **Dealer Positioning** page (`/gamma`) keeps its symbol dropdown: a
visitor picks any symbol your collector gathers (the `symbols.toml` lists plus
your Top 20 list) and switches between Gamma, Charm, Delta and Vanna. Net Premium
and Flow are on the public **Net Premium & Flow** screen (`/net-premium-flow`; the
old `/net-premium` address forwards there), which has no Open Interest tab. SPX, SPY
and QQQ are always live; any other symbol goes live when a visitor picks it and
stays live while someone watches it, up to 8 at once (Settings → Configuration
→ Public Gamma page). Picking a symbol costs no Schwab call: it reuses the chain
the collector already downloads every minute. The addresses of the old pinned
Gamma screens (`/charm`, `/gamma/spy`, `/premium-divergence/spy` and so on) now
open this page.

The public Strategy Finder is one of five screens a visitor can act on: they type a
symbol and press Scan, and it ranks strategies for that symbol with one fixed
set of filters (expirations up to 90 days, short legs between 10 and 20 delta,
a credit of at least 10% of a spread's width). They cannot change the filters,
open a paper trade or use the Calculator. Scans run from 08:40 to 15:00 CT on
trading days; a repeat request within 15 minutes shows the earlier result
instead of scanning again. There is a limit of 200 public scans a day for all
visitors together and 10 an hour for each visitor. A result shows the best 5
ideas of each strategy type. SPY and QQQ are scanned automatically at 09:08 CT
so the page opens on a fresh result. Every limit is in
**Settings → Configuration → Public Strategy Finder**, and **Settings →
General → API usage** shows how many public scans have been used today.

The public Rescue form is the second screen a visitor can act on. It is the
**Ad-hoc Trade** tab of your own Rescue page and nothing else: your at-risk
board is never shown there. A visitor loads a symbol, lays out a trade they
hold elsewhere, types the price they received or paid for each leg, and
presses Compute to get the same ranked repair menu you would see. Every card
is advisory; there is no Apply. The expiration and strike lists carry no
prices, and the cards show each leg without its fill price unless **Show
per-leg bid and ask** is on in the Public Strategy Finder settings. It runs
08:40–15:00 CT on trading days, within one daily budget of 600 Schwab-spending
requests shared by all visitors of the Rescue form, the Calculator and the
Simulator together, and 20 rescues an hour for each visitor. The same trade
asked for again within 5 minutes shows the earlier answer, and the same
strikes can be computed only 3 times in those 5 minutes whatever prices are
typed. No list of visitors' requests is kept, but each answer is held for 30
minutes. Every limit is in **Settings → Configuration → Public Rescue form**,
the shared daily budget under its **Budget** heading.

The public **Calculator** is the third. A visitor loads a symbol, picks a
strategy and an expiration, builds the legs on that symbol's real strikes and
types the price of each leg; the page then prices the position with the same
six metric cards and profit-and-loss matrix your own Calculator draws, and
estimates the implied volatility. **Rate my trade** grades the legs with the
Strategy Finder's scorer and checklist, without the paper-book line, since the
visitor has no book here. While **Show per-leg bid and ask** is off (the
default) the page shows no chain grid, no price source (Bid / Mark / Ask), no
delta, and the checklist's cost-to-trade line stays grey, because each of those
would show a quote; the visitor's own typed prices drive everything, and a
rating with an unpriced option leg is refused until they type one. **Open in
Simulator** carries the position across to the public Simulator in the same
browser tab.

The public **Simulator** is the fourth, and shows the **Price & Time** view
only: the what-if chart of how the position's value moves with the underlying
price and the days ahead, and four position tiles — Delta and Theta are left
out, since they would publish the position's greeks. It opens on the position
the Calculator handed over, or a visitor can load a symbol and build one.
Nothing is kept between visits: the hand-off lives in that browser tab only,
for up to an hour.

The public **Expected Move** is the fifth: your Expected Move chart. A visitor
loads a symbol, picks an expiration and sees its cone over the price history,
with a strike line of their own; a position the Calculator handed over in the
same tab opens drawn. Its cone costs one Schwab call (the price history): the
implied volatility comes off the symbol's public chain, the one the Calculator
loads, and the cone starts at today's price without drawing today's bar. The
three — **Calculator**, **Simulator**, **Expected Move** — carry one tab strip
across the top, and the site names them as one item, **Strategy Tools**.

All three run their chain loads, extra expirations, ratings, Simulator
snapshots and expected-move cones
08:40–15:00 CT on trading days, inside the shared daily budget above, and each
visitor may make 60 of those an hour. Pricing a loaded position spends no
Schwab call, runs at any time and allows 600 an hour. Their limits are in
**Settings → Configuration → Public Calculator and Simulator**; the daily
budget is under **Public Rescue form → Budget**, because it is one allowance
behind all three.

The **Go to App** button in the menu of every page on `neuralstrike.co` opens
`https://live.neuralstrike.co/desk`, the public Desk; every published screen is
in that page's left menu, each with its own icon, and the site's own pages
(Home, Report, Ideas, Blog, Glossary, Community) are listed at the menu's foot.
The old Live Desk wall (`neuralstrike.co/live.html`) was retired on 5 December
2026: that address now forwards to the Desk. The public Desk has a **Trade
idea** button to the right of Market report; it opens the site's Trade ideas
page and glows for ten minutes after a new idea is posted.

Every site page and every public screen ends with the same sentence:
*Educational and simulation software, not investment advice. This site places
no orders.* The private app is the only place an order can be sent from.

The scrolling ticker along the bottom of the public screens is **off** by
default. Turn it on in **Settings → Configuration → Website defaults → Show the
ticker** (`config/live_site.toml`); the public process reads it at start, so
restart `webgui_live` after changing it.

The public **Dealer Positioning** page opens on SPX with the **Gravity well**, the
**Ridge plot** and **Contours** on and the **Adaptive** scale. A visitor can change any
control for their own visit. To change how it opens, use the **Dealer Positioning**
settings in the same place, and restart `webgui_live`. Your own page keeps your own
choices.

The public **Market News** page is your Market News page — headlines, the SEC
filings and the calendar, laid out the same way — with every control that belongs to you taken out: no
Refresh, no Watchlist only, and a ticker is a filter chip rather than a link to a
Symbol page (the public site's Symbol page is not linked from here). It shows only the feeds marked **public**
(Settings → Configuration → Market news → Feed switches; every shipped feed is
public), and switching one off removes its stories from the public page at the next
poll. Its impact letters are worked out again from what the public page shows, and
its dividends cover only the gamma collection list, so a ticker you added to
`[tickers] extras` never appears there. A link such as
`live.neuralstrike.co/news?symbol=NVDA` opens it filtered to one ticker. It
writes nothing: a visitor cannot make the service fetch anything. The public
**Desk**'s Headlines panel reads the same public-only list.

Three things to know:

- **They are not redacted.** The Opportunity Board ranks signals and Flow Alerts
  carries live alerts. (The Desk no longer shows positions, on this address or
  in the app.)
  Anyone with the address can read them. That is a deliberate choice — the book
  is paper only — but it is worth knowing before you show someone the link.
- **They are a separate program.** Nothing anyone does there can reach your own
  app: it holds no login and can write only three kinds of thing — a request
  for a public Strategy Finder scan, a request from the public Rescue form, and
  a request from the public Calculator or Simulator — which the options service
  answers separately from your own work. Its
  health has its own card on **System Status**; a red one means the public site
  is down and your own screens are unaffected.
- **To stop publishing**, use **Stop All Services** — it stops both web apps —
  or, if you want to keep working, `systemctl --user stop trading-prod-webgui_live`
  on the machine, which leaves the rest of the stack alone. Once the website runs
  under its own user (a system unit; see the runbook's "The public site's own
  user"), that command is `sudo systemctl stop trading-prod-webgui_live`, and
  after **Stop All Services** it comes back with
  `sudo systemctl start trading-prod-webgui_live`.

## What runs behind the scenes

You don't interact with these directly, but it helps to know they exist:

- **Schwab gateway (proxy)** — handles the Schwab connection and market data.
  Everything else depends on it. **It must be running first** (the units'
  start order handles that for you).
- **Eight services** — Sentiment, Options, Portfolio, Trade, Market, News, Blog and
  X Feed. Each one powers its matching page(s).
- **The public live screens** — a second, read-only copy of the web app serving
  `live.neuralstrike.co`. See *The public live screens* above.
- **Redis** — a local data backbone the services and the web app share.

## The proxy-down banner

If you ever see a **red banner** across the top of every page saying the proxy is
unreachable, the Schwab gateway isn't running or has stopped. Live data won't load
until it's back. Use the **System Status** page (at the foot of the rail) to check and
restart components.

## "Waiting for … service" placeholders

Each page is powered by its service. If a page shows a *"Waiting for … service"*
message, that service hasn't started or has stopped. Start the full stack
(`systemctl --user start trading-prod.target`), or restart the specific service
from the **System Status** page.

## Stopping everything

Use **Stop All Services** at the foot of the rail — it asks for your
authenticator code before it will do anything — or run
`systemctl --user stop trading-prod.target`. This stops the
gateway, the eight services, the web app **and the public live screens** — so the
public site goes dark until you start the stack again. (Redis is intentionally
left running — it is a *system* service the app's own units cannot reach.)

---

# The Interface

## Layout

Every page shares the same frame:

- A **left icon rail** that widens on hover, with groups and standalone pages.
  At its foot, a small **status card** says whether the data feed is live and
  how many services are answering.
- A **header** at the top: the logo (which pins the rail open), the trail of
  where you are (*Markets › Dealer Positioning*), and on the right the **Play
  tour** button, the **countdown** to the close or the next open, and the
  **market pill** (Overnight, Pre-market, Market open, Post-market or Market
  closed).
- **Hover help** on every menu item and tab — rest the mouse on one for two
  seconds and a plain-language "idiot's guide" to that page pops up (see
  *Getting help on any page* below).
- The **page content** in the main area.
- Up to three **banners** under the header, on every page: a red one when the
  Schwab gateway cannot be reached (see *The proxy-down banner*), and, while
  live orders are switched on, *New trade idea* and *Order filled* (see
  [Sending a live order](#sending-a-live-order-send-live-order)).

### What every data screen looks like

The screens that show market data share one layout, so you can read a page you
have never opened before:

- **One title line.** The page name on the left; on the right, when the page was
  last known to be current, and then its buttons. The main action — Run scan,
  Load, Find trades — is always the rightmost one.
- **The "Updated" time is not a clock.** It is the moment the service behind the
  page last confirmed that reading was current, always in **Central time**. A
  page that has published nothing says *Waiting for data* rather than inventing a
  time, and the pages that are meant to update on a schedule turn the stamp
  **amber** when they fall behind. A page that only updates when you ask it to
  never claims to be stale, because its age says nothing.
- **A line of counts** under the title — how many rows, which session, what the
  headline reading is.
- **One spinner.** When you press Refresh the area that is about to change dims
  and shows what it is doing. It stays until the new reading lands.
- **Anything destructive asks first**, in a dialog where Cancel comes before the
  red button.
- **Messages tell you the outcome**, not that a request was sent — the spinner
  already says that.
- **Index symbols have no `$`.** Schwab names an index `$SPX`; every screen shows
  **SPX** (NDX, VIX, VIX1D, TICK, ADVN …), and you type it the same way in any
  symbol box. A future keeps its slash — **/ES**, **/NQ** — so it is never read as
  a stock. Two places keep the `$`: **Settings → Configuration**, which edits the
  config files in Schwab's own spelling, and the **X Feed**, where `$NVDA` is a
  cashtag as it is on X.

Charts, heat maps, gauges and every colour that carries a *reading* are
unchanged by this: green still means what it meant, and a hot tile is still hot.

## Navigation groups

The left edge is a narrow **icon rail** that widens when you hover it. Each
destination has its own coloured picture, so you can find it by colour before
reading the label. Clicking a
**group** opens its first page and shows that group's pages as a **tab strip**
across the top; the other rail entries are **standalone pages** with no tab strip.
In every tab strip, the group's and a page's own view tabs alike, the tab you are
on **glows** in the menu accent, so you can find it at a glance. A strip of one
tab does not glow.

The rail is organised into **four captioned sections**, each answering one
question, plus a block of machine controls pinned to the bottom. Above the
captions sit the three entry points: **Desk** (the home page — what is
happening), **Macro Board** (the macro tape at a glance) and **Symbol** (one
screen about one ticker).

**MARKETS — what is the market doing?**

| Rail item | Pages |
|-----------|-------|
| **Dealer Positioning** (standalone) | — |
| **Net Premium & Flow** (standalone) | — |
| **Opportunity Board** (standalone) | — |
| **Flow Alerts** (standalone) | — |
| **Market News** (group) | Headlines · X Feed |
| **Trend & Sentiment** (group) | Sentiment · Bull / Bear Map · Sector & Industry · Sector Rotation · RRG · Momentum |

**STRATEGY — what should I trade?**

| Rail item | Pages |
|-----------|-------|
| **Strategy Tools** (group) | Calculator · Simulator · Expected Move |
| **Options** (group) | Option Signals · Income Window · Captured Signals · Paper Ledger · Paper Account · Shares · Rescue |
| **Opening Scalp** (standalone) | — |
| **Strategy Finder** (standalone) | — |
| **Trade Analyzer** (group) | Overview · Evidence · Rank Board · Trade Plan |

The autonomous Claude paper trader (*Claude Trades*) was removed on 2026-09-22.

**ACCOUNT — what do I own?**

| Rail item | Pages |
|-----------|-------|
| **Portfolio** (standalone) | — |
| **More** (group) | EOD Report · Blog · Social Cards · Model Health · User Manuals |

**HELP — how do I use this?**

| Rail item | Pages |
|-----------|-------|
| **How to Use This App** (standalone) | — |

**System controls** sit at the foot of the rail, below a separator: **System
Status**, **Settings**, a red-outlined **Stop All Services** button, and **Sign
out**. They are kept apart because none of them is a step in a trading workflow.
Sign out is last on purpose: on a phone the bottom edge is the easiest thing to
hit, so the slot goes to the control that costs nothing if you hit it by mistake,
and the destructive one sits above it.

Two groupings are worth explaining because they are deliberate:

- **Dealer Positioning, Net Premium & Flow, Opportunity Board, Flow Alerts and
  Market News sit under MARKETS, not under Options.** They are market-*wide* reads. The Options group is the
  per-signal workflow — find a trade, analyze it, track it, repair it — and its
  tabs run in that order.
- **Calculator, Simulator and Expected Move are their own group.** They model
  legs *you* bring, whereas the Options tabs work on signals the app *finds*. They
  work on one shared position, so they belong side by side.

The **logo** at the top left pins the rail open so it stops collapsing (a
hamburger takes its place if no logo is configured).

**On a phone** (a window narrower than 960 pixels; `phone_width` under `[frame]` in
`config/theme.toml`, then a restart) the rail is hidden. Tap the logo to slide it
out, and tap outside it to close it. On the public screens a menu button beside
the logo does this, since the logo there goes to the site's Home. The header keeps the page's name and the market status, and drops the
brand, the breadcrumb's parents and the countdown, which do not fit.

## Alert badges and chimes

A small background watcher runs on **every** page. When new qualifying scanner
signals appear it can:

- Play a **chime** (a bundled sound), and optionally
- Fire a **desktop notification**.

It also shows red **count badges** on four nav items:

- **Option Signals** — number of brand-new signals.
- **Captured Signals** — a new capture.
- **Rescue** — paper positions that are tested or critical, when that count has
  changed since you last opened the page.
- **System Status** — how many services are down or views are stale. This one
  clears only when the fault does.

Opening one of the first three pages clears its badge. A **group's** rail badge is the sum of its
children's badges, so a count on the collapsed rail still tells you which section
to open.

> The scanner chime and badge count **credit spreads only**. The Directional tab
> is scored on a different, non-comparable scale, so it is deliberately left out
> of the alert threshold.

> **Browser sound is blocked until you interact with the page.** Click any nav
> link, or use **Test sound** on the Settings page, to unlock audio for the
> session.

You control all of this on the **Settings** page (see [Settings](#settings)).

## Getting help on any page

Five built-in help features are always within reach:

- **Page hover tooltips** — rest the mouse for two seconds on any rail item or top
  tab. A short "idiot's guide" pops up explaining, in plain language, what that
  page is for and how changing its settings changes the result.
- **Sub-tab hover tooltips** — several pages have a second row of small **view
  tabs** beneath the main strip (for example Dealer Positioning's **Gamma / Charm /
  Delta / Vanna**, Net Premium & Flow's **Net Premium / Flow / Open Interest**, the Simulator's **Price & Time / Volatility /
  History**, and Option Signals' **0-DTE / Swing / Directional**). Hover an individual
  sub-tab and a one-line tip explains what that specific view shows — so you can
  learn what "Charm" or "Vanna" means without leaving the page.
- **Page tours** — the **Play tour** button in the header (▶ in a circle, beside
  the countdown) walks a spotlight over the page while a narrator explains each
  part. See [How to Use This App](#how-to-use-this-app).
- **How to Use This App** — the one row under **HELP** at the end of the menu: a
  plain-English tour of every page, for a first visit.
- **User Manuals** — a tab in the **More** group. It opens this User Guide, the
  **Reference Guide**, the Technical and API references, and the **Options
  Glossary** in your browser.

> **If you want to understand *why* a page exists rather than how to operate it,
> read the Reference Guide.** This User Guide is task-oriented — it tells you what
> to click. The Reference Guide covers every tab and sub-tab in depth: what its
> data is, how to read each panel and column, what edge it gives (and where it is
> weak), and when in the day to reach for it. It opens with a one-page summary of
> the whole app.

---

## Desk

**Route:** `/desk` — and the app's **home page**, so plain
`http://127.0.0.1:8500` lands here. In the rail it is pinned above the section
captions, with **Macro Board** and **Symbol** directly beneath it.

One screen aggregating the most useful element of every other page, laid out as
the four questions you ask in order: *what is the market doing · where is the
structure · what should I act on · what is being said.*

**The panels, top to bottom:**

| Panel | What it gives you |
|-------|-------------------|
| **Top strip** | Three gauges, each a half dial of five coloured segments with a needle: **Sentiment** (Bearish … Bullish), **Trend** (Strong Down … Strong Up) and **Momentum** (Falling Fast … Rising Fast). Then **Regime**: five panels (Balanced, Whipsaw, Trending, Breakout, Stressed) with the current one lit, and a lit Trending panel green when the trend is up, red when it is down and grey when no direction is named; the light sweeps across all five when the page opens and when the regime changes, then settles. The W and M pointers on Sentiment and Trend are the week and month readings; hover a tile for the reading in words and numbers. The countdown to the close (a half day's early close on a half day) or the next open is at the very top right of every page, beside the market pill: Overnight, Pre-market, Market open, Post-market or Market closed. After Overnight, Post-market and Market closed the pill adds what starts next and when (*Overnight 20:00*, *Pre-market 03:00*, *Ends 19:00*); in Pre-market and Market open it adds nothing, because the countdown already counts to that open or close |
| **Overnight** | Shown from 20:00 to the open (Central), in the private app only: how far /ES, SPY and QQQ have moved since the close; whether the night's range is Quiet, Usual or Wide against the 20 nights before; and whether /ES has been Rising, Falling or Sideways. A wide night has tended to go before a wider day. Which way it moved has not told which way the day went |
| **Bull / Bear Map** | One chip for each of the eleven sectors, under a count line such as "4 of 11 sectors rising and leading today". A chip's colour and its place in the row are **today's** move, the best sector first; the thin line down its left edge is the **last three months**. Before the open and at weekends there is no session move, so every chip shows the three-month view and the line under the count says so. Click a chip to open the Bull / Bear Map |
| **Dealer positioning** | One row each for **SPX, SPY, NDX, QQQ** (each index beside its fund) — price, gamma flip and distance to it, call and put walls, net gamma, and a pins-or-runs chip. When futures gamma is switched on, six rows: **SPX, SPY, /ES, NDX, QQQ, /NQ**; a future shows when it was captured instead of a day change |
| **Opportunity board** | The six hottest names: score, why each is hot, at-the-money implied volatility and whether it is rising or falling, net premium, put/call, signal and a setup tag. The **Buy / Neutral / Sell** counts in the panel's head cover the whole watchlist, not only the six rows |
| **Flow alerts** | The nine newest unusual-options events, the top of the **By time** list on [Flow Alerts](#flow-alerts): time, symbol, alert type, what traded, size and how unusual it was. The square before *what traded* says call, put or, in grey, dealer hedging. A row that names one contract can carry a thin bar under it: the estimated share of its volume that was bought (white) or sold (grey); the empty rest could not be told |
| **Headlines** | The nine newest stories from Market News, one line each — time (Central), feed, and the headline, which opens the article in a new tab. **All headlines →** opens Market News. It sits beside Flow alerts. How many it shows is a setting: **Settings → Configuration → Market news → Headlines on the Desk** |
| **Market read** (button, top right) | Opens a popup of seven readings, each marked Tailwind, Headwind or Neutral for stocks, retaken every 15 minutes in the session. The time and the count are the button's second line, and the button glows for five minutes after a new reading. See [The Market read](#the-market-read) |
| **Market report** (button, top right) | Opens the latest published market report, in full, in a popup. Which report it is is the button's second line, and the button glows for five minutes after a new report |
| **Trade idea** (button, top right) | Opens the website's Trade ideas page in a new tab. When the newest idea posted is the button's second line, for example "Last idea · 4 Dec · 14:40 CT", and the button glows for ten minutes after a new idea |

**The Desk does not show your positions.** It did until 11 October 2026, in the
panel Headlines now occupies. Open paper trades are on **Paper Account**, captured
signals on **Captured Signals**, and the **Symbol** page shows anything open in one
name.

**Hover a gauge or the Regime tile** for the reading in words, its numbers and a
sentence on what it means. The small **dot** beside the page's Updated stamp is
green while the dealer data is live and amber when it is stale or its age is
unknown; hover it for the age.

**Clicking any row** opens the page it came from, already set to that symbol — a
dealer row opens Dealer Positioning on that symbol, a flow alert opens Flow
Alerts. (A headline row is the exception: its headline opens the article itself.)
Clicking the Regime tile opens Sentiment.

**Nothing on this page can place or change a trade.** It reads and links only.

**It announces arrivals out loud.** When a new flow alert
appears, the Desk speaks it and the row itself **glows for ten seconds**, so your eye
lands where the voice pointed. Tickers are spelled letter by letter, squawk-box style.
If several arrive together it names the newest and counts the rest ("plus 5 more")
rather than reading out a list.

**It names the contract when there is one.** An **Unusual volume** or **Outsized bet**
alert is about a specific option, so the announcement says which — *"N D X. Unusual
volume, 0-D T E 7 15 Put."* Numbers are spoken the way they are said at a desk rather than the
way a computer reads them: 715 is "seven fifteen", 4500 is "forty-five hundred", 207.5
is "two oh seven point five". A **Premium shift** or a **Hedging flip** is a fact about
the whole book with no contract to name, so it stays short: *"S P Y. Premium shift
alert, calls over."*

A **hedging-flow** alert (a hedging surge or reversal — see
[Flow Alerts](#flow-alerts)) glows but stays **silent** while its phone push is off,
which is how it ships: it is neither named nor counted in "plus N more".

A symbol that **joins the Opportunity Board** is announced as well — *"N V D A.
Joins the Opportunity Board, buy signal."* One that dropped off in the last half
hour glows when it comes back but stays silent, so two names swapping places at
the bottom of the board do not talk on every refresh.

Switch it off, change the voice or set its volume under **Settings → Spoken alerts
(Desk)**. Each section — **Opportunity Board** and **Flow Alerts** —
also has its own switch there, so you can keep one talking and silence the other; a
silenced section still glows. It obeys the same *only during market hours* setting
as the scanner chime.

**Five things that will look like faults and are not:**

- **After the close the walls vanish and the panel greys out with a timestamp.**
  Index option open interest reads 0 overnight, which would otherwise produce
  confident-looking walls that are pure noise. The panel is telling you it is
  showing the last reading it trusts.
- **A flow alert says "call" or "put"; anything about bought or sold is an estimate
  and is marked ≈.** Schwab publishes no time-and-sales tape, so nobody — including
  this app — knows which side started a trade. Two things on the panel estimate it
  and say so: the thin bar under an unusual-volume or outsized-bet row (see
  [Bought / sold (estimate)](#bought-sold-estimate); hover it for the figures), and a
  **hedging** row, whose dollar figure carries **≈**.
- **The top strip shows no prices at all.** SPX and QQQ sit in the panel directly
  below with more context; showing them twice from two separately-updating sources
  could briefly display two different prices for the same symbol.
- **A dimmed gauge with no needle is not a reading of zero.** It means the
  sentiment service has not published that score yet. After the close the gauges
  hold the session's last reading until the pre-market starts at 03:00.
- **The Desk goes silent on a fresh tab, and an *Enable spoken alerts* button
  appears.** Browsers refuse to play audio until you have interacted with the page,
  and they refuse silently — nothing is logged and no error is shown. That button is
  the app telling you it was blocked. One click unlocks sound for the session; any
  other click on the page unlocks it too, the button just says so.

**Market report** is the second button at the top right of the page. It opens the
latest published **NeuralStrike market report** — the report the website publishes
five times a trading day — in a popup, in full, so you can read it without leaving
the Desk. The button's second line names the report, for example "Market close
· 14 Sep · 16:20 CT", and **Open in a new tab** inside the popup opens the
same report on the website. Three things are easy to misread:

- **It changes when a new report is published, not on a schedule.** Check the
  button's second line for the report's age; the button glows for five minutes
  after a new one.
- **A popup left open across a new report reloads to the new one.**
- **Before any report has been published there is no Market report button.**

Until 6 October 2026 this was a **Market Summary** frame across the bottom of the
page: five highlight points from the report over six chips. The full report
replaced the highlights, and the readings those chips repeated are on the gauges,
the Regime tile and the Bull / Bear Map strip at the top of the page.

---

### The Market read {#the-market-read}

**To open it:** the **Market read** button at the top right of the Desk. The
button's second line shows when the reading was taken and how it counts, for example
"12:45 CT · next 13:00 · 2 tailwinds · 2 headwinds", so the page says something
with the popup closed. **Either button glows** for five minutes after a new reading or a new report (Settings → Configuration → Market read → *Glow the Desk's buttons for*; 0 turns it off).

The Desk, the Macro Board and Flow Alerts each show part of what the market
is doing. The Market read lines seven of those readings up and says, for each, which
way it points **for stocks**.

| Row | What it reads | Tailwind when | Headwind when |
|---|---|---|---|
| **Direction** | The S&P 500 and Nasdaq 100 indexes on the day | Both are up at least 0.25% | Both are down at least 0.25% |
| **Breadth** | Rising against falling funds and stocks on the Macro Board's equity frames | 60% or more are rising | 40% or fewer are rising |
| **Structure** | SPY and QQQ against the dealer gamma flip and the ceiling | Both are above the flip with at least 0.50% of room to the ceiling | Both are within 0.25% of the ceiling while dealers are long gamma, or both are below the flip |
| **Volatility** | The VIX, the one-day VIX and the three-month VIX | The VIX is down at least 1% and below the three-month | The VIX is up at least 1% on a day stocks are up, or the one-day is above the VIX |
| **Flow** | The bought/sold estimate, pooled over today's flagged contracts | Calls lean bought by 5 points or more and puts do not | Puts lean bought by 5 points or more and calls do not |
| **Cross-asset** | Long Treasuries, the dollar and high-yield credit, by their Macro Board colours | At least two are risk-on | At least two are risk-off |
| **Volume** | SPY and QQQ against their usual volume by this time of day, and how much of it came in rising five-minute bars | Both trade at least 1.2 times usual with at least 55% in rising bars | Both trade at least 1.2 times usual with at most 45% in rising bars |

Anything in between is **Neutral**.

**How to read it**

- **The chips are for stocks, not for the day's move.** A tailwind helps stocks
  rise; a headwind holds them back. That reads the same on an up day and a down day.
- **No reading is not Neutral.** It means the row's data was missing or out of
  date: a symbol with no ceiling, too few flagged contracts, a feed that stopped.
  Structure says *Dealer levels are not current* when the gamma collector has
  fallen behind, the same moment the Dealer positioning panel greys its levels.
  Volatility needs the VIX, the one-day and the three-month all present. The
  dispersion index (DSPX) is printed at the end of that row for reference: it never
  changes the chip, and the row reads without it when it has no quote. Volume
  needs both funds' figures, which take two finished five-minute bars after the open.
- **Reading Volume.** "SPY 1.40 times usual" compares today so far with the median of
  the last nine sessions **at the same time of day**, so a morning is not read as
  light for being only a morning. The row also prints the share of the dollars traded
  across the sector funds that went into rising sectors; that share decides no chip.
  The row's figures refresh every five minutes, so they can be a few minutes behind
  the reading's own time.
- **Since last** is the change from the previous reading: "was Neutral" when the
  chip flipped, otherwise how far the row's main number moved, or "unchanged".
- **The head** shows when the reading was taken and when the next one is due. The
  15:00 reading is the close and stays on screen after hours. On a half day the close
  is the 12:00 reading, and no reading is taken after it. Before the first
  reading of a day you see the previous session's, greyed.
- **Grey rows and "not updating"** mean readings have stopped arriving. What you
  see is the last one. The button's second line says *not updating*.

**What it is not**

- **Not a forecast and not advice.** It counts seven rules. Nobody has yet measured
  whether more tailwinds than headwinds means anything about what happens next.
- **Not the same as the Sentiment and Momentum gauges.** Those come from the
  sentiment score at the top of the page. The two can disagree, and when they do,
  that is information.
- **The Flow row is the weakest.** It rests on an estimate, and on its first live
  day that estimate was nearly even between bought and sold. Expect it to read
  Neutral most of the time.
- **Volume says how much, not which way.** Over 149 sessions to 30 October 2026, heavy
  volume went with a wider range for the rest of the session and light volume with a
  narrower one, and a move carried on no more often on heavy volume than on usual.
  So a Tailwind on this row says the heavier trading has been on the way up so far. It
  does not say prices will keep rising, or even that they are up on the day. Expect it
  to read Neutral on most readings.

**To change it:** Settings → Configuration → **Market read**. Every threshold in
the table is there, along with 15 or 30 minutes between readings, and the switch
that keeps it off the public Desk. A threshold applies at the next reading. The
two switches apply within a few seconds: turning the Market read off takes the
button off the Desk, and turning the public switch off takes it off the public
Desk. The Flow row follows Flow Alerts' own public switch for the estimate as
well: with that off, the public Desk shows the row as *Not shown on this screen*.

#### The market weather card on the homepage {#market-weather-card}

The public homepage (neuralstrike.co) shows the latest Market read as a weather
report. The card sits at the top right, under the menu bar, its right edge in line
with the Go to App button; on a phone, or a window narrow enough that the menu takes two
rows, it sits below the headline. It is a picture of the same seven rows, not a new reading, and it
changes when the Market read does: every 15 minutes from 08:45 to 15:00 CT.

- **The sky** comes from the count of tailwinds and headwinds. In order, the first
  that fits wins:
  - **Fog:** fewer than four rows have a reading.
  - **Severe storm:** five or more headwinds, or more headwinds than tailwinds
    while the sentiment regime reads Stressed.
  - **Clear skies:** five or more tailwinds and no headwind.
  - **Mostly sunny:** more tailwinds than headwinds.
  - **Scattered showers:** more headwinds than tailwinds.
  - **Overcast:** otherwise.
- **The temperature** is the S&P 500's move on the day, in percent.
- **The headline** is written by the code from the same figures: how many markets
  on the board fell or rose, and where the VIX stands.
- **The coloured bar** is the seven rows in order: green for a tailwind, red for a
  headwind, grey for neutral, an empty outline for no reading.
- **The six readings** show under the bar, and **Hide the readings** folds them
  away: temperature (the two indexes),
  rain coverage (markets falling), wind (the VIX), pressure (SPY against the gamma
  flip), umbrellas : sunglasses (puts to calls in the flow), and shelter (bonds and
  credit). A row with no reading is left out. A value in green helps the market
  and one in red hurts it, the same as the bar; the temperature uses the same two
  colours, and a value in plain white is neutral.

**When it changes face**

- **After the close** the card shows a moon: the day's last sky, its final
  temperature, and when the next forecast is due. On a half day (the day after
  Thanksgiving, Christmas Eve) that is the 12:00 CT reading, the last of the day.
- **Fog during the session** means readings have stopped arriving (more than two
  intervals late). The card says so and shows no sky.
- **No card at all** (the homepage's own graphic in its place) means the Market read
  is off, kept off the public screens, the card is switched off, or the last reading
  is too old to show.

**It follows the Market read's switches.** Turning the Market read off, or its public
switch off, takes the card off the homepage the next time an open page re-reads
it (every five minutes by default). With Flow Alerts' public
switch off, the flow row counts as no reading on the card too.

**To change it:** Settings → Configuration → **Market read → Homepage weather card**:
the switch, the three sky thresholds, and how often an open homepage re-reads it.

## Macro Board

**Route:** `/market`. It has its own rail row, directly under **Desk** (until 5
December 2026 it was the first Trend & Sentiment tab). (The app's landing page is the **Desk** — opening
`http://127.0.0.1:8500` redirects there.)

A live wall of about 80 macro instruments in fourteen framed panels — sectors,
broad-market funds, the top ten mega-caps, industries, countries, index futures,
cash indices, commodities, breadth internals, volatility, options sentiment,
currency, credit and crypto.

- **Tile colour means risk-on (green) / risk-off (red) / no data (grey)**, not
  simply up and down. Fear gauges are flipped: VIX, SKEW, put/call, TLT and UUP
  shade **red when they rise**.
- Five frames — **Sectors**, **Broad Market**, **Top 10**, **Industries** and
  **Countries** — re-order themselves by the day's move. Every other frame keeps its
  curated order on purpose.
- The **top rail** carries an advancing/declining breadth meter (two lines), the
  **new highs / lows** counts, and an **A/B skin toggle** that is remembered. The meter
  counts the four **stock** frames only (sectors, broad market, top ten, industries), so
  a rising VIX or a bid Treasury is not counted as a decline.
- **New highs / lows** (titled **All Stocks**) reads the whole market: of the ~3,400
  stocks priced $5 and up on the NYSE, NASDAQ and NYSE American, how many made a new
  52-week, 13-week and 4-week high today (the top line, green) and a new low today
  (the second line, red). A new high means today's high went above the stock's
  highest high of the window before today; a stock that only matched it, or has not
  traded today, is not counted. The counts come from TradingView's screener, which
  runs 15 minutes behind the market: they refresh every minute from 08:45 CT (15
  minutes after the open) until 15 minutes after the close, and once more just
  after that. They are greyed (*as of the close*) when they are from an earlier session,
  or marked with the time of the last good count (*as of 10:00 CT*) when the
  refreshes have stopped during the session.
  **Hover a count** to see which sectors it comes from, the most stocks first: the 11
  standard (GICS) sectors, the same ones as the Sector SPDR tiles. **Click a sector**
  for a window listing its stocks: symbol, company, industry, price, the day's change
  and the day's high (or, for a new low, the day's low), the biggest gain (or fall)
  first. On a phone, tap the count instead.
  To change the price floor, the exchanges or the cadence, or to take the counts off
  the public board, open **Settings → Configuration → New highs / lows**. Its
  **Industry → sector** section says which sector each industry is counted in; change
  a row to move an industry.
- The four **futures tiles** (/ES, /NQ, /YM, /RTY) name their contract in
  brackets: `/ES[Z26]` is the December 2026 E-mini S&P 500. They move to the next quarterly contract by
  themselves, 8 days before the old one expires. To change the 8 days, open
  Settings → Configuration → Symbols & watchlists → *Index futures*; it takes
  effect on the next refresh, with no restart.
- A futures tile's change is measured from the **last session's close**. From the
  17:00 CT reopen, Schwab keeps reporting the previous day's close for a while, so
  the board measures from the last price it saw during the 16:00–17:00 halt until
  Schwab catches up. If the board was not running during that halt, it shows
  Schwab's figure, which can be a whole day out until Schwab updates.
- Tiles **flash** when their value changes.
- The index, broad-market and mega-cap tiles carry a small **premium line**
  ("Call 37.00%" or "Put 11.00%"): the share by which the dollars traded in that
  name's calls exceed its puts, or the reverse. It is a money-weighted put/call
  reading, not net buying. The **Net Prem** tile in Options Sentiment is the same
  reading across every collected symbol, and **BIG10** is the ten mega-caps
  together. A dash means the name is not collected.
- A **sector tile** is headed by the sector's name (Energy, Technology) and shows
  the fund's symbol (XLE, XLK) under the price.
- **Hover a fund tile** (Sectors, Broad Market, Industries or Countries) to
  see its top five holdings, each with its price and its move since the previous
  close. A foreign company is shown by its US line. A thin line that has not traded
  for four days reads **last** and the date it traded, not a move. The lists are kept
  by hand: edit them, and the date they were checked, in Settings → Configuration →
  *Fund holdings*. The prices refresh every 15 seconds in the session.
- **Hover a tile for its chart.** Rest the pointer on any tile for half a second and
  its card opens with the description (or the fund's top holdings, as above) and,
  below it, a **TradingView chart** of that tile: 5-minute bars for the latest session.
  A quick pass over the board opens nothing. Move the pointer into the card to keep it
  open; it closes when the pointer leaves both the tile and the card, and only one
  chart is open at a time. **Expand** opens TradingView's own full chart for the symbol
  in a new tab (dark by default), at the same bar size, with every timeframe and
  drawing tool. The free chart runs about **15 minutes behind**, even for stocks and
  funds; the price on the tile is Schwab's live one. TradingView's free chart refuses
  the CME futures and the CBOE, S&P and Nasdaq indices, so **VIX, VIX1D, VIX3M, SKEW,
  SPX, NDX, DXY, /ES, /NQ, /YM** and **/RTY** show their text and **Expand** only (the
  futures open as the continuous front month). The app's own **Put/Call**, **Net Prem**,
  **BIG10** and **ADVN-DECN**, and **DSPX**, **MGTN** and **DECN** (no confirmed
  TradingView symbol), show their text only. To switch the chart off, or change the bar
  size, the theme, the delay or which symbol a tile draws, open **Settings →
  Configuration → Tile charts**. Switching the charts on or off applies on the next
  refresh; a change to the symbol map or the Expand-only list reaches a page that is
  already open when you reload it. No restart.

Updates about every 3 seconds during market hours, 15 seconds outside them, and 60
seconds at weekends.

## Symbol

**Route:** `/symbol` — or `/symbol?symbol=MU` to open one name directly, which
makes a dossier linkable and bookmarkable. In the rail it sits under the Desk
and the Macro Board, above the section captions: the Desk answers *what is happening*, Symbol answers
*tell me about this one name*.

**How to use it:** type a ticker in the box at the top left and press **Enter**
(or tab out of the box). Letters, digits and `.` are accepted — `MU`,
`BRK.B`, `SPX` all work (an index is typed and shown without the `$` Schwab gives it; a future keeps its slash, `/ES`). The page then fills six bands, each ending in a link
to the page that owns those facts:

| Band | What it gives you | Link |
|------|-------------------|------|
| **Structure** | A bar from the put wall to the call wall with spot and the gamma flip marked on it, which side of the flip price sits on and by how much, net gamma and the pins-or-runs word | Dealer Positioning, already set to this symbol — shown only for a name the app already collects |
| **Volatility** | **Vol Rank** as a bar, **IV vs HV** with its word (*high* at 1.2× or more, *low* at 0.9× or less, otherwise *mid*), ATM implied vol and whether it is rising or falling, and the one-standard-deviation **expected move** for a day and a week | Expected Move |
| **Context** | The market regime word, the name's sector and industry, its quadrant on the Bull / Bear map and its rank there (with last session's rank), and the next **earnings** date with how many days away it is | Bull / Bear Map |
| **Today** | Two columns. **Signals**: this name's rows from today's Option Signals, each with the time it was first seen and how many scans it has survived, its score trend, and a small line of the score across the day — plus one line per setup, such as *Live since 09:15 · 1 gap*. **Flow alerts**: this name's alerts, newest first | Option Signals · Flow Alerts |
| **In the news** | The eight newest Market News items tagged with this ticker — time, feed and headline, which opens the article in a new tab. A story that never writes the ticker is not tagged, so an empty band is not proof of no news | Market News |
| **Your position** | Anything open in this name in the paper account, the paper ledger or captured signals, with the rescue flag where the book carries one | Paper Ledger · Rescue |

**The chip beside the price says where the numbers came from:**

- **SCANNED 09:30** — the app scans this name all day, so every band is filled
  from what it already has, and nothing is fetched. The time is the last scan's,
  so after the close you can see how old the Vol Rank and IV vs HV are.
- **COLLECTED** — the app tracks this name's dealer structure (the `VIX` and
  sector-ETF kind) but does not scan it, so Vol Rank, IV vs HV and earnings are
  looked up on demand. After a look-up the chip reads **COLLECTED · FETCHED
  14:32**.
- **FETCHED 14:32** — the app did not know this name at all, so it looked
  everything up on demand at that time.
- **NOT FOUND** — Schwab answered and has no quote for that ticker. Check the
  spelling.
- **FETCH FAILED** — Schwab could not be reached. The ticker may be fine; press
  **Refresh** in a minute.
- **QUEUED** — the look-up has not answered after 30 seconds, usually because the
  options service is busy with other work (a whole-chain Strategy Finder scan can
  take 30–40 seconds). The request is still in line; the bands fill in when it
  answers. Pressing Refresh here would only queue a second paid look-up behind the
  first.

**Finding trades on this name.** The **Find trades** button beside Refresh opens the
**Strategy Finder** with this symbol filled in and starts its scan at once, so you go
from reading about a ticker to ranked, paper-tradeable candidates in one click. It
appears only once the page has a real quote — scanned, collected, or a look-up that
came back with a price — and stays hidden while a look-up is pending, for **NOT
FOUND**, and for **FETCH FAILED**, since the scan could not work on any of those.
The scan is the Finder's, with the Finder's cost: a large chain can take half a
minute, and a chain listing more than 30 expirations asks which to load first.

⚠ **An on-demand look-up costs 4–5 Schwab calls** from the same allowance the
live dealer charts depend on. So the page looks a name up **only** when you open
a symbol it does not already cover, or when you press **Refresh** — never on its
own timer. A second visit within 15 minutes reuses the previous look-up and costs
nothing. Pressing **Refresh** within a minute of the last look-up fetches nothing
either — the page says the reading is already current — unless that look-up failed,
which is always retried. For a **scanned** symbol Refresh just re-reads
what the app already has.

**Walls after the close.** For a name the app collects, the walls disappear once the
dealer collector stops for the day, and the band says why. Walls from an on-demand
look-up stay, marked *walls fetched 14:32*. If net gamma reads exactly zero — what an
empty after-hours chain looks like — the walls are withheld either way.

**Three kinds of empty are worded differently on purpose.** *No data yet — the
options feed hasn't published this session* means the service has not produced
anything; *No signals for MU today* means everything is working and there is
simply nothing to show; *No quote for XYZQ — check the symbol* means the ticker
itself is the problem.

⚠ **Earnings "not covered" is not "none scheduled".** The first means the
earnings calendar has no data for this name, so a report could still be coming;
the second means the name is covered and nothing is on the calendar.

**Nothing on this page can place or change a trade.** It reads, looks up and
links.

---

# MARKETS — what is the market doing?

The six rail entries in this section establish the conditions a trade would be
taken in. Nothing here proposes a trade.

## Dealer Positioning

**Route:** `/options/gamma`.

A dealer-positioning view built from the options chain — gamma exposure (GEX) and
related measures.

**Controls:**

- A **Symbol** dropdown (default `SPX`; the list is the collected watchlist, plus **/ES** and **/NQ** when futures gamma is switched on). A future shows the strikes within 5 % of its price, no Flow or Open Interest data, and no projected afternoon. While the future is not trading (the 16:00–17:00 CT halt, a weekend, a holiday) the page keeps the last picture it built and names its session in the note above the chart. While the future is trading, a gap in its feed leaves the page blank rather than showing an older picture, and at each session start (17:00, and the Sunday open) the page can be blank for up to one overnight interval until the new session's first reading; if the app's Redis cache has been cleared it stays blank until the future next trades.
- **Refresh**, an **Explain** button, an **Analyze** button and a **Briefings**
  menu, all on the page's header line, plus a **Next refresh** countdown in the
  strip under the charts. Explain, Analyze and Briefings' items each open their
  result in a new browser tab; while one is building, its button spins and stays
  disabled, so a second click cannot start the work twice.
- A **view toggle** — four sub-tabs, described below.

**The four views** share the same bars-plus-heat-map layout.

| View | What it shows | When to use it |
|------|---------------|----------------|
| **Gamma** | How hard dealers must trade per point of price movement. The default, and the main read. | Always. |
| **Charm** | How dealer hedges decay as **time** passes, price unchanged. | Fridays and expiration days. |
| **Delta** | The dealers' **directional** exposure in dollars. | Judging which way the aggregate hedge leans. |
| **Vanna** | How hedges change when **volatility** changes. | CPI, Fed and earnings days. |

**Each view has its own address.** The address bar follows the sub-tab you are on —
`/options/gamma?tab=charm`, `?tab=delta` and so on (`gamma`, `charm`, `delta`,
`vanna`) — so a bookmark or a copied link reopens the page on that view. Opening
the bare `/options/gamma` starts on **Gamma**, and an address naming no known view
does the same. Flow, Net Prem and Open Interest moved to their own rail entry,
**Net Premium & Flow** (next section); an old bookmark such as
`/options/gamma?tab=flow` opens that page on the same tab.

**Status row:** a collector status dot, last-scan and next-scan times, and a one-
line summary (spot, strike count, net exposure).

**Panels:**

- **Left** — a horizontal bar chart of net exposure by strike near spot, with the
  spot line, a gamma-flip line, and call/put **wall** lines.
- **Right** — an **intraday heat map** of strike × time. Call-heavy (positive)
  strikes grade from a light purple to purple; put-heavy (negative) from a light
  maroon to maroon; near zero fades to transparent so quiet strikes read as empty. Those are the shipped
  colours: you can choose your own in **Settings → Appearance → Dealer
  Positioning**. The spot price is
  overlaid. **Press and hold** the left mouse button to read a cell — plain hovering
  shows nothing. It gives the time, the strike and the value.

On a phone the bars have no strike labels, so that the bars themselves have room: the
heat map beside them names the same levels at the same heights.

**Value** (a picker beside Spot, on the Gamma, Charm, Delta and Vanna views) chooses
what both panels draw:

| Value | Each bar and cell holds | Use it to |
|-------|-------------------------|-----------|
| **Net** | Calls minus puts. The default. | Read which side dominates a strike. |
| **Calls** | The call side alone. | See call positioning without the puts netted off. |
| **Puts** | The put side alone. | The same, for puts. |
| **Size** | Calls **plus** puts, coloured by which way the strike leans. The bars split into a call bar and a put bar per strike. | See **how much** sits at a strike. |

**To find a strike that Net is hiding, pick Size.** A strike holding large calls and
equally large puts is nearly empty in Net, because the two cancel. In Size it is one
of the brightest rows, and its two bars are the same length.

A grey dotted **Balanced** line across both panels marks such a strike in every
Value: one of the largest on screen whose calls and puts nearly cancel. At most three
are marked.

**Show** (a picker beside Value) chooses between the level and how it has moved:

| Show | Each bar and cell is | Use it to |
|------|----------------------|-----------|
| **Level** | The value itself. The default. | Read where the exposure is. |
| **Change since open** | The value now, less the same strike's value at the open. | See what has built or drained over the session. |
| **Change over 30 min** | The value now, less the same strike's value 30 minutes earlier. | See what is moving right now. |

**To see where exposure is building, pick a Change.** The standing bands that sit
still all day go dark, and only what has moved is left. Both panels switch together.

> **A change is not new trades.** Open interest updates once a day, so through the
> session these numbers move only because price, time and volatility reprice the
> **same** positions. A strike that brightens in a Change view is one where existing
> positions have become more sensitive, typically because price has moved toward it
> or its options are close to expiring. It does not mean anyone bought or sold there.

In the first half hour of a session **Change over 30 min** is empty, because nothing
is yet 30 minutes old. A strike that was not in the chain at the start of the window
is left blank, never drawn as a change from zero. The projected afternoon is measured
the same way: a projected cell is compared with the column 30 minutes (or the open)
before it, whether that column was collected or projected.

**Scale** (a picker beside Show) chooses what a colour means:

| Scale | A colour is | Use it to |
|-------|-------------|-----------|
| **Locked** | One fixed amount for the whole session. The default. | Read **size**, and see a level grow or fade through the day. |
| **Adaptive** | A share of the largest values on screen right now. | See detail on a quiet chart. The same shade is a different amount later in the day. |
| **Share of column** | That strike's percentage of the minute's total. | Compare the **shape** of positioning between two times or two symbols. |

The Locked scale is set from the session's **first hour** and then held. Until that
hour is up the chart draws on the adaptive scale and the colour strip says
**settling until 09:30**; after it, **held since 09:30**. In Locked the bars keep the
same extent as well, and only widen when a bar is larger than the lock, so nothing is
ever cut off.

**Frame** (a picker beside Scale) chooses what the vertical axis measures:

| Frame | The vertical axis is | Use it to |
|-------|----------------------|-----------|
| **Strike** | The strike price. Price moves; the levels stand still. The default. | Read where the levels are. |
| **From spot** | The distance from the current price. Price is a flat line through the middle; the flip and the walls move. | See what is **near price now**, and whether it is getting nearer. |

**To see whether price is closing on a wall, pick From spot and switch Level movement
on.** A wall that price is approaching slides toward the middle line, and the steeper
the slide, the faster the approach. A wall that runs level is keeping its distance.
With Level movement off, each level is a single line at its distance from price right
now, and the heat map is left clear.

From spot shows **10 strikes each side of price**, in both panels, so the bars still
line up with the heat map. Two controls hide in this frame because they would do
nothing: **Spot** and **Bar** (price is always the flat line). The projected afternoon
is drawn here too, measured from the price held where it is now. Each level line
keeps its own price in its label; only its position moves.

**The heat map is smoothed, and the Smooth picker sets how much** (Light, Medium or
Strong; it starts at Medium, and Off is the map as collected). Each cell is averaged with the minutes
and strikes around it before it is coloured, so a strike that flickers from one
minute to the next stops drawing as stripes and the bands of positioning read as
bands. Use Light to calm the noise and keep each strike distinct, Medium for the
overall shape, Strong for the broad picture only.

Smoothing costs detail, in three ways worth knowing. A smoothed wall is a little
lower and wider than the real one. The newest few minutes show late, because the
last column can only be averaged with what came before it. And the number you get
by pressing and holding a cell is the smoothed one; the tooltip says "(smoothed)".
For an exact reading use the bars, which are never smoothed, or set Smooth to Off.
Smoothing runs across the **now** line as well, so neither the colours nor the
contour lines step where the collected minutes meet the projected ones.

**To see where the positioning changes fast, switch Contours on.** It draws lines of
equal value over the heat map: at the top of the colour scale, at half of it and at a
quarter, above and below zero. Where the lines bunch together, the exposure changes a
lot across a few strikes. Where one line runs alone, it marks how far a band reaches.
The lines follow the Value, Show, Scale and Frame you have chosen, and the switch is
off until you turn it on. They carry on through the projected afternoon, **dashed**
past the **now** line, so you can always tell a line drawn from collected minutes
from one that is projected.

**To see the gamma profile as a landscape, switch Gravity well on** (Gamma view only).
A panel appears under the two charts. Strikes with positive gamma, where dealer hedging
damps moves, are drawn as **valleys**. Strikes with negative gamma, where it amplifies
them, are drawn as **hills**. The white ball is the price, the arrow beside it points
downhill, and the small diamond marks the low point that slope leads to. One sentence
under the panel says where price sits and how far the low point is.

Read it as a picture of the positioning right now. It is **not a forecast**: it knows
nothing about order flow, time or volatility. The height is on a square-root scale so
that one very large strike does not flatten everything else, which means two valleys'
depths are not in proportion to their dollars. Hover a strike for its real net gamma.

**To see how the profile has changed through the session, switch Ridge plot on**
(Gamma, Charm, Delta and Vanna). A panel appears under the charts with one profile
every half hour, stacked front to back: the earliest at the top and the latest in
front, each labelled with its time. Follow one strike down the stack. If its ridge
gets taller, positioning has been building there; if it shrinks, it has been
leaving. The white dot on each row is where price was at that time, so the dots
trace the path price took across the profile.

A ridge's height is the size of the value and its colour the sign, so a strike with
negative exposure is a hill too, in the negative colour. The panel follows the
**Value** picker: choose Puts and every ridge is redrawn in puts. All the ridges
share one scale, set by the typical one. A reading far larger than the rest, such
as an expiry close pinned on one strike, stands as a tower in front and can run off
the top of the panel; hover it for the real figure.

With the Gravity well and the Ridge plot both on, the two panels share one strike
axis: a price is at the same place across both, so you can read straight down from
the ball in the well to that strike's ridges.

**The colour strip** at the right of the controls row gives the two ends of the heat
map's colours as numbers, with the unit: dollars of gamma per 1% move on Gamma,
dollars of delta on Delta, a plain figure on Charm and Vanna, percentages in Share of
column. It also says what the scale is tied to. Read the strip before comparing two
charts: in Adaptive, two charts with the same colours can differ tenfold in size.

**From the open, the heat map shows the whole session.** On Gamma, Charm, Delta and
Vanna the time axis runs from 08:30 to the close, one column a minute. Left of the
dashed **now** line are the minutes collected so far; right of it the afternoon is
**projected**: today's open interest priced with less and less time left, holding
price, open interest and volatility where they are now. The price line carries on
flat past **now**, and the green and red dashed lines fanning out from it are the
expected move. As the day goes on the collected part grows and the projected part
shrinks; after the close the chart is all collected minutes.

Read the projected part as a baseline, not a forecast. It answers *"if nothing else
changes, where does the positioning build by the close?"* Any real move rewrites it,
which is why it is recomputed every minute. Every Value, Show, Scale, Frame and Smooth
setting applies to it, and in **Adaptive** the projected cells count toward the
colours: early in the day, when most of the chart is projected, the large cells near
the price late in the afternoon set the scale and the collected morning reads
fainter. It is not drawn before the open, after the close, or on a day the market is
shut, and Settings → Configuration → Dealer Positioning heatmap → **Projected
afternoon** can turn it off.

**These buttons open separate screens, each in a new browser tab.** Explain, Analyze
and Briefings are at the top right; History is a row under the charts:

| Button | Opens |
|--------|-------|
| **Explain** | A plain-language infographic interpreting the **current symbol's** positioning. |
| **Analyze** | Asks Claude to read the live `SPX` / `SPY` / `QQQ` positioning and opens a report — a regime and bias gauge, a price-level ladder per index, a per-symbol what-if (rally / sell-off / chop), and a "why is this happening" section. |
| **Briefings** | The four **automatic** Analyze runs — premarket, ~18 minutes after the open, midday, and the close. |
| **History** | Pick a date and a slot, then **Open**: it rebuilds that earlier day's briefing. |

Below the chart, a collapsed **"How to read the 0-DTE close projection"** panel
explains the projected-close overlay and the projected-flip line.

The view refreshes automatically every two minutes; switching views is instant and
doesn't re-fetch.

> **Analyze calls the Claude API**, so it costs money per run. **The four automatic
> briefings run on your Claude subscription** through Claude Code on the server, and
> fall back to the API only when that fails. The running count of billed API calls is
> on the **Settings** page under *API usage*.

## Net Premium & Flow

**Route:** `/options/net-premium-flow`, directly under Dealer Positioning in the rail.

Where the option money is going, and where the open contracts sit. It uses the same
data as Dealer Positioning and adds no Schwab calls. The Symbol dropdown, the header
buttons and the refresh countdown work as they do there.

| View | What it shows | When to use it |
|------|---------------|----------------|
| **Net Premium** | Net premium (call dollars − put dollars) for **many symbols at once**. The default. | Comparing where money is going across names. |
| **Flow** | One symbol's price and, on the same clock, its call and put premium, with a strike ladder. | Confirming a directional bias intraday. |
| **Open Interest** | Where the open contracts sit, by strike, across **every expiration** the symbol has (SPX: its nearest twelve), with put and call bars for one expiry on the same strike rows and a rail placing the price among the walls and max pain. | Finding the strikes and the expiry that hold the positions. |

Each view has its own address: `/options/net-premium-flow?tab=net-prem`,
`?tab=flow` and `?tab=open-interest`. The bare address starts on **Net Premium**.

**Flow** — price on top, premium below, on one clock. The gap between the call and put
lines is filled in the colour of the side that leads, and the headline says which side
that is and when the lead last changed hands. That change is the crossover the
**Flow Alerts** page logs as a **Premium shift**, shown here in context so you can tell
a decisive break from a wobble. **Premium by strike** beside the chart shows the premium at the strikes around
the price. Point at any minute and the figures, the ladder and the marked price level
all go to that minute.

**Net Premium** — the only view showing more than one symbol: up to **11** lines from a
**Board** of **28** in three groups (**Indices & Broad**, **SPDR Sectors**,
**Mega-caps**). The board shows every symbol's figures whether or not it is plotted.

- **Click a row to plot it or take it off.** At 11 lines, take one off before adding
  another.
- **The filter above the board shortens the list, not the chart**, so you can plot `SPX`
  next to `XLK`. With a group chosen, **Plot this group** plots that whole group.
- **Clear** empties the chart. **Reset** goes back to the starting symbols.
- **One line is lit**: the plotted symbol whose skew moved most in the last two hours of
  the session. Point at a row or a line to light another.
- **Skew % / Dollars** above the chart. **Skew %** is each symbol's net as a share of its
  own premium, so a big name and a small one compare. **Dollars** shows the real money
  on one scale, where SPY can dwarf DIA.
- **Open SPX flow** (it names the lit symbol) opens that symbol on the Flow tab.

Each symbol keeps the same colour, and your symbols, filter and scale are remembered.

**Replay session**, on both tabs, plays the day back in about 14 seconds. Nothing plays
by itself. New data waits until the replay ends, and any click ends it.

**Open Interest** — three parts, all for the expiry you click (its button or any cell
in its column). **Where the price sits**, on top, is a line with the price, the **put
wall** (the strike with the most put interest below the price), **max pain** (the strike
at which the open contracts would be worth the least at expiry) and the **call wall**
(the most call interest above the price), each with its distance from the price in
points and per cent, on a line coloured for puts below the price and calls above it.
The **strike map** below has one strike axis:
each row holds that strike's cell in each expiration (as many as fit, the rest by the
scroll bar under them; brighter where more
contracts are open) and, beside them, the chosen expiry's puts to the left and calls to
the right. The walls and max pain are named on their rows and the dashed line is the
price. **Total** draws each side's count; **Net calls less puts** draws only the larger
side's excess. To the right, **The read** states the same counts and distances in
sentences, **Levels** lists them, the expiry's **open interest** card gives its calls
and puts in per cent with its **put / call ratio**, and **Whole chain** gives the same
over every expiration. Hover a cell or a bar for the exact counts.

The columns are a **list of expirations, not a time scale**: open interest is published
once a day, so nothing here moves during the session except the price line. A count of
open contracts says where positions sit, not who holds which side. The figures cover
the whole chain; only the rows are cut to the strikes near the price, and a chain with
very many strikes is drawn in wider steps, each row the sum of the strikes it holds
(the note under the map says when). Index open interest reads zero outside the session,
and the tab says so when that happens.

> **Premium is unsigned.** Schwab publishes no options tape, so Flow and Net Prem
> show **dollars through calls versus puts** — a money-weighted put/call read,
> **not** net buying. A big call number is equally consistent with someone buying
> calls and someone selling covered calls.
>
> **Premium is also re-priced every minute.** The figure is today's volume so far
> valued at the *current* option prices, not a running total of what traded. So a
> line can fall with no trade behind it, and it usually ends the day below its
> peak as same-day options decay. Calls gain and puts lose value as a stock rises,
> so the two lines, and the gap between them, follow the stock's own price closely.
> On stored sessions the net line stepped the same way as price in about nine
> minutes out of ten on the indexes. Read a crossover with that in mind: it can
> come from a price move alone.

## Opportunity Board

**Route:** `/options/matrix`. In the rail under **MARKETS**, not in the Options tab
strip — it is a market-wide read rather than a step in the per-signal workflow.

Every watchlist symbol as one sortable row, so you can triage the whole board
without opening a page per ticker.

Columns: **Symbol · Price · Day % · Trend** (an arrow) **· Call flow · Put flow**
(arrows for whether call and put premium is heating up or cooling off, not prices)
**· P/C · Net premium $M · Vs flip** (whether the price is above or below the dealer
gamma flip) **· Open signals** (live scanner signals) **· Flow alerts** (flow alerts
today, not counting the hedging-flow alerts, which are an unvalidated model)
**· Signal** (Buy / Neutral / Sell) **· Score** (how much is going on altogether).

The board opens sorted by **Score**, highest first. Click any column header to
re-sort. Three chips at the top count how many symbols are currently Buy, Neutral and
Sell. A small **ETH** badge beside a symbol means its options trade in Cboe extended
hours.

**Click a symbol** (it carries a dotted underline) to open its [Symbol](#symbol)
dossier at `/symbol?symbol=<ticker>`. On live.neuralstrike.co it opens the
public Symbol page, `/ticker?symbol=<ticker>`.

> **The Score measures activity, not quality.** Use it to decide *where to look*,
> then open Dealer Positioning or Strategy Finder for that symbol. It is not a
> trade signal.

## Flow Alerts

**Route:** `/options/flow`. Also a rail item under **MARKETS**.

Every unusual options event the app detected **today**, kept somewhere you can read
it — whether or not it chimed or reached your phone. It covers **today only** and
starts fresh overnight.

### The headline

The page opens with what the day's alerts add up to, for example *Puts led the alerts
until 09:00, then calls*. It counts the two types that name one contract, **Outsized
bet** and **Unusual volume**, and it always counts all of them, whatever you filter.

| It says | When |
|---|---|
| *Puts led the alerts until 09:00, then calls* | At least 10 alerts on each side of that time, a different side in front on each, and the share on calls differs by 40 points or more. |
| *Calls lead the alerts* | 60% or more of them are on calls. The same for puts. |
| *Calls and puts are about even* | Neither of the above. |
| *N alerts so far today* | Fewer than 10 of them, too few to compare. |

It counts alerts. It does not say who bought, or where the price is going. The limits
are under **Settings → Configuration → Net Premium & Flow** → *Flow Alerts headline*.

### By symbol

One row for each symbol, one column for each half hour, from before the open to the
last half hour. A number is how many alerts that symbol had then.

- **Colour** says calls, puts or, in grey, dealer hedging, in the colours set in
  Settings → Appearance. A cell with more than one is split. More alerts make the
  colour stronger.
- **A line along the top** of a cell means calls, **along the bottom** means puts, so
  the grid reads without colour.
- **All** adds every symbol up. **Biggest alert** takes the largest Outsized
  bet first, then Unusual volume, then a Premium shift, then a hedging alert.
- **Most alerts**, **Latest** and **A to Z** order the rows. **Show all** opens the
  rest.

> **Exposure and premium are different measures.** An Outsized bet is sized by its
> directional exposure and Unusual volume by the premium that traded. Do not compare
> one with the other.

### By time

The plain list, newest first: **Time · Symbol · Alert type · What traded · Size · How
unusual · Bought / sold (est.)**. Click a heading to sort by it, and again to turn it
round. The Desk's Flow alerts panel is the top nine rows of this list.

### One symbol's alerts

Click a symbol, a number in the grid or a row of the list. Its alerts open in the
column at the side (below the grid on a phone); a click on a number shows only that
half hour's. Click an alert to open or close it. **Dealer Positioning** opens that page
on the symbol.

### Filters and replay

**All / Calls / Puts** and the alert type buttons narrow both views, and the line above
the grid says how many alerts are showing. A type you switch off stays off next time;
on the website it lasts for that visit.

**Replay session** plays the day in about 14 seconds. Nothing plays by itself. Any
click stops it, and new alerts wait until it ends. It needs at least 10 alerts.

### The six kinds of alert

| Type on screen | What happened |
|---|---|
| **Premium shift** | Call premium overtook put premium on a symbol, or the reverse. Premium is today's volume at current option prices, so a move in the stock can cause this with no new trading. |
| **Unusual volume** | One contract traded far above its open interest. |
| **Hedging flip** | Spot crossed the dealer gamma flip, so dealer hedging starts damping moves instead of amplifying them, or the reverse. |
| **Outsized bet** | One contract holds an outsized share of the symbol's directional exposure. |
| **Hedging surge** | The stock dealers would have to buy or sell to hedge the last 15 minutes of option trades ran several times its normal size: **Dealers buying** (upward pressure) or **Dealers selling** (downward). |
| **Hedging reversal** | The day's running hedging total changed sign: **Now buying** or **Now selling**. |

> **The first four do not know a buy from a sell** — Schwab publishes no options
> tape. Read the alert itself as "something large happened here", then use price and
> gamma to decide direction.

### Bought / sold (estimate) {#bought-sold-estimate}

For the two alerts that name one contract — **Unusual volume** and **Outsized bet** —
the app estimates how much of that contract's volume today was bought and how much
was sold.

**How to read it.** One bar, always in the same order: **white** is bought, **grey** is
sold, and the empty rest is **unknown**. In the side column the figures are written
under it, for example *Bought 34.0%, sold 55.4%, unknown 10.6%*; in the list and on the
Desk, hover it. White and grey are used because bought is not a good thing and sold a
bad one.

- **Whole session** covers the contract's whole day. Once a minute the app takes
  the contract's new volume and looks at where its latest trade printed: at the ask is
  **bought**, at the bid is **sold**. The three shares always add up to the day's
  volume, including the volume that caused the alert.
- **Unknown** is volume the app could not tell (the technical manuals call it
  *unlabelled*): a trade at the exact midpoint, a quote it could not read, or volume
  that printed while the app was not watching (a restart, a missed minute). When the
  unknown share is large, the estimate is thin.
- **Since the alert** appears once the contract has traded after its alert. From
  the moment a contract is flagged the app follows it tick by tick, which is finer than
  once a minute. It is shown apart from the day's share because it is a different
  sample of a different stretch of the day; "of 2,175 contracts" is how many it covers.
- In the list, click **Bought / sold (est.)** to sort by the bought share.

**What it is not.** It is an estimate: a whole minute's volume takes one label, and
the tick-by-tick stream still merges rapid trades. And **bought is not the same as
bullish** — a call bought to close a short call looks exactly like one bought to open.
Yesterday's table below is what speaks to that.

**To turn it off, or keep it off the public screens:** Settings → Configuration →
**Flow alerts** → *Bought or sold (estimate)*. **Stream a contract after its alert**
switches off the second bar only.

### Yesterday's alerts, one day on

At the foot of the page, a table lists the contracts flagged in the **session before**
and what their **open interest** did overnight, biggest fall first and biggest rise last. Open interest is
the number of contracts still open, and it is only published once a day, which is why
this reading arrives the morning after.

| Reading | What it means |
|---|---|
| **Mostly opened** | Open interest rose by at least half of that day's volume. The volume mostly put new positions on. |
| **Mostly closed** | Open interest fell by at least half of that day's volume. The volume mostly took old positions off. |
| **Mixed** | Neither. Much of the volume opened and closed inside the same session. |

The sentence above the table counts the rest: contracts that **expired that day** and
can never have a reading, and those still **waiting for today's open interest**, which
is read during regular hours and re-read through the session.

Read it together with the estimate: *mostly bought* and *mostly opened* is new long
exposure; *mostly sold* and *mostly opened* is new short exposure; either one with
*mostly closed* is somebody leaving a position.

> **Most of a day's contracts have no reading.** On Friday 2 October 2026, 152 of the
> 175 contract alerts (87%) were on contracts expiring that same day. The reading is
> for the minority that had days left to run, which are also the ones where opened
> versus closed matters most.

The two cut-offs (half of the day's volume, in each direction) and how many sessions
are kept are under Settings → Configuration → **Flow alerts** → *Opened or closed
(next day)*.

### The two hedging-flow alerts

**Hedging surge** and **Hedging reversal** watch only `SPX`, SPY, QQQ and IWM, during
regular hours (08:30–15:00 CT). They are the one place this app names a direction,
and that direction is a **model's estimate**, never an observation: each minute, every
option contract's new volume is labelled bought or sold by where its last trade price
sat against the bid and ask, and turned into the stock a dealer on the other side
would trade to stay hedged. That is why their dollar figures carry **≈** and their
detail ends in **model**. It is a home-built imitation of the idea behind SpotGamma's
HIRO, not SpotGamma's number. Trades exactly at the midpoint, or on a quote that
cannot be read, get no label; a surge does not fire when more than half of the
window's volume had none.

They ship **quiet**, because nobody has yet shown that they lead price:

- They **never chime or pop up a toast**, whatever the settings.
- They **do not reach your phone** and the **Desk does not speak them** (the row still
  glows).
- They **are shown on the public live screens**, as shipped; a switch (below) hides
  them there.
- They **do not count** toward the Opportunity Board's **Flow alerts** column or its
  score, or the end-of-day mover counts.

**When to turn them on.** A report scores them every weekday at 16:10 CT (see the
Technical Reference). Leave them quiet until several sessions of that report show
their hit rates **well above the base rate** — how often price simply moved that way
anyway. Then, in **Settings → Configuration → Flow alerts → Hedging flow (HIRO
model)**:

- **Send hedging-flow pushes to the phone** — sends reversals and the strongest surges
  (at **Push surges at**, 4× normal by default) to your phone. The Desk then speaks
  every reversal and every surge at or above the surge bar (**Surge at**, 3× normal by
  default), while only surges at or above the push bar reach the phone. Which channels
  they go to is the **Hedging flow** row under **Settings → General → Push
  notifications**.
- **Show hedging-flow alerts on the public screens** — on as shipped, so they appear
  on the public Flow Alerts and Desk screens. Turning it off leaves alerts already
  shown there until the list resets overnight.

Either switch applies to alerts fired **after** the change: each alert carries the
setting it was fired under, so the rows already on today's list keep theirs.

## Market News

**Route:** `/news`. A rail item under **MARKETS**, directly below Flow Alerts. Market
News has two tabs: **Headlines** (this page, `/news`) and **X Feed** (`/news/x`, the
next section); the rail item opens Headlines.

Two columns: the **headlines** and their filters on the left (two thirds of the
width); on the right, **Next on the calendar**, the **Economic calendar** and the
**SEC filings**. On a phone they stack in that order. Every time is Central, on
a 24-hour clock.

- **The filter card** at the top: a search box (*Filter by ticker or keyword* —
  matches any word in a headline, or part of a ticker, in any case), the **All · High
  · Med · Low** picker (a band shows *only* that band; All shows everything), a
  **Watchlist only** chip (the symbols the app collects gamma for, plus `[tickers]
  extras`), and a **SOURCES** row — one chip per feed in the current list with the
  number of its stories. Click a source to see only its stories; click several to
  combine them; click again to drop one; none means every source. The filters apply to
  the headlines only.
- **Most mentioned** — the tickers named in headlines from the general feeds over the
  last 6 hours (`[trending] window_h` in `config/news.toml`), with their counts. Yahoo
  Finance's per-ticker stories are left out, because they carry the ticker they were
  fetched for rather than one the headline named. Click one to show only its news;
  click it again to clear. At the right: **N of M stories** — how many pass the
  filters, out of the whole list.
- **Each headline is one line**, with no header row: the **time** (today's as `9:41`,
  this week's as `Fri 16:22`, older as a date), **HIGH / MED / LOW**, the **headline**
  (click it to read it on the publisher's site, in a new tab), up to two **tickers** (a
  **+N** chip holds the rest — hover it for the list) and the **feed** that ran it, in
  blue (hover it for every feed when several carried the story). A **HIGH** story has a
  red left edge and a faint red wash, a **MED** story an amber edge. On a narrow screen
  the tickers and the feed are dropped so the headline keeps its room. **Show more**
  pages further down the list.
- **Impact (HIGH / MED / LOW)** is a rules-based rank the service gives every item: keyword
  tiers (*FOMC*, *CPI*, *merger*, *bankruptcy* … count most; *downgrade*,
  *earnings*, *tariff* … less; *outlook*, *analyst* … least — each tier counts
  once), points for the feed (the Federal Reserve most), a bonus when two or more
  feeds ran the story or when it is tagged with a ticker you follow, the size of an
  insider buy (more for an officer or director), and the type of an offering filing.
  A score of **6** or more is High, **3** or more Med, anything lower Low. A High
  older than **24 hours** shows as **Med**. Hover the word to read the rules that
  scored it. Every threshold, keyword and point value is in **Settings →
  Configuration → Market news → Impact** (and the *Impact keywords*, *by feed*,
  *insider buys* and *SEC filings* sections below it).
- **A ticker is tagged only when the headline names it explicitly** — a cashtag
  like `$NVDA` or a bracket like `(NASDAQ: NVDA)` — or when it came from Yahoo
  Finance's page for that ticker, and only for tickers the app follows (the
  Watchlist only set). A company name alone never tags, so a ticker filter can miss
  a story about that company.
- **Click a ticker** to open its Symbol page.
- **Next on the calendar** (top right) — the next event or data release that has a
  time, with a countdown (*in 1d 19h*, *in 45m*, *now*), its title (a Fed speaker as
  *Vice Chair for Supervision Michelle W. Bowman — discussion*) and its date and time.
  An item with only a date is not counted down to.
- **Economic calendar** — one list, grouped by day (*MON · SEP 28*), **today first**:
  a day that has passed is not shown (so a dividend whose ex-date was earlier this
  week, a priced IPO, or yesterday's report drops off). Each row is a time,
  a **badge**, a title and a grey subtitle. The badge tells the kinds apart:
  - **FOMC**, **SPEECH**, **TESTIMONY** or **EVENT** — the Federal Reserve's calendar
    (FOMC meetings, the Beige Book, Board speeches and testimony) plus a few other
    scheduled releases (JOLTS, the Employment Cost Index). A speech shows the
    speaker's name, then their role.
  - **DIVIDEND** and **IPO** — the ex-dividend date, amount and pay date for the tickers
    you follow (the next 30 days, and the last 3), and IPOs of $100 million or more
    from Nasdaq's calendar — upcoming with their price range, priced ones for a week
    with their price. A dividend's subtitle is its amount and
    pay date; an IPO's its price or range and the offer size.
  - **DATA** — one row per report: CPI, PPI, Jobs (payrolls and unemployment), PCE,
    GDP, Retail sales and Jobless claims, at its next release, with the **Prior**
    value. For a day after a release the row sits at the release (and is hidden
    once that day has passed, until its next release date shows) and reads either
    **Awaiting the release** while the service checks for the new number every 2
    minutes for up to an hour, or **Actual … · Prior … · Released 07:30 CT** once the
    new number has arrived. A report
    with two figures (CPI and Core CPI) shows a line for each. A report with no future
    date is listed at the end under *Date not yet published*.
  A muted note at the top of the card means a source could not be reached and the last
  good reading is shown; a kind with nothing ahead says so at the foot.
  **Highlighted rows** — an amber left edge, a faint amber wash and a **HIGH** tag — are the releases that
  most often move the market: the FOMC statement and its press conference, the Fed
  Chair's own speeches and testimony, and the CPI, PPI, Jobs, PCE, GDP and Retail
  sales reports (Jobless claims is not). The service decides: an event is high when
  its title contains one of the phrases in **Settings → Configuration → Market news
  → Other releases → Highlight events whose title contains**, and a report when its
  indicator's **High impact** switch is on.
- **SEC filings** — insider **purchases** filed on Form 4 and new share offerings and
  registrations (424B5, S-1, S-3, S-3ASR), newest first. The chips **All · Insider buys
  · Offerings · Registrations** show one kind at a time. Each row: a dot for its impact,
  the **form** (FORM 4 green, 424B5 red, S-1 amber, S-3 grey), the symbol (the filer's
  own ticker whether or not the app follows it), who filed — the insider, or the
  company and what it filed (hover for the full title) — an insider buy's dollar total
  in green, and the time. A name opens the filing on **sec.gov** and nowhere else.
- **Refresh** checks every feed now instead of waiting for the next scheduled poll
  (every 2 minutes in regular hours, 5 in the extended sessions, 30 at other times,
  weekends and holidays), and
  re-checks the calendar — though each calendar source still keeps its own schedule.
- The **Desk** shows the nine newest headlines and each **Symbol** page an
  *In the news* band (headlines and SEC items); the public site has its own copy of
  this page (see *The public live screens*). Every feed, its on/off switch, whether
  the public site may show it, the poll intervals, the impact rules and the
  calendar's sources are in **Settings → Configuration → Market news**.

> A headline is not a verified fact, the impact word is a rule count and not a
> judgement, and nothing here is a trade recommendation.

## X Feed

**Route:** `/news/x`. The second tab of **Market News** (MARKETS).

The posts of the X accounts you watch, newest first. Two columns: the posts on the
left, the accounts on the right (below the posts on a phone). Every time is Central,
on a 24-hour clock.

- **One line per post**: the time, **POST** / **RT** / **REPLY**, the first line of
  the text, marks for photos, video or a quoted post, up to two tickers and the
  account. A **NEW** post (arrived in the last minute) has a green edge. A date line
  starts each earlier day; an **amber line** says some posts from one account may be
  missing for a stretch after a pause.
- **Click a line** to open the post under it: the full text (links and @mentions open
  on X), photos (click for full size), a video's picture and **Play on X ↗**, a quoted
  post, the counts, **Posted …** and **Open on X ↗**. Click a **$TICKER** in the text
  to filter the feed by it or to open its **Symbol** page.
- **Filters** (fold them away with the arrow): the group tabs with post counts, a
  search box (`$NVDA` finds posts tagged with that ticker), **All / Posts / Reposts /
  Replies**, and one chip per account. **Most mentioned** lists the tickers in the
  posts shown — click one to filter. **Load older posts** at the bottom (it also loads
  as you scroll near it) reaches back through the whole history.
- **Accounts**: type a **@handle** or an x.com link, optionally a group, and **Add**.
  A new account starts from its next post. Each account shows when it was last
  checked, or its error (**account not found** after repeated misses). The folder
  button moves it to another group, Ungrouped or a **New group…**; **✕** stops
  watching it after you confirm.
- The line at the top reads **Live · checking every 60s**, or **X feed service not
  answering** in red when the service has gone quiet. The interval is set in
  **Settings → Configuration** (the link under the accounts).

**Sending the feed to Discord.** Each new post can also go to a Discord channel, once,
as a link Discord shows as the full post. It is off until you set it up:

1. In Discord, open the channel's **Edit Channel → Integrations → Webhooks → New
   Webhook**, and **Copy Webhook URL**. Treat the URL as a password: anyone who has it
   can post to the channel.
2. On the server, add it to `shared/notifications.json`, inside `"routes"`:
   `"x_feed": {"discord": "<the webhook URL>"}`. The X feed never uses another
   channel's webhook, so with none here nothing is sent.
3. In **Settings → Configuration → X feed → Discord**, turn on **Send to Discord**.
   It sends every account's posts, replies and reposts as shipped; **Groups sent**
   (for example `News`) and **Kinds of post** narrow it. The change applies at the
   next check, with no restart.

The channel gets the same posts the app gets, when it gets them: not an account's
earlier posts when you add it, and not a post more than an hour old (**Oldest post
sent**), so a catch-up after a long pause stays in the app. **Settings → General → X
feed posts → Discord** stops it too.

**On the public site.** `live.neuralstrike.co/x-feed` shows the same list to anyone,
read-only: no filters, no **Load older posts** and no account controls. It shows only
the account groups named in **Settings → Configuration → X feed → Public site** (all
of them as shipped), and never an account's error.

> A post is its author's words, not a verified fact, and nothing here is a trade
> recommendation.

## Sentiment

**Route:** `/sentiment`.

The **Market Regime Console** — market mood and market character on one screen. It
updates on its own about every two minutes whether or not the page is open; press
**Refresh** to force it.

The three cards and the Regime tile use the Desk's own graphics: half dials of
five coloured segments with a needle, and five lit regime panels.

- **Market Sentiment** — a 0–10 composite of market conditions (higher =
  calmer and more supportive: quieter volatility, more call buying, broader gains;
  lower = stress). It is **not** a fear gauge. A dial from **Bearish** to
  **Bullish**: the needle is the **Day** reading, and the **W** and **M** marks on
  the rim are the **Week** (the last 5 sessions' average) and **Month** (the full
  history's average). Under the dial, the **Bias** word with its score and the
  three numbers (*Day 35 · Week 42 · Month 47*); at the foot, the **Position
  size** that goes with the Bias word and a **Model confidence** figure.
- **Market Trend** — the same dial and three horizons for direction, 0–100, where
  50 is neutral. The Day reading carries a five-state label — **Climbing /
  Stalling / Circling / Gliding / Diving** — and a plain-English suggestion.
  Hover the word to see what it means.
- **Signals** — a **Momentum** dial (Falling Fast … Rising Fast: which way the
  score has moved over three sessions, with the change it came from), then
  **Yesterday** and **Change**, the rate-of-change readings and a divergence line.
  Yesterday, Change and the rate-of-change readings compare today's live reading
  with earlier sessions' live readings; they show a dash until a few sessions
  have been recorded, and when the data feed is down the score itself shows a
  dash rather than 0.00. Bias has no dial of its own: it is the Sentiment dial's
  word, and a second dial would always point the same way. A high composite
  means calm, supportive conditions, so *Bullish* describes a supportive
  backdrop — not fear, and not a promise that price will rise.
- **Hover any dial** for its reading in words. A dial with no reading draws no
  needle.
- **Regime** — five panels, one per regime (**Balanced**, **Whipsaw**,
  **Trending**, **Breakout**, **Stressed**), with the one the tape is in lit; the
  light sweeps across all five when the page opens and when the regime changes.
  A lit Trending panel is green when the trend is up, red when it is down and
  grey when no direction is named; the hover gives the direction word
  (*Rallying*, *Retreating*, *Breakdown* and so on, with ▲ or ▼) and a sentence
  on what tends to work in it. **Click the panels** (or the bar under them) to
  open **Regime share, lead and diagnostic tags**, closed by default: the lead
  over the runner-up, the diagnostic tags, and a table ranking all five by share
  with their change since the open. It stays open or closed as you left it.
- **Components** and **Trend Detail** — press and hold either for a full breakdown.
- **Daily Sentiment & Trend** — two intraday graphs over the last five trading days.

> **Before the open and overnight, read the console as partly yesterday's.** The
> Market Trend card and the Regime tile are built from regular-hours data, so
> outside 08:30–15:00 CT they describe the last session, and each says so in its
> corner (for example **AT WED CLOSE**, or **AS OF WED 14:56 CT** on the regime).
> The sentiment score keeps its closing reading until 03:00 CT, then updates again on
> fewer inputs: breadth and put/call
> have no live reading before the open, and VIX1D / VIX9D stop at 15:15 CT, so
> they are left out rather than scored. Until the open it rests mostly on the
> sector moves (thin extended-hours trading), rotation and VIX against its
> 10-day average.

> **A dash in place of a number, or a dial with no needle, means "no usable
> reading", not zero.** Likewise a regime of **Unclear** means the evidence is genuinely weak.
> The app prefers to say nothing over stating a confident wrong number.

> **Read the LEAD figure in the regime footer.** It is the leader's margin over the
> runner-up. A 10-point lead is a real reading; a 0.2-point lead means the headline
> was very nearly a coin toss.

## Bull / Bear Map

**Route:** `/sentiment/bullbear`.

Where the market is strong and weak, as a tree you open one level at a time:
eleven sectors, the GICS sub-industries inside each, then the stocks inside those.

- **A sub-industry has no ETF**, so its row is an equal-weight basket of the stocks
  listed for it, and its eight-digit code sits where a ticker would. Its **Today**
  move is the average of its members' moves. A sub-industry with fewer than two
  usable stocks is left out, and its stocks show under **Not in a scored
  sub-industry**.
- **The page keeps two questions apart.** **Trend** is whether price is genuinely
  rising — the annualised slope of a regression through months of closes, scaled
  by how well the line fits. **vs SPY** is whether it is beating the index. A name
  can do either without the other, and no number here blends them.
- **The quadrant chip** names both at once. **Rising · Leading** is unambiguous
  strength, **Falling · Lagging** unambiguous weakness, **Rising · Lagging** is
  going up more slowly than the index — and **Falling · Leading** is the one
  worth learning. It is falling, just less than the index, which is exactly the
  row a relative-strength-only screen paints as a buy.
- **No reading** means the cascade could not score that row (too short or too
  thin a price series). It is an absence, not a neutral verdict.
- **The headline is a count, not a verdict.** "5 of 11 sectors rising and
  leading" describes the rows on screen. There is deliberately no risk-on /
  risk-off call here — **Sector Rotation** owns that read.
- **The chips under the headline** are the full distribution. All four quadrants
  stay on screen even at zero, because an empty trap bucket is itself worth
  knowing. A fifth **No reading** chip appears only when something is unscored.
- **Breadth** is the share of a group's members confirming its move. A sector
  rising on a quarter of its constituents is a fragile advance and the bar turns
  red to say so. **Stock rows have no bar** — a stock has no members — and a dash
  means no reading at all, which is not the same as 0%.
- **Two clocks, and they date different things.** Trend, vs SPY and Breadth come
  from **last night's** cascade; momentum needs months of history, so there is no
  intraday version of them. Only **Today** is live, refreshed every ~30 seconds
  from one batched quote call **whenever the market is open — including the
  extended-hours and curb sessions, not just the regular one**. Once the tape is
  genuinely closed it throttles to about once every 5 minutes, which costs
  nothing, because closed quotes do not move. If the quote line reports quotes
  unavailable, only the Today column is affected — the scores below it are fine.
- **Click a sector** to build its sub-industries, **a sub-industry** to build its
  stocks. Nothing below the sector level is loaded until you ask for it, and
  more than one can be open at a time.
- **Refresh** re-pulls the quotes and republishes the map.

## Sector & Industry

**Route:** `/sentiment/sectors`.

A heat grid for the eleven S&P sectors, each expandable into its industries.

- **Day / Week / Month** are filled tiles, not plain numbers. **The colour is the
  size of the move as well as its direction**, so the shape of the day is visible
  before you read a single figure.
- **Each column is judged against itself.** Day is compared to the day's own
  spread, Week to the week's, Month to the month's — so a strong day still looks
  strong inside a quiet month.
- **Small moves deliberately stay dark.** Under ±0.50% (Day), ±1.00% (Week) or
  ±1.50% (Month) a tile reads flat, so only moves worth noticing light up.
- **Click Day, Week or Month to sort by it**; click again to reverse. The
  **RANK n OF 11** line under each sector name follows whichever column you sorted
  by.
- **Click a row**, or use **Expand all** / **Collapse**, to see industries. They
  render as the same tiles on a shorter row.
- **P/C** (put/call) stays a plain number, tinted amber above 1.5. It is a ratio
  rather than a return, so it gets no tile.
- A line above the grid gives the **regime word** with the
  **cyclical-versus-defensive** spread behind it, and — because the grid itself is
  unweighted — the percentage of sectors green, the cap-weighted move and a 0–10
  score.
- **Rotation quadrants live on the RRG and Sector Rotation tabs**, not here.

## Sector Rotation

**Route:** `/sentiment/rotation`.

Which sectors money is rotating into and out of, measured against SPY.

- A **verdict strip**: the regime in one word (Risk-on / Risk-off), a plain sentence
  saying what it means, and a **diverging gauge** putting the cyclical-versus-defensive
  spread on a −3 to +3 scale. The bar runs from zero out to the reading — left of
  centre is risk-off, right is risk-on — with both **±1.50 triggers** ticked, so you
  can see at a glance whether the signal has cleared its threshold or is sitting on it.
- Beside it the spread itself, and a line telling you whether it **just** cleared the
  trigger (a fresh signal) or is **well past** it (entrenched).
- A **flow band** showing where the index's weight is moving. Each sector is a block
  whose **width is its S&P 500 weight**, so the picture answers "how much of the market
  is actually rotating?" rather than "how many sectors are". The red side is rotating
  out, the green side in, with both totals and sector counts underneath.
- **Four quadrant panels** — Improving, Leading, Lagging, Weakening — each showing its
  share of the index and one card per sector with **RS-Mom** (momentum) and a weight
  bar. All bars share one scale, so a long bar always means a heavy sector.

The quadrant map table and the Rotating From / Into lists were replaced by the band and
the panels, which carry the same sectors plus the weight the table never showed. The
**RRG** tab has the RS-Ratio detail. This page refreshes **only when you press Refresh**.

## RRG

**Route:** `/sentiment/rrg`.

The same rotation data drawn as a Relative Rotation Graph: every sector plotted on
strength (left–right, RS-Ratio) against momentum (up–down, RS-Mom), with the crosshair
at 100/100 — the S&P itself.

- The four quadrants are **tinted**, so a sector's position tells you its state without
  a colour key: top-right **Leading**, bottom-right **Weakening**, bottom-left
  **Lagging**, top-left **Improving**. Sectors tend to rotate clockwise.
- **Dot size is the sector's S&P 500 weight, by area.** This is the part worth having:
  a heavyweight sliding into Lagging is a market event, a 2% sector doing the same is
  not, and on this plot you can see which is which.
- **Each trail is that sector's last five readings**, drawn as a smooth curve that thins
  and fades toward the oldest, so it points the direction of travel.
- Markers are labelled with the **sector name**, not the ETF ticker.
- A **tinted strip** above the plot repeats the Risk-on / Risk-off verdict and the
  numbers behind it.

Refresh-only, like Sector Rotation.

## Momentum

**Route:** `/sentiment/momentum`.

A momentum screen across three levels — sectors, the 163 GICS sub-industries, and
several hundred stocks. A sub-industry has no ETF, so it is scored as an equal-weight
basket of the stocks listed for it. **Recomputed once nightly at 16:20 CT**, not live,
because it is built on daily bars.

The page reads as **five numbered steps**, top to bottom.

1. **Is momentum worth trading today?** All three states are shown side by side with the
   live one enlarged, so you can see what today *isn't* as well as what it is.
   *Favorable* means trending conditions; *Neutral* means chop; **Suppressed** means
   momentum-crash risk. Each card ends with what to do about it. Underneath,
   **dispersion** as a percentile — low dispersion means everything is moving together,
   so a relative-strength screen has little to separate.
2. **Three levels, and where they agree.** How many names in each universe are in their
   own top quartile, plus the **stocks whose sub-industry and sector both confirm** — the
   highest-conviction rows on the page. The green panel gives the count *and lists every
   one of them by rank*. Click a ticker to decompose it in step 4; because these are
   stocks, that also switches the dropdown to Stocks. Hover a ticker for its sector and
   sub-industry.
3. **Where the names sit** — the four quadrants as counts, with the strongest names in
   each and **+N more** opening the full membership of that quadrant. This is where you
   get the list of what is Leading, Improving, Weakening or Lagging.
4. **What a score is made of** — **click any name** in section 3, or any leaderboard row,
   and it is decomposed here into its five z-scores, as bars either side of a centre line
   (the universe average). With nothing selected it shows the current leader; **Top
   ranked** returns to it.
5. **Rank over recent sessions** — steady climbers beat one-day pops. A short line means
   that name has fewer stored sessions, not a shorter trend.

Then **limits** cards spelling out what this page cannot tell you, and a footer counting
**excluded** symbols, so a delisted or renamed ticker becomes visible instead of
silently vanishing.

**Full leaderboard** at the bottom is collapsed — open it for the ranked top/bottom-15
table with every component column. Use the dropdown to switch between
**Sub-industries** and **Stocks**.

---

# STRATEGY — what should I trade?

**Strategy Tools** model legs you bring; the **Options** group works through
signals the app finds; and **Trade Analyzer** judges a single stock.

## Calculator

**Route:** `/options/calculator`.

An options P/L calculator for **any multi-leg structure**, with a price/time matrix.
The shared **entry panel** runs across the top — symbol, strategy, expiry strip, and
the option chain beside the legs — with the results (six metric cards over the P/L
matrix) below it.

**The entry panel (shared with the Simulator).** Across the top of the page:

- **Symbol** — type a ticker and press **Enter** or tab out. A full-screen wait
  overlay shows while the chain loads; the status line under the page header reads
  **AWAITING SYMBOL** → **LOADING CHAIN** → **CHAIN LOADED · SYM**, and the line
  beside the **Load** button reports how many strikes and expiries arrived.
  **Load** re-pulls the same symbol for fresh quotes. There is no Fetch Premiums,
  IV Update or Calculate button: once the chain lands the strategy's legs are laid on real
  strikes, every leg is priced from the chain, the volatility is implied from
  those prices (the way ThinkorSwim does), and the cards and matrix follow.
- **Strategy** — a cascading menu of templates: **Single** (long/short call/put),
  **Credit spread** and **Debit spread** (call/put), **Straddle** and **Strangle**
  (long/short), **Condor** (iron, all-call,
  all-put), **Butterfly** (call, put, iron), **Calendar** and **Diagonal** (call/put),
  **Backspread** (call/put: sell one, buy two further out),
  and **Stock + options** (**covered call**, **protective put**, **collar** — the
  three that need shares; see the note below). Tag chips beside it say whether the
  structure takes in a **credit** or costs a **debit**, how many legs it has, and
  its lean; only the credit/debit chip is coloured. A one-line description of what
  the trade is betting on sits under the panel.
- **Expiry strip** — one button for **every** expiration the symbol lists (TSLA
  runs out past two years), with its days to go. Strikes for the nearest two load
  with the symbol; clicking any other shows **Loading strikes for …** while that one
  expiration is fetched (about a second), then moves **every option leg** to that
  date (a **stock** leg is skipped — shares do not expire) and points the chain at
  it. The status line says how many expirations have strikes loaded so far.
- **The chain** (left half) — the **complete** chain for the selected expiration:
  every strike, calls on the left, strikes in the middle, puts on the right, in a
  box that scrolls and opens **centred on spot** (it re-centres on every load and
  expiry change). The at-the-money strike is gold and in-the-money cells are
  shaded. The call side reads **Delta · OI · Volume · Bid · Ask** towards the
  strike and the put side mirrors it, so Bid and Ask always sit beside the strike.
  **Click a Bid to SELL, an Ask to BUY.** The click **moves** the leg you already
  have on that side and type — a put Bid moves your short put to that strike and
  expiration, keeping its quantity — and adds a new leg only when there is none. It
  is priced at the contract's **mark** whichever you click — the side only decides buy or sell,
  so the page does not look worse by the full bid/ask spread. **Columns** adds
  Mark, IV, Gamma, Theta or Vega (Bid and Ask cannot be removed — they are what you
  click) and remembers the choice.
- **Legs** (right half) — one row per leg: **BUY/SELL** and **CALL/PUT** (and
  **STOCK**) flip with one click; **Qty**; **Expiry**; **Strike**, a dropdown of the
  real strikes that opens on the current one, stepped one strike with **‹ ›**;
  **Price**, with a **Bid / Mark / Ask** dropdown beside it choosing which side of
  the quote the leg is priced at (Mark to start);
  and the leg's **Delta** from the chain. Changing a leg's strike, expiry or type
  re-prices it from the chain — **unless you typed its price**, which then stays
  until you press the **↺** beside it. Each leg keeps its **own expiry** (so
  calendars and diagonals price each leg on its own clock) and its own quantity (so
  a 1-2-1 butterfly body trades at 2×). **Add leg**, **Reset to template**, and a
  remove ✕ that locks at the last leg.
- **Rate my trade** (in the page header beside **Expected move**, available once a
  chain is loaded and every leg has a strike) grades the legs with the **Strategy Finder's own scorer
  and Go/No-Go checklist** and opens a window:
  - **One word.** **BUY** when the grade is Strong or Good and the checklist is
    clear; **CAUTION** when a Strong or Good trade has cautions (or checks that
    could not run), or a Marginal trade has a clear checklist; **PASS** for
    anything Weak, anything **blocked**, or a Marginal trade with cautions.
  - **The grade and score** (Strong / Good / Marginal / Weak, 0–100) and the
    **reasons**: failed quality gates, the checklist's blocks and cautions, a note
    when premium is cheaper than the scanners allow selling, and a note when the
    legs match no template ("a custom structure — judged against the debit bars").
  - **The Trade detail panel** the scanner shows — contract, credit or debit, max
    loss, breakeven, probability, the checklist, Greeks, implied volatility and the
    score factors.
  The trade is rated at **the prices on your legs** and one structure's worth of
  contracts (a 10-lot rates the same as a 1-lot). It costs a few Schwab calls per
  click (a year of price history, the IV analysis, the earnings lookup) and nothing
  otherwise. If no answer comes within 30 seconds the window says so. ⚠ The word is
  a rule over the grade and the checklist, **not fitted to past outcomes**.
- Under the legs, a strip keeps a running **leg count**, **net premium** and **max
  loss**. A **dash** there means *not known yet* rather than zero — max loss is blank
  when the loss has no bound (a naked call), cannot be settled on one date, or the
  position holds **shares** (the cards give the real figure). **Delta** shows a dash
  whenever the chain carries no Greeks, which is normal outside regular hours.

**Pricing assumptions** (a collapsed row under the panel): **Price**, **IV %**,
**Rate %**, **IV Δ %**, **Contracts** and **Strikes** (how many real chain strikes
either side of spot the matrix spans, default 24). Editing any of them re-prices.
IV is re-implied from the chain on every load, so a typed IV lasts until the next
one.

**Stock legs (covered call, protective put, collar).** Set a leg's Type to
**stock** and it becomes shares rather than a contract:

- **Qty** counts **lots** of 100 shares — one lot is 100 shares, which is what one
  option contract covers. ⚠ Typing 100 builds a 10,000-share position and
  multiplies every figure by a hundred.
- **Price** is what you **paid** per share. Blank means "today's price" and the page
  fills it; a value you typed is never overwritten, which is the point when you are
  pricing a call against shares you already hold.
- **Strike** and **Expiry** show a dash and are disabled — shares have neither.
- ⚠ **Max risk is the stock going to zero**, and the cards now scan that far, which
  is also what shows a **protective put** or **collar** capping it.
- ⚠ **Analysis only.** The Simulator and Rescue's ad-hoc form do not offer these:
  the Simulator prices from the option chain and cannot value a share, and Rescue
  books trades into a paper account that tracks shares separately. Nothing on the
  Calculator places a trade regardless.
- ⚠ Elsewhere in the app "covered call" means the **option leg alone** (the paper
  book tracks the shares separately). Here it is the whole position — the
  **100 SHARES** chip is what tells you which.

**Outputs (a moment after you stop editing):**

- **Six metric cards**, always in this order: **Entry credit/debit** (with the
  position size beneath it), **Max risk**, **Max return**, **Return on risk** (with a
  per-day figure), **Breakeven(s)** (with the first crossing's distance from spot),
  and **Probability of profit**. The credit-spread/iron-condor and single-leg metrics
  use the exact closed-form formulas; **butterflies, calendars, and other structures**
  are measured numerically off the value-at-expiration curve (max profit/loss + every
  break-even crossing). A card reads **Unlimited** where there genuinely is no cap —
  a long call's upside, a naked call's risk — and a **dash** where there is no
  reading at all, never a misleading `$0`.
- A **P/L matrix** — rows are real chain strikes around spot, columns are evaluation
  dates running from **Now** (the trade's current mark-to-market) to **Exp** (the
  payoff at expiration). Each cell shows the dollar P/L and a percentage, shaded
  green (profit) to red (loss). Your spot row is picked out in amber and scrolled
  into view.
- **What the percentage is a percentage of is written in the column heading.**
  **% MAX** means a share of the most the structure can make; **% COST** means a
  share of what you paid, and appears when the payoff has no cap to measure against;
  a plain **%** over dashes means neither applies. (It used to be a share of the
  premium received — for a credit spread that is the same number, because the credit
  *is* the maximum return.)

If you arrived here via the **Calculator** button on a signal's detail panel, the form is
pre-filled and priced once the chain loads. The Calculator, the Simulator and the Expected Move work on **one shared position** — the same symbol, strategy, legs and selected expiration. Whichever page you edited last is what the others open with, so there is nothing to copy between them. The Expected Move shares the symbol, the expiration and the strikes (see [Expected Move](#expected-move)).
Open the Simulator after building a trade here and it is already loaded; change it
there and the Calculator shows the change. Your IV, rate and contracts stay on this
page. Loading a **different** symbol clears
the cards and matrix — they belonged to the old symbol; **Load** on the **same**
one keeps them.

## Simulator

**Route:** `/options/simulator`.

Re-prices a **multi-leg** option position under different scenarios using
Black-Scholes. The top of the page is the same **entry panel** as the Calculator:
type a **Symbol** and press Enter or tab out (**Load** re-pulls it), pick a
**Strategy** (the same template menu — singles, verticals, straddles and strangles,
condors, butterflies, calendars/diagonals and backspreads; the three stock
structures are not offered here), and build the
legs. **Click a Bid in the chain to SELL, an Ask to BUY** (the click moves the leg
already on that side, or adds one), and
use the **expiry strip** to move every leg to one date. Each leg is a row with
**BUY/SELL** and **CALL/PUT** toggles, **Qty**, **Expiry**, a **Strike** dropdown
(**‹ ›** step it) and its **Delta** from the chain — there is no price
box, because the Simulator prices every leg from volatility itself. **Add leg**, and a
remove ✕ that locks at the last leg (a position with no legs has nothing to simulate).
Every tab below operates on the **netted** position (all legs summed).

**Position tiles.** Under the panel, six tiles state the position without any
hovering: **Entry credit** (or **Entry debit**), **Max profit**, **Max loss**,
**Breakeven(s)**, **Delta** (as shares — "moves like 145 shares long") and **Theta
per day**. The entry is the model price at today's spot, not a market fill. Max
profit, max loss and breakevens are the **expiration** payoff; when the legs expire
on different dates they read "—" with that reason, because a single-date payoff
would get a calendar's back leg wrong. A tile that has nothing to show says why
("pick a strike for every leg", "waiting for a price") rather than showing a zero.

**Warnings.** An **Edited** chip appears when the legs no longer match the strategy
you picked (resizing every leg together does not count). A warning line appears when
a short leg expires after a long one ("From Sep 18 it is no longer covered") or when
more calls are sold than bought (losses unlimited if the price rises).

Three tabs, in this order:

- **Price & Time** (opens first) — a **Price change** slider (an instant price
  overlay) and a **Time passed** slider that fast-forwards from now. Time passed runs
  only as far as your position's last expiry (in quarter days when it is three days or
  less away), and **Now / Halfway / Expiry** buttons jump straight there. A line under
  the sliders reads the result, e.g. *"At 386.00 on Sep 28: profit $8,240"*. Each leg
  decays on its **own** clock, so a **calendar's** back leg correctly keeps its time
  value while the front leg expires.
- **Volatility** — a **Volatility multiplier** slider and a table comparing the
  position at today's volatility and at the multiplied volatility: position value,
  delta, gamma, theta per day and vega per volatility point, with the change. A line
  above states the result, e.g. *"If volatility rises 50%, this position loses
  $1,050."*
- **History** — re-prices the position along the underlying's recent real price
  path and shows six stacked panels: **Price**, the position's own **Profit / loss**
  (green above zero, red below — measured from the first bar, as if opened then),
  then **Delta, Gamma, Theta per day, Vega**. The axis shows real dates, and times
  are **Central** — a session's first bar reads 08:30. Drag the **scrub slider** to
  step through the bars; the line beside it states that bar's time, price, profit or
  loss and delta. It starts on the latest bar. A **Look-back** dropdown controls how
  far back the path runs (Auto by DTE, or fixed windows).

All Simulator figures are for the **whole position** (every contract, times 100),
the same basis a broker shows.

**One position with the Calculator.** The Simulator opens with the Calculator's
symbol, strategy and legs, and any change you make here is what the Calculator shows
next — there are no copy buttons. A position that holds **shares** (a covered call,
protective put or collar) is shown with its option legs only: a note says the shares
are not simulated, and they stay in the position when you edit it here. The sliders
and the open tab stay with this page.

## Expected Move

**Route:** `/options/expected-move` — the third **Strategy Tools** tab, beside the
Calculator and the Simulator.

Charts a symbol's recent price action with a forward **expected-move cone** out to
an option's expiration.

**Inputs:** **Symbol**, **Expiry** (a dropdown of the symbol's listed expirations,
each with its days to expiry), an optional **Strike** with a put/call toggle, and a
**Look-back** dropdown (Auto ≈ 3× DTE, or 1mo / 3mo / 6mo / 1y). Picking an expiry
draws the chart; **Draw** draws it again.

**The chart** is a daily candlestick (on **Auto**, with the expiry two days away or
less, 30-minute candles over the last three days) with:

- **Upper/lower expected-move** lines (green above, red below) fanning out to
  expiration.
- **Leg strike lines** if you provided strikes (short = solid, long = dashed;
  put = red, call = blue), each labeled.
- A price crosshair and a date-aware tooltip. Non-trading days are collapsed so
  there are no blank weekend gaps.

**Range forecast (shadow).** For SPY, QQQ and SPX, during the session, a few lines
sit between the summary and the chart:

```
Range forecast (shadow) · SPX · from bars closed by 10:05 Central
Next 30 minutes: 9.40 points likely (6.10 to 14.80) · the volatility index implies 10.90 (+15.96%)
Next 60 minutes: 13.20 points likely (8.60 to 20.50) · the volatility index implies 15.00 (+13.64%)
Rest of session: 31.50 points likely (20.40 to 49.00) · the volatility index implies 34.10 (+8.25%)
```

The first figure is the likely distance from the high to the low of that stretch;
the brackets are the likely low and high (the real range should land inside them
about four times in five). The last figure is what the volatility index implies for
the same stretch, and the percentage is how much more (or less) that is than the
forecast. It is remade every 15 minutes from about 09:05 to 13:50 Central and is not
made on a half day. It says how far, never which way, it is still under test, and
nothing in the app uses it. The app's own page shows it; the website's does not.

**It shares the Calculator's position.** The page opens on the symbol,
expiration and strikes the Calculator and the Simulator were last showing, and
draws every leg's strike. What you change here is what they open with next:

- a new **symbol** — they open on it with their own template's strikes, keeping
  the strategy;
- a new **expiry** — the legs move to it, and the Calculator re-prices them from
  that expiration's chain (a calendar's far leg and any share legs stay put);
- a **strike** you pick — becomes a one-leg position, a short put or short call
  at that strike, priced from the chain.

The strike the page pre-selects nearest the price is a convenience and is not
shared, and the **Look-back** is this page's own.

The **Expected Move** button on a signal row opens it in a new browser tab,
pre-filled and drawn, and that trade becomes the shared position too.

## Option Signals

**Route:** `/options/scanner`.

The Option Signals screen continuously scans the watchlist for option trades (credit
spreads, the other structures each scan can build, and single calls and puts) and
lists them in a two-pane layout.

**Left pane — the signal list:**

- A **Run scan** button in the page header (forces a refresh) and a status line
  ("N live signals · auto-scans every 15 min").
- Three tabs: **0-DTE**, **Swing** and **Directional**. Directional lists
  single-leg long and short calls and puts, scored on a *different* scale from the
  credit-spread tabs — do not compare their numbers. A **bought** call or put is
  listed only when its grade is **Good** or **Strong**. A sold call or put is
  also listed at Marginal, because they rarely grade higher.
- On **0-DTE** and **Swing**, one table holding the credit spreads and the
  **other structures** together, with a tick box per family above it (see
  *Other structures*, below).
- A table of candidate signals, the same columns on all three tabs: **Symbol**,
  **Strategy**, **Bias**, **Legs** (`S 145.00P / L 140.00P`: `S` is sold, `L` is
  bought), **Expiry** (the full date with its days to expiry, `2026-10-16 (8)`),
  **DTE**, **Debit/Credit**, **Max profit**, **Max loss**, **R:R** (reward to risk,
  as a ratio), **PoP** (probability of profit), **Breakeven**, **Vol Rank**, a
  color-coded **Score** chip and a **Grade** (Strong, Good, Marginal or Weak, in words). Every dollar figure
  is for **one contract**: a credit spread taking in 0.60 a share reads
  *+60.00 credit*, a debit spread *-180.00 debit*.
- A **Checks** column — the go / no-go checklist's verdict for that row, in one
  chip (see below).
- An **Only clear** switch at the right of the status line.
- A **Why no trade?** button left of **Run scan**, which explains where each
  symbol stopped rather than changing what the table shows (see below).
- Brand-new signals get a **new** badge beside the symbol.
- Each tab shows **100 rows a page**; the footer's arrows move through the day's
  list, and clicking a column header sorts the whole day, not the page you are on.

**Right pane — the detail panel:** click any row to see its full breakdown
(credit, max loss, DTE, delta, theta, IV rank, and more) — with the full
checklist at the top.

### Copying a trade to ThinkorSwim

The contract card at the top of the detail panel has a **Copy ThinkorSwim
order** button — on every page that shows the panel, such as the Option Signals screen,
Captured Signals and the Paper Ledger. It puts a *first triggers OCO* bracket on
the clipboard; for a debit vertical:

```
BUY +1 VERTICAL SPX 100 (Weeklys) 30 OCT 26 5800/5810 CALL @1.50 LMT [TO OPEN/TO OPEN]
SELL -1 VERTICAL SPX 100 (Weeklys) 30 OCT 26 5800/5810 CALL @TRG+70.00% LMT GTC TRG BY #1 OCO [TO CLOSE/TO CLOSE]
SELL -1 VERTICAL SPX 100 (Weeklys) 30 OCT 26 5800/5810 CALL STP TRG-50.00% MARK GTC TRG BY #1 OCO [TO CLOSE/TO CLOSE]
```

In ThinkorSwim, open **Trade → Order Entry Tools → Paste order from clipboard**,
check the ticket, and send it there. This button places nothing; a posted trade
idea can also be sent to the account from the app itself (next section).

- **The opening order** is a DAY limit at the price the panel shows (the debit
  paid or the credit received, per share, for one spread: a position several
  lots deep is priced per lot).
- **The two exits are GTC** (good till cancelled), so the target and the stop
  keep working after the day the trade opens. **Exits last** under Settings →
  Configuration → ThinkorSwim order sets them to DAY instead.
- **The profit target** is a percentage of the fill, so ThinkorSwim prices it
  from what you actually paid. A trade bought for a **debit** takes profit at
  **+70%** (1.7 times the debit); a trade sold for a **credit** buys back at
  **half the credit** (−50%).
- **The stop is fixed off the trade price** (`STP TRG`): a **debit** trade
  stops out **50% below** the price paid, a **credit** trade where it costs
  **double the credit** (+100%). It never moves, so a trade that has already
  gone against you when you paste it still stops at its own level, not at a
  percentage of where the mark is now.
- Change the percentages, the default size of 1, and **Stop** (fixed or
  trailing) under **Settings → Configuration → ThinkorSwim order**; a change
  applies on the next click. **Trailing** writes a trailing stop instead
  (`TRSTP MARK-50.00% MARK`), a percentage from the **mark** that follows it
  your way; it was the default from 2026-11-12 to 2026-12-19, and was dropped
  because pasted after a move against the trade it sat that far below the
  mark, not below the trade price.
- **Checked in ThinkorSwim**: the fixed stop on 2026-10-28, the trailing stop
  on 2026-11-12 (a single call and a put vertical).
- **Every option structure gets the button**: a single call or put, verticals,
  straddles, strangles, calendars, diagonals (far month listed first),
  butterflies, condors, iron condors and iron butterflies (which ThinkorSwim
  takes as an IRON CONDOR with equal short strikes). Anything else that is all
  options — a ratio, a backspread, a broken-wing butterfly — is written as a
  ThinkorSwim **CUSTOM** order (`BUY +1 -1/2 CUSTOM …`). Each of these pasted
  correctly into ThinkorSwim on 2026-10-28.
- **A covered call** copies the opening order only (`BUY +100 COVERED …`): a
  percentage of a price that is mostly the shares is no target or stop. A
  **protective put** or a **collar** gets no button.
- An expiration that is not the monthly (third-Friday) one is tagged
  **(Weeklys)**, as ThinkorSwim names it. The order is only as good as what the
  panel shows: check the price, the expiration and the strikes in the ticket
  before sending. A price may need rounding to the option's tick size.
- The button is not on the public site.

### Sending a live order (Send Live Order)

A trade can be sent to your Schwab account as a real order, which then shows in
ThinkorSwim like any other. This covers a **single call or put**, a **vertical**,
an **iron condor**, a **straddle**, a **strangle**, a **butterfly**, a **condor**,
a **calendar**, a **diagonal**, and other all-option combinations (sent as a
custom order). It is not offered for a position that holds shares (a covered
call), for one that sells more calls than it buys (its loss has no limit), for a
calendar that sells the far month, or for an expired leg.
It is off until you turn it on by hand: set `mode` in
`config/local/live_orders.toml` on the box (`off`, `preview` to let Schwab check
orders without placing any, `live` to send). **Settings → Configuration → Live
orders** shows the switch, when the code is asked and the two ceilings, but does
not change them: anything a signed-in browser could change there would get
round the authenticator code Send asks for.

**Where it starts.**

- Every **Trade detail** panel (Option Signals, Swing, Captured Signals, Paper
  Ledger, Calculator) has a **Send Live Order** button under **Copy ThinkorSwim
  order**, for the same trade.
- When an idea posts and is booked to the Paper Ledger, a banner appears under the
  page header: *New trade idea: …* with **Open order ticket** and **Dismiss**. Either
  button closes the banner; to open the ticket again, use **Send Live Order** on the
  idea's Paper Ledger row. It is in the app only (never Telegram or Discord), and it goes away after 30 minutes
  (*No banner for an idea older than*).

**The ticket** opens as a window over the page you are on, so the trade stays in
view behind it. The ✕ or Esc closes it. A click outside does not while you are
filling it in, so a half-filled ticket survives a stray click; once Schwab has
answered the send, a click outside closes it too. Closing it does not cancel an order
already sent: **Today's live orders** still lists it. (The same ticket is also a
page at `/send-order`.) It re-prices the trade's legs from a fresh chain and
shows the live mid beside the price the idea posted at (for a trade idea) or the
price the panel showed (for anything else), with a warning when it has moved more
than 10%. A ticket opened from a panel is held until the app restarts; after a
restart, open it again from the panel. Fill in three boxes:

- **Limit**: opens at the live mid, on the option's price step.
- **Contracts**: opens at the most contracts whose maximum loss is at most **$1,000**
  (*Open the box at up to this much risk*), or 1 when one contract risks more. You can type any size; past
  $1,000 the risk line turns the warning colour. An order over **50 contracts** or
  **$5,000** of risk is refused.
- **Account**: **Trading account** (the default) or **IRA**. The page shows the
  name only, never the account number.

Under them: the maximum loss and profit for that size, and what happens to the exits.
**The order opens the trade only** (since 2026-12-19): no stop and no take-profit go
with it. Once it fills, the exits are priced off the **fill**, not the limit, with the
*ThinkorSwim order* percentages, and you enter them in ThinkorSwim yourself (see
*After the fill* below). The ticket's ThinkorSwim paste text is the opening line
alone, to match. (Settings → Configuration → Live orders → *Send the exits with the
order* puts back the old way: the take-profit, and a single option's fixed stop,
ride on the order, priced off the limit; Schwab refuses a stop on a spread.) For a
**calendar or diagonal** the
maximum loss is read at the near expiry (the far leg counted at what it is worth in
the money then, the least it can be worth), and the profit line says *Max profit
depends on the far leg's volatility at the near expiry*: no fixed number exists.

**Sending it.**

1. **Preview**: Schwab checks the order and places nothing. Its answer (and any
   warnings) shows under *Schwab's answer*. A preview is good for **2 minutes**;
   changing the limit, the size or the account drops it.
2. **Send order**: when the preview passes, in **live** mode, in the regular
   session (08:30–15:00 CT), the last confirmation opens **by itself**: the size,
   the trade, the limit and the account, Schwab's preview warnings, and *This
   places a real order*. **Send order** places it; **Cancel** closes it without
   sending; press **Preview** again to get it back. The first send of each day in each browser asks for your
   **authenticator code** first (another device, or a new sign-in, asks for its
   own). Outside live mode or the session nothing opens, and the page says why.
3. The page follows the order (*Sent to Schwab: order …*, with Schwab's status)
   every 5 seconds until it is filled, cancelled or rejected.

If Schwab's answer never comes back, the order is **not sent again**: the page says
*No answer from Schwab*, and the app looks for it in the account's orders and
reports what it finds.

**Cancelling it.** While the opening order is still working, the ticket shows
**Cancel order**. After a confirmation, the app first asks Schwab whether the order
can still be cancelled, and cancels it only if so. This works whenever live orders
are not `off`, so switching `live` back to `preview` still lets you pull an order.
Once the opening order has filled, its exits are entered and managed in ThinkorSwim.

**After the fill.** The app reads every sent order every **5 seconds** until it is
filled, cancelled or rejected, whether or not the ticket is open. When it fills:

1. The Portfolio page is rebuilt at once, so the new position shows without waiting
   for the next refresh.
2. Every page of the app shows an **Order filled** banner under the header (the
   trade, the contracts, the fill price, the account and the time), and the **Exit
   orders** window opens by itself, once per new fill. The ticket that sent the
   order closes as it opens, so one Esc or one click outside clears the screen.
3. The window holds three **Copy** buttons, **Copy stop**, **Copy limit, profit** and
   **Copy both** (the two lines in one copy), each with its ThinkorSwim text under it:
   the **take-profit**, a limit at the *ThinkorSwim order* target from the fill (a
   debit: 70% above it; a credit: 50% below it), and the **stop**, a stop at the
   stop percentage from the fill (50% below a debit, 100% above a credit), a price
   that never moves (`STP 1.20 MARK`), or with **Stop** set to trailing, a
   trailing stop off the mark. Both are GTC unless **Exits last**
   says DAY. Paste each with *Order Entry Tools → Paste order from clipboard*.
4. **The two orders are not linked.** Make them one-cancels-the-other in
   ThinkorSwim, or cancel the one left when the other fills: a stop left working
   after the take-profit fills could open a new position.

If Schwab does not say what the order filled at, the window says so and prices
the exits off the order's limit. **Dismiss** clears the banner, with every
fill it counts, and opens nothing; **Exit orders** opens the window and clears the
banner the same way; the next new fill brings it back. To copy an
older fill's exits, use the **Exits** button on its Portfolio row. The banner
leaves on its own after 8 hours (*No banner for a fill older than*).

⚠ These two lines (a closing limit at a price, and a closing stop on its own) are
the bracket's closing lines without its trigger; the `STP 1.20 MARK` fixed-stop
line has not been pasted into ThinkorSwim yet. Check the first one you paste.

**Today's live orders** (the ticket's *Today's live orders* button, or `/live-orders`)
lists every order the app sent since midnight Central: the time, the account by
name, the structure, the size and limit, and Schwab's status, refreshed every few
seconds while one is still working. Each working order has its own **Cancel order**.

A **covered call** is not sent from the app (the operator's choice, 2026-11-05: its
risk is the whole stock): use the paste text.

### Using the checklist to pick a trade

Every candidate row carries a **Checks** chip: the nine things worth knowing about
that trade, boiled down to a few words.

| Chip | What it means | What to do |
| --- | --- | --- |
| **Clear · 7 of 9** | Nothing on the list wants your attention. The count is how many of this trade's lines reached a verdict: nine applied, and two had nothing to judge (grey lines such as *No earnings coverage*) | Read on |
| **2 cautions** | Two checks want you to look | Click the row and read which |
| **Blocked** | The Paper Ledger would refuse this trade, and the chip says why in short (*Blocked · symbol full*) | Lower the quantity, or pick another name or expiration |
| **Partly checked** | Something the checks read has not loaded, so the verdict is incomplete | Wait a moment, or check **System Status** |
| **—** | The checks have not run on this page yet | Wait a moment |

A caution outranks an incomplete reading: a row showing *2 cautions* may still have
a line the checks could not finish, and clicking the row shows which.

**Hover a chip** and it tells you what it could not fit in the cell: *Blocked*,
*Clear* and *Partly checked* give their full wording, and a **caution chip names
the cautions themselves** — *Short 200 call is 0.5 expected moves from the price ·
Price below the gamma flip — moves can accelerate* — up to three of them, then *…*
The column does not sort: its words would sort alphabetically, which says nothing
about how clear a trade is.

**Click the row** and the detail panel lists all nine, each with a line of its own
— *Earnings Nov 19, before expiry*, *Bid-ask round trip 18% of the credit*, *Short
145 put is 0.7 expected moves from the price*. Two rules are worth knowing:

- **A check that does not apply is left out, not shown as passing.** A long call
  has no short strike, so it gets no expected-move or wall line at all, and its
  count is out of fewer than nine (*Clear · 3 of 4*).
- **Only the paper-book line can be red.** Everything the app treats as a hard
  rule was applied before the row reached the table; the rest are judgment, which
  is why they are amber and never a refusal.

**Only clear** hides every row that is not fully clear — blocks, cautions, and
anything the checks could not finish, including a row whose paper-book fit was
never checked. The tab counts follow it (*Swing (3 of 40)*), and when it empties a
table the table says which happened: *No row is fully clear — 40 hidden by Only
clear.*, or, when a feed has not loaded, *Every row is only partly checked — a
feed the checks read hasn't loaded. Turn off Only clear to see all 40.* Switching
it on and off re-filters what is already on screen; nothing is re-scanned.

The checks refresh themselves: whenever the paper ledger, the market regime or the
overnight calibration changes, and otherwise every five minutes against the
Opportunity Board. **A refresh never re-runs the scan** — the prices on the row are
the scan's. While a refresh is in flight the panel says *Checking…* rather than
showing a stale verdict, and if the row you have open drops out of the day's scan
the checklist says *This signal is no longer in today's scan — the details below are
as it last read* and stops judging it. Click another row to start again.

**The action buttons** sit at the foot of the detail panel and act on the row you
clicked (also see *Cross-page actions* below):

- **Expected Move** — open the Expected Move chart for this trade in a new tab.
- **Calculator** — open the P/L Calculator pre-filled with this trade.
- **Paper trade** — create a paper trade from this signal, if it fits the
  Paper Ledger's risk limits. The box shows each limit in green or red for the
  quantity you type before you send, and a message a moment later says whether it
  opened (see *Risk limits on new trades* under **Paper Ledger**). The button is
  hidden on a row that cannot be booked: a dropped signal, a naked short, or a
  structure the ledger does not record.

The list re-scans itself every 15 minutes between 08:00 and 15:15 CT on trading
days, starting two minutes after each quarter hour (9:02, 9:17, 9:32, 9:47); you
rarely need to press **Run scan**. **Signals are listed only from scans that finish
in the regular session (08:30–15:00 CT).** The runs before the open and after the
close leave all three tabs empty, because premarket and after-close quotes are not
prices you could trade at; **Why no trade?** names that step *Inside regular
trading hours*.

> **The table shows the whole day's signals, not just the current scan.** A signal
> that has stopped qualifying stays visible but is **dimmed and frozen**, stamped
> with the time it dropped out, and its **Paper trade** button is hidden — its price is
> stale, so a paper entry from it would be fictional. The status line's "N live
> signals" counts only those still qualifying.

**How long has it been there, and is it getting better?** Two columns beside
**Dropped at** answer that, on all three tabs:

- **Seen since** — when the setup first appeared today and how many scans it has
  been live in, e.g. *09:15 · 14x*. A *setup* is the symbol, strategy and
  expiration: when the exact strikes shift a notch as the price moves, the age
  carries on rather than starting again. A dash means the app cannot vouch for the
  start time — not that the signal is new.
- **Score trend** — how the setup's best score has moved over the last hour:
  *▲ +4.2* rising, *▼ −6.1* fading, *▬ +1.0* steady (within two points), or *new*
  until it has four scans behind it.

A setup that has held all morning with a steady or rising score is a different thing
from one that appeared in a single scan. Neither column filters or sorts anything.

> **An empty Directional tab is normal.** The engine only emits candidates scoring
> 50 or better, so empty means nothing cleared the bar rather than something
> failed. Index names (`SPX`, `SPY`, `QQQ`) are also frequently absent, because
> their implied volatility is usually too low to clear the credit floor.

### Other structures

The 0-DTE and Swing scans build more than credit spreads. Each tab lists the
rest in the same table as its credit spreads:

| Family | What it lists | Tabs |
| --- | --- | --- |
| **Debit spreads** | call debit spread, put debit spread | both |
| **Straddles and strangles** | long and short straddle, long and short strangle | both |
| **Butterflies and condors** | call and put butterfly, iron butterfly, call and put condor | both |
| **Calendars** | call and put calendar, call and put diagonal | Swing |
| **Ratio spreads** | call backspread, put backspread | both |

1. Open **0-DTE** or **Swing**. The table lists every kind together, best score
   first, and the tab's count is the number of rows on show.
2. Untick a family box above the table to hide that kind; tick it to bring it
   back. The number beside each box is how many rows it holds, and a family
   with nothing today is not listed. **Credit spreads** is the first box:
   untick it to see the other structures alone.
3. Click a row for its detail, then **Calculator**, **Expected Move** or, where
   it is offered, **Paper trade**.

Things to know:

- **The score is not the credit-spread score.** Credit spreads are scored as
  trades that sell premium. Other structures are scored on how well they fit the
  market's direction and volatility and how sound they are. The two are on
  different scales, and a 75 on one is not a 75 on the other. They share one
  table and one ranking all the same, so do not read a higher score as the
  better trade when one row is a credit spread and the other is not. Hover a
  score to see which scale it is on.
- **At most two of a family are listed per symbol.** The limit is per family on
  purpose: debit spreads usually score in the 70s and long straddles in the 50s,
  so one limit across families would never show a long straddle.
- ***Earnings 10/29* beside a strategy** means the trade would still be open
  through that earnings report. Only trades that *buy* premium are kept through a
  report, and they are marked. Trades that sell premium through one are left out.
- **Paper trade is offered for debit spreads, butterflies and condors.**
  Straddles, strangles, the iron butterfly, calendars, diagonals and
  backspreads are for analysis; send them to the Calculator.
- **Every row is recorded and followed.** When a scan finishes during regular
  hours, the rows on Other structures and on the Directional tab are written
  down and then priced every 15 minutes until a rule closes them or they expire.
  They appear under **Tracked structures** on Captured Signals (see that
  section). They are measurements, not trades: nothing opens one in the paper
  Account. At most one row is open per symbol in each family, and ten per
  family across all symbols (the Directional tab's single calls and puts count
  as one family).
- **A backspread sells one option near the money and buys two further out.**
  The call version pays on a large rise and the put version on a large fall.
  The most it can lose is at the strike you bought, and that figure is the
  **Max loss** column. Only backspreads that can be entered for a credit are
  listed. Read their probability of profit with care: about 65% is typical, and
  most of that is the chance of keeping the small credit, not of the large
  payoff. A put backspread usually scores higher than the call backspread on
  the same stock; that comes from how the score treats a stock falling to zero
  and does not make it the better trade.

Expect some families to be thin. A short straddle almost never clears the quality
bar, diagonals rarely do this close to expiry, and whether a butterfly or condor
appears depends on how the stock's strikes are spaced.

### "Why was there no trade on X today?"

The tables answer *what qualified*. **Why no trade?** — the small button just left
of **Run scan** — answers the other half: where each symbol stopped in the last
scan.

1. Click **Why no trade?**. The box reads *Reading the last scan…* for a moment,
   then fills.
2. The row of chips at the top says how many symbols each window left empty —
   *0-DTE · 1 of 4 produced nothing*, *Swing · 0 of 4 produced nothing*. That is
   the shape of the day before you look at any one name.
3. Pick your symbol from the **Symbol** box (you can type into it).
4. Read the cards — one for **0-DTE**, one for **Swing**, one for
   **Directional**, then one each for the other structures on 0-DTE and on Swing.

Each card opens with one sentence, and that sentence is the answer:

> *SPY · Swing: 38 short strikes were priced, and every one sat past the
> short-delta ceiling.*

Under it is the list of steps that window ran, with how many candidates were still
alive after each — *In the delta band 38 · Priced 38 · Under the delta ceiling 0*.
**The highlighted row is where it stopped**; everything below it is zero for that
reason and nothing else. When the symbol *did* produce trades the headline simply
says so — *SPY · Swing: 8 signals reached the board* — and the list shows how the
count came down to them.

Some cards have no list at all, and that is deliberate — **the app will not print a
column of zeros for something it never measured.** Instead the card says what
happened:

| What the card says | What it means |
| --- | --- |
| *Schwab returned no quote for this symbol.* | The scan stopped before it asked for a chain. Nothing about this symbol's options was looked at |
| *The scan could not read an options chain for this window.* | No chain came back for those expirations |
| *The chain for this window carried no underlying price, so nothing could be measured against it.* | The expirations were listed, but the chain quoted no price for the stock itself — common off-hours. Every distance and delta test needs that price |
| *This symbol was not in the last scan.* | The watchlist moved, or the scan has not reached it |
| *The scan recorded no account of this window for this symbol.* | Nothing usable was recorded for that window |
| *the single-leg build failed for this symbol; the scan logged the error* | The Directional pass crashed on this name. It is a fault, not a market condition — check the log |
| *the other-structures build failed for this symbol; the scan logged the error* | The same, for the other structures on that tab |

**Reading a spread card.** The first six steps are about the short strike (is it in
the delta band, does it have a price, is it under the delta ceiling, is it inside
the expected move, is it liquid, and did a width get built around it); the rest are
about the spreads that came out of those (the momentum veto, the per-symbol cap,
the regime filter, the volatility floor, the dealer-gamma gate, and whether the
scan finished inside regular trading hours) and finally how
many reached the board. Two of those counts can go **up**, which is not an error:
iron condors are *built from* the survivors rather than being survivors, and a
later pass can add trades of its own.

**A card carrying the line *From an earlier scan.*** is telling you the account
you are reading was written by an older scan than the signals in the table —
reopen the box after the next scan. The box reads the funnel when you **open**
it, so picking a different symbol is instant but refreshes nothing; close and
reopen to re-read.

> **Two absences that look alike.** *No signals* and *nothing was measured* are
> different answers, and this box is the only place that distinguishes them. A
> symbol with a full stage list genuinely lost its candidates to a market
> condition; a symbol with a sentence and no list never got that far.

## Income Window

**Route:** `/options/income`.

A board of premium worth **selling** 30 to 45 days out, ranked across the whole
watchlist. The scan runs once each morning on its own schedule — there is no
Refresh — and the status line tells you how many symbols it covered, when it ran,
and whether any of them failed.

Four structures share the board:

- **Put spread** — a put credit spread, for a symbol you do not expect to fall much.
- **Call spread** — a call credit spread, for one you do not expect to rise much.
- **Cash-secured put** — a single short put, for a symbol you would be content to own
  at that strike.
- **Covered call** — a call written against stock the paper account already holds
  (see **Shares**), never struck below what the shares cost.

**The columns:** Symbol · Side · Strikes · Expiry · DTE · **Credit $** · **Capital $**
· **Return on capital** · **Yield on cost** · **Total return if called** · PoP % ·
Breakeven · **Earnings** · Score. Click any column to re-sort.

**Yield on cost** and **Total return if called** apply to covered calls only, and the
other three structures show a dash — they own no shares, so there is no cost to
measure against. Yield on cost is the premium alone as a percentage of what the shares
cost you. Total return if called adds the gain up to the strike, which is what you
actually collect if the stock is called away — and it is the number that decides
between a fat premium at a strike barely above your basis and a thin one well above
it. (It reads almost the same as Return on capital on these rows, but not quite:
Return on capital is after the commission, and it is the only one of the two the
spreads and the cash-secured put have at all.)

**Credit and Capital are both per contract, in dollars.** Capital is the cash the
trade actually commits — for a spread that is its width less the credit; for a
cash-secured put it is the strike all the way down to zero, which is far larger.
**Return on capital** is the credit measured against that, and it is the only column
that makes the two comparable: a $60 credit and a $640 credit say nothing until you
know that one risks $441 and the other $39,361.

**The Earnings column** reports what the earnings calendar knows about the symbol:

- **None scheduled** — checked, and nothing is coming.
- **After expiry** — a report is scheduled, but it lands after this expiration.
  Anything reporting *before* expiration was already removed from the scan.
- **Not checked** — the calendar has no entry for that symbol, so the check could not
  run. This means *unknown*, not *clear*. Without an Alpha Vantage API key configured
  it is what every row will say.

An empty board is a normal outcome, not a fault — the status line says how many
symbols were scanned so you can tell "nothing qualified today" from "the scan never
ran".

### Opening one in the paper account

A **cash-secured put** and a **covered call** carry a wallet button at the end of
their row. It opens that trade in the **paper account** — the book with cash and
share lots behind it, which is the one an assignment can turn into stock. The two
credit spreads do not have the button: a credit spread is paper-traded with
**Paper trade** on the Option Signals screen or the Strategy Finder (the Finder can
scan the 30 to 45 day range), which writes the paper *ledger*, a separate book that
tracks marks rather than cash.

Press it, confirm the number of contracts, and the account answers in a moment —
either a confirmation, or a refusal saying exactly what stopped it. It will refuse
when:

- the account cannot secure the put (the message names the collateral needed and
  the cash you have);
- there is no share lot behind a covered call, or the lot was already called away
  since this morning's scan;
- a covered call would not cover the lot **whole** — 300 shares is three contracts,
  not one, because the book delivers a lot in one piece (the message names the
  number that works);
- a covered call is already open on that symbol — the book records coverage per
  symbol, so it cannot tell a second one apart from the first;
- the price has moved more than 15% from what the board shows, which after a
  morning scan is common enough to be worth checking rather than filling;
- there is no live quote for the contract at all, or the account is halted for the
  session.

**You are filled at the live price, not the board's.** The board was scanned this
morning; the number you see is what ranked the row, and the number you get is what
the contract is worth when you press the button.

## Captured Signals

**Route:** `/options/captured`.

Signals the system has "captured" to track over time, with live re-pricing.
Capture is automatic: a credit-spread signal scoring **58** or more in a
regular-session scan is written down, and so is each morning's Income Window board,
up to **two** open signals per symbol. Nothing on the page captures one by hand.
With auto-management on (Settings, the default) the open signals are re-priced and
their exit rules applied every **5 minutes** during market hours.

- **Buttons:** **Refresh** and **Reprice now** (re-price all open signals) on the
  header line. **Expected Move** and **Close signal** (enter an exit value and
  reason) are at the foot of the detail panel and act on the row you clicked.
- **Table:** a color-coded **Action** (green TAKE_PROFIT / red CUT / amber HOLD),
  Symbol, Strategy, Style, Opened, Expiry, DTE at entry, Entry, **Mark** (what
  the spread costs to close now), Max loss, Open P/L (green/red) and Entry grade.
  It opens **newest capture first**; click any column heading to re-sort it.
- Click a row for its detail panel.
- **Footer:** opened today, closed today, P/L today (booked) and P/L today (open).
  The open figure covers every signal still running, and shows a dash rather than
  $0.00 until you have priced them with **Reprice now**.
- When a captured signal hits a stop or target, the page raises a notification.
- **At +50% of the credit a captured signal is closed** — it takes the profit.
  (Until 2026-11-15 it armed a break-even stop and rode on; a replay of 388 closed
  signals measured taking the profit about $14 a trade better. **Profit trail**
  below has the setting that brings riding back.)
- **Profit trail.** Once a trade's best profit reaches **25% of the credit**, it is
  closed if it falls **10 points of the credit** below that best (a $1.00 credit
  that reached +$30 closes at +$20), never below break-even plus commissions. The
  break-even and trail stops wait out **08:30–08:45** and **14:45–15:00 CT**, when
  quotes are wide; the loss stops do not. Numbers and switches: **Settings →
  Configuration → Exits & trade management → Profit trail**.
- **Stop, Stop rule and Target** columns, beside the P/L: the P/L at which the
  rules close the position now, in dollars for the whole position. **Stop rule**
  says which stop it is (**Loss stop**, **Break-even**, **Trailing**, or a trade
  idea's own stop), and the stop rises as the trade gains. A dash means no level:
  a closed row, no stop of that kind, or a position that rides past its target.
  The time and delta stops fire on time and delta, so no column shows them.

### Tracked structures

Under the signals is a second, read-only section. It holds the Option Signals screen's
**Other structures** and **Directional** rows: debit spreads, straddles and
strangles, butterflies and condors, calendars, backspreads, and single calls and
puts. The app writes each one down when a scan finishes during regular hours and
follows it until it closes, so that you can see how each kind turns out.

**They are not trades.** None is in a paper book. You cannot close one by hand,
none counts in the footer above, and nothing opens one in the paper Account.

**How many are followed.** There are six families: debit spreads, straddles and
strangles, butterflies and condors, calendars, ratio spreads, and single calls
and puts. A symbol has at most **one** open row in each family, and a family has
at most **ten** open rows across all symbols, so no more than sixty are open at
once. When a family has a free place, the kind with the fewest open rows gets it
first (a long straddle before a third short strangle), and among those the best
score. Both numbers are in **Settings → Configuration → Scanner**.

The open table:

| Column | Meaning |
| --- | --- |
| **Structure** / **Legs** | The kind of trade and its legs. `L` is bought, `S` is sold. A leg on a later expiry shows its date. |
| **Recorded** / **First expiry** | When it was written down, and the date its nearest leg expires. |
| **Entry, per share** | *5.40 paid* for a debit, *1.35 received* for a credit. |
| **Now, per share** | What closing would do now: *5.60 to sell* for a position worth money, *1.40 to buy back* for one that costs money to close. |
| **Max loss** | Dollars for one contract. **Not capped** for a short straddle, strangle or call. |
| **Open result** | Dollars for one contract at the last pricing. A dash until it has been priced. |
| **Status** | *Holding*, or the rule it has just met. |
| **Notes** | *Loss not capped*; *Open through earnings*. |

These rows are priced every 15 minutes during the session, at 10, 25, 40 and 55
minutes past the hour. **Reprice now** does not reprice them.

How one closes, first rule met:

1. **A calendar or diagonal**, from 14:00 CT on the day its near leg expires, is
   closed at its price then.
2. **A short straddle, strangle or call, or an iron butterfly**, is closed at a
   loss of twice the credit.
3. **Target:** half the most it can make. For a bought call, put, straddle or
   strangle, whose profit has no practical limit, half the debit paid.
4. **Otherwise at expiry**, valued from where the stock closed. A backspread
   always ends this way.

These levels are the credit spreads' own. There are no results for these
structures yet to set better ones from, and every pricing is stored so a
different rule can be tested on the same rows later. A backspread has no stop
and no target: until the large move it is built for, it sits in the small loss
its Max loss column already states, and the few dollars it was entered for are
not what it is held for.

**Tracked results by structure** adds up the closed rows: how many closed, the
share that made money, the total in dollars, and the **average return on risk**
(each result divided by what was at risk, averaged). **Not valued** counts
calendars that had no usable price when their near leg expired; they have no
result and are in no other column. Where the Notes say *Loss not capped*, the
return on risk uses a margin estimate and is not comparable with the other rows.

## Paper Ledger

**Route:** `/options/paper`.

A manual paper-trading ledger. You open every row yourself; since 2026-09-12 the
**long options and debit spreads** in it also close themselves (see below), and
since 2026-09-13 so do butterflies and condors. Since 2026-10-20 it also holds the
app's own **trade ideas**, tagged and followed separately (see *Trade ideas in the
ledger* below).

- **Header buttons:** **Refresh** and **Delete all closed**.
- **The selected trade's buttons** sit at the foot of the detail panel, and show
  only while a row is selected: **Delete**, **Expected Move**, **Analyze** (live
  Greeks + P/L overlay) and **Close trade**.
- ⚠ **Close trade asks for a different number depending on the trade.** For a
  credit spread it is the **debit you pay** to close; for a long option or debit
  spread it is the **credit you receive**. The dialog's label says which. Both are
  **per spread** (i.e. per share — type `2.00`, not `200`).
- **Three frames, one table each** (since 2026-11-25), top to bottom: **Trades**
  (your own trades and the SPY condor), **Trade ideas**, then **Shadow ideas**. A
  frame with no rows is not shown. Clicking a row in any frame loads it into the
  one detail panel. (They replaced the All / My trades / Trade ideas buttons.)
- **Table:** Symbol, Strategy, Strikes, Expiry, Contracts, **Entry** (the credit
  taken in; a debit paid shows as a negative number), Max loss, P/L, Stop, Stop
  rule, Target, Status, Opened.
- **P/L by account** (in its own frame, under the three): one line each for **My trades**, **Trade
  idea**, **SPY condor** and **Shadow idea**, plus a **Total**, over every row on
  the ledger. Columns: Trades,
  Open, Closed, **Realized P/L** (closed and expired trades), **Open P/L** (open
  trades at their live mark), **Total P/L** and **Win rate** (the share of closed
  trades that made money). An open trade not yet priced is left out of Open P/L,
  and a note under the table says how many, rather than counting it as zero.
- Click a row to load its **detail panel**; the app automatically runs a live
  analysis and overlays current Greeks and P/L. **Expected Move** in the panel's
  foot opens that screen on the selected trade.

**Live P/L.** In the regular session (08:30–15:00 CT) every open trade is priced
from the option stream every **3 seconds**, the way the Portfolio is, and the
count line above the table ends *open P/L live from the option stream*. The
price is the one the hourly check would take from the same quotes: the middle of
each leg's bid and ask for a long option, a debit spread and the self-managed
rows, and a realistic buy-back for a credit spread. Outside the session, or while
the stream is down, the P/L is the last hourly price or the one **Refresh** took.

**Your own trades' exits run on the live prices too.** A credit spread's +50%
target and profit trail, and a long option's or debit spread's rules, are checked
every few seconds instead of once an hour. A rule must keep saying *close* for
**10 seconds** before the trade is closed, so a single wide quote on one leg
cannot close it, and the close is booked at the live price that triggered it. The
trade ideas, the SPY condor and the shadow ideas are priced live for the table but
still close only on their own 5-minute checks. Settings → Configuration → Paper
books → *Live Paper Ledger marks* has the switches (live prices at all; exits on
them), the 3 seconds and the 10 seconds. ⚠ The exit rules' settings were measured
on 5-minute and hourly prices; on live prices a target or a trail fires sooner
and more often than those measurements assumed.

**Risk limits on new trades.** A trade sent with **Paper trade** (Option Signals
or the Strategy Finder) is checked against this ledger's own open
trades before it is written. If it would break a limit, nothing is written and a
message says why. The limits:

| Limit | Level |
| --- | --- |
| Per trade | no limit — Settings → Configuration → Paper books can set one |
| Per symbol | **3** open positions and **$1,500** of max loss |
| Per sector | **5** open positions and **$1,500** of max loss (the index products — SPX, SPY, QQQ, NDX, DIA, IWM — share one group) |
| Per expiration | **5** open positions expiring the same day, across every symbol |
| Whole ledger | open max loss at most **20%** of equity — $25,000 plus the realized P/L of your closed trades |

**The Paper trade box shows the limits before you send.** It opens with a heading
such as *Paper trade ORCL Credit spread — put · 2026-10-16*, the trade's risk (*Risk
$190 per contract*), and one line for each limit, worked out for the quantity you
type:

- **green** — this trade fits that limit: *Position 2 of 3 in ORCL*, *ORCL risk
  would reach $380 of $1,500*;
- **red** — this quantity breaks it: *ORCL risk would reach $1,800 of $1,500*,
  *ORCL already holds 3 of 3 positions*;
- **grey** — *Not checked*, with the reason.

When a line is red, **Create** is greyed out and the box says *Up to N contracts
fit.*, or *No quantity fits the paper ledger's limits right now.* The **Contracts**
box opens at the number of contracts **Send Live Order** would open at for the same
trade (the most whose max loss is $1,000 or less, 1 when one contract risks more),
lowered to the largest quantity that fits these limits when that is fewer. When you leave the
**Contracts** box, a number above the largest quantity that fits drops back to it (to
1 when nothing fits). The box also stops at 100 contracts, the most one trade can
open, and **Create** is greyed out when the quantity is not a whole number of at
least 1.

The lines are a preview. The book can change between opening the box and pressing
**Create**, so the paper ledger checks every limit again when the trade arrives —
the message below is the final answer. If the box says *Can't preview this trade
here — the paper ledger still checks every cap when you create it.*, **Create**
still works and the ledger decides. Pressing **Create** shows *Sent 2 contracts — the
paper ledger answers in a moment.*; if instead it says *Could not reach the options
service — the trade was not sent.*, nothing was sent and you can press **Create**
again.

A second or so after you press **Create** in the quantity box, a message answers the click:

- *Paper ledger: opened 2 × SPY Credit spread — put.*
- *Paper ledger: not opened — ORCL risk would reach $1,800 of $1,500. Up to 1
  contract fits.* — **Up to N contracts fit** is the largest quantity of the same
  trade that would clear every limit right now; send again with that number. It is
  left off when not even one contract fits.
- *Paper ledger: not opened — ORCL already holds 3 of 3 positions.* — close a
  position in that symbol, sector or expiration first.

⚠ Equity counts your closed trades' realized P/L, so **Delete all closed** also
changes the 20% limit. With no per-trade limit, the $1,500 symbol and sector limits
are what bound one trade: a $1,500 trade by itself fills both. The limits apply to this ledger only — the Paper Account's automatic
engine has its own, higher ones: $1,500 per trade, $1,500 per symbol and
$3,000 per sector.

**Automatic exits (long options, debit spreads, butterflies and condors only).** Checked
on the live prices every few seconds in the regular session (above), and again
**hourly, 09:00–14:00 CT** on the same run as the paper account. With *exits on
live prices* switched off, the hourly run is the only check — so a target reached
at 09:15 is acted on at 10:00, or immediately if you press **Run manage cycle**
on Paper Account.

- **Profit target, +50%** — of the trade's **maximum profit** for a debit spread,
  of **what you paid** for a single long option, which has no maximum profit to
  take a share of. On a $2.00 spread over $5 strikes those are +$150 and +$100.
- **Time exit at 21 days to expiry**, up or down. ⚠ A position that already had
  21 days or fewer when you opened it is **not** time-exited — that is everything
  from the Option Signals screen's **Directional** tab, which scans 0–15 days out. Those
  ride on their target and on expiry.
- **Butterflies and condors** (from the Strategy Finder) take the same +50% target,
  measured against their maximum profit, but have **no time exit** at all. They
  gain most of their value in the last two weeks, so a 21-day exit would close
  them near break-even. A butterfly's middle strike shows as `S 2×100C`.
- **No automatic loss stop.** The research this follows closes debit spreads out
  before expiry rather than stopping them; your risk is capped at the premium paid
  regardless. Close any row by hand whenever you like.
- **Credit spreads here have two automatic exits**, checked the same way: they **take
  the profit at +50% of the credit**, and once the best profit reaches 25% of the
  credit they close if they give back 10 points of the credit from that best (the
  profit trail). There is **no loss stop**: cutting a loser on your own trades
  stays your call. Long options and debit spreads get the same trail on top of
  their rules above. Each exit has its own switch under **Settings → Configuration
  → Exits & trade management → Profit trail**.
- **Trade ideas, the daily condor and shadow ideas** keep their own stop and
  target, and also close on the profit trail; the weekly review and `/eod` show
  those as **Trailing stop**.
- **Stop, Stop rule and Target** columns, beside the P/L: the P/L at which the
  rules close the position now, in dollars for the whole position. **Stop rule**
  says which stop it is (**Loss stop**, **Break-even**, **Trailing**, or a trade
  idea's own stop), and the stop rises as the trade gains. A dash means no level:
  a closed row, no stop of that kind, or a position that rides past its target.
  The time and delta stops fire on time and delta, so no column shows them.

> ⚠ These levels come from published practitioner guidance, **not** from this
> book's own results: no long option or debit spread has ever been recorded closed
> in this app. They live in a config file so they can be changed once there is
> something to measure.

**Trade ideas in the ledger.** The app posts a graded trade idea ten times a
session: every half hour from 08:40 to 11:40 CT, then at 12:40, 13:40 and 14:40
(Discord, Telegram and the public site). While **Book the posted ideas** is on (Settings →
Configuration → *Trade ideas in the Paper Ledger*; it ships on), each idea that is
posted is also booked here as a row tagged **Trade idea**, so the ideas are measured
by the same books as everything else. No idea that could lose more than **$1,500 a
contract** is posted (Settings → Configuration → *Push notifications* → *Most an idea
may lose*; 0 turns it off). When the best idea is over that, the app posts the
best graded trade under it on the same stock and in the same direction instead,
or failing that the next-best idea under it on any stock; with none, nothing posts
that hour and the reason says *nothing under the $1,500 risk cap*. The shadow ideas
are held to the same limit. These rows behave differently from yours:

- **Booked as posted.** As many contracts as a live order of it would open at:
  the most whose max loss is $1,000 or less, and 1 when one contract risks more
  (*Contracts per idea from*: *live*; set it to *fixed* to book *Contracts per
  idea* instead), at the
  idea's own entry price, which already includes the commission for opening and
  closing. The same post is never booked twice. Turning the switch off stops new
  bookings only; ideas already open keep being followed until they close.
- **Not held to the risk limits.** The per-trade, per-symbol, per-sector,
  per-expiration and whole-ledger limits above do not apply, so an idea always
  books, and its risk is left out of those limits and out of the ledger's equity. A
  call that the limits would have refused is exactly the kind the weekly review needs to
  see.
- **Followed every 5 minutes.** During the regular session (08:30–15:00 CT) each open
  idea is priced from real option quotes every 5 minutes (the *Minutes between
  marks* setting), at minutes that keep clear of the busiest proxy minutes (the
  scheduled scan's first minutes, which move with the scan's start offset, and the
  first minute after the hour and half hour). The page
  shows its latest mark as the row's P/L at any hour. The worst point it has reached
  (its lowest mark, in dollars) is kept on the row. A mark that cannot be made is
  skipped, never written as zero.
- **Closes itself.** On the first of its **stop** (checked first), its **target**, or
  its **expiry** (settled at intrinsic value in the 15:05 CT pass, 12:05 CT on a
  half day). The target and
  stop are the same levels the public site shows for the idea; a debit idea the exit
  rules give no stop is stopped at 60% of the debit it paid (*Debit idea stop-out*).
  A stop or target closes at the mark that crossed it.
- **A hand close is recorded as MANUAL.** **Close trade** works on an idea row,
  and the weekly review counts it as *closed by hand*. The price you close at counts
  as a mark too: if it is the worst point the trade reached, the row's worst point
  moves down to it.
- **Delete all closed hides them, and keeps them.** The weekly review and the EOD
  Report read these rows, so **Delete all closed** takes every closed idea off
  this page's list but keeps it on file. Deleting one yourself, with the detail
  panel's **Delete**, removes it for good and drops it out of the weekly review;
  the confirmation says so.
- Idea rows are also kept out of the automatic exit rules above (including the 21-day
  time exit) and out of the *expiring today* list in the scheduled action alerts: they
  close themselves.
- **Counted on their own.** The EOD Report counts them as a third book, *Trade
  ideas*, never in *Manual paper*, its *Paper Trades* table or its *Paper trades*
  tile. The Symbol dossier does not list an open idea as a position you hold.

**The daily SPY condor.** Every trading morning at **08:45 CT** the app books one
0-DTE iron condor on SPY into this ledger, tagged **SPY condor**, so one fixed,
mechanical trade is measured day after day. It is set under Settings →
Configuration → *Daily SPY condor in the Paper Ledger* (it ships on), and its time
under *Daily SPY condor* in the schedule.

- **The trade.** On today's expiry: sell the put whose delta is nearest **0.15** and
  buy the put **$5** below it; sell the call whose delta is nearest 0.15 and buy the
  call $5 above it. As many condors as a live order of it would open at: the most
  whose max loss is $1,000 or less, and 1 when one condor risks more (*Condors per
  day from*: *live*; set it to *fixed* to book *Condors per day* instead). The price is a realistic fill
  from a chain fetched at 08:45 (a little worse than the midpoint), and the
  commission for opening and closing is taken at entry.
- **The stop.** It closes when its loss reaches **2x the credit** (*Stop at a loss
  of*): with $1.00 taken in, when buying it back costs $3.00. It is checked with the
  trade ideas, **every 5 minutes**, and closes at that check's price, which can be
  past $3.00 if SPY jumped between checks. There is no profit target.
- **Otherwise held to the close** and settled at intrinsic value in the 15:05 CT
  pass (12:05 CT on a half day).
- **No trade that day** on weekends and market holidays, when a condor is already
  booked today, when the service starts after 08:55, or when the chain cannot price
  it (no usable delta within 0.05 of the target, *Largest delta miss*; no strike
  exactly $5 out; a leg with no quote). The reason is in the service log; the day is
  not retried. The row's note records the two deltas the shorts were picked at.
- **Like an idea row, but not an idea.** It is not held to the risk limits, the
  automatic exit rules or the expiry pass above, and **Delete all closed** hides a
  closed one from the list but keeps it on file. It sits in the **Trades** frame, beside your own trades but tagged; the
  weekly idea review never rates it, and the EOD Report and the Symbol dossier do
  not count it as yours.

**Shadow ideas.** A test of posting trade ideas on quality instead of on the
clock. After every scan (four an hour), the app looks for a trade that was not a
candidate in the previous scan and is graded **Strong**. If one fits the limits, it
is booked into this ledger tagged **Shadow idea**, in the **Shadow ideas** frame
under the trade ideas. **Nothing is posted**: not to
Discord, Telegram, X, the site or the calendar. Set under Settings → Configuration →
*Shadow trade ideas in the Paper Ledger* (it ships on, in shadow).

- **A separate feed.** The limits count the shadow ideas only, never the posted
  ideas: at most **2 in any 60 minutes**, at least **20 minutes** after the last
  shadow idea, at most **10 a day**, and one per symbol a day. A trade that sells
  premium also needs a Vol Rank of at least **50**. Only one is booked per scan, and
  only in the regular session.
- **Never the posted idea's trade.** A trade idea posted today is
  skipped, and so is the one the next scheduled post would take from the same scan.
  The same symbol with a different trade can still be a shadow idea.
- **Not on the first scan of the day.** That scan only records what is there, so a
  restart or the morning's first scan never books a burst.
- **Followed like an idea.** The same 5-minute checks, target and stop as the
  posted ideas. It sits in its own **Shadow ideas** frame; the weekly idea review, the site and
  the live-order banner never see it, and the Symbol dossier does not count it as
  yours. The EOD Report shows it as its own book, *Shadow ideas*, apart from both
  your trades and the posted ideas.
- **The point** is the comparison: after a few weeks `tools/idea_shadow_compare.py`
  sets the shadow ideas' results beside the posted ideas'. Posting on quality goes
  live only if the shadow ideas did better.

**Vetted ideas.** The hourly trade idea with the market checked. After each hourly
idea, the app runs the same candidates through nine rules (the regime, the sentiment
state, the broad market and its breadth, the opportunity board's trend, dealer
positioning, flow alerts) and drops one the market contradicts. If the best one left
is not the hourly pick, it is booked into this ledger tagged **Vetted idea**, in the
**Shadow ideas** frame. **Nothing is posted.** Set under Settings → Configuration →
*Trade ideas checked against the market* (it ships in shadow).

- **The sector is recorded, not a veto.** Its rule ships off.
- **Followed like an idea.** The same 5-minute checks, target and stop. The weekly
  idea review, the site and the live-order banner never see it, and the EOD Report
  shows it as its own book, **Vetted ideas**, apart from the shadow ideas and your
  trades.
- **The point** is the comparison: after a few weeks
  `tools/idea_context_compare.py compare --backup <copy of a backup>` sets the vetted
  ideas' results beside the hourly ones. Whether vetting ever changes the posted idea
  is a later decision, taken on what the vetted book shows.

## Paper Account

**Route:** `/options/portfolio`.

The account view for the automated paper-trading engine.

- **Account cards:** Equity, Cash, BP Reserved (buying power reserved), Session
  P/L, Total P/L, Open (the count of open positions), and Engine (RUNNING /
  HALTED).
- **Two lines under the cards:** the book's track record (closed trades, win rate,
  profit factor) and its **net Greeks** — theta in dollars a day, and which way
  the book leans in delta and vega. The delta is a direction, not a hedge ratio:
  it adds positions in different symbols. The line is blank until something is
  priced, and says *priced N of M* when it covers only part of the book.
- **Action buttons:** **Reset** (set a new starting balance), **Refresh**, **Run
  entry cycle** (open positions for eligible captured signals), **Run manage
  cycle** (re-price and auto-close).
- **Open positions** table (ID, Symbol, Strategy, Strikes, Expiry, Contracts,
  Entry, Mark, Open P/L, Stop, Stop rule, Target, Status) and a **Fills log**
  (last 100 orders). A position Rescue has flagged as tested or critical has its
  symbol marked.
- **Analytics**, at the foot: the realized equity curve with each day's P/L, and
  how far trades ran for and against before closing. It fills in as positions
  close.
- **Profit trail** (both settings of the break-even lifecycle switch). Once a trade's best profit reaches **25% of the credit**, it is
  closed if it falls **10 points of the credit** below that best (a $1.00 credit
  that reached +$30 closes at +$20), never below break-even plus commissions. The
  break-even and trail stops wait out **08:30–08:45** and **14:45–15:00 CT**, when
  quotes are wide; the loss stops do not. Numbers and switches: **Settings →
  Configuration → Exits & trade management → Profit trail**.
- **Stop, Stop rule and Target** columns, beside the P/L: the P/L at which the
  rules close the position now, in dollars for the whole position. **Stop rule**
  says which stop it is (**Loss stop**, **Break-even**, **Trailing**, or a trade
  idea's own stop), and the stop rises as the trade gains. A dash means no level:
  a closed row, no stop of that kind, or a position that rides past its target.
  The time and delta stops fire on time and delta, so no column shows them.
  With the break-even lifecycle switch on, a position shows no Target: it rides
  past +50% under its break-even stop.

> The entry and manage cycles also run automatically **at the top of each hour,
> 09:00–14:00 CT** on trading days. So a target hit at 09:15
> is acted on at 10:00 unless you press **Run manage cycle** yourself.
>
> **Expiry is settled separately, at 15:05 CT** (12:05 CT on a half day, which
> closes at noon; the hourly cycle then runs only at 09:00, 10:00 and 11:00, and
> nothing in the paper books is marked or closed on its rules after 12:00). A
> position that reaches its
> expiration is closed at its intrinsic value against that day's closing price,
> on a pass that does nothing else (no new entries, no exit rules). If that pass
> is missed, the next morning's cycle settles it against the **expiration day's**
> close, not the morning's price. The Paper Ledger settles on the same pass.

## Shares

**Route:** `/options/shares`.

The **stock** the paper account holds. Options normally expire worthless or are closed;
a **cash-secured put** that finishes below its strike does neither — it is exercised
against you and becomes 100 shares per contract, bought at the strike. Every such lot
appears here.

**The columns:** Symbol · Shares · **Cost basis $/share** · **Cost $** ·
**Mark (not tracked)** · Unrealized $ · **How acquired** · Held since ·
**Covering call**. Click any column to re-sort.

**How acquired** says where the lot came from. *Assigned* means a short put was
exercised against you — which is how nearly every lot arrives — and *Bought* means it
was entered by hand. The two are not interchangeable: an assigned lot's cost basis is
the strike you sold, which may be well above what the shares were worth when they
landed.

**Mark and Unrealized are deliberately blank.** Nothing in this app re-prices a bare
share, so there is no current value to report, and printing the cost basis in the Mark
column would look like a live quote. To see what a holding is worth right now, look the
symbol up on **Macro Board** or in your broker.

**Covering call** shows the call already written against that symbol, as strike and
expiry — for example `210c 10/16`, with `×2` if more than one contract. A blank cell
means the shares are uncovered: all the upside is yours and no premium is being
collected. A call *spread* on the same symbol is not a covering call and is not shown
here. The match is by **symbol, not by lot** — the book keeps no record of which
shares a call was written against — so if you hold two lots of one name and have
written one call, that call appears on both rows.

There is nothing to press. Lots appear when the engine settles an in-the-money short
put, and disappear when a covered call written against them finishes **above** its
strike — the shares are called away at that strike, and the cash comes back with the
gain booked as realised P/L. (A call that finishes at or below its strike expires
worthless: you keep the premium and the shares stay.) There is no way to sell a lot
by hand; being called away is the only exit the book has.

What lots are *for* is the **Income Window** tab, which screens covered calls against them
and never offers a strike below their cost basis.

## Rescue

**Route:** `/options/rescue`.

An advisory **and** one-click-apply tool for **tested credit spreads** — put credit
spreads (PCS), call credit spreads (CCS), and iron condors (IC) — that have moved
against you. It tells you whether a position is in trouble and offers a ranked menu
of concrete ways to fix it, with the commission-adjusted cash and risk of each.

**Two sub-tabs** sit under the page tabs:

| Sub-tab | What it does |
|---------|--------------|
| **At-Risk Board** | The default. Scans your paper and captured positions and lists the ones in trouble. |
| **Ad-hoc Trade** | Enter a position **by hand** and get the same ranked repair menu for it — use this to evaluate a spread the app is not tracking. The Expiry list holds **every expiration the symbol has**, so you can price a roll well out in time; strikes for an expiry past the first two load when you pick it. |

**The at-risk table** (top of the page) lists every paper position and captured
signal the system has flagged as **tested** or **critical**, heat-colored and sorted
by **heat** (a 0–100 danger score — higher is more urgent). A position earns its
heat from how close the underlying is to the short strike, the short-leg delta, P/L
versus the credit taken in, days to expiration, and dealer-gamma / market-regime
context. Detection rides the paper account's hourly manage cycle (09:00–14:00 CT, or
whenever you press **Run manage cycle**), so the table stays current on its own.

**A red badge** on the **Rescue** nav item shows how many positions are currently
tested or critical. Opening the page clears it.

**Select a row** to load its **rescue candidate menu** — a ranked set of cards, each
a different way to adjust the position:

- **Close** or **partial-close** the spread.
- **Narrow** it (roll the long leg in toward the short).
- **Convert** a one-sided spread to an **Iron Condor** or **Iron Butterfly**. When
  both are offered a **Condor or butterfly** box above the cards says which fits
  better; see *Condor or butterfly* under the Portfolio page's Rescue.
- **Roll** the spread **down** (a put spread) or **up** (a call spread) by one or
  two widths, **out** to each of up to three later expiries, or **down-and-out**.
- An iron condor: roll **both sides out**, roll the **tested side** (the short
  nearer the price) away from it, roll the **untested side** toward it (never
  past the price), or **close one side**.
- **Leg out** by buying back the short leg alone; the long leg stays, so the
  most it can lose is still capped.
- Advisory-only ideas: a **broken-wing iron butterfly** (with its strikes),
  **inverted**, and a **futures hedge**.

**Reading a candidate card:**

- The **action label** and a **score** (higher = the engine likes it more).
- **Gross / commission / net** cash — what the adjustment brings in or costs before
  fees, the Schwab commission, and the net after fees. Commissions are real Schwab
  rates and are built into the ranking, so an action that only works by paying a
  debit is penalized.
- New **max-loss**, **breakeven**, **short-delta**, **width**, and **expiry** for the
  position after the adjustment.
- The **option legs** the adjustment would trade.
- A **rationale**, **strategic-context** notes (the dealer-gamma read — e.g. rolling
  below the gamma flip is risky, resting on a put wall favors a bounce — how it fits
  the current regime, and settlement mechanics: index spreads are European,
  cash-settled with no early assignment; equity/futures spreads are American and
  carry assignment risk when in-the-money), and any **warnings**.

**Applying an adjustment.** Cards that the engine can execute show an **Apply**
button (behind a confirmation). Advisory cards (broken-wing, an iron condor's
rolls, leg out, inverted, futures hedge)
instead say **"Manual — you place this one yourself."** When you Apply, the service
takes its own copy of that candidate from the menu it published (the page only
says which card you pressed), re-prices its legs live and **only proceeds if the
economics still hold**; if prices
have moved past tolerance, or the position is no longer open, it aborts without
changing anything and the headline reads **"Nothing applied — prices moved."** Rolls close the old
position and open a new, linked one. Every applied adjustment is recorded in an audit
log.

> **Captured signals are advisory-only.** A captured signal that turns at-risk — for
> example one showing a **CUT** recommendation (a money/delta/time stop) — appears in the
> at-risk table and gets a full candidate menu, but it has **no Apply button** (there's no
> paper position to mutate). Use the menu as guidance and place the adjustment yourself.
> Captured signals do **not** add to the Rescue nav badge (that counts paper positions).

## Opening Scalp

**Route:** `/options/scalp`. A rail item under **STRATEGY**, directly below the Options group.

A morning read for `SPX`, SPY, QQQ and the two futures, `/ES` and `/NQ`,
published at **08:36 CT** once the first
five minutes are in. For each symbol it shows which way the market opened, how many of
your premarket inputs agree, and how often four same-day (0DTE) scalps have worked on
past mornings that looked like this one. **It does not place trades** — you decide.

`/ES` and `/NQ` are called on their own same-day options. `/ES` reads the same
premarket inputs as `SPX` and `/NQ` the same as QQQ, and their option chains come
from the tastytrade feed (Settings → Configuration → Market-data feeds), so
while that feed is off a futures call's **Entry** reads **modelled**.

**What the study behind the page found.** Measured on the stored mornings, the
opening direction says almost nothing about the next hour: buying with the first
five minutes and buying against them win about equally often, and the 15-minute
calls were measured the same way with the same answer. The page is a record of
that, kept honest day by day, not a method that has been shown to make money.

**The top of the page is one table, a row per symbol.** Above it a line names the call
it shows ("Latest call at 09:21 · next at 09:36"), counts down to the next one ("next
call in 4 min") and says whether any symbol has a measured edge. Each row shows the
symbol and its price, **Now** (up, down or no direction, and which call that is), the
**Trade** with the call (the trade with a measured edge instead, when there is one), its
**Chance** of target, how often it **usually** wins, the **Room** to the wall, and
**Calls since the open**: one round icon per call, oldest on the left, starting with the
08:36 call. A green circle with an up arrow is up, a red circle with a down arrow is down,
an orange circle with an arrow pointing right is no signal, and a circle with a ring round
it is a call that had a measured edge; hover an icon for its time and what it said. With
room on the page the whole day's calls sit on one line, else two rows of eleven. After the
close, and for another day's calls, every circle is grey. The row
reads the latest 15-minute call once the first one is out (08:51) and the 08:36 call
before that.

Green leans up and red leans down, for the direction and for the trade (a long call and a
put credit spread lean up). Room is green when the target is short of the wall and red
when the wall is inside the target or already passed. Beside the chance, a small arrow
says which side of the usual rate it is on (none within one point) and an icon says
whether it beat that rate on unseen days: a tick for yes, a question mark for no, an
hourglass when not fitted yet. Only a proven figure is itself coloured. A call that is no
longer current keeps its words and loses its colour; earlier calls today keep theirs, as
the day's record. **Chance of target** is explained under *The chance of target*, below;
read it beside the usual rate, never instead of it.

**Everything else is below it, in closed sections:** one per symbol (its 15-minute
call, **what moved its chance** and its 08:36 call), then **Today's calls**, the
**Context** (headlines, flow alerts and the report) and the **Scorecard**. Click a
heading to open it; a section you opened stays open when a new call arrives.

- **Most mornings the answer is "No measured edge".** That is normal, not an error: the
  page then shows each trade's **usual win rate** and nothing more. Treat it as "nothing
  here beats chance today".
- The four trades are named by that morning's contract (an up open: **Long call**, **Long
  put**, **Put credit spread**, **Call credit spread**; a down open mirrors it), each
  marked as *with* or *against* the opening move. A **win** means +50% before −50% within
  60 minutes. The win rates are always **modelled** (priced from the volatility index);
  the **Entry** column shows the live 08:36 quote where the chain had the strike and says
  **modelled** where it did not, and the **Underlying move** distances use the chain's
  volatility when there is one.
- **Measured edge** marks the single trade whose bucket rate is reliably better than
  usual (rare). **Caution: measured to lose more often than usual** marks a bucket that
  is reliably worse — a reason to stay out, not to take the other side.
- **Morning inputs** lists each premarket reading and whether it **agrees**,
  **disagrees**, sits in the **dead zone**, or is **absent**. An absent input is never a
  disagreement.
- **Refresh** asks the service to rebuild the call. A call already shown today stays as
  published; Refresh only fills in a symbol that has none yet, and no new call is built
  after **09:35 CT**, an hour after the 08:35 entry, because the trade it would describe
  is over by then. A symbol whose morning had a direction but was never called reads
  **missed the call window**; one that opened flat or had no opening bar still says so,
  with its inputs. (The 15-minute calls below follow their own rule for Refresh.)
- Before 08:36 (a Refresh pressed at 08:35 waits for the 08:36 call too), on a closed
  day, or after a failed refresh the page shows the **last call**, labelled with its
  day, under a line saying when the next call is due.
- **Context: headlines, flow alerts and the report** is context only. The flow-alert
  list is shown, not fed in: the chance of target reads its own count of bullish and
  bearish flow in the window before the call. The headlines and the report link are in
  neither the usual win rates nor the chance.
- **Scorecard** (the last section) is the record of how the published calls actually did.
  Each evening, once the day's bars are in, the app **grades** every trade it showed that
  morning, from the call as published (never from a later rebuild), under the target,
  stop and time stop that call was made with (a setting changed later does not regrade
  it), and the scorecard shows that evening's grades straight away. Per symbol, over the
  last 20 graded days, it shows: **Edge calls**, how often the one highlighted trade won
  beside the rate it usually wins (most symbols have none, and the line says so);
  **Cautions**, how often a trade marked to avoid still won, beside its usual rate (the
  caution is working when that is the lower number); and a table of all four trades with
  their won / lost / timed-out counts and win rate. Two win rates sit side by side: the
  **model's** (priced from the volatility index, the one the study uses) and the
  **live chain's** (the same walk at the volatility the 08:36 chain implied; a dash when
  no chain was captured that morning). A day whose bars are not all in yet is graded the
  next evening. A call made on a shortened session (a half day) is not graded, because the
  model's settlement time would be wrong. A grade is written once and never recomputed. A
  handful of days says very little; read it as a record, not a verdict.

### Calls every 15 minutes

After the 08:36 call the page makes **a new call every 15 minutes, from 08:51 to
13:51 CT** (21 a day), for the same five symbols. Each is a scalp you would enter *at
that moment*, with the same trade rules (+50% before −50% of the price paid, closed
after 60 minutes at the latest). A call is frozen the moment it is shown: the next one
is a new call, not an edit of the last.

- **Latest call.** The **15-minute call** card in each symbol's section. It says which way the symbol moved over the
  **last 15 minutes** (up, down, or flat; a flat or missing tape gets no call), names
  the four trades by that move's contract, and shows the same columns as the morning
  card. The one difference is the sample: it counts **days**, not calls. Several
  calls are made on one day from the same tape, so "5 days" means five different days,
  however many calls fell on them.
- **"No measured edge" is still the usual answer.** The rates are how often a trade
  has won over **every** stored day with a setup like this one at this time of day (the
  day is split into a **morning**, **midday** and **afternoon** block). Whether a bucket
  beats its usual rate is **walk-forward tested**, and it must beat it by a clear
  margin, not a hair, before the card says **Measured edge**.
- **The confirmation word is gone from the page.** Each call used to carry
  a word (Confirms, Mixed or Contradicts, with "3 of 4 sources") for whether options
  flow, net premium, the dealer read and market sentiment agreed with the move. Those
  four sources are now **factors in the chance of target** (below), each as its own
  number, so the page no longer shows the word or its count of sources. The app **still
  records it** at every slot, and the Scorecard still splits the win rate by it; it is
  not in the chance.
- **The dealer read, in plain words.** It asks: *is there room for this trade to work
  before it hits the wall dealers are hedged around?* For an up call it looks at the
  **call wall** above the price, for a down call the **put wall** below it, and compares
  the distance from the call's own entry price (not a price read a few minutes later)
  with how far the underlying must move to reach the trade's target. The
  line reads, for example, "Room up to the call wall at 5,850 (0.4%); 7 of 10 big names
  have room", or says the wall is inside the target. The **breadth** part counts how
  many of the ten big names have the same room, in percent of their own price. If the
  data has no gamma reading (Schwab sometimes sends none), the walls are not trusted
  and the line says "No usable call wall for SPY (no gamma reading)" (or put wall, for a down call) instead of guessing.
- **Under each trade** the card names any wall that sits between the entry and its
  target or stop ("Target is beyond the call wall at 5,850").
- **Today's calls** lists every slot made today: the time, per symbol the direction, the
  highlighted trade (or a dash), the **chance of target** for the trade the call names
  ("Chance 47.12%") and any note. A call built without fresh bars for some input says
  which.
- **When a call stops being current.** A call is current until the next slot or until
  its own hour is up, whichever comes first. After that it reads **Last call ... past**
  (the next slot is overdue) or **Last call ... over** (its hour is up), and is drawn
  muted. The 13:51 call says it is the **final call of the day** and names the next
  session's first call. A last slot where every symbol was flat (no trade) still reads
  over once its own hour is up. The page rechecks the clock every 30 seconds, so an open
  tab never keeps showing a stale call as current. A list from an earlier day says whose
  day it is, is not today's, and draws its highlighted trades without the green.
- **Half days.** On a day the market closes early (the day after Thanksgiving and
  Christmas Eve, at 12:00 CT; the dates are in Settings → Configuration → Market hours
  & schedules → Half days) no call is made whose hour would run past the close: the
  last call is 10:51, and a later slot says "The market closes early today". Add next
  year's half days there.
- **Refresh and the 15-minute calls.** Refresh never makes an off-slot call. Inside a
  slot's five-minute window it fills in any symbol that slot has not published yet;
  outside a window it only puts today's published calls back on screen. A slot missed by
  more than five minutes is skipped, not made up later.
- **Scorecard, intraday part.** Each evening every intraday call is graded the same way as
  the morning ones. The scorecard then shows, per symbol and per block, **Edge calls**
  and **Cautions** as above, and the long-with-the-move trade's win rate split by the
  recorded confirmation word, each beside the **days** it rests on. That split is the
  first, informal look at whether the word helps; with a few weeks of data it says almost
  nothing. The chance of target is not graded here: the weekly check described below is
  its test.

### The chance of target

Every call carries one figure for each of its four trades: **the chance that the trade
wins**, counted the way the usual win rate counts a win (+50% before −50% of the price
paid, inside 60 minutes; for a credit spread, keeping half the credit). The 08:36 call
carries it too, worked from the premarket inputs. The top table shows it for the trade
the row names; the **15-minute call** and **08:36 call** cards show all four, in a
**Chance of target** column beside the usual win rate.

- **What goes into it.** Every factor except dealer gamma is read for the direction of the call, so a positive
  reading means "agrees with the call": the price reading you already see (the move since
  the open, the side of VWAP, futures, the volatility index, the sector funds, the big ten's
  breadth); the **slope of the 20-bar moving average** and **momentum (RSI)**, each on the
  **5-minute** chart (counts most), the **15-minute** chart and the **hourly** chart; the
  **dealer read** (room to the wall, the big names' room, and which side of the gamma flip
  the price is on); **net premium**; **options flow**; **market sentiment**; and, for the
  15-minute calls, the part of the day (morning, midday or afternoon).
- **Dealer gamma, at midday and in the afternoon.** A 15-minute call in those hours also
  reads whether the dealers' net gamma is negative or positive, shown in words: *negative:
  moves run* or *positive: price held*. In a study of past calls the long trades, up or
  down, won more often on negative gamma at those hours, which fits price travelling
  further. It says nothing about which way, and it is a gap in win rate, not a profit.
- **Each factor has a weight, and the weights are learned, not set by hand.** The app
  starts every weight at an **assumed** value (a small push the right way for a factor
  that usually helps) and then lets the stored days move it. A factor with months of
  history, such as the price reading, the moving-average slope and momentum, is moved a long way
  by its own days. A factor with only a few days (flow, sentiment, net premium and the
  dealer read are recent) stays close to its assumption until it has more. The weights are
  **refitted every Saturday morning at 08:00 CT**, after the week has been graded, and a
  refit never changes a call already shown: a call keeps the chance it was made with.
- **A missing reading never counts against a call.** When a factor cannot be read (Schwab
  sent no gamma reading so there is no wall, there is no flow list, a bar is missing), it
  adds nothing either way.
- **What moved the chance.** Open a symbol's section. Under its 15-minute call (and its
  08:36 call) a table lists every factor, the largest push first: its **reading** for the
  call, how many **percentage points** it moved the chance for the trade with the call, the
  **days of history** its weight rests on, and **assumed** where its weight still rests
  mostly on the starting assumption (less than half of it learned from data): the push is
  still the starting guess, not a measurement. Flow, sentiment, net premium and the dealer
  read are held close to their assumption, so they can stay assumed after many days. Read a big push on an
  **assumed** factor with caution: nothing has tested it yet.
- **The line behind the icon.** Hover the icon beside the figure: *fitted Oct 25 · beats the usual rate on unseen days: no.*
  Every refit tests the chance the way the bucket study tests an edge: week by week, it is
  fitted on the earlier weeks and scored on the next, which it has never seen, against the
  plain usual win rate. **yes** means it did better by a clear margin over the weeks tested;
  **no** means it did not (or there are not yet enough weeks: the test starts after 8 weeks
  of history). **no** is an honest answer, and a common one: it says to trust the usual rate
  beside it at least as much. A dash with *not fitted yet* means no weights are stored.
- **It is not a signal.** The four trades, their rules, the **Measured edge** and
  **Caution** marks and the usual win rates are unchanged; the chance is a new column beside
  them, and a high chance on a **no** line has not been shown to be better than the usual
  rate.

> The win rates are counted over **every** stored morning, and the premiums are
> modelled, so read them as how often a method like this has worked, not as a promise
> of fills. What is **walk-forward tested** is whether a bucket beats its usual rate:
> that test is what marks a **Measured edge** or a **Caution**.

## Strategy Finder

**Route:** `/options/swing`. Its own row on the main menu, directly under the
Options group — it has no tab strip.

A focused, on-demand scan for one symbol. It builds every strategy it can for that
symbol — eight groups, always all of them — on **every expiration** in your range,
across the whole option chain, and ranks them on one score. The page reads top to
bottom: the scan bar, a summary of the scan, strategy chips, up to four
top picks, and the full ranked list.

**The scan bar**

- **Symbol** — type a ticker and press **Scan**. Enter, or tabbing out of the box,
  scans too.
- **Expiry** — six presets set the **DTE min / max** boxes (days to expiration)
  beside them:

  | Preset | DTE min – max |
  | --- | --- |
  | **1–2 wk** | 7 – 14 |
  | **2–6 wk** | 14 – 42 |
  | **1–3 mo** | 30 – 90 |
  | **3–12 mo** | 90 – 365 |
  | **1 yr+** | 365 – no limit |
  | **All** | 0 – no limit (the default) |

  A blank **DTE max** box reads *no limit* and means it: every listed expiration is
  scanned, however far out. A blank **DTE min** counts from today (0). Type in
  either box and the preset lets go, so a range you set by hand is never shown
  under a preset's name. A wider range finds more candidates.
- **Risk style** — how far out of the money the options the Finder **sells** sit,
  on both the put and the call side. A smaller delta is safer but pays less.

  | Style | Short-leg delta |
  | --- | --- |
  | **Conservative** | 0.05 – 0.10 |
  | **Balanced** | 0.10 – 0.20 (the default) |
  | **Aggressive** | 0.20 – 0.30 |

  If you edit the delta fields under **Advanced** by hand, the picker clears and
  shows **Custom**.
- **Advanced — delta bands and credit floor** (collapsed) holds the exact numbers:
  - **Put Δ** and **Call Δ** min / max. The bands place every option the Finder
    sells out of the money: the credit spreads, the short put and short call, the
    short strangle, and the call in a covered call or collar. They do not move a
    straddle's or butterfly's shorts, which sit at the money by definition.
  - **Min credit %** — it applies to the credit spreads only.

Changing the preset, the risk style or the Advanced fields does **not** rescan;
press **Scan** when you are ready.

**While it scans**

The top-pick cards turn into grey placeholders reading *Scanning SPY…* — always the
symbol you asked for, never the previous one — the old list is cleared, and a
spinner counts the wait in seconds: *Scanning SPY… 12 s*. Reading a whole chain
takes time. Measured during market hours with the **All** range:

| Symbol | Expirations | About |
| --- | --- | --- |
| NVDA | 25 | 14 s |
| SPY | 34 | 26 s |
| SPX | 56 | 40 s |

The service handles one request at a time, so a Calculator or Simulator load you
start during a scan waits behind it.

The spinner stays up until the answer lands — including the answer for a scan that
failed, which arrives as soon as it fails (that can be after the chain has been
fetched, about 12 seconds on SPX). Only if nothing at all has come back after
**3 minutes** (the service is down, say) do the cards become one still card and the
page says *The scan is taking longer than expected. It will appear here if it
finishes; if nothing arrives, check System Status and scan again.* A late result
still appears. Whatever lands belongs to the scan you asked for — same symbol, same
settings.

**When the chain is large, it asks first**

If your range holds **more than 30 expirations** — SPX lists 56 with **All** — the
Finder asks what to load before it fetches anything. The top picks give way to one
card, *SPX lists 56 expirations in this range. Choose what to scan:*, with four
buttons. Each shows how many expirations it keeps and a rough wait, worked out at
about 0.75 seconds an expiration:

| Button | Keeps | SPX, All |
| --- | --- | --- |
| **Next 30 days** | expirations up to 30 days out | *Next 30 days · 23 · ~17 s* |
| **Next 90 days** | expirations up to 90 days out | *Next 90 days · 35 · ~26 s* |
| **Monthlies only** | Schwab's standard monthly expirations — not the weeklies, quarterlies or month-end ones | *Monthlies only · 19 · ~14 s* |
| **Everything** | every expiration in the range | *Everything · 56 · ~42 s* |

Every choice counts only expirations inside your DTE min / max, and a choice that holds
none is greyed out. While the card is up, the summary's count line reads *56
expirations — choose what to scan* and the list reads *Choose which expirations to scan
for SPX.*

- **Click a button** and the scan runs as usual, spinner and all, for that symbol.
- **The pick is remembered for that symbol** while the page is open (it is not saved
  when you leave): scan SPX again and it uses the same choice without asking. Another
  symbol has its own pick, or none.
- **After a scan with a choice**, the count line ends *Scanned 19 of 56 expirations ·
  Monthlies only*, with a **Change** link beside it. Change brings the card back;
  nothing rescans until you pick.
- **A range of 30 or fewer expirations never asks**, and ignores a remembered pick:
  everything in it is scanned, and the *Scanned … of …* part is not shown.
- **A pick can hold nothing** in the range you ask for next — *Next 30 days* on SPX
  with DTE min at 31, say, where 33 expirations are in range and none is within 30 days.
  The count line ends *Scanned 0 of 33 expirations · Next 30 days*, and the list says
  *Next 30 days holds no expirations in this range for SPX — use Change to pick
  another.*
- **A pick builds only its expirations**, so calendars and diagonals pair only within
  them: *Next 30 days* keeps the later month within 30 days, and *Monthlies only* pairs
  a monthly with a later monthly.
- **The volatility read does not change with the pick.** The Vol Rank, implied
  volatility and expected move every idea is scored against are those of the whole
  chain; the expiration they come from is loaded for that alone.
- The **Income Window** never asks.

**The summary strip**

After every scan — an empty one included — one strip names:

- the **symbol** and its **price**. The price shows even when no ideas came back,
  so an empty answer still reads as an answer about that symbol; when no price
  could be read it says **Price unavailable**, never $0.00;
- the **market view** the scan inferred, as pills — the direction, how strong the
  conviction is, and the volatility regime;
- the **Vol Rank** (one value per scan, so it lives here rather than on every row);
- a **count line**, for example *16 ideas · 6 below the quality bar · 3 where premium
  is too cheap to sell · 40 lower-scoring ideas not shown*. The cut counts are
  different reasons, explained below. The idea count always shows, even at *0
  ideas*; the cut and not-shown counts are left out when they are zero. When part
  of the chain could not be fetched the line adds *2 expirations could not be
  loaded* — the ideas shown come from the rest of the chain. When the scan itself
  failed, the whole line reads **Scan failed**;
- when the list holds **no credit spreads**, a line under the count saying why —
  for example *Credit spreads: none of 209 short strikes in the delta band made a spread — 82 credit below the minimum, 63 credit too small for the short strike's delta, 49 outside the expected-move window.* Those spreads are turned down before scoring, so
  the counts above cannot show them.

**Strategy chips**

One chip per strategy group, each with how many ideas it holds, plus **All**.

- Click a chip to show **only** that group; click more chips to add them.
- Click a chosen chip again to remove it. Removing the last one — or clicking
  **All** — shows everything again.
- Chips **filter instantly**: every scan already built all eight groups, so nothing
  is rescanned. The cards and the list both follow the chips.
- A new symbol starts back at **All**.

**Only clear**

The switch beside the chips hides every idea that is not fully clear on the
checklist — blocks, cautions, and anything the checks could not finish (see *Using
the checklist to pick a trade* under **Option Signals**; the checks are the same
nine). Two things to know here:

- It filters the **ranked list only**. The top-pick cards go on showing the best
  idea from each group, so you can still see what was rejected and why.
- The count line says what it hid — *3 of 40 shown · 37 hidden by Only clear* —
  and, while a strategy chip is on, counts against that chip rather than the whole
  scan: *3 of the 20 in the chosen strategies shown*.

Nothing is re-scanned when you flip it, and the checks themselves refresh on their
own without re-scanning either.

**Top picks**

Up to four cards: the best-scoring idea from each **different** group among what
the chips are showing comes first — so four near-identical spreads never crowd out
the comparison. When fewer than four groups are showing (you clicked one chip, say),
the spare cards go to the next-best ideas by score, so a single group still fills
all four. Each card shows:

- the strategy, its **score** badge and **grade**;
- the expiration and its days to expiry (`2026-10-16 (8)`), and an **Earnings** badge —
  *Earnings Nov 19* — when the company reports before the trade expires (see
  **Earnings** below);
- the legs, written like `L 100 shares / S 105.00C` (`S 2×100.00C` is two contracts, a
  butterfly's middle; a leg on a later expiration carries its date — a calendar
  reads `S 100.00C / L 100.00C 2026-11-13 (36)`);
- a **payoff shape** — a small picture of what the trade makes or loses across a
  range of prices at its (nearest) expiration: **green** where it profits, **red**
  where it loses, a **dashed line** at zero and a small **tick at today's price**.
  It is a shape, not a chart to read values off;
- a **split bar** — **max loss** in red growing left from the middle, **max profit**
  in green growing right, both drawn against the larger of the two, with the dollar
  figures underneath. It shows the shape of the bet at a glance: a butterfly is
  mostly green, a covered call mostly red. A side with no limit fills its half and
  reads **∞**;
- a **probability-of-profit bar**, 0–100%: **amber** under 40%, **blue** from 40%
  to 60%, **green** over 60%;
- the **cost** — `$195.00 debit`, `$804.00 credit`, or `$54,058.00 debit for 100 shares`
  when the trade holds stock;
- **Calculator**, and **Paper** where the Paper Ledger can record the trade (see
  below).

Click anywhere else on a card to open it in the detail panel.

**The ranked list**

Every idea the chips show, best score first:

| Column | What it shows |
| --- | --- |
| **Strategy** | the name, with a small payoff shape beside it, and an *Earnings Nov 19* tag when the trade is open through a report |
| **Score** | the 0–100 score, coloured by zone |
| **Strikes** | each leg in short form, e.g. `L 765.00P / S 761.00P` (long 765 put, short 761 put); a leg on a later expiration adds its date, and a share leg reads `L 100 shares` |
| **Expiry** | the expiration as a full date with its days to expiry, `2026-10-16 (8)` |
| **Cost** | debit or credit in dollars, with *for 100 shares* when stock is held |
| **Max profit** | in dollars, or **∞** when there is no limit |
| **Max loss** | in dollars, or **∞**; a naked short also carries an *undefined risk* tag |
| **Probability of profit** | a small bar plus the percent, in the same colours as the cards |
| **Checks** | the go / no-go checklist's verdict for that idea, in one chip — *Clear · 7 of 9*, *2 cautions*, *Blocked*, *Partly checked*, or a dash until the checks have run. Hover for the whole sentence — or, on a caution chip, for the cautions themselves; click the row to read all nine lines in the detail panel. This column does not sort, and neither does the Option Signals screen's |
| **Grade** | quality grade; hover it for the reason |

Click a row to open it in the detail panel; the panel's footer holds the three
actions, **Expected Move**, **Calculator** and **Paper trade** (only where allowed),
as on Option Signals.
Click the Strategy, Score, Expiry, Max profit, Max loss or Probability of profit header to
sort by it. The list shows **50 rows a page**, with page controls underneath; a sort
covers the whole list, not just the page you are on, so page 2 carries on where
page 1 stopped. A new scan, or a chip click, starts back on page 1 and keeps the
sort you chose. The list grows with the page rather than scrolling in a short box.

**When the list is empty**, it says why. It names the symbol, and the price when one
was read (with no price the words *at $…* are left out); a failed scan names the
symbol only:

| Message | Meaning |
| --- | --- |
| *No strategies cleared the quality bar for SPY at $764.48.* | ideas were built, and every one failed the bar |
| *No strategies for SPY at $764.48 — premium is too cheap to sell.* | every idea left would have sold premium, and this symbol's premium is historically cheap |
| *No option chain came back for SPY at $764.48.* | the option chain did not arrive — a mistyped symbol reads this way too |
| *SPY at $764.48 has no expirations in this expiry range.* | nothing is listed from today up to your DTE max (plus two days). DTE min is not considered here — if expirations exist but all fall below your DTE min, you get the *could not be built* message instead; lower DTE min or raise DTE max |
| *No strategies could be built for SPY at $764.48 in this expiry range.* | none of the above: nothing could be built |
| *The scan for SPY failed. Check System Status and scan again.* | the scan itself broke |

**The detail panel**

The Trade detail panel beside the list starts **closed**, so the list keeps its
width, and opens whenever you click a card or a row. A new scan clears it. It opens
with the **checklist** — the nine checks behind the row's chip, one line each — and
says *Checking…* for the moment it takes to read them. If the idea you are reading
drops out of the results, the checklist says *This trade is no longer in the scan's
results — the details below are as it last read*, so the panel is never a verdict on
a row that has gone. The legs,
breakevens and bias live here rather than in the list, and they read the way the
position is held: a share leg is **Buy 100 shares**, a calendar or diagonal lists
each leg with **its own expiration date** (and drops the single "Exp" line, which
would name only the near month), **every** breakeven is shown — a straddle or
butterfly reads `$95.20 / $104.80` — a butterfly's middle reads `Sell 2× 100.00 C`, and
a position holding shares states its dollars **per position** rather than per
contract.

**The eight strategy groups**

| Group | Builds | How the strikes are picked |
| --- | --- | --- |
| **Directional** | long call, long put, short call, short put | long legs near 0.55 delta; shorts at the middle of your delta band. The short put is the cash-secured put |
| **Spreads** | call debit, put debit, put credit, call credit | debit spreads buy ~0.60 delta and sell ~0.30; credit spreads use your delta band and **Min credit %** |
| **Neutral** | iron condor | built from the credit spreads |
| **Straddles & strangles** | long and short straddle, long and short strangle | straddle at the money; long strangle buys both sides near 0.30 delta; short strangle sells at the middle of your delta band |
| **Butterflies & condors** | call butterfly, put butterfly, iron butterfly, call condor, put condor | body at the money; wings the same distance either side, the listed distance nearest half the expected move. A condor's shorts sit one wing out, its longs two |
| **Calendars** | call and put calendar, call and put diagonal | calendar: same at-the-money strike, near month short, later month long. Diagonal: short the near month near 0.30 delta out of the money, long the later month near 0.70 delta in the money |
| **Stock + options** | covered call, protective put, collar | one 100-share lot at today's price; the sold call at the middle of your call delta band, the bought put near 0.25 delta |
| **Ratio spreads** | call backspread, put backspread | sell one option near 0.50 delta, buy two of the same kind near 0.30 delta further out, on the nearest expiration. Not built when it would cost more than a quarter of the distance between its strikes |

Things worth knowing before you read the results:

- **Calendars and diagonals need two expirations inside your DTE range** — the
  near one at least **7 days** out, the later one the expiration nearest **four
  weeks** after it, and at least a week after it. A narrow range, such as the
  **1–2 wk** preset, often holds no such pair and builds no calendar; pick a wider
  preset or raise **DTE max**. No extra data is fetched for them.
- **Every structure is built on every expiration in your range** (in your pick, when
  a large chain asked), not only the nearest one — a calendar or diagonal takes each
  expiration in turn as its near month.
- **Only the best 25 of each strategy are listed.** A whole chain can produce
  hundreds of ideas, so after the quality bar the Finder keeps the 25
  highest-scoring of each strategy — for example the best 25 call debit spreads
  across every expiration — and counts the rest in the summary as *lower-scoring
  ideas not shown*. Narrow the expiry range to see a different 25.
- **Straddles, strangles, butterflies, the iron butterfly, condors and the share
  structures skip expirations less than 7 days out.** With **DTE min** at 0,
  none of them is built on a 0–6 day expiration; the floor applies by itself, so
  there is no need to raise DTE min for it. Directional trades, the debit and
  credit spreads and the iron condors are built on those near expirations too.
- **Nothing is built off-centre.** When the at-the-money strike is missing from
  the chain, the straddles, butterflies, condors and calendar are skipped rather
  than moved to the next strike.
- **Some candidates are skipped on purpose:** a short strangle or covered call
  whose sold option would sit above your delta band's ceiling; a protective put or
  collar whose put is under 0.10 delta (a collar also needs its call at 0.05 or
  more); a diagonal whose short is outside 0.15–0.45 delta or whose cost reaches
  the width between its strikes; a long butterfly or condor priced for a credit or
  costing its whole wing, and an iron butterfly priced for a debit or taking in its
  whole wing. Wide quotes can put the mid prices there, and those prices are wrong
  rather than the trade good.
- **Earnings:** a trade still open when the company reports is **kept and
  tagged**, not dropped — *Earnings Nov 19* on its card and beside its name in the
  list, with the year added when the report falls in another year. A report can
  move the stock sharply either way, so read the tag before you trade it. A
  calendar or diagonal is checked against its **later** expiration, because the
  back month is still open when a report lands after the near month expires. The
  Option Signals and the Income Window drop these trades instead of tagging them.
- **Below the quality bar** counts candidates that were built and scored but did
  not clear the bar. That count is what tells "everything failed" apart from
  "nothing was found".
- **Too cheap to sell** counts trades that would **sell** premium, dropped because
  this symbol's option premium is historically cheap; trades that **buy** premium
  are kept. A low-premium symbol correctly shows long calls, long puts and debit
  spreads instead of credit spreads.
- ⚠ **On fairly priced options, the short straddle and the covered call are built
  but nearly always cut.** Both win too rarely for the bar that premium-selling
  trades must clear, so they are counted in the summary's **below the quality bar**
  figure rather than listed. When options are priced **rich** — well above the
  volatility the odds are worked out from — a short straddle's bigger credit can
  carry it over the bar, and it is listed; the covered call stayed cut in every case
  tested. The Calculator still builds both. Long straddles and strangles usually
  pass only as **Marginal**.

**Paper** (on a card) and **Paper trade** (at the foot of the detail panel, for the
row you clicked) appear only for
trades the Paper Ledger records correctly: credit spreads, iron condors, long calls
and puts, debit spreads, and the call and put **butterflies and condors**. A debit
trade that arrives with no debit to pay is refused rather than booked as free.
Straddles and strangles are for study only and have no button; neither do the iron
butterfly, calendars, diagonals or the share structures. A trade the button takes
is still checked against the Paper Ledger's risk limits — the Paper trade box shows
each limit before you send — and a message says if it was not opened and why (see
*Risk limits on new trades* under **Paper Ledger**).
The Paper Ledger has no earnings check, so a trade tagged *Earnings* opens there
like any other.
**Calculator** carries every
idea, calendars (both expirations) and share legs included — but clicking an
expiration pill on the Calculator afterwards moves **every** option leg to that date,
which collapses a calendar.

## Overview

**Route:** `/trade`. The first tab of the Trade Analyzer group. The same command
bar sits at the top of all four tabs (Overview, Evidence, Rank Board, Trade
Plan), so the symbol you commit on one is the symbol on the others.

The command bar is persistent: a **Symbol** box, the company's name, its
**Sector**, **Industry** and **Sub-industry**, the last price and its change, and the
multi-timeframe bias (**MTF bias**). The header line above it names the fitted
model the numbers came from. Type a ticker and press **Enter** (or tab out) to commit it -
the box is ringed in amber while your typing differs from the committed symbol, so a
half-typed ticker never looks like the thing on screen.

Sector, Industry and Sub-industry come from the list of US listed stocks kept on the
server. A dash in any of them means the list has nothing for that symbol, which is
normal for a fund or an index. The sector and the industry are Yahoo Finance's
(Morningstar's classification, for example Technology and Software - Infrastructure).
The sub-industry is the company's SEC filing code, a different and older system, so
it is not always a finer cut of the industry.
Clearing the box and leaving it reverts to the last good symbol rather than blanking
the desk.

Two report buttons sit in the header line, at its right, and each opens a separate
screen in a new browser tab once its report is ready:

| Button | Opens |
| --- | --- |
| **Deep Dive** | The EquityDeepDive quantitative report for the committed symbol |
| **AI Query** | A copyable chat prompt describing the symbol, for pasting into Claude |

They act on the **committed** symbol, so commit first if you have just typed a new
ticker.

The screen itself reads top to bottom:

- **Market state** with a chip per side - *long cleared*, *short relative only*, and
  so on. These are the same gates the rest of the app applies.
- **Short Term (1-8 weeks)** - a **recommendation** first: an action (Buy, Buy
  paired, Sell short, Pair short, Stand aside or No trade), a confidence chip, and
  one line saying what to do. The action combines the model's ranking with what the
  market permits, so a bottom-ranked name can read "Pair short" rather than "Sell
  short" - the model predicts it will lag the S&P, not that it will fall. Beneath
  the rule the **ranking** remains as information: the band on its rail and what
  that band has historically been worth. Two cards below say what each side is
  permitted and why.
- **Long Term (months+)** - the verdict with its six factor scores on centred bars.
  A bar to the right of the middle line is a positive contribution, to the left
  negative, and a factor with no data reads **n/a** with no bar at all.
- **Dealer positioning & volatility** - put wall, flip, spot and call wall on one
  ladder, over the volatility stats. The ladder is **absent entirely** when the
  data is not collected or is stale, because a drawn ladder is a much stronger
  claim than a missing one.
- **Top 5 in *the symbol's industry*** - the five biggest and most actively traded
  stocks in that industry, each with its rank, company name and market value. The
  symbol on screen is highlighted when it is one of the five, and the line on the
  right of the heading gives its own place ("COIN ranks 4 of 173"). The rank is
  popularity - average dollar volume blended with market value, refreshed every
  Saturday - and is **not** the model's opinion of those stocks; for the model's
  ranking open the **Rank Board**. The heading reads "All 3 stocks in ..." when the
  industry is smaller than the list, and the panel is absent for a symbol with no
  industry. The number listed is a setting (*Settings -> Configuration ->
  Listed-stocks re-rank*).

---

## Evidence

**Route:** `/trade/evidence`.

The reasoning behind the Position verdict. Each validated factor appears with its
**z-score** against today's cross-section, its **weight**, a zero-centred
**contribution bar**, and its **IC** - the historical information coefficient. The
weighted composite is footed at the bottom, and it is the sum of the contribution
column.

Two cards sit alongside, and they answer different questions:

- **Model track record** - the artifact, its out-of-sample IC, which weight set
  scored this symbol, and the live tracking line. The amber callout carries the
  loudest thing the model has to say about itself: how much of its weight sits on
  volatility factors.
- **This name's history** - the last five reads of *this symbol* and what followed.
  A read whose 20 days have not elapsed shows **pending** rather than a number.
  Five reads can never support a correlation, which is why this is a list of
  outcomes and not a statistic.

---

## Rank Board

**Route:** `/trade/board`. The third tab of the Trade Analyzer group.

Where the **Overview** judges one stock you already have in mind, the **Rank Board**
runs the same model across every name in its universe and sorts them — so you can
start a session by seeing what is best and worst today, then analyze the ones worth
a closer look.

**Deciles** are today's ordering: decile 10 is the strongest of the current
cross-section, decile 1 the weakest. **Long candidates** and **Short candidates** are
those two ends.

Each pool carries a line explaining its own state, and it is worth reading before
acting on the list:

- **"Express these RELATIVE…"** means the market filter has not cleared the short
  side. The model predicts return *versus the S&P 500*, so a bottom-decile name in a
  rising market is expected to **lag the index**, not to fall. Pair it against the
  index rather than shorting it outright.
- **"Too few names in today's cross-section…"** means the universe is too small to
  form deciles — a data limit, not a verdict on the market.

**Gated rows stay on the board** with their reasons shown, because "the top-ranked
name reports earnings in two days" is exactly what you want to see. The line under the
header tells you which gates were checked here; it is fewer than the Overview
tests, so an unmarked row has not passed everything. **Hide gated** leaves only
the ungated rows on screen; press it again to bring the rest back.

⚠ **Read the amber line before you read the ranking.** It states how much of the
model's weight sits on volatility, and that is currently about half — meaning **the top
of this board is the highest-beta end of the universe**. That ordering has historically
worked while the market rose and inverted when it fell. Use the board to pick what to
research, not as a ranked buy list.

The board rebuilds itself once a trading day before the open (07:10 CT as shipped;
Settings → Configuration → Swing model refit → *Rank Board daily rebuild*), and
the model paper book follows it. **Rebuild** forces a fresh scoring run at any
time; one pressed earlier that day means the morning rebuild is skipped.

### The model paper book

Below the board sits an isolated **paper book** that follows the board's own
pools, so the model builds a track record without you placing anything. It opens
the ungated names from each pool, applies the Trade Plan's stop, target and
20-trading-day time stop, and reports **long and short separately** — a model
carried entirely by its longs is a different thing from one that works on both
sides.

Two details worth knowing before reading its P/L:

- It trades the **underlying stock**, not the options structure the Trade Plan
  suggests. A spread's time decay and volatility swings would swamp the actual
  question, which is whether the ranking works.
- A **relative** short is held as a pair against SPY. The model predicts return
  versus the index, so that is what the book measures; holding it outright would
  be recording the market's direction instead.

It is paper only, and separate from the other paper books.

---

## Trade Plan

**Route:** `/trade/plan`.

Two cards. The left one is the plan when a side is cleared: structure, legs, entry
zone, stop, target, **time stop** and events. The time stop is highlighted in indigo
because it is the model's own 20-trading-day horizon and nothing else in the app
enforces it - past that date the read is unmodelled.

The plan names a structure and a tenor, never strikes, so the card ends in two
buttons that take it the last step. **Find strikes** opens the Strategy Finder on
the symbol, which builds concrete trades you can paper-trade. **Open in
calculator** opens the Calculator with the plan's structure selected; it is
greyed out when the plan names no options structure.

The right card is the other half, and it is always shown. It states plainly why
there is no trade (or why one side is refused), lists **what would change it**, and
tells you **how to express the view anyway** if you want the exposure - usually as a
pair against SPY, since relative return is what the model actually predicts.

---

## Cross-page actions

Three buttons act on the signal you clicked. They sit at the foot of the Trade
detail panel (the Strategy Finder's top-pick cards carry **Calculator** and
**Paper** as well):

| Action | Available on | Effect |
|--------|--------------|--------|
| **Calculator** | Option Signals, Strategy Finder | Opens the Calculator pre-filled (strategy, symbol, expiry, strikes, premiums, IV) and runs it. |
| **Paper trade** | Option Signals, Strategy Finder | Asks for a quantity, showing each of the ledger's risk limits in green (fits) or red (breaks) for that quantity, then creates a Paper Ledger trade if it fits. A message a moment later says it opened, or why not. Stays on the current page. |
| **Expected Move** | Option Signals, Strategy Finder, Paper Ledger, Captured, Calculator | Opens the Expected Move chart in a new browser tab, pre-filled and drawn. |

---

# ACCOUNT — what do I own?

Your real holdings, and the day's results.

## Portfolio

**Route:** `/portfolio`.

Your live Schwab portfolio, with sector context and a performance scorecard.

- A **status bar** — Refresh button, proxy up/down, live-stream on/off, holding
  count.
- **Holdings** tab — one card per Schwab account (named by its live-order alias,
  else *Account 1*, *Account 2*; an account with *IRA* in its name is shown
  after the others), led by its **Free Cash** and **Net Liquidity**
  (Free Cash + Market Value), then the account's totals and its **Shares** and
  **Options** in separate tables. Shares: Symbol, Name, Shares, Current price,
  Trade Price, Unrealized P/L $ and %, Day P/L. Options: a credit or debit
  **vertical spread is one row** (Name, Strikes, Expiry, Contracts, Current
  price, Trade Price, Unrealized P/L $ and %, Day P/L, Progress); an unpaired leg is its
  own row. An option's **Day P/L** runs from yesterday's close for what was held
  overnight and from the fill for what was traded today. Click a column heading to sort a table (again to reverse it, a third time
  for the original order); each table keeps its sort through a refresh and a page
  reload. Two spreads that are one trade are also **one row**: a debit and a
  credit spread that share their short strike, with equal wings, show as a
  **butterfly** (what a debit spread becomes when you sell a credit spread
  against it), and a put credit spread with a call credit spread as an **iron
  condor** (an *iron butterfly* when the two short strikes are the same). A
  debit and a credit spread of the same right with equal wings, side by side
  (bought 330 / sold 327.50 and sold 322.50 / bought 320 puts), show as a **put
  condor** (or **call condor**), the trade Schwab fills as one condor order. A
  credit spread with as many more of its long leg again shows as a
  **backspread**. They
  must be in the same account, on the same expiration, with the same number of
  contracts. The row's prices are the net of all its legs, and its strikes are
  listed low to high, red where you are short and green where you are long.
  Progress, the stop notices and Rescue then judge it as one trade at that net
  price. A working stop order you placed on just one of the two spreads no
  longer counts as the combined trade's stop, so it is measured against the
  computed stop instead. To see the two spreads apart again, switch off *Show
  a butterfly, iron condor or backspread as one row* under Settings → Configuration →
  *Portfolio* → *Holdings*. Option marks and P/L update live; gains are green and losses red,
  and an option expiring today has its expiration highlighted in amber.
- **Sectors** tab — your sector weights vs the benchmark.
- **Performance** tab — per-position letter grades (Return / Capital / Risk /
  Entry), a composite, annualized return, vs-sector, and drawdown. Click a row to
  see its **advisory suggestions** below the table.

P/L streams live tick-by-tick; press **Refresh** to rebuild sectors and grades.

### Trade progress — how each option trade is doing

The last column of each account's Options table, **Progress**, says in a word
how each open option trade is doing (a vertical spread is one trade). Hover
over the word for where the trade stands. It places the trade's
current price between three prices: the price it **opened** at, its **target**
(the take-profit percentage of your ThinkorSwim orders: 50% below a credit, 70%
above a debit as shipped) and its **stop** (the same stop the stop notices use:
your working stop order at Schwab, else the one worked out from your
ThinkorSwim stop percentage).

| Progress | Meaning |
|---|---|
| **Target reached** | The price is at or past the target. |
| **Near target** | 80% or more of the way from the opening price to the target. |
| **On track** | In profit, short of that. |
| **Little change** | Within 10% of the way either side of the opening price. |
| **Behind** | Losing, less than half way to the stop. |
| **At risk** | Half way or more to the stop, or losing with 2 days or fewer left. |
| **Past its stop** | At or through the stop. |
| **No price** | No usable price right now. |

The hover text (*where it stands*) gives the numbers: the price now, the price it opened at, how
far along it is, the stop and where that stop comes from, and the days left. A
trade sold for 1.00 that costs 0.75 to buy back is "50% of the way to the 0.50
target".

**Exits for a trade with none.** A trade with no working stop or no working
take-profit at Schwab has an **Exits** button in the last column, left of
**Review**. It opens the same window the *Order filled* banner does (see
*Sending a live order* → *After the fill*): the missing exit or exits as
ThinkorSwim lines behind **Copy** buttons. They are priced off the fill when the
app sent the order and watched it fill today, and otherwise off the price the
position opened at as Schwab holds it (its average cost, fees included). Once
both a stop and a take-profit are working at Schwab, the button goes, and it
comes back only if both are gone again. It is shown only where the app reads the
account's orders (Settings → Configuration → Portfolio → stop notices set to
*schwab*), and never for an account left out of that reading, such as the IRA.

**Rescue an at-risk trade.** A trade whose progress is *At risk* has a
**Rescue** button at the far right of its row. Click it and a window opens on
the Portfolio page, named after the trade, with the rescue choices for it,
best first: close it, close part of it, roll it down or out, narrow it, and so
on. They are the same choices the Rescue page's *Ad-hoc Trade* tab gives for
the same trade, priced from the live option chain when you click.

**What each choice can still make or lose.** Under the cash line every card
says where the whole trade can end up if you take that choice:

| On the card | Meaning |
|---|---|
| **Worst case** | The most the whole trade can lose by expiry. *Unlimited loss* when there is no floor. |
| **Best case** | The most it can make. *Unlimited* when there is no cap. |
| **Expected result** | The average of every ending the option prices allow, each weighted by its chance. It weighs a narrow zone that pays a lot against a wide zone that pays a little. |
| **Chance of profit** | The chance the whole trade ends above zero. |
| **Chance it beats closing now** | The chance it ends better than taking the close at the top of the menu. |
| **Locks in** | A close leaves nothing open, so it has one result and no chance. |

"The whole trade" means everything since you opened it: the cash you opened
with, the cash and commission of the choice, and what is left at expiry. A
roll that pays 2.55 to move a spread you sold for 1.00 starts 1.55 behind, and
both its worst and its best case include that. So a best case can be a loss,
and its chance of profit is then 0%; the chance it beats closing now is the
number to read for such a choice. The line **If you do nothing**, above the
cards, gives the same figures for holding the trade as it is.

**More choices, all with a capped loss.** Beside closing and converting, the
menu offers:

| Choice | What it does |
|---|---|
| **Roll out** | Same strikes, a later expiry: up to three dates (about 30, 7 and 21 days on), each on a listed expiry. An iron condor rolls all four legs. |
| **Roll down / up** | A credit spread moved one or two widths away from the price, same expiry. |
| **Roll the tested / untested side** | An iron condor's side nearer the price moved away, or the other side moved toward the price for more credit. A side is never moved past the price. |
| **Move the spread / butterfly** | A debit spread or a butterfly moved one or two widths toward the price; costs a debit. |
| **Broken-wing butterfly** | Sells a spread at your short strike with its far wing two widths out: more credit than the even butterfly, and more to lose if price runs through it the other way. |
| **Leg out** | Buy back the short leg only, or close one side of an iron condor. Selling the long leg is never offered: it would leave a short option with no cap. |
| **Jade lizard** | Only for a short put held on its own: sell a call spread above the price for more credit. A short call gets the mirror, a put spread below. Never against shares. |

**Raises the worst case.** A card whose worst case is below doing nothing's,
or whose loss has no floor where holding's has one, carries this orange tag.
It is not a warning against the choice: a broken-wing or a roll that pays more
time often raises the worst case to raise the chance of profit. Read the card's
figures against *If you do nothing*.

**Condor or butterfly.** A losing spread can be turned into a butterfly (sell a
second spread at your short strike: more credit, one price to land on) or a
condor (sell it further out: less credit, a zone to land in). When the menu
offers both, a box above the cards says which fits better and why:

1. The **expected result** decides. The higher one is the pick, and its card
   moves ahead of the other.
2. When the two differ by no more than 3% of the sold spread's width in dollars
   ($60 on a 10-wide spread, two contracts), it is **too close to call** and the
   **market read** decides. With no lean, there is no pick.

The market read has four parts, each leaning one way or left out when it is
not available: price above the gamma flip leans butterfly and below it condor;
a gamma wall within 1% of the butterfly's strike with 10 days or fewer left
leans butterfly; a neutral market-wide trend leans butterfly and a bullish or
bearish one condor; an earnings report before expiry leans condor. When the
expected result decides and the market read leans the other way, the box says
so. It also says when **closing now** or **doing nothing** is expected to end
better than either by more than that margin.

⚠ The expected result prices every strike at one volatility, so two fairly
priced choices often come out close, and the market read then decides. A clear
gap mostly means one of the sold options is priced richer than the other. The
market read is a rule of thumb; the app has not measured it. Every number in
it is in Settings → Configuration → *Exits & trade management* → *Rescue board
warnings*.

The chances assume the price moves the way the option market is pricing it
today (the at-the-money implied volatility for that expiry). They are an
estimate, not a forecast, and they ignore a commission to close later. A
choice the app cannot work out (a hedge with futures, a position left on two
expiries) shows none of these lines, and with no volatility reading the
expected result and the two chances are left out and the worst and best case
stay.

Each card also shows the cash the choice costs or brings in, the commission
and the legs it trades. These are your real positions, so
nothing here is applied for you and nothing is sent to Schwab. A choice that is
an order has a **Copy** button instead:

| Button | What it copies |
|---|---|
| **Copy order** | One ThinkorSwim order: a close, a part close, or one leg to add or take off. |
| **Copy close** and **Copy open** | A roll, a narrow or a convert is two orders. Place the close first, then the open. |

Paste the order in ThinkorSwim with *Order Entry Tools → Paste order from
clipboard*, check it, and send it there. It is a limit order for the day at the
price on the card, for the trade's own number of contracts, with no target or
stop attached. Because a roll is two orders, the market can move between the
close filling and the open filling.

A choice that is an idea and not an order (a futures hedge, say) has no Copy
button, and neither has one with a leg the app could not price. A trade the
rescue engine cannot read has no Rescue button. A butterfly or an iron condor
shown as one row is rescued as one trade. Which progress words show
the button, and the on/off switch, are under Settings → Configuration →
*Portfolio* → *Rescue button*.

**Review: Claude's read of any trade.** Every option trade on the Holdings tab
has a **Review** button in the last column, whatever its progress (an *At risk*
trade also has **Rescue**, in faded red, at the column's far right). It asks Claude which moves would keep more of
the gain or cut the loss from here. It takes up to two minutes. If nothing
has come back after four, the dialog says so: close it and press Review again,
and reload the page if it happens twice.

The moves are the app's own, priced from the live option chain: the rescue
menu above, and while the trade is in profit four more kinds:

| Move | When | What it does |
|---|---|---|
| **Roll up / down N widths for more credit** | A put or call credit spread in profit | Closes the spread and sells the same width one or two widths nearer the price, same expiry, while the new short stays out of the money. More credit in; a smaller move now reaches the short strike. |
| **Roll the short put / call N steps for more credit** | A short option in profit | The same for a single short option, a step of 5% of the strike. |
| **Roll up / down N steps and take cash out** | A long call or put in profit | Sells the option and buys one further out of the money, same expiry: cash comes off the table and a smaller bet stays on. |
| **Close N of M contracts (take part off)**, **Roll up / down N widths and take cash out** | A call or put debit spread in profit | Sells half the contracts, or sells the whole spread and buys one a width or two further the way it is winning, same expiry: cash comes off the table and a smaller bet stays on. The new strikes are ones the chain lists. |

A winner's close reads **Close now and keep the gain** and says what it locks
in after the commission to close; a part close reads **take part off**.

Outside the regular session the dialog says so in amber at the top: the prices
are the last close or thin quotes outside the session, some moves cannot be
priced until the open (a strike quoted 0.00 bid is no price), and nothing can be
traded before then. Claude is told the same, and says a move can be made at the
next open rather than now.

Claude is given the trade, its progress, the open profit or loss, dealer
positioning (gamma flip and walls), volatility, the next earnings report, the
market regime, the symbol's headlines from the last three days and every move
numbered **M1**, **M2** and so on. It answers with:

- **Claude's read**: where the trade stands, in a few sentences.
- **Watch**: the level or event to keep an eye on.
- **Claude's picks**: up to three moves, each with why, and the move's own
  card with its **Copy** buttons.
- **Every other move**, folded, and **What Claude was given**, the facts
  word for word.

Every figure in the dialog is the app's. If Claude writes a number the app did
not give it, its read is withheld, a line says so, and the moves are listed in
the app's order instead. The same happens when Claude cannot be reached. Nothing
is sent to Schwab. Each click is one Claude call, on your Claude subscription
when the options service has the Claude Code command line, otherwise on the API
key. The switch, the model, the number of picks, the headline window and how far
a roll looks are under Settings → Configuration → *Portfolio* → *Review button*.

**A push when the progress changes.** In the regular session, when a trade's
progress moves to *Target reached*, *Near target*, *Behind* or *At risk* and
stays there for a minute, you get one push: the trade, its new progress, what
it was before, and the same *Where it stands* sentence. Each of those is sent
once per trade per day, so a price hovering on a line does not keep sending.
A trade seen for the first time sends nothing, and *Past its stop* is left to
the stop notice below. It covers the accounts the stop notices watch. The
pushes are the **Portfolio trade progress** row under Settings → General → Push
notifications; which words send, the minute, and the on/off switch are under
Settings → Configuration → *Portfolio* → *Trade progress*.

**A summary twice a day.** On a trading day you get one push listing every open
option trade, worst first within each account, half an hour after the open
(09:00 Central) and again half an hour before the close (14:30, or 11:30 on a
half day). Each line has the trade's progress, its open profit or loss in
dollars before commissions, and the same *Where it stands* sentence; the top of
the push has the total. A trade with no price is listed and left out of the
total. With no open option trade nothing is sent, and a summary more than 20
minutes late (the app was down) is skipped. It covers the accounts the stop
notices watch. The channels are the **Portfolio summary** row under Settings →
General → Push notifications; the times and the on/off switch are under
Settings → Configuration → *Portfolio* → *Scheduled summary*. To get just one a
day, set `after_open_min` or `before_close_min` to an empty list in
`config/local/portfolio.toml`.

**Coming up.** The same hover text then says what is ahead of each trade. When
one of those lines is a warning, an amber mark follows the progress word, and
the warning is also pushed to you once while the market is open (an
assignment or pin once per day), after it has held for a minute.

| Line | When it shows | When it is a warning |
|---|---|---|
| **Earnings** | The company reports on or before the expiration date | 3 days away or fewer |
| **Ex-dividend** | The trade is short a call and the stock goes ex-dividend before it expires | 3 days away or fewer, and the call is in the money with less time value than the dividend |
| **Short leg in the money** | The stock is past a short strike | 3 days or fewer left, or 0.10 or less of time value: it could be assigned |
| **Expires today** | Expiration day, the stock within 0.5% of a short strike | Always: it could finish on either side |

*Earnings date not known* or *Dividend date not known* means exactly that: the
app's calendars do not have the date (or have not been refreshed for a week), so
do not read it as "none". Index options (such as SPX) settle in cash and cannot
be assigned, so they show nothing here, and funds have no earnings line. With no
current stock price nothing is said about assignment. The pushes are the
**Portfolio trade events** row under Settings → General → Push notifications;
the limits are under Settings → Configuration → *Portfolio* → *Coming up*.

The column describes each trade; it does not tell you what to do and sends
nothing to Schwab. Working **target** orders are not read: the target is always
the computed one. The percentages and the 2 days are under Settings →
Configuration → *Portfolio* → *Trade progress*.

### Stop notices — being told when an option trade nears its stop

In the regular session the app watches every open **option** trade in your
Schwab accounts (each row of a Holdings card's Options table; a vertical spread
is one trade) and sends up to two pushes per trade per day:

| Notice | When it is sent |
|---|---|
| **Close to the stop** | The trade's current price has 20% or less of the way left from where it opened to its stop, and has stayed there for 15 seconds. |
| **Stop reached** | The price is at or through the stop, and has stayed there for 15 seconds. A trade that goes straight through gets this notice only. |

Each names the account, the trade, its price now, the stop and the price it
opened at. **It only tells you: the app sends nothing to Schwab.** Your orders
are read, never changed.

**The stop is your working stop order at Schwab.** Once a minute the app reads
each watched account's orders and, for every open option trade, looks for a
live stop order on exactly that trade's contracts (both legs of a spread; the
one contract of a single option). That order's stop price is the stop. A trade
sold for a 1.00 credit with its stop order at 2.00 is "close" from 1.80; a
trade bought for 2.00 with its stop order at 1.00 is "close" from 1.20.

- A stop you place, move or cancel is picked up within a minute.
- **A stop on part of a trade** still sets the trade's stop, and the notice and
  the Progress hover say how much it covers: *your trailing stop at Schwab, on
  20 of 45 contracts*. That happens when you add to a trade and only one lot
  has a stop.
- **A stop attached to an order that has not filled yet** is not counted. When
  you add to a trade, the new lot's stop waits for its opening order, so until
  that fills the contracts you already hold keep their own stop.
- A **trailing** stop order that does not state its current level is followed
  from its own trail amount and the best price the app has seen, and the
  notice says the level is estimated.
- **A trade with no working stop order** is judged against a stop worked out
  from the price it opened at and your ThinkorSwim stop percentages (Settings
  → Configuration → *ThinkorSwim order*): a 1.00 credit with a 100% stop has
  its stop at 2.00. The notice says *computed* so you know no order is
  working. Set *A trade with no stop order* to *none* to leave such trades
  alone.
- **When a stop order fills**, one more notice says so, and the trade is judged
  no further: a closed trade is never measured against a computed stop while
  the positions catch up.
- If Schwab's orders cannot be read for about five minutes, no trade is judged
  until they can be: the app does not guess.
- A stop order entered more than 60 days ago is not found.
- A trade with no usable price is skipped, never reported.

The notice is about the trade's **mark**. Your stop order at Schwab fires on
whatever it was set to watch, so a spread whose mark is through the stop may
not have filled yet: that is what the second notice is for.

The pushes are the **Portfolio stop** row under Settings → General → Push
notifications. Accounts with *IRA* in their name are not watched as shipped;
that, the 20%, the 15 seconds, which stop is used, how often the orders are
read, and the on/off switch are under Settings → Configuration → *Portfolio* → *Stop notices*.

---

## EOD Report

**Route:** `/eod` (with a `/eod/detail` drill-down).

An end-of-day rollup of the day's Options activity.

**Two views.** The summary is the page itself; the detailed view is reached by the
link at the foot of the summary:

| View | Route | Contents |
|------|-------|----------|
| **Summary** | `/eod` | Headline tiles plus a Daily / Weekly (WTD) / MTD performance block **per book** — manual paper, captured signals (counted at one contract per signal) and trade ideas (while **Book the posted ideas** is on in Settings → Configuration, every idea the app posts is booked on the Paper Ledger and kept out of manual paper), shadow ideas (booked after a scan, never posted), and vetted ideas (the hourly pick with the market checked; kept apart from the shadow ideas). The *Paper trades* tile counts your own Ledger trades only; more tiles show today's closed profit and the count closed for the trade ideas, the shadow ideas and the vetted ideas. |
| **Detailed** | `/eod/detail` | The same performance plus breakdowns by **strategy** (PCS / CCS / IC), by **0-DTE vs swing**, and by **status** (open / closed / expired), then the full trade (your own Ledger trades), scanner and captured tables, and a **Trade ideas** section: today's posted ideas (time posted, structure by name, grade, entry and exit with which way the money went, why it closed in words — *Target reached*, *Stopped out*, *Expired*, *Closed by hand* — time held in words such as *4 hours 6 minutes*, worst point in dollars and as a percent of maximum loss, result), ideas closed today that were posted earlier, and open ideas at their last mark, with closed profit for the day, week and month. Open trades' unrealized profit sits on its own line and is never added to those totals. A **Shadow ideas** section follows, with the same three tables for the shadow ideas (*Picked* in place of *Posted*), then a **Vetted ideas** section with the same three tables for the vetted ideas. |

Both views use a jump-link table of contents, and every section is collapsible —
which keeps working in the exported file as well as in the app.

**It runs itself at 3:15 pm CT.** Every trading day, a quarter of an hour after the
cash close, the app archives the day's report for you — the same two files the
**Generate** button writes. You only need the button to take an extra snapshot, or to
recover a day the machine was off for. Weekends and market holidays are skipped,
and on a half day it runs at 12:15 pm CT, a quarter of an hour after the noon close.

**The buttons:**

- **Weekly idea review** opens the week's review of the trade ideas (below).
- **Generate** snapshots the current data into standalone `summary.html` and
  `detail.html` archived by date under `webgui/data/eod/<date>/`. Pressing it after
  the automatic run replaces that day's files with a fresh snapshot, so **it asks
  first** and the question names the date it is about to replace.
- **It refuses to overwrite a real report with an empty one.** If the stack is
  stopped when you press Generate, every cache reads back empty and the report
  would be a complete-looking document of "No captured signals." notes. Nothing is
  written, and an amber message says so. Start the stack and press it again.
- **Open summary file** / **Open detail file** open those archived files in a new
  browser tab.
- The **Archive** dropdown reopens any past report, one month at a time: pick a
  month (each shows how many reports it holds, newest month first) and that
  month's days appear below it, each with a **Summary** and a **Detail** link
  that open in a new tab.

> Realized P/L is bucketed by **exit** date, while opened trades are bucketed by
> **entry** date. They answer different questions and will not reconcile to each
> other — that is correct, not a bug. That includes open trades: realized profit and
> the closed count only ever include closed trades, but the **Opened** column counts
> every trade by its entry day, open ones too.

### Weekly idea review

**Route:** `/eod/weekly` — the **Weekly idea review** button at the top of the EOD
Report.

A once-a-week look back at the trade ideas, written for you without anything to
press. **After the close on the week's last trading day** (Friday, or Thursday when
Friday is a holiday), at 3:30 pm CT, a timer runs the review and saves one document
for that week. The page lists the weeks written so far, newest first; pick one from
the **Week** dropdown, or open it in its own tab. Before the first one is written it
says so.

What a review holds:

- **Assessment and suggestions**, written by Claude. The app computes every number
  from the Paper Ledger's trade-idea rows first, and Claude writes from them. Before
  the document is saved, a paragraph holding a number the app did not compute
  (including one spelled out in words) is **left out**, and so is a suggestion
  holding a number that is not one of the groups it cites; a line says how many
  parts were. So every figure you read there is one the app computed, but whether
  Claude used it with the right subject (or sign) is **not checked**: read it against
  the tables before acting on it. Each suggestion shows the size of the group it
  rests on, and a group of fewer than *Fewest ideas before a conclusion* trades (5
  by default) is labelled *too few trades to act on*.
- **This week's closed trades**, each with a plain-word rating: *clean win* (target
  reached with a worst drawdown less than 25% of the maximum loss, or one that never
  went below zero), *win after drawdown*, *stopped*, *expired win*, *expired loss*,
  or *closed by hand*. The structure, the reason it closed and the time held are in
  words, as on the EOD Report.
- **Open trades**, ideas booked more than once in the week, and **tables for the week
  and for all time**, grouped by grade, structure, trade type, score band, hour posted
  and symbol.

If Claude cannot be reached that week, the review is still saved with every number
and one line saying the assessment is missing, and the job is reported as failed so
you hear about it. If the Paper Ledger cannot be read (or reads back with no rows at
all, as when the stack is down) nothing is written, so an empty page never replaces
a real week. It is informational: nothing in it changes a signal, a score or a
setting. It uses your Claude subscription (the Claude Code command line), never the
paid API key. The time is **Weekly trade-idea review** under *After-close jobs* in
Settings → Configuration.

## Blog

**Route:** `/blog` — a tab in the **More** group, after EOD Report.

Put an entry on the public site's Blog, and take one off. The Blog's list of
entries is at `neuralstrike.co/blog.html`, reached from **Blog** in the site's
menu or by typing `neuralstrike.co/blog`, which takes you to the same page; each
entry has a page of its own at `neuralstrike.co/blog/<address>/`.
An entry is one self-contained HTML document: a file that carries its own
styles and needs nothing else to display.

> **Nothing is public until you press Publish.** Uploading a file only makes a
> *draft*: a cleaned copy that waits on this page, where only you can see it.

When you publish an entry, the app also draws a picture card for it. The entry's
page shows the card at the top, and a link to the entry previews as that card when
you paste it into a message. Entries already on the site get a card the next time
the service starts or its scheduled site rebuild runs, whichever comes first. The card is listed on the Social Cards page for posting only
if the entry was published after the cards launched. Taking an entry off the site
removes its card too.

**To add an entry:**

1. Under **Add a draft**, choose the HTML file. It must be UTF-8 text and no
   larger than the size printed under the upload box.
2. Wait a moment. The blog service cleans the document and it appears under
   **Drafts waiting**. The draft says what cleaning removed.
3. Press **Preview** and read it. Cleaning can change how a page looks, and the
   preview is exactly what a visitor would see.
4. Check the **Title**, **Summary** and **Tags** — the Blog's list of entries
   shows them — and the **Address**, which is the last part of the entry's web
   address. The full public address is printed under the box.
5. Press **Publish** and confirm. The entry is on the public site at once.

For two days after you publish a new entry, **Blog** in the site's menu carries a
small glowing **new** tag, on every page of the site and on the live screens.
Replacing an existing entry does not bring the tag back. The two days are set
under Settings → Configuration → Site blog (0 turns the tag off).

- **What cleaning removes:** scripts, forms, event handlers, embedded frames,
  images, and links out to other sites' stylesheets. The typefaces the document
  asks Google Fonts for are copied onto this server instead, and the draft says
  so when one could not be. Scripts never run, in the preview or on the site.
- **A draft may also carry a note about its typefaces** when some or all of
  them could not be copied. The entry is then shown in the fallback fonts its
  own stylesheet names. Preview shows exactly that.
- **Publish is greyed out** while the title is empty or the address cannot be
  used, and the reason is shown in red under the address: first the title, if
  it is empty, then the address. An address uses letters, digits and single
  hyphens, at most 80 characters as shipped. A few addresses are reserved by
  the site, `fonts` among them.
- **Discard** deletes a draft. Nothing public changes.
- **Twenty drafts can wait at once** as shipped (the limit is under Settings →
  Configuration → Site blog). Past that an upload is refused until you publish
  or discard one.
- **To replace an entry**, pick it under **Replace an existing entry** *before*
  you choose the file. The draft then says which entry it replaces and keeps that
  entry's address, which cannot be edited. It starts with that entry's tags; the
  title and summary come from the new document. The old version stays public
  until you publish the new one.
- **Published** lists what is on the site, newest first. **Open on the site**
  opens the entry in a new tab. **Unpublish** asks first, then removes the page
  from the public site; its address stops working. To bring an entry back,
  upload its file again.
- **If "Write entries to the site" is switched off** (Settings → Configuration
  → Site blog), Publish and Unpublish still take effect on this page but change
  nothing on the public site, and the message says so: an entry you unpublish
  stays on the site. Switched back on, the site catches up by itself within the
  refresh time set there (30 minutes as shipped).
- After an upload, Publish, Discard or Unpublish the control you pressed waits
  for the blog service, and a message at the bottom of the screen says how it
  went. If the blog service is stopped nothing happens: the control waits, then
  comes back. **System Status** shows whether the service is running.

## Social Cards

**Route:** `/social` — a tab in the **More** group, after Blog. (The old
`/x` address still works: it takes you here.)

Every market report, trade idea and blog entry has a picture card. The same card is
what X, Discord and Telegram show for a trade idea, what the website shows (a blog
entry's card is at the top of its page and of its box on the Blog list), and what a
link previews as when you paste it into a message. This page has them all, newest
first, so you can post them to X, Facebook and Instagram from one place. It has three
tabs: **Cards**, **Write a post** and **Post history**.

**Cards** has one card open at the top, with the exact text that will be posted:
switch between **X** and **Facebook and Instagram** to see each. Click any picture in
the grid below to open that card instead. The filters show **All**, **Market reports**,
**Trade ideas** or **Blog**, or only the ones **Still to open**, and **Show older
cards** adds the next twelve. A card appears within a minute of going public.

Every card has the same three buttons:

- **Download** saves the card as a JPEG file, the format Instagram accepts.
- **Post to X** opens X's own post window with the text, link and hashtags filled
  in, and puts the card on your clipboard. Click in the post, press **Ctrl+V** to
  add the card, then press **Post**.
- **Post to Meta** opens Meta Business Suite with the caption and the card filled
  in for both Facebook and Instagram. Wait for the green note at the top of that
  window, then press **Publish**. A red note says what is missing.

Neither button posts by itself: you press the last button, and the app cannot see
whether you did. **Opened in X** under a card means only that its window was opened
from this page. If no window opens, allow pop-ups for the site. You must be signed
in to X and to Business Suite in that browser. **Post to Meta** also needs the
x-poster add-on loaded there (`x-poster/README.md` has the steps); without it
Business Suite opens with an empty post and no note.

If Facebook and Instagram posting is set up (below), the app already posts each
trade idea and market report there by itself, and **Post to Meta** would post it a
second time.

Only cards for posts made after the cards launched are listed. Older blog
entries and trade ideas have cards on the website so it looks the same
throughout, but this page does not offer them. Trade idea cards also appear here
only while trade ideas are published to the site (Settings, General). Whenever
that switch is off, the page says so above the list, even while blog cards are listed.

### Where the pictures come from

Each new **market report** and **blog entry** gets a picture made from what it says.

1. Claude reads the whole text and plans the picture: one headline, one object, the
   figures that matter and a colour that fits the news. The app draws it, and refuses
   any number that is not in the text.
2. A second Claude, which did not make it, looks at the picture without the text and
   says what it is about. Then it gets the text and checks that the picture is on
   topic, that every number is right and that it reads easily.
3. A picture that fails is made again with the checker's notes, up to three times. If
   none passes, the plain card is used.

This takes about one to four minutes. A report's page and its post wait for it. A new
blog entry's page is up at once, but the entry joins the Blog list when its picture is
ready; the picture is started when you upload the file, so it is usually done before
you publish. The pictures use your Claude subscription. Turn them off, or change how
many tries are allowed, in **Settings → Configuration → Social cards**.

A **trade idea** card shows the trade over the stock's own price chart, with the
company's logo and name. The logos come from Wikimedia Commons, and only files that
are free to use are taken, so some companies show their name alone.

### Write a post, and Post history

**Write a post** is for a one-off post of your own. **Post history** lists every post
the app has made on X.

- **Text** is the post itself. **Link** and **Hashtags** go on the lines
  under it, the way every post from the app is laid out.
- The **counter** shows the length the way X counts it: a link always counts
  as 23 characters and an emoji as 2. It turns **red** when the post is too long,
  and the service will then drop hashtags from the end first and only then cut
  the text. The **Preview** underneath is exactly what will be sent, unless
  `x.max_tags` is set to something other than 4, since the page previews four
  hashtags at most.
- **Image** attaches one PNG or JPEG of up to 5 MB; **Remove image** takes it off.
- **Open in X** opens X's own window with the post filled in, and you press Post there.
- **Post from the server** asks you to confirm, then hands the post to the options
  service, which sends it. The result appears in Post history a moment later.
- The **X** table in Post history lists every post the app makes to X (the market reports, the
  trade ideas and posts from this page), with a link to each one that went
  out, or the reason it did not (refused, failed, over the daily cap).

> **X is off, and dry, until you set it up.** Nothing reaches X until the `x`
> block in `shared/notifications.json` has its keys filled in and `enabled` is on.
> While `x.dry_run` is on, every post is logged as *Dry run* and nothing is sent.
> The default hashtags for the market reports and the trade ideas live in
> `x.hashtags`; the composer's own defaults (`#options #trading` and the
> neuralstrike.co link) are built into the page, and it does not read
> `x.hashtags.marketing`. `max_tags` caps how many hashtags any post carries, and
> `daily_cap` limits how many posts go out in a day.

### Facebook and Instagram

Every trade idea and every market report also goes to the business's Facebook
Page and Instagram account **by itself**, right after X. Nothing on this page
sends it; the **Facebook and Instagram** table in Post history logs each
attempt, one row per network: when, which network, a trade idea or a market
report, the status (*Posted*, *Dry run*, *Refused*, *Failed* or *Unknown*), why
it did not go out, and a link.

- **Facebook** posts the caption and the hashtags with the trade's or report's
  own page (`neuralstrike.co/t/…` or `neuralstrike.co/r/…`) as the post's link,
  so Facebook shows the card and a click opens the page. A row that went out
  links the Facebook post itself.
- **Instagram** posts the card with a caption that ends `Full trade:
  neuralstrike.co/t/…` (or `Full report: …`) and `Link in bio.`. Instagram does
  not make a link in a caption clickable, so the address is written out for
  people to type, and the profile's own link takes them to the site.
- **Hashtags**: the symbol's own tag (`#SPY`; `SPX` becomes `#SPX`, because
  Instagram does not read `$` tags) and then the list for that network, at most
  five on Instagram (its limit) and two on Facebook. Change the lists, the daily
  caps and the caption's wording in **Settings → Configuration → Facebook and
  Instagram**.
- **Nothing posts without a page.** With trade ideas off the public site, an
  idea is not posted to either network; a report that a newer one replaced
  before it could be posted is not either. While Facebook and Instagram are
  turned on, each such idea or report shows as *Refused: no page*.
- **Each idea and report goes to each network once.** A network that failed is
  tried again when the same market report comes back (the market service sends
  it again on a restart), never once it posted or might have (*Unknown*: Meta
  did not answer, so it may be live). A report older than 45 minutes is never
  posted.
- **An expired token** shows as *Failed: token expired or revoked*. Make a new
  one (step 2 below) and put it in the file.

**Setting it up, once.** The app cannot do these for you, because they need your
Meta login.

1. In Meta for Developers, create an app of the **Business** type, owned by the
   business.
2. In Business Manager, add a **System User**, give it the Facebook Page and the
   Instagram account as assets, and generate its token with the
   `pages_manage_posts`, `pages_read_engagement`, `instagram_basic` and
   `instagram_content_publish` permissions. Posting to the business's own
   accounts works with the app left in development mode; no App Review. Paste
   that System User token as it is: the app asks Facebook for the Page's own
   token with it before each post, because a Page's feed accepts only a Page
   token.
3. On the server, put the token, the Page's id and the Instagram account's id in
   the `meta` block of `shared/notifications.json` (`access_token`, `page_id`,
   `ig_user_id`). The block ships with `enabled` off and `dry_run` on.
4. Set the Instagram profile's link to `neuralstrike.co/ideas.html`.
5. Set `enabled` to `true` and leave `dry_run` on for a day. Nothing is posted,
   but each trade idea and report still checks the ids and the token with Meta
   (it reads the Page and the Instagram account): a row logged *Dry run* means
   that network's setup works, and a *Failed* row says what is wrong (a token
   without the Page's permissions, a wrong id, an expired token). Read the log,
   then set `dry_run` to `false`. The options service reads the file on each
   post; no restart.

## Model Health

**Route:** `/model-health` — a tab in the **More** group, after Social Cards.

This page tells you how well the chances the app states have matched what
happened, and whether the inputs behind them still look like they used to. **It
only reports.** Nothing on it changes a chance, a rule or another page.

- **One row per stated chance:** the 08:36 scalp chance, the 15-minute scalp
  chance, and the short strike's delta read as a win rate for each kind of
  captured signal (0DTE, SWING, INCOME).
- **Brier** scores how close the chances were (0 is perfect, lower is better).
  **Usual rate's Brier** is the score for simply saying the usual win rate of
  that group, worked out from earlier days only. **Difference (95%)** is the
  first minus the second, with a range over whole days.
- **The verdict:** *Beats the usual rate* when the whole range is below zero,
  *Does not beat the usual rate* when it is all above, *Matches the usual rate*
  in between, and *Too few days (16 of 20)* until there are 20 days of results.
- **Weekly refit history**, under each scalp chance, is the Saturday refit's own
  test on weeks it had not seen. It is the refit's result, not the live one.
- **Inputs** says whether what goes into a chance has drifted over the last 5
  sessions. An input is flagged only when a shuffle of whole sessions says a
  move that large is unlikely by chance. Open a model below the table to see
  which inputs moved, and whether a reading simply went missing, and to see each
  band of stated chance against how often it came true.
- **The delta win rate** states the odds of expiring out of the money, but the
  app closes trades earlier at a target or a stop, so part of any gap is that.
- It is worked out **each trading night after the 16:20 scalp job**, and a dated
  report is saved too. **Recompute** works it out now; the table changes only if
  a figure changed. The settings are in Settings → Configuration → Model Health.

**Range forecast (shadow)** is the second table. Every 15 minutes of each past
session it forecasts how far SPY, QQQ and SPX would still travel (high minus
low) over the next 30 minutes, the next 60 minutes and the rest of the session,
using only bars that had already closed. Each forecast is a likely low, middle
and high.

- **vs realised volatility** and **vs implied move** say whether its forecasts
  were closer than each simple prediction over whole days: *Beats*, *Matches* or
  *Does not beat*, with the difference and its range beside it (below zero is
  better).
- **Inside 10th to 90th** is how often the real range landed between the likely
  low and high. About 80% is right.
- **Said live, vs implied move**, **Said live, inside 10th to 90th** and **Live
  days** score the forecasts made during the session, exactly as they were shown
  on the Expected Move page, against the range that followed. They read *Nothing
  said yet* until a live day is complete, and *Too few days* until 40 are.
- It forecasts how far, never which way, and no rule, score or trade uses it.

**Exit chance (shadow)** is the third table. For every closed captured credit
signal it looks at each mark and asks whether the trade still went on to gain a
quarter of its credit before losing all of it. Every trade is judged by that one
rule, whatever exit rules were running at the time.

- **vs distance travelled** says whether a model reading the trade's path did
  better than the plain rate by how far the trade had already moved: *Beats*,
  *Matches*, *Does not beat* or *Too few days*, with the difference beside it
  (below zero is better).
- **Marks**, **Trades** and **Days** say how much was scored. Each day counts
  once, however many trades it held.
- It changes no exit and nothing in the app reads it.

**Entry chance (shadow)** is the fourth table. From what was known when a trade
was entered, it asks how likely the trade was to reach its profit line before its
loss line. Swing, 0-DTE and Income signals and the trade ideas each have a row.

- **vs usual rate** compares it with how often such trades usually win.
- **vs score alone** compares it with the app's own entry score. It has to beat
  both to be telling you something new.
- **Won** counts the trades that could be judged. **Trades scored** and **Days**
  count those with enough earlier history to be predicted.
- It changes no signal, no trade idea and no order, and nothing in the app reads it.

**Stated chances (shadow)** is the fifth table. It takes each chance the app states
and compares it with what happened.

- **Said** and **Happened** are averages, each day counting once.
- **Correction vs stated** asks whether adjusting the chance, from earlier trades
  only, would have been closer. **Correction vs usual rate** asks whether it would
  also have beaten simply quoting how often such trades come good.
- It never shows a corrected chance, and no chance on any page changes.

**Alert quality (shadow)** is the sixth table. For each flow alert type it asks
whether the half hour after an alert was wider (high minus low) than that
symbol's usual range at that time of day.

- **Wider after the alert** is how often it was. **Wider at other times** asks the
  same of that symbol's other half hours the same day, so a busy day lifts both.
- **Difference** is the first minus the second, in percentage points, with its
  range over whole days. *Beats* means alerts were followed by a wider range more
  often.
- **Alerts scored** shows scored of recorded; **Left out** says why the rest were
  not scored (too late in the session, too early in the record, no price).
- Every alert is recorded from 2026-11-14, so most types read *Too few days* for
  months. Gamma flip alerts are recorded but not scored until the gamma regime
  study has read. No alert, push or ranking changes.

## User Manuals

**Route:** `/manuals` — the last tab in the **More** group, after EOD Report, Blog,
Social Cards and Model Health.

A simple index that links the five manuals — each opens in a new browser tab:

- **User Guide** — how to use the app (this document).
- **Reference Guide** — what each tab and sub-tab is for, why it matters and when to
  open it, starting from a one-page summary of the whole app.
- **Technical Reference** — the math behind every number.
- **API / Developer Reference** — the integration surface for developers.
- **Options Glossary** — plain-English definitions of every term the app puts on
  screen, from what a contract is to what dealer gamma means.

The Word (`.docx`) copies live alongside the HTML under `docs/manuals/`.

---

## How to Use This App

**Route:** `/guide` (on the public site, `/how-to-use`) — the one row under the
**HELP** caption, at the end of the menu.

How to Use This App is a plain-English tour for a first visit: what the site is, how
to get around it (the menu, the tabs, the top bar and the market pill), what the
colours mean, a good first visit, every page with what it is for and how to use it,
and a short list of the trading words the pages use. Type in **What do you want to
do?**, or click a word under it, to narrow the pages and the words to what matches.
Under **Getting around**, click a part of the small picture of the screen to read what
it does. Click a page's tile to see how it works, where it sits in the menu and its
*Open this page* link: beside the tiles on a wide window, under the tile on a phone. In the app the
tour covers every page of the menu, the ACCOUNT pages included; on the public
site a page it does not publish is left out.

**Page tours.** Every page the public site publishes also has a narrated tour. Press
the **Play tour** button (▶ in a circle, in the top bar beside the countdown): the
page dims, a spotlight moves from part to part, and a narrator explains each one
while the caption shows the words. Use **Back**, **Pause**, **Next**, the sound
switch or **✕** (or the arrow keys, Space and Esc). On How to Use This App, each
page's details have a **Watch the tour** link that opens the page and offers its tour.
A tour never clicks or changes anything.

# SYSTEM

The machine-level controls pinned to the foot of the rail. None of them is a step
in a trading workflow, which is why they sit apart.

## System Status

**Route:** `/status` — a standalone item at the **foot of the rail**.

A health board for the whole stack.

- An **overall banner** — green (all up), red (naming what's down), or grey
  (checking).
- A **component grid** — Redis, the Schwab gateway, the **tastytrade API** (the
  second market data feed; *Off* while it is switched off, which is not a fault),
  the eight services, the web app itself, and the public live screens beside it,
  each with Online/Offline and its tier. The gateway's card also shows the
  **Schwab auth** state.
- The gateway card's auth line is a clock counting down what the Schwab sign-in
  has left, to the second ("Auth: 6d 22:14:05 left"). It is **green** while it
  runs, **yellow** with under 6 hours left, and **red** once the sign-in has
  expired; a sign-in Schwab has rejected shows a red sentence instead. The
  yellow line is **Sign-in clock turns yellow under** in Settings →
  Configuration (Server alerts). The sign-in lasts 7 days from the day you
  signed in.
- A **Re-authorize** button on the gateway card (**Authorize** when the sign-in
  has lapsed) opens the **Sign in to Schwab** dialog:
  1. **Log in to Schwab** opens Schwab's own login in a new tab.
  2. After you log in, Schwab sends that tab to a page that will not load. That
     is expected. Copy the whole address from the address bar (on a phone, tap
     the address bar, then its copy button).
  3. Come back to the app's tab and press **Paste and sign in**. Do it straight
     away: the code in the address lasts about 30 seconds and works once. If
     the browser will not let the app read what you copied, press and hold the
     box under the button and choose Paste: a whole address pasted there signs
     in at once, without pressing **Authorize**.
  If Schwab refuses it, the dialog stays open and says why; log in again and
  paste the new address. Nothing here needs Tailscale. The dialog's small link
  to the proxy's own sign-in page does, and is only a second way in.
- **On a phone**, the address `/status?signin=1` opens the page with the dialog
  already open, and the sign-in warning push carries that link. While the
  dialog is open the address bar holds it too, so if the phone drops the page
  while you are away at Schwab, it comes back with the dialog open.
- A service whose scheduler has **stopped**, or has not run for ten minutes, shows
  as unhealthy with the reason, even though the process is still answering. A card
  also says when a service holds **commands it could not run** (they are kept for
  you to read and are never re-run), and the Redis card says whether Redis is
  **saved to disk**. The gateway's card says which mode the **market data store**
  is in (off, shadow or on) and counts any store faults.
- A **Data feeds** block under the cards. With the second feed off (the way it ships)
  it is one line, **Schwab only**. With it on or in shadow it shows the mode, whether
  Schwab and tastytrade are up or down and why, which feed serves which symbols, which
  tastytrade symbols are warm (a **cold** one has no data yet), the subscriptions each
  connection holds, how many times each symbol has switched feeds today, and in shadow
  the comparison of the two feeds' chains. Two lines appear only when something
  flapped: **Fallbacks** (requests a symbol's other feed answered because its own was
  down, today) and **Schwab bad Greeks** (Schwab chains of a failover symbol with
  unusable Greeks). Nothing on it is a control; the setting is
  under **Settings → Configuration → Market-data feeds**. The tastytrade state is as last
  checked, not live to the second.
- A **data-freshness** table showing each domain's latest cache write and its age.
  This is the more informative half: a service can be *online* and still not be
  publishing, and only this table shows that.
- Every component has a **Restart** button, which stops that component and starts
  it again — back within about fifteen seconds. **It asks first**, and the question
  says what *that* restart costs: restarting **this web app** disconnects the page
  you are looking at and you will need to reload it, and restarting the **Schwab
  gateway** while the market is open takes market data away from every service in
  the stack for those seconds. **Restart** on the **tastytrade API** card is different:
  nothing on this server stops. The gateway signs in to tastytrade again and rebuilds its
  connections, and /ES and /NQ gamma can pause for up to five minutes. If tastytrade
  refuses the sign-in, nothing changes and the page says why. A failed sign-in is also
  tried again by itself, up to an hour apart, so use the button when you know tastytrade
  is back and do not want to wait. It works once a minute. If the card says tastytrade
  **refused the credentials**, waiting will not help: a password reset at tastytrade can
  cancel the refresh token and the client secret. The card gives tastytrade's own reason,
  the automatic tries stop after three refusals, and the credentials have to be replaced
  on the server, followed by a restart of the Schwab gateway. The button is not there while
  the feed is switched off. Redis has no Restart button — it is a system service
  this app does not own.
- **Refresh** re-checks on demand; the board also re-checks on its own every 15
  seconds, and **Updated** in the corner is when the last check ran.

> **`token_expired: true` on the gateway is routine** — it refreshes itself. Only a
> missing or expired *refresh* token needs **Re-authorize**.

> **Restart order matters:** Redis first, then the gateway, then services, then the
> web app. A service restarted while the gateway is down will start and then fail to
> fetch anything.

### Server alerts — being told when you are not looking

The health board only helps while it is open. These now reach your phone
on their own, through the **Server alerts** row under Settings → General → Push
notifications (Discord and Telegram, both ticked as shipped):

| Alert | When it is sent |
|---|---|
| **A part of the app is down and staying down** | A service crashed and used up its automatic restarts. One crash that restarts cleanly sends nothing. |
| **A scheduled job failed** | The nightly backup, the end-of-day report or another timed job exited with an error. |
| **The Schwab sign-in is about to run out** | Checked every day at 07:30 CT, weekends included. Sent when 48 hours or fewer are left, when it has already expired or been rejected, and when the check cannot read the answer. |
| **The standby box could not copy last night's backup** | Sent by the standby itself when its nightly sync (22:15 CT) fails or is refused, or when the newest backup it can see on the main box is older than 80 hours. It arrives with the title of the failed unit. |
| **The standby is not in step with prod** | Checked every day at 07:40 CT, weekends included, from the main box. The first line says why: *standby did not answer* (it is switched off, suspended or unreachable), *standby status unreadable*, *the standby has not run since <time>* (its status file is more than 26 hours old: the nightly sync itself has stopped), *last good sync N h ago* (more than 80 hours), or *last run failed* / *last run refused* with the reason. A second title, *The standby check is unusable*, means the standby's addresses are wrong; a third, *The box addresses are missing*, names the ones absent. Each box keeps its addresses in its own `config/local/standby.toml`, which is not in the repository. |
| **This box is still marked as taking over** | Checked every day at 07:40 CT on a box that took over as prod: the public name does not point at it yet (or could not be looked up). Point the Wix A records at it; the mark clears itself the first morning they do, and the alert stops. |

The Schwab sign-in lasts 7 days and only you can renew it (**Re-authorize** on
the gateway card). The warning ends with a link that opens the sign-in dialog,
so you can renew from the phone the push arrives on. When it lapses all market
data stops, so the warning repeats
each morning until you sign in again. A part that stays down is reported again
every 6 hours. Both numbers, and the time of the daily check, are under
Settings → Configuration (*Push notifications* → *Server alerts*, and *Market
hours & schedules* → *Schwab sign-in check*).

A job that finishes without an error but did nothing is not reported.

## Settings

**Route:** `/settings` — a standalone item at the **foot of the rail**, with System
Status and Stop All Services. It has three tabs: **General** (your app preferences),
**Appearance** (every colour and font) and **Configuration** (the trading settings).

### Configuration

Every setting the trading services use — the thresholds that used to mean editing
a file on the server — in one place, grouped by what they do:

| Category | What it controls |
|---|---|
| **Trade selection** | Volatility (IV rank) floors and ceilings, minimum credit, directional and single-option rules, the score a signal needs to be recorded |
| **Exits & trade management** | Take profit, stop loss, time and delta stops, the profit-lock ladder, the profit trail, per-structure rules, Rescue board warnings |
| **Paper books** | The largest loss one trade may carry in each paper book |
| **Flow alerts** | Each detector's thresholds, and which alerts reach your phone |
| **Push notifications** | Which channels each alert category goes to (the same checkboxes as on General), and the trade idea's Google Calendar ID |
| **Market hours & schedules** | Session times, operating windows, and the time of every scheduled job (briefings, digests, reports) |
| **Symbols & watchlists** | What the gamma collector polls, the BIG10 basket, the Net Prem groups |
| **Local market data** | Whether the app may reuse market data it has already fetched from Schwab instead of asking again, how old that data may be, and how often watchlist symbols are fetched. See the note below |
| **Sector map** | Which sector each symbol counts toward for the sector cap |
| **Opening Scalp** | The symbols it calls and the bars it keeps, strike steps and spread widths, the target, stop and time stop, the volatility multipliers the study tries (a list of numbers), the cut points between low, mid and high agreement, and the scorecard window; for the 15-minute calls, their first and last time (not before 08:45, and the last call's hour must end by 15:00), the gap, how late one may still fire, the flat band, the day's three blocks, the margin an edge must clear, and the confirmation's look-back, margins, cut points, the sources it needs for a word and the weight of each source; for the chance of target, whether it is shown at all, whether it reads dealer gamma, the moving-average and RSI lengths, the bar sizes, each factor's assumed starting weight and how tightly it is held, the weeks of history before the honesty test, the margin the chance must beat the usual rate by for its *beats the usual rate* line to read yes (the chance is shown either way), the share of a weight that must be learned from data before it stops reading *assumed*, and the weekday of the refit. The 08:36 call and 16:20 nightly pass times are under *Market hours & schedules* |
| **Commissions** | Schwab's per-contract rates |
| **Market read** | Every threshold of the Desk's Market read, the minutes between readings, how long the Desk's buttons glow, and the homepage weather card |
| **Market news · X feed** | The feeds and their public switches, the Desk's headline count, the watched X accounts and what the public site shows of them |
| **New highs / lows · Tile charts · Fund holdings** | The Macro Board's new highs and lows (price floor, exchanges, the industry → sector map), the hover charts, and each fund's top holdings |
| **Sentiment inputs · Overnight reading · Momentum & Bull / Bear Map** | When the live score refuses a pre-open input, the overnight line, and the nightly momentum pass |
| **Dealer Positioning heatmap · Net Premium & Flow · Market-data feeds** | The heat map's settings, the Net Premium board, and the second (tastytrade) feed |
| **Portfolio · ThinkorSwim order · Live orders** | The Portfolio page's stop notices and digests, the percentages in a copied ThinkorSwim order, and the live-order switch (shown, not changed, here) |
| **Sign-in from the phone** | How long an approval waits, the ntfy server and the notification's priority |
| **Public Strategy Finder · Public Rescue form · Public Calculator and Simulator · Public Gamma page · Website defaults · Public edge limits** | The limits and switches of the public live screens |
| **Services · Nightly backup · Warm standby** | Thread pools, memory caps and stream lengths; what the backup keeps; the standby box |
| **Model Health · Swing model refit · Listed-stocks re-rank · Pattern research · Gamma Archive · Raw feed and catch-up · Breadth history** | The measuring and research jobs behind Model Health, the Rank Board and the archives |
| **Site blog · Social cards · Facebook and Instagram** | The public site's Blog, the cards and the social posts |
| **Ports / Environments** | Shown for reference only |

How to use it:

1. Pick a category on the left, or type in **Search** (for example *take profit*,
   *VIX*, *delta*) to find a setting anywhere.
2. Change a value. Each row explains the setting in plain words. Percentages are
   typed as percents (type `50` for 50%). A value outside its allowed range is
   refused on the spot, with a sentence saying why.
3. A changed row shows **Unsaved**; a row that differs from the shipped value shows
   **Shipped: …** and a reset button that puts it back.
4. Press **Save changes** at the bottom. The app then lists the services that must
   restart to use the new values and offers **Restart now**. During market hours it
   warns you first, because restarting the options service loses a minute or two
   of gamma collection. You can choose **Later**; a yellow banner reminds you until
   you restart.

> **Your changes are kept separately from the shipped settings.** They are saved as
> overrides, so app updates never overwrite them, **Reset** always takes you back,
> and **Recent changes** at the bottom lists what was changed and when.

> Some settings cost money or API budget when you loosen them — each category
> with that risk shows a yellow note (for example, every scheduled Claude briefing
> is a paid call, and each symbol added to collection costs about 440 Schwab calls a
> day).

> **Local market data ships switched to counting only.** Its **Mode** has three
> settings. **Off** asks Schwab for everything. **Shadow** — the setting it ships
> with — still asks Schwab for everything and only counts how many requests it
> *could* have answered from data it already held. **On** answers those repeat
> requests locally, which lowers the number of Schwab calls and means a figure can
> be as old as the time limits in this category allow. Two further switches in the
> same category are also off: the scanner fetching one wide option chain per symbol
> in place of three, and fetching watchlist symbols every third minute in place of
> every minute. Changes in this category apply at once — no restart. Nothing in it
> has been measured on the live system yet, so leave it on Shadow until the counts
> have been read.

### General

Preferences, all saved on your machine:

- **Scanner alerts** — enable the audio alert, pick the sound (chime / bell /
  ping), a **Test sound** button, a **Volume** slider, an **only during market
  hours** toggle, and a **minimum score to alert**.
- **Spoken alerts (Desk)** — the Desk announcing new flow alerts and symbols
  joining the Opportunity Board out loud. An **on/off**
  switch, one switch **per section** under it (greyed out while the main switch is
  off), a **Voice** picker (six neural voices;
  Aria is the default), a **Volume** slider, and a **Test voice** button. There is
  deliberately no second market-hours toggle here: spoken alerts obey the *only
  during market hours* switch in **Scanner alerts** above.
- **Desktop notifications** — enable them and grant the browser permission.
- **Push notifications** — one row per kind of phone alert (new scanner signals,
  unusual options activity, premium crossover, gamma flip, hedging flow, the position action
  digest, the end-of-day summary, the Dealer Positioning briefings, the market
  snapshot, the market state change, the trade idea, **Server
  alerts**, **X feed posts** and the four Portfolio rows: a trade near its stop,
  a change in a trade's progress, the scheduled digest, and an earnings,
  ex-dividend or assignment notice), with a **Discord** and a **Telegram** checkbox on
  each (X feed posts has Discord only). **Ticked means that alert is
  sent there**; untick it to stop it. A change applies to the very next alert —
  no restart. The trade idea also has a **Calendar** checkbox (off until
  you tick it): see below. A ticked box still needs that channel set up in
  `shared/notifications.json` — it cannot send where there is no webhook or chat.
- **Flow alerts** — whether put/call premium crossovers and unusual activity alert
  you.
- **Captured trade auto-management** — whether captured signals are actively
  managed (break-even stop after +50%, deferred delta cuts on recoverable trades,
  auto-close on the exit rules). Off leaves them advisory.
- **Manual paper: break-even lifecycle (experimental)** — on, the paper Account
  arms break-even at +50% and rides; off, it takes the profit at +50%. The
  2026-11-13 replay measured taking the profit better. The profit trail applies
  either way.
- **Show the ticker** — the scrolling bar at the bottom of every page, with a
  **Scroll speed** setting (Slow, Medium or Fast). It only shows or hides the marquee — see the note below.
- **Appearance** is its own tab now (**Settings → Appearance**): every colour and
  font, grouped as surfaces, text, fields, buttons, status colours, charts,
  Dealer Positioning, type and menu, with a live preview. **Save changes**, then **Restart now**, applies
  it to every screen; **Reset to shipped values** (confirm-gated) goes back.
  The menu's **Tab glow** sets how far the active tab's glow spreads, in pixels
  (12 as shipped; 0 turns it off). It takes the menu **Accent** colour.
  Your changes restyle the app only: the public website (neuralstrike.co and
  its live screens) keeps the shipped colours and fonts, which it shares with
  the app as shipped.
- **To choose the Dealer Positioning colours**, open **Settings → Appearance** and
  find the **Dealer Positioning** group. The top row is the put side and the
  bottom row the call side, and both rows run the same way. **Put** and
  **Call** are the main colours: the heat map's largest values, the strike bars
  on every tab, and the walls, the hedge panel, the gravity well, the ridge plot
  and the contour lines. **Put low** and **Call low** are the smallest values.
  The heat map grades from the low colour next to zero to the main colour.
  Click a tile to pick a colour; the strip in the preview shows the whole
  scale, largest put on the left to largest call on the right, before you
  save. **Restart now** restarts both the app and the public live screens, so
  the two show the same colours. The Flow and
  Net Prem tabs follow the same colours: their call and put lines and the strike
  ladder. A colour too dark to read on their background is lightened there.
- **API usage** — how many calls the app has made to **Schwab** (counted at the
  gateway) and to **Claude** (counted at each call site), for today, the last 7 days
  and the last 30. Under the Schwab counts, **Answered locally today** is the number
  of requests the gateway answered from data it already held. Those requests never
  went to Schwab, so they are not in the Schwab counts. It stays at zero while
  **Local market data** is on Shadow, the setting it ships with.
- **Maintenance** — **Vacuum GEX history DB** compacts the intraday options
  database and reports the before-and-after size. It asks first, and **the question
  tells you whether the purge switch above it is on** — with it on, every saved
  session but the last five is deleted before the compaction. The button shows a
  spinner while it runs, and the tool's own output lands underneath it.

### Google Calendar popup for the trade idea

With **Calendar** ticked on the *Trade idea* row, every trade idea the app
posts also creates a short event (five minutes, starting five minutes after the post)
titled with the trade, for example *Trade idea: SPY put credit spread*, with the
full caption in its description. Your phone or computer pops it up like any other
calendar reminder. An hour the app skips (no Strong or Good trade) creates nothing.

It needs a one-time setup, done by you in Google — the app never sees your Google
password:

1. In the [Google Cloud console](https://console.cloud.google.com/), create a
   project (or pick one), open **APIs & Services → Library** and enable the
   **Google Calendar API**.
2. **APIs & Services → Credentials → Create credentials → Service account.** Give
   it a name; no roles are needed. Open it, go to **Keys → Add key → JSON**, and
   download the key file.
3. Copy that file to the server as `shared/google_calendar_sa.json` in the app's
   folder. It is a secret: it is gitignored, like `notifications.json`.
4. In [Google Calendar](https://calendar.google.com/), create a **new calendar**
   (for example *NeuralStrike Trade Ideas*). In its **Settings**:
   - **Event notifications → set it to 0 minutes (at the time of the event),
     Notification.** This is what makes it pop up. The app cannot set it for you:
     a reminder written by the app would belong to the service account, not to
     you.
   - **Share with specific people** → add the service account's email (the
     `client_email` in the key file, ending in `iam.gserviceaccount.com`) with
     **Make changes to events**.
   - **Integrate calendar → Calendar ID** — copy it.
5. In the app, **Settings → Configuration → Push notifications → Calendar ID**:
   paste it and save. Then tick **Calendar** on the trade-idea row in **General**.

The popup arrives when the event starts, so about five minutes after the Discord
and Telegram post. That gap is deliberate: with a one-minute gap your phone and
browser had not synced the event before its reminder was due, and no popup came.
It is **Event starts after the post** under Configuration → Push notifications.

If the key file or the Calendar ID is missing, the checkbox simply does nothing.
A problem talking to Google is logged by the options service and never stops the
Discord and Telegram posts.

> Clicking **Test sound** — or **Test voice** — also unlocks browser audio for the
> session. Browsers block sound until you interact with the page, and they do it
> silently, so a Desk that never speaks is usually blocked rather than broken. The
> Desk shows an **Enable spoken alerts** button when that happens.

> **The first time a given phrase is spoken it takes a second or two to generate**,
> because the clip is made on demand; after that it plays from a cache on your own
> machine and is instant. The app pre-generates the common flow phrases in the
> background at startup, so in practice you rarely hear the delay.

> **Turning the ticker off only hides the scrolling bar.** The bar leads with the
> headline of the latest published market report, and that same report also feeds
> the Desk's **Market report** button, so it keeps being picked up — whenever a new
> report is published — whether or not the marquee is showing.

> **Run Vacuum after hours.** It locks the database for minutes, and the tool
> refuses to run while the collector is active.

**User Manuals** is not under Settings — it is the last tab in the **More**
group.

## Stop All Services

**Route:** `/terminate` — the red-outlined button at the foot of the rail.

A guarded "stop the whole local stack" page. The **Stop all services** button — a
red outline, matching the rail — opens a confirmation; the solid red button is the
**Stop everything** inside it, which is where the decision is actually made.
Confirming stops the gateway, the eight services, the web app **and the public live
screens** — the public site goes dark with it.

**The confirmation asks for your authenticator code.** Type the current 6-digit
code from your authenticator app into the dialog and press **Stop everything** — or
just press **Enter** in the code box. A wrong, missing, or already-used code refuses
the stop and says so, **leaving the dialog open** so you can wait for the next code
and try again — nothing is stopped. A code you spend here
cannot then be used to sign in (and vice versa), so if you have just signed in,
wait for the next one.

> **This also stops the page you're on** — it will become unresponsive right after
> you confirm, by design. Redis is left running. Re-launch with
> `systemctl --user start trading-prod.target`. If the public site runs as a
> system unit under its own user, it also needs
> `sudo systemctl start trading-prod-webgui_live`, or it comes back at the next
> boot.

---

## Sign out

**Route:** `/logout` — the last item in the rail, below Stop All Services.

Ends this browser's session and returns you to the sign-in page. It also ends
**Keep me signed in on this device for 30 days** on this browser, so the next
sign-in asks for your password and authenticator code again — which is the point
on a borrowed or shared machine.

- It signs out **this browser only**. Other devices you are signed in on stay
  signed in.
- Nothing running is affected. The services, the collectors and the scheduled scans
  all carry on. Signing out is not stopping anything —
  that is the page above it.

It sits at the very bottom of the rail deliberately: on a phone the bottom edge is
the easiest thing to hit, so the harmless control gets that slot and the
stop-everything button sits above it.

---

# FAQ & Troubleshooting

**A red "proxy unreachable" banner is on every page.**
The Schwab gateway isn't running. Open **System Status** (at the foot of the
rail), check the schwab-proxy card, and use its **Restart** button — or relaunch
the whole stack.

**A page says "Waiting for … service."**
That page's service isn't running. Restart it from **System Status**, or relaunch
the stack.

**Scans return nothing, or Dealer Positioning shows "no data."**
On weekends and outside market hours, options data is sparse and 0-DTE scans
legitimately return few or no signals. This is expected, not a failure.

**No alert sound plays.**
Browsers block audio until you interact with the page. Click a nav link or press
**Test sound** on the Settings page. Also confirm the alert toggle is on, the
volume is up, and (if enabled) that you're within market hours and above the
minimum score.

**The Status page flags data as STALE.**
A scheduled view hasn't updated recently — usually because its service stopped.
Restart that service. On-demand views (Trade) are never flagged stale.

**The Schwab sign-in shows as expired or rejected.**
Open **System Status**, press **Authorize** on the Schwab gateway card and follow
the three steps in the dialog (log in at Schwab, copy the address of the page
that fails to load, paste it). The sign-in lasts 7 days, so this is routine.

**I am on a phone and cannot find the menu.**
Below 960 pixels wide the rail is hidden. Tap the logo at the top left to slide
it out (on the public screens, the menu button beside the logo).

**Where did the `$` on index symbols go?**
Schwab names an index `$SPX`; every screen shows it, and takes it in a symbol
box, as **SPX** (NDX, VIX …). A future keeps its slash: **/ES**. Settings →
Configuration and the X Feed are the two places that still show the `$`.

**My live portfolio P/L isn't moving.**
Check the Portfolio status bar: if the live-stream indicator is off or the proxy is
down, ticks aren't arriving. Press **Refresh**, and verify the gateway on the
Status page.
