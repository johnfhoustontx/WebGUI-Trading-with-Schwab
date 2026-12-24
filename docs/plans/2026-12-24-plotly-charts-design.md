# Moving every chart from Highcharts to Plotly: design

Date: 2026-12-24. Status: approved by the owner 2026-12-24.

## Why

Two reasons, in this order.

1. **The licence.** Highcharts is free only for non-commercial personal use. The
   public site (`live.neuralstrike.co`) shows Highcharts charts on five screens.
   Plotly's chart library (plotly.js) is MIT: free on a public, commercial site.
2. **Speed of the heaviest chart.** Measured on the owner's PC on 2026-12-24 with
   the page's own figure code and made-up data (`tools/plotly_heatmap_trial.py`):
   the Dealer Positioning heatmap repaints in 213 to 316 ms on Highcharts and in
   23 to 74 ms on Plotly, at 9,600 to 15,600 cells.

Sharpness is not a reason: both libraries draw lines and text as vector graphics
and the smoothed heatmap as a picture, and the trial found no difference in
principle. The research behind this is in
`reports/GPU Python graphics libraries.md`.

## What the owner decided

- Stay on NiceGUI. No framework change, no graphics-card engine.
- Move **everything** to Plotly, **one page at a time**, each page shipped on its
  own. Dealer Positioning first, then Sentiment, Paper Account, Rescue,
  Simulator, Expected Move. The last release removes Highcharts.

Everything below this line that is not in that list is the designer's call, and
is marked "Call:" where it is a choice a reader might have made differently.

## Goals

- Every screen that draws a Highcharts chart today draws the same information
  with Plotly, with every control it has today still working.
- After the last release the repository does not depend on Highcharts: no
  import, no requirement, no licence notice.
- Each release is one page (its app screen and its website screen together,
  because they are one module), promoted by itself and reversible by
  `tools/promote.sh --rollback`.

## Non-goals

- The SVG panels (dials, regime slabs, Flow, Net Premium, Open Interest, RRG,
  Momentum, the Desk) are not charts in this sense and do not change.
- The pushed phone image, the services, the bus payloads and the stored data do
  not change. This is Tier 1 only.
- No second engine switch: a page is on Highcharts or on Plotly, never
  selectable. Call: a per-page switch would double every figure builder and its
  tests for the length of the migration; the promote rollback is the way back.
- No ECharts, no custom WebGL layer. They stay in the research as fallbacks.

## Anti-goals (it has failed if)

- A page ships with one panel on each library (the strike bars and the heatmap
  share an axis pixel for pixel and a crosshair).
- A control disappears or stops doing what it did.
- A website screen raises, or loads a private route's code, because of the move.
- A chart repaints noticeably slower than it does today. The test, on every
  page: its repaint is timed in the harness browser before the rewrite (on
  Highcharts) and after, with the same seeded data, and the new figure must be
  no more than the larger of 1.5 times the old one and 50 ms. Dealer
  Positioning must be faster outright. Call: the tolerance is the designer's.

## The screens

Traced from the code on 2026-12-24. "Website" is the public process.

| Release | Screen | App route | Website route | Charts |
|---|---|---|---|---|
| 1 | Dealer Positioning | `/options/gamma` | `/gamma` | strike bars, heatmap, hedge-pressure strip, gravity well, ridge plot; four views |
| 1 | Net Premium & Flow | `/options/net-premium-flow` | `/net-premium-flow` | none visible (SVG), but it is the same module and mounts the same chart elements hidden: retest |
| 2 | Sentiment | `/sentiment` | `/sentiment` | two intraday lines, coloured by band |
| 3 | Paper Account | `/options/portfolio` | none | equity line over daily profit and loss columns, two value axes |
| 4 | Rescue | `/options/rescue` | none (the website's Rescue has no chart) | payoff line |
| 5 | Simulator | `/options/simulator` | `/simulator` (What-if only) | What-if area, Replay stack of panels |
| 6 | Expected Move | `/options/expected-move` | `/expected-move` | candlesticks, the expected-move cone, strike lines |
| 7 | (none) | | | remove Highcharts from requirements, lock, licence and documents |

## Constraints found

- **Prod's Plotly is newer than the trial's.** Prod runs NiceGUI 4.2, which
  bundles plotly.js 4.x. The local venv has NiceGUI 3.13 with plotly.js 3.1.1,
  and the trial ran on that. Release 0 repeats the trial in a throwaway venv
  built from `requirements.lock` before anything else is written.
- **No new dependency and no new Tier-1 import.** NiceGUI's Plotly element takes
  a plain `dict` (`data`, `layout`, `config`) and works without the `plotly`
  Python package. The figure builders return dicts, as the Highcharts ones do.
- **NiceGUI's element redraws with `Plotly.react` unless `config` changed**, and
  then rebuilds the plot. So `config` is one fixed dict from the kit, never
  built per figure.
- **The element resizes itself** (a `ResizeObserver`), where Highcharts needed a
  reflow call after a hidden mount. Verify per page, then delete the reflow
  calls for that page.
- **Styling rules stand.** Tailwind classes on components; a Plotly figure dict
  is out of scope of the inline-style ban exactly as a Highcharts option dict
  is. Colours come from the theme constants (`POS_HEX` / `NEG_HEX`,
  `gamma.palette`), never a new hex literal on the Dealer Positioning page.
- **`gamma.render` has a size ceiling that can only be lowered.** New figure
  code goes in sibling modules.
- **The heatmap figure is shared between tabs** (`gamma_shared_fig`,
  `read_shared`): a builder must not write to a figure it is handed.
- **No dev environment.** Each release is verified on the local page harness
  (`tools/ui_harness.py`) at a desktop width and the phone preset, then promoted
  outside market hours.

## Approaches considered

1. **Translate at the edge.** Keep every Highcharts figure builder and convert
   its option dict to a Plotly figure in one function, as the trial does. Least
   work now and the tests barely move. But Highcharts' vocabulary stays the
   app's internal chart language for ever, the workarounds stay (fixed series
   counts, `pointStart` renumbering, element re-creation on a kind change), and
   the heatmap still builds 16,000 point triples to be turned back into a grid.
2. **Native Plotly builders, page by page (chosen).** Each page's builders are
   rewritten to return Plotly dicts, reusing the pure transforms that are not
   about Highcharts (`heatmap_matrix`, `gamma_heat.*`, `ohlc_bars`,
   `hedge_points`, `uniform_strike_grid`). The old builder is deleted in the
   same commit. More test rewriting, but the end state has one chart language
   and the Highcharts workarounds retire.
3. **A neutral chart description** that either library could draw. Rejected: a
   third vocabulary to design and test, for a migration that has one target.

The owner picked "everything, page by page"; approach 2 is the designer's call
on how, because the owner asked for outcomes, not for a method.

## The design

### One kit module: `webgui/pages/plot_kit.py`

Everything a page needs from Plotly goes through it, as page controls go through
`ui_kit`. It holds:

- `chart(figure)`: creates the element. `set_figure(element, figure)`: the
  in-place update. The ONE `CONFIG` dict (mode bar off, cloud button off).
- `layout(height, ...)`: the dark base layout (transparent paper and plot,
  font colour and family, margins, no legend unless asked).
- Small pure helpers every page would otherwise rewrite: a horizontal or
  vertical level line with its label, the dash names, `split_by_sign` (one line
  into an above-zero and a below-zero piece, for green and red areas) and
  `split_by_bands` (one line into pieces by value band, for the Sentiment
  colouring). Plotly cannot colour one line by value, so a coloured line is
  several traces; these two helpers are where that is done once.
- A guard test in the style of `test_ui_kit_guard.py`: the Plotly element is
  created only in `plot_kit`. After release 7 the same test refuses
  `ui.highchart` anywhere.

### Figure builders

Pure functions returning `{"data": ..., "layout": ...}`; the kit adds `config`.
They live beside the page, in a sibling module where the page has a ceiling
(`pages/options/gamma_plot.py` for Dealer Positioning). Tests assert on the
returned dict, as today's do on the Highcharts dict.

### Release 0: the kit and the version check (no screen changes)

- Build a throwaway venv from `requirements.lock`; run the trial in it; record
  repaint times and compare the picture with the 3.1.1 run.
- Measure what the Plotly bundle adds to a first visit of a website screen
  (compressed bytes transferred, cold cache), against the Highcharts bundle it
  will replace. Call: if a first visit grows by more than 1 MB compressed, stop
  and return to the owner with the figure. A cut-down self-built Plotly bundle
  is NOT in this design: it would be an asset the app serves and maintains
  outside NiceGUI's own, and needs the owner's yes.
- Land `plot_kit.py`, its tests and the guard.
- If the version check fails (slower than Highcharts, or the heatmap cannot be
  drawn the same), stop and return to the owner before release 1.

### Release 1: Dealer Positioning

All five charts move together, but the strike bars are built and shown FIRST:
their look is the one visible loss in this design, so the owner sees the new
bars on the harness, beside today's, before the heatmap, the other three charts
and the tests are rewritten. If the owner does not accept flat bars, the next
attempt is a gradient written into the chart's own SVG after each draw (the
`plotly_afterplot` event); if that does not hold up either, work stops and
returns to the owner. The bars never stay on Highcharts beside a Plotly heatmap.

- **Heatmap.** A `heatmap` trace fed the grid directly (`z` as rows of strikes,
  no point triples), the palette's stops as the colour scale with their
  transparency, the wash as a stretched picture behind the traces, level lines
  as shapes with labels, the spot line with its dark halo, real candlestick and
  OHLC traces in place of the column-and-error-bar pair, level tracks as
  stepped lines, contours as broken lines. Contours past "now" stay dashed: the
  line is split at "now" into a solid and a dashed trace. Value, scale, frame,
  show, smoothing, lock, contours, spot style and tracks keep their meaning,
  because they are applied before the figure is built.
- **Blend.** Call: a new key `config/gamma_heat.toml [plot] blend`, `"fast"`
  (shipped) or `"best"`, with its entry in `config_schema.py`. `fast` stretches
  a one-pixel-per-cell picture, which is what Highcharts does and looks like
  today. `best` computes the picture at full size: exact colours, but a thin
  dark seam wherever the value crosses zero, because zero is transparent. The
  uniform strike grid stays, since `fast` needs evenly spaced rows.
- **Strike bars.** Horizontal `bar` traces on the heatmap's strike range, with
  the projected-close outline. The two panels keep the same top and bottom
  margins and a fixed strike range so they stay aligned.
  ⚠ Plotly bars have no gradient fill and no shadow, so the bars' bevel and
  glow do not carry over as they are. Call: flat bars in the palette colour,
  with the glow restored by a CSS `drop-shadow` on the bar layer through
  `ui.add_css` (the allowed escape hatch for a library's internal DOM), and the
  bevel dropped. The owner sees this first (above).
- **Hedge strip, gravity well, ridge plot.** Columns coloured by sign; an area
  split by sign with the price marker and its tag; one filled band per ridge.
- **Crosshair.** The row's script finds the plot area from the Plotly
  containers and the kit's margins instead of `.highcharts-container`. It still
  spans both panels.
- **Press-and-hold tooltip.** Kept: hover text shows only while the left button
  is held, and it gains the time of day. The mechanism is the builder's to
  choose.
- **What retires:** the fixed series count, the contour `pointStart`
  renumbering, `chart_kind` and the element re-creation on a kind change (to be
  confirmed: `Plotly.react` replaces a figure instead of merging it), the
  reflow calls, `_pin_time_axis`'s raster rule if the Plotly picture lands on
  its axis without it (measure, do not assume).
- **Net Premium & Flow** is retested on both origins: its SVG panels must be
  unchanged and its hidden chart elements must not show or collapse the layout.

### Releases 2 to 6

Each follows the same shape: builders rewritten, old ones deleted, tests
rewritten, harness check, promote.

- **Sentiment:** two lines coloured by band (`split_by_bands`), the vertical
  crosshair.
- **Paper Account:** columns on one value axis, the equity line on the other,
  shared hover in dollars, horizontal zoom.
- **Rescue:** the payoff line.
- **Simulator:** the What-if area, green above zero and red below
  (`split_by_sign`), with its profit and loss bands, target and spot lines and
  the signed-dollar hover; the Replay stack as one figure with stacked value
  axes and one shared hover. ⚠ Today a slider move animates the What-if curve
  over 500 ms. Call: keep it with `Plotly.animate` if that works for a filled
  line on plotly.js 4, else redraw at once; decide on the harness.
- **Expected Move:** a `candlestick` trace, the cone as smoothed lines, strike
  lines as shapes, a price label on the horizontal crosshair. Non-trading days
  must not leave gaps: a category axis of trading days, or range breaks,
  whichever draws the cone correctly. The Highcharts `stock` module and its
  traps retire with this page.

### Release 7: Highcharts leaves

- `nicegui[highcharts]` becomes `nicegui` in `requirements.txt`;
  `nicegui-highcharts` leaves `requirements.lock`, edited by hand.
- The LICENSE notice, the README, the Technical Reference, `page_help.py`
  wording, `CLAUDE.md` (the tech-stack row, the Highcharts traps in "NiceGUI
  traps", the styling out-of-scope list) and `docs/reference/webgui-dev-notes.md`
  are corrected in place.
- The guard test refuses `ui.highchart`.
- `tools/plotly_heatmap_trial.py` is deleted.

## Testing and verification

- Unit tests on the pure builders for every release, covering what the page's
  Highcharts tests cover today (the Dealer Positioning suite has about 360
  references to figure contents; they are rewritten, not dropped).
- The suites that guard structure keep passing: the kit guard, the inline-style
  guard, the size ceilings, the Tier-1 import pins.
- Each page is opened on the harness, on the app's frame and, where it has one,
  the website's (`--public`), at desktop width and the phone preset, with the
  browser console read for errors.
- The Dealer Positioning repaint is timed before and after with the page's own
  clock (`gamma_timing`); the other pages are timed in the harness browser
  (the anti-goal above). Each release's figures go in its CHANGELOG entry.
- Manuals: a user-visible difference (the bars' look, the blend key) is written
  into the manuals in the same commit as the release that makes it.

## Risks and unknowns

- plotly.js 4 may draw or perform differently from the 3.1.1 the trial used.
  Release 0 exists to find out.
- The Plotly bundle is large; its cost on a phone's first visit to the website
  is unmeasured. Release 0 measures it.
- Several Plotly charts on one page (Dealer Positioning has five) is untested.
- A true high-density screen was not available in the test browser; the owner's
  own 4K monitor and phone are the check.
- The heatmap payload is of the same order as today's (about 0.2 MB a minute a
  tab); it is not reduced by this work.

## Left to the builder

Module and function names beyond those given; how press-and-hold and the
crosshair are wired; the order of work inside a release; whether a page's
builders need a sibling module.

## Calls the owner should check

1. Strike bars lose their bevel; the glow is rebuilt in CSS. Shown to the
   owner on the harness before the rest of release 1 is built.
2. The heatmap ships with the `fast` blend (looks like today); `best` is a
   config key away.
3. No per-page switch between the two libraries; rollback is the promote's.
4. The What-if slider animation is kept only if Plotly can do it smoothly.
5. Figure builders are rewritten natively, not translated.
6. A page may repaint up to 1.5 times slower than today, or 50 ms, whichever is
   larger; Dealer Positioning must be faster.
7. Work stops for the owner if the website's first visit grows by more than
   1 MB compressed.

## Release 0 findings (2026-12-24)

Run in a fresh environment built from `requirements.lock` (NiceGUI 4.2.0,
which bundles plotly.js 4.2.0, MIT), on the owner's PC, with
`tools/plotly_heatmap_trial.py` and made-up data. Repaints are the median of
nine, timed to the second animation frame after the call, so 33 ms is the
floor of the method.

| Check | Result | Verdict |
|---|---|---|
| Console errors | none | pass |
| Picture against the plotly.js 3.1.1 run | same traces, same full-size picture (961 x 568), no visible difference | pass |
| Repaint, 9,600 cells | Highcharts 323 ms; Plotly `fast` 33 ms; Plotly `best` 117 ms | pass |
| Repaint, 15,600 cells | Highcharts 1,033 ms; Plotly `fast` 33 ms; Plotly `best` 83 ms | pass |
| First-visit download, compressed | Plotly 1,398 KB; Highcharts core 104 KB (plus small heatmap modules) | FAIL: about 1.29 MB heavier, over the 1 MB line |

Notes:

- Highcharts is slower on NiceGUI 4.2 with nicegui-highcharts 3.5 than on the
  local 3.13 (213 to 316 ms there). Prod is on the slow one.
- The Plotly bundle is 4.66 MB before compression. NiceGUI loads it only when a
  page mounts a Plotly chart, and a browser keeps it after the first visit.
- For scale, every page already downloads about 470 KB compressed of NiceGUI's
  own scripts.

The download check failed the design's stop rule, so work stopped for the
owner, who accepted the heavier first download on 2026-12-24.
