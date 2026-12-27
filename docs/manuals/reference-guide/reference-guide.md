[TOC]

# The app in one page

Read this section first. Everything after it is detail.

## What this app is

This is a **single-user options-trading workbench**. It runs on your own server, talks to
your Charles Schwab account through a small gateway program, and puts everything you
need to make an options decision on one screen — market conditions, trade candidates,
pricing models, a practice account, and your real holdings. You open it in a browser
at `https://app.neuralstrike.co`, behind a password and an authenticator code; a
second, read-only copy of most screens is public at `https://live.neuralstrike.co`.

As shipped it places no real orders. Every trade the app opens by itself is **paper** —
a simulated position priced against real market data — and your Schwab portfolio is
read-only. The one exception is the **order ticket** (**Send Live Order** on a trade's
detail panel): once you switch live orders on, by hand, on the server, it sends that one
trade to Schwab after Schwab has previewed it, behind your authenticator code. Nothing
else in the app can place an order, and it can cancel only an order it sent itself.

## The one idea behind it

Most retail options tools show you *prices*. This app is built around a different
question: **who has to trade next, and why?**

When you buy an option, a professional market maker (a "dealer") usually takes the
other side. Dealers do not want a directional bet — they want the fee. So they hedge,
buying or selling the underlying stock to stay neutral. As price moves, their required
hedge changes, and they must trade again. That forced, mechanical flow is large,
predictable, and visible in the options chain if you measure it.

Almost every screen in this app is a different lens on that idea:

- **Dealer Positioning** measures the hedging pressure directly.
- **Flow Alerts** and **Net Premium & Flow** watch where the option money is actually going.
- **Sentiment** and **Market Regime** describe the environment that pressure acts in.
- **Option Signals**, **Strategy Finder** and **Rescue** turn it into specific trades.

If you only ever learn one concept from this guide, make it dealer gamma — it is
explained in plain language under [Dealer Positioning](#dealer-positioning).

## How the app is put together

Three layers, running as separate programs on your server:

| Layer | What it is | Why you care |
|---|---|---|
| **The gateway** | `schwab-proxy` on port 8100. Holds your Schwab login and fetches all market data. | If this is down, nothing has fresh data. Start it first. |
| **The services** | Eight background programs (ports 8210–8213, 8215–8217 and 8219), one per subject area: sentiment, options, portfolio, trade, market, news, the site's blog, and the X accounts feed. | They do the work — scanning, scoring, collecting — whether or not a browser is open. |
| **The web app** | What you look at, on port 8500. | It **only displays**. It never calculates anything itself. |

Between them sits a small in-memory database (Redis).
Services write their results into it; the web app reads them and repaints. The
public live screens are a second copy of the web app, on port 8501, which can
only read: it holds no login and nothing a visitor does there reaches your app.
They start in that order — Redis, the gateway, the services, the web app — as
`systemd` units behind one target, and start again by themselves when the server
boots.

The practical consequence: **a page showing stale or missing data is almost always a
service problem, not a page problem.** [System Status](#system-status) tells you which
one. Refreshing your browser will not help; restarting the service will.

## The three questions the menu answers

The left menu is grouped into captioned sections. Three of them each answer one
question; the fourth, **HELP**, holds [How to Use This App](#how-to-use-this-app).
Above them sit the three entry points, with no caption: **Desk** (*what is happening
right now?*), **Macro Board** (*what is the whole market doing?*) and **Symbol**
(*tell me everything about this one ticker*).

Each screen has one name, and the menu, the page header, the browser tab and the
public site all use it (the public Rescue form, *Rescue my Sh\*tty trade*, is the
one exception). On a phone (a window narrower than 960 pixels) the menu
is hidden: tap the logo to slide it out.

### MARKETS — *what is the market doing?*

| Page | Reach for it when… |
|---|---|
| **Dealer Positioning** | You want to know where price is likely to stick or accelerate today. |
| **Net Premium & Flow** | You want to see where today's option money is going, or where the open contracts sit. |
| **Opportunity Board** | You want the whole watchlist ranked on one screen. |
| **Flow Alerts** | You want to see the unusual option activity the app flagged today. |
| **Market News** ▸ Headlines | You want today's headlines, SEC filings and insider buys, tagged by ticker. |
| ▸ X Feed | You want the posts of the market accounts you watch on X, in one list. |
| **Trend & Sentiment** ▸ Sentiment | You want one number for market mood, plus what *character* the tape has. |
| ▸ Bull / Bear Map | You want to see which sectors, industries and stocks are rising or falling, and leading or lagging. |
| ▸ Sector & Industry | You want to know which sectors and industries are working. |
| ▸ Sector Rotation | You want to know whether money is moving to offense or defense. |
| ▸ RRG | You want the same rotation picture as a map with trails. |
| ▸ Momentum | You want to know what has been persistently strong, and whether chasing pays. |

### STRATEGY — *what should I trade?*

| Page | Reach for it when… |
|---|---|
| **Strategy Tools** ▸ Calculator | You have a specific trade in mind and want its risk, reward and breakeven. |
| ▸ Simulator | You want to know how that trade behaves as price, time and volatility change. |
| ▸ Expected Move | You want to see whether your strikes sit outside the market's expected range. |
| **Options** ▸ Option Signals | You want today's ranked credit-spread and directional candidates. |
| ▸ Income Window | You want the morning's ranked income trades, 30 to 45 days out. |
| ▸ Captured Signals | You want to follow the signals the app recorded and see if they worked. |
| ▸ Paper Ledger | You want your own hand-kept practice trades, and the posted trade ideas the app tracks there. |
| ▸ Paper Account | You want the automated practice engine's account. |
| ▸ Shares | You want the stock the practice account holds after an assignment. |
| ▸ Rescue | You have a credit spread going wrong and want ranked repair options. |
| **Opening Scalp** | You want the 08:36 read of the open, and the 15-minute reads after it, for SPX, SPY, QQQ, /ES and /NQ. |
| **Strategy Finder** | You have one symbol and want the best structure for it. |
| **Trade Analyzer** ▸ Overview | You want a read on one stock over the next weeks and the longer term. |
| ▸ Evidence | You want to know why that read says what it says, and how often it has been right. |
| ▸ Rank Board | You want a ranked shortlist to pick a stock from. |
| ▸ Trade Plan | You want the read as a plan: structure, entry, stop, target and time stop. |

The autonomous Claude paper trader (*Claude Trades*) was removed on 2026-09-22.

### ACCOUNT — *what do I own, and how did I do?*

| Page | Reach for it when… |
|---|---|
| **Portfolio** | You want your real Schwab holdings with live P/L and sector context. |
| **More** ▸ EOD Report | You want the day's results across every book. |
| ▸ Blog | You want to put an entry on the public site's Blog, or take one off. |
| ▸ Social Cards | You want to post a market report, trade idea or blog entry to X, Facebook or Instagram. |
| ▸ Model Health | You want to know whether the chances the app states have matched what happened. |
| ▸ User Manuals | You want this guide and the other four. |

### HELP — *how do I use this?*

| Page | Reach for it when… |
|---|---|
| **How to Use This App** | You are new to the app, or showing it to someone who is: a plain-English tour of every page, with a narrated tour of each. |

At the very bottom of the menu sit the machine-level controls — **System Status**,
**Settings**, a red-outlined **Stop All Services** button, and **Sign out** last of all. They
are separated deliberately: none of them is a step in a trading workflow. Sign out
takes the bottom slot on purpose, because on a phone the bottom edge is the easiest
thing to hit and it is the one control down there that costs nothing to press by
mistake.

## A trading day, page by page

This is the intended path through the app. You will not use every page every day.

**Before the open (07:00–08:30 CT).**
Start at **Macro Board** for the overnight tape — futures, volatility, currencies.
Then **Sentiment** for the mood reading and the day's regime. Then **Dealer
Positioning** on `SPX` or `SPY`: note the gamma flip level and the call/put walls,
because those are the levels price will interact with all day. The app has already run
a **premarket Claude briefing** you can open from the **Briefings** dropdown.

**At the open (08:30–09:00 CT).**
The paper engine does nothing before its first hourly cycle at 09:00, and you should
treat the first minutes the same way — opening prints distort every measure on these
screens. **Opening Scalp** gives its read of the open at 08:36, and a fresh one every
15 minutes from 08:51. Watch **Flow Alerts** for early unusual activity.

**Finding a trade (09:00 CT onward).**
**Option Signals** auto-scans every 15 minutes and ranks candidates 0–100. Or start
from **Opportunity Board**, pick the hottest symbol, and run **Strategy Finder** on it
to compare every structure. Either way, send the candidate to **Calculator** to see its
risk and breakeven, **Simulator** to see how it behaves, and **Expected Move** to check
your short strike sits outside the expected range.

**Committing.**
Send it to **Paper Ledger** (your own book) or let the engine work in **Paper Account**.
**Captured Signals** follows the signals the app recorded, whether or not you took them.
With live orders switched on, **Send Live Order** on the trade's detail panel opens the
order ticket for a real order instead.

**Managing.**
**Rescue** flags credit spreads that have gone against you and ranks the repairs.

**After the close.**
**EOD Report** aggregates every book. **Portfolio** shows the real account.

## What the numbers are, and are not

Three things are worth knowing before you trust a screen:

1. **Almost everything is derived, not quoted.** Schwab does not publish a
   time-and-sales tape for options, so "premium flow" in this app is *unsigned traded
   dollars* — money that changed hands through calls versus puts. It is a
   money-weighted put/call read, **not** net buying. Nothing on these screens can tell
   you whether a trade was opened or closed, or who initiated it.

2. **Some numbers deliberately disagree with your broker.** The
   [Expected Move](#expected-move) page's implied volatility and move are defined
   differently from ThinkorSwim's, for documented reasons. Do not "fix" them to match.

3. **Where a signal is weak, the app says so.** An empty gauge arc means "no usable
   reading", not zero. A regime labelled *Unclear* means the evidence genuinely is.
   That is a design choice — an earlier version rendered missing inputs as confident
   numbers, which is worse than showing nothing.

## Conventions used throughout this guide

- **All times are US Central (CT)** unless stated. The regular session is
  08:30–15:00 CT (09:30–16:00 ET); on a half day it closes at 12:00 CT.
- **Index symbols are shown without Schwab's `$`** — SPX, NDX, VIX — and typed
  the same way. A future keeps its slash: /ES, /NQ.
- **Prices, strikes, ratios, percentages and dollar totals print two decimals.**
- **DTE** means days to expiration. **0-DTE** as a *term* means expiring today; the
  Option Signals' **0-DTE tab** is a wider bucket covering **0–4 DTE**, so check the
  Expiry column rather than assuming same-day.
- **PCS** = put credit spread (mildly bullish). **CCS** = call credit spread (mildly
  bearish). **IC** = iron condor (both, neutral).
- Scores are **0–100 with higher meaning better**. The sentiment composite runs
  **0–10**: high means calm, supportive conditions and low means stress.
- **Every data screen carries the same furniture**: the page name on the left of
  one title line, and on the right the time that reading was last confirmed
  current, then the page's buttons with the main action rightmost. A line of
  counts sits under it.
- **"Updated 10:42 CT" is not a clock.** It is when the service behind the
  page last confirmed the reading, so a page can sit at the same stamp all
  weekend and be perfectly healthy. A page that has published nothing says
  *Waiting for data* instead of inventing a time. Only the pages that publish on
  a **schedule** ever turn the stamp amber; a page you refresh by hand is never
  called stale, because its age tells you nothing.

---

## Desk

*Menu: pinned at the top of the rail, above Macro Board and Symbol · Route `/desk` —
also the app's home page, so plain `http://127.0.0.1:8500` lands here*

### What it is

One screen that answers, in order down the page, the four questions a trading
session actually opens with:

1. **What is the market doing?** — the top strip and the Bull / Bear Map strip
2. **Where is the structure?** — Dealer Positioning
3. **What should I act on?** — the Opportunity Board and Flow Alerts
4. **What is being said?** — Headlines

That sequence is the whole design. It is also the admission rule: a panel earns a
place here only if it answers one of those four *at a glance*. Screens that reward
deliberate study — the RRG, the sector heat grid, the momentum leaderboard, the
Calculator, the Simulator — are deliberately absent, not overlooked.

### When to open it

First thing, and whenever you have lost the thread. Every panel is a summary of a
page that goes deeper, and **clicking any row opens that page already set to the
symbol you clicked**.

It is also the screen to **leave open**, because it is the only one that will
interrupt you: new flow alerts and symbols joining the Opportunity Board are announced
out loud and the arriving row glows for ten seconds (see *Spoken arrivals* below).

### The panels

**Countdown.** The time left to the close, or to the next open, is at the very
top right of every page, beside the **Market open / closed** pill. It was the
first tile of this strip until 2026-11-30.

**Freshness dot.** Beside the page's **Updated** stamp: green when the dealer data
is live, amber when it is stale or its age is unknown. Hover it for the age.

**Top strip.** Three gauges of the same size, **Sentiment**, **Trend** and
**Momentum**, then the wider **Regime** tile. Each gauge is a half dial of five
coloured segments with a needle, filling its tile; the title sits in the tile's
top-left corner and nothing else is printed on it.

The **Regime** tile is five panels in a row, each with its picture, its name and
what the market does in it: **Balanced** (two-sided flow), **Whipsaw** (chop, no
edge), **Trending** (directional persist), **Breakout** (range expansion) and
**Stressed** (forced selling). The current regime's panel is lit in its own
colour and the other four are dim. The Trending panel also shows the
direction: **green** with a rising line when the trend is up (Rallying,
Firming), **red** with a falling line when it is down (Retreating, Softening).
A trend the app names no direction for (*Trending · mixed* in the hover) is
**grey** with a flat line. When the page opens, and whenever the regime
changes, the light runs across all five once and then stays on the current one.
With no regime committed, all five stay dim. Hover the tile for the regime in
words, with its direction (Rallying, Retreating).

| Gauge | Segments, left to right | Needle |
|---|---|---|
| **Sentiment** | Bearish, Leans Bearish, Neutral, Leans Bullish, Bullish | Today's sentiment score |
| **Trend** | Strong Down, Down, Flat, Up, Strong Up | Today's trend score, in five 20-point bands |
| **Momentum** | Falling Fast, Falling, Flat, Rising, Rising Fast | The sentiment score against its close three sessions ago |

On Sentiment and Trend the two small pointers on the rim, **W** and **M**, are the
week and month readings, so today can be read against its recent normal. The
segments are drawn the same width although the score bands are not (Sentiment's
are 0 to 3, 3 to 5, 5 to 7, 7 to 9 and 9 to 10): the needle sits as far through
its segment as the score is through its band. All four run red on the left to
green on the right, so Regime is drawn stressed to balanced.

The Sentiment gauge is the Sentiment page's **Bias**: the same score through the
same five words. It says nothing about which way the score is moving; that is
**Momentum**. The two can disagree: a low score that is climbing points at Leans
Bearish and at Rising. A gauge with **no reading** is drawn dimmed with no needle,
never with a needle parked at one end.

**Market Regime** is a separate and independent read — the tape's own committed
direction, not the composite's — which is why it sits at the far end.

**The overnight line.** From 20:00 to the open (Central) the private app shows one
line under the gauges, here and on the Sentiment page. The gauges and the regime stay
at the last close; this line says what has happened since.

| Reading | What it says | What it has meant for the day |
|---|---|---|
| **Move** | /ES, SPY and QQQ against their price at the close | About where stocks would open. Nothing after that |
| **Night's range** | /ES high to low since 17:00, **Quiet**, **Usual** or **Wide** against the 20 nights before, each read to the same hour | How far the day may travel, not which way: the middle day ranged 0.72% after a quiet night, 0.87% after a usual one and 1.03% after a wide one |
| **Path** | **Rising**, **Falling** or **Sideways**: whether /ES has kept at least half of that range in one direction | Nothing. After a move of 0.25% or more the session went the same way 37 times in 67 |

Those figures are from 140 sessions, 26 May to 11 December 2026, read at 03:00. They
are in-sample and nearly all from before stocks traded overnight. Into the Monday of
the futures' expiry week there is no /ES move, because its prices step to the next
contract that evening. A reading older than 20 minutes is greyed and says **Not
current**. Nothing in the app is scored, alerted or traded from this line. Settings:
**Settings → Configuration → Overnight reading**.

**Hover a gauge** for what the tile no longer prints: the reading in words, its
numbers (the score and the Day, Week and Month values, or the three-session
change), and a sentence on what it means. The Trend hover names the flight word
(Climbing, Stalling, Circling, Gliding, Diving) and the Regime hover names the
direction (Rallying, Retreating…). Since 2026-12-10 `/sentiment` draws these
same gauges and this same Regime tile, from the same code, so the two screens
never show or explain one reading two different ways.

Note the strip shows *no price at all*, and that is deliberate. SPX and QQQ appear
in Dealer Positioning immediately below with more context, and the two panels read
from different caches with independent update counters — so showing both could
display two different prices for one symbol on one screen.

**The Bull / Bear Map strip.** Between the top strip and the panels: one chip for
each of the eleven sectors, under a count line such as *4 of 11 sectors rising and
leading today*. Every chip shows two time frames at once. Its **colour, and its
place in the row, are today's move**, the best sector first; the **thin line down
its left edge is the last three months**. The two often disagree, and that is the
useful part: a sector that has led all quarter but is red today is being sold into,
and one that has lagged all quarter but is green today is where money went this
morning. The line under the count says what the strip is sorted by. Before the
open and at weekends there is no session move to read, so every chip falls back to
the three-month view and the strip says so; a colour seen then is not a statement
about today. Chips change places only when a move is big enough to matter. Click
one to open the [Bull / Bear Map](#bull-bear-map), which always shows the
three-month view.

**Dealer Positioning.** One row each for **SPX, SPY, NDX, QQQ** (each index beside
its fund): price and day
change, the **gamma flip** with the signed distance to it, the **call and put
walls**, net gamma exposure, and a regime chip. The small bar shows where price
sits *between the two walls*.
With futures gamma on (`[futures] gamma = "show"`), the panel holds six rows in this order:
**SPX, SPY, /ES, NDX, QQQ, /NQ** (each future beside its index and ETF; the list is
`config/news.toml [desk] dealer_symbols`). With it off the panel is the four equity rows.
A future has no day change, so under its price it says when its capture was taken, and its
walls grey out when that capture is old. A future whose session is not the current one
(a weekend, a holiday) shows the session date. The rows also appear on the public Desk.

The chip reads **LONG GAMMA · PINS** or **SHORT GAMMA · RUNS**, and it is derived
from price-versus-flip and nothing else. Net gamma exposure is shown beside it as a
magnitude only. The two can legitimately disagree, and when they do that is real
information — but the screen will never print two conflicting regime claims in one
row. See *Dealer Positioning* below for what these levels mean.

**Opportunity Board.** The six hottest names, each with its score, a one-line reason,
its at-the-money implied volatility **and whether that is rising or falling**, net
premium, put/call ratio, its Buy / Neutral / Sell signal, and a setup tag when one is
active. The **Buy / Neutral / Sell** counts in the panel's head are the Opportunity
Board page's own, so they cover the whole watchlist and not only the six rows under
them.

There is no "edge" column. Edge normally means implied volatility minus *realized*
volatility, and the board's rows carry no realized-volatility series — so the column
would be decoration. Implied volatility's **direction** is published instead, and it is the
more useful half: it is what separates a volatility-crush setup from a
negative-gamma cascade.

**Flow alerts.** The nine newest unusual-options events, one line each: time,
symbol, alert type, what traded, size, and how unusual it was. It is the top of the
**By time** list on [Flow Alerts](#flow-alerts).

The alert itself says **call or put**, never *bought* or *sold*. Schwab publishes no
time-and-sales tape, so no one knows which side initiated. Any product that tells you
"$3.9M of calls were **bought**" is inferring it, usually from the bid/ask side, and
that inference is often wrong.

This app now makes the same inference, and labels it as one. Under a row that names
one contract (unusual volume, outsized bet) a thin bar gives the estimated
share of that contract's volume that was bought (white) or sold (grey). The empty rest
is **unknown** (the service's word for it is *unlabelled*) and is always
left showing, so the estimate never looks better measured than it was. See [Flow Alerts](#flow-alerts) for how it is made and how far to trust
it.

**Headlines.** The fourth panel, beside Flow alerts: the nine newest items from
[Market News](#market-news), one line each — the time in Central, the feed, and the
headline, which opens the article itself in a new tab (so the row is not a
click-through the way the other panels' rows are). **All headlines →** opens Market
News, where the filters and Trending live. On the public live Desk the panel shows
only the feeds marked public. The count is a setting (*Settings → Configuration →
Market news → Headlines on the Desk*); nine matches the alert list beside it.

**The Desk shows no positions.** Until 11 October 2026 the fourth panel was
*Positions* — paper trades and captured signals merged, each with an OK / Watch /
At risk / Rescue flag — and Headlines was a strip under the grid. Positions now live
only on their own pages: **Paper Account**, **Captured Signals**, **Rescue** for the
ones in trouble, and the [Symbol](#symbol) page for one name.

**Market read.** A button at the top right of the page, with the time of the
reading and its count as its second line; it opens the reading as a popup, and it
glows for five minutes after a new reading. Seven readings — direction,
breadth, structure, volatility, flow, cross-asset and volume — each marked **Tailwind**,
**Headwind** or **Neutral** *for stocks*, retaken on the clock every 15 minutes while
the market is open. Each one is a reading that already exists on another page; this
panel only says which way it points and what changed since the last reading. It is the
closest the app comes to reading the Desk, the [Macro Board](#macro-board) and
[Flow Alerts](#flow-alerts) together, and it does it by fixed rule, with no generated
text. A row whose data is missing or out of date reads **No reading**, which is not
Neutral; when the Market read is switched off in Settings the button leaves the page.

Use it to see **whether the layers agree**. A rising tape with structure and volatility
both reading Headwind is a different day from one where all seven agree. **Volume** is the
one to read differently: heavy volume has gone with **wider** moves later in the session and
light volume with narrower ones, without saying which way, so use it to size the day rather
than to pick a side. The market reports carry the same figures in a Volume section.
**No reading** is
not Neutral: it means that row had nothing to go on. And it is **not a forecast**: the
thresholds are starting guesses, and nobody has measured whether the tally predicts
anything.

**Market report.** The second button at the top right. It opens the latest
published **NeuralStrike market report** — the same report the website publishes
five times a trading day (pre-market, the open, the first hour, midday and the
close) — in a popup, in full. The button's second line names the report, for
example **"Market close · 14 Sep · 16:20 CT"**, and **Open in a new tab**
inside the popup opens it on the website. The button glows for five minutes after
a new report is published.

It changes **when a new report is published, not on a clock**: `market_svc`
checks on every poll whether the published report has been replaced. A popup left
open across a new report reloads to the new one. The report is fetched only when
the popup is opened. Before any report has been published there is no button.

Until 6 October 2026 this was a **Market Summary** frame across the bottom of the
page (five highlights from the report over six chips that repeated the top
strip). The same buttons and popups are on the **public live Desk**
(`live.neuralstrike.co/desk`).

To the right of Market report sits **Trade idea**: it opens the website's
**Trade ideas** page (`neuralstrike.co/ideas.html`) in a new tab. Its second
line, like the other two buttons', says when the newest idea posted, for example
"Last idea · 4 Dec · 14:40 CT" ("No idea posted yet" before the first), and it
glows for ten minutes after a new idea is posted there (Settings → Configuration → Push
notifications → Public site → *Trade idea button glows for*; 0 turns the glow
off).

### Spoken arrivals

A **new flow alert** is announced in a synthetic
human voice and the row glows cyan for ten seconds. Tickers are always spelled
letter by letter rather than read as words, which is squawk-box convention and also
the only rule that survives an unbounded symbol list: "SPY" read aloud as *spy* is
actively misleading.

**Two kinds of alert name a contract, and the announcement says it.**
**Unusual volume** and **Outsized bet** are about one option, so the sentence carries its
expiry, strike and side: *"N D X. Unusual volume, 0-D T E 7 15 Put."* A **Premium shift**
is a fact about a symbol's whole premium tape and a **Hedging flip** about the whole
dealer book — neither has a contract to name, so both keep the short form: *"S P Y.
Premium shift alert, calls over."*

Numbers are spoken the way a trader hears them, not the way a computer reads them:
leading digits one at a time and the last two as a pair, so 715 is *"seven
fifteen"*, 21500 is *"two one five hundred"* and 207.5 is *"two oh seven point
five"*. This was settled by listening, not by argument. If any part of a contract
is missing or unreadable, the announcement falls back to the short form rather than
speaking a sentence with a hole in it — **shorter, never half**.

**A quiet alert glows but is never spoken.** The options service marks an alert
*quiet* when it is not yet trusted — today the two hedging-flow alerts (surge and
reversal), for as long as their phone push is off. Such a row glows like any arrival
but is neither named nor counted in "plus N more". The rule follows the mark, not
the alert type, so once their push is turned on the Desk speaks the ones fired after
that.

Three more rules are worth knowing, because each is a decision rather than an
accident:

- **All four of those kinds speak, Outsized bet included** — even though the scanner
  chime deliberately ignores that one. The reason the chime ignores it is that a
  *chime* carrying no information is noise at that detector's frequency. An
  announcement that names the ticker and the contract is not: if it does not concern
  you, ignoring it costs nothing.
- **A burst names the newest and counts the rest** — "…plus 5 more" — rather than
  reading a list. Six sentences back to back is a minute of talking over a moving
  tape.

- **A symbol joining the Opportunity Board speaks too** — *"N V D A. Joins the
  Opportunity Board, buy signal."* (a neutral signal adds no clause). The board is a
  ranking cut at six, so a symbol that dropped off within the **last 30 minutes**
  glows when it climbs back on but stays silent; otherwise two names trading places
  at sixth would talk on every refresh.

Everything about it is switchable under *Settings → Spoken alerts (Desk)* —
including **one switch per section** (Opportunity Board, Flow Alerts)
under the main one. A section switched off still glows; only its
sentence is dropped. It obeys the **same** market-hours restriction as the scanner
chime — there is deliberately no second switch to fall out of step with the first.

### What the numbers are, and are not

- **The Desk computes nothing of its own.** Every figure is produced by the same
  function that produces it on the page it came from. This is deliberate: a summary
  screen that quietly disagrees with the page it links to is worse than no summary
  screen.
- **After the close, the walls disappear rather than going to zero.** Index option
  open interest reads 0 overnight, which produces an all-zero exposure grid and
  therefore *arbitrary* walls. A greyed panel with a timestamp means "this is the
  last reading I trust", not "the market is flat".
- **The freshness indicator reports the real collection state**, including
  "unknown". It is not a decorative "live" light.
- **Silence is more often a blocked browser than a broken feature.** Browsers refuse
  to play audio until the page has been interacted with, and the refusal produces no
  error anywhere. When it happens an **Enable spoken alerts** button appears at the
  top of the Desk; one click unlocks sound for the session, and it speaks a line back
  to confirm.
- **Nothing on this page can place, change, or close a trade.** It reads and links.

---

## Macro Board

*Menu: Macro Board, directly under Desk at the top of the rail · Route
`/market` — a page of its own since 5 December 2026 (it was the first Trend &
Sentiment tab)*

### What it is

A live wall of about 80 macro instruments, grouped into fourteen framed panels. It is the
app's widest lens — the tape everything else happens inside.

### Where the data comes from

| | |
|---|---|
| Service | `market_svc` (:8215), `cache:market:dashboard` |
| Refresh | **~3 seconds** during regular hours, **15 seconds** off-hours, **60 seconds** at weekends (futures are closed) |
| Source | The proxy's raw quotes endpoint, normalized across indices, equities and futures |

### Reading the screen

**Tile colour is semantic, not directional.** Green means **risk-on**, red means
**risk-off**, grey means no data. For most instruments that matches up/down — but fear
gauges are **polarity-flipped**: VIX, SKEW, put/call, TLT, UUP and the yen (FXY) shade
**red when they rise**, because a rising VIX is risk-off even though the number went up. Colour
intensity scales with the size of the move.

**The frames, in reading order:**

| Frame | Contents | What it tells you |
|---|---|---|
| **Sectors** | The eleven S&P sectors | Ranked by the day's move. Each tile is headed by the sector's name (Energy, Technology) with the fund's symbol (XLE, XLK) under the price. |
| **Broad Market** | SPY, DIA, QQQ, IWM, RSP, QQEW | Ranked by the day's move. RSP and QQEW are *equal-weighted* — compare where they land against SPY and QQQ to see if the move is broad or driven by a few giants. |
| **Top 10** | A **BIG10** composite plus its ten mega-cap members | BIG10 shows the equal-weighted average move and a breadth subline ("5/10 up"). |
| **Industries** | Semis, software, quantum, biotech, retail, metals & mining, oil, transports (IYT), cybersecurity (CIBR), infrastructure (PAVE) | Ranked. |
| **Countries** | Twelve single-country funds | Ranked. |
| **Index Futures** | /ES, /NQ, /YM, /RTY | The overnight tape (S&P 500, Nasdaq 100, Dow, Russell 2000), when cash is closed. Each tile names its contract in brackets (`/ES[Z26]` is December 2026) and moves to the next one by itself. |
| **Cash Index ETF** | SPX, NDX | The indices themselves, each with a call/put premium subline. |
| **Commodities** | GLD, SLV, COPX, UNG | Gold, silver, copper miners and natural gas. |
| **Market Internals / Breadth** | ADVN, DECN, the net spread, TICK | How *broad* a move is. A rally on negative breadth is narrow and fragile. |
| **Volatility** | VIX, VIX1D, VIX3M, SKEW, DSPX | The market's expected volatility. VIX1D above VIX means near-term stress. DSPX is the Cboe S&P 500 Dispersion Index: how far the options market expects single stocks to move apart from each other. |
| **Options Sentiment** | Put/Call, Net Prem, MGTN | The app's own cap-weighted put/call and dollar-weighted premium skew. |
| **Currency** | DXY (via UUP), yen (FXY), euro (FXE), pound (FXB) | Dollar strength — generally a headwind for equities and commodities. A sharp yen rally is the classic sign of the carry trade unwinding, so it shades red; the euro and pound shade green when they rise, as the mirror of a weaker dollar. |
| **Fixed Income / Credit** | TLT, HYG, LQD | HYG weak while equities rally is a classic warning. |
| **Crypto / Alternatives** | GDLC, VCX | A crypto basket and a private-venture fund. |

**Five frames re-rank themselves** by the day's move — Sectors, Broad Market,
Top 10, Industries, and Countries — so leaders and laggards are always at the ends.
**Every other frame keeps its curated order on purpose**: VIX before its tenors, the
cash indices paired with their futures. That layout is itself information.

**The top rail** carries the advancing/declining **breadth meter** (two lines,
Advancing and Declining), the **new highs / lows** counts beside it, and an
**A/B skin toggle** (Instrument or Heat Lattice). The header's *Updated … CT*
stamp says how fresh the board is. Tiles **flash** when their value changes.

**New highs / lows** answers a different question from the meter: not how the
board's few dozen tiles moved, but how the whole market is trending. Titled **All
Stocks**, it is two lines over the ~3,400 stocks priced **$5 and up** on the NYSE,
NASDAQ and NYSE American: the top line counts those that **made** a new **52-week**,
**13-week** and **4-week** high today (green), the second those that made a new low
today (red). Made today means today's high went above the stock's highest high of
the window before today (today's low below its lowest low); a stock that only
matched its old high, or has not traded today, does not count. More highs than lows,
especially over 52 weeks, is a broad uptrend; lows outnumbering highs is a broad
decline under whatever the indexes say. Stocks under $5 are left out because nearly
all new lows are penny stocks (on 2026-11-27, 85 stocks at a 52-week low across all
prices, 12 at $5 and up). The counts come from
TradingView's screener, which runs 15 minutes behind the market: every minute from
08:45 CT (15 minutes after the open) until 15 minutes after the close, and once
more just after that. Until 08:45 the board still shows the last session's counts,
greyed. 13 weeks is its 3-month window and 4 weeks its 1-month window. From an
earlier session they are greyed and marked *as of the close*; when the refreshes stop
during the session (TradingView not answering) they are greyed and marked with the
time of the last good count, *as of 10:00 CT*.

**Behind each count.** Hover a count to see the sectors its stocks belong to, the most
first. They are the 11 standard (GICS) sectors, the same ones as the board's Sector
SPDR tiles, so a count can be read against XLF or XLK beside it. Click a sector for the
stocks themselves, the biggest move first, with each one's industry and the day's
high or low it reached. It answers *where* the breadth is: of the 266 new 4-week highs
on 2026-11-27, 55 were Financials, 52 Health Care and 39 Industrials, a broad advance
rather than one group's.

The sector is not TradingView's own. TradingView's screener files each stock under one
of its 127 industries and 21 groups of its own (Finance, Technology Services and so
on), which are not the GICS sectors. The app maps each industry to a GICS sector
(Settings → Configuration → New highs / lows → Industry → sector). A few industries
straddle two sectors and go to the one most of their stocks are in: TradingView's
*Miscellaneous Commercial Services* holds both Cintas and PayPal and counts as
Industrials; its *Internet Software/Services* holds both Alphabet and VeriSign and counts
as Communication Services. The Industry column in the stock list shows where each
stock came from.

**What the breadth meter counts.** The four *stock* frames only — Sectors,
Broad Market, Top 10 and Industries — so a bid VIX, a stronger dollar or a
rallying Treasury does not register as a decline, and the meter reads the equity tape
rather than the whole risk complex. The BIG10 composite is skipped, since it is the
average of the ten mega-caps already counted beside it.

**Hover a fund for its top holdings.** On a Sectors, Broad Market, Industries
or Countries tile the hover card lists the fund's five largest holdings, each with its
price and its move from the previous close, so you can see whether a sector's move is
one giant or the whole basket. The lists are kept by hand (Schwab does not publish what
a fund holds), and the card's last line says when they were checked and when the
prices were taken. A foreign company is shown by its US line (an ADR, or an
over-the-counter line where there is none), so its price is that line's, in dollars. A
thin line that has not traded for four days shows **last** and the date it traded
instead of a move, because its "move" would be against a close weeks old; one with no
trade on record shows **no trades**. USO holds oil futures, not stocks, and its card
says so. The lists are in **Settings → Configuration → Fund holdings**.

**Hover a tile for its chart.** Rest the pointer on a tile for half a second and its
card opens, with the description or the fund's holdings and, below it, a TradingView
chart of the tile: 5-minute bars of the latest session. Passing quickly over the board
opens nothing; move the pointer into the card to keep it open; one chart is open at a
time. **Expand** opens TradingView's full chart for that symbol in a new tab, with
every timeframe and tool. The free chart runs about 15 minutes behind, even for stocks
and ETFs, so read it for the shape of the day, not the price (the tile's own number is
Schwab's live one). TradingView's free chart refuses the CME futures and the CBOE, S&P
and Nasdaq indices, so those tiles (VIX, VIX1D, VIX3M, SKEW, SPX, NDX, DXY, /ES, /NQ,
/YM, /RTY) offer their text and **Expand** only. Tiles with no TradingView equivalent
(the app's own Put/Call, Net Prem, BIG10 and ADVN-DECN, and DSPX, MGTN and DECN)
show text only. The switch, bar size, theme, delay and symbol map are in **Settings →
Configuration → Tile charts**.

**Premium sublines.** Index, broad-ETF and mega-cap tiles carry a small "Call 37%" /
"Put 11%" line — that name's dollar-weighted call-versus-put premium. A dash means the
symbol is not in the collected universe.

### Why it matters

Context changes the correct trade. Selling premium into a VIX of 14 with positive
breadth is a different proposition from selling into a VIX of 30 with the term structure
inverted, even if the scanner scores both candidates identically. This board is how you
notice the difference in five seconds.

The equal-weight comparisons (RSP vs SPY, QQEW vs QQQ) and the breadth internals are
the two most under-used things here. Both answer "is this move real or is it five
stocks?" — which is the question that most often explains why a sensible-looking trade
went wrong.

> **On VIX.** It is not "the fear index" in any literal sense — it is the market's
> expected 30-day volatility of the S&P 500, derived from a strip of SPX option prices.
> Cboe publish the full method:
> [VIX methodology](https://cdn.cboe.com/api/global/us_indices/governance/Volatility_Index_Methodology_Cboe_Volatility_Index.pdf)
> and the [VIX product page](https://www.cboe.com/tradable-products/vix/).

### When to use it

First thing in the morning and any time you feel the market "changed" but cannot say
how. It is also the fastest way to confirm the data pipeline is alive — if these tiles
are ticking, the gateway and `market_svc` are both healthy.

### Caveats and gotchas

- **Breadth internals read 0 outside regular hours.** `ADVN`/`DECN`/`TICK` are
  exchange-computed and only publish during the cash session.
- `DXY` is quoted **via UUP** because Schwab cannot quote the index directly, so its
  absolute level is not the dollar index value — only its direction is meaningful.
- Futures tiles keep moving when cash is closed. That is correct, not a bug.
- **The futures tiles change contract four times a year.** Index futures expire
  on the third Friday of March, June, September and December. The tiles switch
  to the next contract 8 days before that, the Thursday of the week before
  expiry, which is when trading volume moves. The label changes with it
  (`/ES[Z26]` becomes `/ES[H27]`), and the price steps by the difference between
  the two contracts, so a jump on a roll day is the roll and not the market. The
  8 days is a setting: Settings → Configuration → Symbols & watchlists → *Index
  futures*.

### Related pages

[Sentiment](#sentiment) (turns much of this into one score) ·
[Sector & Industry](#sector-industry) · [Settings](#settings) (the bottom ticker).

---

## Symbol

*Menu: pinned at the top of the rail, under the Desk · Route `/symbol`, or
`/symbol?symbol=MU` to open one name directly*

### What it is

One screen per ticker. Type a symbol and it answers what would otherwise take about
eight pages: where price sits against the dealer structure, what the options market
is charging for volatility, what the wider market and the name's sector are doing,
what the scanner and the flow detectors found in it today, and whether you hold
anything in it.

It is built as an **index over the pages that own each fact**, never as a replacement
for them. Every band ends in a link to the page that goes deeper, and every number is
produced by the same function that produces it there — so the dossier cannot quietly
disagree with the page it links to.

### When to open it

When a name comes up — in a flow alert, on the Opportunity Board, in the news — and
you want the whole picture before deciding whether it deserves a closer look. It is
also the quickest way to check "do I already hold something in this?" before opening
a new trade, because the position band searches all three books at once.

### The bands

| Band | Question it answers | Goes deeper at |
|---|---|---|
| **Structure** | Where is price between the put wall and the call wall, and which side of the gamma flip? | [Dealer Positioning](#dealer-positioning), already set to the symbol — offered only for a name the app already collects (see the caveats) |
| **Volatility** | Is option premium rich or cheap for this name right now, and how far is it expected to move? | [Expected Move](#expected-move) |
| **Context** | What is the market doing, where does this name sit in its sector, and when does it report? | [Bull / Bear Map](#bull-bear-map) |
| **Today — Signals** | Did the scanner find a trade here today, how long has it been live, and is its score improving? | [Option Signals](#option-signals) |
| **Today — Flow alerts** | Did anything unusual trade in this name today? | [Flow Alerts](#flow-alerts) |
| **In the news** | Has anything been published about this name? The eight newest items tagged with it | [Market News](#market-news) |
| **Your position** | What do I already have on in this name, and is any of it in trouble? | [Paper Ledger](#paper-ledger) · [Rescue](#rescue) |

**Structure.** The bar runs from the put wall at the left end to the call wall at the
right, with spot as a ring and the gamma flip as a thin amber tick. Under it: which
side of the flip price sits on and how far, net gamma, and the pins-or-runs word.
Above the flip, dealer hedging tends to damp moves; below it, hedging tends to
amplify them.

**Volatility.** **Vol Rank** is the app's variance-risk-premium reading — where today's
at-the-money implied volatility sits against a year of *realised* volatility — and it
is the same number the Option Signals screen shows. **IV vs HV** divides implied volatility by
30-day realised volatility and names the result with the scorer's own words: *high* at
1.2× or more, *low* at 0.9× or less, otherwise *mid*. The **expected move** is one
standard deviation over one and seven calendar days.

**Context.** The market regime word is the one the Desk and the Sentiment page print.
The sector, industry, quadrant and rank come from the nightly Bull / Bear map; a name
the map does not rank says so rather than inventing a quadrant.

**Earnings.** Three different answers, worded three different ways:

| Reads | Means |
|---|---|
| **Earnings Oct 23 · in 35 days** | A report is on the calendar. |
| **Earnings: none scheduled** | The calendar covers this name and has nothing on it. |
| **Earnings: not covered by the calendar** | The calendar has no data for this name. A report could still be coming. |

**Signals.** Each row is a Option Signals signal for this name, with the time its
setup was first seen and how many scans it has survived (*09:15 · 3x*), its score
trend (*▲ +4.0* rising, *▼ −3.5* fading, *▬ +1.0* steady within two points, or *new*
while there are fewer than four readings — an hour of scans — to name a direction), and a small line of the setup's best score across the day. Above the
rows sits one line per setup — *Live since 09:15 · 1 gap* — because a setup can
outlive any single row: the exact strikes change from scan to scan while the idea
stays live. A dimmed row has dropped out of the latest scan; it keeps its age.

**In the news.** A story appears here only when it is **tagged** with this ticker —
the same explicit-only rule as Market News — so an empty band means nothing named
the ticker, not that nothing happened. Headlines open the article in a new tab.

### Where the data comes from

| | |
|---|---|
| Views | `options:matrix`, `options:scan_funnel`, `options:scan_day`, `options:gex_status` (whether the walls are current), `options:flow_alerts`, the three books (paper account, paper ledger, captured signals), `sentiment:regime`, `sentiment:bullbear`, `news:feed`, `news:sec` — one batched poll every 2 s |
| On-demand | `cmd:options` → `dossier` → `cache:options:dossier:<SYMBOL>`, kept 15 minutes |
| Cost | Nothing for a scanned symbol. **4–5 Schwab calls** per on-demand look-up |

**Coverage is a property of each fact, not of the symbol.** The chip beside the price
names which case you are in:

| Chip | Meaning |
|---|---|
| **SCANNED 09:30** | The app scans this name all day. Every band is filled from what it already has; nothing is fetched, not even on Refresh. The time is the last scan's, so after the close the Vol Rank and IV vs HV readings carry their age. |
| **COLLECTED** | The app tracks the dealer structure (the `VIX` and sector-ETF kind) but does not scan it, so Vol Rank, IV vs HV and earnings are looked up. |
| **FETCHED 14:32** | The app did not know the name, so it looked everything up at that time. |
| **NOT FOUND** | Schwab answered and has no quote for the ticker. |
| **FETCH FAILED** | Schwab could not be reached. The ticker may be fine. |
| **QUEUED** | The look-up has not answered in 30 seconds — the options service handles one request at a time and may be busy (a whole-chain Strategy Finder scan takes 30–40 s). It is still in line and fills in when it answers; Refresh would only queue a second one. |

Where the app already has a fact, **its own reading wins** over a look-up: the
Opportunity Board refreshes every minute, a look-up is a snapshot.

### Caveats and gotchas

- **A look-up happens only when you open a name or press Refresh — never on a
  timer.** Each one spends 4–5 calls from the same Schwab allowance the one-minute
  dealer collection depends on. A second visit within 15 minutes reuses the previous
  look-up. A Refresh within a minute of the last look-up fetches nothing either —
  the service keeps what it wrote moments ago and the page says the reading is
  already current — unless that look-up failed, which is always retried.
- **Refresh on a scanned symbol fetches nothing.** It re-reads what the app has,
  which is already fresher than a look-up would be.
- **Find trades hands off; it does not scan here.** It opens the Strategy Finder on
  the symbol and that page runs its own scan immediately, at the Finder's own cost
  (a whole-chain scan; a chain with more than 30 expirations asks which to load
  first). It is offered only once the name has a real quote, so a typo or an outage
  never sends you to a scan that cannot work. Unlike the Dealer Positioning link,
  it starts nothing recurring.
- **Walls the app collected disappear once the collector stops rather than going
  to zero**, by the same rule as on the Desk: the band says the walls are withheld,
  because the last walls drawn are not a current read. Walls the look-up read itself
  are shown with their time (*walls fetched 14:32*), since the collector never drew
  them. Either kind is withheld when net gamma reads exactly zero — the empty
  after-hours grid, whose "walls" are arbitrary — and the band says so.
- **The link to Dealer Positioning appears only for a name the app already
  collects.** Dealer Positioning keeps refreshing whatever symbol it is showing every
  minute; for a name outside the collection each refresh would be a fresh Schwab
  chain fetch, all session, so the dossier does not offer to start that.
- **The public live site has a read-only copy** at `/ticker`. It looks nothing up,
  so a ticker the app neither scans nor collects reads *NOT COVERED* there, and it
  has no Refresh, Find trades, Expected Move link or *Your position* band.
- **Nothing on this page can place, change, or close a trade.**

### Related pages

[Desk](#desk) · [Dealer Positioning](#dealer-positioning) ·
[Opportunity Board](#opportunity-board) · [Option Signals](#option-signals) ·
[Flow Alerts](#flow-alerts)

---

# MARKETS

The six entries in this section answer *what is the market doing right now*. Nothing
here proposes a trade; it establishes the conditions a trade would be taken in.

## Dealer Positioning

*Menu: MARKETS → Dealer Positioning · Route `/options/gamma`*

### What it is

The most important — and least familiar — screen in the app. It measures how much
stock option dealers are forced to buy or sell as price moves, and at which strikes
that pressure concentrates.

**The concept, in plain language.** When you buy a call, a dealer sells it to you. To
avoid taking your directional bet, the dealer buys some of the underlying stock as a
hedge. How much they need depends on the option's *delta* — its sensitivity to price.
But delta itself changes as price moves, and the rate of that change is called
**gamma**. So gamma tells you how *quickly* the dealer's hedge goes stale, which is the
same as saying how often they must trade.

Two situations follow, and they are opposites:

- **Positive gamma** (dealers are net long options). Price rises → the dealer's hedge
  needs *less* stock → they **sell into strength**. Price falls → they **buy weakness**.
  This dampens moves. Price tends to grind and pin.
- **Negative gamma** (dealers are net short options). Every hedge goes the *same*
  direction as the move — they sell as it falls and buy as it rises. This amplifies
  moves. Trends run and reversals are violent.

The price at which the sign flips is the **gamma flip**. It is the single most useful
level on this page. Above it, expect mean-reversion; below it, expect momentum.

> **Background reading.** The metric was popularized by SqueezeMetrics' *Gamma Exposure
> (GEX)* white paper (2017) and their later *The Implied Order Book* (2020). A readable
> vendor explainer is [SpotGamma's Gamma Exposure page](https://spotgamma.com/gamma-exposure-gex/).
> Note that every provider computes GEX slightly differently — the numbers on this page
> will not match another service's, and the *shape* is what you should read.

### Where the data comes from

| | |
|---|---|
| Service | `options_svc` (:8211) |
| Cache keys | `cache:options:gamma`, `:gamma_symbols`, `:net_premium`, `:gamma_analyze*`, `:gamma_briefings` |
| Collection | One snapshot **every minute**, 08:00–15:20 CT on trading days, across ~45 watchlist symbols |
| Page refresh | With each collected minute (the page checks for a new one every 2 seconds); the symbol dropdown refreshes on change |
| Storage | `gex_history.db` — five series per symbol per minute (gamma, charm, delta, vanna, premium) |
| Off-hours | The **last available session** stays on screen 24/7. Friday's chart holds all weekend. |

### Reading the screen

**Subtabs (the small row under the page tabs).** Four lenses, all on the same data:

| Subtab | What it measures | When it matters |
|---|---|---|
| **Gamma** | Hedging *intensity* — how hard dealers must trade per point of movement. | Always. This is the default and the main read. |
| **Charm** | How dealer hedges decay as **time** passes, with price unchanged. | Fridays and expiration days, when decay is fastest. |
| **Delta** | The dealers' *directional* exposure in dollars. | Judging which way the aggregate hedge leans. |
| **Vanna** | How hedges change when **volatility** changes. | Volatility-event days — CPI, Fed, earnings. |

They share one layout and are described together below. **Flow**, **Net Premium** and
**Open Interest** were subtabs here until 2026-12-05; they are now their own page,
[Net Premium & Flow](#net-premium-flow), directly under this one in the rail, and an
old `/options/gamma?tab=flow` address opens that page on the same tab.

**On the public site** (`live.neuralstrike.co/gamma`) the same page offers the same
four views.

**Bars (the left panel).** Net exposure at each strike, ±20 strikes around the current
price. The window is fixed so bar width stays constant all day. Call-heavy bars
are drawn in the Call colour and put-heavy ones in the Put colour (purple
and maroon as shipped; Settings → Appearance → Dealer Positioning
changes them). A tall bar is a strike where a lot of hedging
pressure is concentrated.

**Heat map (the right panel, three quarters of the row).** The same thing over time —
strike on the vertical axis, lined up with the bars, and the clock on the horizontal. Colour intensity is the size of the exposure; near-zero fades to
transparent so quiet strikes read as empty rather than as a colour. This is where you
see pressure *building* at a level during the session.

> **Press and hold** the left mouse button on the heat map to read a cell's value. It
> follows the cursor while held. Plain hovering shows nothing — this is deliberate, so
> the tooltip does not flicker as you move across the chart.

**The lines across the heat map.**

- **Spot** — the current price, white with a dark halo.
- **Call wall / Put wall** — the strikes with the largest call and put exposure. These
  behave as resistance and support respectively, because dealer hedging there is
  strongest.
- **Flip** — the gamma flip level described above.
- **Proj. flip** (dashed amber) — where the flip would sit once today's expiring
  options have decayed. The **gap between it and the actual flip is the drift** price
  is being pulled through as the day passes. Only drawn when something expires today.

**0-DTE hedge pressure (the small panel under the heat map).** A signed column chart in
billions of dollars. The call colour (purple, as shipped) means dealers must **buy**
into the close if price holds; the put colour (maroon) means they must **sell**. This is the most actionable single number on the
page in the last hour of trading.

**Level movement** (switch, off by default) overlays how the flip and walls have moved
during the session, as step lines. Useful when levels are migrating; noisy otherwise.

**Value picker.** What the bars and the heat map hold: **Net** (calls minus puts, the
default), **Calls**, **Puts**, or **Size** (calls plus puts, coloured by which way the
strike leans).

Net answers "which side dominates here". It cannot answer "how much is here", because
a strike with large calls and equally large puts nets to almost nothing and draws as
empty. That strike matters: dealers are hedging a great deal there, in both
directions. **Size** shows it. In Size the bars split into a call bar and a put bar
per strike, so a balanced strike is two bars of equal length, and the heat map draws
it as one of its brightest rows.

Open **Calls** or **Puts** when you want one side's positioning without the other
netted off it, for example to see how far up the chain call positioning extends.

**Balanced line** (grey, dotted). Marks a strike that is among the largest on screen
and whose calls and puts nearly cancel. It is drawn in every Value, because Net is
where you would otherwise miss it. Treat it like a wall with no direction: a level
where hedging is heavy, without a lean to tell you which way it pushes.

**Show picker.** The **Level**, or how each strike has changed: **Change since open**
or **Change over 30 min**.

The level view is mostly horizontal bands that barely move all day, because the
positions behind them do not change until the next morning's open-interest update. A
Change view subtracts that standing picture and leaves what has moved. The clearest
thing it shows is expiration-day gamma concentrating at the money: in the level view
that is a slow brightening of rows that were already bright; in Change since open it
is the only thing lit.

Read it for what it is. **A change here is repricing, not trading.** The same
positions become more or less sensitive as price moves toward or away from a strike,
as time runs out, and as volatility shifts. A row lighting up says dealers' hedging
need at that strike has grown. It does not say anyone opened a position there. For
that, use the Flow tab of [Net Premium & Flow](#net-premium-flow).

Use **Change over 30 min** for what is happening now and **Change since open** for
the session's net effect. In Locked scale a Change is measured against the same lock
as its level, so a change cell as bright as a wall is as large as a wall.

**Scale picker.** What a colour on the heat map means.

- **Locked** (the default in the app; the website opens on Adaptive). One colour is one amount for the whole session. The
  scale is set from the session's first hour and then held, so when a row brightens
  during the afternoon, the exposure there has grown. This is the scale to use
  for the page's main question: how much pressure is at this level, and is it
  building. Expiration-day gamma concentrates at the money into the close, so on
  those days the middle rows saturate late in the session. That is the chart
  telling you the truth: there is far more there than there was this morning.
- **Adaptive.** The colours stretch over whatever is on screen at this moment. Use
  it when Locked leaves a view looking flat, typically Charm or Vanna on a quiet
  day. Do not compare two Adaptive charts by colour: the same shade is a different
  amount on each.
- **Share of column.** Each strike as a percentage of that minute's total. The
  level is removed and only the shape remains. Use it to ask whether positioning
  has shifted between strikes, or to compare a large symbol with a small one.

Before the first hour is up there is nothing to lock to yet. The chart draws on the
adaptive scale and the colour strip says **settling**.

**Frame picker.** What the vertical axis measures.

- **Strike** (the default). The axis is the strike price. The spot line wanders and
  the flip and walls are horizontal. This is the frame for asking *where* the levels
  are.
- **From spot.** The axis is the distance from the current price. Price becomes a flat
  line through the middle and, with **Level movement** switched on, the levels become
  moving lines. This is the frame for
  asking *what is near me, and is it getting nearer*. A call wall that slopes down
  toward the middle is being approached; one that slopes away is being left behind;
  one that runs level is keeping pace, which happens when the wall itself is moving
  up with price. In the Strike frame you would have to compare a moving line against
  fixed rows to see the same thing.

From spot draws 10 strikes each side of price. That number is a setting, and it is
smaller than the Strike frame's 20 on purpose: every extra strike the frame shows has
to be kept in the history the service publishes each minute, around the day's low and
high, and that has a cost (see the Technical Reference). The Spot and Bar controls
hide in this frame. The projected afternoon is drawn here too, measured from the price
it holds. Level movement works as it does in the Strike frame: off leaves one line per
level at its distance from price now, on adds the path each level took.

**The projected afternoon.** From the open, the four Greek heat maps run to the close,
one column a minute: collected minutes left of a dashed **now** line, projected ones
right of it. The projection prices today's open interest with less time left and
nothing else moving, so it shows where the clock alone pushes the positioning by the
close: for an expiry that ends today, gamma and charm gather toward the strikes near
the price. It is a baseline, not a forecast, and it is recomputed every minute. Every
picker applies to it, and the contour lines run through it dashed.

**Smooth** (Off, Light, Medium, Strong; Medium by default). Averages each cell with
its neighbouring minutes and strikes before it is coloured. Without it the only
smoothing is your browser blending the picture as it enlarges it, which softens the
edges between cells and leaves minute-to-minute noise as stripes. With it the
noise is averaged out and the structure is easier to see. It is a trade: peaks
come out lower and wider, the newest minutes lag, and a cell's number is no longer
the stored reading (the tooltip says so). The contour lines are traced from the
smoothed cells, so they become fewer and cleaner. The bars, the ridge plot and the
gravity well always show the raw values.

**Contours** (switch, off by default in the app, on by default on the website). Lines of equal value drawn over the heat map,
at the top of the colour scale, half of it and a quarter, each side of zero. Colour
shows you how much; contours show you where it *changes*. Lines packed together mean
the exposure steps sharply across a few strikes, the condition for a pin or for a fast
move once price leaves. A lone outer line shows how far a band of positioning reaches.
They are taken from the heat map exactly as it is drawn, so they work in every Value,
Show, Scale and Frame.

**Gravity well** (switch, off by default in the app, on by default on the website, Gamma view only). A panel under the charts
that redraws the by-strike bars as ground: **valleys** where net gamma is positive and
dealer hedging damps moves, **hills** where it is negative and hedging amplifies them.
Price is the ball; the arrow points downhill and the diamond marks the low point the
slope leads to. It answers one question at a glance: *is price sitting somewhere that
holds it, or somewhere that lets go of it?* The sentence underneath says so in words,
including when the nearest low point is itself still negative gamma.

It is the same data as the bars, not a model, and **not a forecast**. Height is drawn
on a square-root scale (a setting) so the largest strike does not flatten the rest; a
strike's real figure is in its tooltip.

**Ridge plot** (switch, off by default in the app, on by default on the website, on the four Greek views). A panel under the
charts with the by-strike profile every half hour, stacked front to back, the
earliest at the top and now in front. The bars show the profile now and the heat map
shows every minute as colour; this shows how much each strike has *grown or shrunk*,
which colour is poor at. Open it when you want to know whether a wall was there at
the open or was built during the day, and whether price walked into it or it formed
around price (the white dot on each row is the price at that time). Height is the
size of the value, colour its sign, and it follows the Value picker. Every ridge is on
one scale set by the typical ridge, so a late pin on one strike shows as a tower
instead of flattening the rest of the day. It is a record of the session so far, not
a projection.

**The colour strip** at the right of the controls gives the heat map's colour scale in
numbers, with its unit, and says what it is tied to: *held since 09:30*, *settling
until 09:30*, *adapts to what is visible* or *share of each column*. In Locked the
by-strike bars hold the same extent, so a bar's length means the same amount all day;
a bar larger than the lock widens the axis and is never cut off.

**Spot picker.** Draw the price overlay as a **Line**, **Candles**, or **OHLC**, with a
1/5/15-minute bar size. The candles are built from the app's own one-minute samples, so
the **wicks understate the true intra-minute range** — do not read them as exact highs
and lows.

**Explain / Analyze / Briefings (top right).**

- **Explain** opens a plain-language infographic for the one symbol you are viewing.
- **Analyze** asks Claude to read the live `SPX` / `SPY` / `QQQ` positioning and opens
  a report — regime and bias gauge, a price-level ladder per index, a what-if for
  rally / sell-off / chop, and a "why is this happening" section at the bottom.
- **Briefings** opens the four automatic runs — premarket, ~18 minutes after the open,
  midday, and the close — plus a **History** picker for previous days.

### Why it matters

This is the app's edge, such as it is. Support and resistance drawn from chart patterns
are subjective; gamma walls are computed from open interest that anyone can verify, and
they exert real mechanical force because dealers are contractually obliged to hedge.

Four concrete uses, one per family of view:

1. **Strike selection** (exposure views). Selling a put credit spread below the put
   wall is materially safer than selling one above it, because dealer buying supports
   that level.
2. **Expectation setting** (exposure views). Above the flip, an intraday breakout is
   more likely to fail than follow through. Below it, the opposite. This alone should
   change position size.
3. **Confirming a bias** (**Flow**, on [Net Premium & Flow](#net-premium-flow)). Positioning tells you where dealers *are*; the
   premium ribbon tells you which way today's money is leaning, and its crossover
   dates that change to a minute.
4. **Choosing an expiry, and choosing a name** (**Open Interest**, **Net Premium**,
   also on Net Premium & Flow). Open
   Interest shows which expiration and which strikes hold the open contracts, so a DTE
   choice stops being arbitrary.
   Net Prem is the only view that compares symbols, which is how you notice that the
   flow you are looking at is ordinary for that name — or is not.

**Where it is weak.** Open interest is a snapshot, not a live tape — it updates once a
day. The dealer-is-short-gamma assumption is a convention, not a fact; it is usually
right for index options and less reliable for single stocks. And the exposure numbers
scale arbitrarily between providers, so only the *shape and levels* are meaningful.

### When to use it

Premarket, to set the day's levels. Again in the last hour, for the 0-DTE hedge
pressure panel. And any time you are choosing strikes.

### Caveats and gotchas

- **Index open interest reads zero after hours.** `SPX` and `NDX` report zero open
  interest overnight, which produces all-zero grids and meaningless wall levels. Read
  index gamma during the session only.
- **`NDX` quotes mixed strike spacing** (5-wide near the money among 10-wide). The app
  resamples onto an even ladder to stop the heat map from banding; real strikes pass
  through untouched.
- Off-hours the page shows the **last session**, not live data. The status line says so.
- **/ES and /NQ (only when futures gamma is on).** They appear in the symbol list after
  `SPX` and `NDX`. The strikes are those within the percentage the note above the chart shows
  (5 % as shipped) of the future's price, over the next 7 days, the options are valued at 50 (/ES) or 20 (/NQ) a point, and
  the session runs 17:00 to 16:00 Central, so the page may show a session dated tomorrow
  evening. The chain is read every minute by day and every 5 minutes overnight. The Flow
  and Open Interest panels (on Net Premium & Flow) say "Futures options carry no … here
  (/ES), so this panel is not drawn", and there is no projected afternoon. At the 16:00-17:00 halt, over a
  weekend and on a holiday the page keeps the last picture it built and names its session
  in the note; while it is trading, a gap in the feed leaves the page blank rather than
  showing an older picture; if the app's cache was cleared it is blank until the future
  trades again.
  Limits: CME's early-halt days are not modelled; the dealer regime uses the equity close
  for its time-of-day setups; quarterly options are drawn through their whole expiry
  session (Thursday 17:00 to Friday 16:00), and settle at the 08:30 open but stay drawn
  until 15:00 that day; in that session only the expiring contract's options are shown,
  the next contract's join at the 17:00 roll, so the page is blank from 15:00 to the
  16:00 halt on a quarterly expiry day.
- **Flow, Net Prem and Open Interest each carry their own caveats** — see
  [Net Premium & Flow](#net-premium-flow). The two that catch people out: Net Prem's filter shortens the *board*
  and not the chart, and Open Interest's columns are expirations, not time, so nothing
  on it moves during the session except the price line.

### Related pages

[Flow Alerts](#flow-alerts) (its Dealer Positioning link opens this page on the chosen symbol) ·
[Opportunity Board](#opportunity-board) (its **Vs flip** column is this page's flip,
per symbol) · [Expected Move](#expected-move) (whether your strike is reachable at all).

---

## Net Premium & Flow

*Menu: MARKETS → Net Premium & Flow · Route `/options/net-premium-flow`*

### What it is

Where the option money is going, and where the open contracts sit: three views that
were Dealer Positioning subtabs until 2026-12-05. It sits directly under Dealer
Positioning in the MARKETS rail. Its subtabs are **Net Premium**
(the default), **Flow** and **Open Interest**, and each has its own address
(`?tab=net-prem`, `?tab=flow`, `?tab=open-interest`).

### Where the data comes from

The same as Dealer Positioning: `options_svc` (:8211), `cache:options:gamma` for Flow,
`cache:options:net_premium` for Net Prem, and the Open Interest chain read on demand.
The page adds no Schwab calls of its own. The Symbol dropdown, the header buttons and
the refresh countdown work as they do on Dealer Positioning.

**On the public site** (`live.neuralstrike.co/net-premium-flow`; the old `/net-premium`
address forwards there) the page offers Net Prem and Flow. Open Interest is left out
because its wider chain costs Schwab calls. The public Net Prem shows SPY, QQQ and
BIG10 in Skew % to start, and a visitor's changes last only for that visit.

### Net Prem — many symbols at once

The only view on this page that shows **more than one symbol**. It plots **net
premium**, call premium minus put premium, as one line per name: up to **11** at once
from a menu of **28**. The headline counts how many symbols calls lead, and the line
under it names those that lean the other way.

**The Board** beside the chart lists all 28 with today's figures: a bar of puts against
calls, the skew and the net. It is also the picker.

- **Click a row to plot it or take it off.** A plotted row is marked and its line
  carries its name and value at the right-hand end.
- **The filter above the board shortens the list; it does not change the chart.** You
  can plot `SPX` next to `XLK`. With a group chosen, **Plot this group** plots it.
- **Clear** empties the chart; **Reset** goes back to the starting symbols.
- **Each symbol keeps a fixed colour** whatever else is on the chart, so a line
  means the same thing between sessions.

**The lit line.** One line is bright and the rest are thin. It is the plotted symbol
whose skew moved most over the last **120 minutes** of the session, and the light moves
on only when another symbol has moved at least 5 points more, so it does not flicker
between two. Point at a row or a line to light another. These figures are in Settings →
Configuration → Net Premium & Flow.

**A change of side** (call-led to put-led, or back) is called only after it has held for
three readings, and the first 15 minutes of a symbol's session are ignored, because skew
swings from end to end on the first few contracts.

**Skew % / Dollars.** The magnitudes span roughly four orders: measured live, SPY at
−$375M sat beside DIA at +$0.1M on the same axis, which renders DIA as a flat line on
zero.

| Setting | Shows | Use it to |
|---|---|---|
| **Skew %** (the start) | Net as a share of **that symbol's own** premium | Compare a large name and a small one side by side: the same two symbols read −46.6% and +2.5% |
| **Dollars** | The real money, on one scale | Judge whether a figure is big enough to matter |

**Calls against puts**, under the chart, sets out each plotted symbol's calls, puts and
net, and **Open SPX flow** opens the lit symbol on the Flow tab. Symbols, filter and
scale are all remembered.

**Replay session**, here and on Flow, plays the day back in about 14 seconds. Nothing
plays by itself, new data waits until the replay ends, and a click ends it. It is not
offered in the first ten minutes, when there is little to play.

> Sector history begins the day the feature shipped, so those lines fill in going
> forward rather than showing a long back-history.

> An empty chart says why: still **loading**, **nothing collected yet** today, or the
> data has **never been published**. When the readings stop arriving, the line under
> the chart says so.

### Flow — price above premium

Where Dealer Positioning's exposure views ask *where are dealers positioned*, Flow asks *where is
today's money actually going*, for the one symbol you are viewing.

**What it draws.** The symbol's price on top and, on the same clock below it, call
premium and put premium, with the gap between them filled in the colour of the side that
leads. Price has its own panel so the two can be read against each other minute by
minute. **The crossover is the read**: the moment call premium overtakes put premium, or
the reverse. That is the same event the [Flow Alerts](#flow-alerts) page logs as a
*Premium shift*, shown here in context so you can see whether it was a decisive break or a
wobble around the line. The headline says who leads and by how much, and the line under
it says when the lead last changed hands.

**The other elements:** the figures for one minute (price, calls, puts, net, skew and
contracts), and **Premium by strike**, a ladder of puts and calls at the strikes around
the price. The strike with the most call premium and the one with the most put premium
are marked on the price panel. Point at any minute and all of it goes to that minute; a
minute whose ladder was not collected says so rather than showing an older one.

> **Premium here is mid-based, unsigned and forward-only.** *Unsigned* matters:
> Schwab publishes no time-and-sales tape for options, so this is
> **dollars through calls versus puts** — a money-weighted put/call read, and
> **not** net buying. A large call figure is equally consistent with someone buying
> calls and someone selling covered calls. *Forward-only* means the series begins
> when collection starts each morning; there is no overnight carry.
>
> **It is also re-priced every minute, and that matters as much.** Each figure is
> today's volume so far valued at the *current* option prices, not a running total
> of what traded. Measured on five stored sessions, each line fell in roughly four
> minutes out of ten on the indexes, and `SPX`'s call line on one day peaked at
> $2.5 billion and closed at $1.5 billion. Calls gain and puts lose value as a stock
> rises, so the net of the two follows the stock's own price: on the indexes it
> stepped the same way as price in about nine minutes out of ten. A crossover can
> therefore come from a price move with no new trading. About one crossover alert
> in four on those sessions needed one side's figure to *fall*, which trading cannot
> do. Treat the ribbon as a picture of where today's volume is worth the most right
> now, and confirm a crossover against price before reading it as money moving.

### Open Interest — open contracts by strike and expiry

A map of where the open contracts sit: strikes down the side, the **next
expirations** across the top, and a brighter cell where more contracts are open. Every
expiration the symbol has is shown, and the scroll bar under them reaches the ones that
do not fit. **SPX is the exception**: its whole chain is too large to ask Schwab for,
so it shows its nearest twelve (Settings → Configuration → Open Interest tab → **Symbols
not shown whole** and **Expirations for those symbols**). The expirations take 60% of
the map's width and the put and call bars 40%. Calls and puts wear the colours chosen
for Dealer Positioning (Settings → Appearance): the bars take each side's main colour,
with the same lit edge and glow as the bars on Dealer Positioning, and the labels its
paler one. It
answers *which strikes, in which expiry, hold the positions*. It replaced the Term
subtab (net gamma by expiry) in November 2026.

- **Where the price sits.** The line on top places the price among the levels of the
  expiry you clicked: the **put wall** (the strike with the most put interest below the
  price), **max pain** (the strike at which all the open contracts would be worth the
  least at expiry) and the **call wall** (the most call interest above the price). Each
  carries its distance from the price in points and per cent. The line is coloured
  in the put colour below the price and the call colour above it, and the band
  between the two walls fades from each wall's colour to almost nothing at the price.
- **The strike map.** One strike axis. Each row holds that strike's cell in each
  expiry, shaded by calls plus puts, and beside the cells the chosen expiry's bars:
  puts to the left, calls to the right. The walls and max pain are named on their
  rows, and the dashed line is the price.
- **Choosing an expiry.** Click its button or any cell in its column. The bars, the
  line on top and the side rail all change to it, and your choice is kept while the
  page refreshes.
- **Total or Net.** **Total** draws each side's count. **Net calls less puts** draws
  only the excess of the larger side at each strike.
- **The side rail.** **The read** states the counts and distances in sentences written
  from the numbers; **Levels** lists them highest strike first; the chosen expiry's
  **open interest** card gives its calls against puts in per cent, its **put / call
  ratio** (put contracts divided by call contracts), both counts and a split bar; and
  **Whole chain**, under it, gives the same over every expiration. A count of open contracts says where
  positions sit, not who holds which side.
- **Hover** a cell or a bar for the exact counts.
- **How fresh it is.** The whole chain is fetched from Schwab in several requests,
  at most every 120 minutes per symbol (**Wider chain fetched every**), and reused in
  between. Open interest is published once a day, so nothing is lost by it. If the
  fetch fails, the tab shows the expirations of the seven-day chain it already has
  and tries again after 10 minutes (**A failed fetch is retried after**).

> **Its columns are expirations, not time.** Open interest is published once a day,
> so nothing on this tab moves during the session except the price line. A weekly and
> a monthly sit one column apart whatever the gap between them.

> **It does not say who holds which side.** A count of open contracts shows where
> positions sit. Whether dealers are long or short them is an assumption the Gamma
> view makes and this tab does not.

The figures cover the whole chain. Only the rows are cut, to the strikes within 6% of
the price, and a chain with more than 48 strikes there is drawn in wider steps, each
row the sum of the strikes it holds; the note under the map says when. Both numbers,
and the rank at which the colour scale tops out, are in **Settings → Configuration →
Dealer Positioning heatmap → Open Interest tab**.

### Related pages

[Dealer Positioning](#dealer-positioning) (the positioning these flows are read
against) · [Flow Alerts](#flow-alerts) (the premium shifts and unusual volume, logged
as they happen).

---

## Opportunity Board

*Menu: MARKETS → Opportunity Board · Route `/options/matrix`*

### What it is

Every symbol the app tracks — around 45 to 90 names — as one sortable row each. It is
the triage screen: instead of opening Dealer Positioning for twenty tickers, you sort
this board and open the two that stand out.

### Where the data comes from

| | |
|---|---|
| Service | `options_svc` (:8211), aggregator over `cache:options:matrix` |
| Built from | The 1-minute gamma collection, plus today's scanner signals and flow alerts |
| Refresh | The board republishes on the 1-minute collection; the page polls every ~2 s and repaints only on change |
| Spot / Day % | Overlaid live on the ~30-second header tick |

### Reading the screen

| Column | Meaning | How to read it |
|---|---|---|
| **Symbol** | The symbol. A small **ETH** badge marks one whose options trade in Cboe extended hours. | |
| **Price** | Last price. | |
| **Day %** | Change since the session's open. | |
| **Trend** | Intraday direction arrow. | ▲▲ strongly up, ▲ up, ▬ flat, ▼ down, ▼▼ strongly down. |
| **Call flow** / **Put flow** | Whether call and put premium are *accelerating*. These are arrows, not prices. | ▲ heating up, ▼ cooling off, ▬ steady. Both arrows the same way is a stronger signal than either alone. |
| **P/C** | Put/call ratio. | Below ~0.7 is call-heavy (bullish tilt); above ~1.0 is put-heavy. Extremes are often contrarian. |
| **Net premium $M** | Net premium in millions — call dollars minus put dollars. | Large positive = money through calls. Size matters more than sign on small names. |
| **Vs flip** | Whether the price sits **above** or **below** the dealer gamma flip. | *above* = expect pinning; *below* = expect momentum; *na* = not computable. |
| **Open signals** | How many live scanner signals this symbol has. | |
| **Flow alerts** | How many flow alerts fired today, not counting the hedging-flow alerts (an unvalidated model). | |
| **Signal** | An overall Buy / Neutral / Sell from the flow composite. | |
| **Score** | How much is going on altogether (the service calls it *hotness*): a blend of the above, and the default sort. | Highest first. This is a measure of *activity*, not of *quality*. |

The three chips at the top count how many symbols are currently Buy, Neutral and Sell.

**Click a symbol** — it carries a dotted underline — to open its [Symbol](#symbol)
dossier. The public copy of this board (`/opportunity` on live.neuralstrike.co) opens
the public Symbol page, `/ticker?symbol=<ticker>`.

### Why it matters

Options activity clusters. On most days, three or four names carry the unusual flow and
the rest are noise. This board finds them in one glance, and the **Score** sort is
specifically tuned to surface where something is happening rather than where a signal
scored well.

**Where it is weak.** The Score rewards *activity*, and activity is not edge. A name can
be hot because of a single large hedge that means nothing directional. Use this board
to decide **where to look**, never as a trade signal on its own.

### When to use it

Mid-morning, once the open has settled, as your first pass. And any time the Market
Scanner returns nothing interesting — the board often shows activity the scanner's
credit-spread filters exclude.

### Caveats and gotchas

- Counts are gated on the session date, so on a non-trading day you are looking at the
  last session's numbers. The header states the session it is showing.
- **P/C here is volume-based**, while the Macro Board's Put/Call tile is
  cap-weighted across sectors. They are different measures and will disagree.
- `na` in the **Vs flip** column is normal for names with thin option chains.

### Related pages

[Dealer Positioning](#dealer-positioning) · [Flow Alerts](#flow-alerts) ·
[Strategy Finder](#strategy-finder) (the natural next step once a symbol stands out).

---

## Flow Alerts

*Menu: MARKETS → Flow Alerts · Route `/options/flow`*

### What it is

A readable log of every unusual options event the app detected today — kept somewhere
you can actually review it, because a toast you miss is gone. Some of these alerts
also chime, toast or push to your phone; the Outsized bet and hedging-flow ones never
chime or toast.

### Where the data comes from

| | |
|---|---|
| Service | `options_svc` (:8211), `cache:options:flow_alerts` |
| Detection | On the 1-minute gamma collection |
| Thresholds | `config/flow_alerts.toml` — edit and restart `options_svc` to tune |
| Retention | **Today only** for the alert list, which resets overnight. |
| Capacity | Up to 300 alerts per day |
| Bought / sold estimate | `cache:options:flow_sides`, from the same 1-minute collection plus a stream of each flagged contract |
| Previous session | `cache:options:flow_followup`, from the `flow_contract_days` table (20 sessions kept) |

### Reading the screen

**The six alert types** (named on screen by what happened, shown here first, with the
detector behind each):

| Type | What triggered it | What it may mean |
|---|---|---|
| **Premium shift** (crossover) | Call premium overtook put premium for a symbol, or the reverse. | Possibly a shift in where the day's option money is going: calls over is more premium in calls, puts over more in puts. But premium is today's volume at current option prices, so a move in the stock alone can cause it. Check it against price. |
| **Unusual volume** (unusual activity) | One contract traded far more than its open interest (e.g. 21×). | Someone opened a large new position — the volume cannot be existing holders closing, because there were not that many to close. |
| **Hedging flip** (gamma flip) | Spot crossed the dealer gamma flip level. | The market just switched between move-damping and move-amplifying behaviour. See [Dealer Positioning](#dealer-positioning). |
| **Outsized bet** (big delta) | A single contract carries an outsized share of the symbol's total directional exposure. | A concentrated bet or hedge large enough to matter to that symbol's hedging flow. |
| **Hedging surge** (hedging-flow model) | The stock dealers would have to trade to hedge the last 15 minutes of option trades ran several times its normal size. | Hedging pressure on the index, **as estimated by a model** — dealers buying is upward pressure, selling downward. Unvalidated. |
| **Hedging reversal** (hedging-flow model) | The day's running hedging total changed sign. | The day's modelled hedging pressure switched direction. Unvalidated. |

**The two hedging-flow types are a model and ship quiet.** They watch `SPX`, SPY, QQQ
and IWM in regular hours, and label each option trade bought or sold from where it
printed against the quote — Schwab publishes no tape, so that label is inferred, and
the rows say so with **≈**. They never chime or toast, whatever the
settings. Until a daily report shows they lead price, they also do not push to your
phone, are not spoken on the Desk, and do not count toward the Opportunity Board. They
are shown on the public screens while their public switch is on, as it ships. The
**User Guide** says how to turn the push and the public
display on; the Technical Reference has the formula.

**The headline.** What the day's alerts add up to: calls or puts leading, a change of
side and when, or about even. It counts the two types that name one contract, needs at
least 10 of them (10 on each side of a change), 60% for a lead, and a 40-point move in
the share on calls for a change of side. Filters do not alter it. The limits are
`config/net_premium.toml [alerts_headline]`.

**By symbol.** A grid of symbols by half hour. The number is how many alerts fired; the
colour is calls, puts or (grey) hedging, stronger with more alerts, and split when a
cell has more than one. A line along the top of a cell also means calls and along the
bottom puts. **Biggest alert** ranks Outsized bets first by exposure, then Unusual volume by
premium, then Premium shifts: the first two sizes are different measures and do not compare.

**By time.** The plain list, newest first, sortable by any heading: Time (CT) · Symbol ·
Alert type · What traded · Size · How unusual · Bought / sold (est.).

**The side column.** The chosen symbol's alerts, newest first, one open at a time. Click
a symbol, a number or a list row to choose; the **Dealer Positioning** link opens
[that page](#dealer-positioning) on the symbol.

**Bought / sold (estimate).** Filled for the two types that name one contract, and drawn
as one bar: white bought, grey sold, the empty rest unknown, with the shares written
under it or in its hover. The **whole session** bar is the contract's whole day: each
minute its new volume is labelled **bought** if the latest trade printed at the ask,
**sold** if at the bid, and **unknown** (*unlabelled*) if that cannot be told. The three
always add up to the day's volume. Volume that traded while the app was not watching —
before a restart, across a missed minute — is unlabelled, never guessed. **Since the
alert** is a tick-by-tick reading that starts when the contract is flagged; the two are
kept apart because they sample different stretches of the day at different resolutions.

**Yesterday's alerts, one day on.** The contracts flagged in the session before, their
open interest before and after, and a reading — *mostly opened* when open interest rose
by at least half of that day's volume, *mostly closed* when it fell by as much, *mixed*
in between. This is the only part of the page that speaks to **opening versus closing**,
and it can only arrive a day late, because open interest is published once a day. A
contract that expired on its alert day has no next-day figure and is only counted.

**Filters.** All / Calls / Puts and one button for each alert type, with today's count;
Hedging is one button for its three types. The types you switch off are remembered in
the app; on the public site every visit starts with all of them on.

**Replay session** plays the day in about 14 seconds, in the browser, on data already
there. New alerts wait for it to end.

### Why it matters

Unusual-activity detection is the closest thing retail has to seeing institutional
positioning. A contract trading at 20× its open interest is, arithmetically, mostly new
risk being put on. Combined with which side it was on and the symbol's gamma regime, it
gives you a directional hypothesis you can test on other pages.

**Where it is weak, and this matters.** The app does not *know* a **buy** from a
**sell**. Schwab publishes no time-and-sales tape for options, so a large call print may
be someone opening a bullish bet — or an institution selling covered calls, which is
mildly bearish. Treat every alert as *"something large happened here"*, then use price
action and gamma to decide direction. Do not read *call* or *put* as a direction.

The **Bought / sold** bar narrows that gap without closing it:

- It is an inference from where trades printed against the quote, the same inference
  the paragraph above warns about in other products. Once a minute, a whole minute's
  volume in a contract takes **one** label. The stream after the alert is finer, but
  Schwab's level-one stream still merges rapid trades.
- Spread legs and trades inside the quote are routinely mislabelled or unlabelled.
- **Bought is not bullish.** Buying to close and buying to open look the same here.
  Only the next day's open interest separates them, and most flagged contracts are
  same-day expiries that never get that reading (152 of 175 on 2 October 2026).
- A restart during the session turns everything before it into *unlabelled* for
  contracts that had not been flagged yet.

How strong a lean has to be before it means anything has **not been measured**. Until
it has, weigh the estimate by its unlabelled share: the larger that is, the less the
other two numbers are worth.

### When to use it

Scan it after the open and again mid-afternoon. Use it reactively: an alert on a symbol
you already follow is worth more than a strong alert on a name you have never traded.

### Caveats and gotchas

- **Unusual volume rows may show a blank time** if they were published before an
  `options_svc` restart added timestamps. Premium shift and Hedging flip rows always
  have one.
- `VIX` is deliberately excluded from Premium shift detection — its premium crossovers
  are noise.
- Alerts fire on 0-DTE contracts heavily. A 0-DTE alert decays in relevance within
  minutes; check the **Time** column before acting.

### Related pages

[Dealer Positioning](#dealer-positioning) · [Opportunity Board](#opportunity-board)
(its Flow column counts these) · [Settings](#settings) (chime and push toggles).

---

## Market News

*Menu: MARKETS → Market News — a tab strip: **Headlines** (`/news`) and **X Feed**
(`/news/x`)*

Two tabs for the two kinds of news the app follows. **Headlines** is the market's
own news — the feeds, SEC filings and the economic calendar — and **X Feed** is the
posts of the X accounts you choose to watch. The rail item lands on Headlines, so
every older link to `/news` still opens the same page.

## Headlines

*Menu: MARKETS → Market News → Headlines · Route `/news`*

### What it is

Two columns on one screen: the newest market **headlines** on the left (each ranked
High, Med or Low and tagged with the tickers it names), and on the right what is
**next on the calendar**, the **economic calendar**, and the **SEC filings** and
insider buys — Fed events, dividends and IPOs, and the latest and next values of the
reports that move the market. It answers *"is there news on
this, and what is scheduled?"* without leaving the app.

### Where the data comes from

| | |
|---|---|
| Service | `news_svc` (:8216): `cache:news:feed` (headlines), `cache:news:sec` (the SEC filings), `cache:news:calendar` (the hero and the agenda) |
| Sources | Public RSS feeds (MarketWatch, CNBC, Benzinga, AP, the press-release wires, the White House, USTR and the SEC, investingLive, The Fly, StockStory, Techmeme, the biotech trade press and others), Yahoo Finance per-ticker headlines, and **SEC EDGAR** — Form 4 insider purchases and share-offering filings. The list is `config/news.toml [[feeds]]`. The calendar reads the **Federal Reserve**'s calendar, the **BLS** and **BEA** release schedules, **FRED** (release dates and the values), **Nasdaq**'s IPO calendar, and a dividends store the **trade service** fills once a day. |
| Refresh | Headlines every **2 minutes** in regular hours, **5** in the extended sessions, **30** at other times, weekends and holidays. The calendar on its own cadence: Fed events hourly, the release schedules twice a day, IPOs every 4 hours, the values every 4 hours — and every **2 minutes** for up to an hour after a report is due |
| Retention | The newest 300 headlines and 100 SEC items are published; the store keeps 7 days |
| Settings | **Settings → Configuration → Market news** — poll intervals, extra tickers, the Trending window, how many headlines the Desk shows, each feed's **Enabled** / **Show on the public site** switch, the **Impact** rules, and the **Calendar** (sources, Fed events, IPOs, dividends, indicators). The feed list itself is read-only there; feeds are added in `config/news.toml` |

### Reading the screen

**Filters** sit in one card above the list: a search box (*Filter by ticker or
keyword* — any word of the headline, or part of a ticker, in any case), the **All ·
High · Med · Low** picker (a band shows only that band), **Watchlist only** (the
symbols the app collects gamma for plus the feed config's extras) and one
**Sources** chip per feed in the list, with its story count (several may be on; none
means every source). They run instantly on the headlines already loaded and do not
filter the SEC card. Under the card: **Most mentioned** tickers, and *N of M stories*.

**Each headline** is one line, with no header row: the publish time in **Central
time, 24-hour** (*9:41* today, *Fri 16:22* this week, a date before that) · the
impact word — **HIGH** in red, **MED** in amber, **LOW** in grey · the **headline**, a
link to the publisher's own page, with its summary on hover · up to two **tickers** (a
**+N** chip holds the rest, listed on hover) · the **source** in blue, the first feed
that carried it (every feed on hover). A High row carries a red left edge and a faint
red wash, a Med row an amber edge. On a phone the tickers and the source give way so
the headline keeps its room.

**Impact.** A fixed set of rules gives every item points, and the points cut into
three ranks — **High** at 6 or more, **Med** at 3 or more, **Low** below:

| Rule | Points (shipped) |
|---|---|
| A keyword tier matched in the headline (each tier counts once) | tier 1 (FOMC, CPI, payrolls, merger, bankruptcy, trading halt, guidance cut …) **+5** · tier 2 (downgrade, earnings, PPI, GDP, tariff, lawsuit, offering …) **+3** · tier 3 (outlook, analyst, rally, selloff …) **+1** |
| The best feed that carried it | Federal Reserve **+3**, Truth Social **+2**, WSJ **+1**, ZeroHedge **−1**, others 0 |
| Two or more feeds carried it | **+1** |
| Tagged with a ticker you follow | **+2** |
| An insider buy (Form 4), by total dollars | $250K **+1** · $1M **+3** · $10M **+6**, and **+1** more when an officer or director bought |
| An offering filing, by exact form | 424B5 **+3** · S-3 **+2** · S-1 **+1** · S-3ASR **+1** · on no followed ticker **−1** |

A High more than **24 hours** old (`stale_after_h`) is shown as **Med**. Hover the
word to read the rules that scored an item. Every number above is editable in
**Settings → Configuration → Market news → Impact** and the four *Impact* sections
after it. On the public site the rank is worked out again from the public row, so a
private feed or a ticker only you follow never adds to it there.

**Tickers.** A row is tagged only when the headline **names a ticker explicitly** — a
cashtag (`$NVDA`) or an exchange bracket (`(NASDAQ: NVDA)`), and then only for a ticker
the app follows (the gamma collection list plus `[tickers] extras`; the Watchlist-only
set) — or when it is a company's own **SEC EDGAR filing**, which carries the filer's
ticker whether or not the app follows it. Yahoo Finance is the other exception: its headlines are fetched one ticker at a
time, and each carries the ticker it was fetched for even when the headline does not
name it. A company *name* never tags: precision over recall. **Click a ticker** to open
its [Symbol](#symbol) dossier.

**Most mentioned.** The tickers named in headlines from the general feeds, counted over
the last **6 hours** (`[trending] window_h`), most-mentioned first. Yahoo Finance's
per-ticker items are left out: each carries the ticker it was fetched for, so counting
them would make every polled name trend on polling alone. Click one to filter to it;
click it again to clear.

**Next on the calendar.** The top of the right column: the next Fed event or data
release that has a time, with a countdown (*in 1d 19h*, *in 45m*, *now*), its title
and its date and time. Items with only a date are not counted down to.

**SEC filings.** Chips **All · Insider buys · Offerings · Registrations** show one
kind at a time (Form 4; a 424B prospectus; an S-1, S-3, S-3ASR, F-1 … registration).
Each row: a dot for its impact, the form badge (**FORM 4** green — spelled out, because
*F-4* is a different SEC form — 424B5 red, S-1 amber, S-3 grey), the symbol, who filed
(the insider, or the company and what it filed; the full title on hover), an insider
buy's dollar total in green, and the time. The note *EDGAR · newest first* says what
the list is: the newest items the service keeps, not a fixed time window. A name links
only to the filing on sec.gov.

**Economic calendar.** One agenda grouped by day, all times Central, **today first**:
no day before today is shown (a dividend in the 3-day look-back, a priced IPO and a
release from an earlier day are left out). It sits above the SEC filings. Each row is a
time, a badge, a title and a grey subtitle; the badge tells the three kinds apart:

| Badge | What it is |
|---|---|
| **FOMC** · **SPEECH** · **TESTIMONY** · **EVENT** | FOMC meetings, the Beige Book, Board speeches and testimony (speeches 14 days ahead, the rest 45), plus the `extra_releases` from the BLS / BEA schedules (JOLTS, the Employment Cost Index). A speech shows the speaker's name as the title and the role as the subtitle, when the Fed's title has the usual *Speech - <role> <name>* shape |
| **DIVIDEND** · **IPO** | Ex-dividend date, amount a share and pay date for every ticker you follow (30 days ahead, 3 back); IPOs of at least $100M — upcoming with their range, priced ones for 7 days with their price |
| **DATA** | One row per report — CPI, PPI, Jobs, PCE, GDP, Retail sales, Jobless claims — at its next release with the **Prior** value, or, for a day after a release, at the release with its **Actual** (a line per indicator when a report has two) |

An indicator is **released** once its new value has arrived after the scheduled
release (it stays that way for `actual_fresh_h`, 24 h), **awaiting** while the release
has passed and the value has not landed (*Awaiting the release*, Actual shown as —),
and otherwise **upcoming** — Prior the latest value. A report with no future date on
the agencies' schedules is listed at the end under *Date not yet published*; the app
never guesses one. A muted note at the top of the card means every source behind a
kind failed and it is showing the last good reading.

**High-impact rows** carry an amber left edge and wash and a **HIGH** tag. Shipped: the FOMC
statement, its press conference and the Fed Chair's own speeches and testimony
(`[calendar.events] high_impact` — a case-insensitive *contains* match on the title;
`- Chair` matches *Speech - Chair …* and *Testimony - Chairman …* but never a Vice
Chair), and every indicator but Jobless claims (`high = true` in its
`[calendar.indicators.<key>]` table). A dividend or an IPO is never highlighted.

**Refresh** asks the service to re-check the calendar (only the sources that are due)
and poll every feed now; the button spins until that poll finishes (usually a few
minutes) and new items land as it does.

### Why it matters

Price moves have causes, and a gamma wall or an unusual-volume alert reads differently
once you know an offering was filed, an insider bought that morning, or CPI is out at
07:30. Having the headline and the calendar beside the symbol saves the tab-switch.

### When to use it

Before placing a trade on a name, first thing in the morning for what is scheduled, and
when a symbol shows up on [Flow Alerts](#flow-alerts) or the
[Opportunity Board](#opportunity-board) for no visible reason.

### Caveats and gotchas

- **A missing tag is not missing news.** A story that never writes the ticker is not
  tagged, so a ticker filter will not find it (the search box still finds it by a
  word in the headline).
- **Impact is a rule count, not a judgement.** A keyword in a headline scores whether
  or not the story is about the market ("rate cut" in a mortgage ad counts).
- Headlines are third-party text and are shown as written — the app does not verify
  them.
- Feeds publish on their own schedules; a quiet list at the weekend is normal.
- **One story, several feeds.** The same headline from two different feeds within a
  day is one row naming the first feed (all of them on hover); one feed repeating a headline is merged only
  within `[dedupe] same_feed_merge_h` (6 hours), so a daily column keeps a row per
  day. SEC filings are never merged this way — their headlines are templated.
- **A calendar value is FRED's**, derived the way the tile says (month-on-month %,
  change in thousands, level). It may differ in the last digit from the agency's own
  release text.
- **Times are 24-hour** on the list, the SEC card and the agenda (*16:22*), and
  in full dates too (*Mon Sep 28 · 07:15 CT*): the app has one 24-hour clock.

### On the public site

`live.neuralstrike.co/news` is this page less every control that is yours: no
Refresh, no Watchlist only, and a ticker is a filter chip rather than a link (the
public site has no Symbol page). It lists only feeds whose **public** switch is on,
decided again at every poll, so switching a feed off removes its stories from the
public page within one poll. Its impact ranks are worked out from the public rows, and
its dividends cover the gamma collection list only — a ticker in `[tickers] extras`
never appears there. `?symbol=NVDA` opens it filtered to one ticker. It writes
nothing, so a visitor cannot make the service fetch.

### Related pages

[Symbol](#symbol) · [Flow Alerts](#flow-alerts) · [Desk](#desk) · [X Feed](#x-feed).

---

## X Feed

*Menu: MARKETS → Market News → X Feed · Route `/news/x`*

### What it is

The posts of the X accounts you watch, newest first, in one list you can filter and
read back through. It answers *"what have the accounts I follow said, and did any of
them name a ticker?"* without leaving the app or signing in to X.

### Where the data comes from

The `xfeed_svc` service checks every watched account through the FxEmbed API (not X
itself) once per interval — 60 seconds by default, set in **Settings → Configuration**
— and keeps each post in its own store for 45 days (**Settings → Configuration →
X feed → Retention**; 0 keeps every post). The page shows the newest few hundred live
and asks the service for anything filtered or older, back to that limit.

### Reading the screen

- **Each post is one line**: the time (Central), **POST**, **RT** (a repost) or
  **REPLY** (the account replying in its own thread), the first line of text, marks
  for photos, video or a quoted post, up to two tickers and the account. **NEW** with
  a green edge marks a post that arrived in the last minute.
- **Click a line** to open the post: full text with links, photos, video, the quoted
  post, counts, when it was posted and **Open on X ↗**. A **$TICKER** in the text
  filters the feed or opens its Symbol page.
- **An amber line** says some posts from one account may be missing for a stretch
  after a pause (the catch-up reads back 25 pages at most).
- **Filters**: group tabs, a search box (`$NVDA` searches tickers), All / Posts /
  Reposts / Replies, one chip per account; **Most mentioned** tickers and how many
  posts are shown; **Load older posts** at the bottom.
- **Accounts**, on the right (below on a phone): add by handle with an optional group,
  change an account's group, stop watching it, and see when each was last checked or
  why it failed.

**On the public site.** `live.neuralstrike.co/x-feed` shows the same list to anyone,
read-only: no filters, no **Load older posts**, and no account controls. It shows only
the account groups named in **Settings → Configuration → X feed → Public site** (all of
them as shipped), and never an account's error.

**To Discord.** The feed can also post each new post to a Discord channel, once, as a
link Discord turns into the full post (text, photos, video, the quoted post). It ships
off. Turn it on in **Settings → Configuration → X feed → Discord** after the channel's
webhook is set on the server (`routes.x_feed.discord` in `shared/notifications.json`);
it never uses another channel's webhook. It sends the same posts the app gets on each
check: every account, posts, replies and reposts as shipped (narrow it with **Groups
sent** and **Kinds of post**). Not an account's earlier posts when you add it, and not a
post more than an hour old, so a catch-up after a long pause stays in the app.

### Why it matters

Market-moving lines often appear on a few X accounts first. Watching them inside the
app keeps them beside the Symbol pages and behind the app's own sign-in.

### When to use it

When you want the quick, unfiltered word from specific accounts — a headline
account, an analyst — rather than the ranked news on Headlines.

### Caveats and gotchas

- **Forward only.** A newly added account starts from its next post; nothing older is
  pulled in. After a pause the feed catches up at the posts' real times and never
  marks them NEW. Reposts made during a pause are not filled in.
- **"X feed service not answering"** in red means the service has not reported for
  three intervals; the list shows what it last had.
- **On Discord** a post's picture comes from the FxEmbed service (`fixupx.com`), so if
  it is down Discord shows a bare link. Posts arrive when the app gets them, a minute or
  three after they are posted on X, at most one every two seconds.
- A post is the author's words, not a verified fact, and nothing here is a
  recommendation.

### Related pages

[Headlines](#headlines) · [Symbol](#symbol) · [Settings](#settings).

---

## Sentiment

*Menu: MARKETS → Trend & Sentiment → Sentiment · Route `/sentiment`*

### What it is

The app's mood reading, presented as the **Market Regime Console** — a single screen
that answers two separate questions: *how does the market feel* (sentiment) and *how is
it behaving* (regime).

**The most important thing to understand: a high sentiment score means calm,
supportive conditions — not fear.** It runs 0–10. A reading of 8 means volatility is
quiet, options traders lean toward calls, most stocks are advancing and cyclical
sectors are leading. A low reading means stress: volatility bid, heavy put buying, a
weak tape, money rotating into defensives. Every input scores stress low. (Earlier
versions of this guide called the scale contrarian, with high meaning fearful. That
was backwards.)

Alongside it sits **Market Trend**, which is directional and runs 0–100 on the ordinary
convention: 50 is neutral, 100 is strongly bullish.

### Where the data comes from

| | |
|---|---|
| Service | `sentiment_svc` (:8210) |
| Cache keys | `cache:sentiment:composite`, `:regime`, `:regime_history`, `:intraday_history`, `:sectors` |
| Composite refresh | **Every 2 minutes** during market hours. From the close until 03:00 Central on the next trading day the closing reading is kept; before the open it is read every 15 minutes |
| Trend refresh | **Every 15 minutes** during market hours; kept at the close outside them |
| Regime refresh | **Every 5 minutes** during market hours; holds the last read outside them, and the Regime tile says when it was read |
| Intraday graphs | Recorded every 2 minutes, rolling last 5 trading days |

**Outside regular hours.** The Market Trend card and the Regime tile describe the
last session and say so in their corner (**AT WED CLOSE**, **AS OF WED 14:56 CT**).
The sentiment score leaves out what has no live reading yet: breadth (Schwab's
advancing / declining counters read 4 and 0 before the open, and the new highs and
lows are the last session's until the Macro Board's first count), put/call (no option
volume), and VIX1D / VIX9D once their last price is more than 30 minutes older than
VIX's (they stop at 15:15 CT while VIX trades on). Both limits are in
`config/sentiment.toml`. Before 2026-10-29 those inputs were scored, and they
could lift a falling premarket into the Bullish band.

### Reading the screen

**The dials.** Since 2026-12-10 the console draws the Desk's own gauges (see the
Desk's **Top strip**): a half dial of five coloured segments with a needle. On
Market Sentiment and Market Trend the needle is the **Day** reading and the
**W** and **M** pointers on the rim are the **Week** and **Month**; the three
numbers are printed under the dial too (*Day 35 · Week 42 · Month 47*). Hover a
dial for its reading in words — the same sentence the Desk carries.

| | Sentiment dial | Trend dial (0–100) |
|---|---|---|
| **Day** | The live composite right now | Today's directional read |
| **Week** | The last **5 sessions'** average | The 7-day trend |
| **Month** | The **full history's** average | The 30-day-ago trend |

Week and Month exist so you can see today against its own recent normal. A reading of
75 means something different when the month sits at 53 than when it sits at 72.

> **A dash means "no usable reading"** — not zero — and a dial with no reading
> at all draws **no needle**, never one parked at an end. This is deliberate: a
> missing input used to render as a confident number, which is the single most
> dangerous thing a dashboard can do.

**Model confidence** (at the foot of the Sentiment card) tells you how much of the model's input
set actually reported. Low confidence with a strong-looking score is a reason to
discount it.

**Day read labels.** The Sentiment dial shows the Bias word with its score
(e.g. *LEANS BEARISH 3.47*) and the Trend dial shows a five-state label from the direction-and-aggression vocabulary. The labels
are flight words: each one names the direction *and* whether there is force behind
it (engine on or off), which are the two things the classifier measures. **Hover
the word** and it shows its picture:

| Label | State | The picture (the hover text) | Suggested tilt |
|---|---|---|---|
| **Climbing** | Bullish | Engine on, gaining height: buyers are pushing and price is rising. | Long / put credit spreads |
| **Stalling** | Lack of Bullishness | Nose still up but losing lift: price is high and the buying has run out. A stall comes before a drop. | Trim longs, favour call credit spreads |
| **Circling** | Neutral | Holding pattern, waiting for clearance: buyers and sellers are balanced. | Neutral structures, or stand aside |
| **Gliding** | Lack of Bearishness | Coming down with the engine off: lower, but nobody is pushing it. A glide ends on a runway — a floor is forming. | Put credit spreads |
| **Diving** | Bearish | Nose down under power: urgent selling. | Call credit spreads / defensive |

The panel also prints a plain-English gloss — for example *"Lack of Bullishness —
Buyers exhausted at highs — favor CCS, trim longs."*

**Bias and Momentum.** **Bias** is where the score sits: the word on the
Sentiment dial's pill, with the **Position size** that goes with it at the foot
of that card. It has no dial of its own, because a Bias dial would always point
where the Sentiment needle points (it was dropped on 2026-12-10, as the Desk had
dropped it). **Momentum** is the dial on the **Signals** card: which way the
score has moved against its close three sessions ago — Rising Fast, Rising,
Flat, Falling or Falling Fast — with the change printed under it
(*3-SESSION CHANGE +1.23*). Under it sit **YESTERDAY** (previous close) and
**CHANGE**. Bias and Momentum can disagree: a low score that is climbing reads
Leans Bearish and Rising. A move smaller than 0.5 points reads Flat and 1.5 or
more reads Fast (Settings → Configuration → Sentiment inputs → Momentum).
**Hover the Bias pill or the Momentum dial** and the word explains itself. Both words are bands of the one sentiment composite, where high means calm,
supportive conditions: a *Bullish* signal describes a supportive backdrop — not fear,
and not a promise that price will rise.

| Composite | Bias | Position size |
|---|---|---|
| 9 or higher | Bullish | 1.25x |
| 7 to 9 | Leans Bullish | 1.10x |
| 5 to 7 | Neutral | 1.00x |
| 3 to 5 | Leans Bearish | 0.85x |
| below 3 | Bearish | 0.70x |

On the Signals card, below YESTERDAY and CHANGE, sit
rate-of-change readings (3-day, 5-day, 20-day z-score) and a **divergence** line that
names which two components disagree — a divergence is a low-conviction warning, not a
signal.

**The regime block.** This is the second half of the screen and it answers a different
question: not *which way*, but *what kind of market is this*.

| Regime | What it looks like | How to trade it |
|---|---|---|
| **Balanced** | Quiet, price pinned near its own mean. Low ADX, flat moving averages. | Neutral premium selling. Iron condors. |
| **Trending** | Directional persistence. | Follow the direction; avoid fading. |
| **Breakout** | Range expansion, new ground. | Momentum; credit spreads against the move are dangerous. |
| **Whipsaw** | Plenty of movement, no progress. Failed breaks, two-sided wicks. | The hardest regime. Reduce size or stand aside. |
| **Stressed** | Fear — elevated VIX, inverted term structure, gaps that do not fill. | Premium is rich but risk is real. Defined risk only. |

**Trending and Breakout also carry a direction word** — *Rallying* or *Firming* up,
*Retreating* or *Softening* down, and *Breakdown* for a downside break. That word
appears **only when the tape's own slope and the Market Trend gauge agree**. When they
disagree, the plain regime name shows instead, so this panel can never contradict the
gauge above it. Balanced, Whipsaw and Stressed have no direction by nature.

The four direction words also carry an arrow — **▲** for Rallying and Firming, **▼**
for Retreating and Softening — in the regime tile's hover (on this page and the
Desk) and on the Symbol page. A plain **Trending** says **mixed** beside it instead: the tape is trending,
but the two direction reads don't agree on which way. It never gets an arrow, because
an arrow would have to pick one of the two reads that disagree.

**The Regime tile** is the Desk's: five panels — Balanced, Whipsaw, Trending,
Breakout, Stressed — with the committed regime lit and the other four dim. A lit
Trending panel is green with a rising line when the trend is up, red with a
falling line when it is down, and grey when no direction is named. The light
sweeps across all five once when the page opens and when the regime changes,
and not on the page's two-minute refresh. With no regime committed all five
stay dim.

**Hover the tile** and a sentence explains what it means and what
tends to work in it — every word the console can print, including the direction
adornments and *Unclear*:

| Word | The picture (the hover text) |
|---|---|
| **Balanced** | Quiet, two-sided tape: price is sitting at its own average, trend strength is low, and dealers are dampening moves. Neutral premium selling — iron condors — fits best. |
| **Trending** | Price is moving with persistence, but the two direction reads disagree on which way, so no direction is named. Follow the move once it shows; avoid fading it. |
| **Rallying** | A steep, persistent move higher, confirmed by both the price slope and the Market Trend score. Follow it; don't sell calls into it. |
| **Firming** | A steady, gentle climb, confirmed by both the price slope and the Market Trend score. Follow the direction; avoid fading it. |
| **Retreating** | A steep, persistent move lower, confirmed by both the price slope and the Market Trend score. Follow it; don't sell puts into it. |
| **Softening** | A steady, gentle decline, confirmed by both the price slope and the Market Trend score. Follow the direction; avoid fading it. |
| **Breakout** | The range is expanding into new ground. Momentum trades fit; credit spreads against the move are dangerous. |
| **Breakdown** | The range is expanding to the downside. Momentum favors the downside; put credit spreads here are dangerous. |
| **Whipsaw** | Plenty of movement, no progress: failed breaks and two-sided wicks. The hardest regime — reduce size or stand aside. |
| **Stressed** | Fear is driving the tape: elevated VIX, an inverted volatility curve, gaps that don't fill. Premium is rich but the risk is real — defined risk only. |
| **Unclear** | No regime has enough evidence to name. Wait for one to form. |

This is the same table the Desk's regime tile hovers from, so the two screens
never explain one word two different ways.

**Regime share, lead and diagnostic tags** — **click the panels** (or the bar
under them) to open it; it is closed by default and stays as you left it across
refreshes. It ranks all five by **share** — how much of today's tape each
one holds — with a bar against the leader, a change-since-open column, and a footer
naming:

- **LEAD** — the leader's margin over the runner-up. **This is the number that tells
  you whether the headline was nearly a coin toss.** A 10-point lead is a real read; a
  0.2-point lead is a tie dressed up as a conclusion.
- **TIGHTEST TODAY** — the smallest that margin got during the session.
- **BIGGEST MOVE** and **EMERGING** — which regime is rotating out, and which is rising
  from zero.

**Diagnostic tags** list the specific evidence — *EMA FLAT*, *BALANCED PROFILE*,
*ADX 36 RISING*, *BAND-HUG*, *FAILED OR BREAKS*, *EMA WHIPSAWS* — so you can see what
the classification is actually resting on.

**Components** and **Trend Detail** (press and hold) open popups showing every input
and, for Trend, a *Why* section listing direction, effort, skew, flow, session,
rejection, profile, order-flow and aggression evidence.

**Daily Sentiment & Trend** (expanded by default) shows two colour-coded intraday
graphs over the last five trading days, with overnight gaps collapsed.

### Why it matters

This page decides *what kind of trade is appropriate today*, which is upstream of every
candidate the scanner produces. An iron condor is a good trade in Balanced and a bad one
in Breakout, and the scanner's 0–100 score does not know the difference.

The **LEAD** number deserves particular attention. Regime classifiers of this kind
produce a confident-sounding label every time they run, whether or not the underlying
evidence separates the candidates. Publishing the margin is the app admitting when it
does not really know — and a 0.2-point lead should change how much you weight
everything else on the page.

**Where it is weak.** The composite blends inputs that can each be individually stale,
and its confidence figure is the honest guard against that. A price input that fails to
arrive is scored as neutral and its weight is taken out of the confidence, so a data
gap lowers the confidence instead of printing an extreme. Watch the confidence number,
and cross-check against [Macro Board](#macro-board) when a reading looks surprising.

### When to use it

Premarket, to set expectations. Again after any large intraday move, because the regime
can genuinely change within a session — the share table shows that happening.

### Caveats and gotchas

- The regime **holds its last reading outside market hours**. An evening visit shows
  the close, not a live read.
- The regime's internal names differ from the displayed ones (the code still calls
  Balanced *mean_reversion* and Stressed *crisis*). You will see the old names only in
  logs or exported data.
- Sentiment and Trend can point opposite ways. That is informative, not a fault — high
  fear during a rally is exactly the divergence the panel is designed to surface.

### Related pages

[Macro Board](#macro-board) · [Sector Rotation](#sector-rotation).

---

## Bull / Bear Map

*Menu: MARKETS → Trend & Sentiment → Bull / Bear Map · Route `/sentiment/bullbear`*

### What it is

A three-level tree — sector, GICS sub-industry, stock — answering one question directly:
where is the market bullish, and where is it bearish. It exists because "bullish" is
**two facts, not one**, and every other rotation screen in this app collapses them.

### Where the data comes from

| | |
|---|---|
| Service | `sentiment_svc` (:8210), `cache:sentiment:bullbear` |
| Scores | The nightly momentum cascade, 16:20 CT — 11 sectors (their SPDR ETFs), the 163 GICS sub-industries and several hundred stocks. A sub-industry has no ETF, so it is scored as an equal-weight basket of the stocks listed for it; one with fewer than two usable stocks is left out (**Settings → Configuration**, `config/momentum.toml`) |
| Day moves | One batched `/quotes` call covering every symbol at once, republished about every 30 seconds while the tape is open — **any** open session, extended hours and curb included — and throttled to once every 5 minutes once it is genuinely closed |
| Refresh | Re-pulls quotes and republishes; the scores are untouched until the next cascade |

### Reading the screen

**Trend** is `momentum.trend_strength`: the annualised exponential-regression slope of
log(close), scaled by R². It is **signed and absolute** — positive means price is
genuinely rising, with no benchmark involved. **vs SPY** is `momentum.relative_strength`:
excess return against the index, **signed and relative**. The page shows both, side by
side, and produces no combined score at any point.

| Quadrant | Reading |
|---|---|
| **Rising · Leading** | Unambiguous strength. The real bullish bucket. |
| **Rising · Lagging** | Going up, but the index is going up faster. |
| **Falling · Leading** | The trap. Down, but down less than the index — the row a relative-strength-only screen calls a buy. |
| **Falling · Lagging** | Unambiguous weakness. |
| **No reading** | The cascade could not score it. An absence, not a neutral. |

Ties go to the cautious side: a dead-flat trend is not "rising", and a zero excess is
not "leading".

**Breadth** is participation — the share of a group's constituents confirming its move.
It is a third and independent dimension, drawn beside the quadrant rather than folded
into it, and it separates two rows that look identical on trend alone. Sector and
sub-industry rows carry it; **stock rows do not**, because a stock has no constituents, and
a dash there is the absence of a reading rather than 0%.

**The headline counts, it does not judge.** "5 of 11 sectors rising and leading" is an
arithmetic fact about the rows on screen. There is **deliberately no risk-on / risk-off
verdict on this page**: [Sector & Industry](#sector-industry) and
[Sector Rotation](#sector-rotation) already print such verdicts from quantities that are
not commensurable, and can therefore contradict each other. A reader may disagree with
what a count implies; they cannot disagree with the count.

**The two clocks are not decoration.** *Scores as of* dates the cascade, *Quotes* dates
the day-move column. When the quote call fails the page says so and still renders the
tree — the cost is one column, not the page.

**Expansion is lazy.** The default screen is eleven sector rows; sub-industries build
when you open a sector and stocks when you open a sub-industry, so several hundred rows
are never all on screen at once. More than one branch can be open at a time. A
sub-industry row shows its eight-digit GICS code where a ticker would be, and its
**Today** move is the average of its members' moves. Stocks whose sub-industry was not
scored are listed under **Not in a scored sub-industry**.

### Why it matters

The market-wide picture differs by level, and a single blended score averages that away.
Measured on 2026-08-19, on the universe of that time: 5 of 11 sectors were constructive
while 105 of 296 stocks were in outright decline — and 19 stocks plus one industry sat in the falling-but-leading bucket
that a relative-only screen would have painted bullish.

**Where it is weak.** The scores are nightly and cannot be otherwise — trend and relative
strength need months of history, so there is no such thing as an intraday reading of them.
The live layer answers only the narrower question of whether today is confirming last
night's map. Breadth is unweighted, so a sector's bar counts a micro-cap the same as a
mega-cap.

### When to use it

Before picking where to put a position: a defined-risk credit spread in a Rising · Leading
sector with broad participation is a materially different bet from the same structure in a
Falling · Leading one. Also whenever [Momentum](#momentum) or [RRG](#rrg) ranks something
highly and you want to know whether it is actually going up.

### Related pages

[Momentum](#momentum) · [RRG](#rrg) · [Sector Rotation](#sector-rotation) ·
[Sector & Industry](#sector-industry).

---

## Sector & Industry

*Menu: MARKETS → Trend & Sentiment → Sector & Industry · Route `/sentiment/sectors`*

### What it is

A performance **heat grid** for the eleven S&P 500 sectors, each expandable into the
industries inside it. It is the "where is it working" screen, and since the 2026-08-17
rebuild it answers that by colour before you read any number.

### Where the data comes from

| | |
|---|---|
| Service | `sentiment_svc` (:8210), `cache:sentiment:sectors` |
| Refresh | Once an hour during market hours, at **:38** past the hour (08:38 is the first); **Refresh** forces it |
| Universe | The eleven Select Sector SPDR ETFs, plus ~70 industry ETFs |

### Reading the screen

**The header line** names the regime and shows the **cyclical versus defensive**
spread behind it, then — set apart on the right — the percentage of sectors green, the
cap-weighted move (what the index actually did), and a 0–10 score.

That cyclical/defensive spread is the useful part. Cyclical sectors — Technology,
Discretionary, Financials, Industrials, Energy, Materials — do well when growth is
expected. Defensive sectors — Staples, Utilities, Health Care, Real Estate — do well
when it is not. Which group leads tells you what the market believes about growth,
independently of whether the index went up.

The three stats to its right are there **because the grid is unweighted**. Eight green
micro-sectors against three red mega-caps paints an overwhelmingly green grid on a day
the index fell, and the cap-weighted number is the only thing on the page that says so.

| Column | Meaning |
|---|---|
| **Sector** / **ETF** | Name and its tradeable proxy, with a **rank line** beneath giving its position in the pack on whichever column you are sorted by. |
| **Composition** | What is actually in it. |
| **P/C** | Put/call volume for that sector's options. Amber above 1.5 means put-heavy. It is a ratio, not a return, so it deliberately gets no colour tile. |
| **Day / Week / Month** | Return over each window, as a filled tile. |

**Reading the tiles.** This is the part that changed, and it is the point of the screen.
Each figure sits inside a filled block, and the three blocks are flush against each
other, so the eleven rows form one continuous colour band you can read top to bottom
without reading a number.

- **Colour carries magnitude, not just direction.** A deep green is a big move; a faint
  one is a small move in the same direction.
- **Each column is normalised against itself** — Day against the day's own spread, Week
  against the week's, Month against the month's — because the three live on different
  natural scales. Sharing one scale would leave Day permanently pale or Month
  permanently saturated.
- **The scale spans sectors and industries together**, and does so whether or not the
  industries are expanded. Opening a sector therefore never repaints the rows above it.
- **A flat band keeps small moves dark**: under ±0.50% (Day), ±1.00% (Week) or ±1.50%
  (Month) a tile drops to neutral. The bands widen with the horizon because a month is
  *expected* to have travelled further than a day — a single band would paint an
  unremarkable month as a move.
- **Outliers saturate rather than setting the scale.** Industry ETFs occasionally print
  something like a +27% month; normalising on that would flatten every sector to the same
  near-black green. The scale sits at the column's 90th percentile instead, and the
  handful above it simply max out.

**Click Day, Week or Month** to sort by it; click again to reverse. Default is Day
descending. **Click any row** (or **Expand all**) to see the industries within that
sector, which render as the same tiles on a shorter row.

**Rotation quadrants are not on this screen.** They were, as an "RRG" column, but a
one-word quadrant sitting beside a colour band invited reading it as a fourth timeframe.
[RRG](#rrg) and [Sector Rotation](#sector-rotation) show that read properly.

### Why it matters

Index-level readings hide dispersion. A flat S&P can be a violent rotation from
Technology into Staples, and that rotation is often more tradeable than the index move.
The **Month %** column is where you see structural shifts that the day's tape hides.

Practically: if you are selling put spreads, doing it in a sector that is leading on all
three windows is a materially better bet than doing it in the index.

**Where it is weak.** Sector ETF returns are cap-weighted, so a single mega-cap can
carry a sector's number. Cross-check with the equal-weight comparisons on
[Macro Board](#macro-board).

### When to use it

Once a day, and whenever [Sector Rotation](#sector-rotation) flags a change — this page
is where you find the specific names behind it.

### Related pages

[Sector Rotation](#sector-rotation) · [RRG](#rrg) · [Momentum](#momentum).

---

## Sector Rotation

*Menu: MARKETS → Trend & Sentiment → Sector Rotation · Route `/sentiment/rotation`*

### What it is

A single verdict — **Risk-ON** or **Risk-OFF** — plus the evidence for it, based on
where money is rotating between sectors.

### Where the data comes from

| | |
|---|---|
| Service | `sentiment_svc` (:8210), `cache:sentiment:rotation` |
| Refresh | **Manual only.** Click Refresh. It is cached otherwise. |
| Benchmark | Everything is measured *relative to SPY*. |

### Reading the screen

**The verdict strip** states the regime, the arithmetic behind it, and how strong the
signal is — three panels, left to right.

The middle panel is the argument in one picture. The average rotation momentum of
cyclical sectors sits on the left, defensives on the right, and the **diverging gauge**
below plots the spread between them on a −3 to +3 scale. The bar runs from the centre
out to the reading, so **left of centre is risk-off and right is risk-on**, and distance
from centre is conviction. Both **±1.50 triggers** are ticked on the track.

Showing the triggers is what makes this honest — a spread of −1.51 against a ±1.50
threshold is a verdict that only just qualified — and the right-hand panel says so in
words: *just past the trigger* means a fresh signal that could reverse next session,
*well past* means an entrenched rotation.

**The flow band** answers the question the old table could not: *how much of the index
is actually moving?* Every rotating sector is a block whose **width is its S&P 500
weight**, split into the side rotating out (red) and the side rotating in (green), with
each side's total and sector count beneath. "Money rotating out of Technology" means
much more when Technology is 32.5% of the index than when a 2% sector moves — and here
that is the size of the block rather than a number you have to look up. Very thin
slices drop their labels; they are all named in the panels below.

**The four quadrant panels** carry every sector, with the share of the index sitting in
each quadrant:

- **Leading** — strong and still strengthening. Where the rotation is going.
- **Improving** — still weak against SPY, but momentum has turned up. Early.
- **Weakening** — still strong, but momentum has rolled over. Money is leaving.
- **Lagging** — weak and getting weaker. Where the rotation is coming from.

Each sector card shows **RS-Mom** — relative *momentum*, the rate of change of its
strength against SPY, where above 100 means its outperformance is still improving — and
a bar for its index weight. **All bars share one scale** (the heaviest sector on the
page), so a long bar always means a heavy sector, whichever panel it is in.

The other axis, **RS-Ratio** — relative *strength* against SPY, where above 100 means
outperforming — is named on the rails around the panels and plotted properly on the
[RRG](#rrg) tab.

> The footnote is important: *pairing is ordinal*. The app is ranking relative buying
> and selling pressure. It is **not** measuring literal cash flow between sectors — no
> retail data source can.

### Why it matters

Rotation usually leads price. Defensives taking leadership while the index still makes
highs is one of the more reliable warnings available to a retail trader, and it shows up
here before it shows up in the index.

For an options seller specifically: Risk-OFF with the index flat is the setup where call
credit spreads work and put credit spreads quietly bleed.

**Where it is weak.** The verdict is a two-group average, so a single extreme sector can
tip it. Always read the spread against the triggers on the gauge, and look at the
quadrant panels rather than trusting the headline word alone.

### When to use it

Once a day. It changes slowly by design — refreshing it every ten minutes tells you
nothing new, which is why it is manual-refresh only.

### Related pages

[RRG](#rrg) (the same data as a map with trails) ·
[Sector & Industry](#sector-industry) · [Momentum](#momentum).

---

## RRG

*Menu: MARKETS → Trend & Sentiment → RRG · Route `/sentiment/rrg`*

### What it is

A **Relative Rotation Graph** — the same rotation data as the previous page, drawn as a
map where each sector leaves a trail showing where it has come from.

The technique was created by Julius de Kempenaer and is standard on institutional
terminals. Background:
[relativerotationgraphs.com](https://relativerotationgraphs.com/) and
[StockCharts' RRG documentation](https://help.stockcharts.com/charts-and-tools/other-charting-tools/rrg-charts).

### Where the data comes from

Same service and cache as [Sector Rotation](#sector-rotation). **Manual refresh only.**

### Reading the screen

Two axes, both centred on 100 (which means "exactly matching SPY"):

- **Horizontal: RS-Ratio** — relative strength. Right of centre = outperforming.
- **Vertical: RS-Momentum** — the rate of change of that strength. Above centre = the
  outperformance is accelerating.

That gives four quadrants, and sectors tend to rotate **clockwise** through them:

| Quadrant | Position | Meaning | Typical next move |
|---|---|---|---|
| **Improving** | top-left | Weak, but turning up | → Leading |
| **Leading** | top-right | Strong and accelerating | → Weakening |
| **Weakening** | bottom-right | Still strong, losing steam | → Lagging |
| **Lagging** | bottom-left | Weak and still falling | → Improving |

The four quadrants are **tinted**, so a sector's state is readable from where it sits
rather than from a colour key.

**Each sector draws a trail** of its **last five readings**, drawn as a smooth curve that
thins and fades toward the oldest — so the trail points the direction of travel, and the
bright dot at its end is now. The curve passes through every actual reading; the
smoothing only decides the path between them.

Markers are labelled with the **sector name**, not the ETF ticker.

**Dot size is the sector's weight in the S&P 500, encoded by area.** This is the piece
that changes how the chart is used. A heavyweight sliding out of Leading is a market
event; a 2% sector doing the same is a curiosity. The old version drew both the same
size, so the chart could not distinguish them and you had to carry the weights in your
head.

The clockwise rotation is the whole point of the chart. A dot in Leading that is curving
toward the right-hand edge and starting to drop is an early warning that leadership is
about to change — visible here well before it shows in a returns table.

### Why it matters

Trail *shape* carries information a table cannot. A long straight trail into Leading is
a durable trend; a short jittery cluster around the centre is noise regardless of which
quadrant it currently sits in. Distance from the centre is conviction — a sector at 104
is meaningfully strong; one at 100.2 is essentially flat against SPY. And with dot size
carrying index weight, the single most useful read on the page is a **large** dot a long
way from the centre.

Note that the axes **rescale to fit the data**, so the plot always fills its space. Read
the tick numbers, not the distance in pixels, when comparing one session to another.

**Where it is weak.** RRG is a *relative* measure. In a market where everything falls,
some sector still plots in Leading. It tells you what to prefer, never whether to be in
the market at all.

### When to use it

Weekly, more than daily. The trails are built to show multi-week rotation.

### Related pages

[Sector Rotation](#sector-rotation) · [Momentum](#momentum) (a similar four-quadrant
picture, but different axes — see that page for the distinction).

---

## Momentum

*Menu: MARKETS → Trend & Sentiment → Momentum · Route `/sentiment/momentum`*

### What it is

A three-level momentum screen — sectors, the 163 GICS sub-industries, and several
hundred stocks — that also tells you whether momentum is currently *worth trading at
all*. A sub-industry has no ETF, so it is scored as an equal-weight basket of the stocks
listed for it.

### Where the data comes from

| | |
|---|---|
| Service | `sentiment_svc` (:8210), `cache:sentiment:momentum` |
| Refresh | **Once nightly at 16:20 CT.** Not live, and deliberately so. |
| Why | It is built on daily bars, which change once a day. Recomputing several hundred regressions every two minutes would be pure waste. |

### Reading the screen

The page is laid out as **five numbered steps**. Work down them in order — each one
qualifies the next.

**1 · Is momentum worth trading today?** All three states render side by side with the
live one enlarged. Showing the other two is the point: the premise of this page is that
momentum only pays in some conditions, and that is a comparison rather than a label.

| Banner | Meaning | What to do |
|---|---|---|
| **Favorable** | Trending conditions — momentum's home turf. | Momentum names are worth pursuing. |
| **Neutral** | Chop. The score leans on a shorter lookback. | Take the leaderboard with a pinch of salt. |
| **Suppressed** | **Momentum-crash risk** — a volatile rebound off a low, the condition where yesterday's biggest losers rip hardest and momentum strategies suffer their worst drawdowns. | The leaderboard dims. That is the app telling you not to chase. |

> The *suppressed* state is not an invention of this app. Momentum's tendency to crash
> during volatile rebounds is a well-documented effect — see Daniel & Moskowitz,
> *Momentum Crashes*, Journal of Financial Economics (2016).

Beneath the cards, the **dispersion percentile** on a 0–100 bar. Low dispersion means
everything is moving together, so a relative-strength screen has little to separate — the
score still computes, it just matters less.

**2 · Three levels, and where they agree.** One track per level showing how many of its
names are in their own top quartile. Track width scales with the *square root* of
universe size, so all three stay legible instead of the stock bar dwarfing the
11-sector one. Beside it, the count of **stocks whose sub-industry and sector both confirm** —
the highest-conviction rows on the page — **and the names themselves, listed by rank**.
Click one to decompose it in section 4; since these are stocks, that switches the level
selector to Stocks. Hovering a ticker shows its sector and sub-industry.

**3 · Where the names sit.** The four quadrants as counts and shares, with the strongest
few named in each and **+N more** opening that quadrant's full membership — this is the
answer to "which names are Leading right now?". Every name is clickable. Same four quadrant names as [RRG](#rrg) — Leading, Improving,
Weakening, Lagging — but **the axes are different**: RRG measures strength purely against
the S&P, whereas this score blends five components of which relative strength is only
one. The two screens can legitimately disagree about the same sector.

**4 · What a score is made of.** Whichever name you selected — from a quadrant chip or a
leaderboard row — decomposed. Bars run either side of a centre line which is the universe
average, so the *sign* is the reading. They clamp at ±3, which is where the service caps
the z-scores. With nothing selected the card shows the current top-ranked name, so the
anatomy and the leaderboard's first row agree; **Top ranked** returns to that. Switching
level clears the selection, since a pick from one level does not exist on another.

**5 · Rank over recent sessions.** A name that has climbed steadily for two weeks is a
better candidate than one that jumped yesterday. Note that **not every symbol has the
same history** — a line that starts partway across has fewer stored sessions, not a
shorter trend — and the rank axis **scales to the data**, so it routinely runs far deeper
than the top twenty.

**The full leaderboard** is collapsed at the foot of the page. Open it for the ranked top
15 and bottom 15, exposing every component:

| Column | What it measures |
|---|---|
| **SCORE** | The blended momentum score (a z-score, so 0 is average). |
| **PERCENTILE** | Percentile within the universe. |
| **TREND** | Price trend strength. |
| **RS** | Relative strength versus the benchmark. |
| **ACCELERATION** | Whether the momentum is still building or fading. |
| **PATH** | Path quality — how smooth the advance was. A smooth climb is more durable than a spike. |
| **PARTICIPATION** | For a sub-industry, how many of its stocks are above their own 50-day average. Leadership its own members do not confirm is thin. |
| **QUADRANT** | Where it sits on the scatter. |
| **Δ** | Rank change since the previous session. |

**Alignment** shows three blocks — sector, sub-industry, stock — filled when each is in its top
quartile. **Three filled blocks is the highest-conviction row on the page**: the stock
is strong, its sub-industry is strong, and its sector is strong.

**The excluded count** in the footer lists names dropped for illiquidity, insufficient
history, or no quote. This exists so a renamed or delisted ticker becomes *visible*
rather than silently vanishing from the universe.

### Why it matters

Momentum is one of the most robustly documented return factors in finance, and also one
of the most dangerous — its drawdowns are sudden and severe. This page is unusual in
telling you which of those two states you are in *before* showing you the list.

Practically, the highest-value output is **alignment** — a name where the whole hierarchy
agrees. The green panel in section 2 lists every one of them, ranked, and those are the
candidates worth taking to [Overview](#overview) or
[Strategy Finder](#strategy-finder). The leaderboard's **Alignment** column shows the same
thing per row, as three blocks, but only for the names inside its top/bottom slice.

**Where it is weak.** It is nightly, so it cannot react to today's news. Participation is
measured on the few stocks listed for each sub-industry, which is a coarse sample. And a
momentum score says nothing about valuation or event risk — an earnings date overrides
everything on this page.

### When to use it

Weekly, for building a watchlist. Check the banner daily during volatile periods,
because *suppressed* is a genuine stand-aside signal.

### Caveats and gotchas

- The page shows the **last computed session**, which after a weekend means Friday.
- It is explicitly **not** a component of the sentiment composite. The same nightly
  scores feed the [Bull / Bear Map](#bull-bear-map) and nothing else.
- Switch between **Sub-industries** and **Stocks** with the dropdown; the leaderboards
  change with it.

### Related pages

[RRG](#rrg) · [Sector & Industry](#sector-industry) ·
[Overview](#overview).

---

# STRATEGY

This section turns market conditions into specific trades. It has a deliberate shape:
**Strategy Tools** model legs *you* bring, the **Options** group works through signals
the app *finds*, and **Trade Analyzer** judges a single stock.

## Calculator

*Menu: STRATEGY → Strategy Tools → Calculator · Route `/options/calculator`*

### What it is

A profit-and-loss calculator for any multi-leg options trade, priced against the real
option chain. This is where you find out what a trade actually risks before you take it.

### Where the data comes from

| | |
|---|---|
| Service | `options_svc` (:8211) — `calc_load`, `calc_load_expiry`, `calc_compute`, `calc_iv`, `calc_rate` commands |
| Cache keys | `cache:options:calc_chain`, `:calc_result`, `:calc_iv`, `:calc_rating` |
| Chain | Fetched on demand: the full expiration list plus strikes for the nearest two expirations when you enter a symbol, then one expiration per click. Each contract cut to bid, ask, mark, IV, delta, gamma, theta, vega, open interest and volume |
| State | The page **remembers everything** — symbol, strategy, legs, fields — across navigation |

### Reading the screen

**The top of the screen is the shared entry panel** (the Simulator mounts the same
one); the pricing assumptions, six metric cards and P/L matrix sit below it at full
width. The page wears the app's own colours (its near-black palette was retired on
2026-09-20). **There are no pricing buttons** (since
2026-09-12): no Fetch Premiums, IV Update or Calculate. Every edit re-prices a
moment after you stop. The page header holds two buttons, **Expected move** and
**Rate my trade**.

1. **Symbol** — type it and press Enter, or just tab out of the field. A full-screen
   wait overlay shows while the chain loads (30-second timeout), and the status line
   under the page header reads AWAITING SYMBOL → LOADING CHAIN → CHAIN LOADED · SYM.
   The line beside the **Load** button reports how many strikes and expiries the
   chain actually carried — which is
   what explains a leg whose strike will not snap where you expect. **Load**
   re-pulls the same symbol. A landed chain lays the strategy on real strikes, prices
   every leg from the chain's mark, and implies the volatility from those prices.
2. **Strategy** — a cascading menu of templates: singles, verticals (credit and
   debit), straddles and strangles (long and short), condors (iron, call and
   put), butterflies (long and iron), calendars, diagonals,
   backspreads, and **Stock + options** (covered call, protective put, collar). Tag chips name the
   cash-flow direction (**credit** or **debit**), the leg count and the lean; only the
   credit/debit chip is coloured, because the rest are descriptions rather than
   opinions. A one-line thesis says what the structure is betting on.
3. **Expiry strip** — every expiration the symbol lists, with its days to go.
   Strikes for the nearest two load with the symbol; any other is fetched when you
   click it (**Loading strikes for …**), then every option leg moves there and the
   chain points at it. ⚠ Before 2026-09-12 the page only ever fetched the next 60
   days, so longer-dated expirations simply did not appear, and `SPX` — whose 60
   days is too large for one request — loaded no chain at all.
4. **The chain** — the complete chain for the selected expiration: **every** strike,
   calls | strike | puts, in a scroll box that opens centred on spot. At-the-money
   strike in gold, in-the-money cells shaded. Default columns, call side outward to
   the strike: **Delta · OI · Volume · Bid · Ask**, mirrored on the put side.
   **Click a Bid to SELL, an Ask to BUY.** The click **moves** the leg already on
   that side and type (a put Bid moves the short put), and adds a leg only when
   there is none — so a template is edited from the chain rather than piled onto.
   ⚠ **The leg is priced at the MARK either way** — the column only decides the side. Pricing a sell at the bid would
   make every structure look worse by the full spread and disagree with the
   volatility implied from the mark. **Columns** adds Mark, IV, Gamma, Theta or Vega,
   and remembers it.
5. **Legs** — one row per leg: BUY/SELL and CALL/PUT (or **stock** — see *Stock legs*
   below) toggles, quantity, expiry, strike, price and the leg's **delta** read from
   the chain. The strike is a dropdown of the real ladder, stepped with ‹ ›, and a **Bid /
   Mark / Ask** dropdown picks which side of the quote prices the leg — Mark by
   default; Bid or Ask shows what a fill at the natural side would cost. Each
   change re-prices the leg — **unless its price was typed**,
   which stays until its ↺ is pressed. Add or remove legs freely; the last one is
   locked, because a calculator with no legs has nothing to price. Per-leg expiry is
   what makes **calendars price correctly** — each leg is valued at its own time to
   expiration. The strip under the legs keeps a running **leg count, net premium and
   max loss** as you edit.

### Rate my trade

**Rate my trade** asks one question the rest of the page does not: *would the app
take this trade?* It answers with the two judgements the scanners already apply to
the trades they find, pointed at a trade you built by hand.

1. **The grade** — the Strategy Finder's scorer. Your legs become a Strategy Finder
   candidate (priced at the prices on your legs, quoted and Greeked from the chain
   you loaded), and are scored on **fit** with the market view and **quality**
   (reward to risk, breakevens against the expected move, probability of profit,
   liquidity) into a 0–100 composite. Hard gates set the word: **Strong**, **Good**,
   **Marginal**, or **Weak** when a gate fails. Unlike a scan, a weak trade is not
   dropped — it comes back graded.
2. **The checklist** — the Go/No-Go lines from the Trade detail panel: paper book,
   earnings, volatility rank, cost to trade, expected move, walls, dealer gamma,
   direction.

| grade \ checklist | Clear | cautions, or checks that could not run | Blocked |
|---|---|---|---|
| **Strong / Good** | **BUY** | **CAUTION** | **PASS** |
| **Marginal** | **CAUTION** | **PASS** | **PASS** |
| **Weak** | **PASS** | **PASS** | **PASS** |

**Why it matters.** Most hand-built trades are built around a view, and the view is
the part that feels certain. The grade asks whether the trade is a *good way* to
express it — a spread whose breakeven sits inside a normal day's move, or whose
bid-ask costs a third of the credit, can be right on direction and still lose. The
checklist asks whether *now* is the time: an earnings report inside the trade, cheap
volatility for a premium sale, or a book already at its cap.

**Limits.** The word is a rule over the grade and the checklist, **not fitted to past
outcomes** — no calibration exists for hand-built trades. A structure that matches no
template is judged against the debit bars, and the window says so. The checklist's
expected-move line calls the loaded chain's price the "scan price".

### Stock legs — covered call, protective put, collar

⚠ **A leg can be SHARES**, not an option: set its Type to **stock**. That is what
makes three whole-position structures analysable here, and they are the three the
**Stock + options** family in the Strategy menu offers:

| Structure | What it is | What it bounds |
|---|---|---|
| **Covered call** | shares you own, a call written above them | caps the upside at the strike; keeps the premium |
| **Protective put** | shares plus a put below them | a floor you cannot fall through — insurance |
| **Collar** | shares, a put below, a call above | both ends, and the call pays for the put |

**A share leg's two numbers do not mean what an option leg's mean**, and the
column labels change to say so:

* **Qty** counts **lots** of 100 shares, not shares. One lot is 100 shares,
  which is what one option contract covers, so one lot against one contract is a
  standard covered call. ⚠ Typing 100 there builds a **10,000-share** position
  and multiplies every figure by a hundred.
* **Price** is what you **paid** per share, not a premium. Leave it blank and the
  page fills today's price; type your own cost basis and nothing
  overwrites it, which is the point if you are asking what a call written against
  shares you have held for a year is worth.
* **Strike** and **Expiry** are greyed out. Shares have neither, and the controls are
  disabled rather than offering the option ladder's values against something that
  never expires.

⚠ **Max risk on a covered call is the stock going to zero**, so it is a large
number — and a true one. The matrix and the cards scan all the way down to zero
for any position holding shares, which is also what demonstrates that a
**protective put** or a **collar** caps that loss. (For option-only structures the
scan stays in its old range; nothing about those figures has changed.)

⚠ **These three are ANALYSIS ONLY**, and two other pages deliberately do not
offer them. The [Simulator](#simulator) prices from the option chain and has no
way to value a share. Rescue's ad-hoc form **books** a position, and the paper
account keeps shares in a separate store from options — so a covered call
submitted there would be recorded as a bare short call. Nothing on this page
places a trade in any case.

⚠ **"Covered call" means something narrower elsewhere in the app.** The
[Income Window](#income-window), [Paper Account](#paper-account) and [Rescue](#rescue)
all use the name for the **option leg on its own**, because the paper book tracks
the shares separately — which is why such a position's P/L there covers the call
and not the stock. Here it is the whole position, shares included; the
**100 SHARES** chip under the Strategy menu is what tells you which one you are
looking at.


**Pricing assumptions** (collapsed under the panel — rarely changed):

| Field | What it does |
|---|---|
| **Contracts** | Position size. Everything scales by it. |
| **IV %** | The volatility assumption. Higher IV = pricier options and wider swings. |
| **IV Δ %** | A shock applied on top, for stress-testing. |
| **Price** | Override the underlying price. |
| **Rate %** | The risk-free rate, defaulting to the app-wide **4.5%**. A fixed assumption, not a live Treasury yield. Barely matters at short expiries — half a point of rate moves a 0DTE option by about 0.2% — but it is the least accurate input on multi-week structures. |
| **Strikes** | How many real chain strikes the matrix spans (default 24, centred on spot). |

**IV %** is implied **from the traded contract's mark** on every chain load, the way
ThinkorSwim does — it solves backwards from the actual price rather than using the
chain's published figure, falling back to at-the-money chain volatility. A typed IV
therefore lasts until the next load.

**The six metric cards** are, in order: entry credit/debit (with the position size
under it), max risk, max return, return on risk (with a per-day figure), breakeven(s)
(with the first crossing's distance from spot), and probability of profit.

> **A dash is a real reading, and so is "Unlimited".** Nothing on this screen prints a
> `$0` it has not measured. A card reads **Unlimited** where the payoff genuinely has
> no cap — a long call's upside, a naked call's risk — and a **dash** where there is no
> number to give: no calculation yet, or a ratio that is not defined because one side
> is uncapped. The same rule governs the legs strip (net premium is blank until every
> leg is priced; max loss is blank when the loss is unbounded) and the per-leg
> **delta**, which is blank whenever the chain carries no Greeks — routine outside
> regular hours, and the usual state of index chains overnight. A confident `0.00`
> there would be a wrong number rather than a missing one.

**The matrix** is the centrepiece: rows are underlying prices (real chain strikes
around spot), columns are dates. Green is profit, red is loss, and your spot row is
picked out in amber and scrolled into view.

> **The first column is "Now" and the last is "Exp".** "Now" is the trade's current
> mark-to-market value; "Exp" is the payoff at expiration. This distinction matters
> enormously for 0-DTE, where an earlier version showed only the expiration payoff
> everywhere and so hid the entire intraday behaviour of the trade.

Each date column carries dollars **and a percentage**, and **the heading says what the
percentage is a percentage of.** **% MAX** is a share of the most the structure can
make. **% COST** is a share of what you paid, and appears when the payoff has no cap
to measure against — a long call, for instance, where "+125% of cost" is the figure
you actually want. A plain **%** over dashes means neither basis exists. Before
2026-08-19 the column was a share of the *premium received*; for a credit spread that
is the identical number, because the credit **is** the maximum return.

**The Simulator shows this same position** — the Calculator, the Simulator and the Expected Move work on **one shared position** — the same symbol, strategy, legs and selected expiration. Whichever page you edited last is what the others open with, so there is nothing to copy between them.
**Expected Move** charts the legs.

### Why it matters

Two numbers decide whether a credit spread is worth taking: the credit you collect and
the width you risk. Everything else — probability, breakeven, Greeks — follows from
those. This page shows all of it against real strikes rather than round numbers, which
is the difference between a trade you can actually fill and one you cannot.

The matrix's second axis is *time*. A credit spread that is profitable at expiration
can be deeply underwater three days in, and that intermediate red is what forces people
out of trades that would have worked. Seeing it in advance changes your stop placement.

**Where it is weak.** It is a Black-Scholes model, so it assumes constant volatility and
no early assignment. American-style options on individual stocks can be assigned early,
particularly around dividends, and this page will not warn you.

### When to use it

Every time, before committing to a structure. It is the last stop between a candidate
and a position.

### Caveats and gotchas

- **When a trade is sent here from Option Signals or the Strategy Finder**, the chain loads
  first and *then* the legs apply. If you set legs before a chain exists, the strike
  ladder is empty and the strikes get wiped — the app handles this for you, but it is
  why there is a brief pause on hand-off.
- Widening the strikes raises the credit **and** the max loss. The cards show both;
  check the ratio, not just the credit.
- **Loading a different symbol clears the cards and the matrix.** They belonged to the
  symbol they were calculated for, and leaving them on screen under a status pill
  naming a new one would state two symbols at once. **Load** on the *same* symbol
  keeps them — which is also what happens every time you navigate back to
  the page, since it restores and re-loads on its own.

### Related pages

[Simulator](#simulator) (behaviour over time and volatility) ·
[Expected Move](#expected-move) (is the short strike even reachable) ·
[Option Signals](#option-signals) and [Strategy Finder](#strategy-finder) (sources).

---

## Simulator

*Menu: STRATEGY → Strategy Tools → Simulator · Route `/options/simulator`*

### What it is

The Calculator's companion. Where the Calculator answers *what does this trade pay*, the
Simulator answers *how does it behave* — as price moves, as days pass, and as volatility
changes.

### Where the data comes from

| | |
|---|---|
| Service | `options_svc` (:8211) — `sim_fetch`, `sim_fetch_expiry`, `sim_run`, `sim_replay` |
| Cache keys | `cache:options:sim_meta`, `:sim_chain`, `:sim_result`, `:sim_replay` |
| Pricing | Black-Scholes, per leg, each on its own clock |
| State | Persists across navigation, like the Calculator |

### Reading the screen

The top is the Calculator's **entry panel**: enter a symbol (**Load** re-pulls
it), pick a **Strategy** (the Calculator's menu without the three stock
structures), and build the legs from
the chain grid (**Bid → SELL, Ask → BUY**) or the leg rows (BUY/SELL and CALL/PUT
toggles, a strike dropdown, the expiry strip for every leg at once). A grid click
moves the leg already on that side rather than adding another. Each leg
row shows its **delta** from the chain — the grid's chain comes from the **same**
fetch as the simulation, published as `cache:options:sim_chain`. There is no price
box: every leg is priced from volatility. The last leg cannot be removed (a position
with no legs leaves the charts frozen on the previous sweep).

Under the panel, six **position tiles** — entry credit or debit, max profit, max loss,
breakevens, delta as a share count, and theta per day. The expiry figures are the exact
expiration payoff; they go blank, with the reason, when the legs expire on different
dates. An **Edited** chip and plain-sentence warnings flag a structure whose risk is
not what its name suggests — the classic one being a short leg that outlives its
long leg, which is uncovered from that date on.

Then use the three subtabs, in order:

**Price & Time.** A dollar profit-and-loss payoff measured **from your entry**. Two
sliders:

- **Price change** moves the underlying up or down.
- **Time passed** fast-forwards time, as far as the position's last expiry, with
  **Now / Halfway / Expiry** jumps. Each leg decays on its own clock, so calendars
  behave correctly and **theta becomes visible** as you slide.

A line under the sliders reads the curve where they land — price, date, profit or loss.

Profit fills green above breakeven, loss fills red below. For a credit spread the
profit caps at the net credit and the loss floors at width minus credit — matching the
Calculator exactly.

**Volatility.** Multiplies volatility to expose **vega** risk, as a table (today's
volatility against the shocked one, with the change) under a one-line verdict. This is
the view that explains losses people find inexplicable: a position can be correct on
direction and still lose money because implied volatility collapsed after an event, or
gained value purely because it rose. Selling premium into an IV spike and buying it
back after the crush is the whole basis of event trading.

**History.** Re-prices the whole netted position along the underlying's recent actual
price path. Stacked panels show price, the position's own **profit and loss** from the
first bar, and four Greeks, over a dated axis; the scrub cursor's line states each
bar's price, profit or loss and delta.

This is the most under-used view in the app. It answers "would I have been stopped out
of this?" using real historical movement rather than a hypothetical slider.

**One position with the Calculator.** The Simulator opens with the Calculator's
symbol, strategy and legs, and an edit here is what the Calculator opens with next.
Before 2026-09-12 two buttons copied legs between the pages. ⚠ The Simulator cannot
value shares, so a covered call, protective put or collar arrives with its option
legs only and a note; the share legs are carried through untouched and never deleted
by an edit here.

### Why it matters

Most losing options trades are not wrong about direction — they are wrong about *path*
or *timing*. The three views map exactly onto the three ways a trade goes wrong: the
underlying moved or time ran out (Price & Time), or volatility changed
(Volatility). Testing all three before entering is the single highest-value habit this app
supports.

**Where it is weak.** History uses the underlying's real path but re-prices the option
with a model, so it cannot reproduce actual bid/ask spreads or fills. Treat it as
"how the position would have valued", not "what I would have got".

### When to use it

After the Calculator says the numbers work, before you commit. And any time an existing
position is behaving in a way you do not understand.

### Related pages

[Calculator](#calculator) · [Expected Move](#expected-move) · [Rescue](#rescue).

---

## Expected Move

*Menu: STRATEGY → Strategy Tools → Expected Move · Route `/options/expected-move`*

### What it is

A price chart with a forward cone showing how far the market **expects** the symbol to
move by a chosen expiration — with your strikes drawn on it.

**The concept.** Option prices encode a forecast. If you know the implied volatility and
the time to expiration, you can compute the one-standard-deviation range the market is
pricing: roughly `price × volatility × √(time/365)`. Statistically, about 68% of
outcomes fall inside one standard deviation.

### Where the data comes from

| | |
|---|---|
| Service | `options_svc` (:8211), `em_chain` command → `cache:options:em_chain` |
| History | Sized by **Look-back**. On Auto: about three times the days to expiry in daily candles (never fewer than 20 or more than 252), or 30-minute candles over three days when the expiry is two days away or less. The other choices force 1, 3, 6 or 12 months of daily candles |
| Today's bar | Synthesized from the live quote, because Schwab's daily history ends at the previous session |
| Shared position | The Calculator's and the Simulator's (`shared_position`): it opens on it, and writes back the symbol, the expiry and a strike you pick |

### Reading the screen

**The candles** are the price history the **Look-back** asks for (daily, except
on Auto within two days of the expiry, where they are 30-minute candles). **The cone**
fans forward from today to expiration, green above and red below, widening with the
square root of time.

**Strike lines** are overlaid — short strikes solid, long strikes dashed, coloured by
put or call.

**Expiry and strike are dropdowns** driven by the real chain. The expiry list carries a
days-to-expiry suffix (`2026-08-12 (0)`) so weeklies stay readable. Strikes are deduplicated
across calls and puts.

**Look-back** controls how much history shows. **A wider cone means higher implied
volatility.**

**It is a Strategy Tools tab, on the Calculator's position.** It opens drawing the
strikes the Calculator and the Simulator were last showing. A new symbol here opens
them on it with their own template; a new expiry moves their legs to it and drops
the prices, which belonged to the old expiration; a strike you pick becomes a one-leg
short put or short call. The strike pre-selected nearest the price is not shared.

**On the public site** (`/expected-move`) it is the same chart, run on the public
tools stream: the visitor loads the symbol and the expiration, the cone is sized off
that public chain, and the only Schwab call it adds is the price history. It draws no
forming bar for today; the cone starts at today's price instead.

### Why it matters

This is the single best sanity check for a premium seller. If your short strike sits
**outside** the cone, the market is pricing that level as unlikely to be reached — which
is exactly what you want when selling. If it sits **inside**, you are selling something
the market thinks is a coin flip, and the credit should be much larger to justify it.

It is also the fastest way to see whether a credit is fair. A wide cone with a small
credit means you are underpaid for the risk.

### Caveats and gotchas

> **This page's implied volatility and expected move deliberately do NOT match
> ThinkorSwim, and the difference has been measured rather than guessed. Do not "fix"
> either number to match ToS without deciding which definition you want.**
>
> There are **two independent differences**, and they push in opposite directions:
>
> 1. **Different IV source.** This app reads the single strike nearest spot. On an
>    equity volatility smile that strike is the *minimum* — measured on one example:
>    46.08% at K=165, **45.59% at K=170 ≈ spot**, 49.03% at K=175. ThinkorSwim publishes
>    a per-series IV aggregated across strikes, which necessarily sits above the
>    at-the-money trough (52.11% in the same example). Schwab reports the *same*
>    volatility for the at-the-money call and put, so put/call skew is not the cause.
> 2. **Different move definition.** This app draws **one standard deviation**, a 68%
>    containment band, which is the correct basis for a *cone*. ThinkorSwim's chain
>    header shows the expected **absolute** move, smaller by exactly √(2/π) ≈ 0.798 —
>    which is what an at-the-money straddle prices.
>
> **The trap:** on that example the two differences nearly cancelled (32.90 versus
> 30.43, about 8% apart). That is luck, not calibration. On a symbol with a flatter
> smile this app's move would read roughly 25% *larger*.

Other caveats:

- After 15:00 CT today's synthesized candle uses the last price, which can include
  post-market prints. Sub-tick on a six-month chart, documented rather than fixed.
- Opened in a new browser tab when handed off from another page.

### Related pages

[Calculator](#calculator) · [Simulator](#simulator) · [Option Signals](#option-signals) ·
[Dealer Positioning](#dealer-positioning) (walls versus the cone is a strong combination).

---

## Option Signals

*Menu: STRATEGY → Options → Option Signals · Route `/options/scanner`*

### What it is

The app's front door. It scans the watchlist continuously and ranks option trade
candidates 0–100, split across three tabs by trade type.

### Where the data comes from

| | |
|---|---|
| Service | `options_svc` (:8211) |
| Cache key | **`cache:options:scan_day`** — the *day's union*, not just the latest scan |
| Schedule | **Auto-scans every 15 minutes**, two minutes after each quarter hour, 08:00–15:15 CT on trading days |
| Manual | **Run scan** forces a refresh |
| Hours | **Signals appear only in the regular session, 08:30–15:00 CT.** A scan that finishes before the open or after the close (the 08:00, 08:15, 15:00 and 15:15 runs) empties all three lists — 0-DTE, Swing and Directional — and **Why no trade?** names the stage *Inside regular trading hours*. |

**Why the day union matters.** The table shows every signal that qualified *at any point
today*, not only those qualifying right now. A signal that has dropped out renders
**dimmed and frozen**, with its time in the **Dropped at** column and **no Paper trade button**. This is
deliberate: a dropped signal's frozen price and stale credit would make any paper entry
fictional. The status bar separately reports the count of *live* signals so the two can
never be confused.

### Reading the screen

**Three subtabs:**

| Tab | Contents |
|---|---|
| **0-DTE** | The *short-dated* bucket: **0 to 4 DTE**, not only today. Fast, high-decay, unforgiving. Read the Expiry column — a 3-DTE spread in this tab is held across sessions, and can straddle an earnings report. |
| **Swing** | Multi-day credit spreads, typically 5–15 DTE. |
| **Directional** | Single-leg long and short calls and puts. A bought call or put is listed only at grade **Good** or **Strong**; a sold one is also listed at Marginal. |

**One table on 0-DTE and on Swing.** Each of those tabs lists its credit spreads
together with the **other structures** the scan builds: debit spreads,
straddles and strangles, butterflies and condors and ratio backspreads on both
tabs, and calendars and diagonals on Swing. Every row uses the same columns, in
dollars per contract (a credit spread reads *+60.00 credit*), and the table is
ranked by score. The family boxes above it, **Credit spreads** first, show and
hide one kind at a time, and at most two of a family of other structures are
listed per symbol. The two kinds are scored on separate scales (see *Where it
is weak*, below): the note under the boxes says so, and hovering a score names
the scale it is on. Until 2026-10-07 they were two tables behind a switch.

**Every Other structures row and every Directional row is recorded.** When a scan
finishes during regular hours those rows are written down and followed to a
result, under **Tracked structures** on [Captured Signals](#captured-signals).
They are measurements, not trades: nothing opens one in the paper Account.

What the other structures are for, in one line each:

| Structure | The view it expresses |
|---|---|
| Debit spread | A direction, with the cost and the gain both capped. |
| Long straddle or strangle | A large move either way, soon. You pay for it up front. |
| Short strangle | No large move. Undefined risk: shown for analysis, never booked. |
| Butterfly, iron butterfly | The price finishing near one strike. Cheap, and usually wrong by a little. |
| Condor | The price finishing inside a range. |
| Calendar | A quiet price now and richer volatility later. Two expirations. |
| Backspread | A large move in one direction. Sell one option, buy two further out. |

A row marked ***Earnings 10/29*** would still be open through that earnings
report. Only trades that buy premium are kept through a report; trades that sell
premium through one are dropped, as every credit spread is.

**The columns:**

| Column | Meaning | How to read it |
|---|---|---|
| **SYMBOL** | The underlying. | A **new** badge marks a signal you have not seen yet. |
| **STRATEGY** | The structure in words: Put Credit Spread, Call Credit Spread, Iron Condor, and every other structure by its name. | An *Earnings 10/29* tag means the trade would be open through that report. |
| **BIAS** | Bullish, bearish or neutral. | A put credit spread is mildly bullish, a call credit spread mildly bearish, an iron condor neutral. |
| **LEGS** | Each leg in short form: `S 145.00P / L 140.00P`. `S` is sold, `L` is bought; `2×` is two contracts; a leg on a later expiration carries its date. | For a spread, the gap between the strikes is the width, and the width is your risk. |
| **EXPIRY** / **DTE** | The expiration as a full date with its days to expiry, `2026-10-16 (8)`, and the days alone. | |
| **DEBIT/CREDIT** | What one contract takes in or costs, in dollars: *+60.00 credit*, *-180.00 debit*. | |
| **MAX PROFIT** | The most one contract can make, in dollars. | For a credit spread it is the credit. |
| **MAX LOSS** | The most one contract can lose, in dollars. **This is what you actually risk.** | Always compare it to the credit, not to the account. A naked short reads ∞ with an *undefined risk* badge. |
| **R:R** | Reward to risk, as a ratio (max profit ÷ max loss). | Higher is better, but a high ratio usually means low probability. |
| **POP** | Probability of profit, in percent. | Model-derived. Treat it as a ranking aid, not a forecast. |
| **BREAKEVEN** | The price or prices at which the trade breaks even at expiry. | |
| **VOL RANK** | Where current at-the-money implied volatility sits against a year of *realised* volatility. | High is the good environment for *selling* premium. |
| **SCORE** | The 0–100 composite. | The default ranking. |
| **GRADE** | A quality word: Strong, Good, Marginal or Weak. | Quality-gated separately from the score. |
| **CHECKS** | The Go / No-Go checklist's verdict in one chip (next section). | Does not sort. |
| **SEEN SINCE** | When this setup — symbol, strategy and expiration, whatever its exact strikes — first appeared today, and how many scans it has been live in: *09:15 · 14x*. | A long run is a steady setup; a low count late in the day is one that blinked in. A dash means the app cannot vouch for the start time (for example after its store was rebuilt mid-session), not that the setup is new. |
| **SCORE TREND** | Which way the setup's best score has moved over the last hour of scans: *▲ +4.2* rising, *▼ −6.1* fading, *▬ +1.0* steady (within two points), *new* under four readings. | A readout, not a filter — nothing sorts or gates on it. |
| **DROPPED AT** | When a signal stopped qualifying. | Blank means still live. A dropped row keeps its Seen since and Score trend as they were. |

**New signals** are badged. "New" means *unseen since you last viewed this page* — it is
acknowledged on first paint, keyed on the signal's unique id. Restarting the web app
re-marks everything as new; that is page-side state, and deliberate.

**The three buttons at the foot of the detail panel** (**Expected Move**,
**Calculator**, **Paper trade**) act on the row you clicked: they open its
[Expected Move](#expected-move), send it to the [Calculator](#calculator), or
paper-trade it. A paper trade goes to the
[Paper Ledger](#paper-ledger) only if it fits that ledger's risk limits (per
symbol, sector, expiration and for the whole ledger; no per-trade limit unless one
is set). The
Paper trade box shows each limit in green or red for the quantity typed before you
send, and a message a moment later says whether it opened — or why not, and how many
contracts would fit when a smaller size would.

**Click a row** to open the Trade detail panel on the right, with a probability
speedometer and full contract detail — and the checklist at the top of it.

### The Go / No-Go checklist

The **Checks** column states, in one chip, what a candidate has and has not
cleared. It is a *reading*, not a gate: the only thing on it that can stop a trade
is the paper book, because every rule the app enforces was already applied before
the row reached the table. The same nine checks appear on the
[Strategy Finder](#strategy-finder) and, written out one line each, in the Trade
detail panel.

| Check | What it reads | Green | Amber |
|---|---|---|---|
| **Paper book** | the [Paper Ledger's](#paper-ledger) limits against its own open trades, for one contract | it fits, with the largest quantity that would | — (this one is **red** when it does not: *symbol full*, *symbol risk full*, *sector risk full* …) |
| **Earnings** | whether the company reports before the trade expires | no report scheduled, or one **after** expiry | a report **before** expiry, or on expiry day, with the date |
| **Vol rank** | how rich this symbol's premium is against the floor the scan applies | at least **10 points above** the floor | inside those 10 points |
| **Cost to trade** | the round-trip bid-ask as a share of the credit or debit | **10%** or less | more, and worded *very wide* above **25%** |
| **Expected move** | how far the short strike (or, for a straddle-shaped trade, the break-even) sits from the price in expected moves to expiry | **1.0** expected move or more | inside one, or already at or past the price |
| **Walls** | the same strike against the [Opportunity Board's](#opportunity-board) call and put walls | beyond the wall on that side | inside it |
| **Dealer gamma** | the board's gamma regime for the symbol | price **above** the flip | below it — *moves can accelerate* |
| **Direction** | the trade's own bias against the tape: a 0–4 DTE trade against the symbol's intraday move, a longer hold against the market's committed direction | agrees, and says which reading it used | opposes |
| **Track record** | the calibrated expected value for this trade type and score band, from your own closed trades | positive | zero or negative |

**Two rules decide what you see.** A check that does not apply to a structure is
**omitted, never shown as passing** — a long call has no short strike, so it gets no
expected-move or wall line, and its chip counts out of fewer than nine (*Clear · 3
of 4*). And **only the paper-book line can be red**: the other
eight are judgment, and an amber line is a reason to look, not a refusal.

**Which lines a row does not get:**

| Line | Left out when |
|---|---|
| **Vol rank**, **Expected move**, **Walls**, **Dealer gamma** | the trade **buys** premium rather than selling it. A long call is not made better or worse by rich premium or by where the dealer walls sit |
| **Vol rank** | the scan applies no floor to this trade type |
| **Direction** | the trade has no directional bias — an iron condor is neutral by construction |
| **Track record** | the row was scored by the Strategy Finder's Fit+Quality model. Its score is not on the scale the calibration buckets are built from, so answering would print another model's history (the detail panel's *Signals like this* row is withheld on those rows for the same reason) |
| **Paper book** | the row cannot be paper-traded — a structure the ledger does not record, or a dropped row whose price is frozen |

Whether a trade sells or buys premium is read from **what it is and what it costs**,
never from its vega: the scanner reports a credit spread's net vega as a positive
number, so reading that sign would call every credit spread a premium *purchase*.

**The verdicts:**

| Chip | Meaning |
|---|---|
| **Clear · 7 of 9** | nine lines applied to this trade; seven reached a verdict and all seven passed. The other two are grey: they had nothing to judge (*No earnings coverage*, *Not enough history for this score*) |
| **2 cautions** | that many amber lines. Hovering **names them** rather than repeating the count |
| **Blocked · symbol full** | the paper book would refuse it, with the binding limit named |
| **Partly checked · 5 of 7 checked** | at least one grey line is grey *because a feed it reads was not there* — so the verdict is incomplete, and deliberately not "Clear" |
| **unchecked** | nothing could be judged at all |
| **—** | the page has not read the checks yet |

They are decided in that order, so a **block outranks a caution and a caution
outranks an incomplete reading**: a row reading *2 cautions* may also have a line
the checks could not finish. Only *Clear* promises that nothing is outstanding —
which is exactly why a missing feed is reported as *Partly checked* instead.

**What hovering gives you** depends on the chip, and it is always the thing the
chip does not already say. *Blocked*, *Clear* and *Partly checked* hover with
their full verdict — the binding limit, the counts. A **caution** chip hovers with
the cautions **themselves**, in the checks' own words, up to three and then *…* —
*Short 200 call is 0.5 expected moves from the price · Price below the gamma flip
— moves can accelerate · Market direction is up, against this bearish trade* —
because "3 cautions" on hover would only repeat the cell. The detail panel is
where you read every line, cautions and all.

**Neither page's Checks column sorts.** Its words would sort alphabetically, which
is not an ordering of how clear a trade is — *Blocked* would file beside *Clear*
and ahead of a row with one caution. Sort on Score or Grade and read the chips
down the column.

**Why a check cannot run, and what it says instead.** Each check reads its own
inputs, and each says which is missing rather than assuming: *No IV history*,
*Bid-ask not measured*, *Expected move not measured*, *Breakevens unknown*, *No
wall reading*, *No gamma flip reading*, *No reading of market direction*, *No
earnings coverage*, *Not enough history for this score*. The paper-book line
without a book to check against says the same thing the Paper trade box does —
*Can't preview this trade here — the paper ledger still checks every cap when you
create it.* A line that fails unexpectedly reads *Couldn't check*, and costs that
one line, never the list.

The distinction the summary turns on: a grey line because the check **does not
apply** leaves the verdict Clear; a grey line because a **live feed was not there**
makes it *Partly checked*. Four feeds carry the live half — the Opportunity Board
(price, walls, gamma regime, intraday trend), the market regime, the overnight
calibration, and the paper ledger's book — and a cold one is passed through as
absent rather than as an empty reading, precisely so the summary cannot read Clear
with a check missing.

**Refresh.** The column re-stamps when the paper ledger's book, the market regime
or the calibration changes, and otherwise on a fixed **five-minute** cadence, and
then only if the Opportunity Board has actually moved since the last stamp. **A
re-stamp never re-scans** — a scan is a paid Schwab fetch, and the row's prices stay
the scan's. The detail panel reads its context live, showing *Checking…* rather
than a stale verdict while it does.

**Only clear** keeps a row only when its chip reads Clear **and** its paper-book fit
was actually checked. A row that reads Clear over a grey book line is hidden: a grey
book line does not change the verdict, but the filter promises a fit was tested. A
row carrying no verdict at all is hidden for the same reason — the filter fails
closed. It re-filters rows already on screen and reads nothing.

### "Why no trade?" — the scan funnel

The **Why no trade?** button left of **Run scan** opens the other half of the
screen's answer. The tables report *what qualified*; this reports *where each
symbol stopped*, per scan window, for the whole watchlist. It reads
`cache:options:scan_funnel` — an account the scan keeps as it runs — **when you
open it**, so it always describes the last completed scan and never costs anything
while you are reading the tables. Nothing about it changes the tables, and it can
never trigger a scan.

**A card is a headline and a ladder.** The headline is the *binding stage*: the
first step whose survivor count reached zero, stated as a sentence naming how many
entered it and why they stopped. Below it, each step of that window with the
number still alive after it, the binding step picked out. Where nothing binds, the
headline is simply how many reached the board.

**The stages, per window.** The two credit-spread windows (**0-DTE** and
**Swing**) run the same ladder: six about the short strike, then the spreads built
from it.

| Stage | What had to be true |
|---|---|
| **In the delta band** | the strike's delta sits inside the band this trade type screens on |
| **Priced** | the short leg has a usable mark |
| **Under the delta ceiling** | its delta is not past the entry ceiling (a strike too close to the money to sell) |
| **Inside the expected-move window** | the short strike sits inside the move the market is pricing for that expiration |
| **Short leg liquid** | it clears the short leg's own liquidity gate |
| **Width found** | a long strike exists at some width that clears the credit floor, the edge floor and the per-trade risk cap. When none does, the headline names the **furthest** point the best width reached — "every width paid less than the credit floor this volatility regime asks for", "every width that cleared the credit and edge floors cost more than the per-trade risk cap", "this chain's strike increment is wider than the widest spread the scanner builds" |
| **Spreads built** | the screen returned it as a candidate |
| **Past the momentum veto** | the underlying had not already moved more than its expected day |
| **Kept by the per-symbol cap** | it survived the top-3-per-side cut |
| **With the regime pass** | a later, regime-gated pass may add trades here |
| **Past the regime filter** | sentiment and trend do not put it on the structurally doomed side |
| **Past the volatility floor** | the symbol's volatility rank clears the floor for this trade type |
| **Past the dealer-gamma gate** | the dealer-gamma regime does not veto index premium |
| **Inside regular trading hours** | the scan finished between 08:30 and 15:00 CT. A scan that finishes outside the session holds every signal back here |
| **Reached the board** | it is in the list you are looking at |

**Directional** has no strike ladder of its own — the single-leg pass runs its own
delta band, and mixing two passes' strike counts would make neither readable. Its
stages are **Candidates built · Past the volatility gate · Above the quality bar ·
Kept by the per-symbol cap · Inside regular trading hours · Reached the board**.

**The two "other structures" cards** (*0-DTE, other structures* and *Swing, other
structures*) read the same way with one more step: **Structures built · Past the
volatility gate · Past the earnings gate · Above the quality bar · Kept by the
per-family cap · Inside regular trading hours · Reached the board**. The earnings
step counts trades that sell premium and would be held through a report.

**Why a binding stage is the answer, and not just the first zero.** Everything
below a zero is zero for that reason and nothing else, so reading further down the
ladder tells you nothing about the market. The binding stage is the one place
where a count went from *some* to *none*, which makes it the only step whose
reason is about today.

**Three counts do not behave like a funnel, deliberately.** *Kept by the
per-symbol cap* is an absolute count that already includes iron condors **built
from** the survivors rather than being survivors — so it can be larger than the
step above it. *With the regime pass* **adds**. And *Reached the board* is read
straight off the finished list rather than accumulated, so it is the truth even
where the ladder above it does not add up. None of the three is rendered as a
subtraction, because that would show a number the scan never computed.

**Why an unknown volatility rank is refused, and named.** Selling premium needs a
reading of how rich that premium is. When the app has no volatility history for a
symbol it has no such reading — and it refuses the trade, exactly as it refuses
one whose volatility is measurably too cheap. The two are **counted separately**
and worded differently, because "we have no history for this name" is a statement
about the app's own data and "this name is cheap today" is a statement about the
market, and only the second is a reason to look somewhere else today. This is a
deliberate exception to how the rest of the app treats a missing input: elsewhere
an absent reading *skips* its gate rather than failing it.

**Why some counts are absent rather than zero.** A card with no ladder at all is
not a symbol that failed every test — it is a symbol nothing measured, and the
card says which:

| The card says | What happened |
|---|---|
| *Schwab returned no quote for this symbol.* | the scan stopped before requesting a chain |
| *The scan could not read an options chain for this window.* | no chain came back for those expirations |
| *The chain for this window carried no underlying price, so nothing could be measured against it.* | the expirations were listed but the chain quoted no price for the underlying — Schwab does this off-hours. Every delta and distance test needs that price, so the screen refuses the chain before counting a single strike. **This is not the same as "no chain"**, and it is a fact about that one window, not about the symbol |
| *This symbol was not in the last scan.* | no account exists for it |
| *The scan recorded no account of this window for this symbol.* | nothing usable was recorded for the window |
| *the single-leg build failed for this symbol; the scan logged the error* | the Directional pass raised. A fault, not a market condition — without this line a crash would read as an honest bucket of zeros |
| *the other-structures build failed for this symbol; the scan logged the error* | the same, for the other structures on that tab |

The same rule applies inside a ladder: a step whose counter was never written is
**dropped**, not shown as zero. A zero on a card is always a count the scan really
took.

**The chips** at the top of the box count symbols, not trades: *0-DTE · 1 of 4
produced nothing*. A symbol whose window recorded nothing at all is **left out**
of that count rather than filed under "produced nothing" — it has not emitted
zero, it has said nothing. A symbol the scan stopped on **is** counted, because it
really did produce no signal, and its card says why.

**Staleness.** Each card carries *From an earlier scan.* when the account was
written by an older scan than the signals currently on the table — the two
timestamps are compared, and with either missing the note is simply omitted rather
than guessed at.


### Why it matters

This is the app's highest-throughput screen: it evaluates thousands of possible spreads
across the watchlist every fifteen minutes and surfaces the few dozen worth a look. No
manual process competes with that.

The scoring is a *premium composite* — it rewards credit relative to risk, probability,
IV rank and trend fit. Work from the top down and stop when the numbers stop being
attractive.

**Where it is weak, and it is worth understanding.** The score ranks candidates against
each other, not against an absolute standard. In a dull market the top-scoring signal is
simply the best of a poor set. Always sanity-check the credit against the max loss
yourself — a 0.20 credit on a 5.00-wide spread is a bad trade whatever it scored.

Note also that the **Directional** tab uses a *different* score (Fit + Quality) that is
**not commensurable** with the credit-spread composite. Do not compare a 70 on
Directional with a 70 on Swing. The **other structures** on 0-DTE and Swing use
that same Fit + Quality score, and since 2026-10-07 they share ONE table with
the credit spreads, ranked together. So the same warning holds between rows of
one table: a debit spread at 76 above a credit spread at 72 has not been judged
the better trade. Untick **Credit spreads**, or tick only it, to rank one kind
alone.

Within Other structures the score also sits in bands by family. Measured on
fairly priced chains, debit spreads and condors score 73 to 78, butterflies 68
to 78, the short strangle near 67, and long straddles and strangles 50 to 56,
just over the bar of 50. A long straddle near the bottom of the table is
ordinary, not a warning about that stock.

On expiration day itself the score reads a little generous for trades that buy
premium. It judges the breakeven against a full day of movement, and by
mid-morning less than half of that is left.

### When to use it

Throughout the session.

### Caveats and gotchas

- **A backspread's probability of profit flatters it.** Only backspreads
  entered for a credit are listed (one entered for a cost has about a one in
  five chance and is cut). Their probability reads 63 to 69%, and most of that
  is the price staying on the near side of the short strike, where the trade
  keeps a small credit and nothing more. Measured on a fairly priced chain, a
  call backspread collected about $40 against a worst case of about $260. Judge
  it on what the large move would pay and how likely that is, not on the
  probability column.
- **A put backspread scores higher than a call backspread, and that is the
  score, not the trade.** Its best case is the stock at zero, a real but
  enormous number, so its reward to risk reads 40 to 100 and it scores 63 to 77
  where the call scores 55 to 70. A long put outscores a long call on the
  Directional tab for the same reason.
- **Some other structures are rarely or never listed, by design.** A short
  straddle fails the probability bar on every fairly priced chain measured.
  Diagonals fail on reward this close to expiry. A short strangle is never listed
  on its expiration day. Butterflies and condors come and go with the spacing of
  the stock's strikes. **Why no trade?** counts each of these as below the
  quality bar.
- **An empty Directional tab is normal.** The engine only emits candidates scoring ≥ 50
  and excludes Weak grades, so empty means "nothing cleared the bar". Long *calls*
  largely vanish because of a documented scoring artifact around unbounded profit.
- **Index signals are rare by design.** `SPX`, `SPY` and `QQQ` usually have implied
  volatility too low to clear the credit floor. Their absence is not a fault.
- **Naked short options** show **Max loss** as ∞ with an *undefined risk* badge and
  no Paper trade button.
- Weekends and off-hours produce sparse or empty results.
- The alert chime and nav badge count **credit spreads only**.

### On the public site

`live.neuralstrike.co/signals` is this page, published as **Option Signals**
under Strategy in the website's menu. It shows the same three tabs, the one
table and its family boxes under 0-DTE and Swing, the Checks column, **Only clear**, **Why no
trade?** and the Trade detail panel. What it leaves out is everything that is
yours:

- **Run scan.** The page only reads the scans the stack already runs.
- **Paper trade, Calculator and Expected Move.** A click on a row opens the
  detail panel and nothing else.
- **The Paper book line** of the checklist. The public page never reads your
  ledger, so the line is absent rather than grey and a row can still read Clear.
- **The "new" badges**, the panel's **Max contracts** row, and the dollar
  figure of the per-trade risk cap in **Why no trade?**.
- **The Greeks section and the Cost to trade figure**, while **Show per-leg bid
  and ask** is off in **Settings → Configuration → Public Strategy Finder**.
  Those are read off a contract's own quote, and the public Calculator and
  Simulator withhold them under the same switch.
- **The price of a single option**, under the same switch. A row made of one
  option (most of the Directional tab) shows a dash for Debit/Credit, Max profit,
  Max loss, R:R and Breakeven, and its panel says the price is not shown. Its probability,
  score and grade still show. A spread's net debit or credit is still shown.

Every visitor is shown the same built rows, rebuilt when a scan lands, so the
page costs the public process one copy of the day's signals however many
people have it open.

### Related pages

[Strategy Finder](#strategy-finder) · [Captured Signals](#captured-signals) ·
[Calculator](#calculator) · [Settings](#settings) (alert thresholds).

---

## Income Window

*Menu: STRATEGY → Options → Income Window · Route `/options/income`*

### What it is

The premium-selling board at a **30–45 day** horizon: put credit spreads, call credit
spreads, cash-secured puts and **covered calls against stock the paper account already
holds**, scanned across the whole watchlist and ranked together on one list. It is the same *find* step [Option Signals](#option-signals) and
[Strategy Finder](#strategy-finder) perform, at a longer horizon and with an income
rather than a directional thesis.

### Where the data comes from

| | |
|---|---|
| Service | `options_svc` (:8211) → `cache:options:income` |
| Trigger | A scheduled once-daily pass at 08:52 CT (`[slots.income]` in `config/sessions.toml`) |
| Cost | One option chain per watchlist symbol, once per trading day |

### Reading the screen

**The columns:** Symbol · Side · Strikes · Expiry · DTE · Credit $ · Capital $ ·
Return on capital · Yield on cost · Total return if called · PoP % · Breakeven ·
Earnings · Score. The board arrives already ranked by score; the headers re-sort it.

**Side** names the position rather than the engine's structure code: *Put spread*,
*Call spread*, *Cash-secured put*, *Covered call*.

**Yield on cost** and **Total return if called** are covered-call columns and read a
dash on every other row — a spread owns no shares, so there is no cost basis to divide
by, and a 0.00% there would sort among real readings.

| Column | On a covered call |
|---|---|
| **Yield on cost** | Premium ÷ (cost basis × 100). What the call alone pays on money already sunk in the stock. |
| **Total return if called** | ((strike − basis) × 100 + premium) ÷ (basis × 100). The gain to the strike *plus* the premium — the outcome the trade is written for. |

Read them together. A 0.4% yield at a strike 12% above basis and a 2% yield at a strike
0.5% above it rank opposite ways depending on which column you look at, and premium
alone is the misleading one.

⚠ **Total return if called is not a duplicate of Return on capital**, though on a
covered call the two land within a few hundredths: Return on capital is net of the
opening commission, this one is gross, and Return on capital is the only one of the two
the other three structures carry.

**Covered calls carry no Score.** The composite scale is calibrated on defined-risk
option structures against an inferred market view, and a covered call's economics are
dominated by a stock position that scorer never sees — so the row is published without
one and sorts to the FOOT of the board rather than being given an invented number. The
two ratios above are what you rank these on instead.

**Credit and Capital are per contract, in dollars.** For a defined-risk credit spread
Capital is its maximum loss; for a cash-secured put it is the strike down to zero —
genuinely the cash committed, not a margin figure.

**Return on capital** is Credit divided by Capital. It exists because dollars alone
cannot rank these structures against each other: a $60 credit on a $441 spread
and a $640 credit on a $39,361 cash-secured put are 13.3% and 1.6% respectively, and
the second number is the one that decides.

**Earnings** carries the three-state result of the earnings-calendar check, which is
deliberately not a yes/no:

| Value | Means |
|---|---|
| **None scheduled** | The calendar covers this symbol and has no report before expiration |
| **After expiry** | A report is scheduled, and it falls after this expiration |
| **Not checked** | The calendar has no entry for this symbol at all |

Any expiration that *straddles* a known report was dropped from the scan before it
reached this board, so nothing listed here is knowingly exposed to one.

### Why it matters

At 30–45 days a straddled earnings report is close to certain for most names, which is
why the gate bites hardest here — and why the third state matters. A symbol the calendar
has never heard of and a symbol it knows is clear both leave the date blank; collapsing
them would let the gate fail open silently on exactly the names most likely to be traded.

The shorter windows are gated too, as of **2026-09-09**. They were not before: the live
scan never handed the gate a date to check, so it was a no-op everywhere except here.
The Option Signals screen's swing signals, and every 0-DTE-bucket candidate that is not a
*same-day* expiry, now consult the same calendar. This screen remains the only one that
**shows** you the three-state answer; the others simply drop what straddles a report.

**Where it is weak.** Without an Alpha Vantage API key configured, the earnings
calendar is empty and **every** row reads *Not checked*. That is honest but it is not
protection — check reports yourself before selling premium into one.

The board is also a once-daily snapshot. Prices move after it is taken, so treat the
credits as a shortlist to re-price, not as fills.

### When to use it

In the morning, when you are looking for premium to sell rather than a direction to
express. Take a candidate to [Calculator](#calculator) to price it as it stands now.

### Related pages

[Strategy Finder](#strategy-finder) · [Calculator](#calculator) ·
[Paper Ledger](#paper-ledger).

---

**On the public site** (`live.neuralstrike.co/income`) this board is shown to read
only: no Actions column and no open-in-account button.

## Captured Signals

*Menu: STRATEGY → Options → Captured Signals · Route `/options/captured`*

### What it is

A record of the signals the app wrote down by itself. A credit-spread signal that
scores **58** or more in a regular-session scan is captured (`[scores] capture_min`
in `config/scanner.toml`), and so is each morning's Income Window board. The app then
tracks each one over time, re-pricing it and telling you whether it worked — without
committing to a position. Nothing on the page captures a signal by hand.

### Where the data comes from

| | |
|---|---|
| Service | `options_svc` (:8211), `cache:options:captured`; the tracked section reads `cache:options:tracked` |
| Auto-management | Every **5 minutes** during market hours, if enabled in Settings |
| Tracked structures | Priced every **15 minutes** during market hours, always |
| Storage | `signals.db` |

### Reading the screen

| Column | Meaning |
|---|---|
| **Action** | The recommendation — **HOLD**, take profit, or cut. Green take-profit, red cut, amber hold. |
| **Symbol** / **Strategy** | Underlying and structure. |
| **Style** | What the signal was captured as (e.g. PREMIUM). |
| **Opened** / **Expiry** / **DTE at entry** | When captured, when it expires, and the days to expiry **at capture**. That last figure never moves; read Expiry for the time left. |
| **Entry** | What was taken in at capture: positive for a credit, negative for a debit. |
| **Mark** | What the spread costs to close **now**. |
| **Max loss** | The most the trade can lose. |
| **Open P/L** | The paper result if you had taken it. |
| **Stop** / **Stop rule** / **Target** | The Open P/L, in dollars for the whole position, at which the exit rules close the signal now, and which stop is in force: **Loss stop**, **Break-even** or **Trailing**. The stop rises as the trade gains. A dash means no level of that kind. The time and delta stops fire on time and delta, so no column shows them. |
| **Entry grade** | Quality at capture — **Good** or **Marginal**. It never moves. |

The table opens **newest capture first**; click any column heading to re-sort it.

⚠ **From 2026-09-11 the Income board is captured here too**, tagged **INCOME** in
the type column beside the usual **0DTE** and **SWING** rows. That is tracking
only: the once-daily 30–45 DTE board is written down so the nightly calibration
can eventually say whether those trades work, and **nothing captured as INCOME is
ever opened automatically** — the auto-entry cycle refuses the type outright, so
the Income page's promise that nothing there is traded for you still holds. Two
consequences worth expecting: income rows will show **Marginal** grades almost
without exception (the score was tuned for the short-dated core and this board
runs 50–57 against it, which is exactly what the capture exists to test), and a
cash-secured put row carries **no long strike**, because there isn't one.

⚠ **From 2026-09-16 a symbol holds at most two open captures**, counted across
**0DTE**, **SWING** and **INCOME** together (`[capture] max_open_per_symbol` in
`config/scanner.toml`; 0 turns it off). Before it, the Income board captured every
candidate it offered and stacked seven open SPY call credit spreads in two days:
one bet, seven times over. When a scan offers more than the free slots, the
highest-scoring signals are captured; once a symbol has two open, nothing new is
captured for it until one closes. Because the paper Account enters from these
captures, a symbol whose two slots are held by Income rows can't get a 0-DTE
signal into the Account either. That trade-off was chosen on purpose. The
skipped signals still show on the Option Signals screen and the Income page.

**The footer** sums the session in four figures: signals **opened today** and
**closed today** (counts of captures and of closes, so a signal taken and closed in
the same session appears in both), **P/L today (booked)** — the realized total of
today's closes — and **P/L today (open)**, the unrealized total across every signal
still running, whenever it was captured. Both counts and the booked figure are dated
in **CT**, matching how the database stamps them.

⚠ **Open P/L reads an em dash, not $0.00, until the signals are priced.** The stored
view carries no marks until a reprice runs, so on a cold page every unrealized figure
is unknown rather than zero — reporting that as $0.00 would show a flat book where
there is really no reading at all. An empty book still shows a true $0.00. Hover the
figure to see how many open signals currently carry a live mark; **Reprice now**
prices them all.

**Reprice now** re-prices everything against current chains. **Close signal**, at
the foot of the detail panel, records an exit for the row you clicked.

**Auto-management** (Settings toggle, on by default) takes the profit at +50%, closes a
trade that gives back 10 points of the credit from a best of 25% or more (the profit
trail), defers delta-drift cuts on recoverable trades, and auto-closes on the exit rules
or at expiry. The break-even and trail stops wait out 08:30–08:45 and 14:45–15:00 CT,
when the quotes are wide. Turned off, the recommendations are advisory only and you
close by hand.

### Tracked structures

A second section under the signals, read-only. It holds what the Option Signals screen
builds that is not a credit spread (debit spreads, straddles and strangles,
butterflies and condors, calendars, backspreads) and the Directional tab's
single calls and puts. Each row is written down when a scan finishes during
regular hours and followed until it closes.

**What it is for.** The app has years of results for its credit spreads and none
for these structures. This section is how it gets some: the same trade ideas you
see on Option Signals, followed to a result, so that a year from now the app can say
which kinds are worth your attention.

**What it is not.** A book. None of these rows is in the paper Account or the
Paper Ledger, nothing opens one automatically, and you cannot close one by hand.
They do not count in the footer above, in the Captured score, or against the
two-per-symbol limit. They have their own limits: one open row per symbol in
each of six families (debit spreads, straddles and strangles, butterflies and
condors, calendars, ratio spreads, single calls and puts), and ten open rows per
family across all symbols. A free place goes to the kind with the fewest open
rows first, then to the best score.

**Reading it.** Entry and Now are per share and worded by direction: *5.40 paid*
and *5.60 to sell* is a bought position that has gained 0.20; *1.35 received*
and *1.40 to buy back* is a sold one that has lost 0.05. **Max loss** and **Open
result** are dollars for one contract. **Not capped** means the structure has no
worst case.

**How a row closes**, first rule met: a calendar or diagonal from 14:00 CT on the
day its near leg expires; a loss of twice the credit, for a short straddle,
strangle or call and for an iron butterfly; a gain of half the most it can make
(half the debit paid, for a bought call, put, straddle or strangle); otherwise
expiry. A backspread is always held to expiry.

**Where it is weak.**

- **The closing levels are borrowed.** They are the credit spreads' levels. For a
  long straddle "half the debit" is a reasonable target and nothing more than
  that; nobody has measured it here. Every pricing is stored so a different rule
  can be tried on the same rows.
- **It prices every 15 minutes**, so a target or stop is taken at the first
  pricing after it is crossed, not at the level itself.
- **A result is one contract at the mid price**, with no commission and no
  allowance for the spread between bid and offer. Wide structures (condors,
  butterflies) look better here than they would trade.
- **Calendars can end with no result.** If a calendar has no usable price on the
  afternoon its near leg expires it is counted under **Not valued** and left out
  of every other figure.
- **Return on risk is not comparable across rows marked *Loss not capped*.** Their
  risk is a margin estimate.
- **Few rows, for a long time.** With ten open per family and a quality bar on
  Option Signals, a structure may close a handful of times a month. Read the Closed
  column before reading anything beside it.
- **Ten per family is a cost limit, not a statistical one.** Every open row is
  priced every 15 minutes. Without the limit, one measured session would have
  held about 225 rows open and fetched about 172 option chains each time.

### Why it matters

This is the app's learning loop, and it is the most valuable page for a trader who is
still calibrating. Because every signal over the capture floor is written down — not
just the ones you took — it builds an honest record of whether the scoring actually
predicts outcomes, free of the selection bias in your own trade history.

Compare the **Entry grade** column against realised P/L over a few weeks. If "Good" signals do
not outperform "Marginal" ones, the grading is not adding value for your style, and you
should weight it less.

**Where it is weak.** Captured signals are priced at the mark, with no slippage or
commission. Real fills are worse. The P/L column is an upper bound.

### When to use it

Glance at it during the session for the **Action** column; review the results weekly.

### Related pages

[Option Signals](#option-signals) · [Paper Ledger](#paper-ledger) ·
[Rescue](#rescue) (which reads these positions) · [Settings](#settings).

---

**On the public site** (`live.neuralstrike.co/captured-signals`) this page is shown
to read only: no **Refresh** or **Reprice now**, no **Close signal** or **Expected Move**
in the detail panel, and no stop or target toasts.

## Paper Ledger

*Menu: STRATEGY → Options → Paper Ledger · Route `/options/paper`*

### What it is

Your **hand-kept** practice book. Trades you sent here yourself, with live unrealized
P/L. No real money.

⚠ **It is not entirely hand-kept.** Long options and debit
spreads here **close themselves** on two rules, and a credit spread takes its
profit at +50% of the credit or on the profit trail (see *Automatic exits*
below). No row is ever stopped out at a loss for you, and every row remains
closable by hand at any time.

**This is one of two separate paper books**, and confusing them is the most common
source of "why does this number not match" in the app:

| Book | Page | Who trades it |
|---|---|---|
| **Paper Ledger** | this page | **You** — you open every row. Its profit-taking rules then close it automatically; cutting a loser stays yours |
| **Paper Account** | [Paper Account](#paper-account) | The automated engine |

They are fully isolated. Nothing crosses between them. (The ledger also holds the
app's own tagged rows — the posted *trade ideas*, the daily *SPY condor*, the
*shadow ideas* and the *vetted ideas* — which are kept out of your limits, equity
and exit rules; see *Trade ideas in the ledger* below.)

### Where the data comes from

| | |
|---|---|
| Service | `options_svc` (:8211), `cache:options:paper_trades` |
| New trades | Checked against the risk limits below; the answer is `cache:options:paper_create`, shown as a message on the page that sent the trade |
| Re-pricing | Open trades are re-priced on page load and on the management cycle, during market hours only |
| Live prices | In the regular session, every **3 s** from the option stream (`cache:options:paper_live`, written by `options_svc/ledger_live.py`); the page overlays them on the open rows. Same quote rule and fill model as the hourly price |
| Management cycle | **Hourly, 09:00–14:00 CT** on trading days (the manual paper account's own cadence), plus **Run manage cycle** on [Paper Account](#paper-account). Your own trades' rules are ALSO checked on every live price and close once a rule has held for 10 s (`config/paper.toml [live_marks]`) |
| Expiry settlement | **15:05 CT** on trading days (**12:05 CT** on a half day, which closes at noon): a settle-only pass closes each expired trade at intrinsic value against that day's close. One missed is settled later against the expiration day's daily close, never a later day's price |

### P/L by account

Under the three frames, **P/L by account** totals the ledger: one line each for **My
trades**, **Trade idea**, **SPY condor**, **Shadow idea** and **Vetted idea** (an account with no row
on the ledger has no line), plus a **Total** when more than one is shown.

| Column | What it sums |
|---|---|
| **Realized P/L** | the booked P/L of the closed and expired trades |
| **Open P/L** | the live P/L of the open trades that have a current price |
| **Total P/L** | the two together |
| **Win rate** | the share of closed trades, with a booked P/L, that made money |

An open trade with no live price yet (off-hours, before its first re-price) is
**left out of Open P/L, never counted as zero**; a note under the summary says how
many. Rows cleared by **Delete all closed** are not on the ledger, so they are not
in the summary either.

### Automatic exits

**What closes itself, and what does not:**

| Row | Automatic exits |
|---|---|
| Long option (`LONG_CALL` / `LONG_PUT`) | profit target · time exit · expiry settlement |
| Debit spread (`BULL_CALL` / `BEAR_PUT`) | profit target · time exit · expiry settlement |
| Butterfly / condor (`BUTTERFLY_CALL` / `BUTTERFLY_PUT` / `CONDOR_CALL` / `CONDOR_PUT`) | profit target · expiry settlement — **no time exit** |
| Credit spread (`PCS` / `CCS` / `IC`) | profit target (+50% of the credit) · profit trail · expiry settlement — **no loss, time or delta stop** |

**The profit trail** applies to every row above: once a trade's best profit
reaches 25% of the credit (for a debit trade, of the figure its target is
measured against), it closes if it gives back 10 points from that best. The target and the trail each have a
switch under Settings → Configuration → *Exits & trade management* → *Profit
trail*. The **Stop**, **Stop rule** and **Target** columns show the P/L at which
these rules would close a row now.

**The profit target is +50%, but of two different things**, because a debit
spread and a single long option do not have the same ceiling:

- a **debit spread** has a maximum profit (the width less what you paid), and the
  target is half of *that* — as it is for a **butterfly or condor**;
- a **long option** has no maximum profit at all, so the target is half of **what
  you paid** — the only figure that exists.

On a $2.00 spread over $5 strikes those two rules are **+$150** and **+$100**, so
the distinction is worth knowing rather than a technicality.

**The time exit is 21 days to expiry**, and it fires whether the position is up
or down — the practitioner rule this follows is to be out before the final weeks
either way, because that is where an option's remaining time value bleeds
fastest.

⚠ **A position you opened with 21 days or fewer already left is never time-exited**
— otherwise the rule would close it on the next hourly run, which is worse than
having no rule. Everything the Option Signals screen's **Directional** tab produces is
in that category (it scans 0–4 and 5–15 days out), so those rows are bounded by
their profit target and by expiry, not by the clock rule. The [Strategy
Finder](#strategy-finder) is the page that produces longer-dated debits.

⚠ **Butterflies and condors have no time exit at all** (operator decision,
2026-09-13). The 21-day rule suits a trade that *loses* value to time; a long
butterfly *gains* most of its value in the last two weeks — a 95/100/105 call
butterfly at spot 100 and IV 28% is worth about $1.20 at 30 days and $1.42 at 21, and reaches
its ~$3.10 target only near 3 days out — so the rule would close every such entry
near break-even within days. They ride to the target or to expiry. A butterfly's
body reads `S 2×100C` in the Strikes cell, and its detail panel shows both
breakevens.

**There is no automatic loss stop**, and that is deliberate rather than an
omission: the research this follows (tastylive) closes debit spreads out before
expiry rather than stopping them, having found that a stop on a defined-risk debit
mostly converts recoverable trades into realised losses. Your whole risk is
already the premium you paid. One line in `config/trade_mgmt.toml` turns a
percent-of-premium stop on if you want one.

> ⚠ **How often the rules are checked.** In the regular session they are checked
> on the live prices every few seconds, and a rule must keep saying *close* for
> 10 seconds before the trade is closed, at the live price that triggered it.
> The hourly run (09:00–14:00 CT) checks them again. With *exits on live prices*
> switched off (Settings → Configuration → Paper books → *Live Paper Ledger
> marks*) the six hourly checks are the real resolution: a target reached at
> 09:15 is acted on at 10:00, unless you press **Run manage cycle** on [Paper
> Account](#paper-account). The rules' settings were measured on 5-minute and
> hourly prices, so on live prices a target or a trail fires sooner.

> ⚠ **No results exist yet to judge these levels by.** Nothing in this app has
> ever recorded a closed long option or debit spread, so 50% and 21 days come
> from published practitioner guidance rather than from this book's own history.
> They live in a config file for exactly that reason.

### Risk limits on new trades

**Since 2026-09-15 the ledger can say no.** A trade sent from [Option
Signals](#option-signals) or the [Strategy Finder](#strategy-finder) is checked against
this ledger's **own** open trades before anything is written. Before then it had no
limit at all — the quantity you typed was the quantity booked.

| Limit | Level |
|---|---|
| Per trade | no limit — Settings → Configuration → Paper books can set one |
| Per symbol | **3** open positions and **$1,500** of max loss |
| Per sector | **5** open positions and **$1,500** of max loss — the index products (SPX, SPY, QQQ, NDX, DIA, IWM) count as one group |
| Per expiration | **5** open positions expiring the same day, across every symbol |
| Whole ledger | open max loss at most **20%** of equity — $25,000 plus the realized P/L of closed trades |

The position counts and the 20% limit are the [Paper Account](#paper-account)'s own.
The three dollar limits — per trade, per symbol and per sector — are set separately
for each book (Settings → Configuration → Paper books): the ledger's are **none**
(a per-trade limit of 0 is no limit; it was $750 until 2026-11-23), **$1,500** and
**$1,500**, the Paper Account's **$1,500**, **$1,500** and **$3,000**. The Paper
Account's per-trade figure decides how wide the Option Signals screen builds its spreads,
and — while the ledger has no per-trade limit — how wide the Strategy Finder and
Income Window build theirs; set a ledger figure and those two size against it.

**The Paper trade box previews the same check before you send.** Under the trade's
*Risk $X per contract* it shows one line per limit for the quantity typed — green
when it fits (*Position 2 of 3 in ORCL*), red when it breaks (*ORCL risk would
reach $1,800 of $1,500*), grey when it was not checked (*Not checked: no per-trade
limit*). A red line greys out
**Create** and says *Up to N contracts fit.* (or that no quantity fits), and the
**Contracts** box drops back to the largest quantity that fits when you leave it; 100
is the box's own ceiling. The box opens at the size the live order ticket would (the
most contracts whose max loss is $1,000 or less), or lower when the limits allow
fewer. The preview reads the same limits and the same open
trades the ledger uses, so the two agree — but the book can change before the
trade arrives, so the ledger checks again and its message is the answer. When the
box cannot preview a trade it says so and **Create** stays available: a missing
preview is never a refusal.

**Every click gets an answer while the options service is running**, a second or so
later, on the page you sent it from:

- *Paper ledger: opened 2 × SPY Credit spread — put.*
- *Paper ledger: not opened — ORCL risk would reach $1,800 of $1,500. Up to 1
  contract fits.* **Up to N contracts fit** is the largest size of the same trade that
  clears every limit now; it is left off when not even one does.
- *Paper ledger: not opened — ORCL already holds 3 of 3 positions.*

⚠ **Three things that follow from the rules:**

- **Delete all closed moves the 20% limit**, because equity is built from the
  realized P/L of closed trades and deleting them deletes that history.
- **One $1,500 trade fills its symbol and its sector**: with no per-trade limit,
  the per-symbol and per-sector risk limits ($1,500 each) are what bound one trade.
- **An old open row whose max loss cannot be read counts $0** toward the dollar
  limits, though it still counts toward the position limits.

### Trade ideas in the ledger

**Since 2026-10-20 the ledger also holds a third kind of row: the app's own trade
ideas.** The trade idea that goes to Discord, Telegram and the public site is booked
here when it is posted (while **Book the posted ideas** is on, under Settings →
Configuration → *Trade ideas in the Paper Ledger*), so the ideas are scored by the same
books as every trade you place. The row carries a **Trade idea** tag beside the symbol,
and it sits in its own **Trade ideas** frame, under your own trades and above the
**Shadow ideas** frame, which also holds the **Vetted idea** rows (the hourly idea with the market checked, never posted).

| | A row you sent | A trade-idea row |
|---|---|---|
| Who opens it | You | The posting of the idea, at the size a live order of it opens at (the most contracts whose max loss is $1,000 or less; 1 when one risks more) |
| Risk limits above | Checked before it is written | **Not applied** — it always books |
| Counts toward the limits and equity | Yes | **No** |
| Exits | The rules under *Automatic exits*, on live prices and hourly | Its own: **stop, target, profit trail or expiry**, checked every 5 minutes |
| Marks | Live in the regular session; on **Refresh** and the hourly cycle otherwise | Every 5 minutes in the regular session, from real option quotes (the page also shows a live price between them) |
| **Delete all closed** | Removes it | **Hides it from this page and keeps it on file**, for the weekly review and the EOD Report |
| EOD Report | *Manual paper* book, the *Paper Trades* table and the *Paper trades* tile | Its own *Trade ideas* book and section |
| Symbol dossier | Listed as held while open | Never listed |

**Why it is exempt from the limits.** The limits decide what *you* may send to paper.
An idea is a posted call being measured, and one the limits would have refused is
exactly what a fair scorecard must still include.

**What closes it.** The first of: the **stop** (checked first when one mark satisfies
both), the **target**, the **profit trail** (shown as *Trailing stop* in the weekly
review and the EOD Report), or **expiry** at the legs' intrinsic value in the 15:05 CT
settlement pass (12:05 CT on a half day). The levels are the ones the public site shows for that idea; a debit
idea the exit rules give no stop is stopped at 60% of the debit paid. A stop or target
closes at the value of the mark that crossed it, and the opening price already carries
the round-trip commission, so closing adds none. Pressing **Close trade** by hand is recorded
as **MANUAL**.

**The three other tagged rows** are booked and followed the same way, and none
is ever posted or held to the limits. The **SPY condor** is one 0-DTE iron
condor booked every trading morning at 08:45 CT (short strikes nearest 0.15
delta, $5 wings), stopped when its loss reaches twice the credit and otherwise
held to the close; it sits in the **Trades** frame. A **Shadow idea** is a new
candidate graded Strong, booked after a scan to test posting on quality instead
of on the clock. A **Vetted idea** is the pick left after the hourly idea's
candidates are checked against the market, booked only when it differs from the
idea that was posted. Both sit in the **Shadow ideas** frame.

**The worst point.** Each mark that is lower than any before it is kept as the row's
*worst point* (dollars per contract); the closing value counts too, a hand close
included. It is what lets the weekly review tell a target
that was reached cleanly from one that first went most of the way to the stop.

⚠ Turning **Book the posted ideas** off stops new bookings only; ideas already open
keep being marked and closed. Deleting one idea row by hand removes it from the weekly
review too. Reading across pages: the [EOD Report](#eod-report) tallies these rows in a
book of their own (its *Paper Trades* table and *Paper trades* tile are yours only) and
its **Weekly idea review** summarises them; the Symbol dossier never lists one as held.

### Sending a trade to the real account

**Any row can become a real order.** Every Trade detail panel (here, and on Option
Signals, the Strategy Finder, Captured Signals and the Calculator) has a **Send Live Order** button
(and a banner offers the same when an idea is booked), which opens the order ticket as
a window over the page, with the trade still behind it (the same ticket is a page at
`/send-order`). It works for a single option, a vertical, an iron condor, a straddle, a
strangle, a butterfly, a condor, a calendar, a diagonal and other all-option
combinations; not for shares, a sold call with no bought call to cover it, or /ES and
/NQ. It shows only while live orders are on (it ships off; the switch is set by hand in
`config/local/live_orders.toml`, and **Settings → Configuration → Live orders** shows it).
An idea row's ticket reads the idea from the Ledger; any other row's ticket carries its
legs, which the service checks again and prices itself.

| | Copy ThinkorSwim order | Send Live Order |
|---|---|---|
| What it does | Puts paste text on the clipboard | Sends the order to your Schwab account |
| Who checks it | You, in ThinkorSwim's ticket | Schwab's own order check (Preview), then you |
| Size and account | One lot; you change it in ThinkorSwim | Typed on the page; the account by its name |
| Exits | In the paste, linked to the opening order | Not sent: the order opens the trade only. After the fill, an *Order filled* window gives the stop and take-profit priced off the fill, to copy into ThinkorSwim |
| When | Any time | The regular session only, after the day's authenticator code |

**Why the size opens where it does.** The Contracts box opens at the most contracts whose
loss is at most $1,000, the size the operator chose as a normal order; one contract that
risks more opens at 1. Typing more is allowed and shown in the warning colour, up to the
hard ceilings of 50 contracts and $5,000.

⚠ The Paper Ledger row is the idea's scorecard, not your position: sending the order does
not change the row, and the row keeps being marked and closed by its own rules whatever
happens to the real order. A real order is managed in ThinkorSwim, with two
exceptions: while the opening order is still working the ticket (and **Today's Live
Orders**, at `/live-orders`) can cancel it, and that page lists every order sent
today with Schwab's status. Once it fills, its exits are entered, changed and
cancelled in ThinkorSwim.

**Why the exits wait for the fill (2026-12-19).** A target priced off the limit is
priced off a number the trade may not open at; a better fill leaves it wider than
the rule means. So the ticket sends the opening order alone, the app watches it
(every 5 seconds, ticket open or not), and when it fills every page shows an
**Order filled** banner and opens the **Exit orders** window: the take-profit and
the stop, priced off the fill with the *ThinkorSwim order* percentages, each behind
a Copy button. The Portfolio page is rebuilt at the same moment, and its **Exits**
button stays on the trade's row until a stop and a take-profit are both working at
Schwab. The two pasted orders are not linked: link them in ThinkorSwim.

### Reading the screen

Three frames, one table each, top to bottom: **Trades** (your own and the SPY
condor), **Trade ideas** and **Shadow ideas**; a frame with no rows is not shown.
Under them sits **P/L by account**, and the one detail panel is at the right.

Columns: **Symbol · Strategy · Strikes · Expiry · Contracts · Entry · Max loss ·
P/L · Stop · Stop rule · Target · Status · Opened**, newest first. **Entry** is the
credit taken in, and a debit paid shows as a negative number. P/L shows realized for closed trades and live unrealized for open
ones, coloured green or red.

**Buttons:** **Refresh** and **Delete all closed** in the header. The selected
trade's own buttons are at the foot of the detail panel, and show only while a
row is selected: **Delete** · **Expected Move** · **Analyze** · **Close trade**
(records an exit).

**Analyze** opens a dialog with a verdict, a written rationale, and the metrics behind
it — unrealized P/L and percentage, current price, DTE, target and breakeven. Clicking a
row updates the detail panel silently instead.

> In the detail panel, the speedometer falls back to **probability of profit** for paper
> trades, because a hand-entered trade has no stored composite score.

### Why it matters

The gap between "this looks like a good trade" and "I would have held this through a 40%
drawdown" is where most options traders actually lose money. A ledger you maintain by
hand closes that gap at no cost.

### When to use it

Whenever you would have taken a trade but did not.

### Related pages

[Paper Account](#paper-account) · [Captured Signals](#captured-signals) ·
[Rescue](#rescue) · [EOD Report](#eod-report).

---

**On the public site** (`live.neuralstrike.co/paper-ledger`) the Ledger is shown to
read only: no **Refresh**, **Delete all closed**, **Delete**, **Expected Move**,
**Analyze** or **Close trade**. A row click opens its detail and asks for no live
analysis. The **P/L by account** table names the books (My trades, Trade idea, SPY
condor, Shadow idea, Vetted idea), never a brokerage account. The Paper Account is not published.

## Paper Account

*Menu: STRATEGY → Options → Paper Account · Route `/options/portfolio`*

### What it is

The account behind the **automated** paper-trading engine — the one that opens and
closes positions on its own from captured signals. Distinct from the hand-kept
[Paper Ledger](#paper-ledger).

### Where the data comes from

| | |
|---|---|
| Service | `options_svc` (:8211), `cache:options:paper_account` |
| Automatic cycle | **Hourly at the top of the hour, 09:00–14:00 CT**, trading days only. There is no 15:00 run. |
| Manual | **Run entry cycle** and **Run manage cycle** fire immediately. |

### Reading the screen

**Cards:** Equity · Cash · **BP Reserved** (buying power held against open positions) ·
Session P/L · Total P/L · Open (the count) · Engine (RUNNING or HALTED).

**Two lines under the cards:** the book's track record, and its **net Greeks**:
theta in dollars a day, and which way the book leans in delta and vega. The delta
is a direction, not a hedge ratio, because it adds positions in different
symbols. The line is blank until something is priced.

**Open positions:** ID · Symbol · Strategy · Strikes · Expiry · Contracts · **Entry**
(the credit collected; a debit paid is negative) · **Mark** (cost to close now) ·
**Open P/L** · **Stop** · **Stop rule** · **Target** · Status. A position
[Rescue](#rescue) has flagged has its symbol marked.

> Read Entry against Mark. A credit spread is profitable when Mark is *below* the
> credit collected — you sold high and can buy back lower.

**Stop, Stop rule and Target** are the P/L, in dollars for the whole position, at
which the rules would close it now. **Stop rule** names the stop in force (Loss
stop, Break-even, Trailing), and the stop rises as the trade gains: once the best
profit reaches 25% of the credit, the position closes if it gives back 10 points
of the credit from that best (the **profit trail**). A dash means no level. The
time and delta stops fire on time and delta, so no column shows them.

**Fills log (last 100):** every simulated fill — order id, time, side
(`SELL_TO_OPEN` / `BUY_TO_CLOSE`), symbol, qty, type (`NET_CREDIT` / `NET_DEBIT`), fill
price, status and reason.

**Buttons:** **Reset** (sets a new starting balance), **Refresh**, **Run entry
cycle** and **Run manage cycle**.

**Analytics**, at the foot: the realized equity curve with each day's P/L, and
how far trades ran for and against before closing.

### What the engine will refuse

Eight limits. The first seven each refuse a single trade; the last
stops the day.

| Limit | Default | Refuses |
|---|---|---|
| Risk per trade | $1,500 | A spread whose single contract already exceeds the cap |
| **Positions in one symbol** | **3** | A fourth open position in the same underlying |
| **Risk in one symbol** | **$1,500** | An entry that would push one name's summed max loss past the cap |
| **Positions in one sector** | **5** | A sixth open position in the same sector; the index products (SPX, SPY, QQQ, NDX, DIA, IWM) count as one group |
| **Risk in one sector** | **$3,000** | An entry that would push one sector's summed max loss past the cap |
| **Positions in one expiry** | **5** | A sixth open position sharing an expiration date, *across all names* |
| **Open risk across the book** | **20%** of the session's starting equity | An entry that would push the whole book's open max loss past that share |
| Session drawdown | $2,500 | Halts the account for the day |

The six concentration limits (the bold rows) were added from 2026-09-09. Before them the engine had
nothing between "one trade" and "the whole account", and a book could be entirely one
name while clearing both ends — which is what happened: fourteen open positions, all
ORCL, all expiring the same Friday, over an earnings report scheduled the day before.

The expiry limit counts **across symbols on purpose**. Five positions expiring the same
Friday is a bet on one date even when no single name is over its own cap.

The three dollar limits (per trade, per symbol, per sector) are under Settings →
Configuration → *Paper books*; the position counts, the 20% and the drawdown
live in `options-scanner/config_paper.py`. Either way, restart `options_svc`.

### Why it matters

This is the app's mechanical baseline. The engine applies the same rules every time
without hesitation, fear or improvisation — so comparing it against your hand-kept
ledger tells you something specific: whether your discretion **adds** value over the
rules, or subtracts it. That is an uncomfortable comparison and a genuinely useful one.

The fills log is also the best available audit trail when a position behaves unexpectedly.

### Caveats and gotchas

- The automatic cycle is **hourly**, not continuous — a target hit at 09:15 is acted on
  at the 10:00 run unless you press **Run manage cycle**.
- **Reset wipes the book.** There is no undo.
- ⚠ **A concentration refusal leaves no row on this screen.** The risk-per-trade and
  buying-power refusals appear in the fills log as `REJECTED`; the six concentration
  limits do not — they skip the signal silently and log to the service journal
  (`SKIPPED <symbol> <reason> (concentration cap)`). That is deliberate: the condition
  is *temporary*, and a rejected order row would blacklist the signal permanently, so a
  name that freed up an hour later could never be entered. The visible symptom is a
  high-scoring captured signal that simply never opens. Check
  `journalctl --user -u trading-prod-options_svc | grep concentration` before assuming
  the engine is stuck.
- ⚠ **An Income position has its own exit rules, and they are deliberately one-sided.**
  A cash-secured put or covered call opened from the Income board is priced and marked
  like any other position, and it closes automatically on either of two rules: **+50% of
  the credit**, or **21 days to expiry while it is in profit**. It has **no money, delta
  or time stop**, so a losing one rides to expiry, assignment or call-away. All of that
  is deliberate — a covered call losing twice its credit is simply the stock rallying,
  and a short put's stops would fire exactly when assignment, which is the point of the
  wheel, becomes likely. The 21-day rule only ever ends a *winner* early: closing a
  losing position there would be the time stop this structure does not have. A position
  closed that way shows an exit reason of `MANAGE_DTE`. The rules live in
  `config/trade_mgmt.toml` under `[structures.SHORT_PUT]` and
  `[structures.COVERED_CALL]` — edit and restart the options service. Before
  2026-09-11 these positions were not even marked.
- ⚠ **A covered call's unrealized figure covers the option only.** Nothing here prices a
  bare share, so the shares' gain or loss is not in it. Read it as what buying the call
  back would cost.

### Related pages

[Paper Ledger](#paper-ledger) · [Captured Signals](#captured-signals) (the entry source)
· [EOD Report](#eod-report).

---

## Shares

*Menu: STRATEGY → Options → Shares · Route `/options/shares`*

### What it is

The **equity inventory** of the paper account — the stock it owns, lot by lot. It is a
second reader of the same account [Paper Account](#paper-account) shows, not a separate
book: options live on that page, shares live here.

Shares get into the book one way in normal operation. A **cash-secured put** that
finishes in the money is exercised against you at expiration, and the engine converts
it into 100 shares per contract at the strike, debiting the cash it had already
reserved. That is the whole point of selling one, and it is what makes a covered call
possible afterwards.

### Where the data comes from

| | |
|---|---|
| Service | `options_svc` (:8211) → `cache:options:paper_account` |
| Trigger | Republished on every paper-account refresh — the hourly entry/manage cycle and every manual paper action |
| Store | `equity_lots` in the manual paper account database |

### Reading the screen

**The columns:** Symbol · Shares · Cost basis $/share · Cost $ · Mark (not tracked) ·
Unrealized $ · How acquired · Held since · Covering call.

**How acquired** carries the lot's provenance, and it is not decoration:

| Value | Means |
|---|---|
| **Assigned** | A short put was exercised against you. Cost basis is the strike you sold, not the market price when the shares arrived. |
| **Bought** | The lot was entered by hand. |
| **—** | The lot records no source. Unknown, not "bought". |

**Covering call** is the call currently written against that symbol, shown as strike and
expiry with a contract count when it exceeds one. Blank means the shares are uncovered.

### Why it matters

An assigned lot is the point where an options position quietly becomes a stock position,
and the two are managed completely differently — the option had defined risk and an
expiry, the stock has neither. A screen that shows only the option book makes that
transition invisible, which is exactly when it goes unmanaged.

The provenance column is what makes the cost basis readable. A basis of 195 on a lot
*bought* at 195 says the market was there; the same basis on an *assigned* lot says only
that 195 is the strike you chose to sell, and the shares may have been worth
considerably less on arrival.

### Caveats and gotchas

- **There is no live mark, and the page says so.** Nothing in this application re-prices
  a bare equity symbol, so **Mark** and **Unrealized** render an em-dash on every row.
  That is honest rather than useful: the alternative was to print the cost basis in a
  column labelled Mark, or a 0.00 unrealized, both of which would read as measurements.
  Price the shares in your broker or on [Macro Board](#macro-board).
- **Coverage is recorded per symbol, not per lot.** The paper book stores no link from a
  covered call back to the specific lot it was written against, so one open call shows on
  every lot of that symbol. With two lots of one name and one call written, the screen
  cannot tell you which hundred shares are covered — because the book does not know.
- A call **credit spread** on a symbol you hold is not a covering call and is
  deliberately not matched. Reporting it as one would say the shares are protected when
  they are not.
- Nothing here is an action. Lots are created and closed by the engine's settlement pass.

### When to use it

Before writing a covered call, to see what you actually hold and at what basis; and
after any expiry day on which you had short puts near the money, to see whether one was
assigned. [Income](#income-window) screens calls against these lots automatically, never below
their cost basis.

### Related pages

[Paper Account](#paper-account) · [Income](#income-window) · [Paper Ledger](#paper-ledger).

---

**On the public site** (`live.neuralstrike.co/shares`) this page is shown as it is
here: it has no controls to leave out.

## Rescue

*Menu: STRATEGY → Options → Rescue · Route `/options/rescue`*

### What it is

Damage control. It finds positions that have gone against you — credit spreads, and the
Income board's cash-secured puts and covered calls — and offers a ranked menu of ways to
fix them, each costed including commissions.

### Where the data comes from

| | |
|---|---|
| Service | `options_svc` (:8211), `cache:options:rescue`, `:rescue_summary` |
| Positions | Read from the captured/paper books |
| Commissions | `config/commissions.toml` — the real Schwab rates, folded into every candidate |

### Reading the screen

**At-Risk Board:**

| Column | Meaning |
|---|---|
| **Symbol** / **Strategy** / **Strikes** / **Expiry** | The position. |
| **Short delta** | The short strike's delta — the closest thing to a live probability that it finishes in the money. Rising delta is the warning. |
| **Open P/L** | Current unrealized result. |
| **Heat** | A 0–100 danger score. Green is calm, red is danger. |
| **Risk state** | **tested** (price has reached the short strike) or **critical**. |

**Click a row** for ranked repair candidates — **close** or **partial close**,
**narrow**, **convert** to an iron condor or iron butterfly, **roll** (out in
time to up to three later expiries, down or up in strike by one or two widths, or
both), and **leg out** — each showing its gross cash, commission and net, and the
resulting risk profile. A card that raises the trade's worst case carries a
*Raises the worst case* tag.

**Apply** dispatches a simulated adjustment, behind a **stale-price guard**: if the
market has moved since the candidate was priced, the app refuses rather than applying at
a price that no longer exists, and the headline reads *Nothing applied — prices
moved*. What is applied is the service's own candidate from the menu it
published, re-priced at that moment; the page only says which card you pressed.
A card the app will not execute (an iron condor's rolls, leg out, a broken-wing
butterfly, inverted, a futures hedge) reads *Manual — you place this one
yourself* where the button would be.

**Ad-hoc Trade** lets you evaluate a position you enter manually rather than one from
the books. Loading a symbol there lists **every expiration the symbol has**, not just the
next couple of months (from 2026-09-20) — a repair is usually a roll *out in time*, so the
expiry you want is often past the old window. The strikes for the nearest two expirations
arrive with the load and the rest are fetched when you pick one, which takes a second;
the line under the form says how many are here so far. That is also why it is a list and
not a single fetch: one request for a whole SPY or SPX chain times out.

**A cash-secured put or covered call gets a different menu** (from 2026-09-11): buy to
close, roll away and out for a credit — down for a put, up for a call — buy a
further-OTM option to define the risk on a put, and **let it assign** / **let the shares
go**, which is the choice of doing nothing and taking the stock. That last row has no
economics on purpose: it is the wheel's plan, and the reason these positions carry no
delta or time stop. ⚠ **Every row on that menu is advisory — there is no Apply button**,
because the apply path is written for two-leg spreads. Read it, then act in the Paper
Account or Income board yourself. Before this the whole menu for one of these positions
was a single "Close now" row.

### Why it matters

Repairing a losing spread is where most of the damage in premium selling happens.
Rolling for a *debit* to avoid realising a loss converts a small defined loss into a
larger one, and it is the single most common way credit sellers blow up an account.

The reason this page is worth using is that **it costs every candidate including
commissions and shows the new risk**. A roll that looks like a rescue frequently is not,
and seeing the number is what stops you taking it. Sometimes "close" ranks highest, and
that is the page working correctly.

**Where it is weak.** Candidates are priced at the mark. Adjustments are multi-leg and
real fills on multi-leg orders are meaningfully worse than the mark, so the true cost is
higher than shown.

> **Δ short is the number to watch.** As a rough guide, a short strike delta above about
> 0.30 on a spread you sold at 0.15 means the trade has roughly doubled its risk of
> finishing in the money. That is usually the moment to act, not when the P/L column
> turns red.

### When to use it

Check it once a day while you hold credit spreads, and immediately after any large move
in a symbol you are short premium in.

### Related pages

[Captured Signals](#captured-signals) · [Paper Ledger](#paper-ledger) ·
[Simulator](#simulator) (to model a repair before applying it).

---

## Opening Scalp

*Menu: STRATEGY → Opening Scalp · Route `/options/scalp`*

### What it is

A morning read, not a signal. At **08:36 CT** on each trading day — after the first
five minutes of the session — the app shows, for `SPX`, SPY, QQQ and the two
futures `/ES` and `/NQ`, which way the
open went, how many of your premarket inputs agree with it, and how often each of
four same-day (0DTE) scalps has worked on past mornings that looked like this one.
There are no trade buttons: you read it and decide.

`/ES` and `/NQ` are called on their own same-day options: `/ES` reads the inputs
`SPX` reads and `/NQ` the ones QQQ reads. Their option chains come from the
tastytrade feed (Settings → Configuration → *Market-data feeds*).

**What the study found.** Measured on the stored days, neither the opening five
minutes nor the last fifteen say anything usable about the next hour: buying
with the move and buying against it win about equally often, and no bucket has
passed the declared test at every volatility setting. So "No measured edge" is
the expected answer, and the page is a daily record of that, not a method shown
to make money.

### Where the data comes from

| | |
|---|---|
| Service | `options_svc` (:8211), `cache:options:scalp` |
| Cadence | The morning call is built once at **08:36 CT** (`[slots.scalp]`). A new 15-minute call is made at **08:51, 09:06 ... 13:51 CT** (21 slots, `[intraday]`; they sit at :06, :21, :36 and :51, after the auto-scan's fetch burst). Every evening at 16:20 CT (`[slots.scalp_bars]`) the day's bars are added, the studies are rebuilt over them, and both kinds of call are graded. Every **Saturday at 08:00 CT** (`[slots.scalp_prob]`) the weights of the chance of target are refitted |
| Tunables | `config/scalp.toml` — the target and stop, the time stop, strikes, buckets, minimum samples; for the 15-minute calls `[intraday]` (slots, grace, flat band, breadth, VWAP gap, the edge margin, the three blocks) and `[confirm]` (look-back, margins, cut points, per-source weights) and `[prob]` / `[prob.priors]` / `[prob.prior_sd]` (the chance of target: indicator lengths, bar sizes, the assumed starting weights and how tightly each is held, the honesty test's weeks and margin, the refit weekday, whether it is shown) |
| Refresh | The **Refresh** button enqueues `scalp_refresh` on `cmd:options`. A call already published today is kept as published, and no new 08:36 call is built after 09:35 CT. For the 15-minute calls it fills in only the slot whose five-minute window is open, and otherwise just puts today's published slots back: it never makes an off-slot call |
| Grading | Each night after the study rebuild (16:20 CT, `[slots.scalp_bars]`) every published call is graded into `grades` (the 08:36 calls) and `intraday_grades` (the 15-minute calls); the **Scorecard** reads the last `[study] scorecard_days` (20) graded days |
| Retention | A published call is kept for grading; the page shows the last call when the market is closed. The bar store (`scalp.db`) is kept forever and backed up: it holds price history Schwab no longer serves |

### Reading the screen

**Start with the table at the top: one row per symbol.** It answers "what is each
symbol doing now?" without scrolling: the direction of the latest call (the 15-minute
call from 08:51, the 08:36 call before that), the trade that goes with the call, its
**chance of target** and how often it usually wins, the room to the dealers' wall, and
a round icon for every call since the open, oldest on the left: green with an up arrow,
red with a down arrow, orange with a right arrow for no signal, ringed for a call with a
measured edge, and all grey after the close. The line above
it names the call shown, counts down to the next one and says whether any symbol has a
measured edge. Green leans up and red leans down; the chance's own number is coloured
only when it has beaten the usual rate on unseen days. A row whose call is no longer
current keeps its words and is drawn without colour; earlier calls today keep theirs, as
the day's record. Words an icon stands for are on the icon: hover it.

**The detail sits below, closed until you open it**: a section per symbol holding its
15-minute call, **what moved its chance** and its 08:36 call (the most recent first),
then Today's calls, the Context (headlines, flow alerts and the report) and the
Scorecard. A section you open stays open
when the page repaints.

**The 08:36 call is a card in each symbol's section.** Its header says **Opened up** or **Opened down** (a flat
open names no direction and gets no call) and whether it is today's call or an
earlier day's — on a closed day or before 08:36 the page keeps the last call on
screen and labels its day, so yesterday's call is never read as today's. A line at
the top says when the next call is due, or that the last refresh failed.

**The headline is usually "No measured edge".** That is the honest, common answer,
not an error: the study almost never finds a bucket that beats its usual rate by
more than chance. Then the table shows only each trade's **usual win rate** — how
often it has won over all past mornings.

**The four trades** are named by that morning's contract. After an up open: **Long
call** and **Put credit spread** are *with* the move, **Long put** and **Call
credit spread** *against* it; a down open mirrors this. A **win** is the trade
reaching +50% before −50% of its entry price inside 60 minutes. The win rates are
always **modelled** (priced from the volatility index, with the target and stop
measured along the real five-minute bars). The 08:36 chain sets only the **Entry**
column, from its live quote where it quoted the strike (the row says **live quote**,
else **modelled**), and the volatility the **Underlying move** distances are worked at
(its at-the-money volatility, else the volatility index).

**Columns.** Trade · **Usual win rate** · **Chance of target** (the fitted chance, below) ·
**This morning's rate** (the win rate on
past mornings in the same agreement bucket, with its 95% interval underneath) ·
**Samples** (bucket / all) · **Strikes** · **Entry** (a debit for a long option, a
credit for a spread) · **Underlying move** (the points the underlying must travel to
reach the target and the stop).

**Marks.** **Measured edge** (green) appears on at most one row, and only when that
bucket's rate is reliably *better* than usual — its rate, interval and sample count
are then in the headline. **Caution: measured to lose more often than usual** (amber)
marks a bucket reliably *worse* than usual; it is a reason to stay out, never a
reason to take the opposite side. A row with neither mark is never a recommendation.

**Morning inputs.** The overnight futures (Asia, Europe, the gap, the position in
the overnight range), the sector ETFs, the volatility index, and how the opening bar
closed and whether it broke the premarket range. Each reads **Agrees**,
**Disagrees**, **No side taken (dead zone)** or **Absent**; an absent input is never
counted as a disagreement. The opening range against its usual size is shown for
information only. The share of inputs that agreed sorts the morning into a low, mid
or high bucket.

**Context: headlines, flow alerts and the report.** The report link, index headlines and
today's flow alerts on these symbols are shown for context only. The headlines and the
report link are in neither the rates nor the chance of target; the flow-alert list is
not fed in either, but the chance has a flow factor of its own, built from its own
windowed count of bullish and bearish alerts before the call.

**Scorecard.** The last section is the graded record, per symbol, over the last 20
graded days (`scorecard_days`), republished into the view as soon as the night's
grading is done. Grading uses only the call **as published** — its strikes, entry,
highlight/avoid marks and its rules (target, stop, time stop, minimum premium and
volatility multiplier) are frozen at 08:36 — and walks every one of
the four trades along that day's five-minute bars, the highlighted or not. A trade that
has not had all of its 60 minutes of bars is left for the next night. Three parts:

- **Edge calls** — on the days a trade was highlighted, how often it won, beside the
  average usual rate it was shown with. With no highlighted day it says so instead of
  printing a rate.
- **Cautions** — each time a trade was marked to avoid, whether it still won, beside its
  usual rate. This is the check on the one signal the study found: a caution is working
  when the win rate is below the usual one.
- **The table** — all four trades: days, won, lost, timed out, and win rate **by the
  model** (priced from the volatility index, as the study does) and **by the live
  chain** (the same walk at the volatility implied by the 08:36 chain's quote for the
  contract bought, or the short leg of a spread; a dash where no chain was captured).

Both are modelled results, not fills, and a few days is a small sample. A call made on a
shortened session (a half day) is not graded, because the model's settlement time would
be wrong there. A grade is written once and never recomputed. The nightly
grading also records, per day, the chain's at-the-money volatility against the morning's
volatility reading; the study report (`tools/scalp_study_report.py`) prints the median
of that ratio per symbol as its **Volatility calibration**.

**Walk-forward tested** is the edge test, not the rates on screen. The usual rate and
the bucket's rate are counted over every stored morning. Whether a bucket **beats** its
usual rate is decided walk-forward: each past day is scored only from the days before
it, so a **Measured edge** or a **Caution** is what the method would have said at the
time, not a fit to the whole history. A bucket needs at least `[study] min_samples`
(20) scored mornings before it can be marked either way.

### The 15-minute calls

**What they are for.** The 08:36 card answers one question about one entry. If you scalp
all morning and into the afternoon, the same question comes up every quarter hour; from
**08:51 to 13:51 CT** the page answers it again at each slot, for the same five
symbols, as a **new call for a trade entered at that moment**. The last entry (13:51)
runs out by 14:51, before the close. On a **half day** (the day after Thanksgiving and
Christmas Eve close at 12:00 CT; the dates are a setting) no call is made whose hour
would pass the early close, so the last call is 10:51.

**What a call is made of.**
- **The move.** The direction is the symbol's own move over the **last 15 minutes**
  (three 5-minute bars). A move smaller than the flat band (0.03%) is flat and gets no
  call. The call is entered on the last bar that has fully closed (the 08:51 call enters
  on the 08:50 price), so it never uses a price from the future.
- **Six inputs that agree or disagree**, each read over the last 15 minutes except the
  first two: the move since the open, the side of the day's VWAP (the volume-weighted
  average price; SPX reads SPY's, because an index prints no volume), the **breadth**
  of the ten big names (how many of those that moved went the same way), the futures,
  the volatility index (inverted: a falling VIX agrees with up) and the symbol's sector
  funds. A missing input is absent, never a disagreement. The share that agree sorts the
  call into **low / mid / high**, as at 08:36.
- **The four trades and their rates**, exactly as the morning card, but the sample is
  **days**, and the rate is for the call's time **block**: **morning** (08:51 to 09:51),
  **midday** (10:06 to 12:21) or **afternoon** (12:36 to 13:51). Rates are over every
  stored day; the edge test is walk-forward. An intraday bucket must also beat the usual
  rate by a **margin** (0.005 in the Brier score, roughly a 7-point difference in win
  rate) at every volatility assumption. The margin was fixed before any real result was
  read, because on random data without it a handful of buckets "win" by luck.

**The confirmation reading: what it is and what it is not.** It is no longer drawn on
the page (the chance of target, below, reads the same four sources as numbers), but it is
still worked out and recorded at every slot, so the history exists. A word (**Confirms**,
**Mixed**, **Contradicts**) from four sources, each relative to the call's direction:
- **Options flow** — the bullish minus bearish alerts of the last 30 minutes on the
  symbol and the big ten. An unusual-activity or big-delta alert counts only when most of
  its labelled volume was bought (a call) or sold (a put); the estimate is the app's own
  and is described under Flow Alerts. Needs a lead of 2 alerts.
- **Net premium** — whether call premium or put premium leads in the symbol's latest
  Net Premium reading, as a *level* (never the change between two readings; the stored
  premium moves with the option's price).
- **Dealer positioning** — the dealer read (below).
- **Market sentiment** — the sentiment dashboard's trend state; it counts for half as
  much by design (a minor voice), and a "lack of" state or a neutral one gives no side.

The word needs at least **two** sources with a reading ("3 of 4 sources" when three gave
one). One source alone gives no word, and a flow list left from an earlier day is no
reading, not a quiet tape.

The word **does not move a rate, a highlight, a price or the chance of target**. It
exists because flow, net premium and walls have only about five sessions of history in
the live store, too little to test on their own; the app **records every source at every
slot**, and those recorded sources (not the word) are what the chance of target's
weights are fitted from. The Scorecard still splits wins by the word, as a first look.

**The dealer read** (walls and net premium leading) in two parts. *Room:* the
distance from the call's own entry price to the wall on the trade's side (call wall for
up, put wall for down), against the move the long trade needs to reach its target. Room at least that big
agrees; a wall inside the target disagrees. *Breadth:* how many of the ten big names
have the same room in percent of their own price; most of them agrees. When the symbol's
own room and the breadth point opposite ways the read is neutral. The confirmation word
does not score the gamma flip (it is in the record); the chance of target does read it,
as a factor of its own. A wall is **untrusted** when net GEX is zero or missing
(Schwab sent no Greeks): that is *no reading*, never "no room".

**When to use it.** Read the latest card for the move and the usual rates; read the
dealer line for the nearest wall; read the chance of target beside the usual rate, and
open **what moved the chance** to see which factors are carrying it and which are only
assumed. Use **Today's calls** to see how the morning has been flowing. Open
**Dealer Positioning** for the full picture behind the wall line.

**The Scorecard's intraday part** is per symbol and per block: the highlighted calls'
hit rate against the base rate, the cautions, and the long-with-the-move trade's win rate
split by the recorded confirmation word, each beside the **days** it rests on. A "days"
count is distinct days, not calls (a day holds several calls over one tape), so a handful
of days means very little. The split is an informal first look at the word.

**Freshness.** A call is current until the next slot or until its own hour is up. After
that it reads **Last call ... past** or **... over** and is drawn muted; the 13:51 call
says it is the final call of the day; a list from an earlier day names its date. The page
rechecks the clock every 30 seconds.

### The chance of target

**What it is for.** The usual win rate answers "how often has this trade won?" and the
bucket answers "how often on mornings that looked like this?", both from price alone. The
chance of target answers a third question for the call in front of you: **given everything
the app can read right now, how likely is this trade to win?** It is one figure per trade,
shown in a **Chance of target** column beside the usual win rate on the 08:36 and
15-minute cards and in the top table for the trade the row names, and "Chance 47.12%" per
symbol in Today's calls. It does not replace the bucket study, its **Measured edge** or
**Caution** marks, or the usual rate.

**What goes into it.** Each factor is measured for the call's direction (positive agrees):
- *Price*: the inputs the call already shows (the move since the open, side of VWAP,
  futures, the volatility index, the sector funds, the big ten's breadth; the morning's own
  inputs at 08:36).
- *Moving-average slope*: the change over the last 3 bars of a 20-bar exponential moving
  average, on **5-minute** bars (the main one), **15-minute** bars and **hourly** bars.
- *Momentum*: RSI over 14 bars on the same three bar sizes, as the distance from 50.
- *Dealer read*: room to the wall in the call's direction against the points the trade
  needs, the share of the big ten with that room, and which side of the gamma flip the
  price is on.
- *Net premium*, *options flow* and *market sentiment*, as the confirmation reads them.
- *Time of day*, on the 15-minute calls only: morning, midday or afternoon.
- *Dealer gamma*, on the midday and afternoon calls only: whether the dealers' net gamma is
  negative or positive. It is the one factor that does not depend on the call's direction.
  In a study of past calls the long trades, up or down, won more often on negative gamma at
  those hours, which fits price travelling further. That is a gap in win rate, not a profit.

The 15-minute and hourly bars are built from the 5-minute bars of the regular session,
only complete bars count, and the averages run on across previous sessions, so an
hourly reading at 08:51 is mostly yesterday's, as it would be on an hourly chart.

**Weights, assumed and learned.** Each factor's weight starts at an **assumed** value
(config `[prob.priors]`: for a trade with the move, +0.15 for the 5-minute slope, 0.10
15-minute, 0.05 hourly; RSI 0.10, 0.07, 0.04; room to the wall 0.15; the big ten's room
0.05; net premium 0.10; flow 0.10; sentiment 0.05; the price inputs, the flip, time of
day and dealer gamma 0). A trade *against* the move uses the same numbers with the sign reversed. They are
guesses, written down so that a factor with no history has a defined weight. A weekly
**refit** then lets the stored days move each one: a factor with about 180 days (price,
slope, momentum, time of day), and dealer gamma, is held loosely and follows its data; one with a few
(dealer read, net premium, flow, sentiment) is held tightly and stays near its assumption until
its own days build up. **What moved the chance** shows the days each weight rests on and
marks **assumed** where its weight still rests mostly on the starting assumption (less
than half of it learned from data), however many days it has: a tightly held factor
stays assumed for a long time.

**Reading the line behind its icon.** "fitted Oct 25 · beats the usual rate on unseen days: no".
The refit also tests itself: for each past week after the first 8, it fits on the weeks
before and scores that week, and compares the squared-error (Brier) score with the usual
rate's. **yes** only when it is lower by at least 0.005 over the weeks tested. **no** is a
legitimate answer; the figure is shown either way so it can be compared at a glance, and
the line says which.

**What it cannot do.** It is a fit to a short history of one market regime; a factor with
few days is mostly an assumption; and a call keeps the chance it was made with, so a later
refit never rewrites a published call. A missing reading is no push, never a vote against.

---

## Strategy Finder

*Menu: STRATEGY → Strategy Finder · Route `/options/swing`*

### What it is

The Option Signals screen inverted. Instead of scanning many symbols for one kind of trade, you
give it **one symbol** and it ranks **every strategy family** for that symbol on a single
comparable score. It reads the **whole option chain**: every structure is built on every
listed expiration inside your range, out to the last one when the range has no upper
limit.

### Where the data comes from

| | |
|---|---|
| Service | `options_svc` (:8211), `swing_scan` command → `cache:options:swing` |
| Trigger | On demand — press **Scan** |
| Chain | fetched in groups of up to eight consecutive expirations, four groups at a time — SPY's whole chain timed out at the proxy's 30 s as one request. A range holding more than 30 expirations asks which to load first |
| Scan time | whole chain, **All**, market hours: NVDA (25 expirations) ~14 s · SPY (34) ~26 s · SPX (56) ~40 s. The service runs one command at a time, so a Calculator or Simulator load waits behind a scan |

### Reading the screen

The page reads top to bottom: a **scan bar**, a **summary strip**, **strategy chips**,
up to four **top picks**, and the **ranked list**, with the Trade detail panel beside it.

**The scan bar.** A **Symbol** box and **Scan** (Enter, or tabbing out of the box, scans
too). Nothing else rescans — change the settings, then press Scan.

- **Expiry** presets fill the **DTE min / max** boxes beside them: **1–2 wk** (7–14 days),
  **2–6 wk** (14–42), **1–3 mo** (30–90), **3–12 mo** (90–365), **1 yr+** (365 and up)
  and **All** (0 and up, the default). A blank **DTE max** reads *no limit* and scans
  every listed expiration; a blank **DTE min** counts from today. Typing in either box
  releases the preset, so a hand-set range is never shown under a preset's name. A wider
  range allows more candidates — and takes longer.
- **Risk style** sets the short-leg delta bands on **both** sides at once:
  **Conservative** 0.05–0.10, **Balanced** 0.10–0.20 (the default) and **Aggressive**
  0.20–0.30. It is shorthand for the four delta fields under **Advanced**; edit those by
  hand to anything else and the picker shows **Custom**.

**A large chain asks first.** When the range holds **more than 30 expirations**, the
Finder fetches nothing and asks. One card takes the top picks' place — *SPX lists 56
expirations in this range. Choose what to scan:* — with four buttons, each giving the
expirations it keeps (inside your DTE range) and a rough wait at about 0.75 s an
expiration, *Next 30 days · 23 · ~17 s*:

| Choice | Keeps |
|---|---|
| **Next 30 days** | expirations up to 30 days out |
| **Next 90 days** | up to 90 days out |
| **Monthlies only** | Schwab's standard monthly expirations — not weeklies, quarterlies or month-end |
| **Everything** | every expiration in the range |

A choice holding none is greyed out. Until you pick, the count line reads *56 expirations
— choose what to scan* and the list *Choose which expirations to scan for SPX.* The pick
is **remembered per symbol** while the page is open, so a rescan of SPX uses it without
asking; the count line then ends *Scanned 19 of 56 expirations · Monthlies only* beside a
**Change** link that reopens the card without scanning. A range of 30 or fewer
expirations never asks and ignores a remembered pick. A pick that holds nothing in the
range asked for reads *Next 30 days holds no expirations in this range for SPX — use
Change to pick another.* Two consequences worth knowing:

- **Only the chosen expirations are built**, so calendars and diagonals pair within them —
  *Next 30 days* keeps a calendar's later month inside 30 days, and *Monthlies only* pairs
  monthlies with monthlies.
- **The volatility read is the whole chain's.** The Vol Rank, the implied volatility and
  the expected move every candidate is scored against do not change with the pick: the
  expiration they are read from is fetched for that alone when the pick leaves it out.

The Income Window scans through the same service and never asks.

**Every scan builds all eight strategy groups** — the chips below choose what you see,
not what is built:

| Group | Structures |
|---|---|
| **Directional** | long and naked short calls and puts (the short put is the cash-secured put) |
| **Spreads** | debit (call debit, put debit) and credit (PCS, CCS) |
| **Neutral** | iron condors |
| **Straddles & strangles** | long and short straddle, long and short strangle |
| **Butterflies & condors** | call, put and iron butterfly; call and put condor |
| **Calendars** | call and put calendar; call and put diagonal |
| **Stock + options** | covered call, protective put, collar — each on one 100-share lot bought at spot |
| **Ratio spreads** | call and put backspread — short one option near the money, long two further out |

A collapsed **Advanced — delta bands and credit floor** panel holds put/call **delta**
bounds (how far out-of-the-money the sold strikes sit — a smaller absolute delta is safer
but pays less) and a **minimum credit** percentage, which filters the credit spreads
only. The delta bounds place the credit spreads' short strikes and also every other sold
option that is out of the money by design — the Directional **short put** and **short
call**, the **short strangle**, and the call in a **covered call** or **collar** — at the
band's midpoint, and drop one that lands above the band's ceiling (one below the floor is
kept). They do not move a straddle's or butterfly's shorts, which sit at the
money by definition.

**How the newer structures are built** — all from the chain the scan already fetched,
so they cost no extra data:

- **Which expiration** — **every** listed expiration inside your DTE range (inside the
  pick, on a large chain), each built separately: a scan does not stop at the nearest one. Straddles, strangles,
  butterflies, the iron butterfly, condors and the share structures skip expirations
  **less than 7 days out**, so with DTE min at 0 none of them is built on a 0–6 day
  expiration, and nothing needs widening for it — the floor applies by itself. A
  structure that close to expiry is a same-day bet rather than the trade its name
  describes (an operator decision). The Directional rows, the debit and credit spreads
  and the iron condors are built on the near expirations too; iron condors are paired
  within each expiration.
- **Straddle, butterfly body, iron butterfly body** — the at-the-money strike. If that
  strike is missing from either side of the chain the structure is **skipped**, never
  moved to the next strike: an off-centre "straddle" is a different trade under a neutral
  name.
- **Long strangle** — its own out-of-the-money wings near **0.30 delta**, not the short
  strangle's strikes. Bought at the delta band's midpoint (~0.15 delta) it could never
  win often enough to pass.
- **Butterfly and condor wings** — the distance, listed on **both** sides of the body,
  nearest **half the 1-σ expected move**. A condor's shorts sit one wing out, its longs
  two. Symmetric on purpose: a broken wing is a different risk profile.
- **Butterfly and condor prices** — a long butterfly or condor is worth between nothing
  and its wing at expiry, so it must cost a **debit** smaller than the wing; an iron
  butterfly is the same payoff shifted down, so it must take in a **credit** smaller than
  the wing. When wide quotes put the mid prices outside that range — a long butterfly
  "paid" a credit reports a 100% probability of profit and ranks first — the row is **not
  shown**: the prices are wrong, not the trade good.
- **Calendar** — each expiration at least **7 days** out takes a turn as the near month;
  the later one is the expiration nearest **near + 28 days** and at least a week after
  it, both inside your DTE range; same at-the-money strike. Skipped when either month's strike ladder has a hole at the money.
  If DTE max does not reach a second expiration, no calendar is built — widen it.
- **Diagonal** — short the near month out of the money near **0.30 delta** (accepted
  only between 0.15 and 0.45), long the later month in the money near **0.70 delta**.
  Skipped when the debit reaches the width between the two strikes, since it then has no
  upside worth the name.
- **Covered call / protective put / collar** — the 7-day expiration above. The
  sold call is at the call band's midpoint; the bought put is near **0.25 delta**, and a
  put under 0.10 delta builds neither the protective put nor the collar (a collar also
  needs its call at 0.05 delta or more) — below that the position is just shares.

⚠ **`COVERED_CALL` here is the whole position — shares plus the call**, as in the
[Calculator](#calculator). The Paper button books into the **Paper Ledger**, which holds
no shares — so these rows get no Paper button. (On the paper account, `COVERED_CALL`
means the option leg alone.)

**The summary strip.** After every scan — an empty one included — it names the symbol and
its price (**Price unavailable** when no price could be read, never $0.00, so an answer
with no ideas still reads as an answer about that symbol), the **Vol Rank**
(one value per scan, so it is not repeated on every row), and the *market view* the
scanner inferred before ranking anything — shown as pills for a direction, a conviction
level and a volatility regime, read from the symbol's technicals and implied volatility.
It then scores each candidate on two things:

1. **Fit** — how well the structure matches that inferred view.
2. **Structural quality** — whether the trade is well-built regardless of view.

That is what makes a long call and a put credit spread comparable on one 0–100 number.

**Strategy chips.** One chip per group that produced ideas, with its count, plus **All**.
A chip shows only its group; more chips add groups; removing the last chip, or clicking
**All**, shows everything. The filter is instant — nothing is rescanned — and both the
cards and the list follow it. A new symbol starts back at All.

**Only clear**, the switch beside the chips, hides every idea that is not fully
clear on the [Go / No-Go checklist](#the-go-no-go-checklist) — the same nine checks
the Option Signals screen shows, read against the same live feeds. Two differences from
that screen's copy, both deliberate: it filters the **ranked list only**, leaving
the top-pick cards to go on showing the best of each group (the cards exist to
compare structures, and hiding one would remove the comparison rather than a
candidate), and the summary's count line reports the hiding — *3 of 40 shown · 37
hidden by Only clear*, or *3 of the 20 in the chosen strategies shown* while a
strategy chip is active, since the total is then the chip's list and reading it as
a share of the whole scan would be wrong. Nothing hidden adds nothing to the line.
A list painted before the page has read the checks carries no verdicts at all, and
those rows are hidden rather than judged.

**Top picks.** Up to four cards. Each group among what the chips show gets its
best-scoring idea onto a card before any group gets a second — the cards exist to compare
structures, and four spreads in a row would be one idea shown four times. When fewer than
four groups are showing (a single chip clicked, say), the spare cards go to the next-best
ideas by score, so the row still fills. A card carries the score and grade, the
expiration as a full date with its days to expiry, `2026-10-16 (8)` (with an *Earnings Nov 19* warning badge when a report lands
before it expires — see **Earnings** below), the legs, the cost, **Calculator** and — where the Paper
Ledger can record it — **Paper**, plus three pictures:

| Picture | How to read it |
|---|---|
| **Payoff shape** | Profit or loss at the (nearest) expiration across a range of prices around today's: **green** where it makes money, **red** where it loses, a dashed zero line, and a tick at today's price. A shape to recognise the bet by, not a chart to read values off |
| **Split bar** | **Max loss** in red growing left from the centre, **max profit** in green growing right, both scaled to the **larger of the two** — so it shows the balance of one trade (a butterfly mostly green, a covered call mostly red), never a comparison between trades. An unlimited side fills its half and reads **∞** |
| **Probability-of-profit bar** | 0–100%: **amber** under 40%, **blue** from 40% to 60%, **green** over 60% |

Clicking a card opens it in the detail panel.

**Cost** names the direction in words — `$195.00 debit`, `$804.00 credit` — and adds *for 100
shares* when the trade holds stock (`$54,058.00 debit for 100 shares`), so a collar is never
mistaken for a contract's worth.

**The ranked list.** Every idea the chips show, best score first:

| Column | Shows |
|---|---|
| **Strategy** | name, with a small payoff shape, and an *Earnings Nov 19* tag when the trade is open through a report |
| **Score** | 0–100, coloured by zone |
| **Strikes** | each leg, as on the cards: `L 765.00P / S 761.00P`; a leg on a later expiration adds its date (`S 220.00P / L 220.00P 2026-10-16 (36)`), a share leg reads `L 100 shares` |
| **Expiry** | the expiration as a full date with its days to expiry, `2026-10-16 (8)` |
| **Cost** | as on the cards |
| **Max profit** / **Max loss** | dollars, or **∞**; a naked short's loss carries an *undefined risk* tag, because its figure is a margin estimate, not a cap |
| **Probability of profit** | bar plus percent |
| **Checks** | the [Go / No-Go checklist's](#the-go-no-go-checklist) verdict in one chip — on hover, the full sentence, or the cautions themselves on a caution chip; every line in the detail panel. **Not sortable**, as on the Option Signals screen |
| **Grade** | quality grade, with its reason on hover |

The row's actions are in the detail panel's footer, as on every other table:
**Expected Move**, **Calculator** and **Paper trade** (where allowed). The Strategy, Score, Expiry, Max profit, Max loss and Probability of profit columns sort. The list is paged, **50 rows a
page** — a sort orders the whole list before it is paged, so page 2 continues page 1 — and
a new scan or chip click starts back on page 1 in the sort last chosen. The list grows
with the page rather than scrolling in a short box. Breakevens and bias are not columns — they are in the
detail panel, along with each leg written out in full.

**The Grade is quality-gated, not fit-gated** — it is driven by structural quality and
per-family hard gates, and carries a tooltip explaining the reason. A high score with a
poor grade means "fits your view, but badly constructed".

**The legs line on a card** prints a share lot as `L 100 shares`, a leg of more than one
contract as `S 2×100.00C` (a butterfly's body), and a leg on a later expiration with its
date — `S 100.00C / L 100.00C 2026-11-13 (36)` is a calendar.

**The Trade detail panel** starts **closed**, so the list keeps its width, opens whenever
a card or row is clicked, and is cleared by a new scan. It follows the same rules in
words: `Buy 100
shares` for a share lot, `Sell 2× 100.00 C` for a butterfly's body, each leg on its own line
with its own date when the legs span more than one expiration (the single "Exp" caption is
then left off, since it would name only the near month), **every** breakeven joined with
` / `, and dollars stated **per position** rather than per contract when shares are part
of it — a share lot is thousands of dollars, not a contract's worth. It opens with the
**checklist** — the nine checks behind the row's chip, written out — and judges the same
candidate the chip was judged on, including that row's paper-trade gate; it says
*Checking…* while it reads the feeds, and *This trade is no longer in the scan's results
— the details below are as it last read* once the list stops carrying the row, rather
than keeping a verdict on something that has gone.

**The count line** in the summary strip reads like *16 ideas · 6 below the quality bar ·
3 where premium is too cheap to sell · 40 lower-scoring ideas not shown*. The idea count
always shows, *0 ideas* included; the cut, not-shown and failed-expiration counts are left
out at zero. The **below the quality bar** count is what distinguishes *"the scan found
things and rejected them all"* from *"the scan found nothing"* — two very different
situations that would otherwise look identical. The **too cheap to sell** count is a
different reason: trades that would sell premium, dropped because this symbol's
volatility is historically low (trades that buy premium are kept).

**Why no credit spreads.** Put and call credit spreads (and the iron condors built from
them) are turned down *before* they are scored — by the minimum credit, by requiring the
credit to beat the short strike's delta, by the expected-move window, by liquidity and by
the per-trade loss cap — so neither count above can see them. When the list shows none,
a second line under the count says why, for example
*Credit spreads: none of 209 short strikes in the delta band made a spread — 82 credit below the minimum, 63 credit too small for the short strike's delta, 49 outside the expected-move window.*
On a low-volatility tape this is the usual answer, and it is a decision, not a fault.

- **Lower-scoring ideas not shown** — a whole chain can produce hundreds of ideas, so
  after the quality bar the Finder keeps the **best 25 of each strategy** (the 25
  highest-scoring call debit spreads across every expiration, say) and counts the rest.
  The chip counts cover only what is listed.
- **N expirations could not be loaded** — part of the chain did not arrive; the ideas
  come from the rest of it, so a thin list is not the whole story.
- **Scan failed** replaces the whole line when the scan itself broke — there is no count
  to report.

**An empty list says why**, naming the symbol and — when one was read — the price (with no
price the *at $…* is left out): *No strategies cleared the
quality bar for SPY at $764.48.* · *No strategies for SPY at $764.48 — premium is too
cheap to sell.* · *No option chain came back for SPY at $764.48.* (a mistyped symbol
reads this way too) · *SPY at $764.48 has no expirations in this expiry range.* (nothing
listed from today to DTE max + 2 days; DTE min is not considered, so expirations that all
fall below DTE min read as *could not be built* instead) ·
*No strategies could be built for SPY at $764.48 in this expiry range.* · for a large
chain still waiting on a pick, *Choose which expirations to scan for SPX.* · for a pick
that holds nothing in the range, *Next 30 days holds no expirations in this range for
SPX — use Change to pick another.* · and, for a failed scan, which names the symbol only, *The scan for SPY failed. Check System Status
and scan again.*

**While a scan runs** the cards become placeholders reading *Scanning SPY…* — the symbol
asked for, never the previous one — and a spinner counts the seconds, *Scanning SPY…
12 s*. A whole chain takes a while — about 14 s for NVDA, 26 s for SPY and 40 s for SPX
— so the count is what keeps a long wait from reading as a hang. The spinner stays until the answer lands: the service answers
every scan request, a failed one included. Only after **3 minutes** with no answer —
the service down, say — do the placeholders turn into one still card saying the scan is
taking longer than expected; a late result still appears, and if nothing arrives, check
System Status and scan again. Whatever lands belongs to the scan asked for, same symbol
and same settings.

⚠ **On fairly priced options, two structures are in that count on nearly every scan: the
short straddle and the covered call.** Both are judged as premium sales, whose bar asks
for a 65% probability of profit, and both measure around 57% and 52%. That is an operator
decision — no lower bar is invented without outcome data — so they are counted, not
shown. The cut is not unconditional: when options are priced **rich** — premium well above
the volatility the probability is computed from — a short straddle's larger credit widens
its breakevens past the bar (in a synthetic test, from about 20% rich), and it is listed.
The covered call stayed cut in every case tested. The long straddle and
long strangle typically pass only as *Marginal*. Measured outcomes for every structure are
in the *Technical Reference* (Strategy Finder scoring).

**Earnings.** A trade still open when the company next reports is **kept and tagged**
*Earnings Nov 19* (the year is added when it falls in another one), not dropped — an
operator decision, because a scan out to a year would otherwise stop every single stock
at its next report. A report can gap the stock either way, which is the tag's whole
point. A calendar or diagonal is checked against its **latest** expiration: the back
month is still open through a report that lands after the front expires. The
[Option Signals](#option-signals) and the [Income](#income-window) window **drop** such
trades instead.

**Calculator** (on a card, and in the detail panel's footer) and **Expected Move**
(in the footer) work for all types — a calendar arrives with both expirations and a share leg as the Calculator's
stock leg. ⚠ Clicking an expiration pill on the Calculator afterwards moves **every**
option leg to that one date, which collapses a calendar into a single-expiry trade.

**Paper** (on a card) and **Paper trade** (in the detail panel's footer) appear for
credit structures (put and call credit spreads, iron condors), defined-risk debit
structures (long call/put, call debit, put debit) and the **call and put butterflies and
condors**. The ledger refuses a debit structure that arrives with no positive debit,
rather than opening it as a free trade whose every later mark would overstate the
result. Every trade the button sends is checked against the ledger's [risk
limits](#paper-ledger): the Paper trade box shows each limit in green or red for the
quantity typed before you send, and a message afterwards says whether it opened — or
why not, and how many contracts would fit when a smaller size would. The ledger has no earnings check, so a
trade tagged *Earnings* opens there like any other. No button for:

| Structure | Why |
|---|---|
| Naked shorts | undefined risk |
| Straddles and strangles, long or short | **analysis only** — a standing decision; the paper ledger does not accept them |
| Iron butterfly | the ledger's credit path understands only two-strike spreads and iron condors |
| Calendars and diagonals | the ledger settles every leg at intrinsic, which is wrong for a back month |
| Covered call, protective put, collar | the ledger holds no shares |

### Why it matters

Most traders default to one structure and force every market view through it. This page
inverts that: it starts from what the symbol is actually doing and asks which structure
best expresses it. Frequently the answer is not the one you had in mind.

The Fit-plus-Quality score is the app's most genuinely useful piece of scoring, because
it makes structures comparable that normally cannot be compared at all.

**Where it is weak.** The inferred view is a model output, not a fact. If you disagree
with the view pills, the ranking beneath them is ranking against the wrong hypothesis —
read the pills first and discard the scan if they are wrong.

### When to use it

After [Opportunity Board](#opportunity-board) or [Momentum](#momentum) surfaces a
symbol, and any time you have a directional opinion and want the best way to express it.

### Related pages

[Option Signals](#option-signals) · [Calculator](#calculator) ·
[Overview](#overview) (for the directional opinion itself).

---

## Overview

*Menu: STRATEGY -> Trade Analyzer -> Overview · Route `/trade`*

### What it is

The Trade Analyzer's landing screen: market state, both verdicts, dealer positioning and
the leading stocks of the symbol's industry, under a command bar shared by all four
tabs.

### Where the data comes from

| | |
|---|---|
| Service | `trade_svc` (:8213), `cache:trade:analysis` |
| Trigger | Commit a symbol in the command bar - Enter, Tab, or blur |
| State | The committed symbol persists across all four screens and across navigation |

### Reading the screen

**The command bar** carries a draft/committed distinction: the symbol box is ringed
in amber while your typing differs from what is on screen, and an emptied box reverts
rather than clearing. The company name, the **Sector**, **Industry** and
**Sub-industry** beside it, and every panel below, follow the committed symbol. Those
three come from the server's list of US listed stocks, not from the model: a dash
means the list has nothing for the symbol (a fund, an index).

**The last panel** names the symbol's industry and lists its top-ranked stocks, five
by default, with the symbol's own place on the heading line. Use it to see who else
is in the industry before settling on one name. The rank is popularity (dollar
volume and market value, refreshed on Saturdays); the model's ranking of names
against each other is the Rank Board.

**Deep Dive** and **AI Query** sit in the header line, at its right. Each enqueues its report for the
committed symbol and opens the result in a new tab when it lands; the cache version is
baselined at click time, so a stale report from an earlier run never opens a tab.

**Hover anything you do not recognise.** Every tile on these four screens
carries its own plain-English explanation on hover: the clearance chips and side
cards, each factor name, every table column on the Rank board and the Evidence
screen, the trade-plan rows, the dealer levels, the panel titles and the two
report buttons. The explanations say what the number is and where it misleads,
not just what it is called - so `LONG CLEARED` explains that it is permission
rather than a recommendation, and `SHORT RELATIVE ONLY` explains that the model
predicts a LAG against the index rather than a fall, which is why a plain short
on a correct read can still lose money.

**Short Term** leads with a RECOMMENDATION - an action, a confidence chip and one
line saying what to do - and keeps the ranking underneath as information.

**The action is not the model's verdict.** It combines the verdict with what the
broad market permits, which is why a name the model ranks at the very bottom can
read "Pair short" rather than "Sell short": the model predicts the stock will LAG
the index, and in a rising market a stock can lag and still go up. The six actions
are Buy, Buy paired, Sell short, Pair short, Stand aside and No trade.

**Read the confidence chip with the action, not after it.** It is the band's own
historical hit rate expressed as DISTANCE from a coin flip - so a band that beat
the index only 44% of the time reads Moderate on the short side, because lagging
is what that side predicted. Moderate means at least 5 percentage points from
50/50, Low at least 2, Very low is within noise. Even Moderate is a small edge; it
shows up across many trades rather than in any one, so it argues about sizing more
than about picking.

The amber line beneath states what share of the model's weight sits on volatility
factors. It used to appear only on the Evidence screen - a card that merely ranked
could afford that, one that says "Buy" cannot.

The ranking still appears below the rule, on the same rail: the band, the
calibrated expectation against the S&P over 20 trading days, and the hit rate. **The band is not a percentile of today's names.** The
score's inputs are today's cross-section - each factor measured against the same 78
symbols the model was fitted on - but the five bands are fixed score thresholds cut
from five years of the model's own output. So 90th means "top band", not "top 10% of
the board", and the bands fill unevenly: on 2026-08-22 the 78 names landed 20 / 20 /
12 / 14 / 12 from the weakest band to the strongest, where a true percentile would put
about 15 or 16 in each. A defensive market can leave the top band nearly empty. Hover
the rail for that explanation in the app. The two side cards state what the tape
permits per side.

**Long Term** puts its six factors on the same centred bar language used on the
Evidence screen - right of centre is a positive contribution. A factor the engine did
not return reads `n/a` with no bar, never a zero-length one.

**Earnings trajectory scores the last four quarters of earnings surprises.** Four
clear beats in a row is the strongest reading; a miss in the most recent quarter is
the weakest, whatever came before it. That history comes from **Alpha Vantage**, not
Schwab - Schwab's fundamentals payload carries 56 fields and no surprises at all,
which is why this row contributed exactly 0 for every stock until that source was
wired in. Forward guidance is still unavailable from any source here, so the
component scores on the surprise record alone rather than averaging in a permanent
zero, which used to halve it.

A zero on that row now means what a zero means anywhere else - a genuinely mixed
record - or that the vendor holds no history for the symbol, which the row cannot
tell apart. Free cash flow is still absent, so the check that would cap a stock at
HOLD on negative cash flow can never fire.

**Dealer positioning** is withheld in full when uncollected or stale. That is the
off-hours case, and an absent ladder is the honest rendering of it.

### When to open it

First, for any symbol. It is the orientation screen.

### Related pages

[Evidence](#evidence) · [Rank Board](#rank-board) · [Trade Plan](#trade-plan).

---

## Evidence

*Menu: STRATEGY -> Trade Analyzer -> Evidence · Route `/trade/evidence`*

### What it is

Why the Position verdict is what it is - every weighted factor, its z-score against
the cross-section, its contribution, and its historical IC - plus how the model has
been doing and what this name has done before.

### Where the data comes from

| | |
|---|---|
| Service | `trade_svc`, `cache:trade:analysis` (`swing_model.contributions`) |
| Track record | The artifact's own OOS IC, plus the live monitor over `rec_journal.db` |
| History | This symbol's journalled reads, labelled once their 20 days elapse |

### Reading the screen

The **contribution bar** is the same centred language as the Investor factors: right
of the axis is a positive contribution to the composite, left negative, and the
foot of the table is their weighted sum.

⚠ **The two right-hand cards are not the same question.** Track record is about the
MODEL across every symbol; history is about THIS symbol. Five reads of one name
cannot support a correlation, so the history is a list of outcomes with `pending`
where the horizon has not elapsed - never a statistic.

The amber callout states what share of the model's weight sits on volatility
factors. Read it before reading the table.

### When to open it

Before acting on a Position read you intend to size, and any time the verdict
surprises you.

### Related pages

[Overview](#overview) · [Trade Plan](#trade-plan).

---

## Rank Board

*Menu: STRATEGY → Trade Analyzer → Rank Board · Route `/trade/board`*

### What it is

The same swing model as [Overview](#overview), run over **every name in the
model's universe at once** and sorted. The Overview answers "what about this stock?"; the
Rank Board answers "of everything the model can see, what is best and worst today?" —
the shortlist you start from rather than the verdict you end on.

### Where the data comes from

| | |
|---|---|
| Service | `trade_svc` (:8213), `cache:trade:rank_board` |
| Trigger | Rebuilt by `trade_svc` once a trading day before the open (`config/swing_model.toml [board] rebuild_at`, 07:10 CT), from the daily universe snapshot; **Rebuild** forces it |
| Scoring | The *same* scorer the Overview uses — one code path, so the two can never disagree about a symbol |

### Reading the screen

**Deciles are today's ranking, not a historical grade.** A name in decile 10 is
the best of *this* cross-section right now. That is a different question from the
calibration band shown on the Overview, which asks where the score sat against
five years — a universe where every name is mid-band still has a best and a worst.

**Long candidates / Short candidates** are the top and bottom deciles. Each carries a
note explaining its own state, because a thin short list has three quite different
causes:

- *"Express these RELATIVE…"* — the tape has not cleared the short side. The model
  predicts **excess return versus SPY**, so a bottom-decile name in an uptrend is
  predicted to **lag**, not to fall. Pair it against the index rather than shorting it
  outright.
- *"Too few names in today's cross-section…"* — a sample-size limit, not a reading of
  the market. With fewer than ten names there is no bottom decile to speak of.
- *"Directional expression is cleared"* — the tape permits the trade as stated.

**Gates mark rows; they never remove them.** A gated row stays visible with its reasons,
because "the top-ranked name reports earnings in two days" is exactly what you opened
the board to find out. The line beneath the header names **which** gates were checked
here — the board evaluates a *subset* of the Overview's, so a row with no gates has
not cleared everything the Overview would test. **Hide gated** leaves only the
ungated rows on screen; press it again to bring the rest back.

### ⚠ What the ranking is actually sorted by

An amber line states what share of the model's weight sits on **volatility factors** —
currently about half. That matters more here than anywhere else in the app: it means
**the top of this board is the high-beta end of the universe**. Measured over five
years, this ordering works when the market rises and inverts when it falls. Treat the
board as a starting shortlist to research, never as a ranked buy list.

### The model paper book

Beneath the board, an isolated paper book follows the board's own pools so the
model accrues a track record nobody has to place. It takes the ungated names
from each pool, applies the Trade Plan's stop, target and 20-trading-day time
stop, and splits its reporting by side.

| | |
|---|---|
| Service | `trade_svc`, `cache:trade:model_book`, store `model_book.db` |
| Trigger | Advanced after each rebuild of the board, the daily one or **Rebuild** |
| Scope | **Paper only**, and isolated from the other paper books |

⚠ Two things about what it measures. It trades the **underlying**, not the
options structure the plan suggests — a spread's theta and vega would swamp the
question of whether the ranking works, so a book that lost money on correct
calls would look identical to one whose calls were wrong. And a **relative**
short is held as a pair against SPY, because return-versus-the-index is what the
model actually predicts.

### When to open it

At the start of a research session, to pick what to analyze. Not as a signal in itself.

### Related pages

[Overview](#overview) (the per-symbol verdict) · [Momentum](#momentum) ·
[Strategy Finder](#strategy-finder).

---

## Trade Plan

*Menu: STRATEGY -> Trade Analyzer -> Trade Plan · Route `/trade/plan`*

### What it is

The verdict rendered as something you could be wrong about: structure, legs, entry
zone, stop, target, time stop and events - beside a card stating what would change
the call.

### Where the data comes from

| | |
|---|---|
| Service | `trade_svc`, `cache:trade:analysis` (`trade_plan`) |
| Structure | A pure lookup over side x IV state x dealer levels |
| Stop | ATR or the nearer wall, whichever is TIGHTER; absent if neither exists |

### Reading the screen

**The time stop is highlighted deliberately.** It is the model's own 20-trading-day
horizon, and it is the only field nothing else in the app enforces - a position
opened on a 20-day edge and held three months is no longer being held for the
reason it was opened.

**The no-trade card is always present**, even when a plan is cleared. A refused side
with its reasons is a research finding; hiding it would make the screen look like
the model had nothing to say.

⚠ Where the tape has not cleared a directional short, the alternative offered is a
**pair against SPY**. The model predicts excess return versus the index, so that is
the expression the prediction actually supports.

**Two buttons end the plan card.** The plan names a structure and a tenor, never
strikes. **Find strikes** opens the [Strategy Finder](#strategy-finder) on the
symbol, which builds concrete trades you can paper-trade; **Open in calculator**
opens the Calculator with the plan's structure selected, and is greyed out when
the plan names no options structure.

### When to open it

After Overview and Evidence, when you have decided the read is worth acting on.

### Related pages

[Overview](#overview) · [Evidence](#evidence) · [Rank Board](#rank-board).

---

# ACCOUNT

Your real holdings, then the **More** group: the day's results, the site's Blog,
the Social Cards and Model Health.

## Portfolio

*Menu: ACCOUNT → Portfolio · Route `/portfolio`*

### What it is

Your **real** Schwab holdings — the only place in the app where real money appears. It
is strictly read-only; no action on this page can affect your account.

### Where the data comes from

| | |
|---|---|
| Service | `portfolio_svc` (:8212), `cache:portfolio:positions` |
| Live P/L | Streamed from Schwab and republished at most every **2 seconds** |
| Full rebuild | Every **2 minutes** in the regular session, hourly outside it (Settings → Configuration → *Portfolio*), or on **Refresh** |

### Reading the screen

**Three subtabs: Holdings · Sectors · Performance.**

**Trade progress.** The last column of each account's Options table says how each open
option trade is doing (*On track*, *Near target*, *Behind*, *At risk*, *Past its stop*);
hover over it for where its price stands between the price it opened at, its target and
its stop. Read it to see at a glance which trades need a look; it describes, it does not advise.
A change of progress (to *Near target*, *Target reached*, *Behind* or *At risk*) also
sends one push while the market is open, and a summary of every open trade is pushed
half an hour after the open and half an hour before the close. The same hover text
lists what is **coming up**: earnings before the trade expires, an ex-dividend date for a short call, and a
short leg that could be assigned; a warning there is also pushed.

**Rescue.** A trade that reads *At risk* has a **Rescue** button at the far right of its
row. It opens the rescue choices for that trade (close, roll, narrow and so on) in a
window on this page. Open it when a trade is losing and you want to see what each way
out would cost before you act. Nothing is sent to Schwab: each choice that is an order
has a **Copy** button with the ThinkorSwim order text for you to paste and place
yourself. A roll is two orders, a close and an open. Every choice gives the whole trade's
**worst case**, **best case**, **chance of profit** and the chance it ends better than
closing now, and the line above the cards gives the same for doing nothing, so you can
weigh each way out against holding. When a spread can become either a condor or a
butterfly, a box above the cards says which fits better: the higher **expected result**
decides, and when the two are too close the **market read** (dealer gamma, walls, trend,
earnings) does. The menu also offers every way out that keeps the loss capped: roll out
to up to three dates, roll the strikes one or two widths, an iron condor's tested or
untested side on its own, a broken-wing butterfly, leg out by buying back the short, and a
jade lizard for a short put held alone. A choice that can lose more than holding carries
an orange **Raises the worst case** tag.

**Exits.** A trade with no working stop or no working take-profit at Schwab has an
**Exits** button, left of Review: the missing exits as ThinkorSwim lines to copy,
priced off the fill when the app watched it fill, else off the opening price
Schwab holds. It goes once both orders are working. Open it right after a trade
opens, or whenever an exit has been cancelled or has filled and the other is left.
It shows only for the accounts whose orders the app reads (not the IRA).

**Review.** Every option trade on Holdings also has a **Review** button: Claude
reads the trade (its progress, dealer positioning, volatility, earnings, the market
regime and the symbol's recent headlines) and picks up to three moves, each with
why. The moves are the app's, priced from the live chain: the rescue menu, plus,
for a trade in profit, rolling a credit spread or short option in toward the price
for more credit, rolling a winning long option or debit spread out to take cash off
the table, and taking part of a winning debit spread off. Outside market hours the
dialog says the prices are the last close and nothing can be traded until the open.
Every figure is the app's: a read that writes a number of its own is withheld and
the moves are listed in the app's order. Open it to ask "what now?" about a trade
that is working as much as one that is not. Nothing is sent to Schwab.

**Stop notices.** While the market is open the app also watches each open option
trade on the Holdings cards and pushes one notice when its price is close to its
stop and one when it reaches it (the *Portfolio stop* row under Settings → General).
The stop is your working stop order at Schwab, read from the account once a minute;
a trade with no stop order is judged against one worked out from your ThinkorSwim
stop percentages, and the notice says so. The app sends nothing to Schwab. The User Guide's Portfolio section has the detail.

**Holdings** — one card per Schwab account, named by the alias you gave it for live
orders (Settings → Configuration, `config/local/live_orders.toml`); an account with no
alias is *Account 1*, *Account 2*, in Schwab's order. The account number never appears.
Under the name is one line of figures, then up to three tables. The line leads with
**Free Cash** (the account's cash balance, from Schwab) and **Net Liquidity** (Free
Cash + Market Value, so it moves with the live marks), then the Market value, Day P/L
and Unrealized P/L summed over the account's positions. A dash means Schwab sent no
cash figure; Net Liquidity is then a dash too, never the market value alone. An
account with *IRA* in its name is shown after the others (*Accounts shown last*,
under Settings → Configuration → *Portfolio* → *Holdings*).

**Shares** — stocks and ETFs, one row each:

| Column | Meaning |
|---|---|
| **SYMBOL** / **NAME** | The stock or ETF, and its name as Schwab gives it. |
| **SHARES** | How many you hold in this account. |
| **CURRENT PRICE** | The price now (the position's value per share). Streams live. |
| **TRADE PRICE** | What you paid per share on average (Schwab's average cost). |
| **UNREALIZED P/L $** / **%** | Profit or loss since purchase on the position still open, in dollars and as a percent of what it cost. |
| **DAY P/L** | Today's profit or loss in dollars. Streams live. |

The sector comparisons (vs Sector) are on the **Performance** tab.

**Options** — one row per position, and a **vertical spread is one row**: a long and a
short leg of the same underlying, expiration and call/put are paired, closest strikes
first. Schwab does not say which legs were opened together, so this is inferred, as a
broker's own position view does it. A leg with more contracts than its partner pairs the
partner's count and the rest shows as its own row; legs in two expirations stay two rows.
Two spreads that are one trade then become **one row**: a debit and a credit spread
sharing their short strike with equal wings is a **butterfly**, and a put credit spread
with a call credit spread is an **iron condor**; a debit and a credit spread of the
same call/put with equal wings, side by side, is a **put (or call) condor**. All of
these need the same number of
contracts. A credit spread with as many more of its long leg again is a
**backspread**. Its prices are the net of all its legs. Click a column heading to
sort a table; each table keeps its sort through a refresh and a page reload.

| Column | Meaning |
|---|---|
| **NAME** | The underlying and the strategy: *SPY Put Credit Spread*, *Call Credit Spread* (credit), *Call Debit Spread*, *Put Debit Spread* (debit), or *Long/Short Call/Put* for an unpaired leg. Credit or debit is read off the strikes, never today's prices. |
| **STRIKES** | The short strike in red, then the long strike in green; a single option shows its one strike in the colour of the side you hold. |
| **EXPIRY** | The expiration date, then the days left in parentheses: *2026-12-18 (19)*. An option that expires **today** (0 DTE) shows it as an amber badge. |
| **CONTRACTS** | How many (a spread counts each pair once). |
| **CURRENT PRICE** / **TRADE PRICE** | Per share, like a quote: what the position is worth now (for a credit spread, what it costs to buy back), and the net credit taken or debit paid when it opened. |
| **UNREALIZED P/L $** / **%** | Since it opened, in dollars and as a percent of the credit taken or the debit paid (+50% on a credit spread = half the credit kept). |
| **DAY P/L** | Today's profit or loss, summed over the legs. |
| **PROGRESS** | How the trade is doing, in a word; hover for where it stands and what is coming up. An amber mark after it means something coming up is a warning. |

Prices and P/Ls stream live from Schwab's own option mark. Day P/L runs
from yesterday's close for what was held overnight, and from the fill for what was
traded today. On a trading day the app works an option's Day P/L out itself, from
the contract's own close and the day's fills, because Schwab's figure can be wrong on
a leg traded on recent days; when either is missing, Schwab's figure is shown.
Some time after the close Schwab changes a contract's close to today's, so for the
rest of the evening the app keeps using the close it read during the session.

When one contract is in two spreads (a short put sold twice, each time with a
different long put), each spread gets the contracts opened the same day as its
other leg, at their own price: its Trade Price, Unrealized P/L and Day P/L are its
own, not the shared leg's average. Commissions are shared out per contract. A
contract opened more than 90 days ago (Settings → Configuration → Portfolio) is
shared out by contract count instead.

**Other** — anything that is neither (a future, a bond, a money-market fund), so no
position is left off the page.

Every P/L figure, in the tables and on each account's totals line, is **green** for a
gain and **red** for a loss.

**Sectors** shows your allocation against the S&P — where you are over- and
under-weight. **Performance** grades each position and offers per-position commentary.

**Status indicators** at the top show whether the proxy is up and whether the price
stream is live.

### Why it matters

**VS SECTOR is the column to read.** A position up 8% in a sector up 15% is a *losing*
position in the only sense that matters — you would have done better owning the sector
ETF. Absolute P/L cannot show you that; this can, over three horizons at once.

The Sectors tab answers a different question: concentration. Most self-directed
portfolios are far more concentrated than their owner believes, usually in technology,
and seeing the weight against the index is the fastest correction to that.

**Where it is weak.** Expired or worthless option positions show a market value of
$0.00 while retaining their historical loss, which can make the totals read oddly. The
sector classification is missing for many ETFs and crypto-linked products, so those rows
show *Unknown* and no relative strength.

### When to use it

Daily for the P/L; weekly for the Sectors and Performance tabs, which is where the
useful decisions are.

### Related pages

[Sector & Industry](#sector-industry) (context for the RS column) ·
[Overview](#overview) (a verdict on any holding).

---

## EOD Report

*Menu: ACCOUNT → More → EOD Report · Routes `/eod`, `/eod/detail` and `/eod/weekly`*

### What it is

The day's scoreboard, aggregating every book in the app into one document — and archiving
it as a standalone file you can reopen later.

### Where the data comes from

Purely a reader. It aggregates the `options:*` caches; it computes nothing
of its own and calls no external service.

### Reading the screen

**Summary tiles:** paper session P/L · scanner signals · captured signals · paper trades ·
trade idea P/L today (closed ideas, with the count closed), and the same tile for
the shadow ideas and for the vetted ideas.

**Performance blocks, one per book** — *Manual paper*, *Captured signals*, *Trade
ideas*, *Shadow ideas* and *Vetted ideas*. The manual book leads with equity, session P/L, open unrealized and open count and
excludes every tagged row of the Ledger (the trade ideas, the daily SPY condor, the
shadow ideas and the vetted ideas); the captured book has no account behind it, and its
figures assume one contract per signal; the trade-ideas book is the posted idea rows
alone, and the shadow and vetted books are the rows booked in shadow and never
posted. The SPY condor has no block of its own. Then
a table:

| Period | What it covers |
|---|---|
| **Daily** | Today. |
| **Weekly (WTD)** | Week to date. |
| **MTD** | Month to date. |

Columns are realized P/L, closed count with a win-loss split, win %, and opened count.
There is no premium column: summed over a period it netted credits received against
debits paid, so a month of debit trades showed a large negative "credit" that read as a
loss.

> **Realized P/L is bucketed by *exit* date; opened trades are bucketed by *entry*
> date.** They are answering different questions and will not reconcile to each other.
> That is correct.

**Detailed** (`/eod/detail`) adds breakdowns by **strategy** (PCS / CCS / IC), by
**0-DTE versus swing**, and by **status** (open / closed / expired), plus the full trade
table (your own Ledger rows only), the scanner and captured tables, and a **Trade ideas**
section: ideas posted today, ideas closed today that were posted earlier, and open ideas
at their last mark (structure by name, entry and exit with which way the money went, the
reason in words, time held in words, worst point in dollars and as a percent of maximum
loss), then closed P/L for the day, week and
month, with the open trades' unrealized total on its own line, never in those totals. A
**Shadow ideas** section and a **Vetted ideas** section follow, each with the same
three tables. Both
views use a jump-link table of contents and collapsible sections that work in the exported
file as well as in the app.

**The header buttons** are **Weekly idea review**, **Open summary file**, **Open
detail file** (today's archived files, in a new tab) and **Generate**.

**Generate** snapshots the current caches into standalone `summary.html` and
`detail.html` under `webgui/data/eod/<date>/`. It is **confirm-gated** — the dialog
names the date it replaces — and it **refuses a cold cache**: if every options cache
reads back empty it writes nothing and says so, rather than replacing a real report
with a complete-looking empty one. The **Archive** dropdown reopens any past day: pick a month and its saved reports
appear below, each with **Summary** and **Detail** links.

**It also runs by itself at 15:15 CT on every trading day** — the same snapshot, from the
same builders, fifteen minutes after the cash close and after the day's expiries have
settled. **On a half day it runs at 12:15 CT instead**, fifteen minutes after the noon
close; the paper books settle at 12:05 on a half day, so that report too shows the
day's expiries settled. The button is for an extra snapshot or for recovering a day
the machine missed.

### Why it matters

The per-period tables are where a strategy's real shape appears. A book can show a
healthy daily number for weeks and still be losing month to date, because the losses
cluster. Weekly and MTD side by side make that visible immediately.

Splitting **by strategy** is the single most valuable breakdown here — on most books it
will show one structure carrying all the damage.

**Where it is weak.** It aggregates paper books priced at the mark. Real fills, slippage
and commissions are not in these numbers, so treat every figure as optimistic.

### Caveats and gotchas

- Realized P/L reads `$0` or `—` until trades actually close. That is by design, not a
  failure.
- **Generate** captures the caches *at the moment you press it*. Generating mid-session
  archives a partial day — and it overwrites that date's files, including the 15:15
  automatic run's.
- **Neither the automatic run nor the Generate button** writes anything if every
  cache it reads is empty, so a stopped stack leaves the existing report alone rather
  than replacing it with a page of empty notes. (The button did not make that check
  until 2026-09-20, and one click against a stopped stack destroyed that day's
  report.) A day it could not run is simply a day with no archived file; the
  caches are still live, so pressing **Generate** recovers it until they reset overnight.
- **The Trade ideas book exists only while ideas are booked.** The third book is the
  Paper Ledger's trade-idea rows, which are there while **Book the posted ideas** is on
  (Settings → Configuration). Turn it off and no new idea appears; the ones already open
  keep closing and keep being counted.
- **"Open trades are not in these totals" is about profit.** Realized profit and the
  closed count include only closed ideas, but **Opened** counts every idea by the day it
  was posted, open ones too.

### Weekly idea review

*Menu: ACCOUNT → More → EOD Report → Weekly idea review · Route `/eod/weekly`*

**What it is.** The week's report card on the trade ideas: which kinds of idea reached
their target, which were stopped, and what the open ones look like — with a short
written assessment from Claude. It is a page of its own, reached by the button at the top
of the EOD Report, with a **Week** dropdown that lists the reviews written so far (newest
first) and an *Open in a new tab* link.

**Where it comes from.** A timer, not a page: at 15:30 CT each weekday
(`[slots.idea_review]`) `tools/weekly_idea_review.py` runs, and writes only on the **last
trading day of the week** — Friday, or Thursday when Friday is a holiday. Weeks sit in
`webgui/data/idea_review/<YYYY-Www>/report.html`. The tool reads the Paper Ledger view
from Redis, computes every figure in code, asks Claude (through the Claude Code
subscription, never the paid API) for an assessment and suggestions written from
those figures, checks the reply's numbers, and saves the document.

**Reading it.** An *Assessment* and *Suggestions* (each suggestion says how many trades
its group holds, and a group under *Fewest ideas before a conclusion* — 5 by default —
reads *too few trades to act on*); this week's closed trades with a rating; open
trades; and group tables for the week and for all time (grade, structure, trade type,
score band, hour posted, symbol). Structures are named in words and reasons, held time
and the Entry / Exit direction are worded as on the EOD Report's Trade ideas section.

| Rating | Means |
|---|---|
| clean win | Target reached, and the worst point stayed less than 25% of the maximum loss below zero (or never went below zero) |
| win after drawdown | Target reached after a deeper drawdown |
| stopped | Closed at its stop |
| expired win / expired loss | Held to expiry; judged by the sign of the result (zero counts as a loss) |
| closed by hand | You closed it, or any other exit |

**How far to trust the words.** Every number Claude writes, digits or words, must match
one the app computed — for a suggestion, one of the groups it cites; a paragraph or
suggestion that does not is dropped and a line says how many were. So every figure in it
is one the app computed, but whether Claude used it with the right subject (or sign) is
not checked, so read the table beside the sentence. A group with a handful of trades is
a note, not a finding.

**When Claude is unavailable** the document is still written with every number and one
line saying the assessment is missing, and the job ends as failed so the failure alert
reaches you. **When the Ledger view is missing or holds no rows at all** (the stack is
down) nothing is written, so an empty week never replaces a real one.

**When to use it.** On Fridays, to decide whether a kind of idea deserves its place; it
changes nothing by itself.

### Related pages

[Paper Ledger](#paper-ledger) · [Paper Account](#paper-account).

---

## Blog

*Menu: ACCOUNT → More → Blog · Route `/blog`*

### What it is

The owner's side of the Blog on the public site: upload an entry, look at the draft
made from it, publish it, and take a published entry back off. An entry is one
self-contained HTML document: a file that carries its own styles and needs nothing
else to display. On the site, the list of entries is at `neuralstrike.co/blog.html`
(**Blog** in the site's menu; typing `neuralstrike.co/blog` goes to the same page)
and each entry has a page of its own at `neuralstrike.co/blog/<address>/`.

Each published entry also gets a picture card, drawn by the blog service. The entry's
page shows it at the top and names it as its link preview, and the private
[Social Cards](#social-cards) page lists it for posting. Unpublishing an entry removes
its card with it.

### Where the data comes from

The page changes nothing itself. Each action is a command to the blog service, which
cleans an uploaded document, keeps it as a draft, and — only on **Publish** — writes it
into the public site's files. The page reads three things the service publishes: the
drafts waiting, the entries published, and its answer to the last command. The
**Preview** is the cleaned document itself, served from the service's own folder
through the private app, behind the login.

### Reading the screen

**Add a draft** takes one HTML file (UTF-8, up to the size printed under the box).
**Replace an existing entry** decides whether the file is a new entry or a new version
of one that is already published.

**Drafts waiting** has one card per draft: where it came from, its size, when it
arrived (Central time), and what cleaning removed. A replacement names the entry it
replaces and starts with that entry's tags. A draft whose typefaces could not all be
copied says so in one sentence.
The four fields are what will be published with it. Up to twenty drafts wait at
once as shipped; past that an upload is refused until one is published or discarded.

| Field | What it is |
|---|---|
| **Title**, **Summary**, **Tags** | What the Blog's list of entries shows for this entry. |
| **Address** | The last part of the entry's web address. The full public address is printed under it. Letters, digits and single hyphens only. A replacement keeps the address of the entry it replaces. |

**Preview** opens the cleaned document in a frame. **Publish** puts it on the public
site at once; **Discard** deletes the draft. **Published** lists the entries on the
site, newest first, each with **Open on the site** and **Unpublish**.

### Why it matters

A document written elsewhere can carry anything. Nothing reaches the public site
without passing through cleaning, a draft you can look at, and your own Publish.

### Caveats and gotchas

- **Nothing is public until you press Publish**, and Publish takes effect at once.
- **Cleaning removes** scripts, forms, event handlers, embedded frames, images, and
  links out to other sites' stylesheets. The typefaces a document asks Google Fonts for
  are copied onto this server; the draft says so when one could not be. Scripts never
  run, in the preview or on the site.
- **Preview before publishing.** Cleaning can change how a page looks.
- **Unpublish removes the page**, and its address stops working. To bring an entry
  back, upload its file again.
- **Publish is greyed out** while the title is empty or the address cannot be used,
  and the reason is shown in red under the address (the title first, if it is empty).
- **With "Write entries to the site" switched off** in Settings, Publish and Unpublish
  change nothing on the public site and the message says so: an unpublished entry
  stays up. Switched back on, the site catches up within the refresh time set there.
- **On the site an entry is shown inside a frame** that runs no scripts, under the
  site's own menu. A link in an entry that leaves the page opens in a new tab.
- **Every upload comes from this page.** A draft's first line reads "Uploaded file".
  Filing a draft directly from a conversation in Claude Chat was designed and is not
  built.
- **If the blog service is stopped**, nothing happens: the control you pressed waits,
  then comes back. [System Status](#system-status) shows whether the service is
  running.
- This page exists only in the private app; the public live screens cannot reach it.

### Related pages

[Social Cards](#social-cards) · [System Status](#system-status) · [Settings](#settings).

---

## Social Cards

*Menu: ACCOUNT → More → Social Cards · Route `/social`*

### What it is

Every picture card the app has made for the public, with the buttons to post them. Two
more tabs hold the composer for one-off posts on the app's X account (**Write a post**)
and the log of everything the app has posted (**Post history**). It replaces the old Post to X page: `/x` now
forwards here.

A card is one image per market report, published blog entry or posted trade idea. The same image is
what X, Discord and Telegram show, what the website's trade ideas strip and each blog
entry page show, and what a pasted link to a blog entry previews as. The essentials of
each card (ticker or title, the strategy or summary, the payoff or grade) sit in the
middle strip of the image, so Instagram's profile grid, which crops to that strip,
still reads on its own.

### Where the data comes from

The page draws nothing and posts nothing itself. The blog service makes a blog entry's
picture from the uploaded text; the options service makes a market report's picture
before it puts the report's page up, and draws a trade idea's card when it posts the
idea. A report's or entry's picture is planned by Claude, drawn by the app and checked
by a second Claude against the text; one that does not pass is replaced by a plain card.
The lists are `blog:social_cards`, `options:social_cards` and `options:report_cards`,
and the page reads all three. The image files are served to the
page by the private app from the site's own folder. The composer's **Post from the server** sends an `x_post`
command to the options service, which fits the text, attaches the image and posts it;
every attempt from any source is recorded to the `options:x_log` cache (the newest
100), which the log table reads.

### Reading the screen

One card is open at the top, with its text as X and as Facebook and Instagram will get
it. Under it are the filters and the grid. Each card shows its image, its kind, the
publish time (Central), the title and whether its windows were opened from this page,
with three buttons.

| Button | What it does |
|---|---|
| **Download** | Saves the card as a JPEG, the format Instagram takes. |
| **Post to X** | Opens X's own post window with the text, link and hashtags filled in, and copies the card to the clipboard. You paste it and press **Post** there. |
| **Post to Meta** | Opens Meta Business Suite with the caption and the card filled in for Facebook and Instagram. You press **Publish** there. It needs the x-poster add-on in that browser. |

Neither button posts anything itself, and neither is logged: the page cannot see
whether you posted. The wording is the same as x-poster's when it opens a new item by
itself.

A **blog** card reaches Instagram or Facebook only through **Post to Meta** (or
x-poster). **Trade ideas and market reports** are different:
once the `meta` block of `shared/notifications.json` is set up, the options service
posts each one to the business's Facebook Page and Instagram account by itself,
right after X, once per network. Each has a page of its own on the site
(`neuralstrike.co/t/…` for a trade, `neuralstrike.co/r/…` for a report): the
Facebook post links it, and the Instagram caption writes its address out. Nothing
on this page sends those posts. The User Guide's Social Cards section has the
setup steps.

The composer: **Text**, **Link** and **Hashtags** make up the post: the text, then a
blank line, then the link and the hashtags on the lines beneath it. The **counter**
measures it the way X does (a link is 23 characters and an emoji or other wide
character 2) and turns red when the post as written is over 280. The **Preview** is the
fitted post: hashtags drop from the end first, and only then is the text cut with an
ellipsis. The link always survives. An optional **Image** (PNG or JPEG, up to 5 MB)
travels with the post.

**Post history**'s **X** table shows, per post, when it was attempted, its source (*Market report*,
*Trade idea* or *Marketing*), its status and the link to the post, or, where nothing
went out, the reason. The **Facebook and Instagram** table under it logs each
attempt there the same way, one row per network.

| Status | Meaning |
|---|---|
| **Posted** | It is on X; the last column links to it. |
| **Dry run** | `x.dry_run` is on, so it was logged and not sent. |
| **Refused** | The app declined to send it: X is disabled, that kind of post is switched off, the daily cap is reached, or the image was unusable. |
| **Failed** | X answered with an error. |
| **Unknown** | The request left, but no answer said whether it landed. |

### Why it matters

Posting a card by hand is slow and easy to get wrong when the image is saved from a
chat app. Here every card is one click from its JPEG and its caption, and the
composer and log show what the app has said in public. A report or trade idea that
did not go out is listed with the reason, rather than simply not appearing.

### Caveats and gotchas

- **Only new posts are listed.** A card is listed only when its post was made on or
  after `[cards] listed_from` (Settings → Configuration). Blog entries and trade ideas
  from before that day have a card on the website for the look of the site but are
  never offered here.
- **Trade idea cards need the site switch.** They appear only while trade ideas are
  published to the site (Settings → General). The page says so whenever that switch is
  off, even while blog cards are listed.
- **Off and dry until configured.** Nothing reaches X until the `x` block in
  `shared/notifications.json` holds the account's keys and is enabled; while
  `x.dry_run` is on every post is logged as *Dry run*. The default hashtags for each kind
  of post live in `x.hashtags`, `max_tags` caps how many any post carries, and
  `daily_cap` limits how many posts go out per day across all sources.
- **Facebook and Instagram ship off and dry too.** The `meta` block ships with
  `enabled` off and `dry_run` on; the hashtags, daily caps and caption wording are
  under Settings → Configuration → *Facebook and Instagram*. With trade ideas off
  the public site an idea has no page, and is not posted to either network.
- **A post is public.** The confirm dialog shows the exact text before anything is sent.
- This page exists only in the private app; the public live screens have no way to post.

### Related pages

[Blog](#blog) · [EOD Report](#eod-report) · [Settings](#settings).

---

## Model Health

*Menu: ACCOUNT → More → Model Health · Route `/model-health`*

### What it is

A report card for the chances the app states. For each one it asks two questions:
did the chance beat simply quoting the usual win rate, and do its inputs still look
like the ones it was built on. It is the first phase of the machine learning roadmap
(`docs/plans/2026-11-14-machine-learning-roadmap.md`), and it only reports: no
chance, rule or page changes because of it, and no corrected figure is shown.

### When to open it

Before trusting a chance more than you did, or after a change in the market that
might have moved what goes into one. A *Does not beat* verdict says the chance has
not earned more weight than the usual rate of its group; a flagged input says the
chance is being asked about conditions unlike the ones it learned from.

### Where the data comes from

The options service builds the view `options:model_health` each trading night as
the last step of the 16:20 scalp job, and on **Recompute**. It reads the chances the
scalp calls froze and their graded outcomes from `scalp.db`, and the captured
signals' short-strike delta and result from `signals.db`. It also writes a dated
report, `services/options_svc/data/model_health/<date>/report.md`, with every number
the page shows.

### Reading the screen

| Column | Meaning |
|---|---|
| **Brier** | The mean squared gap between the chance said and what happened; lower is better. Three decimals, because the differences that matter are often in the third place. |
| **Usual rate's Brier** | The same score for quoting the group's usual win rate, from earlier days only. |
| **Difference (95%)** | Brier minus the usual rate's, with a range from resampling whole days. Below zero the chance was closer. |
| **Days** | Days with results. Each day counts once, however many calls it had. |
| **Inputs** | *Steady*, how many inputs *moved* or *shifted*, or *Too little history*. |

The verdict is *Beats* when the whole range is below zero, *Does not beat* when it is
all above, *Matches* in between, and *Too few days (n of 20)* under the floor. The
**Weekly refit history** row under each scalp chance is the Saturday refit's own
out-of-sample test. Each model's panel below the table lists the said-against-happened
bands and the inputs that moved, with their stability index, the chance a move that
large comes from luck, and the share of missing readings before and now.

### The range forecast (shadow)

The second table is the roadmap's Phase 2: a forecast of the range still to come for
SPY, QQQ and SPX over 30 minutes, 60 minutes and the rest of the session, made every
15 minutes of each past session from bars that had already closed, and judged against
recent realised volatility and the implied move from VIX (VXN for QQQ). It is scored
the night it is computed on every session the store holds, so its verdict needs no
waiting. Read it as evidence for or against building a live forecast, not as a number
to trade: it says how far, never which way, and no rule reads it. Its inputs
check skips the volatility levels, which move in long stretches and would always read
shifted.

Since 2026-12-26 the same forecast is also made **during** the session, every 15
minutes, and shown on the app's Expected Move page and in the first-hour and midday
market reports. The table's last three columns (**Said live**) score those forecasts
exactly as they were said, against the range that followed. That is the honest test:
the nightly score replays history, the live one cannot. Until the live columns read
*Beats* over 40 days the forecast stays a shadow figure.

### The exit chance (shadow)

The third table is the roadmap's Phase 3b. At each mark of a closed captured credit
signal, it scores the chance the trade still reaches its profit line before its loss
line, against the rate by how far it had already travelled. That opponent is hard on purpose: for 0-DTE, distance alone explains most
of the outcome. A *Beats* here is the evidence an advice chip on open positions would
need; until then the table is a record, and no exit rule reads it. Every trade is judged
by one fixed rule (up a quarter of the credit before losing all of it), so outcomes from
before and after a change to the exit rules can be compared.

### The entry chance (shadow)

The fourth table asks the earlier question: from what was known when a trade was
entered, how likely was it to reach its profit line before its loss line? It scores
Swing, 0-DTE and Income signals and the trade ideas separately, because they behave
differently. It has two opponents. The usual win rate is the easy one. The app's own
entry score is the one that matters: a model that beats the first but not the second
has only relearned the score. It takes *Beats* against both, over 40 days, before a
chance on a signal or a different order of trade ideas is worth discussing.

### Stated chances (shadow)

The fifth table takes each chance the app states and asks whether it came true, using
the event the chance is really about: a scalp reaching its target, a short strike
finishing out of the money, a trade idea ahead at expiration. It then asks whether a
correction learned from earlier trades would have been closer. The second comparison
matters as much as the first. A correction that beats the stated chance but not the
usual rate has only flattened it, which means the chance was telling you nothing. The
table shows scores, never a corrected chance, and no figure on any other page changes.

### Alert quality (shadow)

The sixth table is the roadmap's Phase 4, flow half. Every flow alert is now kept
for good (the alert list itself lasts a day, and the contract-level history 20
sessions). For each type it asks whether the half hour after an alert ran wider
than that symbol's usual range at that time of day, and compares that with the
same symbol's other half hours the same day. The comparison is the point: alerts
fire on busy days, and a busy day widens every window, so only a gap between the
two says the alert itself told you something. It is the number that would decide
whether HIRO and big delta earn a place in the rankings or a phone push; until it
reads *Beats* over 40 days, nothing changes.

## User Manuals

*Menu: ACCOUNT → More → User Manuals · Route `/manuals`*

Links to the five manuals, each opening in a new tab:

| Manual | For |
|---|---|
| **User Guide** | Operating the app, task by task. |
| **Reference Guide** | This document — what each tab does and why it matters. |
| **Technical Reference** | Every formula, weight, threshold and cadence. |
| **API / Developer Reference** | Contracts, the Redis bus, service commands, proxy endpoints. |
| **Options Glossary** | Plain-English definitions of every term the app puts on screen. |

Word (`.docx`) copies sit alongside the HTML under `docs/manuals/`.

---

# HELP

## How to Use This App

*Menu: HELP → How to Use This App · Route `/guide` (on the public site, `/how-to-use`)*

A plain-English tour of the site, written for someone opening it for the first time.
It is the one row under the **HELP** caption, at the end of the menu, and it is
published on the public site as well as in the app.

| Part | What it covers |
|---|---|
| **The introduction** | What the system does, that every position is paper money, and that times are Central. |
| **What do you want to do?** | A search over every page and word below; it hides the rest of the page while it is in use. |
| **A good first visit** | Six pages in a sensible order, each a link. |
| **Getting around** | A small picture of the screen: click a part to read about it. It covers the menu and its headings, group tabs, the top bar, the countdown and market pill, live updating, sorting and symbol links, and the website links at the menu's foot. |
| **What the colours mean** | Green, red, amber and grey. |
| **Every page, and how to use it** | A tile for each page under its menu heading. Click one for its details, beside the tiles or, on a narrow window, under the tile: what it is, how to use it, where it sits in the menu, and an *Open this page* link. In the app that is every page of the menu, the ACCOUNT section included; on the public site a page it does not publish is left out. |
| **Words you will see** | A short glossary of the trading terms the pages use. |

It reads no data and writes nothing. The text is written for the public site's
visitor, so it describes the pages without the app's owner-only controls; their
hover help covers those.

### Page tours

Every page the public site publishes has a narrated tour. The **Play tour** button
(▶ in a circle, in the top bar left of the countdown) dims the page and moves a
spotlight over each part in turn while a recorded narrator explains it; the
caption beside the spotlight shows the same words. The card has **Back**,
**Pause/Play**, **Next**, a sound switch and **✕**; the arrow keys, Space and Esc do
the same. The tour moves on by itself when each line ends. On this page, each page's
details have a **Watch the tour** link, which opens the page and offers its tour (a
browser plays no sound until you click, so it asks first).

A tour only points: it clicks, types and changes nothing, and a part the page is
not showing is skipped. The narration is recorded ahead of time (Microsoft's
*Aria* voice, the same as the Desk's spoken alerts) and served as ordinary files,
so the site calls no speech service while you watch. The words live in
`webgui/tours.py`; `tools/build_tour_audio.py` re-records them.

---

# SYSTEM

Three machine-level controls and **Sign out**, pinned to the bottom of the menu. None
of them is part of a trading workflow, which is exactly why they are separated.

## System Status

*Menu: bottom of the rail · Route `/status`*

### What it is

A live health board for every part of the stack, plus a check that each service is not
merely running but actually *publishing*.

### Reading the screen

**Data feeds** — under the cards. One line, *Schwab only*, while the second market-data
feed (tastytrade) is off, which is how it ships. With it in *shadow* or *on* it lists the
mode, each feed's state and reason, who serves which symbols, which symbols are warm or
cold, subscriptions used per connection, switches per symbol, and in shadow how many
contracts the two feeds' chains share. *Fallbacks* and *Schwab bad Greeks* appear only
when a feed flapped. Open it when a chain looks wrong or Schwab has
had a bad day; it is read-only.

**Component cards** — one per process:

| Component | Tier | Port |
|---|---|---|
| Redis (bus backbone) | 3 | 6379 |
| schwab-proxy (market data / auth) | 1 | 8100 |
| tastytrade API (second market data feed) | 1 | none of its own: it is read through the gateway, and says *Off* while the feed is switched off |
| sentiment_svc | 2 | 8210 |
| options_svc | 2 | 8211 |
| portfolio_svc | 2 | 8212 |
| trade_svc | 2 | 8213 |
| market_svc | 2 | 8215 |
| news_svc | 2 | 8216 |
| blog_svc | 2 | 8217 |
| xfeed_svc | 2 | 8219 |
| webgui (this app) | 1 | 8500 |
| webgui_live (public live screens) | 1 | 8501 |

Each card shows online/offline, a health message, and a **Restart** button
(`systemctl --user restart`; for the public website once it runs as a system unit,
`sudo -n systemctl restart` through its one sudoers grant) that stops the component
and starts it again. **Every
Restart is confirm-gated**, and the dialog's wording depends on which one: restarting
**the web app itself** disconnects the page you clicked from, and restarting the
**Schwab gateway during market hours** takes market data away from the whole stack for
those seconds — every other card gets the plain "back in about fifteen seconds"
wording. **Restart on the tastytrade card** stops no process: the gateway signs in to
tastytrade again and rebuilds that feed's connections, and a refused sign-in changes
nothing. When that card says tastytrade refused the credentials, the automatic tries
have stopped and the client secret or refresh token must be replaced on the server. Redis carries no Restart at all: it is a *system* unit a user-scoped
`systemctl` cannot reach. The proxy card additionally shows **Schwab auth** status,
including how long the 7-day sign-in has left, with a **Re-authorize** button. The
button opens a dialog in the app: log in at Schwab in a new tab, copy the address of
the page Schwab then sends you to (it does not load), come back and press **Paste and
sign in**. The web app hands that address to the gateway itself, so renewing the
sign-in works from any browser signed in to the app, a phone's included, and needs no
Tailscale. `/status?signin=1` opens the page with the dialog already open; it is the
link the daily sign-in warning carries.

**Published data freshness** is the more informative half. It lists each domain's latest
cache write with a version number and an age. **A service can be "online" and still not
be publishing** — this table is what catches that.

> Freshness is judged only when a publisher is actually **due** to run. The scanner only
> scans during the session, so overnight and at weekends its age is left alone rather
> than reported as a fault. Views that publish around the clock are checked around the
> clock, with a longer allowance outside market hours.

### Why it matters

Almost every "this page is broken" symptom in this app is a service that has stopped
publishing. Reloading the browser cannot fix that. This page turns a five-minute
investigation into a five-second one: find the stale row, restart that service.

**The order matters when restarting.** Redis first, then the proxy, then services, then
the web app. A service restarted while the proxy is down will start and then fail to
fetch anything.

### Caveats and gotchas

- The Schwab **refresh** token is the fatal one. `token_expired: true` on the proxy is
  routine — it auto-refreshes. A missing or expired *refresh* token needs
  **Re-authorize**.

### Related pages

[Settings](#settings) (API call counts) · [Stop All Services](#stop-all-services).

---

## Settings

*Menu: bottom of the rail · Route `/settings`*

### What it is

Every preference in the app, plus two things that are genuinely useful rather than
cosmetic: **API usage** and **Maintenance**.

### Reading the screen

**Scanner alerts.** Enable the chime, pick the sound and volume, restrict alerts to
market hours, and set a **minimum score to alert** — the most useful knob here, because
it is what stops the app interrupting you for mediocre signals.

> Browsers block audio until you interact with the page. **Test sound** — or **Test
> voice** — unlocks it.

**Spoken alerts (Desk).** Whether the Desk announces new flow alerts
and symbols joining the Opportunity Board out loud — one
main switch plus one per section — which of six neural voices does it, and how loud.
**Test voice** speaks a sample and doubles as the audio unlock. Note what is *not*
here: a market-hours toggle. Spoken alerts reuse the one in **Scanner alerts**, so
the two can never disagree about when the app is allowed to make noise.

**Desktop notifications.** A toggle plus a permission grant.

**Flow alerts.** Whether put/call premium crossovers and unusual activity alert you.

**Captured trade auto-management.** Whether captured signals are actively managed —
take the profit at +50%, the profit trail, deferred delta cuts on recoverable trades,
auto-close on the exit rules. Off leaves them advisory.

**Manual paper: break-even lifecycle (experimental).** Opts the paper Account into
arming break-even at +50% of credit instead of taking profit there, then riding toward
full credit under a break-even stop and the profit-lock ladder. Off (the default) keeps
the plain take-profit at +50%, which the 2026-11-13 replay measured as the better of
the two. The profit trail applies either way.

**Show the ticker.** The scrolling marquee at the bottom of every page, led by the
latest published market report's headline. **Turning it off only hides the
marquee** — the report summary behind it also feeds the Desk's Market report button,
so `market_svc` keeps reading it whenever a new report is published, whether or not
the marquee is showing.

**Appearance tab.** Every colour and font in the app, grouped as surfaces, text,
fields, buttons, status colours, charts, Dealer Positioning, type and menu, with a
live preview that shows an unsaved colour before anything else does. The **Dealer
Positioning** group is the heat map's four colours, two a side and both rows in
the same order: the put or call colour first, for the largest values (the
strike bars on every tab, walls, hedge panel, gravity well, ridge plot and contour
lines also use it), then its low colour, for the smallest. The heat map
grades between them. **Restart now** restarts both the app and the public live
screens, which show the same colours. The preview draws
the resulting scale. **Save changes** writes an
override in `config/local/theme.toml` (the shipped `config/theme.toml` is never
edited) and **Restart now** applies it to every screen; **Reset to shipped values**
(confirm-gated) removes the override.

**Configuration tab.** Every trading setting the services read from `config/*.toml`
— scanner floors, exit rules, the paper books' per-trade loss caps, flow-alert thresholds,
session windows and scheduled-job times, symbol lists, local market data, the sector
map and commissions — grouped by purpose, each with a plain-English explanation, its unit and
its allowed range. Open it when you want to tune how the app trades or alerts
without a code change. Saves are overrides in `config/local/` (so Reset always
restores the shipped value and updates never overwrite yours), and **Save** offers to
restart the services the change affects — during market hours it warns that
restarting the options service costs gamma-collection minutes.

One category, **Local market data**, is about the Schwab call count itself. It
decides whether the app's Schwab gateway may answer a repeat request from data it
already fetched instead of asking Schwab again. Its **Mode** ships on **Shadow**: every
request still goes to Schwab, and the gateway only counts what it could have reused.
**On** answers those repeats locally; **Off** switches the feature out entirely. The
same category holds two more switches, both off as shipped — the scanner fetching one
wide option chain per symbol in place of three, and watchlist symbols being fetched
every third minute in place of every minute. Its changes apply at once, with no
restart. None of it has been measured on the live system yet.

**API usage.** Outbound **Schwab** calls counted at the gateway per actual HTTP request
(including retries), and **Claude (Anthropic)** calls counted at each call site — Gamma Analyze among them — for today,
the last 7 days and the last 30 days. **Answered locally today** is the number of
requests the gateway answered from data it already held, so they never went to Schwab
and are not in the Schwab counts. It stays at zero while Local market data is on
Shadow.

**Maintenance.** **Vacuum GEX history DB** compacts the intraday options database, with
an optional purge-first switch, and reports the before-and-after size. The confirm
**names whether that switch is armed** — with it on, every saved GEX session but the
last five is deleted before the compaction runs.

### Why it matters

**API usage is the section to actually look at.** The app makes on the order of tens of
thousands of Schwab calls per day, dominated by the 1-minute gamma collection and the
Macro Board's ~3-second polling. Schwab rate-limits, and a stack that trips the
limit degrades in ways that look like unrelated bugs. This page tells you the real
number before that happens. The Claude counter does the same for money.

**Minimum score to alert** is the difference between an app that helps and one you mute.

### Caveats and gotchas

- Counters are **forward-only** and start when the relevant process restarts — they are
  not historical.
- **Vacuum locks the database for minutes.** Run it after hours; the tool refuses while
  the collector is active.
- Appearance changes need the web GUI to restart *and* a hard browser refresh.

### Related pages

[System Status](#system-status) · [Flow Alerts](#flow-alerts) ·
[Captured Signals](#captured-signals).

---

## Stop All Services

*Menu: bottom of the rail, the red-outlined button · Route `/terminate`*

A confirm-gated stop of the entire local stack — the gateway, all eight services, the
web app itself, and the public live screens on `live.neuralstrike.co`, which go dark
with it. **Redis is deliberately left running**, because it is a *system* service
this app does not own.

After confirming, this page stops responding. That is expected: it has just stopped the
program serving it.

Restart with `systemctl --user start trading-prod.target`. Once the public site runs
as a system unit under its own user, it is started with
`sudo systemctl start trading-prod-webgui_live` as well.

**The confirmation is a step-up, not just a click.** The dialog asks for the current
6-digit code from your authenticator app — press **Enter** in that box or click
**Stop everything** — and the stop runs only when that code verifies. A wrong,
missing or already-spent code refuses the stop, says which it was (you are already
signed in, so there is nothing to be coy about) and **leaves the dialog open**, so
you can wait for the next code and try again; a dialog that closed on a refusal
would read as "done". The code is
recorded as used against the same counter the sign-in form checks, so one code
cannot do both jobs.

Why this control and no other: the app is reachable from the internet behind a single
session cookie, and a stolen cookie or an unlocked phone would cost the rest of the
trading day — the session's options collection and a live stream dropped mid-broadcast.
Rescue's **Apply** is deliberately *not* gated this way; a code demanded everywhere is a code nobody reads.

It is rendered as a danger-outlined button, and **Sign out** sits below it — on a
phone the bottom edge is the easiest target, so the harmless control takes that slot
and an overshoot costs a re-login rather than a trading day.

---

## Sign out

*Menu: the last row of the rail · Route `/logout`*

Ends this browser's session and returns you to the sign-in form. It clears **both**
credentials the app issues: the session (12 hours, or 30 days when **Keep me signed in
on this device for 30 days** was ticked at sign-in), and the *trusted device* token —
so the next sign-in on this machine asks for the password and the authenticator code
again. That is the reason to use it on a borrowed or shared browser: a 30-day session
left there is the app, for a month, to whoever sits down next.

The sign-in's second step can also be a tap on your phone instead of the code: leave
the code empty, and approve the number the page shows from the ntfy notification,
inside the app on a phone that is already signed in. Setting it up is in the User
Guide's sign-in section.

It signs out this browser only. The tokens are stateless by design, so there is no
"sign out everywhere" button here — other devices stay signed in until their own
tokens expire.

**It stops nothing.** Services, collectors and scheduled scans
all keep running; signing out only ends your view of them. The page directly above it
in the rail is the one that stops things.

---

# Appendix A — Subtab index

Pages carrying their own subtab row, and what each subtab does.

| Page | Subtabs |
|---|---|
| **Option Signals** | **0-DTE** (expiring in 0 to 4 days) · **Swing** (multi-day credit spreads) · **Directional** (single-leg longs and shorts, scored on a *different*, non-comparable scale) |
| **Dealer Positioning** | **Gamma** (hedging intensity) · **Charm** (time decay of hedges) · **Delta** (directional exposure) · **Vanna** (volatility sensitivity) |
| **Net Premium & Flow** | **Net Premium** (net premium, up to 28 symbols) · **Flow** (call vs put premium ribbon) · **Open Interest** (open contracts by strike and expiration) |
| **Simulator** | **Price & Time** (price and time sliders) · **Volatility** (volatility multiplier) · **History** (real historical path) |
| **Trade Analyzer** | **Overview** · **Evidence** · **Rank Board** · **Trade Plan** (four screens sharing one symbol bar) |
| **Portfolio** | **Holdings** · **Sectors** (weights vs S&P) · **Performance** (graded positions) |
| **Rescue** | **At-Risk Board** · **Ad-hoc Trade** |
| **EOD Report** | **Summary** · **Detailed** (`/eod/detail`) · **Weekly idea review** (`/eod/weekly`, a button on the report) |
| **Settings** | **General** · **Appearance** (Surfaces · Text · Fields · Buttons · Status colours · Charts · Dealer Positioning · Type · Menu) · **Configuration** |

# Appendix B — Refresh cadences

What updates when. All times US Central.

| What | Cadence | Window | Notes |
|---|---|---|---|
| Macro Board | **3 s** | Regular hours | 15 s off-hours; 60 s at weekends |
| Portfolio P/L | **2 s** | Streaming | Full rebuild every 10 min (hourly off-hours) |
| Gamma collection | **1 min** | 08:00–15:20 | ~90 symbols; five series each. A poll that overruns its minute skips the next one |
| Flow-alert detection | **1 min** | With the gamma collection | |
| Opportunity Board | **1 min** | With the gamma collection | Spot/Day % overlaid on the ~30 s header tick |
| Sentiment composite | **2 min** | Market hours | Kept at the closing reading after the close; 15 min before the open |
| Dealer Positioning page | **with each collected minute** | | The page checks for new data every 2 s and repaints only when there is some |
| Option Signals auto-scan | **15 min** | 08:00–15:15 | |
| Market Trend | **15 min** | | |
| Market Regime | **5 min** | Market hours | Holds the last read outside them |
| Captured-signal management | **5 min** | Market hours | If enabled in Settings |
| Term structure (gamma) | **5 min** | | The widest chain in the system |
| Manual Paper Account cycle | **hourly** | 09:00–14:00 | No 15:00 run |
| Sector & industry refresh (P/C, trends) | **hourly** | 08:38–14:38 | At :38, clear of the scanner's :30 and :45 runs |
| Income Window board | **once daily** | 08:52 | After the 08:45 scan finishes |
| Opening Scalp | **once daily, then every 15 min** | 08:36, then 08:51–13:51 | The 08:36 call, then a fresh call every quarter hour |
| Trade idea posts | **10 a session** | 08:40–11:40 half-hourly, then 12:40, 13:40, 14:40 | |
| Market read (Desk) | **15 min** | | |
| New highs / lows (Macro Board) | **1 min** | 08:45 to 15 min after the close | Runs 15 minutes behind the market; once more just after that |
| System Status | **15 s** | | The page re-checks every component by itself |
| Gamma Analyze briefings | **4× daily** | Premarket · ~18 min after open · midday · close | |
| Momentum cascade | **nightly** | 16:20 | Daily bars change once a day |
| Sector Rotation / RRG | **manual** | | Cached; press Refresh |
| Trade Analyzer | **on demand** | | |
| Symbol look-up | **on demand** | | Only on opening a name the app does not scan, or on Refresh; kept 15 min |
| Alert/badge watcher | **2 s** | | In the browser, on every page |

# Appendix C — Moving between pages

The app has explicit hand-off buttons. Knowing them turns separate screens into one
workflow.

| From | Action | To | What carries across |
|---|---|---|---|
| Option Signals · Strategy Finder | **Calculator** | Calculator | Symbol and all legs (the chain loads first, then the legs apply) |
| Option Signals · Strategy Finder | **Paper trade** | Paper Ledger | The trade, as a paper entry — if it fits the ledger's risk limits; a message answers either way |
| Option Signals · Strategy Finder · Paper · Captured · Calculator | **Expected Move** | Expected Move (new tab) | Symbol, expiry and strikes |
| Calculator ⇄ Simulator ⇄ Expected Move | *(nothing to press)* | the other pages | One shared position: symbol, strategy, legs, selected expiration — whichever page was edited last (the Expected Move shares the symbol, expiry and strikes) |
| Flow Alerts | **Dealer Positioning** (beside the chosen symbol) | Dealer Positioning | The chosen symbol |
| Symbol | **→ Dealer Positioning** (names the app collects only) | Dealer Positioning | The dossier's symbol |
| Opportunity Board | **click a symbol** | Symbol | That row's symbol |
| Symbol | **Find trades** | Strategy Finder | The dossier's symbol; the scan starts straight away |
| Calculator | **Open in Simulator** | Simulator | The position on screen |
| Trade Plan | **Find strikes** · **Open in calculator** | Strategy Finder · Calculator | The symbol and horizon; the plan's own legs |
| Desk | **click the Regime tile, a sector chip, an Opportunity board row or a Flow alerts row** | Sentiment · Bull / Bear Map · Opportunity Board · Flow Alerts | Nothing: each opens the full page |
| A trade's detail panel | **Send Live Order** (only while live orders are switched on) | The order ticket | That trade, to be previewed by Schwab before anything is sent |

Calculator and Simulator both **persist their full state** across navigation — symbol,
strategy, legs, slider positions and active tab — so moving away and back does not lose
your work.

# Appendix D — Glossary

Terms the app uses without defining them on screen.

**0-DTE** — expiring today. Maximum time decay, maximum gamma risk. ⚠ Option
Signals' **0-DTE tab** is named for this but spans **0–4 DTE**, so a position opened
from it is not necessarily flat by the close.

**ADX** — Average Directional Index. Trend *strength* regardless of direction. Above
~25 is generally read as trending.

**Breadth** — how many stocks participate in a move. Advancing minus declining issues.
A rally on weak breadth is narrow and historically less durable.

**CCS** — call credit spread. Sell a call, buy a further one for protection. Profits if
price stays below the short strike. Mildly bearish.

**Charm** — how an option's delta changes as time passes with price unchanged. Drives
dealer hedging near expiration.

**Credit spread** — sell one option, buy a cheaper further-out one. You collect a credit
up front; the maximum loss is the strike width minus the credit.

**Delta** — how much an option's price moves per $1 of underlying move. Also a rough
proxy for the probability of finishing in the money.

**DEX** — dealer delta exposure. The dealers' aggregate directional position in dollars.

**DTE** — days to expiration.

**Gamma** — the rate at which delta changes. High gamma means hedges go stale quickly.

**GEX** — gamma exposure. See [Dealer Positioning](#dealer-positioning).

**Gamma flip** — the price where aggregate dealer gamma changes sign. Above it, hedging
damps moves; below it, hedging amplifies them.

**IC** — iron condor. A call credit spread and a put credit spread together. Profits if
price stays in a range.

**IC (in the Trade Analyzer)** — *information coefficient*, a measure of how well a
factor predicts forward returns. Unrelated to iron condors; context distinguishes them.

**Implied volatility (IV)** — the volatility the option's market price implies. Higher
IV means richer premium and wider expected ranges.

**IV rank** — where current IV sits within its own recent range, 0–100. High IV rank is
the environment for selling premium.

**Max pain** — the strike at which the largest total value of options expires worthless.

**MTF** — multi-timeframe.

**Open interest (OI)** — contracts currently outstanding. Updated once a day.

**PCS** — put credit spread. Sell a put, buy a further one for protection. Profits if
price stays above the short strike. Mildly bullish.

**PoP** — probability of profit, model-derived.

**Profit factor** — gross profit divided by gross loss. Above 1.0 is profitable; below
1.0 is not.

**Put/call ratio** — put volume divided by call volume. Often read contrarian at
extremes.

**RS-Ratio / RS-Momentum** — relative strength against a benchmark, and its rate of
change. The two RRG axes.

**Term structure** — how implied volatility varies across expirations. Inverted
(near-term above longer-term) signals stress.

**Theta** — the daily value lost to time decay. Positive for premium sellers.

**Vanna** — how delta changes when volatility changes.

**Vega** — how much an option's price moves per 1-point change in implied volatility.

**VIX** — the market's expected 30-day S&P 500 volatility, from SPX option prices. See
Cboe's [methodology](https://cdn.cboe.com/api/global/us_indices/governance/Volatility_Index_Methodology_Cboe_Volatility_Index.pdf).

**Wall (call / put)** — the strike carrying the largest option exposure. Acts as
resistance or support because dealer hedging concentrates there.

# Appendix E — Further reading

External sources for the concepts this app assumes.

| Topic | Source |
|---|---|
| Dealer gamma exposure | SqueezeMetrics, *Gamma Exposure (GEX)* (2017) and *The Implied Order Book* (2020); vendor explainer at [SpotGamma](https://spotgamma.com/gamma-exposure-gex/) |
| VIX and volatility indices | [Cboe VIX products](https://www.cboe.com/tradable-products/vix/) · [VIX methodology (PDF)](https://cdn.cboe.com/api/global/us_indices/governance/Volatility_Index_Methodology_Cboe_Volatility_Index.pdf) |
| Relative Rotation Graphs | [relativerotationgraphs.com](https://relativerotationgraphs.com/) · [StockCharts RRG documentation](https://help.stockcharts.com/charts-and-tools/other-charting-tools/rrg-charts) |
| Momentum and its crashes | Daniel & Moskowitz, *Momentum Crashes*, Journal of Financial Economics (2016) |
| Options mechanics, exercise and assignment | [The Options Industry Council](https://www.optionseducation.org/) |
| Black-Scholes and the Greeks | Hull, *Options, Futures, and Other Derivatives* — the standard reference |

---

*This guide describes what the app does and how to read it. For the formulas behind the
numbers see the **Technical Reference**; for operating instructions see the **User
Guide**; for the integration surface see the **API / Developer Reference**.*

*Nothing in this document is financial advice.*
