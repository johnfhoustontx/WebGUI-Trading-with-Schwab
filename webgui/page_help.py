"""Per-page "idiot's guide" help text.

Shown in a 2-second hover tooltip on the nav drawer items and the top tab strip
(``main._help_tooltip``), keyed by the page's active route. The old header ``?``
button is retired. Each value is Markdown — keep it short, plain,
and focused on (a) what the page is for and (b) how changing the key parameters
changes the outcome. ``help_md(active)`` returns the guide for a route (or a
sensible default).
"""

# The 0-DTE close projection explained. Its own constant because it is BOTH part
# of the Gamma page's hover guide (below) AND rendered on the page itself, in a
# collapsed "How to read the 0-DTE close projection" expander beside the charts —
# the hover tooltip is ``pointer-events: none`` and clips to the space under its
# nav item (measured: ~466px of a ~1400px guide), so long-form detail parked there
# alone is unreachable. One constant, two surfaces, no drift.
PROJECTION_HELP_MD = """
**The 0-DTE close projection** (only on names with options expiring **today** —
$SPX, $NDX, SPY, QQQ, IWM, AMD; absent everywhere else). Options expiring today
lose delta just from the clock running out, even if price never moves. Three
displays show that same drift three ways:

- **"Projected close" outlines** (amber outline on the bars) — *which strikes
  move.* Each outline is that strike's net **after** its own drift. Outline
  **reaching past** the solid bar = hedging demand there **grows** into the
  close; **pulled back inside** = it **fades**. A strike with no outline holds no
  expiring-today interest at all (that's different from "no drift").
- **Proj. flip** (amber dashed line, on all four views) — *where the crossing
  ends up.* **The gap between it and the actual flip is the drift measured in
  price** — that's why both are drawn. A small gap means the clock won't move the
  battlefield today; a wide one means the level dealers defend is migrating.
  It's a **delta** level, so compare it to the **delta** flip — the gamma flip is
  a different curve and can sit ten-plus points away.
- **0-DTE hedge pressure** (the small green/red panel under the heat map) — *how
  big, and which side.* Green = dealers must **buy** the underlying into the
  close to stay hedged; red = **sell**. Plotted in billions of dollars. The
  moment worth watching is the bar flipping sides mid-session.
- **What you're assuming:** spot stays put, open interest stands still, and only
  time passes. It answers *"if nothing else happens, where does hedging demand
  land at 3:00?"* — a **baseline, not a forecast**. Any real move rewrites it,
  which is why it recomputes every minute. Read it as context (knowing dealers
  owe $3B of buying tells you how a drift higher gets funded), not as a signal on
  its own.
"""


HELP_MD: dict[str, str] = {
    "/desk": """
**Desk — the simple version**

The **home page**. One screen answering, top to bottom, the four questions you ask
in order: *what is the market doing · where is the structure · what should I act
on · what is being said.*

- **Countdown** — the time to the close, or to the next open, is at the very
  top right of every page, beside the **market pill**. The pill is green for
  **Market open** (08:30 to 15:00 CT), amber for **Overnight** (20:00 to 03:00),
  **Pre-market** (03:00 to 08:30) and **Post-market** (15:00 to 19:00), and grey
  for **Market closed** (19:00 to 20:00, weekends and holidays). After its word
  the pill names what starts next where the countdown does not already:
  *Overnight 20:00* while closed, *Pre-market 03:00* overnight, *Ends 19:00* in
  post-market, with the weekday when it is days away (*Overnight Sun 20:00*).
- **Freshness dot** — beside the **Updated** stamp: green when the dealer data
  is live, amber when it is stale or its age is unknown; hover it for the age.
- **Top strip** — three **gauges**, each a half dial of five coloured
  segments with a needle:
  **Sentiment** (where the sentiment score sits — Bearish / Leans Bearish /
  Neutral / Leans Bullish / Bullish),
  **Trend** (the trend score — Strong Down / Down / Flat / Up / Strong Up)
  and **Momentum** (which way the sentiment score has moved in three sessions —
  Falling Fast / Falling / Flat / Rising / Rising Fast).
  On all three the left end is red and the right end is green.
  Then **Regime**: five panels — Balanced (two-sided flow), Whipsaw (chop, no
  edge), Trending (directional persist), Breakout (range expansion), Stressed
  (forced selling). The current regime's panel is lit, and a lit Trending
  panel is green when the trend is up, red when it is down, and grey with a
  flat line when no direction is named (mixed); the light sweeps across
  all five when the page opens and when the regime changes, then settles. All
  five dim means no regime is committed yet.
  The **needle** is today's reading. On Sentiment and Trend the small **W**
  and **M** pointers on the rim are the week and month readings. A dimmed
  gauge with no needle has no reading yet. Sentiment and Momentum are the
  Sentiment page's Bias and Momentum, read off the same composite score; the
  Desk never computes its own. **Hover a gauge** for the reading in words,
  its numbers, and a sentence on what it means; the Regime hover also names
  the direction (Rallying, Retreating…).
- **Overnight** — one line from 20:00 to the open, Central, in the private app
  only. **Move** is how far /ES, SPY and QQQ have gone since the close.
  **Night's range** is Quiet, Usual or Wide against the 20 nights before, read to
  the same hour; wide nights have tended to go before wider days. **Path** is
  Rising, Falling or Sideways, and has not told which way the day went. The gauges
  and the regime stay at the close; nothing else in the app reads this line.
- **Bull / Bear sectors** — a chip for each of the eleven sectors, and every chip
  shows **two different time frames at once**. The **colour, and the order left to
  right, are today**: whichever sector is doing best on the session sits first.
  The **thin line down the left edge is the last three months** — hover a chip and
  it spells that out in words. **The two often disagree, and that is the most
  useful thing on the strip**: a sector that has led all quarter but is red today
  is being sold into, and one that has lagged all quarter but is green today is
  where money went this morning. **Rising · Leading** means going up *and* beating
  the S&P; **Falling · Leading** means going down, just less than the index — the
  reading a relative-strength screen mistakes for a buy. The small line under the
  count says what the strip is sorted by, and the count itself names its time
  frame ("4 of 11 sectors rising and leading **today**"). Chips only change places
  when a move is big enough to matter, so the strip does not shuffle under your
  eye. Click one to open the full **Bull / Bear Map**, which always shows the
  three-month view.
  ⚠ **Before the opening bell — and at weekends — there is no session move to
  read yet**, so every chip falls back to the three-month view and the strip says
  so under the count. A colour you see pre-open is **not** a statement about
  today.
- **Dealer positioning** — one row each for **SPX, SPY, NDX, QQQ**: price, the
  **floor**, a little bar showing where price sits **between the walls**, the
  **ceiling** (the put and call walls — each coloured like its marker on the bar,
  and the ceiling only caps price while price is below it), the **flip level**
  and how far price sits from it, and net gamma exposure. Under *dealer mode*,
  *Long gamma · pins* means dealer hedging tends to **hold** price near those
  levels; *short gamma · runs* means it **amplifies** moves instead. **/ES** and
  **/NQ** join the list when the futures are switched on.
- **Opportunity board** — the hottest names right now, with what makes each one
  interesting, its at-the-money implied volatility and whether that is rising or
  falling, and a setup tag when one is active. The panel says how many it is
  showing.
  The **Buy / Neutral / Sell** counts in its header are the same ones the
  Opportunity Board page shows, and they cover **every symbol on the watchlist**
  — not just the few rows listed beneath them. So "Buy 12" over six rows is not
  a contradiction: twelve names are rated Buy, and you are looking at the
  hottest handful of all of them.
- **Flow alerts** — the newest unusual-options events, one line each: when,
  which symbol, what kind, what traded, its size and how unusual it was. It is the
  top of the **By time** list on Flow Alerts. The small square says **call**,
  **put** or, in grey, dealer hedging: Schwab publishes no time-and-sales tape,
  so nobody *knows* who started a trade. Under a row that names one contract
  there may be a thin bar: the app's **estimate** of how much of that contract's
  volume today was **bought** (white), **sold** (grey) or **unknown** (the empty
  rest). It is read from where trades printed against the bid and the ask, so
  treat it as a lean, not a fact, and when the unknown part is large the estimate
  is thin. Hover the bar to read it in words, with what has traded since the
  alert. A **hedging** row is the other estimate on this panel; its **≈** says so.
- **Headlines** — the newest stories from **Market News**, one line each: the
  time (Central), the feed, and the headline. **Click a headline** to open the
  original article in a new tab; **All headlines →** opens Market News, where
  the filters and the trending tickers are. The panel says how many it is
  showing, and that number is a setting (Settings → Configuration → Market
  news → *Headlines on the Desk*).
- **Your positions are not on this page.** Open paper trades are on **Paper
  Account**, captured signals on **Captured Signals**, and the **Symbol** page
  shows anything open in one name.
- **Market read** (button, top right) — opens a popup of seven readings, each
  marked **Tailwind**, **Headwind** or **Neutral** under the heading **For
  stocks**. The smaller text under its name, inside the button, is the time of
  the reading; the count of tailwinds and headwinds is inside the popup. A new reading is taken every 15
  minutes while the market is open, on the clock (12:45, 13:00…), and the last
  one of the day is the close. Each row is something already on another page:
  **Direction** (the S&P 500 and Nasdaq 100 on the day), **Breadth** (how many
  funds and stocks are rising against falling), **Structure** (where SPY and
  QQQ sit against the dealer flip and the ceiling), **Volatility** (the VIX and
  its one-day and three-month versions, with the dispersion index shown beside
  them; it does not move the chip), **Flow** (the bought/sold estimate,
  marked ≈), **Cross-asset** (Treasuries, the dollar and credit) and **Volume**
  (how SPY and QQQ have traded against their usual volume by this time of day,
  and how much of it came as prices rose). Volume is a Tailwind or a Headwind
  only when both funds trade heavily with prices going the same way. It says
  what has happened: heavy volume has gone with wider moves later in the day,
  and light volume with narrower ones, and neither has said which way.
  **Since last** says what changed: "was Neutral" when the chip flipped,
  otherwise how far the row's main number moved.
  It is a count of rules, **not a forecast** and not advice, and it is a
  different thing from the Sentiment and Momentum gauges above. **No reading** means that row's
  data was missing or out of date, which is not the same as Neutral; Structure
  says *Dealer levels are not current* when the gamma collector has fallen
  behind. If the
  rows turn grey and the head says *not updating*, the readings have stopped
  arriving and you are looking at the last one.
- **Market report** (button, top right) — opens the **latest market report**
  in a popup, in full. The smaller text under its name, inside the button, says
  which report it is (for example *Market close · 14 Sep · 16:20 CT*); it changes when a
  new report is published (five a trading day), not on a clock. Each report has a
  **Volume** section with the same figures, written by the market service and
  printed word for word. **Open in a new
  tab** inside the popup opens the same report on the website. The button is
  absent until a report has been published.
  **Either button glows** for five minutes after a new reading or a new
  report, so you can see at a glance that something has just changed (the
  time is *Glow the Desk's buttons for* under Settings → Configuration →
  Market read).
- **Trade idea** (button, right of Market report) — opens the website's
  **Trade ideas** page in a new tab. Under its name it shows when the newest idea
  posted ("Last idea · 4 Dec · 14:40 CT"). It glows for ten minutes after a new idea
  reaches that page (*Trade idea button glows for* under Settings →
  Configuration → Push notifications → Public site).

**Click a dealer, board or flow row** to open the page it came from, already set
to that symbol. Nothing on this page places or changes a trade.

**It talks to you.** When a new flow alert appears, the
Desk says it out loud — and that row **glows for ten seconds**, so your eye lands
where the voice pointed. When the alert names a **contract** it is spoken in full:
*"N D X. Unusual volume, 0-D T E 7 15 Put."* A premium shift or a hedging flip is
about the whole book rather than one contract, so it stays short — *"S P Y.
Premium shift alert, calls over."* If several
arrive at once it names the newest and counts the rest ("plus 5 more"). A
**hedging-flow** alert (surge or reversal) glows but stays **silent** while its
phone push is off (**Send hedging-flow pushes to the phone**, Settings →
Configuration — it ships off); it is neither named nor counted. A symbol that
**joins the Opportunity Board** is announced too — *"N V D
A. Joins the Opportunity Board, buy signal."* — unless it only dropped off in the
last half hour, which keeps two names swapping places at the bottom from talking
on every refresh. A new headline is not spoken and does not glow.

Each of the two — **Opportunity Board** and **Flow Alerts** —
has its own switch on the **Settings** page, under the main *Enable spoken
alerts* switch. A section switched off still glows; it just stays quiet.

⚠ **If you never hear anything, your browser is probably blocking sound.** Browsers
refuse to play audio until you have clicked something on the page, and they do it
without any warning. When that happens an **Enable spoken alerts** button appears at
the top of the Desk — one click turns sound on for the rest of the session. The
voice, the volume and the on/off switch live on the **Settings** page, and it
follows the same *only during market hours* setting as the scanner chime.

⚠ **After the close the walls are hidden, not zeroed.** Index option open interest
reads 0 overnight, which would otherwise produce confident-looking walls that are
pure noise. A greyed panel with a timestamp means "this is the last good reading",
not "the market is flat".
""",
    "/symbol": """
**Symbol — the simple version**

Type a ticker, press **Enter**, and get **one screen about that one name** —
what would otherwise take about eight pages. The bands link to the pages that
own each fact, so this is an index, not a replacement.

- **Structure** — where price sits between the **put wall** and the **call
  wall**, and which side of the **gamma flip** it is on. Above the flip, dealer
  hedging tends to damp moves (pins); below it, hedging amplifies them (runs).
  Its **Dealer Positioning** link appears **only for names the app scans or
  collects**: opening that page on any other name would make it re-fetch the
  whole option chain from Schwab every minute for the rest of the session.
- **Volatility** — **Vol Rank** (how today's implied vol compares with the past
  year of *realised* movement — not a true IV rank), **IV vs HV** (is the market
  charging more than the stock has been moving? *high* above 1.2×, *low* below
  0.9×), ATM IV and whether it is rising, and the **expected move** for a day and
  for a week.
- **Context** — the market regime, the name's sector, industry and quadrant on
  the Bull / Bear map with its rank, and the next **earnings** date. *Not
  covered* means the calendar has no data for this name — it does **not** mean
  no report is coming.
- **Today** — this name's signals from the Option Signals screen, each with **when it
  first showed up**, how many scans it has survived, and whether its score is
  rising or fading (the small line is the score across the day), beside its flow
  alerts, newest first.
- **In the news** — the eight newest **Market News** items tagged with this
  ticker; a headline opens the article in a new tab. A story that never writes
  the ticker is not tagged, so an empty band is not proof of no news.
- **Your position** — anything open in this name across the paper account, the
  paper ledger and captured signals, with the rescue flag where one exists.

**Find trades** (top right, beside Refresh) opens the **Strategy Finder** on this
name and starts its scan straight away — the step from "tell me about this
ticker" to concrete trades you can paper. It appears only once the page has a
real quote for the name, so it never sends you to a scan of a ticker Schwab does
not know. The scan is the Finder's own work, not part of this page: a large
option chain can take half a minute, and one listing more than 30 expirations
asks which to load before it fetches anything.

The chip beside the price says where the numbers came from. **Scanned 09:30** —
the app watches this name all day and everything is already here, as of that
scan (after the close, that is how old the volatility numbers are). **Collected** —
the app tracks its dealer structure but does not scan it. **Fetched 14:32** —
the app did not know this name, so it looked it up on demand.

⚠ **An on-demand look-up costs 4–5 calls to Schwab**, out of the same allowance
the live dealer charts run on. So it happens **only** when you open a symbol the
app does not already cover, or press **Refresh** — never on a timer. A repeat
visit within 15 minutes reuses the last look-up and costs nothing. **Refresh**
re-reads everything and, for a name the app does not scan, fetches it fresh.

**Queued** means the look-up is still waiting behind other work on the options
service — it will appear on its own when the service answers, so there is no
need to press Refresh. Pressed within a minute of the last look-up, **Refresh**
only re-reads the page and says *Fetched 14:32 — already current*: a second
look-up that soon would be skipped anyway.

*No quote for XYZQ — check the symbol* means Schwab answered and has no such
ticker. *Couldn't fetch* means Schwab could not be reached — the ticker may be
fine; try again in a minute.
""",
    "/options/scanner": """
**Option Signals — the simple version**

Finds option trades across the watchlist and scores each one **0–100** for
quality: **credit spreads** (you sell risk and collect cash up front), the
**other structures** each scan can build (debit spreads, straddles and strangles,
butterflies and condors, calendars, ratio backspreads), and single-leg
directional trades on their own tab.

- **0-DTE / Swing / Directional** — the small tabs at the very top (under the page
  tabs): short-dated (0-4 days, NOT only today), days-to-weeks out, and single-leg
  long/short calls and puts. Directional only lists trades that clear a quality bar,
  so an empty tab means "nothing qualified today", not a failure. A **bought**
  call or put is listed only when its grade is **Good** or **Strong**; a sold
  call or put is also listed at Marginal, because they rarely grade higher.
- **One table on 0-DTE and on Swing** — credit spreads and the other structures
  together, ranked by score. Every row uses the same columns, in dollars per
  contract: a credit spread reads *+60.00 credit*, a debit spread *-180.00
  debit*. **The two kinds are scored differently and their scores are not
  comparable**: credit spreads as trades that sell premium, other structures on
  how well they fit the market's direction and volatility and how sound they
  are. The table ranks them together anyway, so a 75 above a 70 does not mean
  the first is the better trade when one is a credit spread and the other is
  not. Hover a score to see which scale it is on.
- **The family boxes** above the table (*Credit spreads · Debit spreads ·
  Straddles and strangles · Butterflies and condors · Calendars · Ratio
  spreads*) show and hide one kind at a time, each with its row count; a family
  with nothing today is not listed. Untick **Credit spreads** to rank the other
  structures alone, or tick only it to rank the credit spreads alone. Calendars appear on Swing only. At most two of a family are listed
  per symbol.
- **Ratio spreads** are backspreads: sell one option near the money and buy two
  further out. A call backspread pays on a large rise, a put backspread on a
  large fall, and the worst case is the price finishing at the strike you
  bought. Only the ones that can be entered for a credit are listed. Their
  probability of profit looks high (about 65%) because most of it is the chance
  of simply keeping that small credit; the large payoff is the unlikely part.
  A put backspread usually scores higher than a call backspread on the same
  stock. That is how the score treats a stock falling to zero, not a sign the
  put side is the better trade.
- **Earnings 10/29** beside a strategy means the trade would still be open
  through that company's earnings report. Only trades that **buy** premium are
  kept through a report, and they are marked this way; trades that sell premium
  through one are left out, as every credit spread is.
- **Some other structures can be sent to the paper ledger and some cannot.**
  Debit spreads, butterflies and condors can. Straddles, strangles, the iron
  butterfly, calendars and backspreads are for analysis: send them to the
  Calculator instead.
- **Every row on Other structures and on Directional is recorded and followed.**
  When a scan finishes during regular hours its rows are written down, then
  priced every 15 minutes until a rule closes them or they expire. You will find
  them under **Tracked structures** on Captured Signals. They are measurements,
  not trades: nothing opens one in the paper Account, and at most one of a kind is open
  per symbol at a time.
- **All three tabs fill only during regular hours (8:30–3:00 CT).** The scanner
  also runs at 8:00, 8:15, 3:00 and 3:15, but a scan that finishes outside the
  session holds every signal back — premarket and after-close quotes are not the
  prices you could trade at. **Why no trade?** says so for each symbol.
- **Score chip & Grade** — greener/higher means better reward-vs-risk, higher
  probability of profit, and better trend fit. Work from the top down.
- **Vol Rank** (renamed from "IV Rank" on 2026-09-12, because that is what it
  measures) — where this symbol's option premium sits against how much the stock
  has *actually* moved over the past year. High means you are being paid more than
  recent movement justifies, which is when selling premium pays; low means the
  opposite. It is **not** a comparison of today's option prices against last
  year's option prices — nobody sells that data, so the app started recording its
  own on 2026-09-12 and it will take about a year to be usable.
- **Seen since** — when this setup first appeared in today's scans and how many
  scans it has been live in, e.g. *09:15 · 14x*. A setup is the symbol, strategy
  and expiration, whatever the exact strikes, so a strike shifting a notch does
  not restart the clock. A dash means the start time can't be known — not that
  the signal is new.
- **Score trend** — how the setup's best score has moved over the last hour of
  scans (four readings): *▲* rising, *▼* fading, *▬* steady (within two points),
  or *new* until it has four scans behind it. Neither column filters or sorts.
- **Checks** — the go / no-go checklist for that row, in one chip: *Clear · 7 of
  9* (nothing to worry about), *2 cautions*, *Blocked* (the paper ledger would
  refuse it), *Partly checked* (something the checks read hasn't loaded yet) or a
  dash before the checks have run. Hover the chip for the whole verdict — or, on
  a caution chip, for the cautions themselves, up to three of them. The column
  doesn't sort; its words would sort alphabetically, which says nothing about how
  clear a trade is. Click the row to read all nine lines — paper book, earnings,
  vol rank, cost to trade, distance to the expected move and to the walls, dealer
  gamma, direction, and the track record of trades like it. A check that doesn't apply to a trade is left
  out rather than shown as passing, and only the paper-book line can be red:
  the rest are judgment, not gates.
- **Only clear** (the switch by **Run scan**) hides every row that isn't fully
  clear — blocks, cautions, and anything the checks couldn't finish. The tab
  counts follow it (*Swing (3 of 40)*), and an emptied table says which of those
  it was. Nothing is re-scanned; it only filters what is already there.
- **Why no trade?** (the small button left of **Run scan**) answers the opposite
  question to the tables: not what qualified, but where each symbol stopped. Pick
  a symbol and each window gets a card, with two more for the other structures
  on 0-DTE and Swing — a plain sentence ("38 short
  strikes were priced, and every one sat past the short-delta ceiling"), then the
  steps it went through with how many survived each. The step that took it to zero
  is highlighted; that is the answer. When nothing looked at all — no quote from
  Schwab, no chain, a chain with no price for the stock itself — the card says so
  in words rather than showing a column of zeros, because "nothing passed" and
  "nothing was measured" are different answers. It reads the last scan when you
  open it, so reopen it after a new scan.
- **Click a row** for full details; the three buttons at the foot of the detail
  panel (**Expected Move**, **Calculator**, **Paper trade**) chart its Expected
  Move, send it to the Calculator, or paper-trade it.
- **Paper-trading a row is checked against the Paper Ledger's risk limits** (per
  symbol, sector, expiration and for the whole ledger; there is no per-trade limit
  unless you set one in Settings → Configuration → Paper books).
  A message a moment after you send it says it opened, or why it was not — and
  when a smaller size would fit, how many contracts. Before you send, the Paper
  trade box shows each limit in green (fits) or red (breaks) for the quantity you
  type, and greys out Create when one breaks.
- **Copy ThinkorSwim order** (in the detail panel) puts a bracket on the
  clipboard: the opening limit at the trade's price, then a profit target that
  ThinkorSwim works out from the fill and a FIXED stop at a percentage of the
  fill that never moves (Settings → Configuration → ThinkorSwim order can make
  it a trailing stop instead). In ThinkorSwim use Trade →
  Order Entry Tools → *Paste order from clipboard*. It writes every structure:
  single options, verticals, straddles, strangles, calendars, diagonals,
  butterflies, condors, iron condors and flies, and any other mix of options
  as a CUSTOM order. A trade bought for a debit targets +70% and its stop
  sits 50% below the price paid; one sold for a credit buys back at half the
  credit and its stop sits where the trade costs double the credit
  (Settings → Configuration → ThinkorSwim order). The opening order
  is a DAY order; the target and stop are GTC, so they keep working after
  the day you open. A covered call
  copies the opening order only; a protective put or a collar gets no button.
  The same button is on every page with this panel.
- **Send Live Order** (under it, while live orders are on: Settings →
  Configuration → *Live orders* shows the switch) sends the same trade to your Schwab account as a REAL order, through a
  ticket (a window over the page) where you set the limit, the contracts and the account, and Schwab
  previews it before anything is placed. Options only: no shares.
- **Probability vs Needs** (in the detail panel) — "Needs" is the win rate this
  trade's own price DEMANDS to break even. Probability above it is cushion,
  below it means the trade loses money over time even when it usually wins.
- **Signals like this** — what trades in the same tab and score band actually
  RETURNED, per trade, as a multiple of what was risked. It comes from your own
  closed trades, not from the option's price, and it is **left out entirely**
  when there aren't enough of them to mean anything.
- **Dropped at** — the table keeps every signal the day produced, not just the
  ones still live. A signal the latest scan no longer finds is dimmed and stamped
  with the time it went, so the day's record stays complete. Its price is frozen
  at that moment, which is why a dropped row **cannot be paper-traded** — the
  Paper trade button is hidden rather than filling you at an hours-old credit.
- It re-scans on its own every 15 minutes, two minutes after each quarter hour —
  **Run scan** (at the top right of the page) just forces a refresh.
""",
    "/options/swing": """
**Strategy Finder — the simple version**

Like the Option Signals screen, but you pick one symbol and it ranks every strategy
it can build for it on one score. It reads the **whole option chain**: every
strategy is built on **every expiration** in your range, not just the nearest
one. Top to bottom: the scan bar, a summary of the scan, strategy chips, up to
four top picks, and the full ranked list.

**The scan bar**

- **Symbol**, then **Scan** (Enter, or tabbing out of the box, scans too).
- **Expiry** — six presets fill in **DTE min / max** (days to expiration) for
  you: *1–2 wk* 7–14 · *2–6 wk* 14–42 · *1–3 mo* 30–90 · *3–12 mo* 90–365 ·
  *1 yr+* 365 and up · **All** (the default), every expiration from today on.
  A blank **DTE max** reads *no limit* and means exactly that; a blank **DTE
  min** counts from today. Type in either box and the preset lets go, so a range
  you set by hand is never mislabelled. A wider range finds more.
- **Risk style** — how far out of the money the options you **sell** sit:
  *Conservative* 0.05–0.10 delta, *Balanced* 0.10–0.20 (the default) and
  *Aggressive* 0.20–0.30, on both the put and the call side. A smaller delta is
  safer but pays less. Edit the numbers under **Advanced** yourself and the
  picker shows **Custom** instead.
- **Advanced — delta bands and credit floor** (collapsed) holds the four delta
  fields and **Min credit %**.
  - **Put/Call Δ (delta)** governs every short leg that is out of the money by
    design — the spreads' short strikes, the single-leg short put or call, the
    short strangle, and the call sold in a covered call or collar — and
    deliberately **not** the long legs of a directional or debit trade, where a
    far-out-of-the-money strike would be a lottery ticket rather than the bet. A
    straddle's, butterfly's or condor's shorts sit where the structure puts them,
    and a diagonal keeps its own 0.30 target. ⚠ Before 2026-09-11 it reached the
    spreads only, so a short put ignored whatever you set here and was always
    written near 0.28 delta.
  - **Min credit %** — throw out credit spreads that don't pay enough premium for
    the risk. It applies to the spreads only.
  - Raising deltas/credit → fewer but richer trades; lowering → more but lower
    quality.

**A large chain asks first**

- When your range holds **more than 30 expirations** (an index such as SPX lists
  56), the Finder asks before it loads anything. One card replaces the top picks —
  *SPX lists 56 expirations in this range. Choose what to scan:* — with four
  buttons, each giving how many expirations it keeps and a rough wait (about
  0.75 s an expiration): *Next 30 days · 23 · ~17 s*.
  - **Next 30 days** — expirations up to 30 days out.
  - **Next 90 days** — up to 90 days out.
  - **Monthlies only** — Schwab's standard monthly expirations; not the weeklies,
    quarterlies or month-end ones.
  - **Everything** — every expiration in the range.

  A choice that holds none is shown greyed out. The summary reads *56 expirations —
  choose what to scan* and the list *Choose which expirations to scan for SPX.*
- **Your pick is remembered for that symbol** while the page is open, so scanning
  SPX again uses it without asking. The count line then ends *Scanned 19 of 56
  expirations · Monthlies only*, with a **Change** link that brings the card back
  (nothing rescans until you pick). A range of 30 or fewer expirations ignores the
  remembered pick and scans all of them. If the pick holds nothing in the range you
  now ask for — *Next 30 days* on SPX with DTE min at 31, say (33 expirations in
  range, none within 30 days, so *Scanned 0 of 33*) — the list says *Next 30 days
  holds no expirations in this range for SPX — use Change to pick another.*
- **A pick builds only its expirations**, so a calendar pairs only within them:
  *Next 30 days* keeps a calendar's later month within 30 days, and *Monthlies
  only* pairs monthlies with monthlies. The **Vol Rank**, the implied volatility
  and the expected move stay those of the whole chain whatever you pick.

**After a scan**

- **The summary** names the symbol and its price, the market view the scan
  inferred as pills (direction, conviction, volatility), the **Vol Rank**, and a
  count: *16 ideas · 6 below the quality bar · 3 where premium is too cheap to
  sell · 40 lower-scoring ideas not shown*. It appears for **every** answer, an
  empty one included, so a scan with no ideas still shows the price it was asked
  at — or **Price unavailable** when no price could be read, never $0.00. Two more
  pieces can join the count: *2 expirations could not be loaded* (part of the chain
  did not arrive, so the ideas come from the rest of it), and **Scan failed** in
  place of the whole count when the scan itself broke.
- **The best 25 of each strategy are listed.** A whole chain can hold hundreds of
  ideas, so after the quality bar the page keeps the 25 highest-scoring of each
  strategy — the best 25 call debit spreads across all expirations, say — and
  counts the rest as *lower-scoring ideas not shown*.
- **An empty list says why**, naming the symbol and — when one was read — its
  price: nothing cleared the quality bar, premium is too cheap to sell, no option
  chain came back, nothing is listed up to your DTE max, or nothing could be built
  in the range. A scan that failed names the symbol only: *The scan for SPY
  failed. Check System Status and scan again.*
- **No credit spreads?** A line under the count says why: put and call credit
  spreads are turned down before scoring — credit below the minimum, credit too
  small for the short strike's delta, outside the expected-move window, not
  liquid enough, or one contract over the per-trade loss cap — so the quality-bar
  and too-cheap counts cannot see them.
- **Earnings.** A trade still open when the company reports is **kept and
  tagged** — *Earnings Nov 19* (with the year when it falls in another one) — as
  a warning badge on its card and a small tag after its name in the list. The
  report can move the stock sharply either way, so read the tag before trading
  it. The Option Signals screen and the Income Window drop those trades instead.
- **Strategy chips** — one per group with its count, plus **All**. Click a chip
  to show only that group; click more to add them; click the last one off (or
  **All**) to see everything again. Chips filter instantly — nothing is
  rescanned, because every scan builds all eight groups. A new symbol starts
  back at All.
- **Top picks** — up to four cards. Each group among what the chips show gets its
  best-scoring idea onto a card before any group gets a second, so four spreads
  never crowd out the comparison; when fewer than four groups are showing (one
  chip clicked, say), the spare cards go to the next-best ideas by score. A card
  gives the score and grade, the expiration, the legs, and:
  - **a payoff shape** — what the trade makes or loses across a range of prices:
    green where it profits, red where it loses, a dashed line at break-even and a
    small tick at today's price;
  - **a split bar** — max loss in red to the left, max profit in green to the
    right, both drawn against the larger of the two, so a butterfly reads mostly
    green and a covered call mostly red. An unlimited side fills its half and reads
    **∞**;
  - **a probability-of-profit bar** — amber under 40%, blue from 40 to 60%, green
    over 60%;
  - the cost, and **Calculator** plus **Paper** where the paper ledger can take it.

  Click a card to open it in the detail panel.
- **The ranked list** — every idea the chips show, best score first: Strategy
  (with a small payoff shape) · Score · Strikes · Expiry · Cost · Max profit ·
  Max loss · Probability of profit · Checks · Grade. The row's buttons —
  **Expected Move**, **Calculator** and **Paper trade** — are at the foot of the
  detail panel. **Strikes** reads like the cards: `L 765.00P / S 761.00P`, a
  leg on a later expiration adds its date (`S 220.00P / L 220.00P 2026-10-16 (36)`), and a share
  leg reads `L 100 shares`. The list shows **50 rows a page**, with page
  controls under it. Click the Strategy, Score, Expiry, Max profit, Max loss or
  Probability of profit header to sort by it — the sort
  covers the whole list, so page 2 carries on from page 1. A naked short's max loss
  carries an **undefined risk** tag, since that figure is a margin estimate, not a
  cap.
- **Cost** says which way the money moves: `$195.00 debit`, `$804.00 credit`, and
  `$54,058.00 debit for 100 shares` when the trade holds stock.
- **Checks** — the same go / no-go checklist the Option Signals screen shows, in one
  chip per row: *Clear · 7 of 9*, *2 cautions*, *Blocked* (the paper ledger would
  refuse it), *Partly checked* (something the checks read hasn't loaded yet), or
  a dash until they have run. Hover for the whole verdict — or, on a caution
  chip, for the cautions themselves, up to three of them; click the row to read
  every line in the detail panel. The column doesn't sort — its words would sort
  alphabetically, which says nothing about how clear a trade is.
- **Only clear** (the switch beside the strategy chips) hides every idea that
  isn't fully clear. It filters the **list** only — the top-pick cards still show
  the best of each group — and the count line says what it hid: *3 of 40 shown ·
  37 hidden by Only clear*. Nothing is re-scanned.
- **Click a card or a row** for the Trade detail panel, which starts closed so the
  list keeps its width. The full legs, breakevens and bias live there: a share leg reads
  `Buy 100 shares`, a butterfly's middle `Sell 2× 100.00 C`, a calendar or diagonal
  lists each leg with its own expiration date, every breakeven is shown
  (`$95.20 / $104.80`), and a position holding shares states its dollars **per
  position** rather than per contract.
- **While a scan runs** the cards read *Scanning SPY…* — the symbol you asked for,
  never the one before — and the spinner counts the wait: *Scanning SPY… 12 s*.
  A whole chain takes a while — measured with **All**: NVDA (25 expirations)
  about 14 s, SPY (34) about 26 s, SPX (56) about 40 s. The service runs one
  request at a time, so a Calculator or Simulator load clicked meanwhile waits
  behind the scan. The spinner stays until the answer lands, a failed scan's included. Only after
  **3 minutes** with nothing back do the cards become one still card saying the
  scan is taking longer than expected: a late result still appears, and if nothing
  arrives, check **System Status** and scan again. Results that land are always for
  the scan you asked for — same symbol, same settings.

**The eight groups**

- **Directional** — long and short calls and puts. A short put is also the
  cash-secured put.
- **Spreads** — call debit and put debit (you pay), put and call credit spreads
  (you collect).
- **Neutral** — iron condors.
- **Straddles & strangles** — a straddle buys or sells the call and put at the
  money; a long strangle buys both sides about 0.30 delta out, a short strangle
  sells both sides aimed at the middle of your delta settings, skipping a side
  that lands richer than the top of the range (one below the bottom is kept).
- **Butterflies & condors** — call and put butterflies and the iron butterfly
  centred at the money, and call and put condors. The wings sit about half the
  expected move away, on a strike that exists on both sides.
- **Calendars** — a calendar sells the near month and buys a later one at the
  same strike; a diagonal sells a near-month strike about 0.30 delta out of the
  money and buys a later-month strike about 0.70 delta in the money.
- **Stock + options** — covered call, protective put and collar, each on 100
  shares bought at today's price.
- **Ratio spreads** — the call and put backspread: sell one option near the
  money (about 0.50 delta) and buy two further out (about 0.30 delta). Built
  only when it can be entered for a credit or a small cost; one entered for a
  cost rarely clears the quality bar.

**What gets built, and what gets cut**

- ⚠ **Calendars and diagonals need two expirations inside your DTE range**: the
  near one at least 7 days out, the later one about four weeks after it and at
  least a week after it. A narrow range, such as the *1–2 wk* preset, often holds
  no such pair and builds no calendar — pick a wider preset or raise **DTE max**.
- **Every structure is built on every expiration in your range** — a calendar
  takes each one in turn as its near month.
- **Straddles, strangles, butterflies, the iron butterfly, condors and the share
  structures skip expirations under 7 days out** — so with **DTE min** at 0 none of
  them is built on a 0–6 day expiration. You do not need to raise DTE min to get
  this; the 7-day floor applies by itself. Directional trades, the debit and credit
  spreads and iron condors are built on those near expirations too.
- **Nothing is built off-centre.** If the at-the-money strike is missing from the
  chain, the straddle, butterflies, condors and calendar are skipped rather than
  quietly moved to the next strike.
- **A butterfly or condor with impossible prices is dropped.** When the chain's
  quotes are wide, the mid prices can make a long butterfly or condor pay you a
  credit, or cost its whole wing — and an iron butterfly cost a debit, or take in
  its whole wing. Those prices are wrong rather than the trade good, so the row is
  never listed.
- Only candidates that clear a **quality bar** are listed. The summary's count
  says how many were cut, which is what tells "everything failed the bar" apart
  from "nothing was found at all".
- ⚠ **Two structures are built but, on fairly priced options, almost never
  shown: the short straddle and the covered call.** Both win less often than the
  bar for selling premium asks (about 57% and 52% of the time against 65%), so
  they land in that "below the quality bar" count on nearly every scan. That is a
  decision, not a fault — the **Calculator** still builds both. When options are
  priced **rich** (well above the volatility the odds are worked out from), a
  short straddle's bigger credit can lift it over the bar and it is listed; the
  covered call stayed cut in every case tested. Long straddles and strangles
  usually clear the bar only just, as **Marginal**.
- **"Too cheap to sell"** in that same count is a different cut, and a deliberate
  one: when this symbol's option premium is historically cheap, the trades that
  SELL premium are dropped and the ones that BUY it are kept. Cheap volatility is
  the wrong time to collect premium and the right time to pay for it, so a low-IV
  symbol correctly shows you long calls, long puts and debit spreads instead of
  credit spreads. Measured on this app's own closed trades, premium sold below a
  Vol Rank of 45 returned **less than nothing** — a 25% win rate against 76%
  above it.

**Sending a trade on**

- **Paper** is offered only where the paper ledger records the trade correctly:
  credit spreads, iron condors, long calls and puts, debit spreads, and the call
  and put **butterflies and condors**. There is no Paper button for straddles or
  strangles (study only), the iron butterfly, calendars, diagonals, or anything
  holding shares. The ledger also refuses a debit trade that arrives without a
  debit to pay.
- **Paper checks the ledger's risk limits** (per symbol, sector, expiration and
  for the whole ledger; no per-trade limit unless one is set). A message a moment later
  says the trade opened, or why it was not — and, when a smaller size would fit,
  how many contracts. The Paper trade box shows each limit in green or red for
  the quantity you type before you send.
- **The paper ledger has no earnings check**: a trade tagged *Earnings* opens
  there like any other.
- **Calculator** works on every idea, calendars and shares included — but
  clicking an expiration pill on the Calculator afterwards moves every option leg
  to that one date, which turns a calendar into something else.
""",
    "/options/income": """
**Income Window — the simple version**

Premium to **sell** 30 to 45 days out, across the whole watchlist, scanned once
each morning. Four kinds of trade sit on one ranked board:

- **Put spread** — you think it won't fall much. Risk is capped at the spread width.
- **Call spread** — you think it won't rise much. Also capped.
- **Cash-secured put** — you'd be happy to *own* the shares at that strike. Risk is
  capped too, but the cap is the whole stock down to zero, so it ties up far more cash.
- **Covered call** — a call sold against shares you already hold (see **Shares**),
  never below what those shares cost you.
- **Yield on cost** and **Total return if called** are the two numbers that decide a
  covered call, and they show a dash on everything else — a spread owns no shares, so
  there is nothing to measure a return against. Yield on cost is the premium alone
  against what the stock cost; total return if called adds the gain up to the strike,
  which is what you keep if the shares are called away. A fat premium at a strike
  barely above your basis and a thin one well above it look opposite depending on
  which you read, so read both.
- **Capital $** is the cash actually committed, and **Return on capital** is the
  credit measured against it — that is the only way a $60 spread and a $640
  cash-secured put can be compared on one screen. Dollars alone cannot.
- **Earnings** says what the calendar knows: *None scheduled* means it was checked
  and found nothing, *After expiry* means a report is coming but lands past this
  expiration, and **Not checked** means the calendar has no entry for that symbol —
  unknown, not clear. Without an Alpha Vantage key that is every row.
- **The wallet button** on a cash-secured put or a covered call opens that trade in
  the **paper account** — the book with cash and share lots, so a put assigned there
  really does become stock on the **Shares** tab. The two spreads have no button:
  their route is *Paper trade* on the Option Signals screen or the Strategy Finder, which writes the paper
  *ledger* instead. You are filled at the **live** price, not the morning board's,
  and the account answers in a moment with either a confirmation or a refusal that
  says what stopped it — not enough cash, no lot behind the call, a lot already
  covered, a call that would not cover the lot whole, or a price that has moved more
  than 15% since the scan.
- **"Too cheap to sell"** in the status line is the volatility floor. Every trade
  on this board SELLS premium, and selling it when it is historically cheap is how
  you collect a small credit for a real risk — so a symbol whose option premium
  sits below the floor is dropped rather than ranked. A short board on a calm day
  is this working, not a broken scan; the count tells you which it was. Before
  2026-09-12 there was no floor here at all, and the board's top-ranked idea on
  the day it was added was a put spread at a Vol Rank of **0.1** — the cheapest
  premium the measurement can express.
- **The board arrives ranked** by composite score, with an unscored row pinned
  last — but every column header re-sorts it, so you can read it by return on
  capital, by capital committed or by days to expiry instead.
- Nothing here is traded automatically. The board is a shortlist; the button is
  yours to press.
""",
    "/options/calculator": """
**Calculator — the simple version**

Shows what an options trade makes or loses **before** you place it — any
**multi-leg** structure. Type a ticker, build the legs, and the numbers follow
every change. The page header holds two buttons: **Expected move** charts the
symbol's expected move, and **Rate my trade** asks for a verdict.

- **Type a ticker and press Enter** (or tab out). The chain loads, the strategy's
  legs land on real strikes, every leg is **priced from the chain** (its mark),
  and the volatility is worked out from those prices the way ThinkorSwim does.
  **Load** re-pulls the same symbol for fresh quotes.
- **Strategy** — pick a template (single, vertical, **straddle**, **strangle**,
  **iron condor**, **butterfly**, **calendar/diagonal**, **backspread**, and under **Stock +
  options** the **covered call**, **protective put** and **collar**). The chips say whether it
  takes in a **credit** or costs a **debit**, how many legs it has, and its lean;
  the line under the panel is the trade's thesis in one sentence.
- **Expiry strip** — **every** expiration the symbol lists, out to the longest
  dated ones, with its days to go. The nearest two load with the symbol; clicking
  any other fetches its strikes first ("Loading strikes for …", about a second)
  and then moves **every** leg to that date and points the chain at it.
- **The chain** (left) — the **complete** chain for the selected expiration:
  every strike, calls on the left, strikes in the middle, puts on the right. It
  scrolls, and it opens **centred on the current price**; the at-the-money strike
  is gold and in-the-money cells are shaded. Each side reads **Delta · OI ·
  Volume · Bid · Ask** out to the strike (the puts mirror it). **Click a Bid to
  SELL that contract, an Ask to BUY it.** The click **moves** the leg already on
  that side — a put Bid moves your short put there — and adds a new leg only when
  you have none on that side. It is priced at the **mark** (the side you click only
  decides buy or sell). **Columns** adds Mark, IV, Gamma, Theta or Vega and
  remembers your choice.
- **Legs** (right) — one row per leg. **BUY/SELL** and **CALL/PUT** flip with one
  click. The **strike** is a dropdown of the real strikes (it opens on the
  current one), and **‹ ›** step it one strike. The **price** dropdown picks where
  the leg is priced — **Bid, Mark or Ask** (Mark to start) — and the price re-fills
  from there each time the leg changes. Type your own **price** and it stays put
  through strike changes — the **↺** beside it goes back to the chain's price. The strip under the legs keeps a
  running **leg count, net premium and max loss**; a dash means *not known yet*,
  not zero, and delta is blank whenever the chain carries no Greeks — normal
  outside market hours.
- **A leg can be SHARES** — click its type until it reads **STOCK**. It has no
  strike and no expiry, so both of those controls go grey, and its two numbers
  mean something different: **QTY** is *lots* of 100 shares (what one option
  contract covers), and **PRICE** is what you paid per share, not an option
  premium. Blank means today's price; type your own cost basis and nothing
  overwrites it. ⚠ Max risk on these is the stock going to **zero**, so it is a
  large number and a true one; a **protective put** or a **collar** is what caps
  it. ⚠ These three are **analysis only** — not on the Simulator (it prices from
  the option chain and cannot value a share) and not on Rescue's ad-hoc form.
- **Pricing assumptions** (collapsed) holds **Price, IV %, Rate, IV Δ,
  Contracts** and **Strikes** — rarely changed. IV is re-worked from the chain on
  every load, so a typed IV lasts until the next one.
- The **six cards** — entry credit/debit, max risk, max return, return on risk,
  breakeven(s), probability of profit — and the **P/L matrix** under them update
  a moment after you stop editing: one row per real strike, one column per date
  from **Now** (today's mark-to-market) to **Exp** (the payoff at expiration),
  green = profit, red = loss, spot row in amber. Calendars price each leg at its
  own expiry.
- Each date column shows **dollars and a percentage**, and the heading says what
  the percentage is *of*: **% MAX** (of the most the trade can make) when the
  payoff is capped, **% COST** (of what you paid) when it isn't, and a plain
  **%** with dashes when neither applies.
- **Unlimited** on a card is real, not an error — a long call's upside and a
  naked call's risk have no cap.
- Loading a **different** symbol clears the cards and matrix; refreshing the same
  one keeps them. Widening strikes raises the credit you collect but also the max
  loss.
- **Rate my trade** (top right, once every leg has a strike) grades the
  trade the way the **Strategy Finder** grades what it finds, and opens a window
  with one word: **BUY** (grade Strong or Good, and the Go/No-Go checklist is
  clear), **CAUTION** (a good grade with cautions, or Marginal with a clear
  checklist) or **PASS** (anything Weak, anything blocked, or Marginal with
  cautions). The reasons are listed under the word, and the full **Trade detail**
  panel sits below. A check that could not run counts as a caution, so missing
  data never earns a BUY. For a credit trade **BUY** means *take the trade*. The
  trade is rated at **the prices on your legs**, not the chain's. ⚠ The word
  combines the grade and the checklist; it is not tested against past results.
- **The Simulator shows this same position.** Build it here, open the Simulator,
  and it is already there; change it there and it is changed here too. Your IV,
  rate and contracts stay on this page.
""",
    "/options/gamma": """
**Dealer Positioning — the simple version**

Shows where option **dealers** must buy or sell to stay hedged — which can pin or
accelerate price.

- **Symbol dropdown** — pick the index or stock. The page **remembers** your last
  symbol when you come back, and switching symbols refreshes automatically.
- **Gamma / Charm / Delta / Vanna** — the small tabs at the very top (under the
  page tabs): different lenses on dealer positioning; the **walls** mark likely
  support/resistance. The header names the one you're on, e.g. "Markets ›
  Dealer Positioning › Gamma". Flow, Net Premium and Open Interest moved to their
  own page, **Net Premium & Flow**, the row under this one.
- **Bars + heat map** — show ±20 strikes around spot, so the size stays steady as
  the day moves. **Press and hold** the left mouse button on the heat map to read a
  strike's time and value (it follows the cursor while held); plain hovering shows
  nothing. On a phone the bars have no strike labels, to leave room for the bars:
  the heat map beside them names the same levels at the same heights.
  If Schwab sends a chain with **no Greeks** (every one marked "not computed"),
  a sentence replaces the bars and no walls are drawn. Every value would be zero,
  so the page says so instead of showing empty bars and made-up walls.
- **The whole session** — from the 08:30 open the heat map on Gamma, Charm,
  Delta and Vanna runs to the close, one column a minute. Left of the dashed
  **now** line are the minutes collected so far; right of it the afternoon is
  **projected**: today's open interest priced with less time left, holding
  price, open interest and volatility where they are now. The green and red
  dashed lines fanning out past **now** are the expected move. It answers *"if
  nothing else changes, where does the positioning build by the close?"* — a
  **baseline, not a forecast**, and it is recomputed every minute. It is not
  shown before the open, after the close, or on a day the market is shut.
- **/ES and /NQ** — when the futures are switched on they sit in the symbol list
  after $SPX and $NDX. They are the options on the front-month /ES and /NQ
  contracts, read from tastytrade. Only strikes within the band shown in the note
  above the chart (a percentage) of the future's price are kept. They are
  collected every minute from 07:00 to 16:00 Central, and every 5 minutes
  overnight from 17:00. A session runs from 17:00 Central to 16:00 Central the
  next day, and the heat map draws all of it on one axis. While the future is
  not trading (the 16:00 to 17:00 halt, a weekend, a holiday) the page keeps the
  last picture it built, as it stood when the future last traded, and names its
  session in that note when it is not the current one. While the future IS
  trading, a gap in its feed leaves the page blank rather than showing an older
  picture; at each session start (17:00, and the Sunday open) the page can be
  blank for up to one overnight interval until the new session's first reading. If the app's cache has been cleared the page stays blank until the
  future trades again. A
  future has no flow, premium, open-interest change or expiry term data, so the
  panels built on those say so instead of showing zeros, and there is no
  projected afternoon.
- **Value** — what each bar and each cell holds. **Net** is calls minus puts.
  **Calls** and **Puts** show one side alone. **Size** is calls **plus** puts,
  coloured by which way the strike leans, and the bars split into a call bar and
  a put bar per strike. Use Size to see how much sits at a strike: a strike with
  large calls and equally large puts is nearly empty in Net and bright in Size.
- **Balanced** — a grey dotted line across both panels marks a strike that is
  among the largest on screen while its calls and puts nearly cancel. It is there
  in every Value, because in Net that strike would otherwise look empty.
- **Show** — the **Level** (the default), or how each strike has changed:
  **Change since open** or **Change over 30 min**. The standing bands go dark and
  only what has moved is left, in both panels. Open interest updates once a day,
  so a change here is the same positions repricing as price, time and volatility
  move. **It is not new trades.** In the first half hour "Change over 30 min" is
  empty, because nothing is old enough to compare with.
- **Scale** — what a colour means. **Locked** (the default in the app; the website opens on Adaptive) keeps one colour
  meaning one amount for the whole session: the scale is set from the session's
  first hour and then held, so a cell that gets brighter has grown. Before that
  hour is up the strip says **settling**. **Adaptive** stretches the colours over
  whatever is on screen, which shows detail on a quiet chart but makes the same
  shade a different amount later in the day. **Share of column** shows each
  strike as a percentage of that minute's total, for comparing shape.
- **Frame** — what the up-and-down axis measures. **Strike** is the usual chart:
  price moves and the levels stand still. **From spot** turns it around: price is
  a flat line through the middle and the flip and walls move. A wall sliding
  toward the middle is one price is approaching, and the steeper it slides the
  faster. It shows 10 strikes each side of price (a setting). The Spot and Bar
  controls hide there, because price is always the flat line. **Level movement**
  still works: off shows each level as one line at its distance from price now,
  on adds the path it took to get there.
- **Smooth** (Off, Light, Medium, Strong; Medium unless you change it) averages each
  cell with the minutes and strikes around it before it is coloured. It is real
  smoothing of the numbers: noise from one minute to the next stops drawing as
  stripes and the bands read as bands. The price: a smoothed peak is lower and
  wider than the real one, and the newest few minutes show late. It runs across
  the **now** line too, so the colours do not step there. Press and hold then
  gives the smoothed figure and says so; the bars are never smoothed.
- **Contours** (switch, off by default in the app, on by default on the website) draws lines of equal value over the heat
  map: one at the top of the colour scale, one at half of it and one at a
  quarter, above and below zero. Lines packed close together mark where the
  positioning changes fast from one strike to the next; a line far from the rest
  shows how far a band reaches. They follow whatever Value, Show, Scale and Frame
  you have chosen, and carry on through the projected afternoon **dashed**, so a
  line you can trust is never mistaken for one that is projected.
- **Gravity well** (switch, off by default in the app, on by default on the website, Gamma only) adds a panel under the
  charts that draws the gamma profile as ground. A **valley** is positive gamma,
  where dealer hedging damps moves; a **hill** is negative gamma, where it
  amplifies them. The ball is the price, the arrow points downhill, and the small
  diamond is the low point the slope leads to. The sentence underneath says the
  same in words. It is a picture of the profile as it stands, **not a forecast**.
  Height is on a square-root scale so the largest strike does not flatten the
  rest; hover a strike for its real figure.
- **Ridge plot** (switch, off by default in the app, on by default on the website, on Gamma, Charm, Delta and Vanna) adds
  a panel under the charts with the by-strike profile every half hour, stacked
  front to back: the earliest at the top, now in front. A ridge that gets
  taller down the stack is positioning **building** at that strike; one that
  shrinks is positioning leaving. The white dot on each row is the price at
  that time. Height is the size of the value and colour its sign, so a negative
  strike is a hill too. It follows the Value picker. Every ridge is on one
  scale, set by the typical one, so a reading far larger than the rest (an
  expiry close pinned on a strike) stands as a tower and may run off the top;
  hover for the real figure. With the Gravity well on as well, the two panels
  share one strike axis, so a price is in the same place in both.
- **The colour strip** beside the controls gives the two ends of the heat map's
  colours as numbers (dollars of gamma per 1% move, or dollars of delta; Charm
  and Vanna show a plain figure; percentages in Share of column) and says what
  the scale is tied to, e.g. **held since 09:30**. In Locked the bars keep the
  same extent too, and only widen for a bar larger than the lock.
- Positive gamma → price tends to **stick** near the walls; negative gamma →
  moves get **amplified**. Auto-refreshes every 2 minutes.
- After the close the **last session's** chart stays on screen, overnight and
  before the open (Friday's holds through the weekend), until the next trading
  day's own readings take over at the open.
- **Analyze** asks Claude to read the live $SPX / SPY / QQQ dealer positioning and
  opens an **infographic** in a new tab — a regime + bias gauge, a price-level
  ladder + key levels per index, a per-symbol **what-if** (rally / sell-off / chop),
  and a **why is this happening** at the bottom. It also runs on its own at
  **premarket, ~18 min after the open, midday, and the close** — the
  **Briefings** dropdown (top right, next to Explain and Analyze) opens each.
  **Explain** opens a one-symbol infographic.
""" + PROJECTION_HELP_MD,
    "/options/net-premium-flow": """
**Net Premium & Flow — the simple version**

Where the options **money** is going today, and where the open contracts sit.
These three views moved here from Dealer Positioning on 5 December 2026.

- **Net Premium / Flow / Open Interest** — the small tabs at the very top (under the
  page tabs). The page opens on Net Premium; the address names the tab you are on, so
  a bookmark reopens it.
- **Symbol dropdown** — Flow and Open Interest are one symbol at a time; Net Premium
  plots many at once and hides the dropdown.
- **Net Premium** — the one tab that shows **many symbols at once**: call premium
  **minus** put premium as one line per name, up to 11 lines from a menu of 28. The
  headline says which side leads and names the symbols that lean the other way.
- **The Board** beside the chart holds all 28 with today's figures. **Click a row to
  plot it or take it off**; the filter above the list only shortens the list, and
  **Plot this group** plots the group you filtered to. **Clear** empties the chart
  and **Reset** goes back to the starting symbols. Point at a row to light its line.
- **The one bright line** is the plotted symbol whose skew moved most in the last
  two hours of the session. It moves on only when another has clearly moved more.
- **Skew % / Dollars** — **Skew %** (the start) is net as a share of that symbol's own
  premium, so a big name and a small one compare side by side. **Dollars** shows the
  real money on one scale.
- **Flow** — one symbol: its price on top and, on the same clock below, its call and
  put premium with the gap between them filled in the colour of the side that leads.
  Beside it, the premium at each strike for the minute you point at.
- **Replay session** (both tabs) plays the day back in a few seconds. Nothing plays by
  itself, and new data waits until the replay ends.
- **What premium means here** — **today's volume valued at the current option
  prices**, re-priced every minute. It is **not** a running total of what traded: it
  falls when option prices fall, and because calls gain and puts lose as a stock
  rises, the net follows the stock's own price closely even when little is trading.
  It is also unsigned (Schwab serves no time-&-sales tape), so read it as a
  **money-weighted put/call picture, NOT net buying**. Your symbols, filter and
  scale are remembered.
- **Open Interest** — where the open contracts sit, by strike and expiry, across
  every expiration the symbol has ($SPX shows its nearest twelve; scroll sideways
  for the rest). The cells and the put and call bars share one strike axis, and a
  rail on top places the price among the walls and max pain for the expiry you
  click. Open interest updates once a day.
- **On the website** this page has Net Premium and Flow; Open Interest is the app's
  alone, because its wider chain costs data calls.
""",
    "/options/simulator": """
**Simulator — the simple version**

Re-prices a **multi-leg** option position under different what-ifs (Black-Scholes).

- **Type a ticker and press Enter** (or tab out; **Load** re-pulls it). Pick a
  **Strategy** and its legs land on real strikes — singles, spreads, straddles,
  strangles, condors, butterflies, calendars, backspreads.
- **The chain** — the same grid as the Calculator: **click a Bid to SELL, an Ask
  to BUY** — the click moves the leg already on that side, or adds one if there is
  none. **Columns** picks what it shows. The **expiry
  strip** above it moves every leg to one date.
- **Legs** — one row per leg: **BUY/SELL** and **CALL/PUT** flip with a click, the
  strike is a dropdown (**‹ ›** step it), and **Delta** reads the chain.
  There is no price box: the Simulator prices every leg from volatility itself.
- **The six tiles** under the panel state the trade: entry credit or debit, max
  profit, max loss, breakevens, delta (as shares) and theta per day. A dash always
  says why it is blank.
- **Edited** and the orange warnings mean the legs no longer match the strategy
  name — for example a short leg that expires after its long leg.
- **Price & Time / Volatility / History** — the small tabs at the very top (under
  the page tabs) switch the three views below, in that order.
- **Price & Time** — **Price change** moves the underlying; **Time passed**
  fast-forwards up to your expiry (**Now / Halfway / Expiry** jump there). The line
  under the sliders reads the result. Each leg decays on its own clock, so
  calendars behave.
- **Volatility** — multiply volatility; the table shows what that does to value
  and the Greeks, and one line says how much you gain or lose.
- **History** — how the whole position would have done along recent real price
  moves, with its own profit / loss panel. Drag the slider to read any bar.
- Every figure is for the whole position, the way a broker shows it.
- **This is the Calculator's position.** The Simulator opens with whatever you
  built there, and any change you make here is what the Calculator shows next —
  there is no copying. Share legs (a covered call's stock) are not simulated; a
  note says so and they stay in the position.
""",
    "/options/expected-move": """
**Expected Move — the simple version**

Draws how far the market **expects** a symbol to move by an option's expiration —
the ±1 standard-deviation cone.

- **Symbol + Expiry** — the chart shows recent candles plus the upper and lower
  expected-move lines.
- **Strike lines** — your short/long strikes overlaid. Strikes **outside** the cone
  are ones the market thinks are unlikely to be reached (good for sellers).
- **Look-back** — how much history to show. A wider cone means higher implied
  volatility.
- **One position with the Calculator and Simulator** — it opens on their symbol,
  expiry and strikes; a symbol, expiry or strike you pick here is what they open
  with next.
- **Range forecast (shadow)** — for SPY, QQQ and SPX, during the session, lines
  under the summary say how far the price is likely to travel, high to low, over
  the next 30 minutes, 60 minutes and the rest of the session, with the likely
  low and high in brackets and what the volatility index implies beside it. It
  is remade every 15 minutes from about 09:05 to 13:50 Central from bars already
  closed. It says how far, never which way, and nothing in the app uses it; Model
  Health scores it.
""",
    "/options/rescue": """
**Rescue — the simple version**

Flags positions that are **in trouble** and offers ways to fix them — credit
spreads, and the Income board's cash-secured puts and covered calls.

- **At-risk board** — paper positions scored **tested** or **critical**, ranked by
  a 0–100 **heat** (green = calm, red = danger).
- **Click a row** to see ranked **rescue options** — close or part close, narrow,
  convert to an iron condor or butterfly, roll, or leg out — each
  with its cash cost/credit and the new risk numbers.
- **Max loss after** is the risk of the position you would be left holding: its
  width less the credit it carries. What the action itself costs is the cash
  figure beside it, and it is paid at once, so it is not counted in the max loss
  a second time.
- **Two things nudge a position UP the board without ever putting it in trouble on
  their own.** An **earnings report** landing before the position expires: the
  move can be much larger than the options priced in, and the context line names
  the date. And **expiration day with the short sitting on its strike** — the
  settlement print can land either side, and on a stock (never an index) an
  assignment is decided after the close. Neither raises the *state*; both raise
  the heat, so of two equally tested positions the one with a report inside it
  reads first.
- **"Early assignment is possible" now means something.** It appears only when
  the short is actually **in the money** — before, it appeared on every stock
  position regardless, which made it worth ignoring. An index option never shows
  it: those are cash-settled and cannot be assigned at all. With no live price
  the app says so rather than guessing.
- **A cash-secured put or covered call gets a different menu**: buy to close, roll
  away and out for a credit, define the risk, or **let it assign / let the shares
  go** — doing nothing and taking the stock, which for the wheel is the plan
  rather than a failure. Every row there is advisory; none has an Apply button.
- **Ad-hoc Trade offers every expiration the symbol has**, not just the next
  couple of months — a repair is usually a roll *out in time*. Strikes for the
  nearest two come with the symbol; pick any other expiry and its strikes are
  fetched then, which takes a second. The line under the form says how many are
  loaded so far.
- **Apply** adjusts your paper position. No real money, and no live order is
  placed. The board refreshes itself as positions are re-priced. If the menu you
  were looking at has expired or changed, Apply does nothing and says the option
  is no longer offered; the refreshed menu is shown in its place.
- **Not every option has an Apply button.** One marked *Manual* is a trade you
  place yourself — the app will not do it for you.
- **If prices move while you're deciding, Apply is refused** and nothing is
  changed: you'll see *"Nothing applied — prices moved"*. The numbers on the
  card were priced a moment ago, and it will not fill you at them once they're
  stale. Re-read the card and press it again.
""",
    "/options/matrix": """
**Opportunity Board — the simple version**

One **at-a-glance grid** of every tracked symbol, so you can scan the whole board
without opening each page.

- **Each row** is one symbol: price, **Day %**, a price **trend** arrow, then
  **Call flow** and **Put flow** — arrows for whether call and put activity is
  heating up or cooling off, *not* prices — the put/call ratio, **Net premium
  $M**, and **Vs flip**, which side of the dealer gamma flip price sits on.
- **Open signals** and **Flow alerts** are counts: how many live scanner signals
  and how many of today's flow alerts belong to that symbol — not counting the
  **hedging-flow** alerts, which are an unvalidated model. **Signal** is the
  one overall verdict (buy / neutral / sell), and **Score** is how much is going
  on altogether — the board's default sort.
- **Click any column header** to sort — e.g. highest Score or biggest movers
  first.
- **Click a symbol** (the dotted underline) to open its **Symbol Dossier** —
  its dealer structure, volatility, today's signals and flow alerts, and your
  positions in that one name.
- Green leans bullish, red leans bearish. Auto-refreshes as the data updates.
""",
    "/options/flow": """
**Flow Alerts — the simple version**

Everything the options service flagged **today**, kept somewhere you can read it.

**The headline** says whether calls or puts have led the alerts, and whether that
changed. It counts **Outsized bet** and **Unusual volume** alerts only, the two
that name one contract, and it always counts all of them, whatever you filter.
- *Puts led the alerts until 09:00, then calls* needs at least 10 alerts on each
  side of that time, a different side in front on each, and the share on calls to
  differ by 40 points or more.
- *Calls lead the alerts* needs 60% or more of them on calls. In between it says
  they are about even, and under 10 it names no side.
- It counts alerts. It does not say who bought, or where the price is going.

**By symbol** is a grid: one row for each symbol, one column for each half hour.
- A number is how many alerts that symbol had then. More alerts, stronger colour.
- The colour says **calls**, **puts** or, in grey, **hedging**; a cell with more
  than one is split. A line along the **top** of a cell means calls and along the
  **bottom** means puts, so it reads without colour.
- **All** adds every symbol up. **Biggest alert** takes the largest Outsized
  bet first, then Unusual volume, then a Premium shift. **Exposure** and **premium**
  are different measures: do not compare one with the other.
- Order the rows by **Most alerts**, **Latest** or **A to Z**.

**By time** is the plain list, newest first. Click a heading to sort by it, and
again to turn it round.

**Click a symbol, a number or a row** to read that symbol's alerts in the column at
the side. Click an alert there to open or close it. **Dealer Positioning** opens
that page on the symbol.

**All / Calls / Puts** and the alert type buttons narrow both views. A type you
switch off stays off next time; on the website it is for that visit only.

**Replay session** plays the day in about 14 seconds. Nothing plays by itself, any
click stops it, and new alerts wait until it ends.

The six types:

- **Premium shift** — call premium overtook put premium on a symbol, or the
  reverse. Premium is today's volume at the current option prices, so a move
  in the stock can cause this with no new trading: on stored sessions about one
  alert in four needed one side's figure to fall, which only a price change does.
- **Unusual volume** — one contract traded far more than its open interest.
- **Outsized bet** — one contract carries an outsized share of that symbol's
  whole directional exposure.
- **Hedging flip** — spot crossed the dealer gamma flip, so dealer hedging starts
  damping the move instead of amplifying it (or the reverse): **now damping** or
  **now amplifying**.
- **Hedging surge** — the stock that dealers would have to buy or sell to hedge
  the last few minutes of option trades ran several times its normal size:
  **dealers buying** (upward pressure) or **dealers selling** (downward).
- **Hedging reversal** — that running hedging total for the day changed sign:
  **now buying** or **now selling**.

The first four do not *know* a **buy** from a **sell** — Schwab publishes no options
tape — so read the alert itself as "something large happened here", not as a
direction.

**The bought and sold bar** is the app's best guess for the two types that name one
contract. Each minute it looks at the contract's new volume and where the latest
trade printed: at the ask counts as **bought**, at the bid as **sold**, and
anything it cannot tell is **unknown**. The three always add up to the contract's
volume for the day.
- White is bought, grey is sold, and the empty rest is unknown. The words under
  the bar, or its hover in the list, give the three shares.
- A whole minute's volume gets one label, so it is coarse. A large **unknown**
  share means the estimate is thin. Volume that traded before the app was watching
  (for example before a restart) is always unknown.
- **Since the alert** is a second, finer reading of what has traded in that
  contract after it was flagged, with how many contracts it covers. It is kept
  apart from the whole session's share on purpose.
- Bought is not the same as bullish: buying a call to close a short call looks
  the same here as buying one to open.

**Yesterday's alerts, one day on**, at the foot of the page, answers that last
point a day late. For each contract flagged in the session before it shows the
**open interest** before and after, biggest fall first and biggest rise last.
If open interest rose by at least half of that day's volume, the volume **mostly
opened** new positions; if it fell by as much, it **mostly closed** old ones; in
between it was **mixed**. The sentence above the table also counts the ones still
waiting for today's open interest. A contract that **expired
on its alert day** can never have a reading, and on a busy day that is most of
them.

Both the estimate and yesterday's table also appear on the public live
screens while **Show the estimate on the public screens** is on in Settings →
Configuration (it ships on). Neither changes what chimes, what is spoken on the
Desk, or what reaches your phone.

The two hedging rows also name a direction, and it too is a **model's estimate**:
each trade's buyer or seller is inferred from where it printed against the quote,
never observed — which is why their dollar figures carry a **≈**. They appear here, in the Desk's flow panel and on the
Symbol page. They never chime or pop up a toast. While **Send hedging-flow
pushes to the phone** is off in Settings → Configuration (it ships off) they do
not reach your phone and the Desk does not speak them. They are shown on the
public live screens while **Show
hedging-flow alerts on the public screens** is on (it ships on). They never
count toward the Opportunity Board's **Flow alerts** or its score.

The **Time** of an alert tells you whether this just happened or is this morning's
news. Each alert type button shows today's count; **Hedging** is one button for its
three types. Click a button to switch that type off or back on. The line above the
grid says how many alerts are shown when some are hidden.

Covers today only; the list resets overnight.
""",
    "/options/scalp": """
**Opening Scalp — the simple version**

At **08:36 CT** each trading morning, after the first five minutes of the
session, the app shows what the opening looked like for **SPX, SPY, QQQ, /ES and
/NQ** (the two futures are called on their own same-day options) and
how often each of four same-day (0DTE) scalps has worked on past mornings that
looked like this one. It is a **reading, not a signal**: there are no trade
buttons, and you decide.

**Read the table at the top first.** One row per symbol: which way it is going
**now** (the latest 15-minute call from 08:51, the 08:36 call before that), the
**trade with the call**, its **chance of target** and how often it **usually
wins**, the **room to the wall**, and **every call since the open**: one round icon
per call, oldest on the left, starting with the 08:36 call. Green with an up arrow
is up, red with a down arrow is down, orange with a right arrow is no signal, and a
circle with a ring round it is a call that had a measured edge; after the close every
circle is grey. Hover an icon for its time and what it said. The line above says which
call this is, when the next one comes, and whether any symbol has a measured edge.

**The colours.** Green leans up and red leans down, for the direction and for the
trade (a long call and a put credit spread lean up). Room is green when the target
is short of the wall and red when the wall is inside the target or already passed.
A shield-tick beside **Usual** is a measured edge and a triangle is a caution; hover
either for the words. A call that is no longer current is drawn without colour;
earlier calls today keep theirs, since they are the day's record. Everything below the
table is **closed**: open a symbol's section for its full calls and **what moved
the chance**, or Today's calls, the Context and the Scorecard. A section you open
stays open when a new call arrives.

**Chance of target** is the fitted chance that the trade the row names wins, as
the usual win rate counts a win: **+50% before −50%** of its entry price inside 60
minutes. It is **weighted from every factor the app has**: the price reading,
the **slope of a 20-bar moving average** and **momentum (RSI)** on the 5-minute,
15-minute and hourly charts, the dealer read, net premium, options flow and market
sentiment. Each factor has a weight; the weights are **refitted every Saturday**
from the stored days and **frozen with each call**, so a refit never changes a call
already shown. Beside the figure a small arrow says which side of the usual rate it
is on (none within one point), and an icon says whether it has been proven: a tick
when it did beat the usual rate, a question mark when it did not, an hourglass when
not fitted yet. Only a proven figure is itself coloured. Hover the icon for **fitted
<date>** and whether the
chance **beats the usual rate on unseen days**: yes only when, tested week by week
on days it was not fitted on, it scored better than the plain usual win rate by a
clear margin. **no** is common and it means: do not lean on the figure more than on
the usual rate beside it. A dash with **not fitted yet** means no weights are stored.
A flat tape has no direction and shows a dash.

- **Opened up / down** is the first five-minute bar. A flat open names no
  direction and gets no call.
- **Morning inputs** are your premarket routine, measured: overnight futures,
  the sector ETFs, the volatility index and how the opening bar closed. Each one
  **agrees**, **disagrees**, sits in the **dead zone** (too small to take a side)
  or is **absent** (not enough data — an absent input is never counted as a
  disagreement). **Agreement** is the share of inputs that took a side and agreed;
  it sorts the morning into a **low, mid or high** bucket.
- **The four trades** are named by that morning's contract. After an up open:
  **Long call** and **Put credit spread** are *with* the move, **Long put** and
  **Call credit spread** *against* it. A down open mirrors this.
- **Win** means the trade reached **+50% before −50%** of its entry price inside
  **60 minutes**. The win rates are **modelled** from the volatility index, so a
  win is a model's win, not a fill. The chain at 08:36 sets only the **Entry**
  column, where it quoted the strike (the row says which), and the volatility
  the **Underlying move** distances are worked at.
- **Usual win rate** is how often that trade won over **all** past mornings. **This
  morning's rate** is how often it won on past mornings in the **same agreement
  bucket**, with its **interval** (95%) and the number of **samples**. Both rates
  are over **every** stored morning. Whether the bucket **beats** its usual rate
  is what is **walk-forward tested**: each past day is scored only from days
  before it.
- **Underlying move** is how many points the underlying has to travel to
  take the trade to +50% (the target) or −50% (the stop), from the strikes
  shown.

**"No measured edge" is the usual, honest answer.** Most mornings no bucket
beats its usual rate by more than chance, and then the page shows only the usual
win rates. A row is marked **Measured edge** only when the bucket's rate is
reliably *better* than usual. **Caution** means the bucket is reliably *worse*:
measured to lose more often than usual — a reason to stay out, never a signal to
take the other side.

A call stays as published all day; **Refresh** only fills in a symbol that has
no call yet, and no new call is built after **09:35 CT** (a morning that had a
direction then reads *missed the call window*; a flat open still says so).
Before 08:36, on a closed day, or after a failed refresh the page keeps the last
call on screen and labels the day it belongs to. For the 15-minute calls,
Refresh fills in only the slot whose five-minute window is open; at any other
time it just puts today's published calls back and never makes an off-slot call.

**What moved the chance** (in each symbol's section) lists every factor in the
chance, the largest push first: its **reading** for the call, how many percentage
points it moved the chance for the trade with the call, and **how many days of
history its weight rests on**. A factor marked **assumed** has a weight that still
rests mostly on the starting assumption: less than half of it has been learned from
data. Flow, market sentiment, net premium and the dealer read are held close to their
assumption on purpose until their history grows, so they can stay assumed even after
many days: their push is the starting guess, not something measured. A factor with no reading yet (no wall because Schwab sent no
Greeks, a missing bar) pushes nothing; it is never counted against the call.

**Dealer gamma** is in that list for midday and afternoon 15-minute calls only. It
reads *negative: moves run* or *positive: price held*. In a study of past
calls the long trades, up or down, won more often on negative gamma at those hours,
which fits price travelling further. It says nothing about direction, and it is a gap in win rate, not a profit.

**Context: headlines, flow alerts and the report** is shown for context only. The
list of flow alerts is not itself fed into anything: the chance reads its own count of
bullish and bearish flow in the window before the call. The headlines and the report
link are in neither the rates nor the chance.

**Calls every 15 minutes.** After the 08:36 call the page shows a new call
every 15 minutes from **08:51 to 13:51 CT**, for the same five symbols. Each
is a scalp entered **at that moment** (on the last five-minute bar that has
closed) and is frozen once shown; the next slot is a new call, not an edit.
- **Latest call** is read from the **last 15 minutes' price move** (up, down, or
  flat, which gets no call) and names the same four trades by that move's
  contract. Its rates come from days that looked the same: the call is sorted
  into a **low, mid or high** agreement bucket and into a time **block**
  (morning, midday, afternoon). **Days** beside a rate are **distinct days**, not
  calls. Every rate is over **every stored day**, and whether a bucket beats its
  usual rate is the **walk-forward** test: **Measured edge**, **Caution** and
  **No measured edge** mean what they do on the morning card (an intraday
  bucket must also beat the usual rate by a clear margin), and "no measured
  edge" is the usual answer. A call that was built on fewer inputs says which
  bars were missing.
- **The dealer read** is one line: how far the nearest call or put wall in the
  trade's direction sits from the call's own entry price, against the move the
  trade needs (and how many of the ten big names have room). Under each trade it also names any wall between the
  entry and its target or stop. A wall from a chain with no gamma reading is
  not trusted: the line says there is no usable wall instead of guessing.
- **Today's calls** lists every slot made today: the direction, the highlighted
  trade or a dash, the chance of target for the trade the call names and any note; an edge rate is shown with
  its **days**. A latest call is current only until its next slot or until its
  own trade is over (its time stop), whichever comes first; after that it reads
  **Last call** (**past** if the next slot is overdue, **over** once its hour is up,
  and the day's final call says so and names the next day's first call; a last
  slot where every symbol was flat is over at its hour too). The page
  rechecks the clock every 30 seconds, so an open tab does not keep showing a
  stale call as current. A list from an earlier day says whose day it is and that
  it is not today's, and is drawn without the edge colours.
- **Half days.** When the market closes early (12:00 CT the day after
  Thanksgiving and on Christmas Eve) no call is made whose hour would run past
  the close; a later slot before the close says *the market closes early
  today*, and after the close no slot runs.
- **The chance of target on a 15-minute call** is built the same way as at 08:36,
  from what was known at that slot, and is the same figure in every place it
  appears: the table at the top, the trades' table in each symbol's section and
  Today's calls. The old **confirmation word** (Confirms, Mixed or Contradicts, with
  its **n of 4 sources**) is no longer on the page. The sources behind it (options
  flow, net premium, the dealer read and market sentiment) are now factors in the
  chance, each read as its own number. The word itself is **not in the probability**
  and is still **being recorded to be tested**: the scorecard splits wins by it.

**Scorecard** is how the published calls actually did. Each evening the app grades
every trade it showed that morning (and, in the intraday part below, at every
15-minute slot), from the call as published and under the
target, stop and time stop it was made with, and the scorecard updates that
evening. Per symbol, over the last 20 graded days: **Edge calls** (how often the highlighted trade won, beside its
usual rate; most symbols have none), **Cautions** (how often a trade marked to avoid
still won, beside its usual rate: lower is the caution working) and a table of all four
trades. Win rates are given twice: by the **model** (priced from the volatility index)
and by the **live chain** (the volatility the 08:36 chain implied; a dash if no chain
was captured). A few days is a small sample. A call made on a shortened session
(a half day) is not graded, because the model's settlement time would be wrong.
A grade is written once and never recomputed.

The **intraday** part of the scorecard is per symbol and per block: the same
**Edge calls** and **Cautions** lines, and the win rate split by the recorded
confirmation word, each rate beside the **days** it rests on (distinct days; several
calls are made on one day). The split is a first, informal look at whether the word
helps; the word is not in the chance of target.
""",
    "/news": """
**Market News — the simple version**

Two columns: the **headlines** on the left; on the right what is **next on the
calendar**, the **economic calendar** and the **SEC filings**. On a phone they
stack in that order. All times are Central, on a 24-hour clock.

- **Filter the headlines** with the box at the top (a ticker or any word in the
  headline), the **All / High / Med / Low** picker (High shows *only* the
  high-impact stories), and the **Sources** chips — each shows how many
  stories that feed has; click one or several to see only those, click again
  to drop it. **Watchlist only** keeps stories tagged with a symbol this app
  follows.
- **Most mentioned** — the tickers **named in headlines** most often in the
  last few hours (6 by default); Yahoo's per-ticker stories don't count. Click
  one to show only its news; click it again to clear. At the right: how many
  stories are showing out of the total.
- **Each headline is one line**: the time (an older story shows its weekday or
  date), **HIGH / MED / LOW**, the headline (it opens the article in a new
  tab), up to two tickers (**+3** means three more — hover for the list) and
  the feed that ran it (hover for every feed when several carried it). A
  **HIGH** story has a red edge, a **MED** one an amber edge. On a narrow
  screen the tickers and the feed are hidden so the headline keeps its room.
- **Impact — HIGH, MED or LOW** — a rough rank from fixed rules, not a
  judgement: words like *FOMC*, *merger* or *downgrade*, which feed ran it,
  several feeds running the same story, a ticker you follow, the size of an
  insider buy, the type of a filing. Hover the word to see which rules scored
  it. A High older than a day (24 hours by default) shows one level lower, as
  Med. The rules and their points are in **Settings → Configuration → Market
  news**.
- **Tickers** — a story is tagged with a ticker only when the headline **names
  it explicitly**: as a cashtag like `$NVDA`, in brackets like
  `(NASDAQ: NVDA)`, or because it is that company's own filing. **Yahoo
  Finance** stories are fetched per ticker and carry the ticker they were
  fetched for. A company **name** never tags, so a ticker filter can miss a
  story about that company. **Click a ticker** to open its Symbol page.
- **Next on the calendar** — the next scheduled event or data release that has
  a time, with a countdown (*in 1d 19h*, *in 45m*, *now*).
- **Economic calendar** — one list by day, **today first**; a day that has
  passed is not shown. The badge says what each row is:
  **FOMC**, a Fed **SPEECH** or **TESTIMONY** (the speaker's name, then their
  role), **DATA** (a report such as CPI or JOLTS, with its **Actual** and
  **Prior** values), a **DIVIDEND** (ex-dividend date for a ticker you follow)
  or an **IPO**. Just after a release a DATA row reads **Awaiting the release**
  until the new number arrives (it is checked every couple of minutes), then
  shows it as the Actual and says when it was **Released**; it stays that way
  for a day. A muted note means a source could not be reached and the last good
  reading is shown.
- **Highlighted rows** — an amber edge and a **HIGH** tag mark the releases
  that most often move the market: the FOMC statement and press conference, the
  Fed Chair's own speeches and testimony, and the CPI, PPI, jobs, PCE, GDP and
  retail-sales reports. Which ones count is in **Settings → Configuration →
  Market news**.
- **SEC filings** — insider **purchases** (FORM 4) and new share offerings
  (424B5) and registrations (S-1, S-3 …), newest first. The chips show one kind
  at a time. Each row: the form, the symbol, who filed (hover for the full
  title), an insider buy's dollar total in green, and the time. A name opens
  the filing on sec.gov and nowhere else.

The headlines refresh themselves — every 2 minutes in regular hours, less often
after the close and at weekends; the calendar keeps its own, slower schedule.
**Refresh** checks every feed and re-checks the calendar right now; its button
spins until the check finishes, usually within a few minutes.

Headlines open on the publisher's own site, in a new tab. Nothing here is a
recommendation, and a headline is not a verified fact.
""",
    "/news/x": """
**X Feed — the simple version**

The posts of the X accounts you watch, newest first, in one list. It is the
second tab of **Market News**; **Headlines** is the first. Two columns: the
**posts** on the left, the **accounts** you watch on the right (below the posts
on a phone). All times are Central, on a 24-hour clock.

- **Each post is one line**: the time, **POST**, **RT** (a repost, with the
  original author) or **REPLY** (the account replying in its own thread), the
  first line of the text, a mark for photos, video or a quoted post, up to two
  tickers (**+3** means three more — hover for the list) and the account. A
  **date line** starts each earlier day. On a phone the marks and tickers are
  hidden so the text keeps its room.
- **NEW** — a post that arrived in the last minute while the feed was checking
  live has a green edge and the word **NEW** for that minute. Posts picked up
  after a pause (a restart, an account that was failing) come in at their real
  times and are not marked new.
- **Click a post** to open it under its line: the full text with its links and
  @mentions (they open on X), photos (click for full size), a video's picture
  and **Play on X ↗**, a quoted post, the reply / repost / like / view counts,
  when it was **Posted**, and **Open on X ↗**. Click a **$TICKER** in the text to
  filter the feed by it or open its **Symbol page**. Click the line again to
  close it.
- **An amber line** — *Some posts from @x between 09:10 and 11:40 may be
  missing* — marks a stretch the feed could not fully catch up on after a
  pause (it reads back 25 pages at most). Reposts from a pause are never
  filled in.
- **Filters** (folded when the page opens, with a short line saying which are
  on; open them with the arrow): the **group tabs** (All, each group, Ungrouped, with post counts), the
  **search** box (words in a post, a handle or a name; **$NVDA** finds posts
  tagged with that ticker), **All / Posts / Reposts / Replies**, and one chip
  per account — click one to see only that account, click again to clear.
- **Most mentioned** — the tickers in the posts listed, most often first; click
  one to filter by it, again to clear. At the right: how many posts are shown
  (**300+** means there are older ones).
- **Load older posts** at the bottom (it also loads by itself as you scroll
  near it) reaches back through the history the feed keeps, 45 days by
  default (**Settings → Configuration → X feed → Retention**).
- **Accounts** — add one by **@handle** or an x.com link, with a group if you
  like (an existing group's name is offered as you type). A new account starts
  from its **next** post: what it posted before is not pulled in. Under each
  account: when it was last **checked**, or the error (**account not found**
  after repeated misses). The folder button moves it to another group, to
  **Ungrouped**, or to a **New group…**; the **✕** stops watching it (you are
  asked first). Each group starts folded: click its name to open it, again to
  fold it.

The top line says **Live · checking every 60s** while the X feed service is
publishing, and turns red — **X feed service not answering** — when it has
not reported for three check intervals. The interval is set in **Settings →
Configuration** (the link under the accounts). Posts reach the app through the
FxEmbed service, not from X directly; nothing here is a recommendation.

**Discord** — the feed can also post each new post to a Discord channel, once,
as a link Discord shows as the full post. It is off until the channel's
webhook is set on the server and **Send to Discord** is on in **Settings →
Configuration → X feed → Discord**. It sends the posts this page shows, as they
arrive: every account as shipped, never a newly added account's earlier posts,
and nothing more than an hour old.
""",
    "/options/paper": """
**Paper Ledger — the simple version**

A practice ledger of option trades — **no real money**.

This is the **hand-kept ledger** — trades you sent here yourself. The automated
engine's positions live on **Paper Account**.

- **Three frames**, one above the next: **Trades** (your own trades and the SPY
  condor), then **Trade ideas**, then **Shadow ideas**. A frame with no rows is
  not shown.
- **Each row** is a trade: its strikes, **Expiry**, how many **Contracts**, what
  you took in at (**Entry**), the **Max loss** if it goes wrong, live **P/L**,
  and when you **Opened** it. A butterfly's middle strike reads `S 2×100C`
  (two contracts), and its detail panel lists both breakevens.
- **Entry is positive for a credit and negative for a debit** — one column, and
  the sign tells you which. **P/L** is unrealised while a trade is open and
  realised once it is closed.
- **Open P/L updates live** during the regular session (08:30–15:00 CT): every
  open trade is priced from the option stream every **3 seconds**, the way the
  Portfolio is, and the count line says *open P/L live from the option stream*.
  Outside the session, or while the stream is down, it shows the last hourly
  price or the one **Refresh** took.
- **P/L by account**, in its own frame under the three, totals the ledger — one line each for
  **My trades**, **Trade idea**, **SPY condor**, **Shadow idea** and **Vetted idea**, plus a
  **Total**. **Realized P/L** sums the closed and expired trades, **Open P/L** the
  open ones, and **Win rate** is the share of closed trades that made money. An
  open trade with no live
  price yet is left out of Open P/L (a note says how many) rather than counted as
  zero.
- **Click a row** to load it into the **detail panel** on the right; its
  **Delete**, **Expected Move**, **Analyze** and **Close trade** buttons sit at
  the foot of that panel.
- **Analyze** re-prices it now and shows current Greeks. **Close trade** records
  an exit; **Delete** removes the row entirely, and **Delete all closed** at the
  top of the page clears every closed row at once. Both deletes ask you to
  confirm first — a deleted row does not come back. All of them are sent to the
  engine, so the ledger updates a moment later rather than instantly.
- **Your own trades' rules are checked on those live prices too**, so a target
  or a trail fires within seconds of being reached. A rule must keep saying
  *close* for **10 seconds** first, so one wide quote cannot close a trade.
  Settings → Configuration → *Live Paper Ledger marks* turns that off (the
  rules then run on the hourly check alone) or the live prices altogether.
  Trade ideas, the SPY condor and shadow ideas still close only on their own
  5-minute checks.
- **Long options and debit spreads close themselves** on two rules, checked on
  the live prices and **once an hour between 09:00 and 14:00 CT** (press **Run
  manage cycle** on Paper Account to check now):
  at **+50% profit** — measured against max profit for a debit vertical, against
  the premium paid for a single long option, because that is the only figure a
  long option has — and at **21 days to expiry**, up or down. A position that was *already* inside 21 days when you opened it is left
  alone, or the rule would close it the moment it appeared; those ride on their
  target and the expiry settlement. ⚠ **Butterflies and condors** (sent from the
  Strategy Finder) have the +50%-of-max-profit target but **no 21-day exit**:
  they gain most of their value in the final two weeks, so that rule would close
  them flat. They ride to the target or to expiry. There is **no automatic loss stop**: the
  research this follows closes debit spreads out before expiry rather than
  stopping them, and you can still close any row by hand at any time.
- **Credit spreads here take the profit at +50% of the credit** and have the
  profit trail, on the same checks: once a trade's best profit reaches
  **25% of the credit**, it is closed if it falls **10 points of the credit**
  below that best. No loss stop. Long options and debit spreads get the same
  trail on top of the rules above, and trade ideas, the daily condor and shadow
  ideas on their own 5-minute marks (shown as **Trailing stop**).
- **Stop, Stop rule and Target** — the P/L at which this trade closes now, for
  the whole position. The stop rises as the trade gains (**Trailing** once the
  trail arms); a dash means no level, so a credit spread shows no stop until its
  trail arms.
- **New trades must fit this ledger's risk limits** (trade ideas are the one
  exception, below): no limit per trade (Settings → Configuration can set one);
  3 positions and $1,500 per symbol; 5 positions and $1,500 per sector;
  5 positions sharing one expiration; and open max loss at most 20% of equity
  ($25,000 plus your closed trades' realized P/L, so **Delete all closed** moves
  it). A trade that would break one is not written, and a message on the page you
  sent it from says which limit — plus *Up to N contracts fit* when a smaller size
  would clear them all. The Paper button's order box starts at the size **Send Live Order**
  would (the most contracts whose max loss is $1,000 or less), or at the most
  these limits allow when that is fewer.
- **Trade ideas live here too.** While **Book the posted ideas** is on (Settings
  -> Configuration), each trade idea is booked into this ledger as it is
  posted, tagged **Trade idea** beside the symbol. No idea that could lose
  more than $1,500 a contract is posted or booked (*Most an idea may lose*,
  Settings -> Configuration; shadow ideas too): one over it is swapped for the
  best graded trade under it on the same stock and direction, else the
  next-best idea under it. It books the number of
  contracts **Send Live Order** would open at for the same trade (the most whose
  max loss is $1,000 or less; 1 when one contract risks more), so this book and
  your live trades match. They sit in the **Trade ideas** frame. Idea rows are
  **not** held to the risk limits
  listed above - they do not apply to them, so an idea always books, whatever else
  is open. Turning the setting off stops new bookings only; ideas already open are
  still checked and closed. Open ideas are checked **every 5 minutes** for their
  target, their stop and their expiry, and close themselves on the first one
  reached; a close by hand is recorded as **MANUAL**. **Delete all closed**
  takes closed trade ideas off this list too, but keeps them on file, so the
  weekly review of ideas and the end-of-day report keep their record; deleting an
  idea row yourself, from its own panel, removes it from that review too.
- **The daily SPY condor lives here too.** Every trading morning at 08:45 CT one
  0-DTE SPY iron condor is booked, tagged **SPY condor**: 15-delta shorts, $5
  wings, past every risk limit, sized the same way as the ideas. It is checked
  every 5 minutes with the ideas and
  closes when its loss reaches 2x the credit (buy-back at 3x); otherwise it is
  settled at the close. It sits in the **Trades** frame, and **Delete all closed**
  takes a closed one off this list but keeps it on file. Settings -> Configuration -> *Daily SPY condor in the Paper
  Ledger*.
- **Shadow ideas are a test of posting on quality.** After every scan, a trade
  that is new in that scan, graded **Strong**, and fits the shadow's own limits
  (at most 2 an hour, 20 minutes apart, 10 a day, one per symbol; the hourly
  posts count toward none of them) is booked here tagged **Shadow idea**. It is
  never the posted idea's trade: not one already posted today, and not the one
  the next scheduled post would take. Nothing is posted anywhere.
  They are followed exactly like the posted ideas (5-minute checks, the same
  target and stop), sit in the **Shadow ideas** frame, and never reach the site or the
  weekly review. The EOD report shows them as their own book, **Shadow ideas**.
  They exist to be compared with the posted ideas after a few
  weeks. Settings -> Configuration -> *Shadow trade ideas in the Paper Ledger*.
- **Vetted ideas are the hourly pick with the market checked.** After each hourly
  idea, the same candidates are run through nine rules (the regime, the sentiment
  state, the broad market and its breadth, the opportunity board's trend, dealer
  positioning, flow alerts). One the market contradicts is dropped. If the best
  one left differs from the hourly pick, it is booked, tagged **Vetted idea**, in
  the **Shadow ideas** frame. Nothing is posted. The sector is recorded with it and
  vetoes nothing. The EOD report shows them as their own book, **Vetted ideas**,
  apart from the shadow ideas. Settings -> Configuration -> *Trade ideas checked
  against the market*.
- **Send Live Order — this one is REAL money.** Every row's detail panel has
  **Send Live Order** (options only: not shares, not /ES or /NQ), and a banner
  offers the same when an idea posts. It opens an
  order ticket in a window over the page (the ✕ or Esc closes it, and
  so does a click outside once the order has been sent): the live price, a **Limit**, **Contracts** (opens at the most
  that risk at most $1,000; more is allowed, in the warning colour, up to 50
  contracts and $5,000) and the **Account** by name. **Preview** asks Schwab to
  check the order and places nothing; when it passes, the last confirm opens
  by itself (after your authenticator code, once a day in each browser) with
  Schwab's warnings, and **Send order** places it, in the regular session only.
  After a **Cancel** there, press **Preview** again. The order
  **opens the trade only**: no stop and no take-profit go with it. When it
  fills, every page shows an **Order filled** banner and the **Exit orders**
  window opens by itself: the stop and the take-profit, priced off the fill,
  to paste into ThinkorSwim: **Copy stop**, **Copy limit** (the profit) or
  **Copy both** (the two lines in one copy). The two are not
  linked: make them one-cancels-the-other there. While the opening order is still working the ticket offers
  **Cancel order**, and its *Today's live orders* button lists every order sent
  today with Schwab's status. The Ledger row is not changed by the real order.
  Off until `mode` is set to live in config/local/live_orders.toml on the
  box: Settings shows the switch and the two ceilings but does not change them.
- Use it to test ideas from the Option Signals screen without risk.
""",
    "/options/captured": """
**Captured Signals — the simple version**

Signals you're **tracking over time** to see whether they're working — from the
Option Signals, and since 2026-09-11 the once-daily **Income Window** board too.

- **Newest first** — the table opens with your most recently captured signal at
  the top. Click any column heading to re-sort it.
- **INCOME rows are tracked, never traded.** The 30–45 day board is written down
  so its results can be measured; the auto-entry cycle refuses that type, so
  nothing here opens a position for you. Expect **Marginal** grades on almost all
  of them — the score was tuned for the short-dated trades, and whether these
  work anyway is the question being measured. A cash-secured put shows no long
  strike, because it has none.
- **Action** — what to do now: green = take profit, red = cut, amber = hold.
- **Exits.** A signal closes at **+50% of the credit**. Below that, once its best
  profit reaches **25% of the credit** it closes if it falls **10 points of the
  credit** below that best — the profit trail (**TRAIL_STOP**). The break-even and
  trail stops wait out **08:30–08:45** and **14:45–15:00 CT**: the quotes then are
  wide, and on a past sample most break-even stops there booked a loss the stock
  never made. The loss stops still fire.
- **Stop, Stop rule and Target** — the Open P/L at which the signal closes now.
  The stop starts at the loss stop and rises to **Trailing** once the trail
  arms. The time and delta stops are not shown: they fire on time and delta.
- **Entry vs Mark** — what you took in against what it would cost to close now;
  **Open P/L** is the difference, green in profit and red in loss. Entry is
  positive for a credit and negative for a debit, so a **Directional** signal
  (see **Style**) shows a negative Entry — that is a debit paid, not a loss.
- **DTE at entry** and **Entry grade** are frozen at the moment you captured the
  signal and do not move. Every other column is live. Use **Expiry** for how much
  time is actually left.
- **Reprice now** re-prices everything against fresh chains; you're alerted when
  a stop or target is hit.
- Click a row to load it into the **detail panel** on the right; its **Expected
  Move** and **Close signal** buttons sit at the foot of that panel.
- **The footer** under the table sums the day: how many signals were captured and
  closed today, the **booked** P/L of today's closes, and the **open** P/L across
  every signal still running. Open P/L shows a dash, not $0.00, until the signals
  have been priced — hover it to see how many of them carry a live mark.
- **Nothing is captured outside 8:30–3:00 CT**, and since 2026-10-02 nothing is
  offered then either: a scan that finishes before the bell or after the close
  leaves the Option Signals screen's tabs empty. A premarket quote is
  priced off *yesterday's* close, so a signal shown then carries a credit the
  open would have gapped away from.
- **At most 2 open signals per symbol**, counting Option Signals and Income rows
  together. When a scan offers more, the highest-scoring ones are kept. Once a
  symbol has 2 open, nothing new is captured for it until one closes, so the paper
  Account can't take a third position in it from here either.
- **Tracked structures** — the section under the signals. These are Option
  Signals' other structures and **Directional** rows, written down so you
  can see how each kind turns out. They are **not trades**: none is in a paper
  book, none can be closed by hand, and none counts in the footer above or
  against the two-signal limit. They have limits of their own: one open row
  per symbol in each family, and ten open rows per family across all symbols.
  The families are debit spreads, straddles and strangles, butterflies and
  condors, calendars, ratio spreads, and single calls and puts. When a family
  has a free place, the kind with the fewest open rows gets it first, so the
  best-scoring kind cannot take them all.
  - **Entry** and **Now** are per share and say which way the money moves:
    *5.40 paid* then *5.60 to sell* is a position that has gained 0.20;
    *1.35 received* then *1.40 to buy back* is one that has lost 0.05.
  - **Max loss** is dollars for one contract. **Not capped** means the structure
    has no worst case (a short straddle, strangle or call).
  - **Open result** is dollars for one contract at the last pricing. A dash means
    it has not been priced yet. These rows are priced every 15 minutes during the
    session; **Reprice now** does not reprice them.
  - **How they close:** at half the most they can make (half the debit paid,
    for a bought call, put, straddle or strangle); at a loss of twice the
    credit, for a short straddle, strangle or call and for an iron butterfly; a
    calendar or diagonal from 14:00 CT on the day its near leg expires;
    everything else, including every backspread, at expiry. These levels are the
    credit spreads' own, used here until there are results to set better ones
    from.
  - **Results by structure** — how many of each kind have closed, how many made
    money, the total, and the **average return on risk** (the result as a share
    of what was at risk). **Not valued** counts calendars that had no usable
    price when their near leg expired; they have no result and are left out of
    every other column. Where a row says *Loss not capped*, its return on risk
    uses a margin estimate and is not comparable with the rest.
""",
    "/options/portfolio": """
**Paper Account — the simple version**

The account behind the automated paper-trading engine.

This is the **engine's own account** — it opens and closes positions on its own.
Trades you sent by hand live on **Paper Ledger**.

- **Cards** — equity, cash, P/L, open count, engine status.
- **Run entry / manage cycle** — open new positions from captured signals, or
  re-price and auto-close existing ones. This also runs on its own **at the top of
  each hour, 09:00–14:00 CT** (on a half day, only the hours before its 12:00
  close) — so a target hit at 09:15 is
  acted on at 10:00 unless you press **Run manage cycle** yourself.
- **Expiry** — a position that reaches its expiration is settled on its own pass
  at **15:05 CT**, just after the close (**12:05 CT** on a half day), against
  that day's closing price. One
  missed then is settled the next morning against the expiration day's close,
  never against the next day's price.
- **The profit trail** guards every position whichever way the break-even
  lifecycle switch is set: once its best profit reaches **25% of the credit**, it
  is closed if it falls **10 points of the credit** below that best, never below
  break-even plus commissions (exit **TRAIL_STOP**).
- **Stop, Stop rule and Target** — the Open P/L at which the position closes
  now, for all its contracts. With the break-even lifecycle switch on there is
  no Target: the position rides past +50% under its break-even stop. Turn that
  switch off (Settings → Captured trade auto-management) to close at +50%.
- **A cash-secured put or covered call exits on its own rules**: **+50% of the
  credit**, or **21 days to expiry while it is in profit**. It has no money, delta
  or time stop, so a losing one rides to expiry, assignment or call-away — a short
  put's stops would fire exactly when assignment, the point of the wheel, becomes
  likely. The 21-day rule only ever ends a winner early.
- **The two lines above the tables.** The first is the book's **track record** —
  closed trades, win rate, realized P/L, profit factor — and it stays blank until
  something has actually closed, because "0.0% win" on an all-open book would say
  it loses rather than that it has no record yet. The second is the book's
  **risk**: net theta in dollars a day (what the book earns for a day passing —
  positive is what you want when selling premium), and which way the book leans
  in delta. ⚠ That delta is a **direction, not a share count to hedge with**:
  adding a $970 stock's delta to a $145 stock's delta is arithmetic, not risk, and
  the app does not pretend otherwise. If only part of the book could be priced,
  the line says so.
- **Why a good signal sometimes never opens.** The engine refuses a trade that
  would stack the book, and those refusals leave **no trace on this page** — only
  in the log. Six limits, tightest first: at most **3 positions and $1,500** in one
  underlying, **5 positions and $3,000** in one sector, **5 positions** sharing one
  expiration, and **20% of the session's starting equity** at risk across the whole
  book. The sector limit is the one that surprises people: four different
  semiconductors are one bet, not four, and the watchlist is nearly half technology.
- **Reset** sets a new starting balance.
""",
    "/options/shares": """
**Shares — the simple version**

The **stock** the paper account owns. Options usually expire; a **cash-secured put**
that finishes below its strike does not — it turns into 100 shares per contract, at
the strike. Those shares land here.

- **How acquired** — *Assigned* means a short put was exercised against you, which
  is how nearly every lot appears. *Bought* means it was entered by hand. It matters:
  an assigned lot's cost basis is the strike you sold, not what the stock was worth.
- **Cost basis $/share** and **Cost $** — what you paid per share, and the cash that
  bought the whole lot.
- **Mark** and **Unrealized** are **blank on purpose.** Nothing here re-prices a bare
  share, so there is no current value to show — and a number nothing measured is
  worse than an empty cell. To see what a holding is worth right now, look it up on
  **Macro Board** or in your broker.
- **Covering call** — the call already written against that symbol, if there is one.
  Blank means the shares are uncovered: you keep all the upside, and you are
  collecting no premium. A call **spread** on the same symbol is *not* a covering
  call and is deliberately not shown here. ⚠ The call is matched by **symbol, not
  by lot** — the book records no link from a call back to the shares it was
  written against — so with two lots of one name and one call written, the same
  call shows on both rows and the screen cannot tell you which hundred shares are
  covered.
- Shares owned are what make a **covered call** possible. The **Income Window** tab screens
  calls against these lots, never below their cost basis.
- Nothing on this page is an action. A lot appears when the engine settles an
  in-the-money short put, and leaves when a covered call written against it finishes
  **above** its strike — the shares are called away at that strike and the cash comes
  back with the gain booked as realised profit. A call finishing at or below its
  strike expires worthless: you keep the premium and the shares stay. Being called
  away is the only exit; there is no sell-by-hand.
""",
    "/sentiment": """
**Sentiment — the simple version**

A **0–10** read on market conditions. A **high score means calm, supportive
conditions** — quieter volatility, more call buying, broader gains — and a low
score means stress. It is not a fear gauge: a VIX spike or heavy put buying
pulls it *down*.

- **Sentiment dial** — the Desk's gauge, red (Bearish) to green (Bullish). The
  needle is **Day** (right now); the **W** and **M** marks on the rim are
  **Week** (the last 5 sessions' average) and **Month** (the full history's
  average), so you can see today against its own recent normal. Under it, the
  **Bias** word and score and the three numbers (**Day 35 · Week 42 · Month 47**).
- **Market Trend dial** — the same three horizons for direction, 0–100
  (50 = neutral, 100 = strong bull), with the trend word and its verdict.
- **Hover any dial** for its reading in words — the same sentence the Desk's
  dials carry.
- A horizon with **no usable reading** prints a dash rather than a number, and a
  dial with no reading at all draws **no needle**. That is deliberate: a needle
  parked at an end would read as the most extreme value there is.
- **Components** — press and hold to see what's driving the score.
- **Market Regime** — the *character* of the tape: **Balanced** (quiet, price
  pinned near its mean), **Trending**, **Breakout**, **Whipsaw** (plenty of
  movement, no progress) or **Stressed** (fear — high VIX, inverted term
  structure). The **Regime** tile is the Desk's: five slabs with the current
  regime **lit** (a highlight sweeps across them when the page opens and when
  the regime changes). **Hover the slabs** and a sentence explains what it
  means and what tends to work in it. **Click the slabs** (or the bar under
  them) to open **Regime share, lead and diagnostic tags**, closed by default:
  it **ranks** the five by how much of today's tape each
  one holds — a bar against the leader, a sparkline of its own session, and how
  far it has moved since the open. The footer names the leader's **margin over the
  runner-up**, which is the number that says whether the headline was nearly a
  coin toss. When one regime is taking over you'll see a line like
  "Balanced → Rallying · 60%".
- **Direction on the regime** — Trending and Breakout also say *which way*:
  **Rallying** or **Firming** up, **Retreating** or **Softening** down, and
  **Breakdown** for a break to the downside. That word appears only when the
  tape's own slope and the Market Trend gauge agree — when they don't it stays
  the plain name, so this panel can never contradict the gauge above it. The
  four direction words carry an arrow in the hover too (**▲** up, **▼** down),
  and a plain Trending says **mixed**: the tape is trending, but the two reads
  don't agree on which way. A lit **Trending** slab wears the direction: green
  when up, red with a falling line when down, grey when mixed. Balanced,
  Whipsaw and Stressed have no direction by nature. Recomputes every 5 minutes
  during market hours; outside them it holds the last read and the tile says
  when it was taken (**AS OF WED 14:56 CT**). With no regime at all ("Unclear",
  when the evidence is genuinely weak) every slab stays dim rather than
  guessing.
- **Bias and Momentum** — two separate reads. **Bias** is where the score
  sits (the Sentiment dial's own word, so it has no dial of its own):
  **Bullish** (9 or higher), **Leans Bullish** (7 to 9), **Neutral** (5 to 7), **Leans Bearish** (3 to 5) or **Bearish** (below 3). **Momentum**
  is which way it has moved against its close three sessions ago (Rising Fast,
  Rising, Flat, Falling, Falling Fast) and prints that change. They can
  disagree: a low score that is climbing reads **Leans Bearish** and
  **Rising**. Momentum is the dial on the **Signals** card.
- **After the close** — the score, the Bias word, the Momentum dial and the
  Market Trend card all stay at the session's last reading, and each card says when
  it was taken (**AS OF MON 14:58 CT**, **AT MON CLOSE**). Nothing is scored on
  after-hours quotes. On a half day the session ends at the early close.
- **Before the open** — from 3:00 Central on a trading day the score is
  live again, on fewer inputs: breadth, put/call, VIX1D and VIX9D have no live
  reading then, so they are left out rather than scored. The Market Trend card
  keeps the last session's close until the open.
- **Overnight** — from 20:00 to the open the private app adds one line above the
  cards: how far /ES, SPY and QQQ have moved since the close, how wide the night
  has been against the 20 before it, and which way it went. Hover each for what it
  has and has not said about the day. The score, the trend and the regime do not
  read it.
- **Position size** — the **POSITION SIZE** line on the Sentiment card is
  the size that goes with the Bias word: 1.25x when Bullish, 1.10x when Leans Bullish,
  1.00x when Neutral, 0.85x when Leans Bearish, 0.70x when Bearish.
- **Daily Sentiment & Trend** — the two color-coded intraday graphs (last 5 days).
- **Sector & Industry**, **Sector Rotation** and **RRG** now have their own tabs
  along the top.
- Updates itself every ~2 minutes during the session; **Refresh** forces it.
  The line under the title says when the next reading is due, or
  **Closing read 14:58 CT** while the closing one is being kept.
""",
    "/sentiment/sectors": """
**Sector & Industry — the simple version**

How each S&P sector — and the industries inside it — is performing, painted as a
heat band you read down the page rather than a table you read across.

- **Day / Week / Month** — return over each window, filled green up / red down.
  **The colour is the size of the move, not just its direction.**
- **Intensity is judged per column.** Day is compared against the day's own
  spread, Week against the week's, Month against the month's — so a strong day
  looks strong even in a quiet month.
- **Small moves stay dark on purpose.** Under ±0.50% (Day), ±1.00% (Week) or
  ±1.50% (Month) a cell reads flat, so only real moves light up.
- **The rank line** under each sector name restates its position in the pack, on
  whichever column you are sorted by.
- **Click Day, Week or Month** to sort by it; click again to reverse.
- **Click a row** (or **Expand all**) to see that sector's industries.
- **P/C** — put/call volume, plain number, tinted amber above 1.5 (put-heavy).
  It is a ratio, not a return, so it deliberately gets no heat tile.
- **Rotation quadrants** are no longer here — the **RRG** and **Sector Rotation**
  tabs show them properly.
- **Refresh** re-pulls the data (it also refreshes on its own).
""",
    "/sentiment/bullbear": """
**Bull / Bear Map — the simple version**

Where the market is strong and weak, as a tree: eleven sectors, the GICS
**sub-industries** inside each, and the stocks inside those. Click a row to open
the level below it.

- **A sub-industry has no ETF**, so its row is an **equal-weight basket** of the
  up-to-five stocks the GICS map lists for it — each stock counts the same,
  whatever its price. Its code (e.g. 45301020) sits where a ticker would. Its
  **Today** move is the average of its members' moves. A sub-industry with
  fewer than two usable stocks is left out, and its stocks show under **Not in a
  scored sub-industry**.

- **"Bullish" is two facts, not one**, and this page never merges them.
  **Trend** asks whether price is genuinely rising. **vs SPY** asks whether it is
  beating the index. A name can do one without the other.
- **The quadrant chip** is those two facts combined. **Rising · Leading** is
  unambiguous strength; **Falling · Lagging** unambiguous weakness.
  **Falling · Leading** is the one to watch — it is going DOWN, just less than
  the index, and a screen that ranks only on relative strength calls it a buy.
  **No reading** means the cascade could not score that row; it is not neutral.
- **The headline counts rather than judges.** "5 of 11 sectors rising and
  leading" is arithmetic about the rows on screen. There is deliberately **no
  risk-on / risk-off verdict here** — the **Sector Rotation** tab owns that.
- **Breadth** is the share of a group's members confirming the move. A sector
  rising on a quarter of its constituents is a fragile advance, and the bar turns
  red to say so. **Stocks have no breadth bar** — a stock has no members. A dash
  means no reading at all, which is not the same as 0%.
- **Two clocks, and they mean different things.** Trend, vs SPY and Breadth come
  from **last night's** cascade — momentum needs months of history, so there is
  no intraday version of them. Only **Today** is live. If the quote line says
  quotes are unavailable, only the Today column is affected.
- **Refresh** re-pulls the live quotes and republishes the map.
""",
    "/sentiment/rotation": """
**Sector Rotation — the simple version**

Shows which sectors money is rotating **into** or **out of**, vs the S&P 500.

- **The verdict** — Risk-on or Risk-off, in one word, with a sentence saying what
  that means.
- **The gauge** is the whole argument in one picture. Cyclical sectors' momentum
  versus defensive sectors' momentum, on a −3 to +3 scale. The bar runs from zero
  to wherever the reading landed: **left of centre is risk-off, right is risk-on**,
  and the further out, the stronger. The two ticks at ±1.50 are the triggers — a
  reading has to clear one for a rotation to be called at all.
- **The sentence under the spread** tells you whether it *just* cleared the
  trigger (a fresh signal, easy to reverse) or is well past it (entrenched).
- **The band** answers "how much of the index is actually moving?" Every sector is
  a block, and **the width is its weight in the S&P 500** — so Technology at 32%
  is a third of the bar on its own. Red side is rotating out, green side in, and
  the two totals tell you the split. Thin slivers drop their labels; hover isn't
  needed, they are in the panels below.
- **The four panels** are the RRG quadrants, each showing what share of the index
  sits in it. **Leading** is where money is going, **Lagging** where it is coming
  from; **Improving** is turning up early, **Weakening** is rolling over. Inside
  each, one card per sector with its RS-Momentum and a bar for its index weight —
  **all the bars share one scale**, so a long bar means a heavy sector, always.
- The **RRG** chart itself is on its own tab. **Refresh** only (no auto-update).
""",
    "/sentiment/rrg": """
**RRG — the simple version**

The Relative Rotation Graph: where every sector sits against the S&P 500, and
which way it is heading.

- **The four tinted areas are the answer.** Top-right **Leading** (strong and
  still strengthening), top-left **Improving** (weak but turning up), bottom-left
  **Lagging** (weak and getting weaker), bottom-right **Weakening** (strong but
  rolling over). Sectors tend to travel clockwise around the centre.
- **Left–right is strength** (RS-Ratio, 100 = matching the S&P). **Up–down is
  momentum** (RS-Mom). The crosshair is always at 100/100.
- **Dot size is the sector's weight in the S&P 500** — by area, so Technology is
  visibly the elephant. A big dot drifting into Lagging matters far more than a
  small one doing the same.
- **The trail is its last five readings**, drawn as a smooth curve that is faintest
  and thinnest at the oldest — so the trail points the way it is travelling. It
  bends only between readings; it always passes through the real ones.
- Each marker is labelled with its **sector name**.
- **The strip at the top** is the verdict, with the cyclical-versus-defensive
  numbers behind it.
- **Refresh** only — this changes slowly by design.
""",
    "/sentiment/momentum": """
**Momentum — the simple version**

Which sectors, GICS sub-industries and stocks are actually moving — and whether
the current market pays for chasing them. A sub-industry has no ETF, so it is
scored as an **equal-weight basket** of the stocks the GICS map lists for it. Recomputed **once a night**, not live.
The page reads as five numbered steps, top to bottom.

- **1 · Is it worth trading today?** All three states are shown side by side and
  the live one is enlarged, so you can see what today *isn't* as well as what it
  is. *Favorable* = momentum's home turf. *Neutral* = chop, so the score leans on
  a shorter lookback. **Suppressed** = momentum-crash risk (a volatile rebound off
  a low, where the biggest losers rip hardest) — stand aside. Each card ends with
  what to actually do about it.
- **Dispersion** underneath is how spread out the field is, as a percentile. Low
  dispersion means everything is moving together, so a relative-strength screen
  has little to separate — the score still computes, it just matters less.
- **2 · Three levels.** How many names in each universe are in their own top
  quartile. The green panel counts the **stocks whose sub-industry and sector
  both confirm** — the highest-conviction rows on the page — and **lists them by
  rank** underneath. Clicking one decomposes it in section 4; because these are
  stocks, it switches the level selector to Stocks to do it. Hover a ticker for
  its sector and sub-industry.
- **3 · Where the names sit.** The four quadrants as counts: **Leading** (strong
  and still accelerating), **Improving** (weak but turning up), **Weakening**
  (strong but fading — late, don't chase), **Lagging** (weak and decelerating).
  The strongest few are named in each; **+N more** opens the rest of that
  quadrant. **Click any name** to decompose it in the section below.
  Same four names as the **RRG** tab, though the axes differ: RRG measures
  strength purely against the S&P, while this score blends five things of which
  relative strength is one.
- **4 · What a score is made of.** Whichever name you clicked, decomposed into its
  five z-scores (trend, relative strength, acceleration, path quality,
  participation) — the current leader until you pick something else, and
  **Top ranked** puts it back. Leaderboard rows are clickable too.
  Bars run either side of a centre line, which is the universe average.
  **Participation** is how many of a sub-industry's stocks are above their own
  50-day average — leadership its own members don't confirm is thin.
- **5 · Rank over recent sessions.** Steady climbers beat one-day pops. A short
  line means that name has fewer stored sessions, not a shorter trend.
- **Full leaderboard** is collapsed at the bottom — open it for the ranked table
  with every component column.
- The **limits** cards spell out what this page cannot tell you, and the footnote
  counts names that were dropped (too illiquid, too little history, or no quote)
  — that is how a renamed or delisted ticker becomes visible instead of silently
  vanishing.
""",
    "/trade": """
**Trade Analyzer — the simple version**

A read on a single stock over two horizons, across **four screens** that share one
command bar: **Overview · Evidence · Rank Board · Trade Plan**. Type a symbol and
press Enter.

- **Short Term (1–8 weeks)** leads with a **recommendation** — Buy, Buy paired,
  Sell short, Pair short, Stand aside or No trade — plus one line saying what to do.
- **The action is not just the model's opinion.** It combines the model's ranking
  with whether the broad market permits acting on it. That is why a stock the model
  ranks at the very bottom can read **"Pair short"** rather than "Sell short": the
  model predicts the stock will **lag the S&P**, and in a rising market a stock can
  lag and still go up.
- **Read the confidence chip with the action.** It is how far the stock's band sits
  from a coin flip, historically. Even *Moderate* is a small edge — it argues about
  how big a position to take, not about how sure you should feel.
- **The amber line** says how much of the model's weight sits on volatility factors.
  When that is high, the ranking is partly a bet on the market rather than on the
  company.
- **The ranking** is still there, below the rule: which of five bands the stock is
  in, what that band has historically returned versus the S&P, and how often it beat
  it. **Bands are cut from the model's own five-year history, not from today's
  names**, so on any given day they fill unevenly.
- **Long Term (months+)** is a Buy / Hold / Sell scorecard from the company's
  fundamentals and its strength against the market and its sector. It is *not*
  backtested. **"Earnings trajectory" scores the last four quarters of earnings
  surprises** — four clear beats is the strongest reading, a miss in the most
  recent quarter the weakest. That history comes from Alpha Vantage; Schwab's
  feed carries none, which is why the row scored zero for every stock until that
  source was added.
- **Sector, Industry and Sub-industry** sit beside the company's name on all four
  screens. They come from the server's list of US listed stocks; a dash means the
  list has nothing for that symbol, which is normal for a fund or an index.
- **The last panel lists the top stocks in the symbol's industry** — five by
  default — with each one's market value, and says where the symbol itself ranks.
  That rank is popularity (dollar volume and market value, refreshed every
  Saturday), **not** the model's opinion. The model's ranking is the Rank Board.
- **Hover anything you do not recognise.** Every tile explains itself.
- **Evidence** shows each factor's pull and the model's own track record;
  **Rank Board** ranks the whole universe with its safety checks showing;
  **Trade Plan** turns a cleared read into a structure, an entry zone and a time
  stop.
- **Deep Dive** opens a full technical + fundamental + options report in a new tab;
  **AI Query** opens a ready-written chat prompt about the symbol, with a **Copy**
  button, for you to paste into Claude. Both need pop-ups allowed.
""",
    # The three Signal Desk screens below /trade. They had NO guide of their own
    # until 2026-09-20 — the coverage test re-listed the nav lists by hand and
    # never named ``TRADE_CHILDREN``, so all three quietly served the generic
    # default. The test reads ``main._NAV_LABEL`` now, which is the registry the
    # shell itself derives from, so a new route cannot hide the same way.
    "/trade/evidence": """
**Evidence — the simple version**

**Why** the Short Term read says what it says, and **how often it has been right.**
Same symbol as Overview — the command bar is shared.

- **Why — validated factors** — each factor the model uses, scored against *today's
  other stocks* rather than against its own past. The bar runs either side of zero:
  right is a pull toward Buy, left toward Sell. The **weighted composite** at the
  foot is the sum the ranking is built from.
- **IC** beside each factor is how well that factor has predicted the next few
  weeks, historically. Near zero means it is carrying almost nothing today.
- **Model track record** is about the **model**, over the whole universe. If its
  live reading has drifted from the backtest, the warning says so — take the
  recommendation smaller, not differently.
- **This name's history** is the last five reads on *this* symbol and what followed.
  ⚠ Five rows is an anecdote, never a statistic — that is why it shows the rows
  and refuses to score them.
""",
    "/trade/board": """
**Rank Board — the simple version**

The whole universe ranked, both sides at once, with the safety checks showing.
This is the one Trade Analyzer screen that is **not** about the symbol in the box.

- **Two tables side by side** — the model's preferred longs and its preferred
  shorts. They sit together because the board's question is which side it prefers
  *today*, and that is a comparison.
- **GATES** is the column to read. A name can rank top of the list and still be
  gated — earnings inside the horizon, a market filter, a liquidity floor. A gated
  name is a ranking, not a trade.
- **Hide gated** collapses the board to what is actually actionable; the button
  then reads *Showing ungated only* so you can see which mode you are in.
- **The amber line** says how much of the ranking weight sits on volatility
  factors. When it is high the top of the ordering is the high-beta end of the
  universe — the board is partly ranking the market, not the companies.
- **A bottom-ranked name in a rising market is predicted to LAG the index**, which
  is not the same as predicted to fall. The short table says so above itself.
- **Model paper book** below the tables follows the board's own picks, so the
  ranking has a record rather than only an opinion.
- **The board rebuilds itself** once a trading day, before the open (07:10 CT as
  shipped), with the model paper book after it. The *as of* date in the line under
  the header says which day it was scored for.
- **Rebuild** re-fetches history for every name in the universe and re-ranks. It
  takes a minute or two and the button spins until it lands; nothing else on the
  page is blocked meanwhile.
""",
    "/trade/plan": """
**Trade Plan — the simple version**

The cleared read turned into something you could actually place — structure, legs,
entry zone, stop, target, time stop and the events inside it.

- **The time stop is the highlighted row.** It is the model's own horizon: past it
  the read has expired whatever the price has done, and holding on is a different
  trade from the one the plan states.
- **The no-trade card is not an error.** When a side is blocked it says **what
  would change it** — which is a research finding — and, under *if you want the
  exposure anyway*, how to express the view without pretending the model cleared
  it. Both cards are always drawn.
- **Find strikes** hands the symbol and the horizon to the Strategy Finder, which
  builds the structures itself. It stays available even when the plan names none —
  that is exactly when it is most useful.
- **Open in calculator** loads the plan's own legs into the Calculator. It is
  **disabled, with the reason on hover**, when the plan has no options structure to
  model — a plan for shares has no legs to send.
""",
    "/portfolio": """
**Portfolio — the simple version**

Your **real** Schwab holdings, with context.

- **Holdings / Sectors / Performance** — the tabs at the very top of the page.
- **Holdings** — one card per account, topped by its **Free Cash** and **Net
  Liquidity** (cash + market value): **Shares** and **Options** apart (price,
  trade price, unrealized P/L in $ and %, day P/L), and a
  credit or debit **spread is one row**, and so is a **butterfly**, an
  **iron condor** or a **put / call condor** made of two spreads, and a
  **backspread** (short one, long two; no Review or Rescue button). Live P/L (green gain, red loss), and an
  option expiring **today** has its date in amber.
- **Sectors** — are you over- or under-weight vs the S&P?
- **Performance** — letter grades per position; click one for advice.
- P/L streams live. The positions themselves are read again from Schwab every
  2 minutes in market hours and hourly outside them (Settings → Configuration
  → Portfolio), so a trade you just opened or closed shows within 2 minutes;
  **Refresh** reads them at once and rebuilds the grades.
- **Progress** — the last column of each account's Options table, one word per
  open option trade: *On track*, *Near target*, *Behind*, *At risk*, *Past its
  stop* and so on. Hover over it for where the price stands between the price
  it opened at, its target and its stop. It describes the trade; it does not
  tell you what to do.
  When a trade's progress changes (say *On track* to *At risk*) you get one
  push, in market hours, and a summary of every open trade is pushed half an
  hour after the open and half an hour before the close. **Coming up** lists
  earnings before the trade expires, an ex-dividend date for a short call, and
  a short leg that could be assigned; a warning is amber and pushed once, and
  puts an amber ⚠ after the Progress word: hover over the ⚠ for the warning.
- **Exits** — a trade with no working stop or no working take-profit at Schwab
  has an **Exits** button in the last column: the missing one(s) as ThinkorSwim
  text behind **Copy** buttons (the stop, the limit, and **Copy both** when
  both are missing), priced off the fill when the app sent it and
  watched it fill, else off the price it opened at. It goes once both are
  working at Schwab. Not shown for an account whose orders the app does not
  read (the IRA).
- **Rescue** — a trade whose progress is *At risk* has a **Rescue** button at
  the far right of its row. It opens the rescue choices for that trade (close,
  roll, narrow and so on), priced from the live option chain. Each choice that
  is an order has a **Copy** button with the ThinkorSwim order text; a roll has
  two, *Copy close* and *Copy open*. Nothing is sent to Schwab from here: you
  paste and place the order in ThinkorSwim yourself.
  Each choice shows the **worst case** and **best case** for the whole trade
  if you take it, the **chance of profit**, and the chance it ends better than
  closing now. The top line gives the same for doing nothing.
  When a spread can become a **condor** or a **butterfly**, a box says which
  fits better: the higher **expected result**, or the **market read** (dealer
  gamma, walls, trend, earnings) when the two are too close to call.
  The menu also rolls out to up to three dates, rolls strikes one or two
  widths, moves an iron condor's tested or untested side, offers a
  broken-wing butterfly, leg out (buy back the short) and, for a short put
  held alone, a jade lizard. Every choice keeps the loss capped; one that can
  lose more than holding is tagged **Raises the worst case**.
- **Review** — every option trade has a **Review** button in the last column.
  Claude reads the trade (progress, dealer positioning, volatility, earnings,
  headlines, the market regime) and picks up to three moves, each with why,
  from the moves the app priced: the rescue menu and, for a trade in profit,
  rolling in for more credit, rolling a winning long option or debit spread
  to take cash out, or taking part of a debit spread off. Every figure is the
  app's; a read that writes one of its own is withheld. Outside market hours
  it says the prices are the last close. Same Copy buttons; nothing is sent to
  Schwab. Up to two minutes. Rescue, in faded red, sits at the far right.
- **Stop notices** — in market hours you get one push when an open option trade
  is close to its stop, one when it reaches it, and one when a stop order
  fills. The stop is your working stop order at Schwab, re-read every minute
  (a trailing stop at the level Schwab has it); a trade with no stop order is
  judged against a stop worked out from your ThinkorSwim stop percentages, and
  the notice says which. It only tells you; nothing is sent to Schwab (Settings →
  Configuration → Portfolio).
""",
    "/market": """
**Macro Board — the simple version**

A live grid of macro tickers, grouped into framed panels by category.

- **Colored tiles** — green means risk-on (up), red means risk-off, grey is flat
  or has no data. Fear gauges like VIX flip: up = red.
- **Options Sentiment** — **Put/Call** (cap-weighted sector ratio) and **Net Prem**,
  the dollar-weighted call-vs-put **premium** across the ~45 collected symbols
  ("Call 46%" = more money through calls, green). It's a money-weighted Put/Call,
  not net buying (Schwab has no tape).
- **Premium sublines** — the index (SPX/NDX), broad-ETF (SPY/DIA/QQQ/IWM) and
  mega-cap tiles show a small **call/put premium** line ("Call 37%"/"Put 11%")
  for that name; the **BIG10** tile (in the Top 10 frame) shows the net of its 10
  members (the Mag-7 plus AVGO/PLTR/AMD). A dash means that name isn't in the
  collected universe.
- **Ranked frames** — **Sectors**, **Broad Market**, **Top 10**,
  **Industries** and **Countries** re-order themselves by the day's
  move, biggest gainer first, so the leaders and laggards are always at the ends.
  Every other frame keeps its curated order (VIX before its tenors; the cash
  indexes paired with their futures) because that layout is itself information.
- **Advancing / Declining** (top rail) — a breadth count across those same
  ranked **stock** frames only, so a bid VIX or a rallying Treasury doesn't count
  as a decline. The BIG10 tile is skipped, since it's the average of the ten
  mega-caps already counted beside it.
- **All Stocks — New Highs / New Lows** (top rail, beside it) — two lines: how
  many of the ~3,400 stocks priced **$5 and up** on the NYSE, NASDAQ and NYSE
  American **made** a new **52-week**, **13-week** and **4-week** high today
  (top line, green) and a new low today (second line, red). A new high means
  today's high rose above the stock's highest high of the window before today; a
  stock that only matched its old high, or has not traded today, is not
  counted. It reads the whole market, not the board's tiles: more highs than
  lows is a broad uptrend. Stocks under $5 are left out, because most new lows
  are penny stocks. The counts come from TradingView's screener, which runs
  **15 minutes behind** the market: every minute from 08:45 CT (15 minutes
  after the open) until 15 minutes after the close, and once more just after
  that; 13 weeks is its 3-month window and 4 weeks its 1-month. Until 08:45 the
  board still shows the last session's counts, greyed. Greyed and marked **as of the close** when they
  are from an earlier session, and **as of** a time (*as of 10:00 CT*) when the
  refreshes have stopped during the session. **Hover a count** for its
  sectors (the 11 GICS sectors), the most stocks first; **click a sector** for
  its stocks, the biggest move first, with each one's industry, price, change
  and the day's high (or low) it reached. Settings → Configuration → New highs
  / lows, which also holds the industry → sector map.
- **Sector tiles** are headed by the sector's name (Energy, Technology), with
  the fund's symbol (XLE, XLK) on the line under the price.
- **Hover a fund** — on a Sectors, Broad Market, Industries or Countries
  tile the card lists the fund's top five holdings with each one's price and move
  since the previous close. Foreign companies show their US line. A line that
  hasn't traded for four days reads **last** and its trade date instead of a move.
  The lists are kept by hand (Settings → Configuration → Fund holdings), and the
  card says when they were checked.
- **Hover a tile for its chart** — rest the pointer on a tile for half a second
  and the card opens with its description (or a fund's top holdings) and, under
  it, a **TradingView chart** of the tile: 5-minute bars of the latest session.
  A quick pass over the board opens nothing. Move the pointer into the card to
  keep it open; it closes when the pointer leaves both the tile and the card, and
  only one chart is open at a time. **Expand** opens TradingView's own full chart
  for that symbol in a new tab, with every timeframe and tool. The free chart
  runs about **15 minutes behind**, even for stocks and funds; the price on the
  tile is Schwab's live one. TradingView's free chart refuses the CME futures and
  the CBOE, S&P and Nasdaq indices, so **VIX, VIX1D, VIX3M, SKEW, SPX, NDX,
  DXY, /ES, /NQ, /YM and /RTY** show their text and **Expand** only. The app's
  own Put/Call, Net Prem, BIG10 and ADVN-DECN, plus DSPX, MGTN and DECN, have no
  TradingView equivalent and show text only. Settings → Configuration → Tile
  charts turns it off or changes the bar size, theme and delay.
- **Skin toggle** (top right) switches between the two board looks; your choice
  is remembered.
- **Futures tiles** — **/ES**, **/NQ**, **/YM** and **/RTY** name their contract in brackets
  (`/ES[Z26]` is December 2026). They move to the next quarterly contract by
  themselves, 8 days before the old one expires; the price steps by the gap
  between the two contracts on that day.
- **Futures change** is measured from the last session's close. Schwab keeps the
  day-before close for a while after the 17:00 CT reopen, so the board uses the
  last price it saw during the 16:00–17:00 halt until Schwab catches up.
- **Auto-updates** every ~3 seconds during market hours, ~15 outside them —
  futures trade nearly around the clock, so off-hours stays live — and every 60
  seconds at the weekend, when futures are closed too.
""",
    "/eod": """
**EOD Report — the simple version**

An end-of-day summary of the day's options activity and paper trading.

- **Summary tiles** plus per-section tables (scanner, captured, paper).
- **Five books, each with its own Daily / Weekly / MTD table:** your **Manual
  paper** trades, the **Captured signals**, the **Trade ideas**, the **Shadow
  ideas** and the **Vetted ideas**. While **Book the posted ideas** is on (Settings -> Configuration), every
  idea the app posts is booked on the Paper Ledger and tagged, and it is counted in
  its own book, never in Manual paper. The shadow ideas (picked after a scan,
  never posted) and the vetted ideas (the pick made after dropping the trades the
  market contradicts, booked only when it differs from the hourly's) are books of
  their own too. A tile each for the trade, shadow and vetted ideas shows today's
  idea profit and how many closed.
- **Detail → Trade ideas** lists the ideas posted today (when, structure, grade,
  entry, exit, why it closed, how long it was held, the worst point it reached in
  dollars and as a share of its maximum loss, and the result), the ones closed today
  that were posted earlier, and the ones still open at their last mark. Closed profit
  is totalled for the day, week and month; **open trades are shown on their own line
  and never added to those totals.**
- **Detail → Shadow ideas** is the same three tables for the shadow ideas, with
  *Picked* where the trade ideas say *Posted*. **Detail → Vetted ideas** is the
  same three tables for the vetted ideas, kept apart from the shadow ideas.
- **Weekly idea review** (the button at the top) opens the weekly look back at the
  trade ideas, written at the end of each week. Every figure in Claude's assessment
  there is one the app computed; whether Claude used it with the right subject is
  not checked.
- **It saves itself at 3:15 pm CT** every trading day, a quarter of an hour after
  the close (12:15 pm CT on a half day). You don't have to be here, and you don't
  have to press anything.
- **Generate** saves a dated HTML snapshot you can reopen later — use it for an
  extra snapshot, or to catch up a day the machine was off for. It **replaces that
  day's saved files**, so it asks first and names the date.
- **It will not overwrite a real report with an empty one.** If the stack is
  stopped when you press Generate, every cache reads back empty — the report
  would be a full-looking document of "No captured signals." notes — so nothing
  is written and it says so. Start the stack and press it again.
- **Archive** — pick a month to list that month's saved reports, newest first;
  each day opens its **Summary** or **Detail** in a new tab.
""",
    "/model-health": """
**Model Health — the simple version**

How well the chances the app states have matched what happened, and whether the
inputs behind them still look like they used to. **It only reports:** nothing
here changes a chance, a rule or another page.

- **Each row is one stated chance:** the 08:36 and 15-minute scalp chances, and
  the short strike's delta read as a win rate for each kind of captured signal.
- **Brier** is the average squared gap between the chance said and what happened
  (0 is perfect; lower is better). **Usual rate's Brier** is the same score for
  simply saying the usual win rate of that group, from earlier days only.
- **Difference (95%)** is the model's Brier minus the usual rate's, with a range
  over whole days. Below zero the model was closer.
- **Verdict:** *Beats* when the whole range is below zero, *Does not beat* when it
  is all above, *Matches* in between. Under 20 days of results it reads *Too few
  days*: a verdict on less would be noise.
- **Weekly refit history** (under each scalp chance) is the Saturday refit's own
  test on the weeks it had not seen. It is the refit's result, not the live one.
- **Inputs** says whether what goes into the chance has drifted: the last 5
  sessions against the ones before. An input is flagged only when a shuffle of
  whole sessions says a move that large is unlikely by chance. Open a model below
  the table for which inputs, and whether a reading simply went missing.
- **Said against happened** lists, for each band of stated chance, the average
  said and the share that came true.
- **Said live** (the last three columns of the Range forecast table) scores the
  forecasts made during the session, exactly as they were said on the Expected
  Move page, against the range that followed. It needs 40 days before a verdict.
- **The delta win rate** states the odds of expiring out of the money, while the
  app closes trades earlier, so part of any gap is that difference.
- It is computed **each trading night after the 16:20 scalp job**, and a dated
  report is saved beside it. **Recompute** runs it now; the table repaints only if
  a figure changed. Settings → Configuration → Model Health holds its settings.
- **Range forecast (shadow)**, the second table, forecasts how far SPY, QQQ and
  $SPX still travel (high minus low) over the next 30 minutes, 60 minutes and the
  rest of the session, every 15 minutes, from bars already closed. It is scored
  against two simple predictions: recent realised volatility, and the implied
  move from $VIX (or $VXN for QQQ). **Beats** means its forecasts were closer
  over whole days; **Inside 10th to 90th** should sit near 80%. It is a
  forecast of how far, never of which way, and nothing uses it.
- The range forecast's **Inputs** check looks only at the overnight gap, the
  volatility index's change since the open, and volume against its usual level.
  The volatility LEVELS are left out on purpose: they move in weeks-long
  stretches, so they would always look shifted.
- **Exit chance (shadow)**, the third table, asks of every mark of a closed
  captured credit signal: did it still gain a quarter of its credit before
  losing all of it? Every trade is judged by that one rule. A model reading the trade's
  path (best and worst so far, time used, short delta, distance from the short
  strike) is scored against the plain rate by how far the trade had already
  travelled. **Beats** would mean the path tells more than the distance; until
  enough days are scored it reads **Too few days**. Nothing uses it, and no exit
  changes.
- **Entry chance (shadow)**, the fourth table, asks how likely a trade was, from
  what was known at entry, to reach its profit line before its loss line. It is
  scored against the usual win rate and against the app's own entry score; only
  beating both would tell you something new. Nothing uses it.
- **Stated chances (shadow)**, the fifth table, compares each chance the app
  states with what happened: a scalp reaching its target, a short strike
  finishing out of the money, a trade idea ahead at expiration. It then asks
  whether a correction learned from earlier trades would have been closer. It
  never shows a corrected chance, and no chance on any page changes.
- **Alert quality (shadow)**, the sixth table, asks of each flow alert type: was
  the half hour after an alert wider (high minus low) than that symbol's usual
  range at that time of day? **Wider after the alert** is how often it was;
  **Wider at other times** is the same question asked of that symbol's other half
  hours the same day, so a busy day lifts both. The **Difference** is the first
  minus the second, in percentage points; **Beats** means alerts were followed by
  a wider range more often, over whole days. **Left out** counts alerts that
  could not be scored (too late in the session, too early in the record, no
  price). Every alert is kept from 2026-11-14, so most types read **Too few
  days** for months. Gamma flip alerts are kept but not scored until the gamma
  regime study has read. Nothing changes an alert, a push or a ranking.
""",
    "/social": """
**Social Cards — the simple version**

Every market report, trade idea and blog entry has a picture card for sharing. This
page has them all, newest first, each ready to post on X, or on Facebook and Instagram.

**Cards**

- **The open card** is at the top: its picture, and the exact text that will be posted.
  Switch between **X** and **Facebook and Instagram** to see each one. Click any picture
  below to open that card instead.
- **The filters** show one kind at a time. **Still to open** leaves out every card
  you have already opened in both X and Meta.
- **Download** saves the card as a JPEG file.
- **Post to X** opens X's own post window with the text, link and hashtags filled in
  and puts the card on your clipboard. Click in the post, press **Ctrl+V**, then
  press **Post**.
- **Post to Meta** opens Meta Business Suite with the caption and the card filled in
  for Facebook and Instagram. Wait for the green note there, then press **Publish**.
  It needs the x-poster add-on in this browser (Edge on your PC): without it the post
  opens empty.
- **Opened in X** means its window was opened from this page. Neither button posts
  anything by itself, and the app cannot see whether you pressed Post. If no window
  opens, allow pop-ups for this site.

**Where the pictures come from**

- **Market reports and blog entries**: Claude reads the whole text and plans a picture
  of its main point. A second Claude then looks at the picture without the text and
  says what it is about, and only after that checks it against the text, number by
  number. One that fails is made again; if none passes, the plain card is used. It
  takes one to four minutes, and a report's page and post wait for it.
- **Trade ideas**: the trade over the stock's own price chart, with the company's logo.
  Only logos that are free to use are shown; without one the card shows the name.
- Trade idea cards appear only while trade ideas are published to the site (Settings →
  General); the page says so when they are not. Posts made before launch are not listed.

**Write a post**

Write a one-off post for the app's X account, and see everything the app has
posted there.

- **Text** is the post; **Link** and **Hashtags** go on the lines under it. The
  counter shows the length the way X counts it (a link is always 23, an emoji
  2). It turns **red** when the post is too long — the service will then drop
  hashtags from the end first, and only then cut the text. The **Preview** is
  exactly what will be sent, unless `x.max_tags` is set to something other
  than 4 (the page previews four hashtags at most).
- **Image** — optionally attach one PNG or JPEG of up to 5 MB.
- **Open in X** opens X's own post window in a new tab, filled in with the
  Preview, and puts the image on your clipboard. Click in the post, press
  **Ctrl+V** to add the image, then press **Post** in X. It needs no X keys, only
  that this browser is signed in to X. The image replaces what was on your
  clipboard. The app cannot see whether you posted, so nothing appears in Post
  history. If your browser blocks the tab, allow pop-ups for this site.
- **Post from the server** asks first, then hands the post to the options service,
  which sends it. The result lands in Post history a moment later.
- **That button is off, and dry, until you set it up.** Nothing it sends reaches X until the `x`
  block in `shared/notifications.json` has its keys filled in and is enabled;
  while `x.dry_run` is on, every post is logged as *Dry run* and nothing is
  sent.
- **Hashtag defaults** for the market reports and trade ideas live in
  `x.hashtags.*` there. This page's own defaults (`#options #trading` and the
  neuralstrike.co link) are built in; it does not read `x.hashtags.marketing`.
  `max_tags` caps how many hashtags any post carries. A **daily cap** (`daily_cap`)
  limits how many posts go out per day; past it a post is refused.

**Post history**

- **X** logs every post the app makes to X — market reports, the
  trade ideas and posts from this page — with a link to each one that
  went out, or the reason it did not (refused, failed, over the daily cap).

**Facebook and Instagram**

Every trade idea and every market report also posts **by itself** to the
Facebook Page and the Instagram account: nothing on this page sends it. The
second table logs each one, one row per network.

- **Facebook** posts the caption with the trade's or report's own page as its
  link, so Facebook shows the card. A row that went out links the Facebook post.
- **Instagram** posts the card with a caption that writes the page's address out
  and says *Link in bio.*: Instagram does not make a link in a caption work.
- **It is off, and dry, until you set it up.** Nothing reaches Meta until the
  `meta` block in `shared/notifications.json` has the Page id, the Instagram
  account id and an access token, and `enabled` is on. While `meta.dry_run` is
  on nothing is posted, but each post still checks the ids and the token with
  Meta: *Dry run* means that network is set up right, *Failed* says what is
  wrong. An idea or report with no page of its own (the site switch off) is not
  posted to either, and shows as *Refused: no page*.
- **A network that fails** is tried again only when the same market report comes
  back, never once it posted or may have (*Unknown*). The hashtags, the daily
  caps and the caption's wording are in Settings → Configuration → Facebook and
  Instagram.
""",
    "/blog": """
**Blog — the simple version**

Put an entry on the public site's Blog, and take one off. The Blog's list of
entries is at neuralstrike.co/blog.html; typing neuralstrike.co/blog takes you
there too. An entry is one self-contained HTML document, and each has a page
of its own at neuralstrike.co/blog/ followed by its address.

- **Nothing is public until you press Publish.** Uploading a file only makes a
  **draft**: a cleaned copy that waits on this page, where only you can see it.
- **Add a draft** — choose an HTML file. The blog service cleans it and it
  appears under **Drafts waiting** a moment later. The file must be UTF-8 text
  and no larger than the size shown under the upload box.
- **What cleaning removes** — scripts, forms, event handlers, embedded frames,
  images, and links out to other sites' stylesheets. Each draft says what was
  taken out. The typefaces it asks Google Fonts for are copied onto this server
  instead, and the draft says so if one could not be. **Scripts never run** —
  not in the preview, and not on the site.
- **Preview** shows the cleaned document exactly as a visitor would see it.
  Look at it before you publish: cleaning can change how a page looks.
- **Title, Summary, Tags** are what the Blog's list of entries shows. **Address**
  is the last part of the entry's web address; the full address is printed
  under the box. Use letters, digits and single hyphens. Publish stays greyed
  out while the title is empty or the address cannot be used, and the reason
  (one at a time, the title first) is shown in red under the address.
- **Publish** asks first, then puts the entry on the public site at once.
  **Discard** deletes the draft; nothing public changes.
- **To replace an entry**, pick it under **Replace an existing entry** before
  you choose the file. The draft then says which entry it replaces, keeps that
  entry's address and starts with its tags; the title and summary come from the
  new document. The old version stays public until you publish the new one.
- **Published** lists what is on the site, newest first. **Open on the site**
  opens the entry in a new tab. **Unpublish** removes the page from the public
  site and its address stops working; to bring it back, upload the file again.
- **If the site is switched off** in Settings (Configuration, Site blog, "Write
  entries to the site"), Publish and Unpublish change nothing on the public
  site and the message says so: an entry you unpublish stays up. Switched back
  on, the site catches up by itself within the refresh time set there.
- After Publish, Discard, Unpublish or an upload, the button waits for the blog
  service's answer and a message at the bottom of the screen says how it went.
  If the service is stopped nothing happens: the button waits, then comes back.
  System Status shows whether the service is running.
""",
    "/status": """
**System Status — the simple version**

Shows whether each part of the app is alive. **Updated** in the corner is when
the last check ran — the page re-checks itself every 15 seconds, and
**Refresh** does it now.

- **Green/red cards** — Redis, the Schwab gateway, your Schwab login, the eight
  services, this web app, and the public live screens beside it. The gateway's
  card also says which mode its market data store is in and counts its faults. The live
  screens are a separate app on their own address: if that card is red the
  public site is down, and nothing about your own screens is affected.
- **tastytrade API** — the second market data feed, which /ES and /NQ gamma comes
  from. *Off* means it is switched off, which is not a fault. Online, it says
  how many connections and subscriptions it holds; *still being sent* after a
  reconnect means some prices are up to five minutes from coming back. Red gives
  the reason: the sign-in, the connection, or a symbol with no data. A failed
  sign-in is tried again by itself, up to an hour apart. **Restart** tries it now
  and rebuilds the connections; if tastytrade refuses, nothing changes. *Refused
  the credentials* means waiting will not help (a password reset can cause it):
  the automatic tries have stopped, and the client secret or refresh token must
  be replaced on the server.
- **Data feeds** — under the cards. One line, *Schwab only*, while the second
  market data feed (tastytrade) is off, which is how it ships. With it in
  *shadow* or *on* it shows each feed's state and reason, which feed serves
  which symbols, which symbols are warm or cold (a cold one has no data yet),
  subscriptions used per connection, switches per symbol, and in shadow how many
  contracts the two feeds share. *Fallbacks* and *Schwab bad Greeks* appear only
  when a feed flapped. It is read-only; the setting is under
  Settings → Configuration → Market-data feeds.
- **Data freshness** — confirms each service is not just *up* but actively
  publishing: a service can answer a health check with its scheduler wedged.
  It flags data that's gone stale. A view is only judged when
  its publisher is actually due to run: the **scanner** only scans during the
  session, so overnight and at weekends its age is left alone rather than
  reported as a fault. Everything that publishes round the clock is still checked
  round the clock, with a longer allowance outside market hours.
- **Restart** brings an offline piece back, and **asks first** — the question
  says what that particular restart costs. Restarting *this web app* disconnects
  the page you are looking at, and restarting the *Schwab gateway* while the
  market is open takes market data away from every service for a few seconds.
- **Authorize** (or **Re-authorize**) renews the Schwab login, which lasts **7
  days**; the clock beside it counts down what is left, to the second. It is
  green while it runs, yellow under 6 hours (Settings → Configuration, Server
  alerts) and red once the sign-in has expired. It opens a dialog with
  three steps: log in at Schwab in a new tab, copy the address of the page
  Schwab then sends you to (it will not load — that is expected), then come
  back and press **Paste and sign in**. Do it straight away: the code in it
  lasts about 30 seconds. It works from any browser signed in to this app, a
  phone's included, and the sign-in warning push links straight to this dialog.

You do not have to keep this page open to find out something broke. A part that
goes down and stays down, a scheduled job that fails (the nightly backup, for
one) and a Schwab login with two days or less left each send a **Server alert**
to your phone. The Schwab login is checked every morning at 07:30 CT.
""",
    "/settings": """
**Settings — the simple version**

Three tabs. **General** holds the app's own preferences (below). **Appearance**
sets every colour and font, with a live preview; a saved change shows after a
web GUI restart. Its **Dealer Positioning** group holds the put and call
colours and the shades the heat map grades through. **Configuration**
holds every trading setting — scanner floors, the paper books' per-trade
caps, exit rules, flow alerts, market hours and schedules, symbols, local market
data, the sector map and commissions — each with a plain-English explanation. Changes are saved as
overrides on top of the shipped values, so **Reset to shipped values** always
takes you back and an app update never overwrites what you set; that Reset
returns every editable setting in the file, so it asks first (read-only entries
written by hand in config/local, like a news feed list, stay). **Save** offers to restart the
services that read them, and that dialog stays up — with its button spinning —
until every one has answered.

One Configuration category, **Local market data**, decides whether the app may
reuse market data it has already fetched from Schwab instead of asking again.
It ships on **Shadow**: every request still goes to Schwab and the app only
counts what it could have reused. **On** answers repeat requests from the data
already held, which lowers the Schwab call count; **Off** switches it out. Its
changes apply at once, with no restart.

The General tab controls the alert chimes, notifications and the ticker.

- **Audio alert / sound / volume** — what plays when new signals appear.
- **Market-hours only / minimum score** — when the app is allowed to bother you.
- **Push notifications** — a Discord and a Telegram checkbox for each kind of
  phone alert: ticked means it is sent there. Applies to the next alert, no
  restart. **Server alerts** is the row that tells you a part of the app is down,
  a scheduled job failed or the Schwab login is about to expire; leave it on. The
  trade idea also has **Calendar**, which creates a Google
  Calendar event when it posts (one-time setup in the User Guide; the Calendar ID
  goes under Configuration → Push notifications).
- **Ticker** — the scrolling market-summary bar at the bottom of every page.
  It scrolls the latest market report — its headline, its highlights, then
  which report they came from — and changes only when a new report is
  published. It makes no Schwab or Claude call. Switching it off only hides
  the bar.
- **API usage** — how many calls the app made to Schwab (counted at the
  gateway) and to the Claude API (counted at each call site), for today, the
  last 7 days and the last 30 days. **Answered locally today** counts the requests the gateway
  answered from data it already held; they never went to Schwab, so they are
  not in the Schwab counts. It stays at zero while Local market data is on
  Shadow. The four automatic gamma briefings run on the Claude
  subscription instead, so they only appear here on a day one falls back to
  the API.
- **Maintenance** — **Vacuum GEX history DB** shrinks the intraday options
  database on disk (run it after hours; it locks the file for minutes). It
  **asks first**, and the question says whether the *purge* switch above it is
  on — with it on, every saved session but the last five is deleted. The button
  spins while it runs and the tool's own output lands under it.
- **Test sound** also unlocks browser audio (browsers block it until you click
  something). The **User Manuals** are a tab under **More**, not here.
""",
    "/manuals": """
**User Manuals — the simple version**

Links to the full documentation. Each manual opens in a new browser tab, and a
Word (.docx) copy of each one sits beside the HTML under `docs/manuals/`.

- **User Guide** — how to use everything.
- **Reference Guide** — what each tab and sub-tab is *for*, why it matters and when
  to open it. Start with its one-page summary.
- **Technical Reference** — the math behind every number.
- **API / Developer Reference** — for developers extending the app.
- **Options Glossary** — plain-English definitions of the words the other four
  assume you already know.
""",
    "/guide": """
**How to Use This App — the simple version**

A plain-English tour of the site for a first visit, and the last row of the menu,
under **HELP**.

- **What do you want to do?** — search the pages and the words; the rest hides.
- **Getting around** — click a part of the small picture of the screen to read how
  the menu, the tabs, the top bar and the market pill work.
- **What the colours mean** and **a good first visit** — six pages in a sensible order.
- **Every page, and how to use it** — click a page's tile for its details: what it is
  for, how to use it, where it sits in the menu, a link to open it and, where
  the page has one, a link to watch its narrated tour. In the app that is every
  page of the menu; the public site leaves out the pages it does not publish.
- **Words you will see** — a short list of the trading terms the pages use.
""",
    "/terminate": """
**Stop All Services — the simple version**

A big red stop button for the whole local stack.

- Confirming stops the gateway, the services, this web app and the public live
  screens — the page then goes unresponsive (that's expected), and the public
  site goes dark until you start the stack again.
- Re-launch with `systemctl --user start trading-<env>.target`. Redis keeps running.
  If the public site runs as a system unit (its own user), it also needs
  `sudo systemctl start trading-<env>-webgui_live`, or comes back at the next boot.
- Confirming also asks for the 6-digit code from your authenticator app. A wrong,
  missing or already-used code refuses the stop; nothing is stopped.
""",
    "/logout": """
**Sign out — the simple version**

Ends this browser's session and returns you to the sign-in page.

- It also ends **Keep me signed in for 30 days** on this browser, so the next
  sign-in asks for your password and authenticator code again — which is the
  point on a borrowed or shared machine.
- It signs out THIS browser only. Other devices stay signed in.
- Nothing running is affected: the services and the collectors all carry on. Signing out is not stopping anything.
""",
}

# /eod/detail shares the EOD guide.
HELP_MD["/eod/detail"] = HELP_MD["/eod"]

HELP_MD["/eod/weekly"] = """
**Weekly idea review — the simple version**

A once-a-week look back at the trade ideas the app posted: which kinds of idea
worked, which did not, and what the week's closed and still-open trades looked like.

- **When it is written:** after the close on the **last trading day of the week**
  (Friday, or Thursday when Friday is a holiday), at 3:30 pm CT. Pick a week from
  the list; the newest is shown first. Before the first one is written the page
  says so.
- **Who writes what:** the app computes every number from the Paper Ledger's
  trade-idea rows, and Claude writes the assessment from them. Before the report
  is saved, a paragraph holding a number the app did not compute is dropped, and
  so is a suggestion holding a number that is not one of the groups it cites.
  So **every figure in it is one the app computed** — but whether Claude used it
  with the right subject (or sign) is **not checked**. Read a figure against the
  tables below before acting on it.
- **Thin patterns are labelled.** A group with too few trades to mean anything is
  marked "few trades" — read it as a note, not a finding.
- If Claude could not be reached that week, the report still saves with all the
  numbers and one line saying the assessment is missing.
- **It is informational.** Nothing here changes a signal, a score or a setting on
  its own; any change is yours to make.
"""

_DEFAULT = (
    "**Quick help**\n\n"
    "Use the left nav to move between pages. Hover this **?** on any page for a "
    "plain-language guide to that page and how its settings change the results."
)


def help_md(active: str) -> str:
    """Return the idiot's-guide Markdown for a route (falls back to a default)."""
    return HELP_MD.get(active, _DEFAULT)


# ---------------------------------------------------------------------------
# Per-sub-tab hover help.
#
# The pages that carry a second row of "view" tabs under the main strip
# (Scanner, Dealer Positioning/Gamma, Simulator, Rescue, Portfolio) attach an
# individual hover tooltip to each sub-tab so a reader can learn what GEX / Charm
# / Replay / etc. mean without leaving the page. Keyed by route -> {tab value:
# plain-text tooltip}. The tab *value* is what the page passes to ``ui.tab(...)``
# (NOT the display label) — for Gamma that's the internal view key ("GEX",
# "Charm", …) and the Net-Prem group keys ("indices", …).
#
# Keep these to ONE or TWO plain sentences (tooltips render as plain text, so no
# Markdown), focused on what that view/tab shows and when to reach for it.
# ---------------------------------------------------------------------------

SUBTAB_HELP: dict[str, dict[str, str]] = {
    "/options/scanner": {  # Option Signals
        "0-DTE": "Short-dated trades — 0 to 4 days to expiration, not only "
                 "today. Credit spreads and the other structures (debit "
                 "spreads, straddles, butterflies, condors) in one table. "
                 "Fastest decay, highest risk. Check the Expiry column: anything "
                 "past today is held overnight.",
        "Swing": "Trades 5 to 15 days out — slower decay, more room to be right. "
                 "Credit spreads and the other structures in one table, "
                 "calendars among them.",
        "Directional": "Single-leg long or short calls/puts — a plain bullish or "
                       "bearish bet, scored on fit + quality (not the premium model).",
    },
    "/settings": {
        "General": "App preferences: alert sounds, spoken alerts, which phone "
                   "alerts go to Discord and Telegram, the ticker, API usage "
                   "and maintenance.",
        "Appearance": "Every colour and font in the app, with a live preview, "
                      "including the Dealer Positioning put and call colours. "
                      "Saved changes show after a web GUI restart. The public "
                      "website keeps the shipped look: your changes here are "
                      "yours alone.",
        "Configuration": "Every trading setting — scanner floors, per-trade caps, "
                         "exit rules, flow alerts, schedules, symbols, "
                         "local market data, the sector map and commissions — "
                         "with plain-English help.",
    },
    "/options/gamma": {  # Dealer Positioning — the analytics lenses
        "GEX": "Gamma exposure by strike — where dealers must hedge. Big positive "
               "walls tend to pin price; negative gamma amplifies moves.",
        "Charm": "Charm — how dealer delta drifts purely from time passing. Shows "
                 "the hedging pull that builds into the close.",
        "DEX": "Delta exposure by strike — the net directional hedge dealers carry. "
               "Its zero-crossing is the gamma 'flip'.",
        "Vanna": "Vanna — how dealer delta shifts when volatility (IV) changes. "
                 "Matters most on big IV moves.",
    },
    "/options/net-premium-flow": {  # Net Premium & Flow (moved 2026-12-05)
        "Flow": "One symbol through the session: its price and, on the same clock, "
                "its call and put premium (today's volume at current option prices) "
                "with the gap between them filled, plus the premium by strike.",
        "Net Prem": "Net options premium (call $ minus put $) for many symbols at "
                    "once — pick from the board of 28 across indices, sectors and "
                    "mega-caps.",
        "Open Interest": "Open interest by strike and expiry — where the open "
                         "contracts sit across every expiration the symbol has "
                         "($SPX shows its nearest twelve; scroll sideways for "
                         "the ones that do not fit). The "
                         "cells and the put and call bars share one strike "
                         "axis, and a rail on top places the price among the "
                         "walls and max pain for the expiry you click.",
    },
    "/options/simulator": {
        "Price & Time": "Price & Time — slide the price up/down and fast-forward "
                        "time to your expiry; a line under the sliders reads the "
                        "profit or loss.",
        "Volatility": "Volatility — multiply implied volatility and see, in a table, "
                      "how much a volatility move helps or hurts the position.",
        "History": "History — how the whole position would have done along the "
                   "underlying's recent real price path, bar by bar, with its "
                   "profit / loss.",
    },
    "/options/rescue": {
        "At-Risk Board": "Your paper credit spreads that are tested or critical, "
                         "ranked by heat, each with ranked fix-it options.",
        "Ad-hoc Trade": "Paste in any credit spread (not from the paper book) to see "
                        "advisory rescue ideas for it.",
    },
    "/portfolio": {
        "Holdings": "Each account's shares and options, a spread as one row, with "
                    "live P/L and each option trade's progress.",
        "Sectors": "Your sector weights versus the S&P benchmark (over/under-weight).",
        "Performance": "Per-position letter grades and a composite; click a row for "
                       "advice.",
    },
}


def subtab_help(route: str, tab_value: str) -> str:
    """Return the plain-text hover tooltip for a page's sub-tab (or "" if none)."""
    return SUBTAB_HELP.get(route, {}).get(tab_value, "")
