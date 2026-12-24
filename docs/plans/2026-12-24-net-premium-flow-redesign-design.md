# Net Premium & Flow redesign: design

Date: 2026-12-24. Status: both screens approved by the owner 2026-12-24. Three
calls marked "Open" at the end still need an answer; each has a default the build
uses until then.

Mockup: https://claude.ai/artifact/LoBgogabJ1eR4TNraHRsty (private to the owner).
Everything a builder needs from it is written out here, so the link is a
convenience, not a dependency. Where the two differ, this document wins.

Traced against `origin/main` at `ebb3d0d`, checked again at `c30d87a`.

## Why

The page holds good data and is hard to read:

1. **The same list is drawn four times.** The tick-boxes, the header chips, the
   labels at the line ends and the leaderboard rail all repeat symbol and value.
2. **Nothing states the answer.** A reader has to work out who is call-led.
3. **Dollars is the default, and it hides most lines.** On 2026-12-24 the net ran
   from about $0.01M (XLY) to $1,015M (SPX). One shared dollar scale flattens
   everything but the largest names.
4. **Call and put text can be unreadable.** The panels print figures in the raw
   call and put colours. With the pure blue and red showing on the live site,
   the blue figures on the navy panel are close to invisible.
5. **Flow draws two scales in one plot.** Spot and premium share a box but not an
   axis, so where the lines cross means nothing, yet it looks like a signal.
6. **Things on the page are wrong or do not belong.** Listed under "Defects
   found on the way".

## What the owner decided

- The look of both mockups, and above all the board on the right.
- Keep the line chart, made livelier by a **spotlight** and a **replay**. Heatmap,
  small-panel, bubble and treemap versions, and two 3D ones, were built and not
  chosen.
- The Flow screen in the same style: a headline, the area between calls and puts
  filled, a bracket on the net, and the same replay.

## Goals

- One board carries symbol, lean, skew and net for every published symbol, and is
  also how a symbol is plotted.
- The panel opens with its conclusion in words, computed from the data.
- Every figure clears 4.5:1 against its ground, whatever call and put colours the
  operator has chosen.
- Flow shows price and premium in two plots on one time axis.
- A reader can watch the session unfold in about 14 seconds, on either tab, with
  the figures and the headline keeping step.
- The app page and the website page stay one render.

## Non-goals

- **The frame.** The mockup drew a labelled side menu and a plainer header. The
  rail and header are `frame.py`, shared by every page on both origins, and the
  rail already opens to labels on hover. Changing them is its own design.
- **Dealer Positioning and the Open Interest view.** Open Interest takes the
  flatter panel ground (it reads `_PANEL_BG`) and changes in no other way.
- **The services, the bus payloads, the stored data.** Tier 1 only. Every figure
  below comes from `cache:options:net_premium` or the gamma snapshot as they are.
- **A chart library.** These panels are hand-written SVG and stay so. Nothing here
  uses Highcharts or Plotly.

## Anti-goals (it has failed if)

- The page says or implies that net premium is money that was traded, or net
  buying. It is the day's volume valued at the current option price: it falls
  when prices fall and follows the stock's own price. `net_premium.py` requires
  the UI to say so. The word "traded" is not used.
- A symbol's colour changes when another is plotted or removed.
- A website visitor can cause a write, or a click on one visitor's page changes
  another's.
- `gamma.render` grows. Its ceiling in `test_render_size.py` goes down.
- Replay sends anything to the server beyond "started" and "stopped", or a visitor's
  replay costs a data call.
- Something moves that nobody asked to move. Nothing plays by itself.

## Order against the Plotly migration

Release 1 of `2026-12-24-plotly-charts-design.md` is being built now, on
`claude/gui-charting-evaluation-a96a92`. It leaves these SVG panels unchanged, so
the two designs agree, but it is rewriting `gamma.py` and `gamma.render`.

So this work comes in two parts:

- **Part 1, can start now.** The colours, the model, both fragments and the client
  scripts. New modules, plus `theme.py`, `theme.toml` and one function in
  `flow_panels.py`, none of which release 1 edits.
- **Part 2, only after release 1 is on `main`.** Everything that touches `gamma.py`,
  and the documents both pieces of work edit. It starts by rebasing.

Release 1's own check that Net Premium & Flow is unchanged runs against the old
panels, as its plan says.

## Net Premium

### Layout

One raw `ui.html` fragment, as today (the documented exemption from the
Tailwind rule), in two columns:

- **Main column**, `flex: 999 1 560px`: headline, scale row, chart, split table,
  notes.
- **Board**, `flex: 1 0 336px`, max width 100%, hairline on its left.

`flex-wrap` puts the board under the chart when the window is narrow. Below that,
at the phone preset, the chart keeps a minimum width of 620px inside a box that
scrolls sideways. Its text is part of the SVG, so shrinking it to a phone's width
would make it unreadable (it does today).

### Headline

> **Calls lead in 21 of 26 symbols**
> Put-led: QQQ, XLP, NDX, XLY and AAPL.

- Counts every symbol with a usable latest reading, whatever is plotted.
- **Baskets are not counted.** Call: BIG10 is the sum of the ten mega-caps, so
  counting it counts them twice.
- Put-led names are ordered most put-led first. More than six: the first five,
  then "and N more". None: "No symbol is put-led." When puts lead in more than
  half, the sentence turns round: "Puts lead in 15 of 26 symbols", "Call-led: ...".
- A symbol at exactly zero, or with nothing traded, counts on neither side and
  leaves the total.

Under it, always visible, one muted line:

> Today's option volume at current prices, calls minus puts. It moves with the
> stock's price, and it is not net buying.

### Scale row

A two-part control, **Skew %** and **Dollars**, then a one-line explanation:

- Skew: "Net as a share of each symbol's own premium, so any two compare."
- Dollars: "Call dollars minus put dollars, on one shared scale."

At the right end, **Clear** and **Reset**. Reset returns to the page's starting
selection (the website's pins, or `app_settings.DEFAULTS` in the app).

**Skew % becomes the default** on both origins (`app_settings.DEFAULTS` and
`live_screens._NETPREM`). The owner's saved scale still wins in the app.

### Chart

- Plotted lines: 1.5px, solid, in the symbol's own `NET_PREM_COLORS` colour. No
  glow. The per-symbol colour map is unchanged. The spotlit line is 3px.
- **Unplotted symbols stay as faint lines** in one dark grey, behind everything.
  They follow the board's group filter. This is what makes "Select all"
  unnecessary for seeing the field.
- A faint line that runs outside the plot box is clipped, never allowed to set
  the scale. The scale comes from the plotted symbols alone, and always includes
  zero.
- Axis steps are round numbers: 25 points in skew, a 1 / 2 / 2.5 / 5 step in
  dollars. Labels are signed, with the unit (`+75%`, `$500M`, `−$200K`).
- The zero line is the strongest rule in the plot and reads `0`.
- Line ends: a dot, the symbol, its latest value, nudged apart by the existing
  `declutter`.
- **The market close** is marked: the area after it is a shade lighter and
  labelled "Closed 12:00" (or 15:00). Only drawn when the data runs past it.
- Hover: a vertical line, and a small box with the time and every plotted
  symbol's value, highest first. The board keeps showing the latest reading.

### Spotlight

One plotted line at a time is lit: heavier, with the area between it and zero
filled, the call colour above and the put colour below, strongest at the line and
fading to nothing at zero.

- **Which one.** The board row under the pointer or with keyboard focus. Otherwise
  the plotted symbol whose skew moved most over the last 120 minutes of the
  session, measured in skew in both scales, so switching to Dollars does not move
  the light to SPX by size alone.
- **It does not hop.** The choice is remade each minute, and the current symbol
  keeps the light unless another has moved at least 5 points more.
- Pointing at an unplotted symbol lights its faint line in the same way, without
  plotting it.

**Side changes.** A ring on the zero line marks where a plotted symbol first crossed
to the side it is on now. The spotlit symbol's ring carries a label, "QQQ first
put-led 11:40". A crossing counts when the symbol stays on the new side for three
readings in a row. The first 15 minutes are ignored: skew swings from end to end
on the first few contracts. A symbol that never changed sides has no ring.

### Calls against puts

A table under the chart, one row per plotted symbol, largest premium first:
symbol, calls, a bar split between the two, puts, net. Its heading link, "Open SPX
flow", opens the Flow tab on the largest plotted symbol that the page's Symbol box
offers. With none, there is no link.

### Board

Heading "Board" and a count, "4 plotted". Then a filter: **All**, and one entry per
`NET_PREM_GROUPS` label. Then one table per group shown:

| Column | Content |
|---|---|
| Symbol | A button: a dot (filled in the symbol's colour when plotted, a ring when not) and the name, bold when plotted |
| Puts / Calls | A bar growing left or right from a centre mark, on a fixed −100% to +100% scale |
| Skew | Latest skew, one decimal, signed |
| Net | Latest net in dollars, signed, with its unit |

- Rows are ordered by skew, highest first, inside each group.
- A symbol with nothing collected keeps its row, dimmed, with "No data" and no
  button action.
- Clicking a row plots it or removes it. Hovering one lifts its faint line.
- At most **11** symbols are plotted, the size of the largest group. At the limit
  the count reads "11 plotted, the maximum" and unplotted rows stop responding.
  Call: the mockup stops at six; a saved selection in the repo's own settings file
  holds all eleven sectors, so six would take away something in use.
- When a group is chosen, a **Plot this group** button sets the selection to
  exactly that group. It replaces "Select all" and "Only this group", whose
  two-step dance it does in one.
- The bar scale is fixed at 100%. Today it is relative to the largest selected
  value, so the same bar means different things after each click.

## Flow

### Headline and figures

> **SPX: calls lead by $1.02B**
> Puts have not led at any point today. The gap was widest at 11:30.

- "puts lead by" when the net is negative; "calls and puts are level" at zero.
- The second line's first half: "Puts have not led at any point today", or the same
  for calls, or "The lead has changed hands twice, last at 11:40". A change counts
  by the rule used for side changes above.
- Then the caveat line, as on Net Premium.
- Figures in a row: **price** (labelled with the time it belongs to), **Calls**,
  **Puts**, **Net**, **Skew**, **Contracts, calls / puts**. They follow the cursor
  and return to the latest reading when the pointer leaves.
- At the right: **Replay session** and the Symbol box. The page's existing Symbol
  box is the control; it is not drawn a second time inside the fragment.
- The headline describes the latest reading, or the replay's. It does not follow the
  cursor.

### Chart: two plots, one clock

- Top, about a third of the height: **Price**, on its own axis, with the session's
  high and low marked and named.
- Below: **Premium at current prices**: calls and puts from a zero baseline, 2.5px
  lines. The area between them is filled in the colour of whichever leads, split at
  each crossing (`ribbon_segments` does this already).
- At the reading shown, a bracket joins the two lines, with the net beside it. It
  sits left of the bracket, or right of it in the first sixth of the plot.
- One cursor through both plots. One time axis. The close is marked as above.

No line in either plot is read against the other's axis, so a crossing in the
lower plot is always a real one: call dollars overtaking put dollars.

**Level lines.** Two dashed lines on the price plot mark the strikes holding the most
call and the most put premium in the ladder at the reading shown: "7425, most
calls", "7450, most puts". They tie the ladder to the price. The price axis is the
session's range, stretched to include the latest reading's two strikes when that at
most doubles it. The axis then stays put: at an earlier minute, a strike outside it
is simply not drawn. The same strike on both sides gets one line, "most calls and
puts".

### Strike ladder

Moves from under the chart to the right column, headed **Premium by strike**, highest
strike first, so it reads like a price axis. Put bars grow left, call bars right,
from the strike. Above it: **Most calls at**, **Most puts at**, **Session range**.
Those two rows are drawn at full strength, the rest at 60%. The row nearest spot is
shaded. The ladder and the two level lines follow the cursor and the replay; a
minute with no ladder says so and draws no level lines.

"Call wall" and "Put wall" leave this page: here they meant the largest premium, while
on Dealer Positioning they are gamma levels. One word does not name two things.

## Replay

A **Replay session** button on both tabs draws the day from its first reading to its
latest in about 14 seconds, then rests on the latest.

- **Net Premium:** the lines grow, the end labels ride them, rings appear as each
  change of side is reached, and the board's bars, skew and net figures and the
  headline keep step. The board's row order does not change while it plays.
- **Flow:** the lines, the filled area, the bracket, the figures, the headline, the
  ladder and the level lines keep step.
- The time is shown large beside the moving edge. The button reads **Stop** while it
  plays; stopping goes to the latest reading.
- Any pick, filter, scale or tab change stops it first.
- With "reduce motion" set, it steps through in 15-minute jumps, not smoothly.
- With fewer than ten readings there is no button.
- Assistive technology is not read a new headline many times a second: nothing
  inside the fragment is a live region.

**It runs in the browser.** The payload already holds what was drawn; the script
uncovers it. What each sentence says at each moment is worked out in Python and sent
as a short list of changes, so the wording rules exist once.

**A minute's repaint must not cut it off.** The fragment is replaced whole when new
data arrives. The script tells the page when a replay starts and stops, and the page
holds repaints in between, for at most 20 seconds, so a closed laptop cannot freeze
the page. The held data is painted as soon as the replay ends.

## Colour

Call and put keep following the operator's choice (`flow_colors`, which follows
`[gamma]`). What changes is that a chosen colour is **never printed raw**:

- `theme.readable(hex, ground, ratio)` returns the colour itself if it clears the
  ratio, else the same hue made lighter until it does.
- Fills and lines ask for 3:1, text asks for 4.5:1.

So purple and maroon stay purple and maroon, a pure blue becomes a lighter blue,
and no operator choice can make a figure vanish. The filled areas use the same fill
colours at reduced strength. The mockup's blue `#4C9AFF` and
orange `#F0693F` are **not** adopted. Hard-coding them would break the rule
that these tabs and the heatmap wear one pair. The owner can choose them in
Settings, Appearance, and both pages will follow.

Direction is never colour alone: every figure carries a sign, and every bar has a
side.

Grounds and inks, new `[flow]` keys with these shipped values:

| Key | Value | Use |
|---|---|---|
| `ground` | `#0A0D14` | main column, flat |
| `ground_board` | `#0D111A` | board and ladder |
| `rule` | `#1B2130` | hairlines, gridlines |
| `rule_zero` | `#5B667F` | the zero line, the centre mark |
| `ink` | `#E8ECF4` | figures, headings |
| `ink_2` | `#A9B2C6` | sentences, labels |
| `ink_3` | `#8C97AD` | axis text |
| `ghost` | `#222A3B` | unplotted lines |

`panel_from` goes. `panel_mid` and `panel_to` stay: Open Interest prints with them. So do
`live`, `spot` and `grid`.

Type: IBM Plex Sans throughout, tabular figures, sentence case. The spaced
capitals, the mono face and Rajdhani leave these two panels. Headline 20px,
figures 20px, body 13px, nothing under 12px.

## What a click does

Every control inside the fragment uses the existing channel: the script binds the
element and calls `emitEvent`; the page handles it with `ui.on`. NiceGUI's
`ui.on` listens per client, so one visitor's click reaches only their page.

| Event | Payload | Accepted only if |
|---|---|---|
| `fx_net_prem_mode` (exists) | `dollars` / `skew` | in `FIELD_MODE_KEYS` |
| `fx_net_prem_pick` | a symbol | in `net_prem_symbols()` |
| `fx_net_prem_group` | `all` or a group key | known |
| `fx_net_prem_do` | `clear` / `reset` / `group` | known |
| `fx_net_prem_flow` | a symbol | in the Symbol box's current options |
| `fx_replay` | `on` / `off` | known; held 20 seconds at most |

The payload is browser input. Each is checked against its list before it touches
state or `app_settings`. In the app the choice is saved, as today. On the website
`app_settings` is frozen, so it lives in the page and is gone on reload, as today.
"Open flow" on the website goes through the same pick as the Symbol box, so the
visitor limits apply unchanged.

**Keyboard and screen readers.** Rows, filters and the scale are real `<button>`s
with `aria-pressed`. A repaint replaces the whole fragment, once a minute and on
every click, which would drop keyboard focus each time; the script remembers the
focused control's id and gives focus back.

## Size of a repaint

The Net Premium fragment holds up to 27 faint lines, about 400 points each at one a
minute. They are thinned to at most 90 points before drawing.

Replay needs every symbol's figures through the day for the board. Those are sent at
two-minute steps and four significant digits, which is about 70 KB. Budget: fragment
and payload together under 250 KB for a full session on either tab, held by a test.

## Defects found on the way

Fixed here, because the new panel would otherwise repeat them:

1. **"Net premium has never been published" on every load.** The first paint runs
   before the off-loop read returns, and an unread payload is treated as an
   absent one. The page needs a third state: loading. It says "Loading today's
   premium" until the first read finishes, and "never published" only after.
2. **"LIVE" after the close.** `session_pill` judges by the age of the last sample.
   Collection runs past the close (all afternoon on a half day, by design), so
   the pill pulses over a flat line. It must also compare the clock with
   `market_calendar.session_close_on`. After the close: "Closed 12:00".
3. **"Session Regular" beside "Post-market".** The strip prints the collector's
   window, the header prints the market's phase, and on a half day they differ.
   Net Premium & Flow drops the session word from its strip. Dealer Positioning
   keeps it.
4. **Two controls on Flow that do nothing.** "Level movement" and "Spot" style act
   on the heatmaps. On Flow they change nothing. They are hidden there.
5. **A guide to charts that are not here.** "How to read the 0-DTE close
   projection" explains overlays on the Dealer Positioning heatmap. It is not
   built on this page.
6. **Small values print as "0".** `fmt_axis_money` shows $0.03M as `0`, so three
   sector lines are labelled with nothing. Values under $1M print in thousands.

## Approaches considered

1. **Restyle the two builders in place.** Least code. Rejected: the tick-boxes
   would still sit outside the fragment, so the duplication, the main complaint,
   would remain.
2. **Board as NiceGUI components, chart as SVG.** Native controls and Tailwind
   classes. Rejected: hovering a row must lift a line, and a client script
   reaching from the fragment into Quasar's DOM is what `flow_panels.py` was
   written to avoid. It would also add 28 rows of elements per page.
3. **One fragment, pure builders in a new sibling module (chosen).** Same idiom as
   today. The logic sits in functions testable without NiceGUI, and `render`
   loses the checkbox block.

## Testing and verification

- Unit tests on the pure builders: counts and wording, order, limits, scales,
  thinning, colours, empty and malformed payloads.
- The emitted tags and attributes against the shipped DOMPurify allow-list, as
  `test_flow_panels.py` does.
- The structure suites keep passing: render size (lowered), inline style, kit
  guard, tours, page help, theme, config schema.
- In a browser on `tools/ui_harness.py`, in the app's frame and the website's, at
  desktop width and the phone preset, console read for errors: a full-session
  seed, an empty one, a half day, one with malformed rows.

## Risks

- **Click delay.** A pick is a round trip and a repaint. The scale toggle works
  this way today and feels immediate on the LAN; on a phone over mobile data it is
  unmeasured. If it drags, the dot is filled in by the script before the reply.
- **Replay on a phone.** It moves up to 26 rows and several lines a frame. Unmeasured.
  If it stutters, the board steps every ten minutes of session time, not every two.
- **The spotlight steers the eye.** It names the largest mover, not the most
  important one. The rule is stated in the page's help.
- **Colour closeness.** `NET_PREM_COLORS` holds near twins (SPX and AAPL, BIG10 and
  AMZN). The end labels and the hover box name every line, so colour is never the
  only key. Recolouring the map is not in this design.
- **A wider meaning for "calls lead".** With the caveat always on screen the
  headline is accurate, but it is bolder than anything the page says today.

## Calls

**Settled** by the approved mockups:

- The frame (side menu, header) is left out and would be its own design. The ones in
  the mockup are illustration.
- BIG10 is left out of the headline count: 21 of 26, not 22 of 27.
- Skew % is the default scale on both origins.
- The ladder's "walls" become "Most calls at" and "Most puts at".
- The dashed level lines on the price plot are in.

**Open.** The build uses the default until the owner says otherwise:

1. **Up to 11 symbols plotted**, the size of the largest group. The mockup stops at six.
2. **Call and put colours follow Settings**, lightened where needed. The mockup's blue
   and orange are not hard-coded, so with today's Settings the panels will be a
   lighter blue and a lighter red.
3. **The spotlight's rule**: largest move in skew over the last 120 minutes. The mockup
   measured from 11:00.
