# Flow Alerts by symbol: design

Date: 2026-12-24. Status: the owner asked for these documents after seeing the final
mockup. Three calls marked "Open" at the end still need an answer; each has a default
the build uses until then.

Mockup: https://claude.ai/artifact/LoBgogabJ1eR4TNraHRsty, third screen (private to the
owner). Everything a builder needs from it is written out here. Where the two differ,
this document wins; the differences are listed under "Calls".

Traced against `origin/main` at `51aedbe`.

## Why

The page is `/options/flow`, public as `/flow`. It holds good data and is hard to read:

1. **It is one long list.** 2026-12-24 had 201 alerts in 70 symbols. The only way to see
   what one name did is to filter to it, one name at a time.
2. **Nothing states the answer.** That day 83 of the 97 contract alerts before 11:30 were
   calls, and 26 of the 38 after it were puts. No part of the page shows it.
3. **The table is wider than the page.** Two bars, their figures and a Summary column
   that repeats "What traded" push it into sideways scrolling.
4. **Green and red say two things.** The Side column uses them for direction and the bars
   use them for bought and sold. The page help has to warn that they differ.

## What the owner decided

- The style of the new Net Premium & Flow: headline, flat grounds, a list on the right,
  Replay session.
- **By symbol.** A chart placing each alert as a dot by time and size was built and
  rejected: "The scatter plot does not work for viewing this data. display this by
  symbol." No dot chart comes back in any part of the page.

## Goals

- One row per symbol shows how many alerts it had, when, and on which side.
- The page opens with its conclusion in words, computed from the data.
- One click on a symbol shows all its alerts; one more shows an alert in full.
- Nothing the old list could do is lost, except where "Calls" says so.
- The app page and the website page stay one render.

## Non-goals

- **The services, the bus payloads, detection, thresholds, pushes.** Tier 1 only. Every
  figure comes from `cache:options:flow_alerts`, `:flow_sides` and `:flow_followup` as
  they are.
- **The frame.** Rail and header are shared by every page.
- **The Desk's flow panel and the Symbol page.** Both read `flow.alert_rows`, which does
  not change. See Open call 2 for the Desk's bar colours.
- **A chart library.** The grid is an HTML table.

## Anti-goals (it has failed if)

- The page says or implies who started a trade. An alert says something large traded.
  Bought and sold are estimates and say so.
- A headline is stated that the counts do not support.
- An alert the service marked `public: False` reaches the website, in a row, a count, the
  headline or the replay data.
- A reader's type filter hides alerts and nothing on screen says so.
- A website visitor can cause a write, or one visitor's click changes another's page.
- Rows move while a replay runs, or anything plays by itself.

## Layout

One raw `ui.html` fragment, as Net Premium is, in the two columns `flow_parts` defines:

- **Main** (`flow_parts.MAIN`): headline, controls, the grid or the list, yesterday.
- **Side** (`flow_parts.SIDE`, at 384px): the chosen symbol's alerts.

When the window is narrow the side column wraps under the main one. Picking a symbol then
scrolls its alerts into view.

The page's title and Updated stamp stay in `kit.header`. The stamp stays not stale-aware,
for the reason in `flow.py`'s docstring. The Symbol box goes: the grid is the picker.

## Headline

> **Calls led the alerts until 11:30, then puts**
> Before 11:30, 83 of 97 contract alerts were calls. Since then, 26 of 38 were puts.
> An alert says something large traded, not which way. Bought and sold are estimates.

The third line is always on screen.

**What is counted.** Contract alerts only: Unusual volume and Outsized bet. A premium
shift can come from a price move alone, and a hedging alert has no call or put. Filters
do not change the headline.

**The rule**, first that applies:

1. Fewer than 10 contract alerts: "N alerts so far today", and no claim about a side.
2. **A change of side.** Try each half hour from 09:00 to the close as a split. It counts
   when each part has at least 10 contract alerts, one side has more than half before and
   the other more than half after, and the call share differs by at least 40 points
   between the parts. The widest difference wins; a tie goes to the later split.
3. **A lead.** One side has at least 60%: "Calls lead the alerts", then "95 of 135
   contract alerts are on calls."
4. Otherwise: "Calls and puts are about even", with the same count.

An alert with no usable time is counted in 3 and 4 and left out of 2.

## Controls

| Control | Choices | Note |
|---|---|---|
| View | **By symbol**, By time | By symbol on every load |
| Side | **All**, Calls, Puts | Calls includes "Calls over"; hedging shows under All only |
| Alert type | Outsized bet, Unusual volume, Premium shift, Hedging | On or off, each with today's count |
| Order | **Most alerts**, Latest, A to Z | By symbol only |
| Replay session | | Right of the headline |

- **Hedging is one chip for three types**: flip, surge, reversal. They are few (8 of 201)
  and each row still names its type.
- **Chip counts** follow the side filter, never the type filter. A type with no alerts
  keeps its chip, with 0.
- **Remembered types stay as they are:** `flow_hidden_kinds` still stores the hidden
  service types, so a new type arrives shown. The Hedging chip writes all three. A saved
  setting that hides only one or two of them is read as none hidden: an alert is shown
  rather than quietly dropped. It is not rewritten until the reader clicks.
- **When a filter hides alerts** the line above the grid says so: "77 of 201 alerts shown".
- View, side and order are not saved.

## The grid

| Column | Content |
|---|---|
| Symbol | A button. The chosen row is shaded with a mark on its left edge |
| Half hours | One cell each |
| Alerts | The row's count |
| Biggest alert | A colour mark, the contract, the size with its unit |

**First row, "All".** Each half hour's count over a thin bar split by side.

**Columns.** "Pre-open", one per half hour from the open to the close, then one for
everything from the close on ("15:00 on"). The open and the close come from
`market_calendar.regular_open_on` and `session_close_on`.

- A half day has 9 columns, as in the mockup. **A full day has 15.** The mockup never
  showed that case. Every cell stays; from 12 columns up only whole hours are labelled,
  and the half-hour heading is kept for screen readers.
- The Pre-open column is not an error. Detection starts at 08:00 on purpose
  (`handlers._flow_window_open`), and Cboe's early session for selected stock options runs
  06:30 to 08:25.
- Alerts after the close are normal for 20 minutes: 15:20, or 12:20 on a half day. The
  mockup shows some up to 13:37 because its data is from the day before that fix
  (`c30d87a`) took effect.

**Cells.** The number of alerts, on a fill split in proportion: calls, hedging, puts, left
to right. Three strengths: one alert, two, three or more. An empty cell is a faint block
with no number and is not a button.

- Side is not told by colour alone: a cell with calls has a bright line along its **top**
  edge, one with puts along its **bottom** edge, a mixed one has both.
- Hover and the accessible name give it in words: "QQQ, 11:30 to 12:00: 6 puts".

**Rows.** The first 18, then "Show all 70 symbols". Order "Most alerts" breaks ties by the
latest alert. Order is recomputed when new alerts arrive, never during a replay.

**Biggest alert.** An Outsized bet outranks an Unusual volume, which outranks a Premium
shift, then hedging; inside a type, the larger amount. An outsized bet is measured in
directional exposure and unusual volume in premium, so their dollars do not compare.

**Alerts with no time** count in the row and fall in no column.

## The chosen symbol

Heading: the symbol, a **Dealer Positioning** link (only where `shell.can_navigate` says the
route exists), and "16 alerts: 7 on calls, 8 on puts, 1 on hedging".

Until the reader picks, it is the first row, and it **does not hop**: once shown, it stays
while it still has an alert under the filters, even if another symbol overtakes it.

Its alerts follow, newest first, each on two lines:

> **681 call** &nbsp; **$9.32B** exposure
> 12:02, outsized bet &nbsp; 27.4% of QQQ flow

| Type | First line | Size | How unusual |
|---|---|---|---|
| Outsized bet | contract | `delta_notional` exposure | share of the symbol's flow |
| Unusual volume | contract | `premium` premium | × open interest |
| Premium shift | Calls over puts / Puts over calls | larger side "vs" the smaller | % ahead, or × from three times |
| Hedging flip | Now damping / Now amplifying | spot | flip level |
| Hedging surge | Dealers buying / selling | ≈ amount in 15 min | × normal |
| Hedging reversal | Now buying / Now selling | ≈ net today | changed sign |

A contract that does not expire today adds its date: "143 call, Dec 28".

**Opened**, one at a time, an alert adds one sentence and, for a contract, its two bars:
"Whole session, estimate" and "Since the alert, estimate, of 2,645 contracts". Each prints
all three shares, unknown included. The symbol's biggest alert is open at first. The two
model types keep "≈" and say "estimate".

The sentences:

- Outsized bet: "236,197 contracts traded, 27.4% of all the directional exposure in QQQ."
- Unusual volume: "54,655 contracts traded against 2,248 already open."
- Premium shift: "Put premium overtook the other side. A move in the stock alone can cause
  this."
- Hedging flip: "Spot crossed the flip level. Dealer hedging now damps moves."
- Hedging surge: "Modelled dealer hedging ran several times its normal size. An estimate."
- Hedging reversal: "The day's modelled hedging total changed sign to buying. An estimate."

Volume, size and share are as they stood when the alert fired. The session bar is the day
so far.

**Clicking a cell** chooses that symbol and lists only that half hour, with a button to show
all again. Clicking the same cell twice does the same.

## By time

The plain list: Time, Symbol, Alert type, What traded, Size, How unusual, Bought / sold
(est.). It fits the main column without sideways scrolling at 1440px.

- Newest first; 20 rows, then "Show all 201".
- **Every heading sorts**, as today. Size and How unusual sort inside each type, in the
  order used for "Biggest alert", because the units differ.
- Clicking a row chooses its symbol and opens that alert at the side.
- **Summary** goes (it repeats What traded), and so does **Age**.

## Yesterday's alerts, one day on

Replaces the folded "Previous session" panel, always open, below the grid:

> Of 167 contracts flagged on Wed Dec 23, 136 expired that day and cannot be read. Of the
> other 31, 4 mostly closed old positions, 27 were mixed, and none mostly opened new ones.

Then a table of the contracts that can be read: Symbol, Contract, Volume, Open interest
(before → after), Change / volume, Reading. Largest fall first; six rows, then "Show all 31
contracts". Contracts still waiting for today's open interest are counted in the sentence
and listed last with no figures. With nothing published, the section is absent.

## Replay

`flow_replay` drives it: about 14 seconds, in the browser, on data already sent.

- **By symbol:** cells fill as their alerts fire; counts, "Biggest alert", chip counts and
  the chosen symbol's list keep step.
- **By time:** rows appear at the top.
- The headline becomes "10:42 CT, 134 alerts so far" and the line under it names the latest.
- Rows are in the day's final order from the start and do not move.
- Any control or pick stops it first. New data waits for it (`ReplayHold`).
- Reduced motion steps in 15-minute jumps. No button below 10 timed alerts.
- Nothing in the fragment is a live region.

## Colour

- Call and put follow the operator's Settings through `theme.FLOW_INKS`, already lightened
  to be readable. The mockup's blue and orange are not hard-coded.
- The three strengths mix that fill with `ground_board` at 45%, 70% and 100%.
- A number is black or white, whichever reads better on every fill it sits on. If neither
  reaches 4.5:1 on both halves of a split cell, the cell drops a strength.
- Hedging is `ink_3`.
- **Bought and sold are not green and red here.** Bought is `ink`, sold a mid grey, unknown
  the track. They are amounts, not directions.

## What a click does

Same channel as Net Premium: the script calls `emitEvent`, the page handles it with `ui.on`,
which listens per client.

| Event | Payload | Accepted only if |
|---|---|---|
| `fx_alerts_view` | `symbol` / `time` | known |
| `fx_alerts_side` | `all` / `call` / `put` | known |
| `fx_alerts_kind` | a chip key | known |
| `fx_alerts_order` | `count` / `latest` / `name` | known |
| `fx_alerts_sort` | a column key | known; again reverses |
| `fx_alerts_symbol` | a symbol | in today's shown alerts |
| `fx_alerts_cell` | `SYMBOL|column` | both known |
| `fx_alerts_open` | an alert id | in today's shown alerts |
| `fx_alerts_more` | `grid` / `list` / `before` | known |
| `fx_alerts_gamma` | a symbol | as above, and the route exists |
| `fx_replay` (exists) | `on` / `off` | known |

Every value is browser input and is checked against its list before it touches state,
`app_settings` or the Dealer Positioning hand-off. Buttons are real, with `aria-pressed` or
`aria-expanded`. `flow_replay` already gives focus back after a repaint.

## States

| State | Headline |
|---|---|
| Nothing published | `copy.WAITING_OPTIONS`, as today |
| Published, no alerts | "Nothing unusual has traded yet today" |
| Filters hide everything | The day's headline; "No alerts match these filters" in place of the grid |

A row that is not usable costs that row, never the page.

## Size

Budget, held by a test: fragment and payload together under 200 KB with 400 alerts in 90
symbols on a 15-column day, everything expanded. One build is shared by every page showing
the same picks (`flow_parts.LastFew`), keyed also on whether non-public alerts are hidden.

## Defects found on the way

1. **The page tour teaches the wrong thing.** It says "Green alerts lean bullish, meaning a
   rise, and red lean bearish", which the page help denies. Fixed here.
2. **The reference guide says clicking a row opens Dealer Positioning.** Since 2026-09-19 it
   is the symbol. Fixed here.
3. **The alert's own text calls a premium shift a "bearish flip"**, although the help says a
   price move alone can cause one. That text leaves this page with the Summary column but
   still goes to the phone. Not changed here: it is the service's.

## Approaches considered

1. **Group rows in the existing `ui.table`.** Least code. Rejected: a Quasar table cannot
   replay in the browser and gives no half-hour picture.
2. **Grid from NiceGUI elements.** 70 rows by 15 cells is over a thousand server-side
   elements per visitor. Rejected.
3. **One fragment on the parts Net Premium & Flow left behind (chosen).** `flow_parts`,
   `flow_replay` and `ReplayHold` already carry the look, the replay, focus and the hold.

## Risks

- **A full day has not been seen.** The mockup's data is a half day. Fifteen columns at
  1440px leaves cells of about 30px. Task 7 checks it; if they are too tight, the "Biggest
  alert" size drops its unit word.
- **Rows can move as alerts arrive** in "Most alerts" and "Latest". "A to Z" is the still
  view.
- **The headline is bolder than the page has been.** The 40-point and 60% limits are
  judgement, set on one day's data. Task 1 prints it for past sessions so the owner can see
  how often it speaks.

## Calls

**Settled** by the mockup: the grid by symbol; By time as the second view; the three hedging
types under one chip; no Summary or Age column; bought and sold in white and grey;
yesterday always open and without its bought / sold bars or Alert type.

**Differs from the mockup**, for the reasons above: colours follow Settings; edge lines on
cells; sorting kept in By time; 15 columns on a full day; the side list's first symbol does
not hop.

**Open.** The build uses the default until the owner says otherwise:

1. **Headline limits**: 40 points for a change of side, 60% for a lead.
2. **The Desk keeps green and red** for its bought / sold bar, so the same estimate wears two
   colours on two pages. Changing the Desk is one line; it is left alone because nobody
   asked for it.
3. **Hedging alerts do not count toward calls or puts** in the grid, although "dealers
   buying" is a direction. They are grey.
