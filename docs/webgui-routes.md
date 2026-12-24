# webgui routes — full reference

The per-page detail that used to live inside the route table in [CLAUDE.md](../CLAUDE.md).
Moved out 2026-08-16: the table there is the index, this file is the detail. Text below is
verbatim from that table. **Durable invariants belong here; dated shipping narrative belongs
in [CHANGELOG.md](CHANGELOG.md).**

## `/desk`

**Desk — the app's HOME page (NEW 2026-08-18).** `/` redirects here (it pointed at
`/market` from 2026-08-16, and at the Market Scanner before that). Pinned at the
top of the rail in a **caption-less leading `NAV_SECTIONS` block** — the mirror of
the bottom-pinned `SYSTEM_RAIL` — so its breadcrumb is the bare leaf `Desk`. It
was alone there until 2026-09-17, when `/symbol` joined it: the two entry points.

⚠ **Each gridded panel scrolls sideways INSIDE itself below ~1809px (private) /
~1741px (public), rather than the document scrolling** (2026-09-09; the figures
are the Opportunity board's floors summed, and were 1877 / 1809 while the wider
Positions panel was on the page). The panel BODY is
the scroll container, never the card, so the heading stays put; each grid carries
a `min-width` DERIVED from its own `minmax()` track floors
(`pages/panel_scroll.py`), because a grid that keeps shrinking has nothing to
scroll. ⚠ **The pinned column is the one that NAMES the row, which is not always
the first**: dealer leads with SYMBOL and pins one cell, but Board leads with
SCORE and Flow with TIME, so those two pin **two** — pinning `:first-child`
there would freeze a score or a clock time while the symbol scrolled away.
Headlines has no grid (one flex line per story) and never scrolls sideways. `_PIN_DEPTHS` is keyed by the grid string, the one thing every painter and
`_grid_head` already holds. The CSS is `shell.PANEL_SCROLL_CSS`, injected by BOTH
entrypoints so the published screen cannot diverge from the private one.

A single-screen aggregate of the highest glance-value element of each page, laid out
as the four questions a session opens with, in order: **top strip** (clock ·
Day/Week/Month **Sentiment** and **Trend** rings · **Bias** + **Signal** ·
Market Regime word · honest freshness indicator — a **$VIX quote until
2026-08-24**, when it gave way to the two band tiles and took `cache:options:header`
off the page's poll batch with it, that view having had no other reader here) → **Dealer Positioning** (`$SPX`/`SPY`/`QQQ`/`$NDX`, or six rows with `[futures] gamma = "show"`: `config/news.toml [desk] dealer_symbols`, default `$SPX, SPY, /ES, $NDX, QQQ, /NQ`, read through `shared/news_config.desk_dealer_symbols()`; a row the matrix does not carry takes no space, a future's row notes its session date when that is not the current one (`futures_session`), the public Desk draws them too;
spot + day %, gamma flip + signed distance, a positioned-div **structure bar**, call
and put walls, net GEX, and a pins-or-runs chip) → **Opportunity Board** (top
`BOARD_ROWS_N` by hotness, with ATM IV **and its direction**, and a setup tag) →
**Flow alerts** (newest `FLOW_ROWS_N`) → **Headlines** (newest `NEWS_ROWS_N`, which
is `config/news.toml [desk] headlines`; each headline opens the original article and
"All headlines" opens `/news`). Those four are a **2×2 grid at every width**
(`grid-cols-2`). ⚠ **The Desk shows no position.** Its Positions panel (the paper
account and captured signals merged) was removed 2026-10-11 and Headlines, until then
a full-width strip under the grid, took its cell; the page reads neither
`options:paper_account` nor `options:captured`. The page HEADER carries two buttons,
**Market read** and **Market report**, each opening a dialog (see their subsection
below). Read-only + **click-through**: every dealer, board and flow row opens its
owning page already set to that symbol, reusing the one-shot `handoff.send_to_gamma`
stash.
**Hover Bias, Signal or the Market Regime word** and a sentence explains it —
`regime_mix.REGIME_PICTURE` for the regime word (the same table `/sentiment`'s
regime tile hangs its hover from), `sentiment.BAND_WORD_PICTURE` for Bias/Signal.

Tier-1 reader of **eleven** views on **ONE batched 2 s `read_versions`** (cheap `:ver`
probes in a single pipelined round-trip; payloads deserialize only for views that
moved) — this page is open all day, so that matters. **No Highcharts at all**,
deliberately: nothing here is a time series, and the chart element collapses when it
mounts hidden, has no ResizeObserver, and loses in-place updates under the stock
module.

**Four invariants worth knowing before editing it:**
- **Every number is produced by the pure function its owning page uses**
  (`sentiment_arcs`/`trend_arcs`, `rings.ring_svg`, `flow.alert_rows`,
  `console_regime.regime_name`, `news_view.rows`). The Desk composes; it never
  restates arithmetic. A drift guard test pins the regime word against
  `console_regime`'s. This exists because `/sentiment/sectors` and
  `/sentiment/rotation` already print opposite verdicts for exactly that reason.
- **One regime word, one source.** The pins/runs chip derives from `gex_regime`
  (spot vs flip) alone; net GEX is a magnitude beside it and may legitimately
  disagree, but never asserts a second regime word.
- **Walls are WITHHELD, not zeroed, when untrustworthy** — `stale`, or `net_gex`
  present-and-zero. Verified live 2026-08-18: index OI zeroes overnight, so `$SPX`
  published `put_wall=3000` against spot 7785 and `$NDX` `put_wall=14000` against
  spot 30046 while both carried `net_gex == 0.0` exactly. Both were suppressed;
  SPY/QQQ kept their real walls.
- **The structure bar is positioned divs with runtime `left-[{pct}%]`, not SVG** —
  a scaled `viewBox` would need `vector-effect: non-scaling-stroke`, which DOMPurify
  strips, smearing strokes while the server-side string stays perfectly correct.

**The overnight line (2026-12-14; `pages/overnight_strip.py`, also on `/sentiment`).**
One row under the gauges from 20:00 to the open, reading `cache:market:overnight`. It
is a module of its own with its own 5 s version probe, so `render` carries one call.
Mounted by day too, hidden, so a page left open shows it in the evening; it repaints
when the view moves, at `until` (the open), and when a reading goes stale. The service
decides every word. Path takes no gain or loss colour on purpose: it has not said which
way the day goes. The hovers print `MEASURED`, from `tools/overnight_study.py`. On the
website `mount()` builds nothing (`shell.is_public`).

**The Bull / Bear sector strip — two horizons on one chip (re-keyed 2026-09-05).**
A row of chips under the top strip, one per scored sector, reading the same
`cache:sentiment:bullbear` view `/sentiment/bullbear` does and clicking through to
it. Since 2026-09-05 a chip carries **both** horizons at once: the **fill colour
and the strip's left-to-right order are TODAY**, and the nightly cascade's
quarter-horizon quadrant survives as a **3px left border stripe**. That
combination is the point — a sector that has led all quarter and is falling today
is the most useful thing the chip can say — so nothing here may collapse the two
into one reading.
- **The horizon is decided ONCE per paint, by the calendar, never by the numbers**
  (`strip_is_live`). `_extract_change_pct` (schwab-proxy) falls through to a
  literal `0.0` when every percent field is missing or zero, and `0.0` is not
  `> 0`, so a "is any day move non-zero?" test would paint **all eleven sectors
  `falling_lagging` every pre-open and every weekend** — a maximally bearish
  reading of nothing. It asks `shared.market_calendar.regular_session_has_opened`
  (open through end of day, **not** `is_regular_hours`, which goes False at the
  cash close — the day's move does not stop being today's at 15:00 CT), AND that
  `benchmark_day_pct` reads through the strict `pages.fmt.num`, which is the only
  thing that catches a dead proxy mid-session. A NaN counts as absent; a
  **measured** `0.0` — a genuinely flat tape — stays live.
- **The off-session state is the structural horizon, not a blank.** Pre-open is
  when this strip is read to plan the session: every chip is still drawn, on the
  quarter, and the caption says so. ⚠ It is therefore never safe to read a
  pre-open colour as a claim about today, which is exactly what the caption and
  the headline's horizon word exist to prevent.
- **One classifier, two horizons.** `bullbear.row_day_axes(row)` returns
  `(day_pct, day_excess)` from the row's **top level** — `raw` is the cascade's
  own block, which `merge_live` copies beside rather than into — and feeds the
  unchanged `quadrant()`. There is deliberately **no fallback to `raw`**: a row
  with no live fields has no intraday reading, and painting the quarter's reading
  in today's colours is the outcome the feature exists to prevent. Because there
  is one rule, a strip/map disagreement is always a difference of *horizon*.
  ⚠ **Accepted residual, per row rather than per strip:** once the strip is live,
  a symbol the proxy *returns* with unusable percent fields still reads a literal
  `0.0`, and `0.0` is not `> 0` — so that one chip paints falling. The calendar
  switch bounds the damage to individual rows mid-session; what it makes
  impossible is the whole strip reading bearish off no data. A zero here is
  therefore no proof of a flat tape, the same trap `bullbear.signed_pct` states
  for the day-move cell.
- **Order is `bullbear.by_day_move`, with bucket hysteresis.** The move is
  quantised into `DAY_SORT_MARGIN_PCT`-wide buckets and the row's seat in the
  previous paint breaks ties, so order holds *inside* a bucket and a chip changes
  seats only on crossing a boundary — a pure function of `(rows, previous)`, no
  state machine and no clock. The seat list lives in page state and is fed back
  each paint; without it the margin buys nothing. ⚠ Two accepted residuals, both
  pinned by test: a pair straddling a bucket boundary **still swaps** on every
  repaint (bounded to adjacent seats, since such a pair is within one margin),
  and `margin` must stay a parameter — the constant binds as a default at `def`
  time, so patching the module attribute never reaches the call. `math.floor`,
  never `int`: truncation would double the width of the bucket spanning flat.
- **⚠ The order deliberately diverges from `/sentiment/bullbear`'s `by_strength`,
  and two labels are what make that legal.** `bullbear_caption` states what the
  strip sorted by (and names the stripe, since a colour on an edge is not
  self-explanatory) and `bullbear_headline` appends the horizon word — "… today"
  against "… on the quarter" — to the map's own count sentence. Remove either and
  two screens rank one payload differently with neither admitting it, which is
  the `/sentiment/sectors`-vs-`/sentiment/rotation` failure one screen earlier.
  An empty headline takes no horizon word.
- **`border-l-[3px]` lives on the chip FRAME at both horizons**, so the strip does
  not reflow 3px sideways when the bell flips it; off-session the left border just
  takes the quadrant's colour. The stripe class is only added when live, together
  with its tooltip — `"On the quarter: …"`, in `bullbear.quadrant_label`'s words,
  hung on the whole chip because 3px is too small a hover target to be the sole
  carrier of a reading. ⚠ The stripe wins the left edge on **Tailwind v4's
  canonical property order** (`border-left-color` follows `border-color`), not on
  DOM class order; `pages/options/leg_editor.py`'s accents depend on the same
  thing.
- **One clock per paint.**
  `_paint_bullbear` takes a single `now` for the chips and the headline. Two
  clocks would let the headline say "on the quarter" over chips already drawn
  on today's axes, at the opening bell — the one-word ambiguity
  `/sentiment/bullbear` exists to remove. (Until 2026-10-06 the MARKET SUMMARY
  frame was a second region deciding the horizon, through `summary_facts`; it
  is gone.) `test_one_paint_decides_the_horizon_once`
  pins the call sites, by identity rather than equality — two `now()` calls
  microseconds apart compare unequal only sometimes, and a guard that fails
  only sometimes is not a guard.
- **Tier 2 supplies the second axis for free.** `bullbear_symbols` yields the
  benchmark, so SPY rides the ONE batched `/quotes` call the tree already makes;
  `merge_live` attaches `day_excess = day_pct - benchmark`, and the payload gains
  `benchmark_day_pct`. `day_excess` is `None`, never `0.0`, whenever either side
  is missing — `None` means the proxy omitted the symbol, never "unchanged". Both
  reads go through the single `_quoted_day_pct`, which rejects `bool` and numeric
  strings on top of `_as_finite`'s non-finites.

Design: [`2026-09-05-desk-bullbear-intraday-design.md`](plans/2026-09-05-desk-bullbear-intraday-design.md).

**Spoken arrival alerts + the neon glow (2026-08-21).** A new **flow alert**, or a
symbol **joining the Opportunity Board**, is announced out loud — ticker spelled
squawk-style, then the CONTRACT where the alert names one ("N D X. Unusual activity,
0-D T E 7 15 Put.") — and its row glows **cyan for 10 seconds**. There is one glow
kind (an arrival); the spoken "new position" sentence and the amber flag-change glow
went with the Positions panel. All **four**
flow kinds speak, `big_delta` included — that deliberately
diverges from `alerts.py`'s quiet-live exclusion, because the exclusion exists to
stop an *information-free chime* at that frequency and an announcement naming the
ticker and the contract is not one.
- **Per-section switches + the board voice (2026-09-18).** `voice_board` and
  `voice_flow` sit under `voice_enabled` (Settings shows them
  greyed while it is off). `desk.detect_utterances` runs every section's fold
  regardless and drops only the SENTENCE for a silenced one — skipping the fold
  would leave its seen-set stale, and re-enabling it would announce the backlog. A
  symbol joining the top `BOARD_ROWS_N` speaks (`fold_board_arrivals`,
  `voice.board_phrase`); one that left within `BOARD_REENTRY_QUIET_SEC` (30 min)
  glows silently, which also covers the whole board reappearing after an empty
  matrix. Board glow keys are namespaced `board:<SYMBOL>` since the glow map is
  shared. The flow-clip prewarm is gated on `voice_flow` too.
- **Two phrase forms, chosen by what the row CARRIES, not by the alert kind.**
  `uoa`/`big_delta` carry a strike + expiry and take the contract form (the word
  "alert" dropped, the side moved after the strike); `crossover`/`gamma_flip` carry
  none and keep the original short form verbatim. Deciding on the PARSED values
  makes the degrade path and the contract path one line of code, so they cannot
  drift: an unreadable strike falls back to the short form — **shorter, never
  half**, since a sentence with a hole in it is worse than a terse one and silence
  is worse than both. `voice.say_number`/`say_expiry` are
  the vocabulary; `say_number`'s rule ("2 05", "4 5 hundred", "2 07. point 5") was
  settled by a listening test and its cases are pinned.
- **`flow.alert_rows` gained `strike`/`expiry`/`dte`** (additive; no column declares
  them) so the Desk composes off the same row the Flow Alerts page draws rather than
  becoming a second reader of the raw payload.
- **The Market read (2026-10-05; a dialog since 2026-10-06).** Design
  [`plans/2026-10-05-market-read-scorecard-design.md`](plans/2026-10-05-market-read-scorecard-design.md).
  Reads `market:read` (in `VIEWS`; region `read`), published by
  `market_svc` on each clock slot. The SERVICE decides each row's verdict code; the
  page maps the code to a word and a fixed chip (`READ_WORDS`, `READ_CHIPS`: an
  unknown code is "No reading", never Neutral) and formats the facts (`read_reading`,
  `read_since`, `read_header`). ⚠ `render` is at its size ceiling, so the builder
  (`build_popups`) and the painter (`paint_read`) are module-level and the wiring is
  a `lambda` in `painters` plus one call in `_tick_clock` (`force=False`): the
  one-second clock repaints only when the head would read differently, which is how
  a reading that stops arriving greys without a new one. The rows use `READ_COLS`,
  whose text tracks have no floor: on a narrow screen they wrap, so the dialog needs
  no scroll shell and no pin. `read_hidden` decides whether the button is on the page
  at all (a retraction, `enabled: false`, on every origin; a reading not marked public
  on the public one) and `paint_read` then hides the button with its status and
  closes the dialog. `read_view_shown` is the public filter: it
  also swaps a row that carries its own `public` flag (Flow) for an empty "No
  reading" row and recounts the tally, in a NEW dict, because the view is the shared
  parse every tab holds. Both run on the event loop. ⚠ The volatility fact is `vix_level`, not `vix`: a source guard
  forbids the retired `options:header` field of that name on this page.
- **The flow rows carry the bought / sold estimate (2026-10-04).**
  `options:flow_sides` joined `VIEWS` and `_REGION_VIEWS["flow"]`, so
  the panel repaints when the estimate moves. `flow_rows(view, sides=...)` passes it
  to `flow.alert_rows`, filtered through `flow.sides_view_shown` INSIDE `_paint_flow`
  (the event loop). `_flow_row` draws `flow_estimate_line(row)` as a second line
  under "What traded" **only for a row that has one**, so the others keep their
  one-line height. ⚠ Both stacked labels are `w-full`: inside `_stack()` a label is
  as wide as its text, and without a bounded width `truncate` never bit — a 497 px
  estimate ran over the alert-type cell in a 389 px track. The line carries a tooltip
  with the whole text. The Symbol page's flow band calls `alert_rows` with no
  estimate and is unchanged. Speech is unchanged: a moving estimate brings no new
  alert id, so `fold_flow_arrivals` says nothing.
- **The prewarm SHRANK to the contract-less kinds** — `voice.FLOW_CAUSES` is derived
  as `_ALL_CAUSES` minus `CONTRACT_KINDS`, 8 pairs → 4. A uoa phrase's space is the
  option chain, so warming it synthesized sentences no live alert can produce. A burst says the **newest only, plus a count**
("…Plus 5 more."), **one utterance per panel per paint**, so a tick is bounded at two
clips; detection runs over the **full** alert list, not the rows drawn, or a
burst's arrivals would announce themselves later when the list shortened. **First
paint seeds every seen-set silently** — navigating here must not read out the day's
backlog or light every row.
- **The glow RESUMES across repaints, it does not restart** — `_paint_flow`
  rebuilds every row whenever the bought/sold estimate moves (every minute), and
  **a rebuilt element restarts its CSS animation from zero**, so the naive version
  restarts the glow on each repaint. The start time lives in
  page state keyed by row id and each row wears one of ten static classes
  `desk-neon-0…9`, each carrying a whole-second **negative `animation-delay`**. Ten
  fixed classes rather than a computed delay: the finite-set rule. ⚠ `GLOW_SEC` and
  `GLOW_STEPS` must move together — `desk-neon-10` has no rule behind it, and the
  failure mode is a silent restart.
- **Clips are synthesized server-side by `webgui/voice.py` (`edge-tts`)** and cached
  permanently as `sha1(voice|rate|text)` under `webgui/data/voice/` (gitignored),
  served from the **`/voice`** static mount. ~0.9–2.4 s on a miss, ~110 µs on a hit,
  ~22–28 KB a clip; a background prewarm warms the flow phrases at startup. Nothing
  on `voice`'s public surface raises — a dead endpoint costs the sentence and
  nothing else, and the row still glows.
- **The page carries its OWN `<audio id="desk-voice">`**, not `main.py`'s shared
  `alert-audio`, so a scanner chime (fired by the app-wide watcher on every page)
  cannot cut an announcement off mid-sentence.
- ⚠ **Browser autoplay refusal is completely silent** — `play()` rejects with
  nothing in any log — so the header carries an **ENABLE SPOKEN ALERTS** chip, hidden
  until a block is actually reported; the click that dismisses it *is* the unlocking
  gesture. A blocked attempt **clears** the queue rather than holding it.
- **Gated by `voice_enabled` and the EXISTING `alert_market_hours_only`** — there is
  deliberately no second market-hours switch to drift out of step with the chime's.

Design: [`2026-08-18-desk-home-dashboard-design.md`](plans/2026-08-18-desk-home-dashboard-design.md)
· [`2026-08-21-desk-voice-alerts-design.md`](plans/2026-08-21-desk-voice-alerts-design.md).

**The header's two popups + the Regime popup.** Design:
[`plans/2026-10-06-desk-read-and-report-popups-design.md`](plans/2026-10-06-desk-read-and-report-popups-design.md).
The public live Desk renders them too.

- **Two buttons in `kit.header`'s action row** (`build_popups(header.actions)`),
  each with a one-line status label to its left, each opening a
  `kit.info_dialog`. The action row is switched from `no-wrap` to `flex-wrap`
  so a phone gets the status above its button instead of a header pushed off
  the screen.
- **Market read** is described in its own bullet above.
- **The Volume row (2026-11-01).** The Market read's seventh row, from `market_svc`'s
  `cache:market:volume` (design
  [`plans/2026-11-01-volume-in-read-and-reports-design.md`](plans/2026-11-01-volume-in-read-and-reports-design.md)).
  The page prints `read_reading`'s `_read_volume` and decides nothing; a missing figure is
  a dash. `facts.range_hint` is a finite code mapped to fixed words (`_READ_VOLUME_HINTS`);
  an unknown one adds nothing.
- **Market report** frames the report itself. `market_svc/report_summary.py`
  parses `deploy/site/reports/latest.html` (+ `latest.txt`) whenever its stamp
  changes — a `stat` per poll — and publishes `cache:market:summary`
  (`MarketSummary`), which carries `report_url` (the site's page) and, since
  2026-10-06, `frame_url` (`…/reports/latest.html?v=<report date>-<slot>`).
  `report_facts(view)` hands the page `source`, `url` and `frame_url`, each
  `""` unless a report is published and the address is `https://`; a payload
  with no `frame_url` frames `url`. ⚠ Tier 1 hard-codes no host.
  `paint_report` writes the frame's `src` only when it CHANGES: the versioned
  address is what reloads a dialog left open across a new report, and
  re-sending an unchanged one must not reload the reader's page.
  ⚠ A dialog's content is not in the browser's document while it is closed
  (checked: zero `iframe` elements until the button is pressed), so the report
  is fetched only on open, and afresh each time.
  ⚠ The frame's height is `calc(100vh - 200px)`: with a `vh` height the dialog
  grew a second scrollbar around the frame on a short window.
- **Trade idea (2026-12-05)** sits right of Market report (`build_popups`'
  `idea_btn`): a link to `site_nav.IDEAS_URL` in a new tab, not a dialog.
  It glows while `site_nav.ideas_are_new()`: `options_svc`'s `site_ideas`
  stamps `ideas.json`'s `new_until` (`[site] new_glow_min` in
  `config/notify.toml`, 10; 0 stamps nothing) when an idea is posted, and the
  page compares it with the clock on each `tick_popups`, reading the file
  through an mtime cache, so a new post is seen without a restart.
- **What left the page on 2026-10-06, by request:** the five highlight points
  and the six chips under them (`summary_facts`, `SENTIMENT_TIP`,
  `bullbear_distribution`). The chips repeated the strip. The ticker still
  reads the highlights from the same view. ⚠ The markup of the report is a
  contract with the report renderer outside this repo: `div.slotchip`, `h1`,
  one `h2` per section.
- **The Regime popup.** Hovering the Market Regime word — here and on
  `/sentiment`'s regime tile — shows one sentence per word from
  `regime_mix.REGIME_PICTURE`, keyed by the DISPLAYED word (11 entries: Balanced,
  Trending, Rallying, Firming, Retreating, Softening, Breakout, Breakdown,
  Whipsaw, Stressed, Unclear). `shared/tests/test_cross_tier_mirrors.py` pins that
  every word the sentiment service can print has one.
- **The regime word's mark** (2026-10-15). ▲ / ▼ beside the four trending
  direction words and "mixed" beside a bare Trending, on this tile (arrow before
  the word at 16px, "mixed" after it at 11px, so RETREATING still fits 180px), in
  the regime tile's hover and on `/symbol`
  (`regime_mix.regime_text`). Display only: `word` is still the service's word,
  and the hover keys off it.

Design: [`2026-09-10-desk-market-summary-design.md`](plans/2026-09-10-desk-market-summary-design.md).

**The headlines strip (2026-09-26).** Full width under the four panels (a fifth cell
in the 2×2 grid would leave a hole): the `DESK_LIMIT` (5) newest items of the news feed
(headlines only — the SEC items live in `news:sec` since v2, which the Desk does not read),
one line each — time (CT) · source badge(s) · the headline, which opens the ORIGINAL
article in a new tab. Rows come from `desk.news_rows` over `pages/news_view.py`, the same
builder `/news` and the Symbol band use; an untitled item is skipped, and a URL that is
not absolute http(s) draws the headline as plain text (`news_href` — `ui.link` escapes
its text, not its href). ⚠ **The row is deliberately not a click-through**, unlike every
panel above: the headline is already a link, and a row click would fire both. *All
headlines →* navigates to `/news`, drawn only where `shell.can_navigate("/news")`.
**Two empty states:** a view that was never published reads `copy.WAITING_NEWS` (the
shared line), a published but empty one `EMPTY_NEWS`. `news:feed` is the poll's
eleventh view. ⚠ **On the public origin the strip reads `cache:news:feed_public`**:
`desk.bus_key(view)` swaps the KEY when `shell.is_public()`, while `VIEWS` /
`_REGION_VIEWS` keep the one view name — the live ACL's `~cache:*` grant cannot stop
this page reading the private feed, so the swap is the only guard.

## `/symbol`

**Symbol Dossier (NEW 2026-09-17)** — one screen per ticker, pinned beside the Desk
in the caption-less leading rail block (icon `manage_search`; bare one-crumb
breadcrumb). Desk answers *what is happening*, Symbol *tell me about X*. Built as an
**index over the pages that own each fact**, never a replacement: every band ends
in a link out, and every number comes from the builder its owning page uses.
`webgui/pages/symbol.py` (widgets + band assembly) over the pure
`pages/symbol_facts.py`; the wall/flip bar is `pages/structure.py`, shared with the
Desk. Design + plan: [`2026-09-17-symbol-dossier-{design,plan}.md`](plans/2026-09-17-symbol-dossier-design.md).

**The route takes `?symbol=`** (`symbol_page(symbol=None)`), so a dossier is
linkable and bookmarkable. ⚠ That parameter is settable by anyone who reaches the
app, and it names a view, a command and a Redis key — so it passes
`shared.symbols.clean_symbol` (`[A-Z$][A-Z0-9$.]{0,7}` after upper/strip) first, the
SAME allow-list the service applies; anything refused renders *"X is not a ticker
symbol."* and enqueues nothing.

**Bands**, one question each: **Structure** (put wall → call wall bar with spot and
flip, flip side + distance, net GEX, pins-or-runs) · **Volatility** (Vol Rank bar,
IV vs HV with the scorer's *high ≥ 1.2× / low ≤ 0.9× / mid* words, ATM IV + direction,
1σ expected move for a day and a week) · **Context** (regime word, sector / industry
+ Bull/Bear quadrant and rank, earnings) · **Today** (signals with age + score trend +
sparkline, and flow alerts) · **Your position** (all three books — account, ledger,
captured — with the rescue flag only where the book carries one). No
Highcharts, the Desk's call.

**Reads** 10 shared views (`options:matrix`, `:scan_funnel`, `:scan_day` via
`read_gated`, `:gex_status`, `:flow_alerts`, the three books, `sentiment:regime`,
`:bullbear`) + its own `options:dossier:<SYMBOL>` on ONE batched 2 s
`read_versions`; `REGION_VIEWS` repaints only the bands whose views moved. The first
read runs off the event loop (measured 37.6 ms against a 3.98 MB day union).

**Coverage is per FACT, not per symbol** (`symbol_coverage`): **scanned** (a matrix
row + a funnel account — everything cached), **collected** (a matrix row only —
`$VIX`, the sector ETFs — structure cached, Vol Rank / IV vs HV / earnings fetched),
**unknown** (nothing cached). A funnel account with no matrix row is a cold matrix
and reads unknown.

**The fetch rule — the one that costs money.** An on-demand `dossier` command on
`cmd:options` (4–5 Schwab calls) is enqueued ONLY on navigation or an explicit
Refresh, for a symbol that is not scanned, with a live options feed
(`should_enqueue`); **the poll timer can never reach the enqueue**, pinned at
source level. Navigation reuses a cached dossier inside its **15-min TTL** unless it
recorded `fetch_failed`. The service adds a **60-s dedup**: a dossier written under
a minute ago (and not `fetch_failed`) is not re-fetched, and the page answers that
Refresh as already current. **Cache wins** (`merge_facts`): the fetch only fills
gaps, since a one-minute matrix row beats a point-in-time snapshot; the per-fact
`source` map is what lets the page say "fetched HH:MM" only beside facts that were.

**Find trades** (header, beside Refresh) hands the symbol to the Strategy Finder
through the existing one-shot `handoff.send_to_swing` stash — the Trade Plan's path
— and the Finder seeds its input and runs `swing_scan` at once. `finder_allowed`
draws it only once the name has a **real quote** (scanned, collected, or a dossier
with `error is None` and a finite spot): hidden while a look-up is pending and for
`no_quote` / `fetch_failed`, re-checked at click time, and gated on
`shell.can_navigate`. ⚠ Unlike the Dealer Positioning link it starts nothing
recurring — a Finder scan is one-shot, and a chain listing more than 30 expirations
asks before it fetches — so the gate is about not sending anyone to a scan that
cannot work, not about cost.

**Header chip**: `SCANNED HH:MM` (the funnel's scan time, so post-close Vol Rank
reads its age) · `COLLECTED` / `COLLECTED · FETCHED HH:MM` · `FETCHED HH:MM` ·
`FETCHING` · **`QUEUED`** (the 30 s `LOAD_TIMEOUT_SEC` backstop fired with no answer —
`cmd:options` has one consumer, so a look-up can sit behind a 26–40 s whole-chain
Finder scan; the page says it will appear when the service answers and does NOT
invite Refresh, which would queue a second paid fetch) · `NOT FOUND` (`no_quote` —
"check the symbol") · `FETCH FAILED` (an outage — never "check the symbol") ·
`NO DATA`.

**Walls are gated on where they came from.** A CACHED wall needs a live collector
(`gex_freshness` → live / stopped / unknown, the Desk's rule, each worded apart); a
FETCHED wall is shown with *walls fetched HH:MM*, because the collector never drew
it. Both are withheld when net GEX reads exactly `0.0` — the after-hours all-zero
grid, whose walls are an argmax tie-break — and the service refuses to publish walls
for such a grid too (`dossier.zero_grid_walls_ok`, mirroring
`structure.walls_trustworthy`). The bar needs BOTH walls, so a mixed-source or
half-withheld pair draws no bar.

**→ Dealer Positioning is drawn only for a scanned or collected symbol**
(`gamma_link_allowed`). The Gamma page points the shared sticky
`cache:options:gamma` slot at whatever it is handed and the service refreshes it
every GEX tick; for an uncollected symbol that is a fresh chain fetch a minute, all
session.

**Empty states say different things**: a cold feed prints `copy.WAITING_OPTIONS` /
`WAITING_SENTIMENT`; a quiet name prints its own line (*No signals for MU today.*,
*No open position in MU.*); a previous session's day union prints the scanner's
`day_note`, never live rows. Earnings keeps three values — `not_listed` reads *not
covered by the calendar*, never *none scheduled*.

**Private only**: it enqueues, which the public process refuses, so it is NOT in
`live_screens.SCREENS`. Links in: the Opportunity Board's symbol cell.

**In the news (2026-09-26).** A band between *Flow alerts* and *Your position*: the
`SYMBOL_LIMIT` (8) newest items of `cache:news:feed` + `cache:news:sec` **tagged** with this ticker
(`symbol.news_band` over `news_view.for_symbol`; untitled items are dropped BEFORE the
cap, or they would use up the band's rows). Each row: time (CT) · source · the headline,
linking to the article in a new tab under the same http(s)-only rule as the Desk. Three
lines, worded apart: the feed never published (`copy.WAITING_NEWS`), the symbol does not
clean (`NEWS_NO_SYMBOL`), and *No headlines for MU in the feed.* The band's link goes to
`/news` — not pre-filtered. ⚠ An empty band is not "no news": tagging is explicit-only
(a cashtag or a bracketed ticker in the text, EDGAR's own filer, or a Yahoo per-ticker
fetch) and, for headlines, limited to the ticker set (an EDGAR filing carries its filer's
ticker either way), so a story that only names the company is never
here. `news:feed` and `news:sec` join the page's one batched `read_versions` and are
merged newest first (the band is cold only when BOTH are); the page is private, so it
has no public-key swap.

## Trade detail panel — Expected Move on captured signals (2026-08-25)

The panel gates its Expected Move expansion on the signal carrying an
`expected_moves` dict. Scan signals carry it for 100% of rows; **captured signals
carried it for none**, so the expansion never rendered on `/options/captured` —
reported after the expansion reorder, but long-standing rather than caused by it.

Captured rows had a price but **no IV at all**. ⚠ `entry_iv_rank` is a
PERCENTILE, not an implied volatility — feeding 52.8 in as a vol would print a
confident, wrong move — so the IV now comes from `signal_repricer.atm_iv(chain)`,
taken off the chain the reprice cycle **already fetches**. No extra Schwab call.

Three things worth knowing:

- It is the **ATM** IV (strike nearest spot), deliberately not the position's
  short leg: the short leg is OTM, so its IV carries skew and would
  systematically overstate the move — upward for a put spread, which is most of
  this book.
- `atm_iv` reads **both** chain shapes. Measured against a live Schwab chain on
  2026-08-25, `underlying` came back **null** while the top-level
  `underlyingPrice` carried the spot — reading only the nested `underlying.last`
  refused a perfectly good IV for want of a price.
- **It populates during RTH only.** The whole captured reprice path needs live
  bid/ask (`_leg_bid_ask` returns None on a zero bid or ask), so off-hours there
  is no mark at all — the same reason the P&L column reads an em dash. Not a
  regression; the expansion simply follows its data.

One IV is applied to all three horizons, which is a term-structure
approximation — but it is the identical one `iv_analysis.calc_expected_moves`
already makes for scan signals, so the two pages stay comparable.

## Trade detail panel — score bar + expansion order (2026-08-25)

The header's score is an **SVG bar** (`svg.score_bar_svg`), not the Highcharts
angular speedometer it replaced: a dark track, a gradient fill running dark → the
value's own `value_color`, a tick at the fill's leading edge, and the number
beside it. The red/amber/green semantics are unchanged, so a 20 cannot look as
healthy as an 80. **A missing score draws a bare track and an em dash** — the
gauge could only render absence as a filled-to-zero face, so `gauge_metric` now
returns `value: None` instead of `0`.

⚠ **The panel no longer provides a Highcharts ESM anchor.** The gauge was the
only chart on all four pages that mount it (scanner / captured / paper / swing),
so none of them loads Highcharts now. A `ui.highchart` created after first render
on a page that had none dies with "Failed to resolve module specifier
nicegui-highcharts" — so any of those pages gaining a chart must bring its own.
Pinned by an AST guard in `test_options_detail.py` (AST, not substring: the
module's own comment explains the absence and a substring scan reads that as a
violation).

The four EXPLORE expansions are ordered **Expected Move · Greeks · Implied
volatility · Score factors** (operator preference). Expected Move renders only
when the signal carries an `expected_moves` dict — scanner swing/directional
signals do, captured signals do not, which pre-dates the reorder.

## Trade detail panel — the two expected-value rows (2026-08-25)

Shared by every signal table, so it is documented once here rather than per route.

The **ECONOMICS** block carries two figures about expected value, answering
different questions. **Needs** is structural — the win rate this trade's own price
demands, `max_loss/(credit+max_loss)` — rendered directly under `Probability` so
the margin needs no arithmetic. **Signals like this** is the recommendation:
realized R per trade for this signal's family and score band, read from
`cache:options:calibration` (published nightly by `options_svc`, version-gated
page-side since it moves once a day).

⚠ The **priced** EV is deliberately absent, and `expected_pnl_10` was REMOVED from
the "Score factors" expander on 2026-08-25. Both its terms come from the option's
own price, so it is ~0 by construction — and where it is large it is measuring a
broken mark: the top three live signals by priced EV that day carried relative
bid-ask spreads of 225%, 239% and 395%. It survives where it is correct, as the
width-selection gate in `scanner_engine.select_best_width`.

Either row is **omitted entirely** — not dashed, not flagged — when it cannot be
computed honestly. A Strategy Finder signal has no `credit` (so no breakeven) and
carries `max_profit`, a TAIL outcome that would print **+2137R** for a long put if
used as `b`; note its `unbounded` flag reads False for every one of the worst
offenders, so that flag is not the guard. The calibrated row is additionally
withheld when its bucket's day-clustered t is inside ±2. Builders:
`pages/options/ev.py` (PURE, unit-tested); design:
[`plans/2026-08-25-ev-in-trade-detail-design.md`](plans/2026-08-25-ev-in-trade-detail-design.md).

## Trade detail panel — the Go / No-Go checklist (2026-09-15)

The panel opens with the checklist (`pages/options/checks.py`, PURE) above the
contract cards, on **candidate pages only**: `update(signal, candidate=…, ctx=…)`
takes a candidate from `detail.checklist_candidate(signal, allow_paper)` — the RAW
signal the table stamped its chip from plus that row's `_allow_paper`, exactly what
`checks_table.stamp_checks` hands `checks_feed.checks_for`, so the panel and the
chip judge the same thing. Not the `detail_signal` copy the panel displays, which
rescales per-contract dollars. A page showing a position already HELD passes none
and no checklist renders — whether to open a trade is the wrong question about one
you hold. Option Signals and the Strategy Finder are the two callers.

Nine checks in `checks.ORDER` — **book · earnings · vol · cost · em · wall ·
gamma · direction · record** — each a label and a sentence, coloured by tone
(`pos` the theme's green / `warn` amber / `neg` the theme's red / `muted` grey), under the `summary`
headline capitalised page-side (the chip's own `unchecked` is lower case). A check
that does not apply is **omitted**, never rendered as passing, and **only `book`
can be `neg`**.

Three lines the box shows instead of a verdict, and each is a deliberate refusal
to guess: **`CHECKING_TEXT` "Checking…"** while the context is read (the page
hands over the `ctx` it last stamped its rows against; without one the panel reads
its own through `run.io_bound`, since `checks_feed.read_context` holds per-view
locks across a Redis round-trip); **`NO_CHECKS_TEXT`** when nothing applies; and
the **gone** line when the page no longer lists the row — `set_candidate_source`
registers the page's `lookup(id)`, and a `None` answer paints
`GONE_SCAN_TEXT` / `GONE_FINDER_TEXT` (“This signal is no longer in today's scan” /
“This trade is no longer in the scan's results”) plus the shared tail *— the
details below are as it last read*, which names the WHOLE panel because the
contract, score bar and economics around it still describe the departed row. Gone
is **terminal** for that selection: the panel stops judging it even if the id comes
back, and the way back is clicking a row again (which is also the only thing that
refreshes the stale cards below). `refresh_checks(ctx)` repaints the checklist
ALONE, so an expansion the reader opened stays open, and an identical view leaves
the elements untouched. A lookup that raises is logged and read as gone rather than
abandoning the rest of the paint it runs inside.

⚠ **`ev.calibrated_facts` now returns `None` for a row carrying `fit_score`**, so
the *Track record* check and the panel's *Signals like this* row both disappear on
Strategy Finder rows: `strategy_scoring` overwrites `composite_score` with its
Fit+Quality score while the row keeps `trade_type="SWING"`, so the scanner's
calibration buckets — built on the premium composite — were answering a different
scale.

## `/options/scanner`

**Published as Option Signals (2026-10-07).** The public origin serves this
module at `/signals`. `render()` reads which origin it is from the process
(`shell.is_public()` / `shell.may_enqueue()`), never from an argument, and on
the public origin: builds no Run scan (`_request_scan` opens with the
`_may_enqueue` return), no footer buttons (`detail.render(actions=False)`), no
`handoff.watch_paper_results`, no `_new` stamp (`_SEEN` is neither read nor
written), and loads through `_read_and_build_shared` → `scanner_shared.get` (the two
scan views through `_shared_view`, the page's own version-gated copies, never
`bus_client.read_shared`, whose 48-view limit the public Gamma page can fill), one
build for the whole process keyed on the identity of the day union, the live
scan, the regime and the calibration, plus a `stamp` compared by value
(today's date, whether quotes are withheld), and rebuilt when it is half of
`checks_feed.TABLE_REFRESH_SEC` old. Those rows are shared and read-only: the
selected row's accent goes on copies of the one page sent (`page_rows`), and a
re-stamp there is a fresh shared build. `_build_populate(public=True)` closes
every row's `_allow_paper` before the checks are stamped. Tests:
`tests/test_scanner_public.py`, `tests/test_scanner_shared.py`,
`tests/test_checks_feed_public.py`.

**One table per tab since 2026-10-07 (the owner's decision).** The 0-DTE and
Swing tabs each held two tables behind a two-way `ui.toggle`; they now hold ONE
(`_family_table`), and the page has three tables in all (`tables`, keyed by tab
name). `scanner_structures.credit_rows` draws a credit spread in the shared
columns: per-contract dollars (`+60.00 credit`), R:R as a ratio, its strike
fields as legs, the engine's own strategy names, `_group = "CREDIT"`.
`_build_populate` stamps each day list as before and then merges each tab's
lists into one ranking (`scanner_structures.merged`; `built["tables"]` /
`built["table_sigs"]`, the SAME row dicts as `built["rows"]`). `GROUPS` leads
with *Credit spreads*, so the family checkboxes filter both kinds. ⚠ The credit
rows carry the premium composite and the others the Fit + Quality score, and the
ranking compares them by choice: `SCALE_NOTE` under the checkboxes and each
row's `_score_tip` (a tooltip in `_SCORE_SLOT`) say so. One click handler,
`_select`, serves both shapes and reads which from the signal (a normalized
candidate has `legs`). The day envelope is unchanged: the paper Account still
enters from `signals_0dte` / `signals_swing` alone.

**Other structures on the 0-DTE and Swing tabs (2026-10-06).** Besides its
credit spreads each of those two tabs lists everything else that scan builds — debit spreads,
straddles and strangles, butterflies and condors, and since 2026-10-07 ratio
backspreads (both tabs), calendars and diagonals (Swing only). The rows come from the day
union's `structures_0dte` / `structures_swing` lists (`scanner.DAY_LISTS` is five
lists; the first three keep their positions) through
`scanner_structures.structure_rows` — `scanner.directional_rows` plus `_group`
(the build family), `type`, and `_earnings` (*Earnings MM/DD*, only when the row
carries `spans_earnings`). One `ui.checkbox` per family (`scanner_structures.GROUPS`)
is built once with the table; a repaint only sets its text (*Debit spreads · 6*)
and hides a family with no rows, and unticking one filters the stored rows with
no bus read. A tab's header counts the rows its table has on show, after the
family filter. Every table takes the same slots in one loop (`_n`, over
`tables.values()`), and the two family tables add `_EARNINGS_SLOT` on the
strategy cell. Paper follows `strategy_table._PAPER_TYPES`: debit verticals, butterflies
and condors yes; straddles, strangles, the iron butterfly, calendars,
diagonals and backspreads no. **Why no trade?** has five cards — the three windows, then
`STRUCT_0DTE` and `STRUCT_SWING` — and a bucket no symbol reports gets no chip
(`funnel_view.reported`). The nav badge, the chime, the phone push and the
Opportunity Board's scan count still count credit spreads (and, for the Board,
single legs) only. The Symbol page lists the two new lists under their tab's
name through the normalized row builder. Design, measurement and plan:
`docs/plans/2026-10-06-scanner-multi-structure-{design,plan}.md`.

Options · Option Signals (the Market Scanner until 2026-12-06) (0-4 / 5-15 DTE, two-pane + detail panel; **THREE folder-style SUBTABS since 2026-07-16 — 0-DTE / Swing / Directional**. **Directional** renders the engine's `signals_directional` (single-leg LONG_CALL/LONG_PUT/SHORT_CALL/SHORT_PUT) via the SHARED `strategy_table` builders, scored on **Fit+Quality** (never beside a premium composite — see the Last-updated entry); naked shorts show `Max L = ∞` + an undefined-risk badge and no Paper button. **Since 2026-08-06 the ENGINE only emits non-Weak candidates scoring ≥ 50** (`scanner_engine.SINGLE_LEG_MIN_SCORE` / `SINGLE_LEG_EXCLUDED_GRADES`, cut before the per-symbol cap) — an empty Directional tab now means "nothing cleared the bar", not a failure, and long CALLS largely vanish because the documented unbounded-profit R:R artifact scores them ~14 points below long puts. **The tables read `cache:options:scan_day`** (the day union) not `cache:options:scan`, so the day's signals persist to EOD with dropped-out ones **dimmed + frozen + "Dropped HH:MM"** and **no Paper button** (frozen price + verbatim `entry_credit` = a fictional entry); the render is **gated on the envelope's CT date** and surfaces a `truncated` notice. The status bar still reads the LIVE key (the day envelope carries no timestamp/errors) and says "N live signals" so it can't be read as the day count. **"New" = unseen since you last VIEWED the page** (acknowledged only on initial paint), keyed on the engine's unique `id` — this fixed a real bug where the key collapsed to `SPY|PCS|None|None|07/17`; **a webgui restart re-marks everything New** (page-side state, deliberate). ⚠ the nav badge/chime still count credit spreads ONLY — a Fit+Quality score isn't commensurable with the premium composite the min-score alert threshold gates on;  under the main tab strip** (2026-07-11, `shell.subtab_slot()` + `.compact-subtabs`; amber/blue tab text kept) with **live signal counts** (`checks_table.filtered_tab_label`); **Run scan is right-aligned flush with the table** (`.scan-panels` drops the q-tab-panel padding); a new qualifying signal pops an **in-app toast** (`fiber_new`, blue-8 — matching the row "new" badge) alongside the chime/desktop notification; **Run scan** is the app's solid primary button (`color=None` + `.scan-btn`); the per-row **Send to Calculator** now transfers correctly — `_prefill` stashes `pending_legs` + `load_symbol()` so legs apply AFTER the chain loads, instead of being wiped by strike-coercion against an empty chain (see [[calculator-leg-transfer-needs-chain-first]]))

**Paper button → Ledger caps (2026-09-15).** Send to Paper trade enqueues `paper_create`, which opens into the Paper Ledger only if the trade clears every `shared.book_caps` rung against the Ledger's own open trades ($750 per trade, plus the Account's symbol / sector / expiry / 20%-deployment caps); a refusal writes nothing. The page watches **`options:paper_create`** (`handoff.watch_paper_results`, 1 s poll, versions compared with `!=` because the 600 s TTL resets `:ver`) and toasts the answer — *Paper ledger: opened …*, or *Paper ledger: not opened — <reason>.* with *Up to N contracts fit.* when a smaller size would clear. **The dialog previews the decision (2026-09-15, Phase 3).** `handoff.send_to_paper` reads **`options:ledger_caps`** once on open and renders `handoff.paper_dialog_view` over the pure `book_fit.preview` — the same `shared.book_caps` rungs, bucketed with `sector_bucket` over the published sector table and priced with `booked_risk` over the row's `ledger_risk_basis` stamp: *Risk $X per contract*, then one line per rung (green fits / red breaks / muted not checked). A breach, a quantity that is not a whole number ≥ 1, or one above 100 disables Create (*Up to N contracts fit.* / *No quantity fits the paper ledger's limits right now.* / *The dialog opens at most 100 contracts in one trade.*); the quantity box's max is the largest fitting quantity (1 when none fits). A dialog that cannot preview (no view, no stamp) says so and leaves Create enabled — the service still checks. Create latches against a double click; an unreachable bus says *Could not reach the options service — the trade was not sent.* and re-enables. The send toast is *Sent N contracts — the paper ledger answers in a moment.*

**Checks column and “Only clear” (2026-09-15, Phase 4).** Every row carries the Go / No-Go checklist's one-chip verdict in a **Checks** column on all three tables — the short form in the cell (`Blocked` / `2 cautions` / `Clear · 7 of 9` / `Partly checked` / `unchecked`, an em dash before the page's first context read), and `_checks_tip` on hover (`checks_table.CHECKS_SLOT` prefers it and falls back to the cell value). ⚠ The hover is NOT always the verdict: a **caution** chip's own words repeat the cell, so `verdict` returns `reasons` on that branch — the warn lines' own text joined with ` · `, capped at `checks._MAX_REASONS` (3) plus `…` — and `stamp_checks` writes that as the tip; every other state keeps the verdict text, which already says more than the chip. The column is **not sortable** (`_checks_col`, `sortable=False`, matching the Finder's): its words sort alphabetically, which is not an ordering of how clear a trade is. `stamp_checks` runs immediately after `stamp_stale` inside `_build_populate`, and that ORDER IS LOAD-BEARING: the Paper book line reads the `_allow_paper` gate `stamp_stale` settles, so a stale row's book line closes with it. The **Only clear** switch sits beside Run scan (tooltip *“Hide rows with a block, a caution, a feed that hasn't loaded, or a paper book fit that couldn't be checked”*), filters the stored rows with NO bus read, and drives `filtered_tab_label` (*Swing (3 of 40)* filtered, *Swing (40)* not, the bare name before today's scan exists) plus `only_clear_empty_label`, which distinguishes three empties: nothing stamped yet (*The checks haven't loaded yet — turn off Only clear to see all N.*), every hidden row only partly checked (*Every row is only partly checked — a feed the checks read hasn't loaded. Turn off Only clear to see all N.*) and the filter doing its job (*No row is fully clear — N hidden by Only clear.*). It filters on `_checks_clear`, not the chip: the chip reads Clear while the Paper book line is grey, and a row whose fit was never checked must not pass a filter that promises it was — an unstamped row is hidden, so the filter fails closed. **Refresh (`repaint_action`):** a scan view (`options:scan_day` / `options:scan`) moving rebuilds everything; one of `checks_feed.REFRESH_VIEWS` (`options:ledger_caps`, `sentiment:regime`, `options:calibration`) moving re-stamps the painted rows off the loop through `checks_table.read_and_restamp_tables` — ONE context read for all three tables, so two tables can never be stamped against different contexts, onto SHALLOW COPIES, because the event loop may be filtering the same dicts for the switch; and `options:matrix`, which moves every minute, is NOT a trigger — the walls / flip / trend it feeds re-stamp on the fixed `checks_feed.TABLE_REFRESH_SEC` **5-minute** timer, and then only when one cheap `:ver` probe says the board moved, so it costs nothing off-hours. **A re-stamp never re-scans** (a scan is a paid Schwab fetch). The detail panel is handed the SAME context the rows were stamped against (`checks_ctx`), and `checklist_candidate_for` builds its candidate from the SERVER's painted row — never the browser's copy — so the panel's Paper gate matches the chip's.

**"Why no trade?" — the scan funnel panel (2026-09-15, Part 3).** A flat `help_outline` button sits **left of Run scan** (`FUNNEL_TITLE`, `no-caps flat dense` in `MUTED` — it explains the tables rather than changing them, so it must not read as the page's action) and opens a dialog over **`cache:options:scan_funnel`**, the per-symbol account `scanner_engine.run_full_scan` keeps of where each scan window stopped. **The read happens on OPEN, never at page build** — nobody reading the tables has asked for the funnel — and goes through `run.io_bound` (`_read_funnel`) like every other bus read here; a `fetching` latch means a second open while one is in flight re-shows the dialog and starts no second read. It reads **two** views: the funnel, and `options:scan` for its `timestamp` **alone**, which is what lets `funnel_view.stale_note` print *From an earlier scan.* on every card (two stamps are needed to say one is older than the other; with either missing it correctly says nothing). Picking a symbol repaints from the STORED payload and re-reads nothing; **closing and reopening re-reads**. Until the read lands the dialog shows `FUNNEL_LOADING` (*Reading the last scan…*) and **no cards** — the previous open's verdict under a fresh dialog reads as this scan's answer. The dialog is built at the PAGE's own level, never inside a container a repaint clears (the `swing.py` precedent: a `ui.dialog` deletes itself with the slot it was built from).

The dialog holds three things. **Chips** (`funnel_chips`), one per window in `FUNNEL_BUCKETS` order (`0DTE` / `SWING` / `DIRECTIONAL`, the engine's own spellings; `funnel_view.BUCKET_LABELS` carries the reader's *0-DTE* / *Swing* / *Directional*), each reading *0-DTE · 1 of 4 produced nothing* — `len(funnel_view.empty_symbols(payload, bucket))` of the symbols the funnel accounts for, `BADGE_WARN` when non-zero and `BADGE_MUTED` at zero. ⚠ `funnel_chips` returns `[]` for a payload with no symbols: `empty_symbols` answers `[]` both for "nothing was empty" and for "there is nothing to read", and *0 of 0 produced nothing* off a cold view is exactly the zero this app must never print — the waiting line (`copy.WAITING_OPTIONS`) carries that case instead, because it is the one thing the per-symbol cards cannot say. ⚠ `empty_symbols` also **leaves out** a symbol whose bucket is absent or carries no `emitted` count: it has not emitted zero, it has said nothing. A symbol the scan STOPPED on is included — it really did produce no signal, and its card says why. **A symbol picker** (`with_input`) over `funnel_symbols(payload)`, seeded by `funnel_seed` with the reader's own symbol while the new payload still carries it, else the first; hidden when there are none. **Three cards** (`funnel_cards` → `funnel_view.bucket_card`), each a headline, the optional stale note, and one row per stage — label left, survivors remaining right — with the **binding stage** (`stage_class` → `TXT_WARN`) picked out and the rest `MUTED`.

**The binding stage IS the answer**: the first stage whose remaining count is 0, and the headline is that stage's own sentence naming the count that entered it (*38 short strikes were priced, and every one sat past the short-delta ceiling.*). When nothing binds the headline is the terminal count — *SPY · Swing: 8 signals reached the board.* The two spread windows run six short-strike stages (In the delta band · Priced · Under the delta ceiling · Inside the expected-move window · Short leg liquid · Width found) then the spread stages (Spreads built · Past the momentum veto · Kept by the per-symbol cap · With the regime pass · Past the regime filter · Past the volatility floor · Past the dealer-gamma gate · Reached the board); `DIRECTIONAL` has no strike tally and runs Candidates built · Past the volatility gate · Above the quality bar · Kept by the per-symbol cap · Reached the board. ⚠ Three of those are **not** subtractions and must not be rendered as such: `kept_after_cap` is ABSOLUTE and already carries the iron condors built from the survivors (so the count can RISE), `regime_pass_added` adds, and `emitted` is read off the finished list, so it is terminal even where the chain above it does not add up. The *Width found* row is likewise read from the tally rather than derived, so a dropped width reason cannot inflate it; its headline names the largest `width_reasons` entry, ties broken by `WIDTH_STAGES` order (the search order — reporting a later stage would send the reader past the real wall).

⚠ **Every "cannot say" case reads as WORDS, not as a column of zeroes**, and the page owns none of them — it never touches the tally, which a test pins at source level (no counter name and no `strikes`/`spreads` indexing anywhere in the panel). The cases, each its own sentence: a symbol the scan never reached or an entry that is not a mapping (*This symbol was not in the last scan.*); a whole-symbol `stop` (*Schwab returned no quote for this symbol.* for `no_quote`, the price-history/chains line for `no_data`, and a generic stop sentence for a code neither names); a window with no chain (*The scan could not read an options chain for this window.*); **a chain that arrived quoting no underlying price** (`underlying_zero`, checked BEFORE the strike stages so it wins — *The chain for this window carried no underlying price, so nothing could be measured against it.*), which is deliberately **not** the no-chain wording, because the expirations WERE listed and only the spot was missing, and the zero-filled tally would otherwise render as "no expiration in this window was listed in the chain"; a missing bucket, or a bucket whose stages all dropped (*The scan recorded no account of this window for this symbol.*); and a crashed single-leg build (`build_failed` → *the single-leg build failed for this symbol; the scan logged the error*). A counter that is absent, junk or was never written is SILENCE — `funnel_view._count` answers `None` for anything that is not a real non-negative integer (`fmt.num` rejects bool and NaN) and the stage is DROPPED, not rendered as 0. ⚠ A funnel published before `underlying_zero` existed still reads, `strikes: {}` included.

**Seen since / Score trend (2026-09-17).** Two columns on all three tables, between
Checks and **Dropped at** so the lifecycle reads as one cluster: **Seen since** =
`HH:MM · Nx` (first seen, scans live) and **Score trend** = `▲ +4.2` / `▬ +1.0` /
`▼ −6.1` / `new` (`pages/options/persistence.py`: window 4 readings, deadband 2.0,
`new` under 4). Stamped by `scanner.stamp_persistence`, joined by `id` like
`stamp_stale`, over the envelope's **`setups`** map reached through each row's
`setup_key`. ⚠ The invariants: `setup_key` (`SYMBOL|TYPE|EXPIRATION`, strikes
excluded) is stamped **Tier-2 side** by `merge_day_signals` and never derived here, so
there is no cross-tier mirror; it is a **lookup, never a row key** — row identity,
"New" and the Paper button stay on `id` (`_sig_key` documents the bug a coarse row key
caused); a setup whose start was not observed carries `age_unknown` and renders `—`,
never a `first_seen` stamped *now* (the 2026-07-16 `first_seen` was deleted for lying
on cold start); an absent map dashes every row — "no reading", never "all new". A
**dropped** row is stamped too, frozen at what it was. The map is merged apart from the
row lists (a fresh row replacing a carried one cannot erase it), pruned **after** the
row cap and never of a key a surviving row references, and built under its own
`try` → `_degrade.degraded("options.merge_setups")`, so a persistence bug empties the
map rather than freezing the day union. Readout only: no sort, filter or checklist
line. Design: [`2026-09-17-signal-persistence-design.md`](plans/2026-09-17-signal-persistence-design.md).


## `/options/matrix`

**Futures rows (2026-12-18).** With `[futures] gamma = "show"` the matrix gains /ES (after `$SPX`) and /NQ (after `$NDX`), built by `options_svc/futures_matrix.py` and published only while the equity collection window is closed. A futures row has no flow, premium or alert-count fields (they are absent, never zero); the 30-second Schwab spot overlay skips futures; a weekend or holiday falls back to the last session with rows. The public Opportunity screen shows them too (the operator approved tastytrade data appearing publicly); the public Gamma list never does.

Opportunity Board (**NEW 2026-07-20** — a **main-menu (left-rail) item directly under the Options group** (`main.OPTIONS_RAIL`, standalone page, NOT an Options tab-strip entry): at-a-glance **sortable grid of every watchlist stock** (~45 symbols = `collection_symbols()` minus `$VIX`), one row/symbol — Ticker/Spot/Day %/**Intraday trend**/**Call+Put flow acceleration**/P/C ratio/Net premium $M/**GEX regime**/# Signals/# Flow alerts/**Buy-Neutral-Sell** flow composite/**Hotness** (default sort, hottest first). Pure Tier-1 reader of **`cache:options:matrix`** (`webgui/pages/options/matrix.py`, version-polls ~2 s, in-place sortable `ui.table`, Tailwind-first colored cells) published by a new `options_svc` aggregator — pure `services/options_svc/matrix.py` (trend/accel/composite/hotness) + `compute.build_matrix` over `gex_history.db` (`load_flow_series` + cheap `latest_flip`) + per-symbol counts from `scan_day` (signals) + the **uncapped** `flow_alert_cooldowns` seen-map (flow alerts — not the capped `flow_alerts` rolling list, `_FLOW_ALERTS_MAX`=300 since 2026-08-09); built on the 1-min GEX branch + a ~30 s live spot/day% overlay on the header tick. Counts gate on `session_date`. See the 2026-07-20 "Last updated" entry)

**The symbol cell opens its `/symbol` dossier (2026-09-18).** A dotted-underline link
(`matrix.dossier_route`, the symbol through `shared.symbols.clean_symbol` first; a
refused symbol stays plain text), emitted from the table slot and navigated with
`shell.navigate_to`. ⚠ The board is also published as the public `/opportunity`
screen, where `/symbol` does not exist — so the link slot is used only where
`shell.can_navigate("/symbol")` is true, and `matrix.py` names the route as a string
rather than importing `pages.symbol`, which would pull the dossier into the public
process's import closure.

## `/options/flow`

Flow Alerts (**NEW 2026-08-09** — a **main-menu (left-rail) item under the Options group** (`main.OPTIONS_RAIL`, standalone page, NOT an Options tab-strip entry — it's a market-wide read, not a step in that strip's per-signal find→analyze→track→repair workflow): the **durable view of today's options-flow alerts**, which until now only chimed + toasted (miss the toast and the alert was gone; the only trace was the Opportunity Board's per-symbol count). Pure Tier-1 reader of **`cache:options:flow_alerts`** (`webgui/pages/options/flow.py`) — **no new service, command, or cache key** — version-polling ~2 s: a chronological table **newest first** (the service appends oldest-first) — Time (CT) / **Age** / Symbol / Type / Side / Detail / Alert — over the FOUR detector types (**Crossover** premium-lead flip · **Unusual activity** contract vol-vs-OI · **Gamma flip** spot crossing the dealer flip · **Big delta** one contract holding an outsized share of the symbol's gross exposure, which carries the **Share** column), with per-type `alert_detail` cells and rows tinted from a finite `(type, side)` → Tailwind class map bound via `:class` (Tailwind-first, no `:style`). Kind + symbol filters run **client-side** over already-read rows, so toggling is instant. **ONE 2 s timer serves two cadences**: the payload is re-read only when the cache VERSION moves, while the **Age** column recomputes against the rows already on screen — age stays live without churning the table. **Row click → Dealer Positioning for that symbol** (`handoff.send_to_gamma` + a one-shot stash consumed at `gamma.render()`'s build-time symbol sync, which already sets the dropdown BEFORE wiring `on_value_change` — so the handed symbol beats the cached one without a spurious refresh, then one explicit `_request_refresh()` moves the snapshot to it). **Two Tier-2 lines came with it** (both confirmed against the live key, which held exactly 50 alerts of which only 18 had a timestamp): `_FLOW_ALERTS_MAX` **50 → 300** (50 dropped the morning's alerts on a busy day) and a **`ts` stamped on UOA alerts** in the drain loop — `flow_alerts.detect_uoa` never emitted one, so unusual-activity alerts had **no time at all** while crossover/gamma_flip did. ⚠ UOA timestamps appear only on alerts published AFTER an `options_svc` restart; older rows legitimately render a blank Time. **Today only**, resets overnight; no badge, no history, and the toast/chime/phone-push/Settings toggle are unchanged)

**The two hedging-flow kinds (2026-10-01).** Two more alert types from a HIRO-style
**model** of dealer hedging flow (`services/options_svc/hiro.py`, design
[`plans/2026-10-01-hiro-alert-design.md`](plans/2026-10-01-hiro-alert-design.md)):
**Hedging surge** (`hiro_surge`, sides **Dealers buying** / **Dealers selling**) and
**Hedging reversal** (`hiro_flip`, **Now buying** / **Now selling**) — never "flip",
which is the gamma flip's word. Green for buying, red for selling, from the same
finite `(type, side)` tone map. They are the one buy/sell claim on this page, and a
modelled one, so every surface says so: the dollar figure carries `≈` and the detail
ends in "model" (`flow._hiro_detail`), on this page, the Desk's flow panel and the
Symbol band alike. Behaviour turns on two flags the SERVICE stamps on each alert, so
Tier 1 never reads `[hiro]` itself:

- **`quiet`** (true while `[hiro].push` is off, the ship state): no phone push, and
  `desk.fold_flow_arrivals` glows the row but never speaks it or counts it in "plus N
  more". Independently, both types sit in `alerts._QUIET_FLOW_TYPES` beside
  `big_delta`, so they never chime or toast whatever `push` says.
- **`public`** (false while `[hiro].public` is off, the ship state): `flow._shown`
  drops the row wherever `shell.hides_non_public()` is true — the public `/flow` and
  `/desk` screens. While hiding, the Type picker omits a HIRO kind with no
  visible row, and the status line counts only shown rows. An alert with no `public`
  key is shown (every older alert).

Both kinds are excluded from the Opportunity Board's flow count and Hotness and from
the EOD mover counts. `cache:options:hiro` (the per-symbol summary: newest minute,
15-minute window, normal size, running total) is published beside them, but **no page
reads it yet**; a reader must gate on its `date` and each symbol's `ts`.

**Bought / sold (estimate) and the Previous session panel (2026-10-04).** Design
[`plans/2026-10-04-flow-alert-sides-design.md`](plans/2026-10-04-flow-alert-sides-design.md).
The page reads two more views and probes all three versions in ONE
`bus_client.read_versions` on its 2 s timer:

- **`options:flow_sides`** fills the **Bought / sold (estimate)** column for `uoa` and
  `big_delta` rows. `flow.alert_rows(view, sides)` stamps `sides` (the session share,
  from the minute poll) and `sides_after` (what has traded since the alert, from the
  stream) as words, and since 2026-10-06 the same two figures as bars
  (`sides_bar`, `sides_after_bar`), as raw shares (`sides_shares`,
  `sides_after_shares`, from which the Desk draws its own narrower bar) and
  `sides_bought`, the number the column sorts by. The `body-cell-sides` slot stacks
  the two bars and keeps the words as the hover. ⚠ Two lines on purpose: on one
  line the cell pushed the table past the page at 1,700 px.
  **The bar** (`flow.sides_bar`, design
  [`plans/2026-10-06-flow-sides-bar-design.md`](plans/2026-10-06-flow-sides-bar-design.md)):
  three segments in the fixed order bought, sold, unknown; the tone is a fixed class
  per part and the width one arbitrary class built from the share. A segment prints
  word and figure, the figure alone, or nothing, by a character count that follows the
  bar's pixel width and font (`BAR_CHARS`; the Desk passes its own); a sliver's figure
  goes to `beside`, printed after the bar, so no share that traded goes unprinted.
  ⚠ The screen's word is **Unknown**; the payload key and the service's word stay
  `unlabelled`. ⚠ The bar and its side text sit in a wrapping row with a 460 px
  floor: this table is wider than the page with real summaries, an overflowing table
  gives a wrappable cell only its minimum, and without the floor every side text
  dropped a line. The view changes every
  minute while the alert list only changes when an alert fires, so the page keeps the
  last alert payload in state and rebuilds the rows when either version moves. An
  estimate whose `date` is not the alert list's is not shown (`_sides_contracts`):
  the view is only published once a contract is flagged, so a quiet morning still
  holds yesterday's.
- **`options:flow_followup`** draws a second `kit.table` under the alerts
  (`followup_rows`, `followup_columns`, `followup_title`), absent until the service
  publishes it. Verdict codes map to whole words through the finite
  `_VERDICT_WORDS`; an unknown code reads "No reading" and `null` reads "Waiting for
  today's open interest".
- **Public.** Both views carry a top-level `public` flag from `[sides].public`
  (ships `true`). `flow.sides_view_shown` is the one filter, used by this page and
  the Desk; like `_shown` it reads the capture cookie, so it runs on the event loop,
  never inside `run.io_bound`. A missing flag is closed.
- Percentages go through `fmt.pct` (two decimals); the unknown share is always
  printed (inside its segment or beside the bar), and every bar's label and the
  hover text open with `≈`.

## `/options/scalp`

Opening Scalp (**NEW 2026-10-18**; design [`plans/2026-10-18-opening-scalp-design.md`](plans/2026-10-18-opening-scalp-design.md), the study's verdict [`reference/opening-scalp-study.md`](reference/opening-scalp-study.md)). A **main-menu (left-rail) item under STRATEGY**, directly below the Options group (`main.OPTIONS_RAIL` and `NAV_SECTIONS`; the page is `pages/options/scalp.py`). It is not an Options tab-strip entry. It is published read-only on the website at `/opening-scalp` since 2026-12-04 (see the public table below), and it has no trade control (this app is paper-only, and the page places nothing).

**What it renders.** A morning read, once per trading day, for `$SPX`, SPY and QQQ: which way the first five-minute bar went, how many of the morning's premarket inputs agree with it, and for each of four same-day (0DTE) structures how often it reached +50% before -50% within 60 minutes on past mornings that looked like this one.

**Layout (2026-10-21: the glance first, the detail folded).** The page leads with `_glance`: a card with one line (`glance_line`: the intraday status line when those calls lead, else the 08:36 `call_label`; then `countdown_text`, "next call in N min", and `edge_summary`) and one `kit.table` row per symbol (`glance_rows`, pure): Symbol and price · **Now** (Up / Down / No direction with `now_icon`, and which call) · **Trade** (the highlighted role when there is one, else `long_with`, named by contract and strikes, coloured and iconed by the way the contract leans, `_leans`) · **Chance** (`chance_text` of `_role_chance`: the NAMED trade's own fitted chance, two decimals, the dash for a row with no trade; `_chance_marks` adds an arrow for the side of the usual rate, none within `_CHANCE_SAME_PTS`, and a proof icon whose tooltip is `chance_note`; the number itself is coloured only when `beats_usual` is true for that role) · **Usual** (`p_base`; an edge row shows "p vs p_base usually" with a `verified` icon, a caution row a `warning` icon, each with its words as the tooltip) · **Room** (`_room_marks`: the service's own first clause of `dealer_line`, never re-derived, shortened to "Call wall 510.00 · 1.29%" with the full clause as the tooltip; green for room, red for a wall inside the target or passed, and a wording it does not know keeps its words and no colour) · **Calls since the open** (`glance_calls`: a disc per call, oldest first, the 08:36 call then every `timeline` row of the day the row reads; a white arrow on a filled circle, `theme.DISC_POS` up, `DISC_WARN` across for no signal, `DISC_NEG` down, and a `DISC_RING_*` outline for a call with a highlight; a slot with no cell for the symbol is no signal whose tooltip says no call was recorded; `_calls_muted` greys every disc (`DISC_MUTED`) for another day's calls and for today's after the regular close, while during the session today's keep their colour after the latest goes past. The slot draws them in two unbreakable halves of eleven, side by side when the table has the width and stacked when it does not). A row reads the latest 15-minute call when `intraday_leads(view)` (the section's `day` is at least the 08:36 `call_day`) and the section holds that symbol, else the 08:36 call; a symbol only one of the two carries still gets a row. A row that is not current (another day's, or past / over) keeps every word and draws no colour. Everything else is a closed `ui.expansion` (`_fold`) under it, in order: one per symbol ("<symbol> details": its 15-minute call card, its **What moved the chance** block (`_chance_block`) and its 08:36 card with its own block, the most recent first), the day's calls (titled by `intraday_status`), "Context: headlines, flow alerts and the report", and "Scorecard". The open sections are kept in page state (`state["open"]`) and reopened on every repaint. The clock tick refreshes the countdown label's text alone when nothing else moved.
- **The 08:36 card** (in its symbol's section, headed "08:36 call"). A header (the symbol, **Opened up / Opened down**, and which call this is), the headline, the alignment line (the bucket and the share of inputs that took a side and agreed), an eight-column table of the four trades (the **Chance of target** column sits right after **Usual win rate**; seven with `[prob] show` off), a one-line statement of how it was priced (the live chain, or the model when the chain failed), and the **Morning inputs** expansion (each reading and whether it **Agrees**, **Disagrees**, sits in the dead zone, is **Absent**, or has **No opening direction** to compare with).
- **The four trades** are named by that morning's contract: an up open is Long call, Long put, Put credit spread, Call credit spread, a down open the mirror, each marked *with* or *against* the opening move. Columns: Trade, **Usual win rate** (the base rate over every stored morning, the headline number), **This morning's rate** (the bucket's rate, its Wilson 95% interval under it), Samples (bucket / all), Strikes, Entry (a debit for a long option, a credit for a spread, with **live quote** or **modelled**), and the underlying points to the target and the stop.
- **Context: headlines, flow alerts and the report** (report link, index headlines from `cache:news:feed`, today's flow alerts on the three symbols since 08:30; the headlines and the report link are in neither the rates nor the chance, and the flow list is shown, not fed in: the chance's `flow` factor is its own windowed count) and the **Scorecard** (see below) are the last two sections. Headlines and alert text reach the page only through `ui.label` / `ui.link`; a link is followed only if it is a plain http(s) address (`news_view.safe_href`).
- **Scorecard.** Per symbol over the last `[study] scorecard_days` graded days: **Edge calls**, **Cautions** (each beside the published base rate) and a table of all four trades with won / lost / timed-out counts, the win rate by the model and by the live chain. One line, "No graded days yet.", when `grades` is empty.
- **Intraday calls (NEW 2026-10-20; design [`plans/2026-10-20-scalp-intraday-calls-design.md`](plans/2026-10-20-scalp-intraday-calls-design.md)).** From the view's `intraday` section: a new, frozen call every 15 minutes, 08:51 to 13:51 CT (21 slots), for the same three symbols. They lead the glance once out, and appear as the **15-minute call** card and the **confirmation block** in each symbol's section, the **Today's calls** section (the timeline), and **Intraday calls** inside the Scorecard.
  - **A latest-call card** has the symbol, the last-15-minutes move in words ("Moving up over the last 15 minutes"; a flat tape or missing bars says so and gets no call), the slot label, the headline (**Measured edge: ...** with its rate, interval and **days**, else "No measured edge — these are the usual win rates"), the agreement line, an eight-column table of the four trades (**Trade** first) (**Usual win rate**, **Chance of target**, **Rate in this bucket**, **Days (bucket / all)**, **Strikes**, **Entry**, **Underlying move**; any wall in the path to the target or stop is named under the move), one line saying the rates are over every stored day with a walk-forward edge test, and the **Dealer read** line. A call built without fresh bars for some input says which in an amber line. The "Confirmation: <word> · <n> of 4 sources" line left the page on 2026-10-22.
  - **Today's calls** has one row per published slot: the time, and per symbol the direction, the highlighted trade with its rate, base rate and days (or a dash), "Chance 47.12%" (the cell's `chance`: the named trade's, the dash when it has no reading, nothing for a flat cell or with the feature off) and any note. The usual "no measured edge" note is the dash and is not repeated. The timeline cell still carries `word`; the page no longer draws it.
  - **What moved the chance** (`_chance_block`, in the symbol's section under its 15-minute card, and again under its 08:36 card; replaces the confirmation block of 2026-10-20, `_confirmation_block` is gone; nothing for an entry with no `chance` block, i.e. a flat tape or the feature off). It heads with the `chance_lead` (when the section is another day's), the `chance_note` of the `long_with` model, a one-line `CHANCE_NOTE`, and one `kit.table` of `push_rows` (the entry's `chance.pushes`, largest push first): **Factor** in whole words (never the key: "Moving-average slope, 5-minute", "Momentum (RSI), hourly", "Room to the wall", "Options flow"...), **Reading (for the call)**, **Moved the chance** in points ("+1.20 pts"), **Days of history**, and **Starting weight** = "assumed" where the push's `assumed` is true. With no weights stored it says "The weights have not been fitted yet, so there is no chance to explain." 
  - **The intraday scorecard** is per symbol and per block (morning / midday / afternoon): **Edge calls**, **Cautions** and the long-with-the-move trade's win rate split by confirmation word, each beside its DAYS ("5 days", distinct days) and never beside a bare row count.

**The one view it reads.** `cache:options:scalp` (`VIEW = "options:scalp"`), one `bus_client.read` per repaint through `watch_view`. No other view, no engine import, no config module of the service. The payload is validated on write by `ScalpView` (see the API Reference). The intraday panels read the same view's **`intraday`** key: `{day, slot, next_slot, time_stop_min, latest, timeline}`. `day` is the ISO date the section belongs to; `slot` the latest slot published ("HH:MM"); `next_slot` the next call's time (ISO, Central; the next trading day's first slot after 13:51); `latest` maps each symbol to its full entry (the 08:36 entry's shape plus `slot`, `block`, `confirmation`, `dealer_line`, `rates_basis`, and `n_days` / `n_base_days` on each role in place of `n` / `n_base`); `timeline` is one row per slot published today, oldest first, each `{slot, symbols: {symbol: {direction, highlight, word, edge_p, edge_p_base, n_days, chance, note}}}`. Each entry (08:36 and intraday) may also carry **`chance`** (`{version, fitted_at, by_role, beats_usual, pushes}`) and each role its own `chance` (0..1 or null; see the API Reference). `chance_enabled(view)` is true when ANY entry carries the key `chance`: with none (the service's `[prob] show` off, or a payload from before the feature) no chance column, block or timeline text is drawn at all, which is how "switched off" (no key) is told from "not fitted yet" (`chance.version` null). A view without the key (older, or no slot yet today) paints no intraday panel.

**States** (`view["state"]`, with `state_line`). `call`: a call was built; no line. `waiting` (a trading day before the 08:36 CT call time — the later of the 08:35 entry and the `[slots.scalp]` slot, so a Refresh at 08:35 waits too): "Next call at 08:36 CT". `closed` (a weekend or holiday): "Market closed - next call <day> at 08:36 CT". `error` (an unexpected failure while building): "The last refresh failed - showing the last call", counted as a degrade. **The page decides "today" from the Central clock, not from the view** (`state_line(view, now)` / `call_label(view, sym, now)`, the clock injected for tests): the service publishes `waiting` / `closed` only when the 08:36 slot runs or Refresh is pressed, so overnight and over a weekend the view still holds the last trading day's `call` payload. A day that is not a trading day, or a trading day before 08:36, therefore shows the next-call line itself (via `shared.market_calendar`), whatever the stale view says; the view's `error` line is always kept, and its `waiting` / `closed` line only when published today after the call time. In all cases the **last published call stays on screen**, and every card says which day's it is (`call_label`): "Today's call, made 08:36 CT" only when the call day is today's Central date, else "Call of <date> - not today's call", so Friday's call is never read as today's on a Monday morning. A page left open past midnight repaints on the clock tick (below), not only when the view moves.

**The intraday states** (`intraday_status(section, now)`, pure, the Central clock injected). The page never trusts the section to say whether it is current:
- **Current** ("Latest call at 09:36 · next at 09:51"): the section's `day` is today's Central date and the call is inside `min(next_slot, entry_ts + frozen rules.time_stop_min)`. This is the only state drawn with the edge and caution colours.
- **Past** ("Last call at 09:36 · past"): the next slot has come on the same day and has not published. A warning line says a newer slot has passed and this is not the current reading.
- **Over** ("Last call at 09:36 · over"): the call's own trade window (its entry plus its frozen time stop) has ended, whichever of the two came first. A call that is over must not look actionable, so it, a past call and another day's call are drawn muted (every word and mark kept, no edge colour).
- **Final call of the day**: `next_slot` falls on another date, so the card heads "Final call of the day at 13:51" and, once its hour is up, "Last call at 13:51 · over · final call of the day · next: <weekday date> 08:51". The 13:51 call therefore stops reading as current at 14:50 (entry 13:50 plus its 60-minute time stop) and not the next morning.
- **Another day's** ("Calls of <date> — not today's"): the section's `day` is not today (overnight, a weekend, a holiday). The title, the card label ("Call of <date> at HH:MM — not today's call") and the confirmation block's lead line all name that day, and it is drawn muted. A section from yesterday is carried by every 08:36 publish and the nightly scorecard republish until the first slot of the next session replaces it.

**The clock repaint.** The page holds the last view and a `clock_signature(view, now)` (the 08:36 state line, the intraday status line, title, past / over flags and warning, and each card's `call_label`). A `ui.timer` every `CLOCK_TICK_SEC` (30) seconds recomputes it and repaints from the held view only when it changed, so an open tab moves a call to past or over, or rolls the day, with no new view (a stalled service included) and no table is rebuilt on a quiet tick. The timer and `_paint` itself (so the first paint too) are wrapped in `guard`, so a deleted client is a no-op.

**Refresh.** The header button (shown only where `shell.may_enqueue()`) enqueues `{"type": "scalp_refresh"}` on `cmd:options` and busies itself until the view moves. It is replay-guarded and runs on the slow lane. It is not a recompute: see the first two quirks. The handler runs the 08:36 call (`scalp_call.run`) and then `scalp_intraday_call.run_slot(bus, current_slot())`, each under the same run lock. **Intraday semantics:** a slot is made only inside its own window, from its time to its time plus `[intraday] grace_min` (5). Inside a window Refresh fills that slot's symbols that have no frozen call yet (and reuses the rest whole); outside every window (`current_slot()` is `None`) it republishes the slots today already published and makes **no new call**, so no `entry_ts` ever falls between slots. A slot missed by more than its grace is skipped, never backfilled.

**Quirks that matter.**
- **A published call is frozen.** `scalp_call.run` saves a symbol's call in `scalp.db` `calls` only after it has passed `ScalpView` and been written to the bus; a later build of the same day reuses it whole. A Refresh therefore only fills in a symbol that has no published call yet (a missing opening bar, a flat open, a build failure), and the grader reads the same frozen entry. It does **not** retry a failed 08:36 chain fetch: that symbol was published with modelled roles and `chain: null`, and is frozen like any other.
- **No new call after 09:35 CT** (entry 08:35 plus `time_stop_min`): past that the trade it would describe is over, and the 16:20 rebuild already holds the day's own outcome. A symbol with no call by then gets no roles and nothing is fetched: a morning that had a direction reads "missed the call window", while a flat open or a missing opening bar keeps its own note and inputs (the morning reads nothing after 08:35, so it leaks no outcome). The 08:36 slot and a Refresh never build side by side: `scalp_call.run` holds one lock.
- **"No measured edge" is the usual answer, not an empty state.** The stored verdict is two-sided. `highlight` is the role with an edge **above** its base rate (the highest rate of those); a role with an edge **below** its base rate is in `avoid` and is marked "Caution: measured to lose more often than usual", which is a reason to stay out and never a reason to take the other side. A row with neither mark is never styled as a recommendation, and with no highlight the headline names no role.
- **A flat open (under `open_dead_zone_pct`) or a missing opening bar** gives that symbol no direction and no roles, a note saying why, and its inputs where there are any. The other symbols are still called.
- **A failed 08:36 chain fetch** still publishes: strikes and premiums come from the model (`$VIX` / `$VXN` times `iv_scale`), `chain` is null and the row says **modelled**.
- **A win is a model's win.** The rates behind every row are from the study's modelled premiums; the live chain gives only the Entry column and the point distances (and the second win-rate column of the scorecard). Neither is a fill.
- **A half day is not graded**, and a day whose bars are not all in is graded the next evening. Grades are write-once, and each is walked under the rules frozen with its call (`rules` on the entry: target, stop, time stop, minimum premium, `iv_scale`), never the evening's config.
- **The scorecard moves the same evening.** After the nightly grading the service republishes the current view with only `scorecard` replaced (`scalp_call.republish_scorecard`); the cards above it are untouched.
- **The rates are over every stored morning.** Only whether a bucket beats its usual rate is walk-forward tested; `[study] min_samples` gates that verdict (an edge or a caution), never whether a rate is shown.
- **Intraday quirks.**
  - **Frozen the same way.** A slot's call is saved in `intraday_calls` only after the whole view validated and reached the bus; a stored (day, slot, symbol) is reused whole. What freezes is a call and a flat tape; a symbol with missing bars or a failed build is not frozen, so a Refresh inside the slot's window may still fill it.
  - **No call once its trade is over.** After a slot's entry plus `time_stop_min` a symbol gets no roles and the note "missed the call window"; nothing is fetched for it.
  - **Half days.** On a date in `config/sessions.toml [early_close] days` a slot whose entry plus the time stop passes `[early_close] time` (12:00) makes no call: each symbol reads "The market closes early today", nothing is fetched or frozen, and `next_slot` skips it (at the defaults the last call is 10:51). A slot at or after the close does not run at all (`scalp_config.intraday_slot_after_close`; at the defaults the last slot shown is 11:51).
  - **A slot of no trades still ends.** When every latest entry is flat or short of bars (no entry carries `rules`), the page ends the slot at its own entry (the slot floored to 5 minutes) plus the section's `time_stop_min` (else 60), so a final slot of flat tapes reads "over" at its hour, not all evening.
  - **Another day's timeline is muted.** The "Today's calls" table of a section that is not today's keeps every highlighted trade's words but draws them without the green (`timeline_rows(section, muted=True)`).
  - **The confirmation word is no longer drawn** (2026-10-22), nor its "n of 4 sources"; the service still computes and records it (`entry["confirmation"]`, `intraday_readings`) and the scorecard still splits by it. The dealer read measures room from the call's own `entry_spot`, not the matrix's later spot; a flow list from another day is no reading, never a quiet zero.
  - **`made_at` is the build's wall clock**; the slot's window is judged by the scheduler's tick.
  - **No hole is skipped by a slot's bar fetch.** A symbol whose latest stored 5-minute bar is from an earlier day is fetched from one bar before it, as the nightly top-up does, before today's bars are written over it.
  - **Nothing moves a rate.** The confirmation is built after every rate and price is fixed, from views the rates never read; the chance of target is attached after the verdict (`scalp_call.attach_chance`) and changes no rate, price, highlight or grade.
  - **The rates are in-sample and the counts are days.** `rates_basis` says "all stored days"; `n_days` counts distinct days, because the rows of one day share a tape.
  - **Recording is not the page.** Every slot, with or without a published call, also writes one `intraday_readings` row per symbol; the page shows none of it. Those rows are what the chance's weights learn the dealer, net-premium, flow and sentiment factors from.
  - **The chance of target (NEW 2026-10-22; design [`plans/2026-10-22-scalp-weighted-probability-design.md`](plans/2026-10-22-scalp-weighted-probability-design.md)).** A fitted, weekly-refitted chance per trade, computed in `options_svc` (`scalp_prob`, `scalp_prob_fit`, `scalp_prob_features`, `scalp_trend`) and only DRAWN here. It sits BESIDE the usual rate and replaces nothing. It is frozen with the call, so a refit (Saturday 08:00 CT, or the `scalp_prob_refit` command) never changes a call on screen; a call from before the feature has no `chance` key and shows the dash. The glance's figure is the trade the row names (the highlighted role when there is one, else `long_with`), and the "beats the usual rate on unseen days" verdict beside it is that trade's own model's. A weight is marked **assumed** while its weight still rests mostly on the starting assumption (less than half of it learned from data: the stored `data_share` under `[prob] assumed_share`, 0.5); the factors, scaling, priors and walk-forward check are in the Technical Reference. The page imports nothing of this: it reads the one view.

## `/news`

**Market News · Headlines (NEW 2026-09-26; v2 the same day; redesigned to the operator's mockup
the same evening; since 2026-11-13 the first tab of the Market News group, with [`/news/x`](#newsx))** — a
rail group under **MARKETS**, after Flow Alerts (`main.MARKET_NEWS_CHILDREN`; the
rail item lands on this tab, so the route and every old bookmark are unchanged;
the tab label is **Headlines**). Three views, each its own `watch_view` (`pages/news.py`; every
fact from the pure `pages/news_view.py`), all published by **`news_svc`** (:8216):
the **headlines** (`cache:news:feed`), the **SEC filings** (`cache:news:sec`) and the
**calendar** (`cache:news:calendar`). Two columns at `lg` — two thirds and one third
(`lg:grid-cols-3`), natural height, the page scrolls — stacking below `lg` in DOM
order: filters, headlines, then the hero, calendar and SEC cards (the calendar moved
above the SEC filings on 2026-11-15). Every region and
filter is built by **`news.build_board`**, which reads no view (each page does its
own reads and hands the payloads over) — so the public copy is the same board.
Designs + plans:
[`plans/2026-09-25-news-feed-design.md`](plans/2026-09-25-news-feed-design.md),
[`plans/2026-09-26-news-v2-design.md`](plans/2026-09-26-news-v2-design.md).

- **The filter card**: a search box (*Filter by ticker or keyword* — 300 ms debounce;
  case-insensitive, whitespace collapsed, a substring of the headline or of any
  ticker: `news_view.filter_rows(query=)`), the segmented band picker **All · High ·
  Med · Low** (a coloured dot each; a band shows **only** that band —
  `filter_rows(band=)`; an unscored row passes only All), on the private page a
  **Watchlist only** chip (`news_config.ticker_set()`: the GEX collection list +
  `[tickers] extras`), and a **SOURCES** row — one toggle chip per source in the
  current feed with its count (`news_view.source_counts`: every source a row lists
  counts it; alphabetical, so a chip does not move as stories arrive; several may be
  on; none = all; a source that leaves the feed leaves the selection). The picker and
  the chips are clickable rows, not `kit.button`s — a picker with a selected state.
- **MOST MENTIONED**: up to `TRENDING_CHIPS` (8) ticker chips with counts over
  `[trending] window_h` (6 h, `news.trending_window_h`, 6 on a junk value). ⚠
  `yahoo_ticker` items are skipped — each carries the ticker it was FETCHED for. A chip
  filters the list by its ticker; a second click clears it; the ticker in force always
  keeps a chip, so it can be cleared. Right-aligned: **N of M stories**
  (`news_view.story_count`).
- **Headline rows** (`news.draw_rows`) sit in one rounded card, **no header row**, ONE
  line each, nothing wraps: the stamp (`row["stamp"]` — Central, **24-hour**, `9:41`
  today, `Fri 16:22` within the week, `Sep 18` before) · the band word **HIGH / MED /
  LOW** (`BAND_TEXT`: rose / amber / muted; empty for an unscored row, never a guessed
  LOW; its hover is `news_view.reason_text`) · the headline, truncated, a new-tab link
  (`news_view.safe_href`; its hover the teaser) · up to `MAX_ROW_TICKERS` (2) ticker
  chips and **+N** (the rest on hover) · the first source in accent blue, right-aligned
  in a fixed `w-32` cell (every source on hover when several). The row's left border
  follows its band (`ROW_ACCENT`): **high** a rose border and a faint rose wash,
  **med** an amber border, low and unscored transparent (so every row's text starts at
  the same x). **Phone:** tickers and source go below `sm` (`max-sm:hidden`). ⚠ Never
  `hidden sm:flex`: Quasar's `.hidden` is `display:none !important`, which beats every
  `sm:` display utility. ⚠ Titles, teasers and detail lines are third-party text and
  reach the page only through `ui.label` / `ui.link`; a source-level test pins that
  the module calls `ui.html` nowhere. `PAGE_SIZE` 60, then **Show more**.
- **Impact** is computed by the service, not the page (`services/news_svc/impact.py`,
  `[impact]` in `config/news.toml`, editable in Settings → Configuration → Market news
  → Impact…): keyword tiers (each tier counts once), the best feed's points, +1 when
  two or more feeds carried it, +2 when tagged with a followed ticker, Form 4 size
  bands (+1 officer / director), and filing points by exact form (−1 for a filing on
  no followed ticker). Score ≥ `high_at` (6) is High, ≥ `med_at` (3) Med, else Low.
  A High older than `stale_after_h` (24 h) is **published as Med** with a `stale`
  reason — capped at publish, never stored capped. The pill hover reads "older news,
  so shown one level lower" — deliberately no duration, since `stale_after_h` is
  editable and the page does not read it.
- **NEXT ON THE CALENDAR** (`news.draw_next` over `news_view.next_up`): the
  earliest event or tracked data release ahead with a real **instant** (a date-only
  item cannot be counted down to), its countdown (`news_view.countdown`: *now*, *in
  45m*, *in 3h 5m*, *in 1d 19h*), its title (a Fed speaker as *Vice Chair for
  Supervision Michelle W. Bowman — discussion*), its badge and its Central date and
  time, plus HIGH for a high-impact item. Hidden until the calendar is published; a
  quiet line when nothing timed is ahead. The countdown moves on the 60 s repaint.
- **SEC filings** (`news.draw_sec_rows`): the note reads *EDGAR · newest first* — the
  view is the service's `sec_view_items` window, not a time window. Chips **All ·
  Insider buys · Offerings · Registrations** (`news_view.SEC_KINDS` / `filter_sec`,
  by `sec_kind`: Form 4 / `424B*` / `S-` or `F-` registrations). One line per filing:
  the band dot · the form badge by family (`news_view.sec_tone` → `FORM_CLASSES`:
  **FORM 4** emerald — deliberately not "F-4", a different SEC form — `424B*` rose,
  `S-1`/`F-1` amber, other registrations slate) · the symbol (hidden on a phone) · the
  filer (`sec_name`: the insider, read out of the service's title, or *Company — what
  was filed*; the full title and the teaser on hover) · a Form 4's dollar total in
  green (`sec_value`, never `$0`) · the time. A name links **only** to an `https`
  sec.gov address (`news_view.sec_href`). `SEC_PAGE_SIZE` 40, then Show more. The
  headline filters do not apply to it.
- **Economic calendar** (`news.draw_calendar` over `news_view.agenda`, *all times
  CT*): ONE agenda grouped by Central day (`MON · SEP 28`; `TODAY · …` for today),
  each row a time (24-hour; `—` for a date-only item), a badge (`BADGE_CLASSES`:
  **FOMC**, **SPEECH**, **TESTIMONY**, **EVENT** — read off the event title, the
  payload carries no kind — **DATA**, **DIVIDEND**, **IPO**), the title and a muted
  subtitle. It replaced the three tile groups but keeps all three kinds: a Fed
  speaker's name is the title and the role the subtitle (`news_view.speaker`, only for
  a known *Speech / Discussion / Testimony - <role> <name>* shape, else the title as
  it is); a dividend reads *Ex-dividend · $1.40 a share · Pays …*; an IPO its price or
  range and offer size; a DATA row *Prior x*, *Awaiting the release · Prior x* or
  *Actual x · Prior y · Released 7:30 AM CT*, one line per indicator when a tile holds
  several (CPI and Core CPI). A data tile sits at the release that made it fresh, else
  at its next release; one with no next date is listed under *DATE NOT YET PUBLISHED*.
  **No day before today (Central) is drawn** (since 2026-11-15): `agenda` drops a
  placed item whose day is past - a dividend inside the producer's lookback, a priced
  IPO, a fresh release from an earlier day - so TODAY leads the card; a kind left with
  nothing gets its `empty` sentence.
  An indicator is decided
  page-side by `indicator_state`, because it is a function of `now`: within
  `actual_fresh_h` of its release it is **released** (the new value landed — first
  seen at or after the release; a first-fill `bootstrap` value only once the watch
  window has passed; status line *Released 7:30 AM CT*, the weekday and date added
  when the release fell on an earlier Central day) or **awaiting** (*Awaiting the
  release*, Actual —); otherwise
  **upcoming** (Actual —, Prior = the latest value). No future date reads *Next date
  not yet published*, never a guess. **High-impact** is the producer's call: `news_svc/econ.py` stamps a real bool `high` on
  every row — an event whose title contains a `[calendar.events] high_impact` phrase
  (case-insensitive; shipped `FOMC statement`, `Press conference`, `- Chair`, which
  matches the Chair's own speeches and testimony and never a Vice Chair's), a data
  entry whose `[calendar.indicators.<key>] high` is true (every shipped indicator but
  jobless claims); dividends and IPOs are never high. `calendar_groups` carries it
  and `agenda` onto the row only for a real `True` (a data tile: any of its
  indicators). A high row gets an amber left border and wash (`CAL_ACCENT`) and a
  **HIGH** marker (hover *High-impact release*).
  The stale-source notes lead the card (*Dividend / IPO: Source unavailable …*), and
  a kind with nothing ahead says so at its foot.
- **Refresh** enqueues `news_refresh` on `cmd:news` — built only where
  `shell.may_enqueue()`, and the handler re-checks. The service re-checks the calendar
  (only sources whose own cadence is due — a click never forces one early) and then
  polls every feed. The button spins until the next `news:status` publish (every feed
  poll ends with one), with a `REFRESH_TIMEOUT_SEC` (240 s) backstop.
- **Repaint** is `view_watch.watch_view` per view with an async re-read, plus a
  `REPAINT_SEC` (60 s) redraw from the payloads already held (in `build_board`) —
  stamps, the countdown and the agenda age while a tab sits open, and the views
  republish only on a CONTENT change. The header's Updated stamp is the feed key's
  `:ts` side key and is not `stale`-aware.
- **Empty states**: never published (`copy.WAITING_NEWS`, shared with the Desk strip
  and the Symbol band; `SEC_WAITING`, `CAL_WAITING`), published but empty
  (`EMPTY_FEED`, `SEC_EMPTY`, `CAL_EMPTY`), filters exclude everything (`NO_MATCH`,
  `SEC_NO_MATCH`).

**The public copy** (`live.neuralstrike.co/news`, `pages/news_live.py`) is the same
`news.build_board` with `linked=False` (a ticker filters the headline list rather
than opening a dossier) and no watchlist chip; it reads `feed_public`, `sec_public`
and `calendar_public` and nothing else, and has no Refresh. Its impact is RE-SCORED
from the public row against the collection list, and its calendar dividends are cut
to the collection list — so no `[tickers] extras` name leaks.

Not built from the design: the rail badge counting unseen items (`SEEN_KEY` is written on
each visit, read by nothing yet), and a status line naming a failing feed or calendar
source — `cache:news:status` is read only to release Refresh, and
`cache:news:calendar_status` by no page at all (read it with `redis-cli`).

## `/news/x`

**X Feed (NEW 2026-11-13)** — the second tab of the Market News group
(`main.MARKET_NEWS_CHILDREN`, label **X Feed**, violet `#bb5cff`), the posts of the X
accounts the operator watches, replacing the standalone Node feed on vps2. Tier-1
`pages/xfeed.py` (the page), `pages/xfeed_parts.py` (the row, the open post, the
account line; every X string reaches the screen through `ui.label` / `ui.link`, every
URL through `news_view.safe_href`) and the pure `pages/xfeed_view.py`. Everything is
published by **`xfeed_svc`** (:8219); the page never opens a database and never calls
FxEmbed. Design and plan:
[`plans/2026-11-13-x-feed-design.md`](plans/2026-11-13-x-feed-design.md),
[`plans/2026-11-13-x-feed-plan.md`](plans/2026-11-13-x-feed-plan.md).

- **Reads** two views, each its own `watch_view`: `cache:xfeed:latest` (`{rows, tickers,
  total, limit}`: the newest `[views] latest_rows` (300) posts and gap rows across every
  active account, the top tickers, and the row cap in force) and `cache:xfeed:accounts`
  (`{accounts, counts, interval_s, page}`: the active accounts, per-account and per-group
  post counts, the poll interval and this page's tunables). Both `skip_unchanged`, no `ts`.
- **Writes** only through `cmd:xfeed`, in one place (`XFeedPage._send`), behind
  `shell.may_enqueue()`; where the process may not enqueue, no control that would send is
  drawn. Four commands, each with a fresh 32-hex `request_id`: `add_account` (`handle`,
  `group?`), `remove_account`, `set_group` (null = Ungrouped) and `query` (`group?`,
  `ungrouped?`, `account?`, `type?`, `q?`, `ticker?`, `before?`, `before_key?`, `limit`).
  There is no reply on the stream: the service writes the answer to
  `cache:xfeed:answer:<request_id>` (a TTL of `answer_ttl_s`, no event) and the page polls
  that one key every `answer_poll_s` (0.25) until it appears or `answer_timeout_s` (20)
  passes. A `query` answer carries the `limit` actually used (clamped to
  `query_limit_max`), which is how the page tells a full page from the last one.
- **Data flow**: no group, no filter and nothing older loaded: the list IS the latest
  view and repaints when its version moves. Anything else is a `query`; while the list is
  a query, a new latest re-runs it quietly. **Load older posts** (a button, and a sentinel
  that fires near the bottom) sends `query` with `before` / `before_key` from the last post
  row.
- **Layout**: two columns at `lg`, stacking below. LEFT, a collapsible filter card, folded on load (group
  tabs with counts, search where `$NVDA` searches cashtags, All / Posts / Reposts /
  Replies, one chip per account), **Most mentioned** tickers, then one line per post with
  day dividers and amber gap markers; a click opens the post under its line (full text,
  photos, a video's poster with **Play on X**, the quoted post, counts, **Open on X**).
  RIGHT, the collapsible accounts panel (add by handle or x.com link, the accounts by
  group, each group folded on load, change group, stop watching after a confirm, a link to Settings →
  Configuration where the interval is set). Times are Central (`America/Chicago`), 24-hour.
- **Status line**: *Live · checking every Ns* while the accounts view's `:ts` stamp is
  within 3 intervals (`STALE_FACTOR = 3` in `pages/xfeed_parts.py`, a page constant — not
  the poller's `recent_factor`, which is its live-post rule), **X feed service not
  answering** in red otherwise. The service republishes the views at the end of every
  cycle, so the stamp moves even when no account was due;
  a NEW post (origin `live`, under `new_highlight_s` old) has a green edge.
- **Config**: `config/xfeed.toml` (`[fxembed]`, `[poller]`, `[views]`, `[page]`, `[public]`, `[discord]`), each key
  in `webgui/config_schema.py`; the poller re-reads it every tick (`[fxembed]` needs an
  `xfeed_svc` restart: the client is built once). `interval_s` has a
  floor of 30 in code.
- **Public (2026-11-24)**: `live.neuralstrike.co/x-feed` is this page read-only
  (`pages/xfeed_live.py`, chosen by `shell.is_public()`): no filters, no Load older, no
  account controls, no Settings link, and a Headlines | X Feed strip on top
  (`pages/news_strip.py`). It reads `cache:xfeed:latest_public` and
  `cache:xfeed:accounts_public` only: the accounts `config/xfeed.toml [public]` names
  (shipped `groups = ["*"]`, every account), with no account error text.
- **Discord (2026-11-24)**: nothing on this page. `xfeed_svc/discord_feed.py` posts the
  FxEmbed link of each post this page gets (live or catch-up, never baseline, at most
  `max_age_min` old) to `routes.x_feed.discord`, once (`discord_sent` in `xfeed.db`);
  `config/xfeed.toml [discord]`, shipped off with `groups = ["*"]`.
- **Moving the standalone feed's data in**: `python tools/import_x_feed.py --source <feed.db>`
  (`--source` the old `feed.db`, opened read-only; `--target` defaults to
  `repo_paths.XFEED_DB`; it refuses a store that already has accounts unless `--force`).

## `/options/captured`

Captured Signals (Tier-1 reader of `cache:options:captured` + `…:captured_flags`; table + shared detail panel, per-row Expected Move, and the `captured_reload`/`captured_reprice`/`captured_close` commands). **Default order is newest capture first (2026-08-19)** — page-side in `sort_newest_first`, which **parses** `first_seen_ts` rather than comparing the strings, since the stored offset shifts with DST and the displayed `Opened` column is truncated to the minute; undated signals trail in service order on a stable sort. **A day footer sits under the table** (inside the table box, so the 70vh body scroll never carries it away and the reprice busy-overlay covers it): **opened today · closed today · P&L today (booked) · P&L today (open)**. The first three ride in the payload's new **`day`** block (`compute.captured_day_summary` → `signal_db.count_opened_on` + `get_outcomes_for_date`, both dated in **CT** because that is the timezone `first_seen_date` and `close_date` are written in); "opened" counts CAPTURES, so a signal taken and closed the same session appears in both counts. **The open P&L is summed PAGE-SIDE** (`open_pnl`) off the very `signals` list the table renders, so the footer can never disagree with the P&L column above it. ⚠ **It reads an em dash, not `$0.00`, while nothing is priced** — the persisted view carries no marks until a reprice runs (`signal_marks` is written only by the auto-manage cycle, and has not been written since 2026-06-17 on this box), so summing all-None to a confident zero would report a flat book where there is no reading at all; an genuinely empty book still shows a true `$0.00`, and a partially-priced one carries a hover note naming the coverage. ⚠⚠ **All three writers of `cache:options:captured` go through `handlers._publish_captured`** — `refresh_captured`, the `captured_reprice` command and `remove_closed_from_captured` — because two of them REBUILD the payload rather than editing it and so silently dropped the `day` block, a failure visible only by opening the page after one of those actions. The summary is re-read on every publish rather than carried forward, since a close changes the day's closed count as it happens. A source-level test pins the single `cache_set(CACHE_CAPTURED,` call site.

**Tracked structures (2026-10-07).** Under the signals row sits a read-only section fed by `cache:options:tracked` (`services/options_svc/tracked.view`): the Option Signals screen's structures that are not credit spreads, plus the Directional tab's rows, recorded to be measured and never traded. Three parts, all from `pages/options/tracked_view.py` (pure): the **open** table (`open_rows`, newest first), a line per close today (`closed_today_lines`), and **results by structure** (`result_rows`). The store's figures are per share and SIGNED - a debit is a negative `entry_credit`, and a position worth money has a negative cost to close - so the builders put the direction in words (*5.40 paid* / *1.35 received*, *5.60 to sell* / *1.40 to buy back*) and no cell leaves a sign to be read. **Max loss** is dollars per contract, or *Not capped* where `unbounded` is set, in which case the results row says its return on risk uses a margin estimate. A row closed `UNMARKABLE` (a calendar with no quote at its front expiry) has no result: it is counted under **Not valued** and never in the win rate. Nothing in the section selects, closes or reaches the detail panel. It repaints on the page's 2 s version poll (`seen["tracked"]`), and the header's **Refresh** republishes the view (`captured_reload` calls `publish_tracked`). The rows keep their numbers so the columns sort; the dollar and percent text is the builder's (`_pnl_text`, `_win_text`, `_r_text`) and three slots print it.

## `/options/paper`

Paper Ledger (ledger table + shared detail panel. **Live unrealized P&L** — `compute.paper_trades_view(reprice=True)` reprices OPEN ledger trades via `signal_repricer` (per-spread × qty), **market-hours gated**, on reload + the 5-min manage tick; the **P&L** column shows realized (closed) or live unrealized (open), **2-decimals + green/red colored**; **Credit/Risk** show 2-decimals; headers are **Credit / Risk / P&L** (no `$`); **newest-first** default sort; **Delete / Delete-all-closed buttons are red** (needed `color=None` so `.pt-danger` beats Quasar's `bg-primary`); the **Analyze** button pops a **descriptive dialog** (verdict + rationale + unrealized P&L / % / current price / DTE / target / breakeven + close X) — `compute.analyze_paper` enriched with `rationale` + `metrics`; row-click analyses update the detail panel silently. Detail panel: the **speedometer falls back to PoP** for paper trades (was stuck at 0 — no stored composite score) and the "Underlying" label is now **"Current price"**)

**Ledger risk caps (2026-09-15).** New trades (from Option Signals and Strategy Finder Paper buttons) are refused — nothing written — when a `shared.book_caps` rung binds against this ledger's open trades: a per-trade cap only when one is set (`config_paper.LEDGER_MAX_RISK_PER_TRADE`; ships `0` = none since 2026-11-23, was $750), 3 positions / $1,500 per symbol, 5 positions / $1,500 per sector, 5 positions per expiry across the book, and open max loss ≤ 20% of equity ($25,000 + realized P&L of closed trades — so **Delete all closed** moves it). The answer is published to **`options:paper_create`** and toasted on the sending page, not here. This ledger's open book is also published to **`options:ledger_caps`** at the end of every refresh, which the sending page's Paper dialog reads to preview every limit before the click.

**P&L by account (2026-11-13).** Under the ledger table, inside the same region, a second `kit.table` sums the rows listed under the current filter: one row per account (`paper.SUMMARY_ACCOUNTS`: My trades, Trade idea, SPY condor, Shadow idea, Vetted idea, keyed off `tag_of`, so an unknown `source` counts as the operator's own) plus a bold Total when more than one is shown. `paper.pnl_summary` is pure: Realized sums `trade_pnl` over the non-OPEN rows (EXPIRED included), Open P&L over the OPEN rows, Win rate is wins over closed rows with a realized figure. A missing figure is never a zero: an unpriced open row is counted in `unpriced`, and `pnl_summary_note` prints how many are left out. Rows hidden by `on_ledger` (`cleared_at`) are not summed.

**Vetted idea (2026-12-19).** A fifth tag, `paper.VETTED_TAG` ("Vetted idea", amber, `source == "idea_vetted"`), listed in `paper._TAGS` and in the **Shadow ideas** frame beside the Shadow idea rows (`_FRAME_OF_TAG`); `paper.SUMMARY_ACCOUNTS` gains a Vetted idea row. `/eod` and the Symbol page list `idea_vetted` among their `_MEASURED_SOURCES`, so it is a measured book and never the operator's own trade. The page reads no new view; the row is an ordinary Ledger row.

**Live P&L (2026-11-24).** A third version watch on `options:paper_live` (`services/options_svc/ledger_live.py`, every `[live_marks] interval_sec` = 3 s in the regular session) overlays each OPEN row's `unrealized_pnl` (`paper.live_marks` / `apply_live`, copies, never the cached rows) and repaints the table and the P&L summary from the rows already held (`_paint(live_only=True)`: no Ledger read, and the detail panel is NOT rebuilt, or whatever is open in it would close every 3 s). The count line ends *open P&L live from the option stream* while marks arrive. An empty view leaves the Ledger view's own figures. The same pass closes the operator's own rows on their rules ([design](plans/2026-11-24-ledger-live-marks-design.md)).

**Trade-idea rows (2026-10-20).** The hourly idea is booked here as an OPEN row with `source == "trade_idea"` (`services/options_svc/idea_ledger.py`; `pages/options/paper.is_idea` reads the same one column) and wears an amber **Trade idea** tag beside the symbol. A `kit` toggle above the table filters **All / My trades / Trade ideas** (this tab's choice, not a setting); the count line counts what is on screen. An idea row is exempt from the risk caps, the equity and the hourly manage / expiry passes; the idea cycle (`scheduler.idea_marks_due` → `handlers.run_idea_marks_and_publish`, every `[idea_trades] mark_interval_min` = 5 minutes in the regular session) marks it from real option quotes and closes it at its stop, target or expiry. An OPEN idea row's P&L cell shows its recorded mark at any hour (no chain fetch; `idea_ledger.show_mark`). **Close selected** books a `MANUAL` exit (`idea_ledger.manual_close`). **Delete all closed** (`paper_trader.delete_closed_trades`) does not delete closed idea rows: it stamps them `cleared_at` (2026-10-28, a `CLEARED` event) and the page's `on_ledger` hides them, while `cache:options:paper_trades` still carries them for the weekly review and `/eod`; its confirm says so; the per-row **Delete** confirm says the row also drops out of the weekly review (`DELETE_IDEA_BODY`).

## `/options/shares`

**Shares — the paper account's equity inventory (NEW 2026-09-05).** In the Options group's *track* phase beside the two book views (`OPTIONS_CHILDREN`, tab colour periwinkle `#7c6ff0`). **A second READER of `cache:options:paper_account`, not a second book** — the lots ride the account view `/options/portfolio` already reads, so one database has one publish cadence and a lot cannot exist on one screen and not the other. A separate cache view would have been two cadences over one store. Tier 1 cannot open the store itself, so `compute.paper_account_view` carrying `lots` is the only way `equity_lots` reaches a page at all. Republished on every paper-account refresh — the hourly entry/manage cycle and every manual paper action.

**Where the rows come from:** put assignment. A cash-secured put that settles **strictly below** its strike is converted by `paper_engine._assign_shares` into 100 shares per contract at the strike, and the lot is inserted at `cost_basis = strike`. The put itself is opened from the **Income** board (`income_open` → `compute.open_income_position`), which is the only production path into a lot. Read-only — lots are created and closed by the engine's settlement pass, so there is nothing to press.

**Where they GO: a covered call finishing STRICTLY above its strike** (`paper_engine.is_called_away`, the exact mirror of `is_assignment`'s strict `<` — a call settling *at* its strike is worth nothing and is abandoned, so relaxing to `>=` would deliver stock for a contract that expired worthless). `_call_away_shares` closes the lot at the **strike** via `close_equity_lot(exit_reason="called_away")`, and there is no other exit: **selling a lot by hand is not built.** ⚠ **The cash moves in TWO pieces and only their sum is `strike × shares`** — `credit_cash(cost_basis × shares)` returns the conversion (the mirror of the `debit_cash` that bought it) and `realize_pnl` carries the gain, because `realize_pnl` moves cash as well as booking P&L. Crediting the full `strike × shares` and *then* booking the lot's P&L credits the gain twice, and the lot, the exit price and the share count all still read correctly — only the balance is wrong. That is the disposal-side mirror of the double *release* the assignment path is guarded against, and the assertion that catches either is `cash + reserved + equity_at_cost == start + realized_pnl` (`options-scanner/tests/test_called_away.py::test_the_full_wheel_turns`, which drives the whole loop end to end: CSP → assigned → call written → called away). ⚠ The lot is resolved by **symbol + an exact share match** (`lot_for_call_away`, oldest first) rather than by a stored link — `close_equity_lot` disposes whole, so an inexact match is not a lot this can close, and the open path enforces the same equality so the exact lot is there by construction. With no match the option still settles and the lot is **left alone with a WARNING**, never guessed at. ⚠ `_position_legs` needs its `is_covered_call` branch: the fallback below it reads a call-side strike as an iron condor, and a covered call stores its strike in exactly that field, so without the branch a one-leg position is charged **four** legs of commission.

**Columns:** Symbol · Shares · Cost basis $/share · Cost $ · **Mark (not tracked)** · Unrealized $ · How acquired · Held since · Covering call. Not re-sorted page-side: `fetch_open_lots` returns oldest first, which is the order the lots were acquired and the order a holding period reads in; the headers stay click-sortable. `Held since` keeps a full ISO date rather than the `MM/DD` the option tables use — a share lot has no expiry and can sit for years, where a bare month/day is genuinely ambiguous. Dollars use thousands separators rather than `fmt.fixed`, since a lot's cost runs to five and six figures.

**⚠ THE LIMITATION: there is no live equity mark, and the column header names the reason.** Nothing in this application re-prices a bare share — the account snapshot carries cash, reserved buying power and the OPTION book's unrealized, and nothing in it prices stock — so **Mark** and **Unrealized** render an em-dash on **every** row today, and the unrealized cell's tone is the neutral member of its fixed three-class palette. Rendering cost basis in the Mark column, or a `0.00` unrealized, would fabricate exactly the reading the page is opened for. `lot_rows` **does** read a `mark` off a lot if one is ever attached upstream, so filling those columns later is a service change with no page edit.

**⚠ Coverage is recorded per SYMBOL, not per lot.** The paper book stores no link from a covered call back to the lot it was written against, so `covering_call` matches on symbol and **the same open call is shown against every lot of that symbol**. With two lots of one name and one call written, the screen cannot say which hundred shares are covered — because the book does not. Showing it on all of them is the honest rendering of what is stored; hiding it on all but one would imply those shares are uncovered. ⚠ Matching on symbol **alone** is the trap the other way: an open call **credit spread** on the same symbol is not a call written against the shares, and reporting it as one would tell a reader the position is covered while the shares are still naked to the upside — which is the single reading this column exists to give. Hence `COVERED_CALL_STRATEGIES`, restated Tier-1-side rather than imported (no engine or service import). ⚠ The same word `"COVERED_CALL"` now lives in **three** tiers as **two different fields** — a scan-row `type` (`compute.COVERED_CALL_TYPE`) and a paper-position `strategy` (`paper_engine`'s and this page's `COVERED_CALL_STRATEGIES`) — and they are a real mirror rather than a coincidence only because `open_income_position` stores the row's type as the position's strategy. A drift there does not merely mislabel a column: it produces a covered call the settlement branch cannot recognise, which is a lot that can never leave the book. `shared/tests/test_cross_tier_mirrors.py` pins all three (this file previously *claimed* to be "pinned by a test on both sides" when no such test existed). `covering_text` renders `210c 10/16`, reading the call strike from `call_short` **first** (a row naming the call side explicitly is the field to believe), with `×N` only when N > 1 — a single contract is the default, so stamping `×1` everywhere would hide the case that matters. A call with neither field readable renders **"Call open"** rather than a dash, since a dash would report the shares as uncovered.

**`How acquired` is provenance, and it is not decoration.** *Assigned* (`source='assignment'`) means a short put was exercised, so the cost basis is the strike that was sold and not what the stock was worth on arrival; *Bought* (`'manual'`) means it was entered by hand. Anything else — **including an absent source** — is a dash: defaulting an unknown provenance to "Bought" would assert a fact the row does not carry.

**The status line has FIVE states, four of which are empty tables**, and they are four different facts: a cold feed (`copy.WAITING_OPTIONS`), an account never opened (`has_account is False`), a payload written before the inventory field existed (`"lots" not in payload` — absent is **not** empty, and reading it as zero is the number-nobody-read this app refuses to print), and a book that genuinely holds no stock. Wording any of them with the shared cold-feed sentence would report a healthy account as an outage. The populated line sums only what reads — a lot with an unreadable share count is left out of the totals rather than counted as zero, and the lot count still shows it.

**Two invariants from the store side worth knowing before editing this page.** `equity_lots` never holds reserved buying power — a lot is cash already **converted into shares** — because `reconcile_buying_power` recomputes `buying_power_reserved` from the OPEN `paper_positions` sum alone and would silently zero anything else. And `session_start_equity` now includes `Σ(open lots: shares × cost_basis)`, at cost only; share unrealized stays out, matching how options are treated.

## `/options/calculator`

**Every expiration, strikes on demand (2026-09-12, same day).** The page sends `calc_load` with `lazy: true` and `expiries` (a restored/handed-off expiry, pending and on-screen leg expiries, the selected pill); the payload gains `expirations` (every listed expiry, from Schwab `/expirationchain` via the proxy's `/passthrough`) while `chain` holds only the nearest two plus those. A pill whose strikes are not loaded enqueues `calc_load_expiry` and parks the move in `state["pending_move"]`; the merged payload arrives marked `added` and `_merge_chain` moves the legs WITHOUT re-seeding (or, on `failed`, reverts the pill and says so). `panel.set_chain(…, expirations=…)` draws every pill; `panel.is_loaded(expiry)` answers "have its strikes arrived". Rescue's ad-hoc `calc_load` sends no `lazy` and keeps the old today..+60 fetch. Measured before building: the list 0.2 s, one `$SPX` expiry 0.6 s, TSLA's whole chain 4.3 s / 5.6 MB — and `$SPX`'s 60-day fetch failed outright at the proxy.

**The entry panel (2026-09-12) supersedes the layout described in the next paragraph.** The page is now the shared `pages/options/entry_panel.py` across the top — ticker (Enter / tab-out loads; REFRESH re-pulls), strategy picker, an **expiry strip** of pills (clicking one = `editor.apply_expiry` + `refill_prices`), and the **chain grid** — the COMPLETE chain for the selected expiry (`chain_grid.chain_grid_rows` with no window) rendered as ONE `ui.html` block by `chain_grid.grid_body_html`, whose Bid/Ask cells carry `data-pick`/`data-side`/`data-strike` for a single delegated click listener (`entry_panel._PICK_JS` → `pick_from_args`), the at-the-money row `data-atm` for `entry_panel.center_js`, which scrolls ONLY the body to it after every paint; default columns Delta · OI · Volume · Bid · Ask on the call side, mirrored on the puts BESIDE the leg editor's new **`layout="table"`** — then a collapsed **PRICING ASSUMPTIONS** row (Price, IV %, Rate %, IV Δ %, Contracts, Strikes — the same widgets under the same names), then the metric cards and P&L matrix at full width. **There is no action grid**: LOAD CHAIN, IV UPDATE, FETCH PREMIUMS and CALCULATE are gone. A landed chain lays the template on `panel.selected_expiry()` (`apply_template(near=…)`), prices every leg (`_price_for` → `extract_premium`, a share leg → spot while unset), and runs `fetch_iv` silently; every edit pokes `entry.Debounce(RECALC_DELAY_SEC=0.3)` and the 0.1 s `_recalc_tick` timer enqueues `calc_compute`. A grid click → `entry.leg_from_pick` → `editor.place_pick`, which MOVES the leg on the same side and type (`entry.pick_target`; nearest strike among several) and adds one only when none matches, ⚠ **priced at the row's price source — the MARK for a new row** (the column decides only long/short). Each leg row has a **Bid / Mark / Ask** dropdown (`_price_source`, private, stripped by `normalize_legs`; `_price_for(leg, source)` → `chain_grid.extract_price`) and a strike DROPDOWN (`strike_choices`; not `with_input` — Quasar's 50px filter-box min-width sat under the ‹ button) since 2026-09-12. A typed price sets the leg's private `_manual_premium` flag and survives strike/expiry/type changes until its ↺. The expiry that used to be `expiry_sel` is the panel's; a restored or handed-off expiry rides `state["pending_expiry"]` into `panel.set_chain`. Chain-grid columns persist in `app_settings` `chain_grid_columns` (`chain_grid.parse_columns` always keeps Bid and Ask). The chain readers (`extract_premium`, `extract_delta`, `leg_delta`, `chain_expiries`, …) moved to `pages/options/chain_grid.py`; `calculator` re-exports them by name. ⚠ Every one of them matches the chain's **exact** strike (1e-6 for float noise) since 2026-09-17: the old "within 0.51" tolerance swallowed a half-strike ladder — on UBER's 09-18 expiry, which lists 72.0 and 72.5, a 72.5 leg was priced, Greeked and IV-implied off 72.0 (mark 0.19 against its own 0.13). A strike the expiry does not list is an em-dash, never the neighbour's number. `cache:options:calc_chain` now carries ten fields per contract (adds gamma, theta, vega, openInterest, totalVolume). Design + plan: `docs/plans/2026-09-12-calc-sim-entry-panel-{design,plan}.md`.

Calculator (**rebuilt 2026-08-19 to a three-step screen** — ① STRATEGY and ③ LEGS fill a **fixed 424 px input column** with the four-button action grid under them; ② SYMBOL, **six metric cards** and the **P&L matrix** fill the results column beside it. The palette is the page-scoped **`[calc]`** language — scope hook **`.calc-v3`**, a near-black ground with cyan/green/amber and JetBrains Mono, deliberately NOT the app-wide `.calc-v2` navy the Simulator and Trade wear (`build_calc_tokens`/`build_calc_css`/`CALC_KEYFRAMES_CSS`/`build_calc_font_head_html`; the mono `<link>` is added per-client inside `render()`, so no other route requests it). **Tier-1 reader, and the redesign needed NO Tier-2 change**: it still enqueues `calc_load` / `calc_compute` / `calc_iv` on `cmd:options` and version-polls `cache:options:calc_chain` / `:calc_result` / `:calc_iv` at 1 s each (the ~7000-contract chain payload is read OFF the loop via `run.io_bound` behind an in-flight guard; IV and Fetch premiums run the pure chain-extractors LOCALLY on the cached chain and enqueue nothing). Every readout the design added is derived page-side by a PURE function over what the service already caches. **The matrix `%` column changed meaning, and now NAMES ITS OWN BASIS in the heading** (`matrix_basis`, resolved ONCE per render so the cells and the heading above them cannot come from different decisions): **`% MAX`** — a share of the summary's `max_profit` — when that is a usable denominator (finite, > 0, and not the uncapped sentinel) **and the legs are not net-long-call**; else **`% COST`**, a share of the debit paid, when `entry_credit` is negative so that `-entry_credit` > 0 — the same figure the ENTRY DEBIT card shows, so column and card agree by construction; else a bare **`%`** over em-dash cells: no basis, no claim. It was a share of *premium received* (`calc_spread_pnl`'s `pnl_pct`, which the service still emits and the page now ignores); for a credit structure `% MAX` is numerically identical, since `max_profit` IS the entry credit. ⚠ on the generic NUMERIC path (debit verticals, butterflies, calendars) `max_profit` is `max(pnl)` over the SERVICE's own price grid rather than a closed-form cap, so widening that grid can move the denominator; the analytic paths (PCS/CCS/IC + the four singles) return a true cap and don't drift. **Where that grid edge is not merely imprecise but WRONG — a net-long-call structure, whose profit has no cap at all — the LEGS override the summary** (`profit_uncapped_above`, i.e. `net_call_quantity(legs) > 0`; the mirror of the net-SHORT-call test `max_loss_estimate` already uses for unbounded LOSS): MAX RETURN renders `Unlimited` and the matrix falls back to `% COST`, whichever routing produced the summary. Without it, nudging one strike re-routes `LONG_CALL`→`CUSTOM` and the SAME position swaps from `Unlimited` / `% COST` to `$32,780 at 30d expiry` / `% MAX` against a fabricated denominator propagated down every cell (measured, SPY 668 / 670C @ 4.20 / 30 DTE). Cell text clamps at **±999%**, and the tint scales against **each side's own** grid extreme — one shared scale would wash out the profit zone of every credit structure. **Per-leg DELTA** now shows in the leg card, read from the chain's OWN `delta` field (`extract_delta` — the field `flow_alerts` reads, so it is market delta, not a second pricing model living in Tier 1) and sign-flipped for a short leg (`position_delta`); it is **PER CONTRACT, deliberately not multiplied by qty**, so it compares directly with a broker's chain. ⚠ it renders an **em-dash, never `0.00`**, when there is no reading — no chain, no strike, a strike the chain does not carry, or a value outside `[-1, 1]`, which is Schwab's **`-999.0` missing-greek sentinel**; index chains read hollow outside regular hours, so that is the ordinary case rather than the edge one (a genuine far-OTM `0.0` IS kept). ⚠ it reads the leg's OWN expiry with **no cross-expiry fallback** (`leg_delta`): `extract_delta` returns `None` both for "no such contract" and for "the sentinel is present", and `_find_contract` answers with the FIRST expiry in dict order carrying that strike, so a fallback would paint a December leg's cell from an August contract — and it could never help anyway, since `leg_editor._render` coerces every leg's expiry into `expiries_for()` before the body reads it. **The ③ LEGS frame's chip row carries a live strip** — leg count · `NET` · `MAX LOSS` (`leg_strip_facts`, abbreviated K/M past 100k because the frame is 424 px wide and a naked put on $NDX runs to millions). ⚠ both figures read as em-dashes in ordinary use and must: `net_premium` is `None` while ANY leg is unpriced (which is every fresh template — `build_default_legs` sets `premium: None` — until Fetch premiums runs), and `max_loss_estimate` is `None` when the loss is unbounded (a net SHORT call quantity) or undecidable (a short leg outliving a long one, which its single-date model cannot see). Max loss is otherwise EXACT rather than a width heuristic: the expiration payoff is piecewise-linear with corners only at the strikes, so evaluating `net_premium` + intrinsic over `{0} ∪ strikes` finds the true minimum — an iron condor risks ONE side, a 1-2-1 butterfly needs no case of its own, and a lone short put reads its real `strike × 100 − credit`. **The six metric cards** (`metric_cards` — always six, so the grid never reflows between renders) are, in order: **ENTRY CREDIT/DEBIT** (the sign picks the label; the sub-line is contracts × legs — the **smallest** leg qty, because `_scale_leg_qty` takes the Contracts field onto the legs by multiplying the whole set and every template's smallest leg is 1, so the minimum reads that field back exactly where the maximum called a 1-2-1 butterfly "2 contracts"; and it is the only place position size is stated) · **MAX RISK** · **MAX RETURN** · **RETURN ON RISK** (with a per-day figure dated off `max_dte_from_legs`, since the payload carries no horizon of its own; `max(dte, 1)` so 0-DTE is not a division by zero) · **BREAKEVEN(S)** (with the first crossing's % from spot) · **PROB OF PROFIT** (lognormal, risk-neutral drift — naming the model is what stops it reading as a forecast). **Every card degrades to an em-dash rather than to a zero**, and **`Unlimited`** is rendered wherever the service returns its uncapped `999999` sentinel — a long call's max return, a naked call's max risk — never `$999,999`; RETURN ON RISK reads an em-dash when either side is uncapped, since the service sends `0.0` there and that would read as a measured zero return — **and equally when `max_loss` is `0.0`**, the engine's own third condition (`max_loss in (0, UNLIMITED) or max_profit == UNLIMITED`). **MAX RISK em-dashes that zero too**: out of the numeric path a `0.0` max loss means the price grid never reached the loss, not that there is none — measured, a far-OTM short put returned `max_loss 0.0` while the ③ LEGS strip, which solves the payoff exactly, read $29,965 for the same legs, and `$0` in red under "worst case at expiry" is the most dangerous figure this page could print. **Loading a DIFFERENT symbol now drops the on-screen result**, so the cards and matrix fall back to the placeholder instead of standing under a pill announcing another symbol; **reloading the SAME symbol keeps them**, which is what the restore-on-navigation path does on every return visit. The screen has TWO waits and names which one it is at ONE decision point (`chain_status_facts` → `results_panel_facts`): **AWAITING CHAIN** vs **AWAITING CALCULATION** behind a dashed panel, with the title-bar pill (`AWAITING SYMBOL` / `LOADING CHAIN` / `CHAIN LOADED · SYM`), the ②/③ frame accents and the scan bar all following the same facts — an EMPTY chain dict is `idle`, not `ready`. ① STRATEGY carries **tag chips + a one-line thesis** for all **18** templates (`strategies.strategy_tags` / `strategy_blurb`); the leg-count chip is DERIVED from `STRATEGY_TEMPLATES` so it cannot disagree with the legs built, and only the FIRST chip is coloured — by cash-flow direction alone (`tag_tone`), since colouring "BULLISH" green would read as an opinion the page has not formed. Legs are the shared `leg_editor` in **`layout="card"`** with the `[calc]` palette injected as `tokens`, a **`min_legs=1`** floor and a **RESET TO TEMPLATE** button beside ADD LEG (a two-leg floor would put the four genuine single-leg templates out of reach by hand; the mock's floor of two is an artifact of its own leg-padding). **The top-level Expiry was KEPT against the mock**, which has per-leg expiry only: it drives `calc_compute`'s `expiry` argument and `leg_editor.apply_expiry`'s propagation onto every leg, so dropping it would delete working behaviour to match a mockup that never had to call a service — it moved into the ② SYMBOL readout row. **Unchanged by the redesign:** grid rows = **±N real chain strikes around spot** via **Strikes** (default 24; `strikes_window`→`price_rows`); **intraday time-to-expiry**, so the first column is **"Now"** (mark-to-market, priced at calendar hours-to-4pm-ET /365) and the last is **"Exp"** (expiration payoff) — the fix that made 0DTE readable at all; **IV UPDATE** implying IV ThinkorSwim-style from the traded contract's mark via a `calc_iv` command (falling back to ATM chain `volatility` pre-strike-pick); per-leg expiry so **calendars** price each leg at its own T; **full UI-state persistence across navigation** plus auto-refresh on return (`page_state.py`); the **Symbol** field loading on tab-out (`focusout`) / Enter, deduped via `inputs.should_load`, behind the centered full-screen wait overlay (`overlay.py`, `LOAD_TIMEOUT_SEC=30 s` backstop); and **Send-to-Calculator / Copy-from-Simulator stashing legs as `pending_legs`** so they apply only once the chain has landed — applying them first wipes every strike through the editor's strike-coercion, which is exactly the "legs don't transfer" bug. The matrix itself is ONE raw `ui.html` fragment carrying inline `style=` — a few hundred cells built with `.classes()` would be a few hundred Vue elements — which is the documented out-of-scope case for the Tailwind-first rule; it is sticky-headed and sticky-price-columned, and **auto-scrolls the amber spot row into view** 0.12 s after paint — and marks NO row when `spot` degrades to `0.0` (the nearest row to zero is the LOWEST price on the ladder, which the amber rule would otherwise present as today's price). Its green/red heat ramp is a data-driven cell map and so is deliberately NOT in `config/theme.toml`, living beside the renderer instead)

## `/options/swing`

**Rate my trade (2026-09-16).** A **RATE MY TRADE** button beside EXPECTED MOVE (enabled once `_has_contracts(chain)` and `leg_editor.legs_ready(legs)`) enqueues `calc_rate` `{request_id, symbol, structure: sim_view.template_for(legs) or "CUSTOM", legs}` and opens a `ui.dialog` built at the page's ROOT (NiceGUI 3 mounts a dialog in the client layout, and one built from a cleared slot deletes itself). `options_svc.rate_trade.rate` turns the legs into a Strategy Finder row off the cached `calc_chain` (`finder_legs`: chain quotes/Greeks, the page's `premium` as the mark, quantities reduced to the structure's ratio; `CALC_TO_SCORER` maps each template to the Finder's type/family/label/bias, pinned against `STRATEGY_TEMPLATES` by `shared/tests/test_cross_tier_mirrors.py`), scores it with `score_all` WITHOUT `_passes_swing_cut` or the vol-gate drop (`vol_gate_blocks` carried instead), stamps it with `stamp_candidate(trade_type="SWING")`, and always writes `cache:options:calc_rating` `{request_id, symbol, legs, row, error}`. `_poll_rating` paints only a payload whose `request_id` matches (`rate_trade.request_matches`), reads `checks_feed.read_context` off the loop, and derives BUY / CAUTION / PASS with the PURE `webgui/pages/options/rate_trade.verdict_word` (Strong/Good + Clear → BUY; + cautions or muted → CAUTION; Marginal + Clear → CAUTION; everything else, and any Blocked, → PASS) over the shared detail panel (`detail.render(width=440)`, `detail_signal(row)`, `checklist_candidate(row, True)`). No answer in `LOAD_TIMEOUT_SEC` → a sentence; a click while one is pending does nothing. ~1–4 Schwab calls per click. Design + plan: `docs/plans/2026-09-16-calc-rate-my-trade-{design,plan}.md`.

**A large chain asks first (2026-09-14, same day).** Operator request: "for SPX (and other large chains) don't load the complete chain, give me option what to load." Live whole-chain scans (range *All*, ~12:30 CT): NVDA 25 expirations 13.5 s / 139 rows · SPY 34 → 25.7–27.4 s / 162–167 · `$SPX` 56 → 40.1 s / 69, none failed, the per-type 25 never binding — and `cmd:options` runs one command at a time, so a `$SPX` scan held up Calculator/Simulator loads whose overlay gives up at 30 s. **Service:** `swing_scan(..., expiry_choice=None, ask_if_large=False)`, `ask_if_large=True` from the Finder's handler only (the Income Window never asks). The expiration list is read once (`option_expiration_rows` → `parse_expiration_rows` → `(date, expirationType, dte)`, DTE = Schwab's `daysToExpiration`, the chain keys' own number, falling back to the calendar difference when that field is unusable or more than a day off it — degrade `options.expiration_dte`), and `_plan_fetch` counts the rows inside `dte_min`..`dte_max`. More than `LARGE_CHAIN_EXPIRIES` (30) with no choice → `needs_choice: True`, `expiration_count`, `choices` (`choice_summary`: `[{key, label, count, est_seconds}]` over `EXPIRY_CHOICES` `next_30` DTE ≤ 30 · `next_90` DTE ≤ 90 · `monthly` type `S` · `all`, `est_seconds` = count × `SCAN_SEC_PER_EXPIRY` 0.75 rounded half up) and **no chain fetch**. With a choice: `fetch_scan_chain(rows=, dates=)` fetches those dates (runs consecutive in the listing, ≤ 8 each — a monthly with weeklies listed between it and the next is its own run, far-dated monthlies that are neighbours in the listing share one) plus, when the choice omits it, the expiry the whole scan's `extract_atm_iv` would read (`_iv_reference_date`; degrade `options.scan_iv_reference` if it fails to load), and the chain is sliced back to the chosen dates after `run_iv_analysis`, so IV / Vol Rank / expected move are the whole chain's while calendars pair only inside the choice. `expiries_failed` is recounted over the CHOSEN dates only; none loaded → `chain_missing`; a choice empty in range → `no_expiries_in_range` with `expirations_scanned` 0. A choice on ≤ 30 expirations is ignored (`expiry_choice: null`); an unknown one raises `ValueError` → the handler's `error` answer. Payload adds `needs_choice`, `expiration_count`, `expirations_scanned`, `choices`, `expiry_choice`. **Page:** `fv.chooser_facts` → one `CARD` in `picks_grid` (*$SPX lists 56 expirations in this range.* / *Choose what to scan:* / buttons *Next 30 days · 23 · ~17 s*, disabled at count 0; an unread count or estimate is dropped, never 0; no symbol or no known key → no chooser, and the summary and empty lines fall through to their ordinary text); chips cleared; `summary_facts` counts *56 expirations — choose what to scan*; `no_data_label` *Choose which expirations to scan for $SPX.* A pick (`_on_pick`) scans the CARD's symbol (writing it into the box and `inputs.mark_symbol_loaded` so the tab-out dedupe agrees) and stores `state["choice_by_symbol"][SYMBOL]` — page state, never persisted — which `_request_scan` sends as `expiry_choice` (the key is omitted, not null, when there is no pick). A scan with a choice applied ends the count line *Scanned 19 of 56 expirations · Monthlies only* (`can_change`) beside a **Change** link (`CHANGE_LINK`) that repaints the chooser from the answer's `choices` without scanning. A remembered pick holding nothing in the new range reads *Next 30 days holds no expirations in this range for $SPX — use Change to pick another.* (the Change clause only when Change is drawn). The stale guard is `swing.answers_request`: `payload_answers_scan` plus an EXACT `expiry_choice` match against the echoed params, so the plain scan that asked cannot paint over the pick after it. The scan-timeout `ui.timer` is mounted in `list_box` (never cleared): a pick's sender slot is the cleared chooser, where the timer would be deleted and never fire. The DTE boxes are `DTE_BOX` `w-24` (`w-20` clipped *no limit*). Design + plan: `docs/plans/2026-09-14-strategy-finder-large-chain-chooser-{design,plan}.md`.

**Whole chain, every expiry (2026-09-14).** Operator request: remove the 120-day restriction and consider the full chain. Three service keywords on `compute.swing_scan`, all passed by the Finder's handler alone (the Income Window passes none): **`every_expiry=True`** (`_build_every_expiry` — each single-expiry builder runs once per listed expiry in the window on the chain sliced to it with `dte_min = dte_max = d`, so no builder changed; calendars take each expiry ≥ `_MIN_FRONT_DTE` as the front over a slice of it plus the expiries ≥ `_CAL_MIN_GAP` later, keeping only rows fronted there; credit spreads stay one `screen_spreads` pass; iron condors pair per expiry), **`earnings_mode="flag"`** (`screen_spreads` gets no date; every row the drop would remove — `earnings_gate_applies` + `check_earnings_conflict` against the LATEST leg expiry — is kept and stamped `spans_earnings: True` + `earnings_date`) and **`per_type_limit=FINDER_PER_TYPE_LIMIT` (25)** (after the quality cut, the best 25 of each `type` by `composite_score`; the rest counted as `not_shown`; ids and payoff curves built after). **Every `swing_scan` caller** fetches through `compute.fetch_scan_chain` — the expiration list, then runs of ≤ `SCAN_RUN_EXPIRIES` (8) consecutive listed expiries from TODAY to today + `dte_max` + 2 (all when `dte_max` is `None`), ≤ `SCAN_FETCH_WORKERS` (4) at a time, raw expiry maps merged; a run that returns no expiry adds its EXPIRIES to `expiries_failed`, and no expiration list falls back to the single fetch with `expiries_failed = None`. The quote is read BEFORE the chain so `spot` survives a missing chain; a missing chain or a Schwab `status: "FAILED"` body (a mistyped symbol) returns early with `chain_missing`, or `no_expiries_in_range` when the list loaded with nothing in range. **The handler always answers**: a raising scan is `_degrade.degraded("options.swing_scan")` and publishes `signals: []` with `error` = the exception's CLASS name (readers test truthiness; the traceback is in the log). Payload adds `not_shown`, `spot`, `chain_missing`, `no_expiries_in_range`, `expiries_failed` and `error?`; args accept `dte_max: null` (a MISSING key still takes the handler default — `dte_min` 5, `dte_max` 30, each separately; the page always sends both). **Page:** presets *1–2 wk* 7–14 · *2–6 wk* 14–42 · *1–3 mo* 30–90 · *3–12 mo* 90–365 · *1 yr+* 365–none · **All** 0–none (default; `DEFAULT_DTE`), a blank DTE max (placeholder *no limit*) sends `dte_max: null` and a blank DTE min sends 0 (`scan_params`); `scan_controls_from` restores an explicit `null` max, while a missing one falls back as a bad pair. `summary_facts` always has a price (`_spot`: the payload's `spot`, else the first row's `underlying_price`; `PRICE_UNAVAILABLE` "Price unavailable" otherwise), adds *N lower-scoring ideas not shown* and *N expirations could not be loaded* (None adds nothing), and reads **Scan failed** for an `error` answer. `no_data_label` precedence: error (*The scan for SPY failed. Check System Status and scan again.*) · `chain_missing` · `no_expiries_in_range` · quality cut · too cheap · nothing built, each naming *SYMBOL at $price* (the *at $price* dropped when no price was read; the error sentence names the symbol only; `no_expiries_in_range` looks from today to `dte_max` + 2 and ignores `dte_min`). `earnings_text` renders *Earnings Nov 19* (year added when it differs from today's) as a `BADGE_WARN` pill on the card and an interpolated (never `v-html`) tag in the Strategy cell. **Waiting:** the spinner (`build_busy`, `elapsed_label` → `scan_timeout_text`, *Scanning SPY… 12 s*) and placeholders stay until `payload_answers_scan` — no longer the shared 30 s backstop; `SCAN_TIMEOUT_SEC = 180` is the one ceiling (the spinner's own deadline sits 5 s past it so `_scan_timed_out` alone ends a wait and shows `SCAN_SLOW`). **Paging:** the list is server-side paged, `PAGE_SIZE = 50` — `page_of` sorts the WHOLE row set on the column's numeric twin then slices, `rowsNumber` puts Quasar in server mode, `request` events repaint one page, and payoff shapes are built per page (`list_rows` / `with_shapes`); a new list starts on page 1 in the last sort, and `_table_batch` makes a paint one table update. Measured on a synthetic 510-row answer: ~1.96 MB of rows (~1.4 MB of it payoff SVG) against ~190 KB per 50-row page. Design + plan: `docs/plans/2026-09-14-strategy-finder-whole-chain-{design,plan}.md`.

**Redesigned 2026-09-13 — top picks, a slim list, chips and presets.** Top to bottom: a **scan bar** (Symbol + Scan — the box starts on the cached result's symbol (`swing.initial_symbol`, `SPY` when nothing is cached), read before the bar is built because `bind_symbol_load` seeds its tab-out dedup from the box's value at bind time, and the Expiry / Risk style / Advanced fields start on that result's echoed `params` via `finder_view.scan_controls_from`, each group falling back to the page default as a group; **Expiry** presets `finder_view.EXPIRY_PRESETS` *1–2 wk* 7–14 · *2–6 wk* 14–42 · *1–3 mo* 30–90 · *3–12 mo* 90–365 · *1 yr+* 365–no limit · *All* 0–no limit (since 2026-09-14; the redesign shipped *Any* 0–120) beside DTE min/max — editing a box clears the preset via `expiry_preset_for`; **Risk style** `RISK_STYLES` *Conservative* 0.05–0.10 · *Balanced* 0.10–0.20 (default, = the pre-redesign band, so the default scan did not move) · *Aggressive* 0.20–0.30, writing all four band fields, with a read-only *Custom* marker when the Advanced fields match no style — `risk_style_for`, never a selectable option; the **Advanced — delta bands and credit floor** expander keeps the raw fields; no control rescans), a **summary strip** (`summary_facts`: symbol, price, direction / conviction / volatility pills, **Vol Rank** — moved out of the table, one value per scan — and the count line *N ideas · K below the quality bar · J where premium is too cheap to sell · M lower-scoring ideas not shown · F expirations could not be loaded*, `filtered_out` and `vol_filtered` kept as two sentences), **strategy chips** (`chip_counts` / `toggle_chip` / `filter_groups` over each row's service-stamped `group`; instant, no rescan; un-choosing the last chip returns to All; `carry_chips` keeps the choice across a same-symbol repaint and resets it for a new symbol), up to four **top-pick cards** (`top_picks`: the best score from each DIFFERENT group among the visible rows first, then — when fewer than four groups are visible, e.g. one chip — the next-best remaining ideas in score order, so every slot fills; score (`score_text`, the same whole number as the list badge, which still sorts on the raw score) + grade, expiry, legs, payoff shape, split risk/reward bar, probability-of-profit bar, cost, Calculator + Paper where `_PAPER_TYPES` allows; a click opens the detail panel), and the **ranked list** (`finder_columns`: Strategy with a 72×20 payoff shape · Score · **Strikes** (`strategy_table.legs_summary`, injected as `finder_rows(legs_text=)` so it is the card's legs line; not sortable. ⚠ Strikes and Cost WRAP (`whitespace-normal` + a `min-w` floor) and every header may wrap — unwrapped, a condor's legs pushed the table 200 px past its box at the app's 1440 px width and hid the actions. The spaces inside a leg and before each slash are non-breaking, so a line ends `S 530C /`) · Expiry · Cost · Max profit · Max loss · Probability of profit · Grade · actions; the number columns sort on numeric twin fields `_dte` / `_max_profit_n` / `_max_loss_n` / `_pop_n`; the 65vh table cap is lifted for this table by `FINDER_CSS`). Breakevens and bias moved to the shared **detail panel** (Strikes came back to the list the same day, on request), which starts collapsed, opens on a card or row click and is cleared by a new scan. **The page stops sending `families`** — every scan builds all seven groups (the service's `None` default). **Loading:** `_request_scan` clears the old results and paints four placeholder cards reading `scanning_text(symbol)` (*Scanning SPY…*); when `SCAN_TIMEOUT_SEC` (180 s) passes with no result the placeholders become ONE still card (`waiting_text`, or `copy.WAITING_OPTIONS` when nothing has published this session) and the status reads "The scan is taking longer than expected. It will appear here if it finishes; if nothing arrives, check System Status and scan again." (`SCAN_SLOW`), with the request still tracked so a late result paints; a payload is painted only when `finder_view.payload_answers_scan` says it answers the request being waited on — the symbol AND every field the handler echoes back in `params`, so SPY 1–2 wk never paints as SPY 1–3 mo. **Cost** (`cost_text`) is `$195 debit` / `$804 credit` / `$54,058 debit for 100 shares`. **Pictures:** `payoff_svg` is a FIXED-pixel SVG (no stretched viewBox — `vector-effect` is stripped by DOMPurify) of one `<line>` per segment coloured by sign, split at the interpolated break-even, over a dashed zero line with a tick at spot; `risk_reward_bar` scales both halves to the larger of max loss / max profit (an unbounded side fills and reads `∞`), and `pop_bar` is amber < 40 / theme blue 40–60 / green > 60 on the ROUNDED percent; widths snap to a fixed 5% class set. **Service (additive, no contract change):** `compute.swing_scan` stamps each candidate's build `group` and attaches `strategy_scanner.payoff_curve` (points across the WIDER of spot ± 2× the expected move to that candidate's front expiry and the outermost option strikes ± 3% — so a wide-winged condor's max loss is inside the window — valued as `payoff_metrics` values the position, gross of commission; a row whose option legs all carry mark 0 gets `None`, since it would price the entry as free); `income_scan` passes `payoff=False`, since nothing reads a curve off the Income board. `strategy_table.strategy_columns()` is unchanged — the Option Signals screen's Directional tab still uses it. Design + plan: `docs/plans/2026-09-13-strategy-finder-redesign-{design,plan}.md`.

Strategy Finder (**multi-strategy**, single-symbol: builds + ranks candidates across **seven build groups** on ONE unified **0–100 Fit+Quality** score — **Directional** (long/naked call+put; `SHORT_PUT` is the cash-secured put), **Spreads** (debit call debit/put debit + credit PCS/CCS), **Neutral** (iron condor), and since 2026-09-13 **Straddles & strangles** (`LONG_/SHORT_STRADDLE`, `LONG_/SHORT_STRANGLE`), **Butterflies & condors** (`BUTTERFLY_CALL/PUT`, `IRON_BUTTERFLY`, `CONDOR_CALL/PUT`), **Calendars** (`CALENDAR_CALL/PUT`, `DIAGONAL_CALL/PUT`) and **Stock + options** (`COVERED_CALL`, `PROTECTIVE_PUT`, `COLLAR`, one 100-share lot at spot). The four new groups are `swing_scan` `families` codes `STRADDLE`/`BUTTERFLY`/`CALENDAR`/`STOCK` — build groups only; their candidates carry `family` NEUTRAL / VOLATILITY / DIRECTIONAL, the vocabulary `strategy_scoring` reads. Strike rules (`strategy_scanner`): straddles/strangles, flies, the iron fly, condors and share structures sit on the nearest expiry **≥ max(DTE min, 7)** (`_MIN_FRONT_DTE`, applied inside `_front_pair` — operator decision 2026-09-13, so a DTE min of 0 builds none of them on a 0–6 DTE expiry; directionals, debit/credit verticals and the IC take no floor. On the Finder since 2026-09-14 every builder runs once per listed expiry, so "nearest" means that expiry); straddle, fly body and iron-fly body **ATM**, and **skipped** (never recentred) when the listed ATM strike is missing from either side; short strangle at the delta-band midpoint with the ceiling enforced; long strangle its own ~0.30-delta wings; fly/condor wings at the symmetric listed distance nearest ½ the 1-σ expected move (condor shorts ±1 wing, longs ±2), and a long fly/condor not priced for a debit strictly inside (0, wing × 100) — or an iron fly not priced for a credit inside it — is not emitted (`_priced_inside`; wide mid marks can price a long fly for a credit that reads PoP 100 and ranks first); calendar front = first expiry ≥ max(DTE min, 7) (each such expiry in turn on the Finder), back = expiry nearest front+28 that is ≥ 7 days later and inside DTE max, skipped when either month's ladder has a hole at the money; diagonal short front OTM near 0.30Δ (0.15–0.45 accepted), long back ITM near 0.70Δ, skipped when debit ≥ width; share structures front ≥ 7 DTE, call at the band midpoint with the ceiling, put near 0.25Δ, none under 0.10Δ (collar call ≥ 0.05Δ). **No extra Schwab call** — a window without two usable expiries builds no calendar. `payoff_metrics` values calendars/diagonals/share sets at the **front expiry** (back legs BS at their own IV, floored at intrinsic; shares at spot) and bills commission per option **contract**, shares free; a share structure's `capital` is the cash it ties up. The earnings gate reads a multi-expiry row's **latest** expiration. **Legs line** (on the top-pick cards since the redesign): `L 100 shares`, `S 2×100C`, a later leg dated `11/13`. **Detail panel:** `Buy 100 shares`, `Sell 2× 100 C`, each leg with its own date (and no single `Exp` caption) when the option legs span more than one expiry, every breakeven joined with ` / `, and "per position" money when shares are held. Breakevens are scored against the 1-σ move to **each candidate's own expiry** (`score_all(..., daily_move=)`), as on the Option Signals screen's Directional tab. The **Advanced — delta bands and credit floor** expander holds the delta bands (every out-of-the-money short) and the min credit (spreads only). The short straddle and covered call fail `NAKED`'s 65 PoP bar and land in the cut count on nearly every scan (operator decision); `tools/sweep_strategy_gates.py` re-measures every structure. The scanner **infers a market view** (direction/conviction + IV vol-regime) from the symbol's technicals + IV and ranks each structure by FIT to that view + STRUCTURAL QUALITY — so a long call and a put-credit-spread are comparable. The seven group checkboxes, view banner and 14-column table were replaced by the 2026-09-13 redesign above; the **Grade is still quality-gated** — color-coded green/amber/red with a `grade_reason` tooltip, driven by structural quality + per-family hard gates, NOT view-fit. **Since 2026-08-06 the SERVICE only emits non-Weak candidates scoring ≥ 50, across every family** (`compute.SWING_MIN_SCORE` / `SWING_EXCLUDED_GRADES`, cut before `assign_ids`), so Weak rows no longer reach the table at all and the summary strip reports **"N below the quality bar"** (`finder_view.summary_facts` off the payload's additive `filtered_out`) — that count is what tells an all-cut scan apart from a scan that found nothing. Per-row **Send to Calculator / Expected Move** work for ALL types via the canonical `legs`; **Send to Paper** works for credit structures (PCS/CCS/IC) **AND defined-risk debit structures (LONG_CALL/LONG_PUT/BULL_CALL/BEAR_PUT)** as of 2026-07-13, and **BUTTERFLY_CALL/PUT + CONDOR_CALL/PUT** as of 2026-09-13 (`strategy_table._PAPER_TYPES` = `shared.structures.LEDGER_DEBIT` ∪ credit, pinned by `test_cross_tier_mirrors`); `create_paper_trade` refuses a debit type with no positive finite `net_debit`. No button for naked shorts, straddles/strangles (analysis only, D1 — the ledger refuses them by name), the iron butterfly, calendars/diagonals or share structures. Send to Calculator carries both expiries and share legs; an expiry pill clicked there afterwards moves every option leg to one date. See the "Multi-strategy Swing Scanner" section below)

**Paper button → Ledger caps (2026-09-15).** Same path as Option Signals: `paper_create` is checked against the Paper Ledger's caps, and the page toasts the answer from **`options:paper_create`** (opened, or not opened with the reason and *Up to N contracts fit.* when a smaller size would clear). The Paper dialog is the Market Scanner's, with the same `options:ledger_caps` preview over the Finder row's stamps.

**Checks column and “Only clear” (2026-09-15, Phase 4).** The Option Signals column and switch, through the same `checks_table` helpers over `checks_feed`'s context — so two tables cannot word or filter one verdict differently. Neither column sorts (`finder_columns` has said so since it was written; the Scanner's joined it on 2026-09-15), and both hover `_checks_tip`, so a caution row here names its cautions too. The one difference is deliberate: the switch filters the **ranked list only** — `_filter_rows` sets `state["rows"]` from `state["all_rows"]`, while the top-pick cards are built from the chip-filtered signals and are untouched. The summary's count line follows it through `finder_view.only_clear_counts`: *3 of 40 shown · 37 hidden by Only clear*, inserted BEFORE the *Scanned N of M · ‹choice›* part that must stay beside the Change link it explains, and worded *3 of the 20 in the chosen strategies shown* while a strategy chip is active, since `total` is then the chip's list rather than the scan. Nothing hidden adds nothing. **Refresh:** a re-stamp is only ever FLAGGED on the loop (`checks["due"]`) — by the 2 s poll seeing a `REFRESH_VIEWS` version move, by a new answer landing, or by the `TABLE_REFRESH_SEC` timer finding `options:matrix` moved — and a `CHECKS_TICK_SEC` (0.5 s) tick takes it through `run.io_bound`, guarded by a `busy` latch and by `state["gen"]`, which drops a result the page has replaced. Its fresh memo makes a chip click re-stamp nothing (one context, one `_allow_paper` per id), and the memo is emptied whenever either can change. A list painted before the page's first context read is left UNSTAMPED — a dash and hidden by Only clear — rather than stamped against no context, which would print *Partly checked* on every row until the read landed.

## `/options/income`

**Income Window — the 30–45 DTE premium-selling board (NEW 2026-09-05).** A third scan horizon beside 0-DTE and swing, in the Options group's *find* phase beside the other two scanners (`OPTIONS_CHILDREN`, tab colour emerald `#3dd983`). Tier-1 reader of **`cache:options:income`**, published by `handlers.publish_income` from a **once-daily** slot (`[slots.income]` in `config/sessions.toml`, 08:52 CT with a 20-minute grace; the gate is `scheduler.income_slot_due`, mirroring `analyze_slot_due`). Read-only — there is deliberately **no Refresh button on the page**, because the pass is ~23 chain fetches and the whole design premise is call-count minimisation. There is no command that forces a pass either: the `income_scan` command had no producer and was removed 2026-09-19, so the scheduled slot is the only way the board is built. **One board for the WHOLE watchlist**, jointly ranked, unlike `cache:options:swing`, which is one on-demand symbol at a time — a reader picking today's income trade compares across the watchlist rather than within a symbol.

**Four structures on one list:** put credit spread (*Put spread*), call credit spread (*Call spread*), cash-secured put (*Cash-secured put*) and — folded in from the paper account's own share lots — *Covered call*. `side_label` names the position a human trades rather than the engine's structure code, and an unmapped type falls through as its raw identifier rather than being mislabelled as one of the four. Two-sided by construction: `screen_spreads` loops both expiry maps out of the same chain object, so the CCS side costs no extra Schwab call.

**Columns:** Symbol · Side · Strikes · Expiry · DTE · Credit $ · Capital $ · Return on capital · Yield on cost · Total return if called · PoP % · Breakeven · Earnings · Score. Arrives ranked and is **deliberately not re-sorted page-side** — `handlers._income_rank` already pins an absent or NaN score LAST, and duplicating that rule here would contradict it at worst; the headers stay click-sortable.

**⚠ The rows are HETEROGENEOUS and no cell may assume one shape.** An adapted credit spread carries BOTH the flat `short_strike`/`credit`/`rr_pct` contract and the normalized one; the natively-built `SHORT_PUT` carries only the normalized shape (`legs` / `rr` as a ratio, not a percent / `breakevens` as a list, not a scalar). Every cell therefore reads a field both shapes have — `legs` / `net_credit` / `capital` / `max_profit` / `breakevens`. Reaching for `short_strike` would render the two spreads and silently blank the single.

**⚠ Units: `credit` is PER SHARE (0.60), `net_credit` is PER CONTRACT (60.00)**, and the single carries only the latter — so the page reads `net_credit` everywhere. Putting a $0.60 row beside a $640 row on one board is precisely what the per-share field invites. A covered call's dollars are per contract too, with `quantity` carried separately: scaling by lot size would put a 3× row beside 1× rows and make the board incomparable.

**`Capital $` and `Return on capital` are what make the board comparable at all.** Capital is the cash actually committed — a defined-risk spread's max loss, a cash-secured put's full strike-to-zero collateral — so the shapes share one honest column instead of a "Max loss" meaning different things on adjacent rows. Return on capital is `max_profit / capital`; a $60 credit on a $441 spread and a $640 credit on a $39,361 cash-secured put are 13.3% and 1.6%, and dollars alone rank them backwards. Both operands go through the strict `fmt.num`, since a NaN capital would pass a naive guard on the reachable half of the division.

**`Yield on cost` and `Total return if called` are covered-call columns and dash on every other structure**, gated on the **structure** rather than merely on the field reading — a stray value stamped on a spread would render as a return on stock nobody holds. The payload carries **fractions** (0.0168), not percents. ⚠ They are not duplicates of Return on capital and the next reader will think they are: on a covered call the two land within a few hundredths because `capital` **is** the cost basis there, but Return on capital is net of the opening commission, Total return if called is gross, and Return on capital is the only one of the two the other three structures have at all.

**A covered call carries NO `composite_score`, and its Score cell is a dash.** The Fit+Quality scale is calibrated on defined-risk option structures against an inferred market view, and a covered call's economics are dominated by a stock position that scorer never sees; inventing a number so the row sorts higher would be fabricating a reading. `_income_rank` sends an absent score to `-inf`, so these rows land at the **foot** of the merged board — the honest place for a row scored on a different question — and the two ratios above are what a reader ranks them on instead.

**Earnings is a THREE-state stamp, not a boolean** (`shared.earnings.coverage`'s vocabulary, rendered unchanged): *After expiry* (a report is scheduled and falls past this expiration — a statement of fact, since `check_earnings_conflict` already dropped the straddling expirations), *None scheduled* (the calendar covers the symbol and has nothing ahead) and **Not checked** (`not_listed` — the calendar has no entry, so the check did not run). Absence of the stamp renders a dash, never the cleared label. ⚠ **`not_listed` is the COMMON case, not an edge one:** without an Alpha Vantage key at `shared/alphavantage_key.txt` (or `ALPHAVANTAGE_API_KEY`) and a populated `EARNINGS_CALENDAR_DB`, **every row on the board reads "Not checked"** and no expiration is dropped for a report. It is therefore rendered in the NEUTRAL class rather than an amber one — a board painted entirely amber trains the reader to ignore the column — and it means *unknown*, never *clear*. The gate deliberately does **not** fail closed on it: doing so would empty the whole scan on a checkout with no key.

**The status line has THREE states, not two.** `copy.WAITING_OPTIONS` is only for a feed that has published nothing; a pass that ran and found nothing says *"Nothing cleared the 30-45 day income window across N symbols"*, because a once-daily scan of a market with no qualifying premium is healthy and wording it like a cold feed would report that as an outage. `scanned_symbols` is what was **attempted** (so 1 after 22 failures cannot read as a thin market), a failed-symbol count is appended when `errors` is non-empty (a whole-watchlist outage would otherwise look exactly like a quiet tape), and the `ts` is parsed for its own offset — the service stamps this view in **CT**, unlike the matrix view's UTC.

**The one control: an `income_open` per-row button, and it targets the paper ACCOUNT, not the ledger.** A wallet button (`handoff.add_income_row_actions`) sits on `SHORT_PUT` and `COVERED_CALL` rows only, gated on `_allow_open` stamped by `candidate_rows` from `handoff.income_openable` — the two spreads keep their existing ledger route (`paper_create` from Option Signals), and the two books are different: the ledger tracks marks, the account holds cash, reserved collateral and `equity_lots`. **This is the only production path into a share lot.** `run_entry_cycle` sizes every candidate off `sig["width"]`, which a single-leg short has none of, so it dies in that function's broad `except`; until `compute.open_income_position` existed, assignment, the Shares page, the covered-call half of this board and the called-away disposal were all reachable only from hand-built test fixtures. `shared/tests/test_cross_tier_mirrors.py` pins the page gate against the service's `INCOME_OPEN_STRUCTURES` — a button on a row the service refuses is a dead control, and a structure the service accepts with no button is a feature nobody can reach.

**The open is priced LIVE, and the board's price is only a sanity check.** `_make_leg_pricer` fetches the contract's own chain and the position is written at that mid; the morning board's `net_credit / 100` is compared against it and a drift past `INCOME_PRICE_DRIFT_TOLERANCE` (**0.15**, deliberately `paper_adjust.apply_adjustment`'s fraction — the Rescue board's Execute already refuses on exactly this rule, and a second tolerance would mean two answers to "has this moved too much") **refuses** and names both numbers. ⚠ `income_price_drift` **rounds to 6 places**: unrounded, `abs(1.70-2.00)/2.00` is 0.15000000000000002 and `abs(2.30-2.00)/2.00` is 0.1499999999999999, so the boundary landed on opposite sides for the same drift depending only on its sign. **The opening credit is not credited to cash** — this book realizes a credit at close through `_close` → `realize_pnl`, exactly as `run_entry_cycle` does; crediting at open would double it at settlement.

**Collateral: the full strike notional for a cash-secured put, and NOTHING for a covered call.** The put's `strike × 100 × qty` is what makes it cash-*secured*, and it is the reservation `_assign_shares` relies on already being back in cash when the put is assigned. A covered call is collateralised by shares the account already holds, which `equity_at_cost` already counts — reserving against them would double-count the same capital, and `reconcile_buying_power` (which recomputes reserved from the OPEN `paper_positions` sum) would hand it straight back at the next service start, so the double-count would also be unstable. It therefore stores `max_loss_total = 0.0`, which is what keeps `_close`'s unconditional `release_buying_power` a no-op on it.

**Five refusals, each with a machine `reason` AND a whole sentence for the reader** (a code alone reaches the user as `insufficient_cash`; a sentence alone cannot be tested for without matching prose): `insufficient_cash` (names the collateral needed and the cash held) · `no_lot` (matched on the row's `lot_id`, so a lot called away since the morning scan refuses rather than silently writing the call against another lot of the same symbol) · `partial_lot` — **a covered call must cover a lot WHOLE**, because `close_equity_lot` disposes of a lot whole, so a partial call could never be delivered against it; the message names the contract count that would work · `already_covered` (per **symbol**, matching what the book can express — `paper_positions` holds no link back to the lot, which is why the Shares page shows one call against every lot of a name; a second open call would report shares as covered once when they are written twice over) · `stale_price` / `no_quote`. Plus `unsupported_structure`, `bad_row`, `bad_quantity`, `halted` and `no_account`.

**Every outcome is published, including a refusal**, to **`cache:options:income_open`** (a SEPARATE view from the board, TTL 600s) and read back by the page as a toast — `open_result_display` maps opened/rejected/error to positive/**warning**/negative, a refusal being a warning because "the account has $8,000 and this needs $10,000" is the system working and painting a rule red trains the reader to read a rule as a fault. A refusal that stayed in the log would leave the reader unable to tell a rule they broke from a service that is down. The payload carries a monotonic `seq` so two byte-identical refusals in a row are two distinguishable publishes. `watch_view` **seeds** that view's version, so navigating back to the page does not re-toast the last outcome as if it had just happened. `income_open` takes `_is_stale_open` — the same replay gate `paper_create` takes, because it MUTATES the book — and only a *successful* open republishes `cache:options:paper_account` (a refusal changed nothing, and repainting three screens to say so would be noise).

## `/options/net-premium-flow`

**Net Premium & Flow (2026-12-05).** The Net Prem, Flow and Open Interest views,
moved out of Dealer Positioning into a rail row of their own directly under it
(MARKETS, icon `net-premium-flow.png`). Same module, same data, no new Schwab call:
the route calls `gamma.render(family="flow", tab=tab)`, and `gamma.FAMILIES` splits
the seven views into `dealer` (GEX, Charm, DEX, Vanna) and `flow` (Net Prem, Flow,
Open Interest), with `FAMILY_ROUTE` naming each family's page. The bare page opens on
**Net Prem**; `?tab=net-prem|flow|open-interest` opens a view. Each family's
sub-tab help is keyed by its own route in `page_help.SUBTAB_HELP`. The private
`/options/gamma?tab=flow|net-prem|open-interest` answers **308** to this route with
the same tab, so an old bookmark lands on the view it named. Everything below about
the Flow, Net Prem and Open Interest panels describes this page.

## `/options/gamma`

**Futures (2026-12-18).** /ES and /NQ join the symbol list (after `$SPX` and `$NDX`) only in `show` (`webgui/pages/options/gamma_futures.py`; private page only). A band note says the strikes are within `band_pct` of the future; the session date shows when it is not current; the Flow, Open Interest and Term panels print "Futures options carry no <what> here (<symbol>), so this panel is not drawn." (`gamma_futures.unavailable_text`); no projected afternoon is drawn. While the future is not trading (outside `market_calendar.in_futures_window`: the halt, a weekend, a holiday) and its build is empty, `options_svc` publishes the last snapshot that built (`cache:options:gamma_futures_last:<ES|NQ>`, private) with its `futures_session`; inside the window an empty build is published empty (the honest blank); after a Redis flush the page is blank until the future next trades.

Since 2026-12-05 this page renders only the `dealer` family (GEX, Charm, DEX,
Vanna); the Flow, Net Prem and Open Interest notes in this section now apply to
`/options/net-premium-flow` above.

Dealer Positioning (GEX/Charm/DEX/Vanna bars + flip/**single Call+Put walls** + intraday heatmap; **fixed ±20-strike window** around spot for bars+heatmap (`strikes_around`, consistent candle/cell size all day; heatmap cropped to the window; the visible strikes are first resampled onto an EVEN ladder by `gamma.uniform_strike_grid` and `rowsize` is that ladder's step — the median gap alone striped **$NDX**, the one symbol quoting mixed 5/10-wide strikes, see the gotchas); **blended interpolated heatmaps** (intraday) — smooth image, no lines, **PLASMA `HEAT_STOPS` colorscale (2026-08-15)**: call-heavy (positive net) runs deep-blue→cyan→ice, put-heavy runs aubergine→magenta→pale-pink, zero still →transparent, over a blue→magenta vertical **wash** on `plotBackgroundColor` (`gamma._wash_background()`, framed by a `PANEL_BORDER` hairline) so quiet strikes read as dim colour instead of empty space. **One `_coloraxis` serves the four views** — GEX/Charm/DEX/Vanna — so the palette is a single edit. The two "hot" stops double as `POS_COLOR`/`NEG_COLOR` for the by-strike bars AND as the **sided** wall lines (`CALL_WALL_COLOR` cyan / `PUT_WALL_COLOR` magenta — `WALL_COLOR` is gone), so a bar, a wall and the cells around them read as one instrument; `FLIP_COLOR` moved to the lavender the walls vacated because its old `#42a5f5` now collides with the call ramp, and a test pins flip + proj-flip OUTSIDE the ramp. The spot line keeps its off-white but gains a dark halo via a series `shadow` (NOT a second series — the series count is load-bearing). **The bars are 3D + glowing (2026-08-15), matching the design's rail:** `bevel_fill()` BAKES the design's 5-stop white→black glass wash into the bar's own colour via `_composite()` (an SVG fill takes ONE paint, so it can't be layered like the CSS), and `glow()` is a zero-offset `shadow` in the bar's own colour. **Two probed Highcharts facts drive the shape of this:** a gradient with 0–1 coords leaves `gradientUnits` unset ⇒ `objectBoundingBox`, so each bar is bevelled to its OWN box; and **`shadow` is honoured per SERIES only — a per-POINT shadow is silently dropped** (the point gets no `filter` at all). That second one is why `bar_figure` and `hedge_figure` each **split their data into one series per SIGN** (`Call gamma`/`Put gamma`, `Hedge buy`/`Hedge sell`) rather than colouring points inside one series. **The gradient's frame is the thing to get right, and it cost two wrong attempts — both caught only by rasterising a real bar and reading its pixels, never by a test.** A Highcharts `bar` is a `column` whose SERIES GROUP is transformed (measured live: `translate(72,48) rotate(90 117 685) scale(-1 1)`; the hedge `column` group is a plain `scale(1 1)`). An objectBoundingBox gradient resolves in the point's LOCAL, pre-transform frame, so: (1) local **x is the thickness for BOTH panels** — using y shades along the bar's LENGTH and reads as a fade, not a bevel; and (2) the bar's `scale(-1 1)` **mirrors local x**, so it needs `bevel_fill(..., mirrored=True)` or the white specular stop lands on the bar's BOTTOM edge and it reads as lit from underneath. Verified on a real 366x12 SPY bar — top-to-bottom screen luma 196→175→142→97 (cyan) and 156→121→98→66 (magenta), flat along the length; hedge columns 208→179→134→90 left-to-right, flat top-to-bottom. Bar series are now a FIXED 3 (both signs + an always-emitted, possibly empty `Projected close`) and hedge a fixed 2, closing a latent count swing. EM cone + **candle** up-down stay green/red on purpose: they encode price direction, not gamma sign. Design: [plasma palette](docs/plans/2026-08-15-gamma-plasma-palette-design.md). Also transparent chart bg, no fade, **press-and-hold tooltip** (`_HEAT_PRESS_TOOLTIP_JS`); bar/heatmap **width split grows with session** snapshot count; **flicker-free** in-place Highcharts updates; **symbol is a dropdown** — default `$SPX`, populated from the collected universe (watchlist minus `$VIX`) via `cache:options:gamma_symbols`, **syncs to the cached symbol on build + selecting auto-refreshes + repaints ignore foreign-symbol snapshots** (no revert to `$SPX`); **Open Interest** (2026-11-14; it replaced Term, net gamma by expiry) is one `ui.html` fragment from `pages/options/gamma_oi.py`: open interest by strike for the **next 5 expirations regardless of cadence** (`_term_chain`; the snapshot's `term` cells carry `call_oi` / `put_oi`), a put and call ladder for the expiry clicked, and that expiry's call wall, put wall, max pain, put / call ratio and totals. The expiry and the Total / Net choice are kept in the browser (`window.__oiMap`), so a repaint does not reset them. Figures are over the whole chain; rows are the strikes within `[open_interest] span_pct` of the price, summed into wider steps past `max_rows`. A cached snapshot from before the cells carried open interest reads as all zero and says so; **pre/post-market persistence (2026-07-11)** — the charts show the most-recent-available session 24/7 with NO overnight blanking: the by-strike bars come from the live chain (which returns data off-hours) and the heatmap from `active_session_date` (the PRIOR session premarket, flipping to today once the 08:00 CT collection starts) + `load_date_with_grid`; off-hours `spot=None` degrades gracefully; **RTH-ONLY display window (2026-07-28)** — the heatmap **and** the Flow chart plot only **08:30–15:00 CT** (`compute._rth_bounds`/`_rth_only`) while collection stays 08:00–15:20, and `_display_session_date` shows the PRIOR session during the 08:00–08:30 pre-open gap so they're never blank; the **flip + call/put wall levels run ACROSS the heatmap** as yAxis plotLines (`wall_plot_lines`, always-emitted key so an in-place update can't leave the previous view's lines behind; Spot is deliberately omitted — it's already a moving series); an optional **"Level movement"** switch (`app_settings.gamma_level_tracks`, **off by default**) overlays the intraday MOVEMENT of the flip + walls as **step** lines (`compute._level_track` recomputes walls per snapshot from its own grid — the stored `top_pos/top_neg` columns are a different metric and disagreed on 383/383 live rows; runs before `_crop_gamma_views`; GEX/DEX walls only, Charm/Vanna flip-only; the 3 series are always emitted so the count stays fixed); a dashed amber **"Proj. flip"** level on **all four views** (`compute.gamma_snapshot` → `projected_flip`) — where the DEX curve crosses zero once each strike's OWN 0-DTE charm drift is applied; it is one 0-DTE DELTA level drawn everywhere as a shared reference, and the gap between it and the actual flip IS the hedging drift in price (None whenever the nearest expiry isn't today); a compact signed-column **0-DTE hedge-pressure panel** directly UNDER the heatmap sharing its time categories (`hedge_figure`/`hedge_summary_text` over the snapshot's `hedge_history`, plotted in **$B** and colored by sign in the **plasma** pair since 2026-08-15 — **cyan `HEDGE_BUY_COLOR` = dealers must BUY into the close, magenta `HEDGE_SELL_COLOR` = SELL** (was green/red); its OWN element because pressure is in DOLLARS while the heatmap's y-axis is STRIKE, and hidden wherever the heatmap is); the by-strike bars overlay a **"Projected close"** OUTLINE (transparent fill + amber border, `grouping:False` so it overlays rather than halving the bar width) showing each strike's net after its own drift — an outline, not a ghost bar behind, so it reads whether the projection extends PAST the bar or pulls BACK inside it, and only on strikes that actually hold 0-DTE interest; a collapsed **"How to read the 0-DTE close projection"** expander under the status strip renders `page_help.PROJECTION_HELP_MD` — the SAME text as the nav hover guide, mounted on the page because that tooltip is `pointer-events:none` and Quasar sizes it to the space under its nav item (measured: ~466px of a ~1400px guide), so long-form help parked there alone is unreachable, not merely below the fold; a **Spot** picker (2026-07-28) draws the price overlay as **Line / Candles / OHLC** with a **Bar** picker for the 1/5/15-min bucket (`app_settings.gamma_spot_style` / `gamma_spot_interval`; bar size hidden for the line). Bars are DERIVED from the 1-min spot samples (`ohlc_bars` — open carried from the prior close; **wicks understate the true intra-minute range**) and drawn as CORE `columnrange` + `errorbar` with per-point up/down colors (`candle_points`) because the stock module's candlestick/ohlc series would break this chart's in-place update — see the gotchas. Total heatmap series is **fixed at 9**; a **Flow** view (inserted before Open Interest) is the **Premium Divergence** console panel (redesigned 2026-08-15, see below) over the snapshot's `flow` series — call/put premium as a two-tone ribbon whose CROSSOVER is the read, the spot line white on its own scale, status chips, a **strike ladder** and a readout rail (`flow_panels.divergence_panel`/`flow_summary_text`; premium is mid-based, unsigned, forward-only); a **Net Prem** view (2026-08-05, between Flow and Open Interest; the **Flow Field** console panel since 2026-08-15 — shared-scale lines with **terminus labels** instead of a legend, plus a live **leaderboard** rail) plots **net premium (call$ − put$)** for any combination of **28 symbols** in three groups (Indices & Broad / SPDR Sectors / Mega-caps) — the group tab only FILTERS the checkboxes, the **selection persists across tabs**, each symbol keeps a **fixed colour**, and a **DOLLARS / SKEW %** toggle **in the panel header** (since 2026-08-15; the old `Scale` select is hidden and now only holds the state) rescales the axis because the magnitudes span four orders (live: SPY −$375M beside DIA +$0.1M → −46.6% / +2.5% in skew); reads `cache:options:net_premium` (published on the 1-min GEX branch) and **filters client-side** so toggles are instant, with `net_prem_status_text` telling "not collected yet" apart from "the publisher is failing" (see the 2026-08-05 entry); Explain works per-selected-symbol; **Analyze** calls Claude (forced `submit_analysis` tool) and opens an **infographic** tab — regime + bias gauge, per-index price-level ladder + tiles + **what-if** (rally/sell-off/chop), bottom **"Why is this happening"**; **code-authoritative 1-day Exp. move**; also **auto-runs 4×/day** (premarket / ~18 min after open / midday / close) into per-slot keys with **Auto briefings** buttons + a **History picker** (date + slot dropdown → a report regenerated from the persisted briefing history at `/options/gamma-history`) — see the "Gamma Analyze" section below)
**The Value picker, the Balanced line and the legend strip (2026-10-09).** A
**Value** select beside Spot chooses what BOTH panels draw on the four Greek views:
Net (today's chart, option for option), Calls, Puts, or **Size** (`abs(call) +
abs(put)`, signed by net). The transforms are pure and live in
`pages/options/gamma_heat.py`, which imports nothing from `gamma`; `heatmap_matrix`,
`heatmap_figure`, `bars_from_gex` and `bar_figure` take `mode=`, defaulting to net.
A mode swaps the DATA inside the existing series: the heatmap keeps its fixed series
count (eleven since the contour series were added, 2026-10-10) on one colour axis, and the bars still three. In Size the two per-sign bar series
hold each strike's calls and its puts, so a balanced strike is two opposing bars.
`bars_from_gex` keeps its return shape (a test pins it), so `bar_figure` reads the
two sides from the grid itself.

- **Balanced.** `gamma_heat.balanced_marks` names the strikes on screen that are
  large and barely lean (`config/gamma_heat.toml [balanced]`, read per paint). They
  are y-axis plot lines in the list `wall_plot_lines` / `line_annotations` already
  emit on every paint, drawn in `BALANCED_COLOR` grey on both panels in every
  Value. Grey because amber is the projected flip's.
- **The colours are the operator's (2026-10-11).** `config/theme.toml [gamma]`:
  `put`, `put_low`, `call`, `call_low` (two a side since 2026-10-28, each side
  largest first; shipped maroon and purple), read through `theme.gamma_colors` (hex only, shipped colour for
  anything malformed). `gamma_heat.ramp_stops` builds `HEAT_STOPS` from them at
  the positions and opacities in `gamma_heat.RAMP`; `gamma.palette(colours)` is
  every other colour drawn in the call or put colour (`POS_COLOR`, `NEG_COLOR`
  for the walls and hedge panel; `BAR_POS_COLOR`, `BAR_NEG_COLOR`, the LOW
  colours, for the by-strike bars since 2026-10-28; the well's fills, the ridge
  plot's fills, the contour colours, the wash). Resolved once at import in BOTH
  web processes: Appearance's Restart now (`config_editor.web_restart_command`)
  restarts `webgui_live` and `webgui` in one call, because restarting one left
  the other on the old colours. ⚠ A new colour on
  this page is added to `palette`, never written as a hex literal, or it stays
  cyan beside a heat map the operator made green. The Flow and Net Prem panels
  FOLLOW (2026-10-11): `theme.flow_colors` replaces four `[flow]` keys with the
  chosen `[gamma]` colour (`FLOW_FOLLOWS`: call, put, call_deep ← call_low,
  put_deep ← put_low), only where that colour is not the shipped one; the
  shipped `[flow]` values are the shipped `[gamma]` ones. Every tint of those in `flow_panels.py` is `_tone(key, alpha)`; the scrub
  script's five come in the payload's `col`. A test reads the module's source and
  fails on a literal call, put or ice colour.
- **The legend strip** is one line of SVG in the controls row
  (`gamma_heat.legend_svg`, built from `HEAT_STOPS` itself): both ends of the
  colour scale as numbers, the ramp, the unit and a caption. ⚠ It is NOT a
  Highcharts legend and not a column beside the chart: the heatmap runs flush to
  the window's right edge and must stay the hedge panel's width. `heatmap_figure`
  reports the scale it used through its optional `legend=` dict. Dollar units for
  GEX and DEX only; Charm and Vanna print the bare figure.
- **`HeatControls`** (module level) holds the picker and the strip. `render` builds
  it in one line, attaches the repaint in one, and passes `heat.read(...)`'s
  keywords to both builders, so the panels cannot disagree. ⚠ The forward
  projection is a NET grid: for any other value the CALLER passes
  `projection=None` (`heat_keeps_projection`), and the hedge panel is built from
  that same name, so its columns shorten with the heatmap's.
- A session whose cells carry no call and put (rows stored before the split) draws
  Net only; the picker is disabled and the reader's stored choice is left alone.
- The choice persists as `app_settings.gamma_heat_value`. On the public origin
  settings are frozen, so it lives in the element for that visit.
- `render` did not grow: three overlay handlers became `overlay_handler`, and
  `refloat_rows` / `projection_arg` moved out to module level.

**The Scale picker (2026-10-09, Phase 2).** Beside Value: **Locked** (the default),
**Adaptive** or **Share of column**. `heatmap_figure` and `bar_figure` take
`scale=` and `lock=`; both default to today's adaptive chart.

- **Locked** reads `views.<view>.scale_lock`, which options_svc publishes in the
  gamma snapshot (`gamma_window.scale_lock`: `{minutes, net, call, put, size}`,
  `None` until the session's first `minutes` have passed). `gamma_heat.scale_max`
  takes the figure for the value drawn and falls back to the adaptive one until a
  lock exists. ⚠ The lock is the SERVICE's on purpose: the page's rows are cropped
  to a window that follows spot, so a page-side lock would drift.
- **Share of column** transforms the visible grid with `gamma_heat.share_of_column`
  before the cells are built; the tooltip and the legend print percentages.
- **The bars** take the lock as `softMin` / `softMax`, never `min` / `max`: a bar
  larger than the lock widens the axis and is drawn whole. ⚠ Both keys are ALWAYS
  emitted (`None` when not locked): the chart is updated in place, and an omitted
  key would leave the last locked extent on the axis.
- **The legend's caption** is `gamma_heat.scale_caption`: *held since 09:30*,
  *settling until 09:30*, *adapts to what is visible*, *share of each column*. The
  time is the first history row plus the lock's minutes. No lock after that time
  reads as adaptive, never as settling.
- `HeatControls.read(grid, rows, strikes, entry)` returns the four keywords
  both builders take: `mode`, `balanced`, `scale`, `lock`.
- The choice persists as `app_settings.gamma_heat_scale`.
- ⚠ The page now holds TWO selects captioned "Scale": this one, and the hidden one
  that keeps Net Prem's Dollars / Skew state. They are never visible together (this
  one hides on Net Prem), but a test or a script that finds a control by that
  caption must say which.
- After a promote, `tools/show_gamma_scale_lock.py` prints each view's lock from
  the live cache.

**The Frame picker (2026-10-09, Phase 3).** Beside Scale: **Strike** (the default)
or **From spot**. `heatmap_figure` and `bar_figure` take `frame=` and `half=`.

- **From spot** resamples each heatmap column onto offsets from its OWN spot
  (`gamma_heat.to_spot_frame`: linear between the strikes that have a reading, a gap
  outside them or across a hole, nothing extrapolated). The Spot series is a flat
  line at zero. The three level tracks follow the Level movement switch, as in the
  strike frame, and are drawn as `level − that column's spot`. The level lines sit at `level − current
  spot` (`wall_plot_lines(origin=)`) and keep their own price in the label. The bars
  are drawn at `strike − spot`. The series counts do not change.
- **One range for both panels:** `heat_yrange(strikes, spot, spot_path, frame, half)`.
  `render` reaches the old `bar_yrange` / `union_range` pair through it.
- **`half` is `[window] spot_side`** (10), and options_svc keeps that many strikes,
  plus one that brackets the frame's outermost row, each side of the session's low
  and high (`gamma_window.crop_keep`). ⚠ Raise it only with
  `tools/measure_gamma_crop.py` in hand: 20 added 40% to $SPX's history on a 1.1%
  day. With `spot_side = 0` the service crops as it did before, the frame is the
  display window tall, and it shows gaps on a trending day.
- The projected afternoon is resampled like any other column: its rows hold the
  band's flat spot.
- **`HeatControls.sync(view, overlays)`** hides the page's Spot and Bar controls
  (never the Level movement switch) in the spot frame, AFTER `_sync_spot_controls` has applied its own
  rules. A frame change runs that sync, then the repaint.
- **Smoothing (2026-10-11).** `HeatControls` holds a **Smooth** picker
  (`gamma_heat_smooth`: off | light | medium | strong, MEDIUM by default, the user's
  choice, and so the public page's too); `read()`
  hands both builders `smooth` = `gamma_heat.smooth_args(level,
  gamma_heat_config.smooth())`, or None. `heatmap_figure` runs
  `gamma_heat.smooth(vz, minutes=, strikes=)` on the grid AFTER the frame transform
  and BEFORE `share_of_column`: a normalised bell-curve average, time then strikes,
  gaps skipped and kept. The contours and the adaptive scale are taken from the
  smoothed grid, which includes the projected afternoon; the tooltip gains
  "(smoothed)". `bar_figure` takes the keyword and ignores it. Pure Python, about
  30 to 60 ms a repaint on `$SPX` while on. ⚠ `interpolation: True` is NOT this:
  it only scales the one-pixel-a-cell image.
- **Contours (2026-10-10).** `HeatControls` holds a **Contours** switch
  (`gamma_heat_contours`, off by default); `read()` hands `contours` to both builders:
  `gamma_heat_config.contours()` while it is on, else None. `heatmap_figure` then
  calls `gamma_heat.contours(vstrikes, vz, zmax, …)` on the grid EXACTLY as drawn
  (value, change, share and frame applied) and appends two `scatter` series with a
  line width, "Contours above zero" and "Contours below zero", LAST in the list.
  They always exist (empty when off). `scatter`, not `line`: a contour doubles back
  in time and a line series needs its x in order. ⚠ Each carries
  `pointStart = next(_CONTOUR_BUILD)`: not a start, a number new on every build,
  which makes Highcharts rebuild the series on every repaint. Updated in place
  (even with the same lines) it matches points by x and the lines come out joined
  by straight strokes (dev notes). So a contour figure is never equal to the one
  built before it. A cell with a gap in any corner
  is skipped, so no line crosses a gap in the spot frame. Levels are the top of the
  colour scale and `steps − 1` halvings, each side of zero. The lines are drawn on
  the axes and the colours by the interpolation raster, which agree only because
  `heat_yrange` puts the strike range on the strike ladder (`gamma_heat.raster_range`)
  and `_pin_time_axis` pins 0 … n−1 (2026-10-14; before it a colour sat up to a
  strike high and half a minute right, and a strike could vanish; dev notes).
- **The gravity well (2026-10-10).** `WellPanel` (module level): a **Gravity well**
  switch (`gamma_well`, off by default) built in the controls row, `mount()` under
  the charts, and `paint(view, snap)`. `render` reaches all three through
  `UnderCharts` (below), whose `paint` is the FIRST line of `_render_view`, so every
  early return there leaves the panel hidden. Gamma view only; the switch itself hides on
  the others. Ground = `well_points`: the bars' own net values in the bars' own
  window (`bars_from_gex`) through `gamma_well.terrain`, height = minus net gamma,
  or minus its signed square root (`[well] height = "root"`, the shipped value).
  `well_figure` is three series always (Ground, Price, Low point); the ground is
  one `area` split by a zone at zero and shaded to the zero line only. The panel
  mounts hidden, so `paint` reflows it each time it is shown. `view_data(entry)`
  is the per-view data glue both `_render_view` and the panel use.
- **The ridge plot (2026-10-10).** `RidgePanel` (module level): a **Ridge plot**
  switch (`gamma_ridge`, off by default), offered on the four Greek views.
  `paint(view, snap, hist, mode)` takes the view's rows from `state["hist"]` and the
  Value picker's mode; `ridge_model` runs them through `heatmap_matrix` and
  `gamma_ridge.pick` / `ridges` over the bars' own strike window, and falls back to
  net (and says so in the title) when the cells carry no sides. `ridge_figure` is
  `gamma_ridge.slots(every_min)` `arearange` series ALWAYS (15 at half an hour,
  empty until their time comes) plus a `Price` scatter LAST: 16 in all. A ridge is
  coloured by zones on x; each baseline's time is a y-axis plot-line label. One
  scale for all ridges, set by the MEDIAN ridge's peak (`[ridge] overlap` rows), so
  an expiry-close pin is a tower and not the scale; the axis top is capped at
  `RIDGE_HEADROOM` typical peaks above the top row.
- **`UnderCharts`** holds the `WellPanel` and the `RidgePanel`: built where the two
  switches go, `mount()` where the panels go, `paint(view, snap, hist, mode)` first
  in `_render_view`. A third panel under the charts goes in it, not in `render`.
- **One strike axis under the charts (2026-10-10).** The panels are stacked, so
  `_strike_axis(fig, lo, hi)` gives each the same plot box and x-axis: fixed
  `marginLeft` / `marginRight` (`UNDER_MARGIN_LEFT`, `UNDER_MARGIN_RIGHT`; left
  automatic, Highcharts sizes them to each chart's own labels), `min` / `max` = the
  bars' window exactly, no rounding out to a tick and no padding. `well_figure`
  takes the window from its own points; `ridge_figure` takes `window=` from
  `RidgePanel.paint`, because a ridge can stop short of the window's edge. A new
  panel with strike across it calls `_strike_axis` too.
- ⚠ Highcharts' `format` strings ignore a `+` flag (`{value:+.2f}` printed `20.00` in
  the browser), so the spot frame's axis and tooltip do not write one.
- **The display window is config now.** `N_SIDE` is gone; `strikes_around`,
  `bars_from_gex` and `bar_figure` default to `[window] n_side`, read at call time,
  the same key the service crops to.
- The choice persists as `app_settings.gamma_heat_frame`.

**The Show picker (2026-10-09, Phase 4).** Between Value and Scale: **Level** (the
default), **Change since open** or **Change over 30 min**. `heatmap_figure` and
`bar_figure` take `show=` and `change_window_min=`; `bar_figure` also takes
`basis=`.

- The heatmap applies `gamma_heat.delta` to the value matrix per STRIKE, before the
  crop, the uniform ladder and any frame transform. A strike with no reading at the
  basis, or a column with nothing old enough behind it, is a gap, never a zero.
- **The bars follow**, which the plan did not ask for: each strike's value now less
  its value in `basis`, the row the heatmap's last column is measured from
  (`gamma_heat.basis_grid`, reached through `HeatControls.basis(rows)`). No basis
  means no bars, never the level under a title that says change. The projected-close
  outline is a level and is dropped.
- A locked change uses the value's OWN lock (`scale_max` is called as before), so one
  legend serves a level and its change.
- A projected column's change is measured back by real minutes (its rows carry
  epoch ts), against a collected or a projected column alike.
- The tooltip is `gamma_heat.SHOW_HELP`, a named constant a test holds to its one
  job: saying a change is repricing, not new trades (the collector weights by open
  interest).
- `[show] change_window_min` (30) is read per paint. The picker's "30" is filled in
  when the page is built, so a changed window shows in the label after a reload.
- The choice persists as `app_settings.gamma_heat_show`. `_hk` now carries eight
  keywords; `render` is unchanged in size.

**The projected afternoon (2026-10-23).** From the open the four Greek heatmaps run to
the close, one column a minute; it replaces the GEX-only 15-minute band and its
`heat_keeps_projection` / `projection_arg` gate (both deleted).

- **Service:** `options_svc/forward_grid.py`. `forward_marks(now, step_min)` is `[]`
  unless the session has opened on a trading day and it is before 14:59; otherwise
  now, every `[forward] step_min` (5) on the clock, and 14:59. `build` prices each
  view's nearest-expiry open interest at each mark with `calc_all_from_chain`'s own
  formulas (only T moves), so the first mark IS the collected cell. `attach` runs in
  `gamma_snapshot` AFTER `_crop_gamma_views`, on the strikes the crop kept, and adds
  the EM cone. `[forward] enabled` turns it off.
- **Bus:** `_publish_gamma` pops `entry["forward"]` beside `history` and writes it into
  that view's history payload (`{"symbol", "view", "rows", "forward"}`), never the
  main key. The page reads it with `history_forward(payload, symbol)` under the same
  symbol check as the rows, into `state["fwd"]`.
- **Page:** `gamma_heat.forward_series(band, last collected ts)` makes one
  history-shaped row a minute (each side interpolated between marks; a gap stays a
  gap). `heatmap_figure(..., forward=)` appends them to the rows BEFORE every
  transform, so Value, Show, Frame, Smooth, Share, the Adaptive scale and the contours
  treat the session as one. The spot line, candles and level tracks stay on the
  collected columns; the spot line continues flat at the band's spot; EM up/down sit
  over the projected columns. The two contour series always carry `zoneAxis: "x"` and
  `zones` (`Dash` past `n_obs - 0.5`, `[]` with no band; `ShortDash` read as solid on a
  1px line), and `xAxis.plotLines`
  is always emitted, so an in-place update after the close clears the dash and the
  divider. `heatmap_categories(rows, forward)` is built from the same rows, so the
  hedge panel keeps its columns.

Design and plan: [whole-session heatmaps](plans/2026-10-23-heatmap-full-session-forward-design.md).

Design and plan: [value, scale and frame](plans/2026-10-09-gamma-heatmap-value-scale-frame-design.md).
These are Phases 1 to 4 of five. ⚠ **The fifth, a Premium value, was measured and
not built.** The stored `prem` view is the day's volume valued at the CURRENT mark,
not a cumulative of what traded: on stored sessions it fell almost as much as it
rose minute to minute, and the day's total fell in a third or more of minutes
(`tools/measure_prem_remark.py`; the design's section 7 has the tables). Do not draw
it as a heatmap over time, or difference it, without the per-minute increment that
section describes.

**`?view=` pins one view on the PRIVATE route too (2026-09-08).** `/options/gamma?view=Flow` deep-links a single view; bare is the page exactly as it always was. Added for the marketing gallery's three gamma tiles (the gallery was retired 2026-10-24) — the route was parameterless, so all three would have captured the identical default GEX view. ⚠ **A pin also changes what the page draws**, through the same `shows_view_picker` / `may_enqueue` gates the public screens use: no subtab picker, and no Refresh / Explain / Analyze / Briefings / History row. `_resolve_view` is TOTAL — an unknown name falls back to GEX rather than raising — and a pin is deliberately NOT offered for `symbol`, which is interpolated into a Redis key name with no allow-list behind it.

**`?tab=` gives every subtab its own address (2026-10-15).** `/options/gamma?tab=flow` opens the PRIVATE page on that subtab with the picker and every command intact — it is NOT a pin. The slugs are the strip's own words: `gamma`, `charm`, `delta`, `vanna`, `flow`, `net-prem`, `term` (the engine keys `gex`/`dex` and any case also match; `gamma.view_for_tab` is total, so an unknown value opens the default). Clicking a subtab rewrites `?tab=` with `history.replaceState` (`gamma.wire_view_tabs`), so the address bar always names the subtab on screen and a copied or bookmarked URL reopens it. `replaceState`, not `pushState`: nothing listens for Back, so a pushed entry would leave the address and the page disagreeing. A `?view=` pin outranks `?tab=` (`gamma.first_view`), and the public `/gamma` route takes no `tab`, so its address is never rewritten.


## `/options/simulator`

**One shared position; tabs renamed (2026-09-12, same day).** The Copy to Calculator / Copy to Simulator buttons are gone: both pages publish symbol, strategy, legs (with prices) and the selected expiry to `pages/options/shared_position.py` from their `_capture`, and seed from it on render (their own `_LAST_*` snapshot still supplies page-only inputs). While legs wait for their chain, `pending_legs` is what gets published, never the placeholder template; a landed chain/meta publishes the legs it laid. The Simulator carries share legs through (`carried_shares`, a warning line) and writes them back. A leg moved on the Simulator drops its price (no price column there), so the Calculator prices the new contract; the Calculator refills only UNPRICED arriving legs (`refill_prices(only_missing=True)`). The view tabs are now **Price & Time · Volatility · History** (`TAB_PRICE_TIME` first and default; a saved old tab name falls back to it).

**Every expiration, strikes on demand (2026-09-12, same day).** `sim_fetch` with `lazy: true` lists every expiration and builds the snapshot from the nearest two plus the page's needed expiries — one `fetch_snapshot(from_date=…, to_date=…)` per consecutive run, price history on the first only. An unloaded pill enqueues `sim_fetch_expiry`, which extends the stashed snapshot's contracts; its handler merges that expiry's thinned chain into `cache:options:sim_chain` and writes meta marked `added`, and `_merge_meta` moves the legs without re-seeding.

**The entry panel (2026-09-12) supersedes the controls card described below.** The Simulator mounts the same `entry_panel` as the Calculator (default navy tokens; `strategy_exclude=STOCK_STRATEGIES`) with the leg editor in `layout="table"`, `show_premium=False`, and — new — `delta_for=leg_delta(state["chain"], leg)`. The grid reads **`cache:options:sim_chain`** (`{symbol, chain}`), written by `sim_fetch`'s handler BEFORE `sim_meta` from the SAME `/chains` call (`fetch_snapshot(on_chain=…)` → `thin_calc_chain`), version-polled at 1 s off the loop by `_poll_chain`, and painted only when its symbol matches the one on screen. The "Set all legs to" select and the Load chain button are gone (expiry strip; Enter / REFRESH). A grid click moves the leg on that side and type, or adds a one-contract leg when none matches, with no price (`editor.place_pick`), which fires the usual `sim_run` + `sim_replay`. The six position tiles moved to their own card under the panel. Strikes and expiries for the legs still come from `sim_meta` — the engine can only price contracts in its snapshot.

Simulator (**Replay / What-if / IV-shock as SUBTABS under the main strip** + **Controls+Strategy merged side-by-side in one card** (2026-07-11); **multi-leg strategy builder** — a Strategy dropdown over the shared **editable leg-editor** (`leg_editor.py`) replaces the old single-contract selector — driving all three legacy tabs: **Replay** (re-prices the **netted** position along the underlying's recent path → stacked price, position P/L and 4-Greek panels over a gap-compressed integer x-axis w/ a client-side scrub cursor) + What-if (a **dollar profit/loss payoff from entry**: P/L = position value (×100 contract multiplier) minus the **entry mark** (`whatif_baseline` = value at spot *now*) — so profit caps at the net credit, loss floors at width−credit, **matching the Calculator** — with a green profit fill above / red loss fill below breakeven (area `threshold:0` + `color`/`negativeColor`) + faint Profit/Loss washes + labels; Δt is **elapsed** days from now, per-leg decay → **calendars** correct, theta visible as Δt slides) + IV-shock; **Copy to Calculator** button; **dark-navy dashboard theme** via shared `theme.py`; **persists full UI state across navigation** (symbol/strategy/legs/sliders/active tab) + **auto-refreshes on return** via a single-user module snapshot — `page_state.py`; the **Symbol** field **loads the chain on tab-out (`focusout`) / Enter** (deduped; the button reads **Load chain**, formerly Fetch snapshot) with the same **centered wait overlay** (`overlay.py`) until the meta lands; **compact leg cells** + no "Actions" header (shared `leg_editor`))

**The readouts (2026-09-11).** The controls card is **three columns**: symbol controls · strategy + legs (capped at 440 px) · **six position tiles** (Entry credit/debit · Max profit · Max loss · Breakeven(s) · Delta as shares · Theta per day), which fill the width the capped leg cards used to leave empty, so they cost no height. Every figure comes from the PURE **`pages/options/sim_view.py`**; `simulator.py` is widgets and wiring. The expiry figures solve the **expiration** payoff exactly over `{0} ∪ strikes` plus the net-call slope, and read "—" with the reason on **mixed expiries**, a missing strike or no price — never a zero. ⚠ **Every readout — tiles, What-if chart and line, IV-shock table, Replay — counts a result only when it was priced for the legs on screen**: `sim_run` echoes `symbol`/`legs`/`dt`/`mult`, `sim_replay` echoes `symbol`/`legs`, and `simulator._for_screen` → `sim_view.result_matches` compares them (a pre-upgrade payload without the echo is trusted). Gating only the tiles, as first built, drew the last priced position's chart and verdicts beside the default template after a webgui restart. A Calculator hand-off sets the picker to the strategy the legs carry (`sim_view.template_for`). **Strategy line:** a **Set all legs to** expiry select (`leg_editor.apply_expiry`; reverses the 2026-06-24 decision to leave it off this page), an **Edited** chip when the legs leave the template's shape (type/side in the template's qty RATIO + its near/far expiry pattern; strikes never count), and warnings for a short leg outliving its long leg and for net short calls. **What-if:** the Days slider is **fitted to the legs** (`days_range`: max = the longest leg's fractional time to its 16:00 ET close; quarter-day steps within 3 days) with **Now / Halfway / Expiry** snaps, and a readout line interpolates the drawn curve ("At 386.00 on Sep 28: profit $8,240"; "at expiration" once time reaches the last close, because the whole-day step rounds 7.2 days up to 8). **IV shock is a table**, not a chart, with a one-line verdict. **Replay** adds a **Profit / loss** panel (from `sim_replay`'s new `value`/`pnl`), drops Rho from the panels, and puts real times on a category axis. ⚠ **Units:** IV-shock rows and Replay Greeks are **position units** (×100 × qty) since 2026-09-11, marked `units: "position"`; `sim_view.position_units` scales an unmarked (pre-upgrade) payload. ⚠ **The Replay scrubber was stuck at bars 0–1 until 2026-09-11**: `scrub_slider.max = …` set a Python attribute, while `ui.slider` keeps `max` in `_props`. Write `_props["max"]` + `update()` for any slider whose range changes at runtime (the Days slider does the same). Design: [2026-09-11-simulator-friendlier-ui-design.md](plans/2026-09-11-simulator-friendlier-ui-design.md).

## `/options/expected-move`

Expected Move (candlestick price history (6-mo daily) + forward **ATM-IV expected-move cone** to the option's expiration (green/red dashed, √-time fan) + leg **strike lines** (short solid / long dashed, put/call colored) + axis **crosshair** w/ Date(X)+Price(Y) label boxes; opened in a **new browser tab** via stash-handoff from Scanner/Paper/Captured/Calculator, or standalone. **Expiry + strike are chain-driven DROPDOWNS since 2026-08-12** (was free text, where a typo silently produced "No ATM IV for …"): typing a symbol (tab-out/Enter via the shared `bind_symbol_load`) enqueues a new **`em_chain`** command → **`cache:options:em_chain`** (`compute.em_chain_meta`, today→+90d chain reduced SERVICE-side to `{expirations, strikes{expiry: ladder}, spot}` — measured 10.5 MB raw for a 90-day SPY chain vs **28.8 KB** of ladders, which is why this does NOT publish the raw chain the way the Calculator's `calc_chain` does); the expiry list carries a **DTE suffix** (`2026-08-12  (0d)`) so weeklies stay scannable, and strikes are **deduped across call+put** (put-vs-call is the toggle's job, so the ladder doesn't change under it). Picking an expiry redraws; picking a strike/put-call is a **LOCAL-only** repaint via `expected_move_figure(..., legs=…)` — no round trip, since the strike is only a plotLine. **Also since 2026-08-12 the CURRENT-DAY candle is drawn**: Schwab's `periodType=year&period=1` daily history ends at the PREVIOUS trading day, so `compute.today_candle` synthesizes the forming bar from the RAW quote (`schwab_py_client.get_quotes` — the normalized `get_quote` drops `openPrice`; the normalized client stays as a spot FALLBACK), gated on a trading day at/after the 08:30 CT open (premarket `openPrice` is still the prior session's) and no-op'd if the history ever includes today. Schwab's daily-candle epoch is **midnight CT** (verified live), so `_RTH_START`/`_PROJ_CT_TZ` are reused rather than host-local time. This also fixed the cone, which anchored at `candles[-1][0]` (yesterday) while sized from TODAY's spot and so overshot the expiry by a day. ⚠ after 15:00 CT the bar's close is `lastPrice`, which includes post-market prints, and Schwab's high/low may include extended hours — sub-tick on a 6-month chart, documented not fixed. Three page-state traps are commented in `render()`: `state["drawn_symbol"]` forces a redraw on a symbol switch that KEEPS the same expiry string (a shared monthly makes the `.value` write a no-op, so `on_value_change` never fires and the chart would pair the old symbol's candles with the new symbol's ladder), `state["strike_touched"]` keeps a look-back change from reverting a locally-picked strike while still letting an UNTOUCHED multi-leg handoff resend its own legs, and `state["seeding"]` must wrap `.update()` (not just the `.value=` write) because `ChoiceElement._update_options` re-validates and can re-null the value). **⚠ This page's IV + Expected move DELIBERATELY do not match ThinkorSwim, and the difference was measured, not guessed (2026-08-12, PLTR 2026-10-16, 65 DTE) — do NOT "fix" either number to match ToS without first deciding which definition you want.** TWO independent differences that push OPPOSITE ways: (1) **IV source** — `atm_iv_from_chain` reads the single strike nearest spot, which on an equity smile is its **MINIMUM** (measured: 46.08% at K=165, **45.59% at K=170≈spot**, 49.03% at K=175, 48.79% at K=145), while ToS publishes a per-SERIES IV aggregated across strikes and so necessarily sits above the ATM trough (52.11%). Schwab reports the SAME `volatility` for the ATM call and put, so put/call skew is NOT a factor — that's a dead end, don't re-investigate it. (2) **Move definition** — ours is **1 standard deviation** `S·σ·√(t/365)` (a 68% containment band, the correct basis for a *cone*); ToS's chain-header parenthetical is the **expected ABSOLUTE move**, smaller by exactly **√(2/π) ≈ 0.798**, which is what an ATM straddle prices. Reconciliation: 1σ at our IV = **32.90** (what we show) · 1σ at ToS's IV = 37.61 · abs-move at ToS's IV = **30.01** vs ToS's displayed **30.433** (1.4% off, = spot drift between the two readings). **The trap:** the two differences NEARLY CANCEL here (32.90 vs 30.43, ~8%), which is luck, not calibration — on a symbol with a flatter smile our IV would approach ToS's and our move would then read ~25% LARGER. The same `atm_iv` also sizes the drawn cone, so changing the definition changes the chart, not just the text line. The actual ATM straddle mark was 27.25 (real market price, model-free) if a third reference is ever wanted

**A Strategy Tools tab, on the shared position (2026-10-24).** The page moved from the Options strip to `STRATEGY_TOOLS_CHILDREN` (route unchanged) and reads and writes `shared_position` through `merge_view`/`publish_view`: it opens on the position as if handed off (`view_legs` → the strike lines; `preserve_handed_legs` + `handed_legs`/`handed_symbol` keep a Draw on a new expiry drawing them until a strike is picked or another symbol's chain lands); `_enqueue` publishes each draw (its legs only when handed or picked - the nearest-spot default is not a position), `_strike_changed` a picked strike as a one-leg short, and a USER symbol load (`_load_chain(user=True)`) the bare symbol. `merge_view` keeps quantities, prices, share legs and a calendar's far leg; a new expiry moves the legs on the old one and drops their prices; a new symbol keeps the strategy and drops the legs.

**A symbol-only hand-off is valid (2026-09-18).** The Symbol Dossier's link hands
over a symbol with no expiry; the page loads that symbol's expirations and waits for
a pick, where it used to try to draw and toast "Symbol + expiry required." Any
caller handing over a symbol alone gets the same quiet chain load.

## The 2026-09-20 kit migration — Phase 2, the Options tools

The Calculator, the Simulator, the Strategy Finder, Expected Move and Dealer
Positioning went onto `pages/ui_kit.py`, with the three shared widgets they mount
(`entry_panel`, `leg_editor`, `strategy_menu`). **`[calc]` retired** — 33 keys to four
data colours, taking `.calc-v3`, `build_calc_css` and the JetBrains Mono link with it —
which leaves **`[flow]` as the only full page-scoped language in the app**, because its
keys live inside a raw SVG chart fragment.

⚠ **`kit.table` gained `rows_number=`.** The Strategy Finder pages **server-side**: a
510-row answer is ~1.96 MB, so only 50 rows are sent, and `rowsNumber` is what puts
Quasar in server mode. `rows_per_page` alone silently means CLIENT paging, so the kit
now takes both and **raises** if asked for server paging without a page size.

⚠ **Three bugs fixed on the way.** The Simulator's charts never reflowed when they
first appeared (the reflow fired only on a tab change, not on the `set_visibility(True)`
a landing result takes — and a chart that mounts hidden measures 0×0 and stays ~600px
wide forever). Expected Move's chain load and compute raised the same scrim and either
landing hid it. The leg table's remove button came out 24px in a 22px track.

**Dealer Positioning keeps everything that makes it work**, and that is checkable
rather than promised: an AST comparison shows every module-level definition except
`render` byte-identical — `HEAT_STOPS`' transparent zero stop, `interpolation: True`,
the `colorAxis` that must exist at element creation, `_HEAT_PRESS_TOOLTIP_JS`'s three
attachment sites, `_set_chart`'s recreate-on-kind-change, `uniform_strike_grid`, the
constant series count (nine then, eleven now) and the 40/60 flex split. `gamma-xhair-row` survives — it is
the ONLY selector `_CROSSHAIR_JS` queries, and dropping it would kill the shared
crosshair silently. `EXPLAIN_CSS` was **deleted**: thirteen lines injected into every
render, reaching nothing.

## The 2026-09-20 kit migration — the nine screens below

Phases 3 & 4 of the UI consistency work put RRG, Sector Rotation, Sector & Industry,
Bull / Bear, Momentum, the Market Regime Console, the Macro Board, the Symbol Dossier
and the Desk on `pages/ui_kit.py`. Each gained one header line (title · `Updated … CT`
from the view's `:ts` key · actions, primary rightmost), one status line of counts, one
loading region and one toast vocabulary, and each lost its own ground, face and neutral
ladder. **Charts, heat ramps, quadrant hues, regime colours, tone dots and macro tile
colours are untouched.**

⚠ **FIVE wait spinners on these pages had never once been seen** — RRG, Sector
Rotation, Sector & Industry, the Regime Console and Momentum each mounted the scrim
INSIDE the container its own repaint clears, so it was deleted on the first paint and
every Refresh since called `show()` on a dead element. Measured on each pre-change page:
*zero* spinners survive a render. On Sector & Industry the repaint also runs on sort,
expand and collapse, so it died on every interaction. `kit.region` keeps the spinner on
`outer` and clears only `content` — Bull / Bear was the one page that already had that
split, and its own comment is where the pattern came from.

Design: [app-ui-consistency](plans/2026-09-19-app-ui-consistency-design.md); plan:
[phases 3 & 4](plans/2026-09-19-app-ui-consistency-phase34-plan.md).

## `/sentiment`

**The Desk's tiles (2026-12-10, by request).** The three cards draw the Desk's
gauges and the regime block is the Desk's slab tile
([design](plans/2026-12-10-sentiment-dial-tiles-design.md)).
`console_cards`: Market Sentiment is `desk_gauges.sentiment_gauge` (needle =
Day, W / M rim marks), the Bias pill and score, `horizons_text`
("Day 35 · Week 42 · Month 47"), then POSITION SIZE (`t["modifier"]`, moved
from the Bias tile), MODEL CONFIDENCE and COMPONENTS →. Market Trend is
`trend_gauge`, its pill and horizons, the verdict and TREND DETAIL →. Signals is
`momentum_gauge(derived, picture)` with its pill and "3-SESSION CHANGE", then
Yesterday / Change, the ROC/z meters and the divergence box; `signal_tile_rows`
still carries the BIAS row but the card does not draw it (Bias is the Sentiment
needle's own word; a Bias dial was dropped). Gauge SVG ids are prefixed `sg-`
(`GAUGE_UID`) so they never collide with a Desk mounted in another tab.
`console_regime.mount_regime_tile` builds the tile (`regime_strip.mount`) and a
`kit.expansion` "Regime share, lead and diagnostic tags", closed, holding the
LEAD / TIGHTEST TODAY pair, the diagnostic tags, the share table and the
callouts. ⚠ The tile is MOUNTED ONCE by `console_page.render()` and painted in
place by `paint_regime_tile` on every `apply`: the cards and the footer are
rebuilt, but a rebuilt tile would replay the sweep and close the expander on
each 2-minute repaint. Clicking the slabs toggles the expander. The display
derivation is `regime_strip.display` (`desk.regime_display` is that function),
so the console imports no `pages.desk`. A cold page (no composite yet) still
passes the regime, so a regime published first lights its slab. The round
confidence dial (`render_dial_card`, `regime_mark`) is gone from this page;
`console_dial` stays for the rings' arc helpers and the phone image.

**After the close (2026-11-30).** When `cache:sentiment:composite` carries
`held: true` the Market Sentiment and Signals cards wear the reading's own time
("AS OF MON 14:58 CT", `console_page.close_note(as_of=composite_at)`) and the
status line reads "Closing read 14:58 CT" instead of "Next ~". The "Next ~" time
is `composite_at + refresh_sec`, the service's own interval. The band's size
("POSITION SIZE 0.85x", `signal_tile_rows`) was the Bias tile's footer; since
2026-12-10 it is a row on the Sentiment card. The
Components popup's Sector Performance value is `derived.sector_value`, the move
the score was read from, and no longer the hourly sectors view's figure.

**Bias and Momentum (2026-11-30).** The Signals card is four tiles: Bias and
Momentum a row each (`wide` in `SIGNAL_TILE_DEFS`), then Yesterday and Change.
BIAS is `derived.bias`, one of five words (`live_composite.bias_band`);
there is no Strength tile and `derived.signal` is no longer published.
MOMENTUM is `derived.momentum`, the service's word for the three-session change
(`shared.console_read.momentum_word`, bands in `config/sentiment.toml
[momentum]`), and prints `velocity.values.roc_3d`. The Desk's strip shows them as gauges (below).

**The Desk's strip gauges (2026-11-30).** The strip is three gauges,
Sentiment, Trend and Momentum, then the Regime panels (below). The session countdown that led it is in the
app header beside the MARKET pill (`pages/session_clock.py`, mounted by
`main.py` on every page; the Desk draws it in its own header only on the public
origin, which has no app header), and the dealer-data freshness dot is in the
Desk's header beside the Updated stamp. `pages/desk_gauges.py` builds each
gauge's facts (segments, needle position, W / M rim markers, hover) and
`pages/gauge3d.py` draws one SVG, mounted with `ui.html` and replaced only
when it changes. Needle positions are `shared.console_read`'s
(`band_position`, `trend_position`); every gauge runs red to green; Momentum's
is the service's `derived.momentum_pos`, because its bands are Tier-2 config. A
gauge with no reading is dimmed with no needle. Each tile is `min-w-[300px]` with
2px of padding above and below, its title laid over the top-left corner, and
the dial is capped at 285px, about 159px tall; the strip is about 165px.

**The Desk's Regime panels (2026-12-02, replacing the Regime gauge).**
`pages/regime_strip.py`: five glass slabs in the reference animation's order,
Balanced, Whipsaw, Trending, Breakout, Stressed, each with a Material icon ON
TOP and, under it, the `console_read.REGIME_LABELS` word (17px) and its
`REGIME_NOTES` gloss (10.5px) (Stressed's is
FORCED SELLING since the same day; it was VOL EXPANSION). The tile is
`flex-[2] min-w-[540px]`. Drawn in 3D like the reference, from plain elements
and classes: a top-lit gradient face, a light bevel and hairline along the top,
a dark lip along the bottom for the slab's thickness, inset side shading,
chamfered outer ends (`clip-path`), and on the lit slab a `drop-shadow` glow
(a filter, so it follows the chamfer) and a blurred reflection on the floor.
Each slab stacks its dim and lit faces and the sweep fades the lit face's
opacity, because a gradient cannot be transitioned. Since 2026-12-08 the lit
Trending slab wears its direction (`regime_strip._tones`): green up, and down
(the displayed word's arrow is ▼) the theme's loss-red hue at the green's own
lightnesses with a `trending_down` icon, and mixed (the bare word Trending) the
theme's `[semantic] neutral` the same way with `trending_flat`; a turn
recolours in place, no sweep. The lit panel is the service's COMMITTED regime, even
when `unclear` is set; the unclear shell, with no commit, lights none. Each
regime's lit and dim tones are fixed classes. The highlight SWEEPS: a
`ui.timer` steps it across all five every `SWEEP_STEP_SEC` (0.3 s), then
settles, on the first paint and when the commit changes; the 30 s repaint of
an unchanged commit updates only the hover.

Sentiment — nav group **Trend & Sentiment** since 2026-07-11 (three-column top: a **Market Sentiment ring** + a **Market Trend ring** + the **Signals** tile stack. **Since 2026-08-14 the four semicircular Highcharts gauges are TWO concentric SVG rings**, each carrying **Day / Week / Month** on one dial — `rings.ring_svg` (builder removed 2026-09-19 with the rings), mounted with `ui.html` and updated via `el.content`; the Sentiment ring's arcs are the live composite / 5-session mean / full-history mean (`sentiment_arcs`), the Trend ring's are `derived.trend` / `derived.trend_7d` / `derived.trend_30d_ago` (`trend_arcs`). **A horizon with no usable reading draws its track only + an em-dash** — the thing a needle structurally cannot say; see the ring-graphics section below for why that keys on CONFIDENCE, not key presence. **The Today trend reading's state label + regime badge show the FIVE-STATE (direction × aggression) vocabulary** — short labels **Climbing / Stalling / Circling / Gliding / Diving** (the flight words, 2026-09-10 — each carries a hover sentence from `sentiment.TREND_PICTURE`, on this pill and on the Desk's), badge label+description e.g. "Lack of Bearishness — Lower or flat, but sellers aren't pressing — favor PCS" — and the press-and-hold **TREND DETAIL popup gained a "Why" evidence section** (direction/effort/skew/flow/session/rejection/profile/order-flow/option-flow/aggression lines). The **0–100 arc value is unchanged** (still the direction score); the **structural Week/Month arcs deliberately KEEP the old band vocabulary** (structural read = no aggression axis), so the panel carries both. See the root five-state entry above. / component table; the **Signals column is a 1×4 vertical stack of glowing tiles** (BIAS / SIGNAL / YESTERDAY / CHANGE, each icon + letter-spaced label + neon `text-shadow` value + hairline-and-dot rule + footer descriptor; hovering the BIAS or SIGNAL word shows the composite band it covers, from `sentiment.BAND_WORD_PICTURE`, keyed by tile and word, 2026-09-10), with the service's **velocity + divergence lines restored beneath it**; a **"Market Regime"** expander (2026-07-23) = the blended STRUCTURAL read — committed label + confidence, a **transition line** ("Balanced → Rallying · 60%", hidden when stable), **⚠ SUPERSEDED the same day by the Market Regime Console** (see the CHANGELOG entry): the three-column ring/tile top region and the Market Regime expander described in the rest of this row were REPLACED by a single-screen console — header · Sentiment/Trend/Signals cards · regime block (confidence dial + diagnostic tags + ranked share table + callout strip) · footer, in `webgui/pages/console*.py`, scoped by the `[console]` palette in `config/theme.toml`. **Hover the regime word on the dial (2026-09-10)** and a sentence explains what it means and what tends to work in it — `console_regime.py` hangs `pill_tooltip(dial, regime_mix.regime_picture(name))` on the dial itself, keyed by the SAME `regime_mix.REGIME_PICTURE` table the Desk's regime tile uses, so the two screens can never explain one word two different ways; `shared/tests/test_cross_tier_mirrors.py` pins that every word the sentiment service can print (11, including the direction adornments and "Unclear") has an entry. What survives below it: the Daily Sentiment & Trend intraday graphs, the status bar, Refresh, and the Components / Trend Detail popups. The ranked panel below is now rendered BY the console's share table; the description of its logic still holds. Prior text — the classifier's evidence chips, and — **since 2026-08-14, replacing the percent-stacked area chart** — a **ranked membership panel** (`regime_mix.regime_mix_svg` — the SVG builder was removed 2026-09-19; the console's share table renders `regime_mix.rank_rows` — one inline SVG mounted with `ui.html` + updated via `el.content`, the `rings.py` idiom): one row per regime sorted by current share, each with a bar scaled to **the leader** and a sparkline scaled to **its own** range, a change-since-session-open column, and a footer naming the leader's **margin over the runner-up** plus the session's tightest. The stack was the wrong encoding and the live numbers said so — measured 2026-08-14 over 78 samples, the widest swing all day was 9pp, Breakout sat at exactly 0.000 while holding a fifth of the legend, and percent-stacking then *guarantees* the bands fill the height, so the day's two real events (the lead changing hands out of a **0.2pp** gap; Stressed rising from zero to 7.5pp) were both sub-pixel. The margin is a **new** signal: `unclear` measures evidence strength, not how close the top two are, so at 0.2pp the committed label was very nearly a coin toss and nothing said so. Ranking deliberately gives up the old fixed order's stable reading position — with five rows a lead change is rare and is the most interesting thing that happens, so the ORDER is signal; ties break on `REGIME_ORDER` so identical data cannot jitter. `REGIME_ORDER`/`_LABELS`/`_COLORS` moved to that module (re-exported from `sentiment` for its headline helpers). The panel is **width-capped** (`max-w-[720px]`) because a viewBox scales the TEXT too — uncapped at the full ~1100px content width a 13px label renders at ~22px. Reads `cache:sentiment:regime` + `:regime_history` on their OWN 5-min-cadence version probe; "Waiting for regime…" when nothing is published, "Unclear" when the evidence is genuinely weak — see the root Market Regime entry; collapsed **"Daily Sentiment & Trend"** expander = two value-colorized (green/yellow/red) **2-min intraday graphs** (Daily Market Sentiment 0–10 + Daily Market Trend 0–100), rolling **last 5 trading days**, session gaps collapsed, **recorded going forward** by `sentiment_svc` (RTH-gated) into `SENTIMENT_INTRADAY_DB` → `cache:sentiment:intraday_history` (replaced the old 30-day-history line + rolling-avg/velocity/divergence text) — **expanded by default since 2026-07-12**; bottom status bar; **persists across navigation**; **server-side 120s auto-refresh + bridge publish, tab-independent**. **Since 2026-07-12** the Sector & Industry table, Sector Rotation, and the RRG chart are SEPARATE tabs (below) — this page still reads `cache:sentiment:sectors` only to fill the Components popup's Rotation/Sector-Value cells)

## `/sentiment/bullbear`

> **The middle level is GICS SUB-INDUSTRIES since 2026-09-27** (was industry ETFs). The cascade reads the **GICS Map** tab of `sentiment-dashboard/GICS_Classification_Symbols.xlsx` (`sectors_ref.load_gics_map`): 163 sub-industries, 725 symbols. A sub-industry has no ETF, so its row is an **equal-weight basket** of its listed stocks (`compute._momentum_basket`, on SPY's date grid), keyed by its 8-digit code in `symbol` with `basket: true` and its `members`. Its live day move is the mean of its quoted members' (`compute._basket_day_pct`), and the code itself is never quoted. Fewer than `config/momentum.toml [subindustry] min_members` (2) usable members → `excluded` (`too_few_members`); a sub-industry listing no symbol → `no_members`. Basket members clear the ETF (measurement) liquidity floor, stock rows the position floor. Design: [gics-subindustries](plans/2026-09-27-bullbear-gics-subindustries-design.md).

> ⚠ **The map is EMPTY for the first ~3 minutes after a `sentiment_svc` restart, and
> that is not a fault.** `scheduler.loop()` awaits the startup
> `handlers.refresh(bus, with_sectors=True)` *before* creating `bb_task`, and that
> refresh takes minutes (measured 2026-08-20 in prod: service up 13:54:21, first
> self-driven bullbear publish ~13:58). Until then `cache:sentiment:bullbear` does
> not exist at all and the page shows its cold-cache state.
>
> Diagnosing this: the key being **absent** looks identical to a published-but-empty
> tree if you read it as `env.payload if env else {}` — check the TTL
> (`-2` = missing) rather than the payload. And a failing tick is invisible at INFO,
> since `_bullbear_publish_loop` logs at `log.debug`; call `handlers.publish_bullbear`
> directly to see the real error.


Bull / Bear Map — **new 2026-08-19**, the second tab of the **Trend & Sentiment** group
(after Sentiment; third until Market Dashboard left the group on 2026-12-05) and the target of the Desk's eleven-chip sector
strip; design doc: [bull-bear-map](plans/2026-08-19-bull-bear-map-design.md). Tier-1
reader of ONE view, `cache:sentiment:bullbear`. **The organising idea is that "bullish"
is two facts, not one, and every other rotation screen in this app collapses them.**
Each row shows **Trend** (`raw.trend` — the annualised exponential-regression slope of
log(close) scaled by R², signed, absolute, benchmark-free) and **vs SPY** (`raw.excess`
— excess return against the index, signed, relative) as **separate marks that are never
blended into a score**, plus a live **Today** move. Both cascade axes are FRACTIONS
(`sentiment-dashboard/scoring/momentum`) while `day_pct` is already a percent — the page
scales the first two by 100 in `sentiment_bullbear.as_percent` and the third not at all,
which is the kind of unit mismatch that renders plausibly rather than failing. Their
four combinations are the map: **Rising · Leading** (unambiguous strength), **Rising ·
Lagging** (going up, index going up faster), **Falling · Leading** — ⚠ **the trap: down,
but down less, which is exactly the row a relative-strength-only screen paints as a
buy** (measured on the 2026-08-19 payload: 19 stocks and 1 industry sat there) — and
**Falling · Lagging**. A missing axis yields **No reading**, a fifth bucket that is the
ABSENCE of a quadrant rather than a neutral one; ties go the cautious way (a flat trend
is not rising, a zero excess is not leading). The chip **names both axes**, because one
word is precisely the ambiguity the page exists to remove.

**Participation is a third, independent dimension** — the share of a group's
constituents confirming the move — drawn as a breadth bar BESIDE the quadrant and never
folded into it, because it separates two rows identical on trend alone (2026-08-19:
Energy flat on 0.96 participating, Real Estate rising on 0.23). At or below **one
third** the move is thin and **the bar switches to the down hue** to say so — a
judgement, not a fitted number. Sector and industry rows carry it; **stock rows have
none at all**, and that draws differently from an empty bar: no track means "no
constituents / no reading", an empty track means "nothing confirms". ⚠ `participation`
names TWO quantities in the same payload and the wrong one fails silently —
`row["participation"]` is the 0..1 share this page wants, while
`row["components"]["participation"]` is a within-level **z-score**, signed and
unbounded (both written by `services/sentiment_svc/compute._momentum_score_level`); fed
to `breadth_width` the z-score costs every negative row its bar and mis-draws the rest,
with no exception and no blank render. `bullbear.row_participation` exists to be the one
accessor that knows this.

**There is deliberately NO regime headline, and that is the page's central design
decision.** `/sentiment/sectors` and `/sentiment/rotation` already print opposite
risk-on/risk-off verdicts from quantities that are not commensurable (recorded as a
known issue in [CLAUDE.md](../CLAUDE.md); measured 2026-08-17, `+0.37` rendering
"Risk-on" beside `−1.52` rendering "Risk-off"). This page will not add a third: its
headline is **quadrant counts** — "5 of 11 sectors rising and leading" — arithmetic
about the rows on screen, not interpretation. The payload carries `regime` and neither
`sentiment_bullbear.py` nor the Desk strip ever reads it. `bullbear.headline` returns
**`""`** on an empty payload rather than "0 of 0 sectors rising and leading", which
would state a maximally bearish tape nobody measured — so the page has a real
cold-cache state, substituting a line that names the nightly 16:20 CT cascade into the
same slot and hiding the grid. The count strip below keeps all four quadrants **even at
zero** (an empty trap bucket is itself a reading; drop it and "nothing is falling but
leading" is indistinguishable from "that bucket was not counted") and shows the fifth
**No reading** chip only when something really went unscored.

**Two clocks, deliberately, and they fail separately as well as tick separately.**
`computed_at` / `session_date` date the SCORES (last night's cascade — trend and
relative strength need months of history, so there is no intraday version of them);
`quoted_at` dates the day-moves (now). `quoted_at` is **`None` when the live quote call
raised**, and `services/sentiment_svc/compute.bullbear_view` ships the tree anyway: the
cost is one column, not the page, and the page says so rather than calling itself stale.
A malformed tree by contrast RAISES, because an all-None day-move column would hide it.
Tier 2 merges the nightly cascade (11 sectors, 69 industries, 296 stocks on 2026-08-19)
with **ONE batched `/quotes` call** covering all 374 distinct symbols — verified against
the running proxy that 374 return in a single call — deduped because an industry ETF is
usually a scored stock too. ⚠ `schwab_client.get_quotes` returns a **FLATTENED**
`{symbol: {"change_pct": …}}` mapping (`schwab-proxy/proxy_client.py`), NOT a nested
`{"quote": {…}}` envelope; reading the envelope shape yields `day_pct=None` for every
one of the 374 rows, silently. An omitted symbol leaves `day_pct` None → an em dash,
never `0.0`, which would claim "unchanged" — but the converse does not hold, since
`SchwabProxyClient._extract_change_pct` falls through to a literal `0.0`, so a `0.00%`
cell is no proof of a flat tape. Publish cadence is `scheduler.bullbear_due`: **every
~30 s tick whenever the tape is in ANY open session** (regular, GTH or curb — gated on
`market_calendar.session_at`, NOT on RTH, since extended hours are live and a 15-minute
off-hours gate would leave the Today column that stale through exactly the sessions a
reader most wants current), throttled to **once per 5 minutes on a genuinely closed
tape**, where the quotes are frozen and `cache_set(skip_unchanged=True)` drops the write
anyway — the closed tick buys only the `{key}:ts` freshness stamp.

**The tree expands lazily** — the default screen is eleven sector rows; industries build
on a sector expand and stocks on an industry expand, so all 376 rows are never in the
DOM at once. A body that already has children was filled before (that is the cache), and
every branch adds **at least one** child — a note where there is nothing else — so the
"already built" check can never misread; real states it must draw include an industry
with no admitted member stock (3 of 69) and `orphan_stocks`, constituents whose industry
was never scored (10 of 296), filed under the sector rather than dropped. ⚠ that orphan
mechanism is the ADMISSION GATE, not the four duplicate-ETF industries: `compute.
_momentum_universe` puts those in `orphans` rather than `universe["industries"]`, and
`industry_of` is built only from the latter, so a stock whose sole industry is one of
them resolves to `("", "")` and `build_tree` drops it from every row and every count.
No `group=` on the expansions: accordion behaviour would close one sector as another
opened, and comparing two sectors is the point of the tree. **Two repaint paths for the
two clocks**: a version change carrying only new quotes **reprices the day cells in
place**, since rebuilding would collapse every branch the reader had opened, twice a
minute — only `scores_signature` (the two score stamps plus the sector symbols and axes)
rebuilds, and it resets the day-cell registry first, or later ticks write into elements
no longer on the page. Polling is the cheap `:ver` probe every 2 s. **Refresh** enqueues
`refresh_bullbear` on `cmd:sentiment` and raises a scrim bounded by a **clock**
(`REFRESH_WAIT_SEC`, 8 s) rather than an ack — on a frozen tape `handlers.
publish_bullbear` carries the stored `quoted_at` forward, `skip_unchanged`
short-circuits, and nothing on the bus moves at all, so there is nothing to wait for.
**No Highcharts** (it is a tree, and that also dodges the documented mount-hidden
collapse trap). Pure display arithmetic in `webgui/pages/bullbear.py`
(`tests/test_bullbear.py`, browser-free); `webgui/pages/sentiment_bullbear.py` is
widgets and wiring only. The Desk's sector strip reuses that same module's decisions —
`by_strength` ordering, `quadrant`, `breadth_width`, `signed_pct` — so the strip and the
page it links to cannot list the same sectors differently.

## `/sentiment/sectors`

Sector & Industry Performance — **rebuilt 2026-08-17 as a magnitude-forward heat grid** from a supplied design (README + two screenshots); design doc: [sector-heat-grid](plans/2026-08-17-sector-heat-grid-design.md). Tier-1 reader of `cache:sentiment:sectors`, unchanged. **Day / Week / Month are three adjacent filled tiles flush to the right edge**, so the colour band is continuous across a row and down the page and each figure sits *inside* its tile — magnitude is the primary encoding, not a green/red sign on a plain number. **Intensity is normalised per column** against that column's own spread across sectors **and** all industries (whether or not they are expanded — so opening a sector never repaints the rows above it). **⚠ The scale is the column's 90th percentile, NOT its maximum, and that is a deliberate departure from the reference design**: that prototype normalises on the max, which works on its *synthetic* industry placeholders because they cluster near their sectors, but real industry ETFs have a fat right tail — measured live over the 81-row set, one +27.5% Month reading against a 3.2% median pinned all eleven sectors into 4 of the 13 steps, i.e. destroyed the very property ("a column always uses its full range") the design exists to get. On p90 every column spends all thirteen steps; the handful above it saturate. **Below a per-horizon flat band a cell reads neutral** — ±0.50% Day, ±1.00% Week, ±1.50% Month, widening with the horizon so a quiet month doesn't glow merely because a month drifts further than a day. **The ramp is oklch** (L 0.175→0.300, C 0.022→0.110, hue 158 up / 22 down; flat `oklch(0.155 0.004 90)`), authored in that space because "one step brighter" is one step brighter to the *eye* there, and the grid lives at the dark end where an sRGB interpolation bunches; the figure's colour lifts with its tile's intensity. It is **stepped into 13 static classes, not continuous**, per the Tailwind-first rule on data-driven colour. **66px sector rows** carry a **rank line** under the name (`RANK 1 OF 11 · DAY`) that follows the active sort; industries render the same tiles at **34px** behind a hairline indent rule. **Day / Week / Month headers sort** (click to switch, click again to reverse; default Day descending) and the rank line restates itself accordingly. **P/C stays a plain number** tinted amber above 1.5 — it is a ratio, not a percentage change, so a heat tile would invite reading it as a fourth timeframe. **The RRG quadrant column was dropped**: `/sentiment/rrg` and `/sentiment/rotation` show that read properly, and a one-word quadrant beside a colour band had the same misreading problem. Header carries an eyebrow stamp (`MARKET STRUCTURE · AUG 17, 2026` — the market's DATE, still Eastern; `AWAITING DATA` rather than an invented "now" on a cold cache). ⚠ **The clock left that line on 2026-09-20**: it rendered Eastern where every other stamp in the app is Central, so the time moved to the kit header's `Updated … CT` and the eyebrow kept only the date and a regime line (dot + headline + `cyclicals -0.41% vs defensives -0.66%`, on the thresholds the deleted `sentiment.rotation_banner` used. ⚠ **This line can contradict the Sector Rotation tab, and often does** — it reads `sector.rotation.day_spread` (cyclical minus defensive daily *% return*, bands ±0.3/±1.0) while that page reads `assessment.headline.spread` (mean *RS-momentum* spread, threshold ±1.5). Measured live 2026-08-17: **+0.37 → "Risk-on regime" here, −1.52 → "Risk-off" there.** Pre-existing — the old table did the same — and recorded as a known issue in CLAUDE.md). ⚠ **Typography was Instrument Sans + JetBrains Mono from `[sectors].font_url` until 2026-09-20**; the page now wears the app face, and `tabular-nums` on IBM Plex Sans holds the columns (measured: 0.000 digit-width spread). `[sectors]` keeps only `up`/`dn`/`warn`. The grid sits in an `overflow-x-auto` wrapper at `min-w-[860px]` so the band never tears away from its row. Pure transforms in `webgui/pages/sector_heat.py` (`tests/test_sector_heat.py`); the page is widgets + wiring only, and **needs no `ui.add_css` block at all**

## `/sentiment/rotation`

Sector Rotation — **rebuilt 2026-08-17** from a supplied design (`Sector Rotation.dc.html`); design doc: [sector-rotation-board](plans/2026-08-17-sector-rotation-board-design.md). A **pure Tier-1 re-render**: `cache:sentiment:rotation` already carried every field, so `sentiment_svc` was not touched. Three regions replace the old headline-plus-table. **A verdict strip** of three hairline-ruled panels: the regime word with a tone dot and a plain sentence; the cyclical-vs-defensive means either side of a **diverging spread gauge** — a −3…+3 track with both ±threshold triggers ticked, zero marked, and a fill spanning *between the reading and zero* rather than growing from one end (the quantity is signed, so which side of zero it sits on **is** the verdict; a left-anchored bar would encode −3 and +3 as "small" and "large" instead of "opposite"); and the spread itself over a derived sentence saying how far past its trigger it sits. **A flow band**: one segment per rotating sector, `flex-grow` carrying its S&P weight so segment area *is* index share, with the two sides' wrappers also grown by their totals — so the halves are to scale against each other, not merely internally. The split keys on the engine's own `direction` field (not the quadrant), so the band partitions exactly what the assessment called rotating and the two totals sum to the share of the index in motion. A segment under **7.5% of its own side** drops its label rather than clipping it. **Four quadrant panels** (Improving · Leading · Lagging · Weakening — rotation reading order, not alphabetical), each with its share of the index, a fixed blurb, and a chip per sector carrying RS-Momentum and a weight bar; **all bars share ONE scale, the heaviest sector on the page**, so a 2% sector alone in a quadrant cannot draw the same bar as a 32% one. Every panel renders even when empty — a quadrant nobody is in is information, and dropping it would silently reflow the other three. **Retired:** the Full Quadrant Map table (and with it the `RS-Ratio` and `Dir` columns) and the ROTATING FROM/INTO name lists — the band and the panels carry that content, and the band adds the weight the table never showed. The `pairs` field is unused; the "pairing is ordinal" footnote survives. ⚠ **The quadrant palette is page-scoped and deliberately differs from the RRG tab's** — see the CLAUDE.md note. Pure builders in `webgui/pages/rotation_view.py` (`tests/test_rotation_view.py`); the RRG figure builders stay in `sentiment_rotation.py` because `pages/sentiment_rrg.py` imports them. **No `ui.add_css`** — the gauge is absolutely-positioned runtime percentage arbitraries (`left-[…%]`/`w-[…%]`), the documented continuous-value exception

## `/sentiment/rrg`

RRG — **rebuilt 2026-08-17** from a supplied design (`RRG.html`), the third screen from that design project; design doc: [rrg-plot](plans/2026-08-17-rrg-plot-design.md). The Highcharts spline scatter is replaced by a **hand-drawn plot**: absolutely-positioned markers over an SVG trail layer, on four quadrant washes with a fixed crosshair. Highcharts brought a scale model, a legend, a tooltip engine and a reflow lifecycle this needs none of, against the app's documented list of Highcharts traps; eleven markers and forty-four line segments do not justify any of it. Still a Tier-1 reader of `cache:sentiment:rotation` — no service change. **Marker AREA is the sector's S&P weight** (diameter goes as √weight, so a linear-diameter encoding would show Technology as ~10× Utilities rather than the ~16× in area it is), and **each trail is the engine's last five `tail` readings**, fading *and* thinning toward the past — age encoded twice, because either alone is ambiguous against eleven overlapping trails, and together they read as direction without an arrowhead. Three departures from the supplied design, each forced by real data: **(1) the domain is computed, not fixed** — the design hard-codes RS-Ratio 98.9…101.1, and real five-reading tails reach **97.28**, which that window would clip clean off the plot; it is derived from the data, padded 8%, floored at the design's window so a becalmed session cannot zoom into noise, and **kept symmetric about 100**, which is load-bearing because the washes and crosshair are drawn at exactly 50%/50% and an asymmetric window would put the axes somewhere other than 100/100 and silently reassign every sector's quadrant on screen. **(2) The trails are real** — the design generates a plausible spiral with `sampleTail()` and says so in its own footer. **(3) No `vector-effect`** — the design scales a 0–100 viewBox with `preserveAspectRatio="none"` and relies on `vector-effect:non-scaling-stroke` to stop the stroke stretching with it; **that attribute is NOT in DOMPurify's allowlist**, so `ui.html` strips it and every trail renders thick horizontally and hairline vertically. Percentage coordinates on the `<line>`s need neither the viewBox nor the rescue, and leave `stroke-width` in real pixels (guarded by `test_tail_svg_emits_nothing_dompurify_would_strip`, the same invariant `rings.py` carries). **Trails are smoothed** (2026-08-17): each is resampled along a Catmull-Rom spline at `SMOOTH_SAMPLES`=6 sub-segments per span, so a 5-reading trail draws 24 sub-segments instead of 4 straight ones and the width/opacity taper becomes CONTINUOUS rather than stepping once per reading. Measured live, the per-segment turn angle within one trail fell from **max 142° / median 27.3°** to **max 8.3° / median 4.0°**. The curve passes through every real reading — smoothing only chooses the route *between* them — the end tangents are clamped so a trail cannot flare past its own endpoints, and `TAIL_TENSION` is held at the standard 0.5 with a bounding-box test, because a spline that overshoots is claiming the sector visited a position it never held. Cost: 264 `<line>`s / ~34 KB of SVG for eleven sectors, on a page that repaints only on a manual refresh. **Markers are labelled with the SECTOR NAME**, not the ETF code, in the sans face — a proper noun set in a mono ticker face reads as a code. Because a name is ~4× the width of a ticker, the side decision **measures the label** (`label_width_px`) against the plot's right edge rather than using a fixed threshold: "Communication" placed right of a marker at 70% would hang off the plot where "XLC" fitted. Labels are then **decluttered per side** — eleven sectors cluster hard around 100, and without it they overprint into a smear. A tinted verdict strip above the plot carries the regime, its sentence and the arithmetic. Pure builders in `webgui/pages/rrg_view.py` (`tests/test_rrg_view.py`), sharing the quadrant palette with `rotation_view.py` so the two tabs cannot drift (⚠ the **warm-neutral ladder** they also shared was retired 2026-09-20 with `[rotation]`; both now take the app's surface and text tokens). The Highcharts builders this replaced (`rrg_scatter_figure`, `_sector_trace`, `quadrant_label_bands`, `_hex_to_rgba`) and the old local quadrant palette were **deleted 2026-08-17**

## `/sentiment/momentum`

> **The middle level is GICS SUB-INDUSTRIES since 2026-09-27** (was industry ETFs). The cascade reads the **GICS Map** tab of `sentiment-dashboard/GICS_Classification_Symbols.xlsx` (`sectors_ref.load_gics_map`): 163 sub-industries, 725 symbols. A sub-industry has no ETF, so its row is an **equal-weight basket** of its listed stocks (`compute._momentum_basket`, on SPY's date grid), keyed by its 8-digit code in `symbol` with `basket: true` and its `members`. Its live day move is the mean of its quoted members' (`compute._basket_day_pct`), and the code itself is never quoted. Fewer than `config/momentum.toml [subindustry] min_members` (2) usable members → `excluded` (`too_few_members`); a sub-industry listing no symbol → `no_members`. Basket members clear the ETF (measurement) liquidity floor, stock rows the position floor. Design: [gics-subindustries](plans/2026-09-27-bullbear-gics-subindustries-design.md).

Momentum (NEW tab 2026-07-28, `pages.sentiment_momentum`, last tab in the Trend & Sentiment group): the **momentum cascade** — a regime-conditioned momentum score across **3 levels** (11 sectors, GICS sub-industry baskets, and their stocks — see the note above; until 2026-09-27 it was **70** industry ETFs and 311 stocks from the workbook's **Stocks** tab). **Recomputed ONCE NIGHTLY** (`sentiment_svc scheduler.momentum_due`, 16:20 CT weekdays) — daily bars change once a day, so ~390 regressions on the 120 s tick would be waste. Tier-1 reader of **`cache:sentiment:momentum`** (`MomentumSnapshot`): a **regime banner** (favorable / neutral / **suppressed** = momentum-crash risk, plus the lookback that state implies — in `suppressed` the banner is the loud element and the leaderboard dims), a **quadrant scatter** (score x, acceleration y, series per sector; Leading / Improving / Weakening / Lagging — deliberately the SAME four names as the RRG tab, since both are 2x2 strength-vs-rate-of-change scatters in one nav group), a **rank ribbon** over recent sessions, and a **top/bottom-15 leaderboard** showing every component column + a 3-block sector/industry/stock **alignment** flag. Footer counts `excluded` symbols (liquidity / insufficient_bars / no_quote / too_few_members / no_members) with a hover listing them — how a renamed or delisted ticker becomes visible instead of silently vanishing. **NOT a sentiment component**: `scoring/__init__.WEIGHTS` and the bridge are untouched, by design


## `/sentiment/momentum` — 2026-08-17 rebuild

**Rebuilt** from a supplied design (`Momentum.html`), the fourth screen from that project; design doc: [momentum-guided-page](plans/2026-08-17-momentum-guided-page-design.md). Still a Tier-1 reader of `cache:sentiment:momentum` — **no service change**, the design binds to the payload as it already exists. The page becomes a **numbered argument** rather than a dashboard: **(1)** *Is momentum worth trading today?* — all three regime states side by side with the live one enlarged and each carrying an instruction line, then a dispersion strip (percentile + 0–100 bar + the service's own reason). Showing all three states at once is the point: the old banner named the live state and left the reader to remember what the other two would have meant, when the whole premise of the page is that momentum is only tradeable in some conditions. **(2)** *Three levels, and where they agree* — each universe's top-quartile count on a track whose width scales with **√size** (linear would make the stock track 27× the sector track and squash the smaller two to slivers), plus a headline count of stocks where industry **and** sector both confirm — **and, since 2026-08-18, the names behind that count**, ranked, as clickable chips (`aligned_names`). The count says how many tell one story; the value of the panel is *which*, because that is the list you take to Trade Analyzer, and a number with no membership was unactionable. `alignment_count` is now `len()` of that list, so the figure above the chips and the chips themselves come out of one filter. An aligned row exists only at the **stock** level, so picking one **switches the level selector** rather than stranding section 4 on a silent fallback; chips carry a `sector · industry` tooltip, since a ticker alone does not say what it is. **(3)** *Where the names sit* — the four quadrants as counts, shares and the strongest names, replacing the Highcharts scatter; all four render even when empty. **(4)** *What a score is made of* — the **top-ranked** row decomposed into diverging z-score bars (centred, because the sign is the reading; clamped at ±3 where the service caps them). Deterministic on purpose, so the anatomy card and the leaderboard's first row are always the same name. **(5)** *Rank over recent sessions* — a hand-built SVG replacing the ribbon. Then the **limits cards**, which state on the page the four ways this screen can be confidently wrong. **The ranked leaderboard survives behind a COLLAPSED expander** — and **sorts** from 2026-09-20, which it never did before (the kit's table makes every data column sortable; the rows still arrive pre-ranked top-15 / bottom-15) — deleting it (as the design does) turns a screener into an orientation page with nowhere to see which names to act on; leaving it open makes the argument above it read as preamble. ⚠ **Three design assumptions that would have shipped broken**, each caught against the live payload: **(a)** `rank_history` is **ragged** — symbols carry 15/10/7/**5** sessions, and the design's `i/(len-1)*100` would stretch a five-session symbol across the full width as a full-length trend; every series now shares ONE date axis (verified: AWAY has 10 of 15 and starts at x=35.7%). **(b)** The rank domain is **computed, not capped at 21** — live ranks reach 61 (industries) and 272 (stocks), and the most interesting name is usually the one climbing from deep: today GDX 60th→23rd and TER 272nd→52nd, both cut off entirely by a 21-deep window; the bottom tick is always labelled so a 1…272 axis cannot read as ending at 205. **(c)** **`vector-effect` is stripped by DOMPurify** (verified) — the design's `<polyline>` in a scaled viewBox relies on it, so the lines would render stretched; `points` cannot take percentages either, hence percentage-addressed `<line>`s. Pure builders in `webgui/pages/momentum_view.py` (`tests/test_momentum_view.py`); the leaderboard's own transforms stay in the page module. The Highcharts builders this replaced (`quadrant_figure`, `ribbon_figure`, `ribbon_subset`, `quadrant_label_bands`, `_zero_line`, `banner_parts`) were **deleted 2026-08-17**

## `/trade`

**Since 2026-10-13:** the command bar (all four screens) carries **Sector**,
**Industry** and **Sub-industry** after Company, and the Overview's last panel is
**"Top N in <industry>"** in place of "Where it sits among its peers". Both read
the analysis's `classification` block (`services/trade_svc/listed_stocks.py`, from
the listed-stocks file), through `trade_terminal.command_bar` and
`trade_terminal.industry_leaders`. The rank is the file's popularity rank, not the
model's. The panel's heading follows the data, so it is built with
`trade_shell.panel_head` inside a bare `panel()` and repainted.

Trade Analyzer (nav label since 2026-07-11; on-demand single-symbol analysis: **Position (1–8wk)** + **Investor (months+)** Buy/Hold/Sell verdicts w/ score + top reasons + hard gates + expandable factor breakdown. The **Position** verdict is now a **backtested, IC-weighted cross-sectional factor model** (`swing_model.json` artifact → live `swing_model.py` scorer): the headline is the **validated** BUY/SELL/HOLD off a **calibration band** + an outcome line (percentile · expected fwd return / horizon · beat-SPY hit-rate) + a **"Why — validated factors"** evidence expander (per-factor z/weight/contribution/IC + model version & OOS IC), with the **legacy heuristic** verdict tucked into a collapsed expander (Investor unchanged); **MTF EMA alignment** (per-timeframe); momentum strip (RSI/ADX/MACD/VWAP/RelVol); sector strength; **Fundamentals card** (P/E/PEG/growth/ROE/margins via proxy `/instruments`); ~~Markov Forecast card~~ — **REMOVED from the page (2026-06)**: it forecast the LEGACY composite score and so contradicted the validated Position read beside it. `webgui/pages/trade.py` builds no Markov card (nor anything else — its `render` was deleted 2026-09-20, and the four Signal Desk screens are what `main.py` routes); the engine went too on 2026-12-06 (audit DC-201): the `markov{}` contract field, `cache:trade:markov_prior` and `trade-analyzer/src/analysis/markov.py` are gone; **dark-navy "dashboard" theme** (the app-wide surface both entrypoints paint under `ns-app`; the page-scoped `.calc-v2` wrap retired 2026-09-20 with `trade.py`’s unrouted `render`, the last element carrying it); **tab-out (`focusout`) = Analyze** (deduped); **persists last analyzed symbol** + analysis across nav. **Deep Dive + AI Query buttons (2026-08-04)** run the migrated **EquityDeepDive** engine (`services/trade_svc/deepdive/`) for the current symbol: **Deep Dive** opens a self-contained HTML report (technicals + fundamentals/short-interest + options analytics [ATM IV, implied move, max pain, 25Δ skew, IV term structure, cm30 IV, net GEX/flip, OI walls] + IV/RV rank) in a new tab via `/trade/deepdive`; **AI Query** opens a copyable chat-prompt (digest injected, no API call) via `/trade/deepdive-query`. On-demand IV history (`repo_paths.IV_HISTORY_DB`), IV rank "building" until snapshots accrue; `ai_analyst.py` NOT migrated — see the 2026-08-04 Last-updated entry)

## The 2026-09-20 kit migration — Phase 6, the system pages (and the migration ends)

User Manuals, Stop All Services, the EOD Report (**both** frames — `render_detail` is
a second `render()` in the same module), System Status, Settings → General and
Settings → Configuration went onto `pages/ui_kit.py`. **That is every page in the
app**: `test_ui_kit_guard`'s `ALLOWED` holds no pending entry any more, only its ten
written exceptions, and `theme.BTN_3D` / `BTN_3D_DANGER` are deleted. ⚠ `TILE_3D` is
NOT a third dead alias — `options/detail.py` mounts it, and it is its own token.

**Widths are a decision, not a default.** The three **Settings** tabs are `kit.page()`
FULL width, because they are peers in one page and a content column that jumps when
you switch tabs is the inconsistency this work removes; **Manuals** and **Stop All
Services** take `kit.page(width="form")`, a widening from `max-w-2xl` (672px) to
`max-w-3xl` (768px).

⚠ **This is the app's destructive surface, and three of its five destructive controls
asked nothing before.** Every one confirms now, through `kit.confirm(danger=True)`:

- **Status → Restart** on nine of eleven cards, including **this web app** and the
  **proxy**. ONE dialog built at page level and retitled per click — never inside
  `comps`, which is cleared and rebuilt every 15 s, and a dialog deletes itself with
  its slot. `restart_body` is PURE and gives three different bodies: a `self` restart
  names the disconnect, a `proxy` restart WHILE THE MARKET IS LIVE names the
  stack-wide outage, everything else says it is back in ~15 s. The market-hours test
  is `config_editor.market_busy`, **imported lazily rather than restated**, so it
  cannot drift from the warning the Configuration tab already shows for the same
  reason; it never raises, and an unreadable calendar degrades to False.
- **EOD → Generate** names the DATE it replaces, set at OPEN time rather than at
  build, because the dialog is built once and a page can outlive midnight. ⚠ A
  refusal **closes** this dialog — the opposite of terminate's refused TOTP, and
  deliberately: there the reader fixes it by typing a better code, here they cannot.
- **Settings → General → Vacuum** now names whether `--purge` is armed
  (`vacuum_body(purge)`, PURE, reading the same switch `vacuum_command(purge)` does).
  ⚠ The work is NOT the confirm's action: `kit.confirm` holds its dialog open until
  `on_confirm` returns, and a VACUUM runs for minutes, so `_start_vacuum` arms the
  page's own button and hands the work to a once-timer in that button's slot.
- **Configuration → Reset all** (per file) is `danger` now, not a quiet grey link:
  it writes `{}` and every override in that file goes.
- **Stop All Services** needed **no guard exception**. `kit.confirm` already had both
  things it looked to be missing: `handle.content` takes the 6-digit field, and an
  `on_confirm` returning **False keeps the dialog open** — which is exactly the rule
  that closing on a refused code would read as *done*. **Enter now confirms** from
  that field, where it did nothing before.

**Two clocks and a stamp.** `status.py` stamped `datetime.now()` and rendered
`%H:%M:%S` with no zone; the kit header's `Updated … CT` replaced it, **driven by
hand** — `kit.header` binds its stamp to a bus view's `:ts` key and this page's
freshness is a PROBE, so the header takes no `view=` (which also keeps it from
registering a poll timer with nothing to read) and the page calls the public
`set_stamp` from the sweep's own clock, LAST and only on a sweep that completed.
⚠ Putting that `set_visibility(True)` inside `kit.set_stamp` was considered and
**rejected**: a kit edit inside a page phase changes every migrated page for one
page's benefit. And `config_store.save` now writes an **aware Central** stamp, which
`config_editor.change_stamp` labels `CT`; the naive rows already in `changes.jsonl`
render unchanged and are deliberately **not** relabelled.

⚠ **Two defects that were not styling.** `config_editor._paint_footer` **cleared and
rebuilt** the footer — the exact thing `appearance.py` carries a note against — so a
Save or Discard clicked straight after editing a value was gone by mouseup
(`AssertionError: Save changes was rebuilt`); it is built once and MUTATED now. And
EOD's Generate called `generate()` with no snapshot and no `has_data` check, so one
click against a stopped stack replaced that day's real report with a 12 KB document
of empty notes — measured, not inferred.

**Off the event loop:** both EOD frames' eight sequential bus reads plus `generate()`
itself, and Status's seven `read_meta` probes in `_paint_freshness` (`_sweep` had
always crossed `run.io_bound`; that one never did, so it ran on the loop every 15 s
in every open tab).

⚠ **Status did NOT have the cleared-container spinner bug** the nine screens above it
had — its spinner was already a sibling of both repainted containers, the one thing
it got right. `kit.region` now wraps each of the two blocks.

**`EOD_CSS` became `build_eod_css(theme)`** and keeps BOTH destinations: `ui.add_css`
in the two frames (this page's one documented escape hatch) and `wrap_document` into
the standalone `summary.html` / `detail.html` that `/eod/file` serves. Those are raw
documents with no NiceGUI and no app stylesheet behind them, so they are
**recoloured, not deleted and not routed through the kit**, and they carry the font
`<link>` or `font-family` would name a face the file never loads. ⚠ `.pos` / `.neg`
were a FOURTH green/red pair. ⚠ One pre-existing problem is left alone: the report's
widest table forces `.eod-report` to 504px, so at 375px the page scrolls sideways —
in the app and in the exported documents alike.

Design: [app-ui-consistency](plans/2026-09-19-app-ui-consistency-design.md); plan:
[phase 6](plans/2026-09-19-app-ui-consistency-phase6-plan.md).

## `/settings`

**Three sub-tabs since 2026-09-19** (mounted in `shell.subtab_slot()`, breadcrumb
bound): **General** — everything below — **Appearance** (`pages/appearance.py`, the
theme editor lifted out of General) and **Configuration**
(`pages/config_editor.py`). Configuration draws every `config/*.toml` setting from
the `webgui/config_schema.py` catalogue, grouped by purpose (Trade selection · Exits
& trade management · Paper books · Flow alerts · Market hours & schedules ·
Symbols & watchlists · Local market data · Sector map · Commissions, plus Ports and
Environments read-only): plain-English label and help per key, unit suffixes, fractions typed as
percents, inline validation that says why a value is refused, cross-field checks on
Save, a per-key **Shipped: X** chip with a reset button, a per-category reset (it
returns the editable keys only — `config_editor.reset_plan` carries a hand-written
read-only entry such as a `[[feeds]]` list through), a
search box across every setting, and a sticky Save / Discard bar. Save writes only
the differences to `config/local/<name>.toml` (`config_store`, never the tracked
file), logs each change to `config/local/changes.jsonl` (the "Recent changes"
panel), and opens a restart dialog listing the units the changed keys need
(`config_schema.restart_for`; `timers` means `generate_units --install`), warning
during market hours. `test_config_schema.py` fails on any TOML key with no catalogue
entry and round-trips every shipped value through its own field. **Local market
data** (`config/marketdata.toml`) declares no restart (`restart=()`): the proxy, the
scanner and the options service read it when they use it, so a save applies at once.
It ships with `mode = "shadow"`.

General — the original page. Settings (GUI prefs via `app_settings`: scanner **audio alert** on/off + sound + volume, only-during-market-hours, min-score-to-alert; desktop-notification toggle + permission grant + Test sound; ticker toggle/speed (the theme editor moved out to the Appearance sub-tab on 2026-09-19); **API usage** (2026-07-13) — outbound Schwab API-call counts Today / last 7 / last 30 days, read off-thread from the proxy's `GET /stats/api_calls`, **plus an "Answered locally today" row** (`store.served_locally` — requests the proxy answered from its own market-data store, so they are NOT in the Schwab counts; zero while `config/marketdata.toml` `mode` is `shadow` or `off`; the row is drawn only when the proxy reports the field, and `settings.plan_stat_cells` builds its cell on the load that first reports it), **plus Claude (Anthropic) call counts** from the cross-tier `shared/anthropic_counter.py` store (`shared/data/anthropic_call_counts.db`, WAL — recorded immediately before every `messages.create` at each API-key call site; services need a restart to start counting) (counted per actual HTTP request at the marketdata rate-limit chokepoint + the trader loop → per-day rows in `schwab-proxy/data/api_call_counts.db`, forward-only; requires a proxy restart to start counting); **Maintenance** (2026-07-13) — a confirm-gated **Vacuum GEX history DB** button (optional purge-first switch — ⚠ since 2026-09-20 the confirm NAMES whether that switch is on, since it deletes every saved session but the last five) that runs `tools/vacuum_gex.py` as a subprocess off-thread and prints the before→after size — the tool still refuses while the collector is active)

Appearance (`pages/appearance.py`, 2026-09-19) — every colour and font in **nine
groups that follow the app's design standard, not `config/theme.toml`'s sections**:
Surfaces · Text · Fields · Buttons · Status colours · Charts · Dealer Positioning ·
Type · Menu. **Dealer Positioning (2026-10-11)** is `[gamma]`'s eight colours in two
rows of four (`GROUP_ROW_SIZE`), with what they are under the heading (`GROUP_HELP`,
which is NOT `GROUP_NOTES`: its ramp IS in the preview, drawn by
`gamma_heat.ramp_svg` from the unsaved colours). It is the one page-scoped section
on this screen, by the user's request. A group
is a DISPLAY mapping over existing keys (`appearance.GROUPS`), so the TOML never has
to move for the screen to make sense, and `test_appearance.py` pins that every key of
`EDITABLE_SECTIONS` appears exactly once — a new theme key cannot ship without a place
here. Colour swatches / text fields / menu rows, `theme.knob_label` labels. Editors
left, a **live preview** right that draws the kit's own pieces from the EDITED tokens
(the saved values with the unsaved ones laid over), which is the only place an unsaved
colour can be seen — the theme loads once at startup. ⚠ **Three groups say so under
their own heading** (`GROUP_NOTES`): Charts colours are Highcharts option dicts, the
Menu is the shell around this page, and only two of Type's eight knobs are drawn — a
group that later grows a preview drops its entry. A sticky footer carries **Reset to
shipped values** (confirm-gated, `theme.reset_theme` drops the override), the unsaved
count, **Discard** and **Save changes** (`theme.save_theme_values` → the
`config/local/theme.toml` override, never the tracked file; a failed write is reported
rather than swallowed), and the shared pending-restart banner offers **Restart now**
(`config_editor._restart_webgui`, a `systemctl --user restart` of this app).

## `/portfolio`

**Holdings is by account (2026-11-24).** One card per linked Schwab account,
then Shares / Options / Other tables inside it. The rows are the service's
(`cache:portfolio:positions` → `account_groups`), built by
`portfolio-analyzer/src/grouping.py` + `view_model.format_account_groups`.

- **Fetch.** `portfolio_svc` asks for each account's positions itself
  (`PortfolioData.get_account_positions` → the proxy's `/positions/{hash}`, the
  same calls the merged `/positions` made) and folds them with
  `shared.positions.merge_positions`, the proxy's own rule, for everything keyed
  by symbol: Sectors, the baselines, Performance. If the per-account fetch
  fails, the build falls back to the merged route and Holdings shows one
  *All accounts* card, with a note in the status line.
- **Names.** An account is shown under its alias from
  `config/local/live_orders.toml` `[[accounts]]` (matched on `last4`), else
  *Account N* in Schwab's order. ⚠ Never the digits: `cache:*` is publicly
  readable, and `account_label` is where the number is dropped.
- **Order.** Schwab's own, except that an account whose name holds a word from
  `config/portfolio.toml` `[holdings] last` (shipped: `IRA`, whole word, any
  case) comes after the others (`shared/portfolio_config.order_accounts`, in
  `fetch_accounts`). An IRA with no alias is *Account N* and does not move.
- **Spreads.** Within one account, underlying, expiration and right, the
  legs the account's own orders name together pair first (`stop_alerts.ordered_pairs`), then the
  long/short pair with the closest strikes, one contract for one;
  a remainder stays a single option, its money split by contract count. Credit
  or debit by the strikes. No calendars.
- **Combined spreads (2026-12-01).** `grouping.combine_spreads` then makes two
  spreads of one account, underlying, expiration and contract count ONE group:
  a debit and a credit spread of one right sharing the short strike with equal
  wings is `kind = "butterfly"`; a put credit and a call credit spread, put
  short at or below call short, is `kind = "condor"` (label Iron Condor, or
  Iron Butterfly on equal shorts; `right` None). The body's two parts are
  merged back into one leg. `group_positions` reads the switch
  (`[holdings] combine`) itself, once, because the Options table, the stop
  monitor and the progress reader find a row by its index and must group
  alike. The row carries `strike_parts` (`[{text, short}]`, ascending) and the
  strikes slot draws each in its side's colour; entry and mark are the net
  (`grouping.net_entry`). `stop_alerts._trade`, `rescue_spec` (a butterfly as
  the range family with `legs`, an iron condor as `IC`) and
  `tos_rescue.held_legs` read the new kinds.
- **Backspreads (2026-12-24).** A credit spread and an equal number of spare
  contracts of its long leg (short one, long two) is `kind = "backspread"`,
  under the same switch. Credit or debit comes from the opening prices, and its
  mark is SIGNED: below zero, a credit one pays to close, which every other kind
  treats as a bad quote. The strikes cell reads `7,430.00 / 7,455.00 ×2`. The
  rescue engine has no family for it, so no Rescue or Review button. Any other
  ratio, and a front ratio (short two), stays apart.
- **Live.** `live.apply_tick` updates `model["accounts"]` by the same rule as
  the holdings, so a card and the whole-book rows cannot disagree between
  rebuilds. ⚠ The stream is Schwab's EQUITY stream: `stream_symbols` leaves
  option legs off it (it answered them with zeros, and every leg read value 0,
  P/L minus its cost), and `apply_tick` ignores a `last` of 0 or below and
  never touches an option row.
- **Live option marks.** A second thread streams the option legs on
  `/stream/options` (`option_stream_symbols`); the proxy's option tick carries
  Schwab's `MARK` (field 37). `apply_option_tick` sets the leg's value to
  `quantity x mark x 100` and moves its day and unrealized P/L by exactly the
  dollars the value moved since the last REBUILD (`rebuild_base` on the row),
  so they stay on Schwab's own basis (a position opened today keeps its entry
  as the day basis). A mark of 0 or none is no reading. Both threads share one
  stop, so a rebuild restarts both; only the equity one drives the live badge.
- **Colour and 0 DTE.** The service tags each P/L with `*_tone` (pos / neg /
  flat, under half a cent is flat) and each option row `expires_today` (the
  Central date); the page maps them to fixed classes (`stamp_rows`,
  `TONE_CLASS`, `EXPIRY_TODAY_CLASS` = the amber badge) through cell slots.
  ⚠ A totals value carries exactly one `text-[...]` class: with two, the
  stylesheet order picked the plain one and the colour never showed.
- **Free Cash and Net Liquidity (2026-11-25)** lead each card's totals line.
  The cash is Schwab's `currentBalances.cashBalance`, read by the proxy from the
  SAME `?fields=positions` response (`_normalize_balances`, no extra call) and
  carried as `cash` on each `model["accounts"]` entry; Net Liquidity is
  `cash + the account's market value`, so it moves with every tick. No cash
  (an older proxy, the merged fallback, a non-finite value) is a dash for both,
  never a zero and never the market value alone.
- **The columns (2026-11-25)** are the operator's: Shares = Symbol, Name, Shares,
  Current price, Trade Price, Unrealized P/L $ / %, Day P/L; Options =
  Name (underlying + strategy), Strikes, Expiration, Contracts, then the same
  five. The service formats them (`view_model.SHARE_COLUMNS` / `OPTION_COLUMNS`).
  Change % (the price's move against the day's basis) was DROPPED 2026-12-19 at
  the operator's word: on a short position it read the wrong way round, and
  Day P/L says the day in money. On a trading day an OPTION leg's
  `day_pl` is not Schwab's `currentDayProfitLoss` but rebuilt by
  `src/day_pl.py` (`compute._rebuild_day_pl`, 2026-12-02): market value now −
  (quantity − today's signed fills) × the contract's quote `closePrice` × 100 −
  today's net cost. Fills are each account's `/transactions` of the day, read
  with its positions; the closes are ONE `/quotes` call. Unknown fills keep
  every Schwab figure of that account; no close keeps a held leg's. ⚠ Some
  time after the close Schwab's `closePrice` becomes TODAY's close (equal to
  the mark at 21:39 CT on 2026-12-02, so every held leg read Day P/L 0):
  `services/portfolio_svc/prior_closes.resolve` keeps the closes read from the
  open to `session_close_on` (in `portfolio-analyzer/data/prior_closes.json`,
  so a restart keeps them) and after the close uses only those; before the
  open the quote's close is still the prior one.
  A leg two spreads share is split by its LOTS (`src/lots.py`, first in first
  out over `[holdings] lots_lookback_days` of fills, used only when they
  rebuild Schwab's quantity exactly): each pair takes the lots opened the same
  day as its other leg first, at their own price and day, the fees spread per
  contract. With no lots the split is by contract count. Unrealized % is `pl_fraction`: P/L over
  `|market_value - total_pl|`, the cost or the credit. The Name is Schwab's
  `instrument.description` off the positions call; a share with none gets one
  from ONE batched `/instruments?projection=symbol-search` call for the symbols
  not yet named this process (`compute._fill_names`, cached in `_NAMES`; never
  `/quotes`, which the proxy fetches with `fields=quote` and so carries no
  name; Schwab's positions name ETFs but not common stocks), and a
  failed lookup is a dash. vs Sector and Since Purchase left the Holdings
  cards (vs Sector is on Performance). Change %, both P/Ls and P/L % are
  coloured by `<field>_tone` (`TONED_FIELDS`). The two tables of one account
  line up. **Each table keeps its sort (2026-12-02)**: NiceGUI holds a
  table's sort on the element, so every table built again (a reload, the
  cards rebuilt when `account_layout` changes) came back in the default
  order. `keep_sort` builds each table with its last sort from
  `app_settings["portfolio_sort"]` (keys `OPTION:<account>`,
  `HOLDINGS:<account>`, `sectors`, `performance`) and saves each sort click;
  a cleared sort is removed. `COLUMN_WIDTHS` gives each column a percent (each table sums to
  100, the six shared figure columns match, Shares sits over Contracts) and
  the q-table carries `[&_table]:table-fixed` - on the TABLE: Quasar's
  `table-class` prop lands on the scroll wrapper, where it does nothing.
- **Unrealized P/L** is the column once called Total P/L: Schwab's open P/L
  since entry, on the position still held. The page rebuilds the cards only when `account_layout` changes (an
  account or a table appears or goes); a tick writes rows in place.
- **Trade progress (2026-11-29).** The Options table's last column, Progress.
  `services/portfolio_svc/progress.py` (attached in `handlers.publish_current`)
  puts `verdict`, `verdict_tone`, `verdict_detail` and `coming_tone` on each
  option row whose trade it reads, finding the row by `row_id` (`a<n>:opt:<i>`,
  the i-th option group of the n-th account). The page maps `verdict_tone`
  (pos / neg / warn / flat) to a fixed class (`VERDICT_CLASS`), shows
  `verdict_detail` (where it stands, then what is coming up) as the cell's
  tooltip, and adds an amber mark when `coming_tone` is `warn`. A row with no
  reading shows a dash. `account_groups[*].progress_rows` is still published
  (the dividend pull reads its underlyings) but the page draws no table from it.
  The Shares table ends in an empty `pad` column as wide as Progress and the
  Rescue column together, so the two tables' figure columns stay in line.
- **Exits button (2026-12-19).** In the same last column, left of Review (the
  column is 15% wide for three buttons). `progress.exits_cells` puts `exits_spec`
  (`symbol`, per-unit `legs`, `contracts`, `price` = the row's opening price,
  `debit`, `missing` ⊆ `limit`/`stop`, `title`) on a trade the stop monitor's
  order book says lacks a working stop or a working closing limit
  (`Monitor.exits_of`, from `stop_alerts.working_stops` / `working_limits`). No
  spec when both are working, or when the orders are unknown: the account is in
  `[stop_alerts] skip`, the mode is not `schwab`, or the read failed. A click
  opens the page's ONE `fill_banner.exits_dialog`, filled by
  `tos_exits.for_row(spec, live_order:fills)`: priced off a matching watched fill
  (same root and legs), else off the row's price.
- **Order filled banner (2026-12-19).** Not on this page only: `main._layout`
  mounts `pages/fill_banner.py` on every private page (never `live_main`). It
  watches `live_order:fills` (published by `options_svc`'s fill watch), shows
  the newest fill younger than `[fills] banner_max_age_min` while live orders are
  not off, and opens the exits dialog by itself once per fill per process,
  closing the ticket window that sent that fill (`fill_banner.close_ticket`).
  Its **Exit orders** button opens the dialog and clears the banner.
- **Rescue button (2026-12-01).** The Options table's last column, `rescue`.
  `progress.rescue_cells` puts `rescue_spec` (the ad-hoc rescue spec, from
  `portfolio_svc/rescue_spec.py`) and `rescue_title` on a row whose verdict is
  in `config/portfolio.toml [rescue] verdicts`; the slot draws the button only
  where `rescue_spec` is set. A click emits the row; the page enqueues
  `rescue_adhoc` with `slot = "portfolio"` on `cmd:options` and a 1 s poll
  paints `options:rescue:portfolio` into ONE `kit.info_dialog` built at page
  level. The poll paints only after the key's version has moved past the one
  read at the click AND the advisory's symbol and strategy match the spec
  (`rescue_answers`), so an older trade's menu is never shown. The cards are
  `rescue.render_candidate_card`; its `footer` draws the Copy buttons from
  `tos_rescue.orders(spec, candidate)`. No Apply: the positions are real.
  Each candidate's `outcome` and the advisory's `hold`
  (`options_svc/rescue_outcome.py`) are drawn by `rescue.draw_outcome`: on the
  card under the cash row, and above the cards as "If you do nothing". The
  advisory's `verdict` (`options_svc/rescue_verdict.py`, None unless the menu
  has both a condor and a butterfly conversion) is drawn above the cards by
  `rescue.draw_verdict`, here and on the private Rescue page; the public form
  never carries it. A card whose worst case is below the hold's (or unlimited
  where the hold's is not) carries the `RAISES_RISK` badge
  (`rescue.raises_risk`, `card["raises_risk"]`). `tos_rescue._split` counts
  what each contract still holds, so a roll one width over (selling the held
  long's strike twice) is one close and one open.
- **Review button (2026-12-02).** In the same last column, beside Rescue (one flex row, `justify-between`: Review on the left, Rescue at the far right in the kit's `danger` ghost style; the column is 11%):
  `progress.review_cells` puts `review_spec` on every option row the rescue
  engine can read (`[review] enabled`). A click emits the row; the page sends
  `trade_review` with `uuid4().hex` as `request_id` on `cmd:options`, and a 1 s
  poll paints `options:trade_review` into ONE `kit.info_dialog` only when the
  answer's `request_id` is the click's (`review_answers`). `review_sections`
  turns the answer into the read, the watch line, the picks resolved to their
  moves, the other moves (folded open when there are no picks) and the facts.
  Each move is drawn by `rescue.render_candidate_card` with its id in the
  title and the same `tos_rescue` Copy buttons. While a click waits the poll
  reads the whole answer every tick (about 10 KB) and is NOT gated on the
  `:ver` counter, which `cache_set` moves before the payload lands. After
  `REVIEW_WAIT_SEC` (240 s) it stops and the dialog says no review came back
  (`REVIEW_LATE_TEXT`); an answer that fails to draw says so
  (`REVIEW_FAILED_TEXT`). The click, the answer and either failure are logged
  to `logs/webgui.log` (`webgui.portfolio`), with the request id. The answer's `session_note` (market closed) is
  `review_sections`' `session`, drawn in the warning colour above the note.
- **Strikes and expiration.** An option row carries `strike_short` and
  `strike_long` (each `""` when it has no such leg) beside the `strikes` text;
  the page draws the short one red and the long one green. `expiry` is the date
  with the days left in parentheses.
  A verdict that changes also pushes once (`progress.Notifier`, category
  `portfolio_progress`), and a scheduled summary of all of them is pushed
  (`digest.Digest`, category `portfolio_digest`); neither is on the page. The
  **Coming up** column is the row's `coming` text, amber when `coming_tone` is
  `warn` (`services/portfolio_svc/events.py`; a warning is also pushed, category
  `portfolio_event`). The row's `underlying` is read by trade_svc's dividend pull.
- **Stop notices (2026-11-29)** are not on the page: `portfolio_svc` reads the
  same in-memory model the Holdings rows are built from, every
  `config/portfolio.toml [stop_alerts] interval_sec` in the regular session
  (`market_calendar.is_session_open`), and pushes to the `portfolio_stop`
  category when an option row's mark is close to, then through, its working
  stop order at Schwab (each watched account's orders read every `orders_sec`
  through the proxy's `GET /orders/{hash}`; a trade with none is judged against
  `fallback`, a computed stop) (`services/portfolio_svc/stop_alerts.py`). A
  trailing order's level is its `activationPrice` (Schwab sends no `stopPrice`
  with one). A closing order filled since the positions were read
  (`PortfolioState.positions_at`) ends the trade: it is not judged, its row's
  Progress keeps the dash, and a filled STOP pushes once. Outside the session
  the orders are read every `[refresh] offhours_sec` and nothing is judged. It writes
  no cache view; its memory is `portfolio-analyzer/data/stop_alerts.json`, and
  an account's hash stays in the service's memory.

## `/eod` · `/eod/detail`

EOD Report (pure-webgui aggregator over the `options:*` caches. **Summary** = headline tiles + a **verbose Daily / Weekly(WTD) / MTD performance** block **per book** — the manual paper book (`options:paper_trades`) and the captured signals (`options:captured_perf`, one contract per signal) shown separately (realized P&L bucketed by **exit** date; opened by **entry** date - no credit column since 2026-10-27, it netted debits as negative credits; a per-book now-line = equity/session-P&L/open-unrealized/open-count). **Detailed** = the same performance + **trade-type breakdowns** (by **strategy** PCS/CCS/IC, by **0-DTE/Swing**, by **status** Open/Closed/Expired) for each book + full trade/scanner/captured tables. **Navigation**: a jump-link **TOC** + every section in a native **`<details>`** (collapsible, **no JS** — works in-app AND in the exported files). **Generate** snapshots the caches → standalone `summary.html` + `detail.html` archived under `webgui/data/eod/<date>/`; `/eod/file` serves them raw. **Since 2026-09-17 it ALSO runs itself at 15:15 CT on every trading day** — `trading-<env>-eod-report.timer` → `tools/generate_eod_report.py`, which imports these same builders (a Tier-2 slot could not: the builders are Tier-1, and the webgui's only timers are per-client `ui.timer`s, so an in-app schedule would mean "15:15 if a tab happens to be open"). ⚠ It **writes nothing and exits non-zero** when every cache read was empty — every builder here degrades to an empty note, and the archive overwrites per DATE, so an unattended run against a stopped stack would replace the day's real report with a complete-looking empty one. ⚠ **The Generate BUTTON made no such check until 2026-09-20** and so destroyed the day's report with one click; it now reads the snapshot itself, refuses through a warn toast when `has_data` says every options cache came back empty, and confirms before writing at all. The gate is deliberately NOT inside `generate()`: the tool's `--allow-empty` is a real escape, and a gate one layer down would take it away. No `Persistent=` on the timer: the report is named for the day it is generated ON, from LIVE caches, so a catch-up run cannot recover the missed day — it would write the NEXT day's date off pre-open caches. Pure builders (`normalize_trades`/`period_buckets`/`breakdown_rows`/`performance_table_html`/`breakdown_table_html`/`toc`/`details_section`) unit-tested. Realized reads `$0`/`—` until trades close — by design, not a bug)

**Trade ideas on `/eod` (2026-10-20).** `_books` returns THREE books: *Manual paper* (the Ledger without its `source == "trade_idea"` rows - `split_ledger`), *Captured signals* and *Trade ideas* (those rows alone, normalized as a ledger book, no account snapshot, so no equity line). The *Paper Trades* table (`paper_section`) and the *Paper trades* tile count only `split_ledger(...)[0]`, the user's rows. A summary tile shows today's closed idea P&L and the count closed. `/eod/detail` gains a **Trade ideas** section (`idea_section`): ideas posted today (time posted, structure by name - the row's `idea_label`, else its key, since Tier 1 has no key-to-name map - grade, entry and exit under `IDEA_ENTRY_COL` / `IDEA_EXIT_COL`, the reason in words (`reason_words`), time held in words (`held_words`), worst point in dollars and as a percent of max loss, result; `tools/weekly_idea_review.py` prints with these same helpers), ideas closed today that were posted earlier, and open ideas at their last mark, with closed P&L for the day, week and month and the open trades' unrealized total on its own line, never in those totals. The percent is `mae_pnl / (max_loss_per x 100) x 100`, a one-line copy kept in `eod.py` because Tier 1 may not import `shared.idea_review`. `TRADE_IDEAS_NOTE` states the basis: realized P&L and the closed count include only closed ideas, while Opened counts every idea by its entry date, open ones too. A **Weekly idea review** button (`WEEKLY_TIP`) opens `/eod/weekly`.

## `/eod/weekly` · `/eod/weekly/file`

Weekly idea review (2026-10-20; `webgui/pages/idea_review.py`). Registered in `main.py` under `_layout("/eod", "Weekly idea review")`, so it lives in the EOD Report's tab group with no left-rail entry of its own; the route is reached from the **Weekly idea review** button on `/eod`, whose **EOD Report** button leads back. The page lists the weeks that hold a written review (`archive_weeks`: a folder `webgui/data/idea_review/<YYYY-Www>/` with a `report.html`; newest first), a **Week** dropdown (`week_label` prints the ISO week with its Monday-to-Friday dates), an *Open in a new tab* link and the chosen review in a sandboxed `<iframe>` (`sandbox=""`, no script, because the document includes text a model wrote). With no review yet it shows `EMPTY_TEXT`. `GET /eod/weekly/file?week=YYYY-Www` (`main._serve_weekly_file`) serves the document raw so its own `<style>` applies (`ui.html` would strip it); `report_file` checks the `\d{4}-W\d{2}` shape with `fullmatch` BEFORE touching the disk and the result must be a regular file, otherwise a 404 page. The route is behind the login like every `/eod` route. The webgui never imports `tools/`, so `ARCHIVE_ROOT` is resolved here the way `pages/eod.py` resolves its own, and a test on each side pins the same folder (`webgui/data/idea_review`). The document is written by `tools/weekly_idea_review.py` (`trading-<env>-idea-review.timer`, `[slots.idea_review]` 15:30 CT, Mon-Fri; it writes only on the last trading day of the ISO week), from the Ledger view in Redis: Claude's assessment and suggestions (each figure checked to be one the app computed - a suggestion's against the facts it cites - but not its subject, as the page's `NOTE` says; or one line saying it is missing, exit 3), this week's closed trades with ratings, the open trades, and group tables for the week and all time. Hover help is keyed on `/eod` (`HELP_MD["/eod/weekly"]` exists but is unreachable by hover).

## `/market`

**Menu: its own rail row, directly under Desk (since 2026-12-05; it was the first Trend & Sentiment tab before).** The browser tab, the rail and the header read "Macro Board" (the rail said "Market Dashboard" until 2026-12-06, audit UI-01).

Macro Board — **"Macro Board" visual redesign (2026-08-15, presentation-only; see CHANGELOG)**: page-scoped `[macro]` theme section (like `[console]`), notched clip-path panels + tiles, per-category accent bars, magnitude-scaled heat wash, a top rail (**breadth meter** / A-B **skin toggle** persisted in `app_settings.macro_skin`). ⚠ **The wordmark, the "STREAMING" dot and the clock went on 2026-09-20** — the dot was a static claim the page could not back, and the clock rendered naive machine-local `%H:%M:%S` — one of the two clocks in the app that were neither Central nor a data stamp, System Status holding the other until Phase 6; the kit header's `Updated … CT` replaced both, and **flash-on-change** (ignition bar + price flare fired only on tiles whose value moved — server-side `tile_signature` diff + a batched JS reflow-retrigger). Two skins: A Instrument (default) / B Heat Lattice. Direction/flash/wash colour keys on the polarity-aware `color_state` (NOT raw pct), wash magnitude on `|%change|`. The ONE `ui.add_css` block (`theme.MACRO_CSS`) carries only the **data effects** — the ignition bar, the price flare, the Skin-A wash, the Skin-B heat fill and its bloom, and the Skin-B legibility ramp — plus `prefers-reduced-motion`; everything else Tailwind. ⚠ **The notches, accent bars and radial ground went 2026-09-20**, but the `.macro-board` / `.macro-a|b` wrapper classes STAY on the kit page column: every data rule is scoped under them and dropping them as "chrome" would kill the effects with them. Data/grouping/cadence unchanged. (3-tier, `services/market_svc` :8215: a live grid of ~48 macro tickers from `symbol_categories.csv`, grouped into a **framed panel per category** laid out macro→tape→rotation (Volatility/Options-Sentiment/Internals/Currency · Cash-Index/Futures/Broad-ETF/**Top 10** · Sector/Thematic/Fixed-Income/Crypto/Commodities (named Metals until UNG joined GLD/SLV/COPX on 2026-11-17)/Countries; the Factor / Momentum frame (MTUM, SPMO) was dropped 2026-09-27 as a near-copy of the semis tiles, and Currency gained FXY/FXE/FXB beside UUP the same day). Each **tile** shows symbol + description (hover tooltip) + last + net/%-change on a **semantic risk-on/off colored background** (green risk-on / red risk-off / grey no-data, intensity by magnitude) — **polarity-aware** (VIX/SKEW/put-call/TLT/UUP/FXY shade RED on up-moves). The **Top 10** frame (renamed from "Magnificent 7" on 2026-07-21) leads with a **composite `BIG10` tile** = the equal-weighted avg day %-move of its **10 members** (NVDA/MSFT/GOOGL/AMZN/META/AAPL/TSLA + AVGO/PLTR/AMD) + a breadth subline (e.g. "8/10 up"), colored by the avg (a `kind="basket"` tile whose members are also its 10 constituent tiles). **Per-symbol premium sublines (2026-07-21):** the SPX/NDX, SPY/DIA/QQQ/IWM and Top-10 tiles carry a small **call/put PREMIUM skew** line ("Call 37%"/"Put 11%", from `cache:options:matrix` rows' `call_prem`/`put_prem`), the BIG10 tile shows the **dollar-weighted net of its 10**, and **every tile is a fixed 137x86 (152x96 until 2026-11-17, cut 10% at the same font sizes) so a frame's tiles are all the same size** whether or not they have the subline. `market_svc` polls the proxy's raw `/quotes` on a **~2 s RTH cadence** (5 s off-hours — futures trade ~24h so off-hours stays snappy), normalizes change across INDEX/EQUITY/FUTURE, computes the `$ADVN-$DECN` breadth spread + the `MAG7` basket, and reads the app's own cap-weighted put/call from `cache:sentiment:composite` **+ the dollar-weighted call/put PREMIUM skew ("Net Prem" tile) from `cache:options:matrix`→`premium`** (added 2026-07-21; "Call 46%"/"Put 22%" + a net-$ subline, a money-weighted P/C over the ~45 collected symbols, NOT net buying) → publishes `cache:market:dashboard`; the page version-polls + **updates tiles in place** (no per-tick rebuild). **Five frames are LEADERBOARDS** (four from 2026-08-05; **Broad-Market ETF** joined **2026-08-19**) — **Broad-Market ETF**, **Top 10**, **Sector SPDR**, **Thematic / Industry ETF** and **Countries** are emitted **ranked descending by day %-move** (`symbols.SORTED_CATEGORIES` + the pure `compute.rank_tiles`), with the **BIG10 composite PINNED leftmost** (it carries its members' average as its own `change_pct`, so it would otherwise sort into the middle of them) and no-data tiles last; **every other frame keeps its curated symbol-map order by design** (Volatility's VIX-then-tenors, Cash Index pairing with Futures — that layout IS the information). The rail's **advance/decline meter counts only those four equity frames** (`market.BREADTH_CATEGORIES` — Broad-Market ETF · Top 10 · Sector SPDR · Thematic / Industry ETF), skipping the BIG10 basket so its ten constituents aren't double-counted; over the whole board a bid VIX, a stronger dollar and a rallying Treasury all counted as *declines*, cancelling the equity selling out on exactly the sessions the meter should read hardest. The page mirrors the rank as a Tailwind flex **`order-N`** class (`market.order_class`), swapping the **tracked-previous** class in place, so a re-rank is one class swap and never rebuilds the board. **CSV→Schwab symbol map** handles the translations (`SPX`→`$SPX`, `VIX`→`$VIX`, the front-month future's `/ES[Z26]`→`/ESZ26`, worked out from the date by `symbols.symbol_map()` over `shared/futures.py` and rolled `[futures] roll_days_before_expiry` days before expiry) + **equivalents for symbols Schwab can't quote** (`$DXY`→`UUP`; `$PCALL`/`$PCSP`→the sentiment cap-weighted P/C tile). See the "Market Dashboard" section below)

**`/market` top rail since 2026-11-27.** The breadth meter is two lines (ADVANCING and
DECLINING, each with its count; the proportional bar went), and beside it, behind a
divider, the **new highs / lows** group, titled *ALL STOCKS* (the stocks at $5 and
up): a NEW HIGHS line over a NEW LOWS line, one count per 52 / 13 / 4-week window,
highs green and lows red, each the stocks that MADE that high or low today (since
2026-11-27; until then two rows, all stocks and `$5 and up`, of stocks AT a high), from
`cache:market:new_highs` (published by
`market_svc/new_highs.py` from TradingView's screener). TradingView's figures are
15 minutes behind (`config/new_highs.toml data_delay_min`), so the refreshes run from
8:45 AM CT to 15 minutes past the close, and until 8:45 the view still holds the last
session's counts (since 2026-12-03: before then the board read 0 / 0 / 0 from the open
to 8:45). The view's `delay_min` adds a sentence to the hover. The page probes the view's own
version in its 2 s poll and repaints the labels in place. Hidden when the view is
missing or `enabled: false`; on the public `/macro` while the view's `public` is true.
Greyed and labelled *as of the close* when the view's `session` is not today, and
*as of HH:MM AM CT* when, in the regular session, the view's `:ts` (`bus_client.read_meta`)
is older than its `stale_after_sec`; both are re-checked on every poll tick
(`_paint_new_highs` runs each tick and repaints only when what it shows changed). The group
is `flex-nowrap`: on a narrow screen it scrolls sideways rather than wrapping a window
column under the line names. Each window is one right-aligned column, its name over the
two counts. A view still in the old `rows` shape is not drawn. **Hovering a count**
(or tapping it) opens a `ui.menu` (`no-parent-event`, opened and closed by the page:
it closes 0.35 s after the pointer leaves the count unless the pointer reached the
menu, and when the pointer leaves the menu) listing that window and side's sectors from
`cache:market:new_highs_detail`, read with `read_shared` at hover time and only when its
`session` matches the counts'. **Clicking a sector** opens a `kit.window` (built per
click, deleted on close) with a `kit.table` of its stocks: Symbol, Company, Industry,
Price, Change %, Day high / Day low. The sectors are the 11 GICS sectors, mapped from
TradingView's industry by `market_svc` (`config/new_highs.toml [gics]`); a lists view
from before that map carries no industry, and the column is blank. The group's hover text sits on the title column only, so
it never opens over a count's menu.

**Fund hover card (2026-11-12).** A tile whose display symbol is a key of
`cache:market:holdings`'s `funds` (Broad Market, Sectors, Industries,
Countries: the lists in `config/etf_holdings.toml`) gets a rich `ui.tooltip`
instead of its description: the fund name, its top holdings (symbol, name, price,
move from the previous close, coloured by the holding's own sign) and a footer with
the lists' `as_of` and the quote time in Central. The page probes the holdings view's
`:ver` on the same 2 s poll and reprices the cards IN PLACE; when a fund's list
changes (`card_shape`) or the view is switched off it rebuilds the board. A `stale`
row prints `last <Mon DD>` (or `no trades`) in the move column. Industries swapped XSD
for CIBR and PAVE the same day.

**Tile chart (2026-12-04).** Resting the pointer on any tile for `hover_delay_ms` (500; a
quick pass opens nothing) opens the tile's card with, under the description or holdings, a
TradingView widget of 5-minute bars (`pages/market_chart.py`; one popup at a time; it stays
open while the pointer is over the card and closes when it leaves tile and card). **Expand**
opens tradingview.com's full chart for the symbol in a new tab, dark, at the same interval.
The widget is delayed about 15 minutes. A tile carries `chart_symbol` / `chart_embed` from
`market_svc`; the `link_only` tiles (VIX, VIX1D, VIX3M, SKEW, SPX, NDX, $DXY, /ES, /NQ, /YM,
/RTY: the free widget refuses CME and index symbols) show text and Expand only, and Put/Call,
Net Prem, BIG10, $ADVN-$DECN, DSPX, MGTN and $DECN show text only. Public `/macro` has it
too. Config: `config/market_charts.toml` (Settings → Configuration → Tile charts), read per
poll. Design: [tile charts](plans/2026-12-04-macro-tile-charts-design.md).

**Futures change across the reopen (2026-12-10).** Schwab's quote for an index future
starts the new session at 17:00 CT (open, high, low) but keeps the OLD `closePrice` and
`netChange` for hours: measured 12-10 17:50 CT, /ESH27 read 7107.50 −228.25 against the
12-09 settle while the 12-10 session had closed at 7116.50, and /ESZ26 was stale the same
way. `market_svc/futures_ref.py` records each contract's `lastPrice` during the halt
(16:00–17:00 CT; the weekend from Friday 16:00 to Sunday 17:00), with the `closePrice` seen
at the START of that halt, in `cache:market:futures_ref` (survives a restart). After the
reopen, while the quote still carries that reference, `compute.correct_futures` rewrites
`closePrice`/`netChange`/`futurePercentChange` from the recorded price; once Schwab rolls
its reference, Schwab's numbers stand. No record for the session that just ended →
Schwab's figure, reported once per contract per session as `market.futures_prior_close`.
⚠ Schwab's daily bars are NOT a substitute: `/pricehistory` ignores the contract month
(`/ESH27` and `/ESZ26` return identical daily and minute candles), so a deferred month
measured against them reads the calendar spread, here the wrong sign. ⚠ TradingView stamps
a futures daily bar 23:00 CT the evening BEFORE its trade date; read naively it puts every
close one session early.

## `/social` · `/social/card/{key}/{fmt}`

Social Cards (2026-11-08; `webgui/pages/social_cards.py`, absorbing Post to X) — a tab in the **More** group, between Blog and User Manuals. One row per card, newest first, blog entries and trade ideas together: the card image, a *Blog* or *Trade idea* chip, the publish time (Central) and the title, with **Download** (the JPEG), **Copy caption** and **Post to X**. **Post to X fills the composer below with the card's image, caption and link and scrolls to it; nothing is sent** until the composer's own Post and confirm. **Reads two views** through `watch_view`: `blog:social_cards` (written by `blog_svc`) and `options:social_cards` (written by `options_svc` from the site manifest, with `site_enabled`; with trade ideas not published to the site that view is empty, and the page shows a site-switch sentence whenever the switch is off, even while blog cards are listed). Both are merged by `shared.social_cards.merged`, which keeps only rows with `listed` true: a card whose post predates `[cards] listed_from` is drawn for the site and never offered here. Image bytes come from `GET /social/card/{key}/{fmt}` (`fmt` is `png` or `jpg`), a **private** route in `main.py` that calls `social_cards.serve`: it accepts only a key the card list names and reads only the file that row names under the site folder (`shared.social_cards.read_card`), so a stranger-chosen key cannot read another path. The Copy caption button writes through the browser clipboard and says so when the browser refuses. The composer and **Recent posts** table are Post to X's (`x_post.build` / `Composer`), unchanged: one `x_post` command on `cmd:options` behind a confirm dialog, reading `options:x_log`; the count and preview are `shared.x_text`, with the same `max_tags` = 4 and page-literal link/tag defaults caveats (the page reads neither `x.link` nor `x.hashtags.marketing`). **Private only**: neither the page nor the card route is registered in `live_main`.

## `/model-health`

Model Health (2026-11-14; `webgui/pages/model_health.py`, ML roadmap Phase 1) — a tab in the **More** group after Social Cards. Reads `cache:options:model_health` through `watch_view` and draws one table: per model the verdict (fixed class per verdict), Brier and the usual rate's Brier to three decimals, the difference with its 95% interval, days, and the drift summary; under each scalp model a *Weekly refit history* row from the latest `prob_models` walk-forward. Below it one expansion per model: the note, the said-against-happened bands, and the flagged inputs with index, shuffle chance and missing shares. **Recompute** sends `model_health_rebuild` on `cmd:options`; with `skip_unchanged` an unchanged result bumps no version, so the button's spinner is released by its own timeout. A cold view says the nightly step has not run. Report only: it changes nothing else. **Private only.** A second table, **Range forecast (shadow)**, draws `payload["range"]` (one row per symbol and horizon: both verdicts with their loss differences, coverage of the 10th to 90th band, days, inputs) and lists each symbol's moved inputs in words beneath it; a `null` `range` shows one line saying it is off or failed. A third table, **Exit chance (shadow)**, draws `payload["exit"]` (one row per scanner type: the verdict against the distance baseline, the Brier difference and both Brier scores, marks, trades, days, inputs) with each type's moved inputs beneath it; a `null` `exit` shows one line. A fourth table, **Alert quality (shadow)**, draws `payload["alerts"]` (one row per alert type in `ALERT_WORDS`, mirrored from the service and pinned by a test: the verdict, wider after the alert and at other times as percentages, the difference in percentage points from the alert's side, alerts scored of recorded, days, and the reasons the rest were left out); a `null` `alerts` shows one line.

## `/x`

Retired 2026-11-08: a permanent redirect (308) to `/social`, so a bookmark still works. Post to X's composer and log live on the Social Cards page (`x_post.build`).

## `/blog`

Blog (2026-10-06; `webgui/pages/blog.py`) — a tab in the **More** group, after
EOD Report and before Social Cards (`main.MORE_CHILDREN`). Each published entry also gets a social card (see `reference/blog.md`, *The social card*). The owner's side of the Blog on
`neuralstrike.co`: upload one HTML document, preview the cleaned draft, publish
it, and take a published entry back off. The page asks; **`blog_svc`** (:8217)
does. The detail behind every rule here is
[`reference/blog.md`](reference/blog.md); design and plan are
[`plans/2026-10-06-site-blog-design.md`](plans/2026-10-06-site-blog-design.md)
and [`plans/2026-10-06-site-blog-plan.md`](plans/2026-10-06-site-blog-plan.md)
(both describe a larger feature; the connector they cover is not built).

**What it renders**, top to bottom:

- A notice: nothing is public until Publish is pressed.
- **Add a draft**: a file picker for one `.html` / `.htm` file of up to
  `[limits] max_html_kb` (512 KB as shipped, printed under the box), beside a
  **Replace an existing entry** list of the published entries, which starts at
  "No, this is a new entry" and goes back to it after each upload.
- **Drafts waiting**: one card per draft. The card shows where the draft came
  from, its size, when it arrived (Central time), a "Replaces …" line for a
  replacement, one sentence saying what cleaning removed
  (`removed_text`), and the typeface note when one was left out. Under those:
  **Title**, **Summary**, **Address** and **Tags** fields, the full public
  address, the reason Publish is held when it is (a blank title, or an address
  that cannot be used), and **Preview**, **Discard** and **Publish**. A
  replacement's card starts with the tags of the entry it replaces.
- **Published**: a table of the entries, newest first, each row with **Open on
  the site** and **Unpublish**.

**Views** (all three through `watch_view`; the names are
`shared.blog_inbox`'s):

| View | Holds | Drives |
|---|---|---|
| `blog:drafts` | `{"drafts": [...]}`, metadata and the document's SHA-256, never the document | the draft cards; the preview route reads the digest from it |
| `blog:posts` | `{"entries": [...]}` | the Published table and the Replace list |
| `blog:result` | `{"request_id", "command", "ok", "message", "draft_id", "slug"}` | the toast that says how a command ended |

**Commands**, all on `cmd:blog` through `bus_client.request("blog", …)`:

| Command | Sent by | Built with |
|---|---|---|
| `draft_submit` | an upload | `blog_inbox.submit_command(html, {}, source="upload", request_id=…, revises=…)`; `revises` is the address of the entry a replacement replaces and `None` for a new entry (the command then has no `revises` key). The page writes nothing into the command the builder returns |
| `publish` | Publish, after a confirm | `blog_inbox.owner_command("publish", …, draft_id=…, fields=…)` with the four fields as typed |
| `discard` | Discard, after a confirm | `owner_command("discard", …, draft_id=…)` |
| `unpublish` | Unpublish, after a confirm | `owner_command("unpublish", …, slug=…)` |

The page cleans nothing: `owner_command` runs `clean_fields` on the fields and
the service runs it again.

**The two preview routes** (`main.py`, plain `@app.get` routes behind the login
like every route there):

- `/blog/preview/{draft_id}/entry.html` serves a waiting draft's cleaned
  document under `blog_inbox.ENTRY_CSP`, with `Cache-Control: no-store`.
- `/blog/preview/fonts/{name}` serves one typeface from the store's pool as
  `font/woff2`.

They have exactly these paths because a draft's document says
`../fonts/<name>` for its typefaces, and from
`/blog/preview/<id>/entry.html` that resolves to `/blog/preview/fonts/<name>`.
The same relative address resolves to `/blog/fonts/<name>` on the public site,
so one staged document works in both places unchanged. The font route is
registered first because it is the more specific of the two. Both are thin
wrappers over `blog.preview_document` and `blog.preview_font`, which validate
the id or the name before anything on disk is touched. Neither exists in the
public process.

The preview frame carries `sandbox="allow-same-origin allow-popups
allow-popups-to-escape-sandbox"` (`blog_inbox.ENTRY_SANDBOX`), the same string
the public entry page uses. ⚠ `allow-scripts` must never be added to it.

**Quirks.**

- **An answer is matched by request id.** `blog:result` holds the last
  command's answer whoever sent it, and whenever. The page keeps the request
  ids it sent and toasts only an answer to one of those, so a second tab, or an
  answer left in the cache from yesterday, raises nothing.
- **A control waits for its own answer.** The upload box, a card's Publish or
  Discard, and a table row's Unpublish are held from the click until the answer
  with that request id arrives or `kit.BUSY_TIMEOUT_SEC` (30 s) passes. If the
  service is stopped nothing happens: the control waits, then comes back. A
  table row has no button for the kit to time, so a one-second timer redraws
  the row once its hold has run out.
- **Typed values survive a repaint.** The service republishes its views on a
  timer. An unchanged drafts view rebuilds nothing, because rebuilding a card
  takes the cursor out of the field being typed in; when the view does change,
  each card is rebuilt with what the owner had typed (`state["edits"]`, kept
  per draft id and dropped when the draft is gone).
- **A stale preview folder is not served.** The preview route serves a draft
  only when the drafts view lists its id, and only the file whose SHA-256 that
  view records (`blog_inbox.read_document`). A folder left on disk by a
  discarded draft, or a file altered on disk, is a 404.
- **Publish stays disabled** while the title is empty or the address fails
  `blog_inbox.clean_slug`, the check the service itself runs, so the page
  cannot hold Publish over an address the service would take or offer one it
  would refuse. One function, `publish_problem`, gives both the red line on
  the card and the button's state, so Publish is never greyed out with nothing
  saying why; it reports the first reason only, the title before the address.
  A replacement's address is read-only and is held to the
  limit's ceiling (`existing_slug`), so an older, longer address still reads as
  usable.
- **A replacement is checked against what is published now.** If the entry
  chosen under Replace has gone by the time the file is uploaded, nothing is
  sent and the page says so, rather than filing the file as a new entry.
- **Unpublish emits the row's own address**, never the table's selection, and
  the address is believed only when it names a row the page is showing.
- **The upload is refused on the page** when it is not UTF-8 text (a
  byte-order mark is tolerated, a NUL is not), is empty, or is over the size
  limit. The service checks all of it again.
- **The source label reads "Uploaded file"**: every draft is stamped `upload`
  by the service (the connector that would have stamped `chat` was never built,
  and its label went on 2026-12-06).

**Private only**: `bus_client.request` refuses on the public process, and
neither the route nor the two preview routes are registered in `live_main`.

## Public live screens (`live.neuralstrike.co`) — 2026-09-07

Twenty-six routes: the eighteen screens below and the eight 308 redirects in `live_screens.RETIRED_ROUTES` (fourteen screens from 2026-09-07; six more Dealer Positioning views, the public Strategy Finder, the public Rescue form, and the public Calculator and Simulator on 2026-09-21; one Gamma page in place of nine pinned ones on 2026-09-22; the public Market News on 2026-09-26; Option Signals on 2026-10-07) served by a **second NiceGUI process**,
`webgui/live_main.py` on `nicegui_live` (prod :8501, dev :9501), unauthenticated to
anyone. **They render the same page modules the private routes render** — each pin is
an optional keyword on the real `render()` — the precedent is
`sentiment_momentum.render(level=...)`, which `/sentiment/momentum` already took —
and every pin defaults to today's behaviour, so the app's own routes are unchanged
and a published screen cannot drift from the private one it mirrors. The table
below is not a second source: it is `webgui/live_screens.py:SCREENS`, which the route
registration and the website's menu read. The invariants — the `import main` trap, the
four read-only layers, the Redis ACL — are in [CLAUDE.md](../CLAUDE.md); design + plan
in [`plans/2026-09-07-public-live-screens-design.md`](plans/2026-09-07-public-live-screens-design.md).

| Public route | Renders (private route) | Pinned |
|---|---|---|
| `/desk` | `desk.render()` (`/desk`) | — (its headlines strip reads `cache:news:feed_public`, via `desk.bus_key`) |
| `/opportunity` | `options.matrix.render()` (`/options/matrix`) | — |
| `/flow` | `options.flow.render()` (`/options/flow`) | — (alerts stamped `public: False`, today the hedging-flow kinds, are hidden by `flow._shown`; the Desk's flow panel the same. A hedging type's chip is withheld only when today's view held one of its alerts back, `flow.held_kinds`; on a quiet day every chip shows, as in the app) |
| `/macro` | `market.render()` (`/market`) | `macro_skin="A"` (Instrument; the Heat Lattice until 2026-12-04) — an `app_settings` pin, not a render kwarg, because the page reads it from settings |
| `/sentiment` | `sentiment.render()` (`/sentiment`) | — |
| `/bullbear` | `sentiment_bullbear.render()` (`/sentiment/bullbear`) | — |
| `/sectors` | `sentiment_sectors.render()` (`/sentiment/sectors`) | collapsed — already the page's own build state |
| `/rotation` | `sentiment_rotation.render()` (`/sentiment/rotation`) | — |
| `/rrg` | `sentiment_rrg.render()` (`/sentiment/rrg`) | — |
| `/momentum` | `sentiment_momentum.render(level="industry")` (`/sentiment/momentum`) | Sub-industries |
| `/gamma` | `options.gamma.render(public=True)` (`/options/gamma`) | ⚠ **writes**: the dropdown (the published list, `cache:options:gamma_pub_symbols`) and the GEX · Charm · DEX · Vanna subtabs (Flow and Net Prem moved to `/net-premium-flow` on 2026-12-05), over `options:gamma_pub:<SYM>` for the symbol on screen. A pick puts that symbol on `cmd:gamma_public` (no Schwab call: options_svc keeps it live on the minute tick while leased). No Open Interest (its wider chain costs Schwab calls) |
| `/net-premium-flow` | `options.gamma.render(public=True, family="flow")` (`/options/net-premium-flow`) | ⚠ **writes**, as `/gamma`: the dropdown and a pick on `cmd:gamma_public` (the Flow tab's symbol). The Net Prem and Flow subtabs, Net Prem first; group `indices`, symbols `SPY QQQ BIG10`, mode `dollars` (settings pins). No Open Interest (its wider chain costs Schwab calls). The old `/net-premium` answers 308 here (`RETIRED_ROUTES`) |
| `/signals` | `options.scanner.render()` (`/options/scanner`) | **writes nothing**. Titled "Option Signals", under Strategy in the menu. The page reads `shell.is_public()` itself (no `public=True` to forget) and builds no Run scan, no Paper trade / Calculator / Expected Move footer, no paper-result watcher and no "new" badge; every row's Paper gate is closed, so the checklist has no Paper book line, and `checks_feed.read_context` never reads `options:ledger_caps` there. No Max contracts row and no dollar figure for the per-trade cap in "Why no trade?". While `public_scan.show_leg_quotes` is off: no Greeks section, the cost-to-trade line is not measured, and a single-option row (a long call, a naked put) carries no Debit/Credit, Max P, Max L, R:R or BE (`strategy_table.public_signal`). Theta and vega are never printed. Every visitor draws from one build (`scanner_shared`) |
| `/finder` | `options.swing.render(public=True)` → `options.finder_live` (`/options/swing`) | ⚠ **writes**: a visitor's Scan puts one symbol on `cmd:finder_public`; filters pinned in `config/finder_public.toml` |
| `/rescue` | `options.rescue.render(public=True)` → `options.rescue_live` (`/options/rescue`) | ⚠ **writes**: Load and Compute put a validated strikes request or trade on `cmd:rescue_public`. The ad-hoc form only - never the owner's at-risk board. Titled "Rescue my Sh*tty trade" |
| `/calculator` | `options.calculator.render(public=True)` → `options.calc_live` (`/options/calculator`) | ⚠ **writes**: Load, an extra expiration and Rate my trade go on `cmd:tools_public`; every price edit and the implied-volatility estimate on `cmd:tools_public_math`. While the quotes switch is off: no chain grid, no price source, no delta, and the checklist's cost-to-trade line greys out. Open in Simulator hands the position over through tab storage. Draws the Strategy Tools tab strip (`strategy_strip`) |
| `/simulator` | `options.simulator.render(public=True)` → `options.sim_live` (`/options/simulator`) | ⚠ **writes**: a snapshot load goes on `cmd:tools_public`; each what-if sweep on `cmd:tools_public_math`. Price & Time only, without the Delta and Theta tiles; seeds from the Calculator's hand-off. Snapshots live in their own store, never the owner's. Draws the Strategy Tools tab strip |
| `/expected-move` | `options.expected_move.render(public=True)` → `options.em_live` (`/options/expected-move`) | ⚠ **writes**, all on `cmd:tools_public` (the Calculator's stream, no new ACL selector): the chain (`chain`), one more expiration (`expiry`), and the cone (`em`: symbol, expiration, look-back - no legs, so the strike line is drawn page-side and costs nothing). The worker (`tools_public._tools_em`) sizes the cone off the HELD public chain cut to that one expiration (so `atm_iv_from_chain` cannot fall back to another expiry's vol) and spends ONE Schwab call, the price history; no forming bar, the cone anchors at today midnight CT once the session is open (`em_anchor_ms`). `load_first` (a restart forgot the held chain) is answered by one automatic chain reload, then the cone is asked again. Shares the Calculator's hourly `TOOLS` counter; reads the Calculator's tab hand-off, writes none. Draws the Strategy Tools tab strip |
| `/ticker` | `symbol.render(symbol=…)` (`/symbol`) | **writes nothing**; the one published route with a query parameter (`?symbol=`, through `clean_symbol`). No look-up, no dossier read, no paper book; news at `news:feed_public` / `news:sec_public` (`symbol.bus_key`). No Refresh, Find trades, Expected Move link or Your position band. A ticker neither scanned nor collected reads NOT COVERED (NO DATA on a cold feed). |
| `/opening-scalp` | `options.scalp.render()` (`/options/scalp`) | **writes nothing**: no Refresh. The Context fold is "Context: the report", with no headlines or flow rows. |
| `/rank-board` | `trade_board.render()` (`/trade/board`) | **writes nothing**: no Rebuild, no command bar (Symbol box, Deep Dive, AI Query). Symbols are plain text, as in the app. The group's one published page, so no tab strip. |
| `/income` | `options.income.render()` (`/options/income`) | **writes nothing**: no Actions column or open-in-account button (`income_columns(actions=False)`); `options:income_open` is never read. |
| `/captured-signals` | `options.captured.render()` (`/options/captured`) | **writes nothing**: no Refresh, Reprice now, Close signal or Expected Move, no close dialog, no stop / target toasts. |
| `/paper-ledger` | `options.paper.render()` (`/options/paper`) | **writes nothing**: no Refresh, Delete all closed, Delete, Expected Move, Analyze or Close trade, and no dialogs; a row click opens the detail panel and asks for no live analysis (`options:paper_analyze` never read). |
| `/shares` | `options.shares.render()` (`/options/shares`) | **writes nothing**; the page has no controls. (The Paper Account, `/options/portfolio`, stays private) |
| `/news` | `news.render(public=True)` → `news_live` (`/news`) | **writes nothing** — no Refresh, no Watchlist only, no "seen" stamp; reads `cache:news:feed_public` and no other news key. Ticker chips filter instead of linking (no dossier here); `?symbol=` seeds the filter through `clean_symbol`. |
| `/how-to-use` | `guide.render()` (`/guide`) | **writes nothing and reads nothing**: the plain-English tour, under the menu's HELP caption. Lists only the pages this origin publishes, each linked through `shell.route_for`. Each toured page's card adds *Watch the tour* → the page with `?tour=1` |

`BIG10` is a symbol inside the `indices` group in `config/symbols.toml`, not a group
of its own.

**Retired routes (2026-09-22).** `/gamma/spy`, `/gamma/qqq`, `/charm`, `/dex`,
`/vanna`, `/term`, `/premium-divergence/spy` and `/premium-divergence/qqq` were
pinned screens; each is now a 308 redirect to `/gamma` (`live_screens.RETIRED_ROUTES`,
registered by `live_main`), opening on $SPX GEX. No symbol or view rides the
redirect: that would be a deep link, which the public page does not take.

**A pinned gamma screen differs from the private page in three visible ways, all
deliberate.** It **draws no view picker** — `gamma.shows_view_picker(view)` gates the
build, so nothing can render empty because there is no control to click, and
`_PinnedView` stands in so the dozen downstream `view_toggle.value` readers are
untouched. It draws **no Refresh / Explain / Analyze / Briefings / History row, and the Symbol
dropdown becomes `_PinnedSymbol`** — a button that cannot work must not be drawn, and
`gamma.may_enqueue(symbol, view)` gates every enqueue site behind it as the total
proof. And its **three report watchers are unwired**: `_watch_explain` /
`_watch_analyze` / `_watch_history` open a new browser tab when their cache version
moves, and the version still moves because the OWNER can click Explain on the private
app — left wired, one private click would pop a tab in every anonymous visitor's
browser, pointed at a route this process does not serve.

Every symbol-pinned gamma screen reads **`cache:options:gamma_pub:<SYMBOL>`**, never
`cache:options:gamma` — that key is a sticky, symbol-agnostic single slot whose symbol
follows whatever the private app last looked at (see CLAUDE.md). The Net Prem tab of
`/net-premium-flow` is the exception and needs no per-symbol key: `cache:options:net_premium` is multi-symbol and
symbol-independent by construction. ⚠ Each heatmap view a screen pins (GEX, Charm, DEX,
Vanna) needs its `gamma_pub_hist_<SYMBOL>_<view>` key, which options_svc writes only for
the views listed in `handlers.PUBLISHED_GAMMA_HISTORY_VIEWS` — since 2026-09-21 all four
for `$SPX` and GEX for SPY and QQQ. `test_cross_tier_mirrors.py` holds the two in step.

**Every screen carries the market-summary marquee (2026-09-21)** — `pages/ticker.render_ticker`,
the same fixed footer `main._layout` mounts. It reads only `market:summary`
(the published market report) and enqueues nothing; `ticker_enabled` /
`ticker_speed` come from the frozen store's DEFAULTS.

**Every screen carries the public site's menu (2026-10-29).** The brand reached these
screens through the browser TAB TITLE alone until 2026-09-09, and from then until
2026-10-29 through a slim header of the app's own: a 32px image mark and the
Montserrat wordmark, a different size and face from neuralstrike.co's, and not a
link. `live_main._header(screen)` now draws `site_nav.site_nav_html(screen.title)`:
the `<nav>` of `deploy/site/blog.html` (the menu the blog entries carry, found by
the same pattern as `sitewriter.NAV_RE`), with every address made absolute on
`repo_paths.SITE_HOST` — the logo goes to `https://<site_host>/` — the Go to App
button left as `https://<live_host>/desk`, the sticky class dropped (a screen pins its own table
headers), and `screen.title` as the site's `.ns-crumb` after the wordmark. Its
styling is `site_nav.SITE_NAV_CSS`, the site's own declarations scoped under
`.ns-site-bar` (`shared/tests/test_site_nav.py` compares each with `site.css` and
`nocturne.css`); its colour and font tokens are read from the generated
`deploy/site/assets/tokens.css`, and its faces are the app's self-hosted IBM Plex
and Montserrat (audit UI-03). `_render` takes NiceGUI's
page padding off so the menu runs edge to edge; `_CONTENT` (`p-8`, `pb-14`) puts it
back around the screen. A change to the site's menu reaches the screens on their
next restart.

⚠ **Every link is a page on the PUBLIC SITE, and that is the design.** Settings,
Terminate, Sign out and the whole rail do not exist in this process; a link to a
route this origin does not serve reads as broken, and one pointing at the private
host would advertise it. `site_nav` refuses a menu holding anything but plain site
pages and then answers `""`, and the header falls back to the app's lockup
(`shell.brand_lockup_html()`, the mark at 32px through `LIVE_HEADER_CSS`), a
hairline and the screen name, with no links. ⚠ That fallback is why this process
still serves its **one non-page route**: `[brand].mark` is
a file under `/static`, and `live_main` mounts that directory (measured before the
mount, `:8500/static/img/neuralstrike-mark.svg` was 200 and `:8501` was 404). Mounting
a directory publishes every file in it — three alert WAVs and four brand images, no
config and no data — and `tests/test_live_main.py` pins both halves. Since
2026-12-20 it also holds the **page tours** under `static/tour/`: the player
(`tour.js`, `tour.css`), `manifest.json` (the narration text, public anyway) and
the recorded clips (`audio/*.mp3`); the test allows exactly those names. `/voice` is not
mounted. A missing or misnamed mark still degrades to the **wordmark alone**, never a
broken-image icon.

**The brand builders moved to `shell.py`** with that header — `brand_mark_src`,
`brand_lockup_html` and `_STATIC_DIR`, re-exported by `main` so `wall.py` and the
tests are unchanged. It is what made `shell.py` stop being import-free; the reasoning
is in CLAUDE.md and the closed import list is pinned by `test_shell_seam.py`. ⚠
`IS_DEV` is a by-value export, so a test patching the DEV chip must patch it on
`shell`, not on `main`.

**The rest of the shell is not `_layout`.** The live process mounts no rail, no tab
strip, no breadcrumb, no market marquee and no page-help tooltips, and its content
wrapper is a neutral `ns-app w-full p-4 gap-3` column — deliberately NOT `theme.PAGE`.
⚠ **The REASON changed with the kit migration and the wrapper did not.** It used to be
that each page supplied its own top-level wrap and background (`CONSOLE_PAGE`,
`RT_VOID_BG`, the Macro Board's radial, `calc-v2 PAGE`) and a second one would draw a
frame around it. All four of those are retired, and every page now opens with
`kit.page()`, which supplies a column width and nothing else — the app surface comes
from `theme.SURFACE_CSS` under `ns-app`, injected below. `theme.PAGE` here would
therefore draw a bordered, gradient-filled PANEL around each screen on top of a page
that is already painted. What
it DOES inject — because these follow the PAGE rather than the shell — is
`shell.TABLE_CSS`, `shell.SUBTAB_CSS`, `shell.PANEL_SCROLL_CSS`, the app surface and
boxed fields `_layout` also paints (`theme.SURFACE_CSS` / `APP_FIELD_CSS` under the
`ns-app` scope, plus `ui.colors(**theme.QUASAR_COLORS)`) and the `[typography]` /
`[brand]` font head. ⚠ `APP_FIELD_CSS` goes in BEFORE `SUBTAB_CSS`: it carries generic
`.q-tab` rules at the same specificity as `.compact-subtabs`', so injection order is
what decides, and the subtab row's own look must win. Without them `/opportunity` and `/flow` lose their sticky Deep
Slate table headers, `/net-premium-flow`'s group picker draws as stock Quasar tabs, `/desk`'s
panels clip their rows and then scroll the whole document sideways, and every screen
renders in a different typeface from the private page it is supposed to mirror.

**Exposure is a recorded decision, not an oversight.** The screens are unredacted:
`/desk` renders merged paper and captured positions with rescue flags, `/opportunity`
ranks actionable signals, `/flow` carries live alerts. Anyone may read the book and
mirror the entries in real time. Chosen over redaction and over a 15-minute delay
because the book is **paper only** and full transparency is the argument the public
site already makes.

**Two things a PAGE must ask the shell, and the one it must not assume (2026-09-07,
from an adversarial review of the three findings below).** `webgui/shell.py` — the
seam both entrypoints provide — now carries the process's own identity, set once by
`live_main` before any page is imported and never by `main`:

* **`shell.may_enqueue()`** — may a control on this render put a command on a
  `cmd:` stream? False on the public origin. Every published page resolves it once
  into a local `_may_enqueue`, and the button is not built while the handler opens
  with `if not _may_enqueue: return`. `bus_client.request`'s `PermissionError` stays
  the backstop; both, not either — relying on the refusal alone leaves live buttons
  whose every anonymous click writes a traceback into journald, since `ui_guard.guard`
  re-raises anything that is not the deleted-slot error. It is gated on the ORIGIN
  rather than on `bus_client.is_read_only()` because the same fact answers the route
  question below, and a bus MODE says nothing about which routes exist.
* **`shell.route_for(route)` / `can_navigate` / `navigate_to`** — a page names the
  route the PRIVATE app serves (the address it has always known) and asks where that
  lives HERE. The public origin publishes most pages at a different path
  (`/options/matrix` → `/opportunity`) and some nowhere at all. The map is DERIVED
  from `live_screens.SCREENS`, which is why every `Screen` now carries a
  `private_route`; there is no second table. First screen wins, so the four
  `options.gamma` screens resolve `/options/gamma` to `/gamma` — the one place that
  table's ORDER is load-bearing. ⚠ An unpublished route resolves to **`None`**, never
  to the private path (a 404 here) and never to `app.neuralstrike.co`: the public site
  must not advertise the private app. The Desk's three position books are exactly that
  case, so those rows draw every number and lose the pointer, the hover wash and the
  handler.
* **What a page must not assume is that a settings pin reaches every caller.**
  `voice_enabled` is pinned False because a spoken alert is an `edge_tts` call to a
  Microsoft endpoint plus an mp3 on disk; the pin covered `desk.speak_phrases` and
  `desk._prewarm_clips` and missed `_unlock_voice`, which is reachable from a browser
  console in two messages (`emitEvent('desk_voice_blocked')` reveals the hidden button
  — `ui.on` subscribes on the client LAYOUT, which is visible, so NiceGUI's
  hidden-element event gate does not apply — then click it). Hidden is not absent.

In the private app all three resolve to today's behaviour exactly: `may_enqueue()` is
True, `route_for` is the identity, and voice defaults on.

**System Status - the tastytrade card (2026-12-22).** `status.tasty_status(health)` (pure) reads the same `/health` `feeds` block as the Data feeds rows: `up` False with a reason when the sign-in fails, no connection is open or the feed's own health check says so; `up` None with a `word` ("Off", "Unknown") when it is switched off or the proxy cannot say, which the banner ignores. Up, the detail counts connections, subscriptions and changes still to send. Its **Restart** (`feed_restartable`: the feed is running and this checkout owns the proxy) is not a systemd unit, so `restart_spec` stays `None`: `proxy.restart_tastytrade` posts to the proxy's `/feeds/tastytrade/restart` off the event loop, and the answer is a toast.

**System Status - the "Data feeds" block (2026-12-18; futures lines added the same day: one `Futures /ES` / `Futures /NQ` row each from `/health` `feeds.futures`, showing the state, the band centre, contracts held and front contract).** Under the component cards and above the freshness table. `status.feeds_view(health)` (pure) turns the proxy's `/health` `feeds` block into rows (`label`, `text`, `tone` pos / neg / warn / muted, mapped to the theme's state classes in `_FEEDS_TONE`); `_probe_one` puts it on the proxy result, so the block costs no extra request. A proxy with no `feeds` key, or `{"mode": "off"}`, is one line, "Schwab only". Otherwise: the mode, each feed's up / down and reason, owners grouped by feed, per-symbol warm / cold, subscriptions used per connection, switches per symbol, and the shadow comparison per symbol (contracts in both, only on one). A garbled part drops its row. The payload holds no token or address and none is rendered.
