# The Symbol board's gamma terrain (2027-01-01)

## What the owner asked for

The stage on a Symbol board (`/symbol?symbol=…`, `/ticker` on the website) drew
four upright panes on a flat floor: put wall, gamma flip, last price, call wall.
The owner asked for it as a 3D wire terrain and settled the look over five drawn
samples:

- a fine mesh, green where net gamma is positive and red where it is negative;
- **price across, days to expiration into the depth, net dealer gamma as the height**;
- all four levels as "meteor" lines: a tail that fades in under the label and a
  bright head;
- every text of the old stage kept (title, sub-line, level labels, price ticks,
  expected-move and signal bars, context, stamp);
- a bar's words in the bar's own colour.

## Where the data comes from

The board had four numbers per symbol. A terrain needs net gamma per strike and
per expiration.

- The one-minute dealer collector fetches seven days of chain: one expiration
  for a weekly name. Not enough depth.
- The Dealer Positioning page's wide grid costs up to three extra Schwab calls
  per symbol, and every service shares five requests a second.
- **The 15-minute scan already fetches each scan symbol's chains for today to
  +4, +5 to +15 and +20 to +45 days.** The terrain is built from those, so it
  costs no call. `run_full_scan` gained `on_chains(symbol, chains, price)`.

What follows from that choice:

- The terrain moves every 15 minutes in the scan's hours, not every minute. The
  stage says which scan it is from.
- The four levels stay the live ones (the matrix, from the one-minute read over
  the nearest week). The terrain covers 45 days, so its own zero line need not
  pass through the flip. It is drawn pale, and only the flip meteor is amber.
- Days +16 to +19 are in no scan window. An expiration there is not in the terrain.
- A symbol the scan does not cover, or one with fewer than two expirations
  holding gamma, has no terrain and keeps the flat stage.

## The view

`cache:options:gamma_terrain:<SYMBOL>`, written after each scan, kept
`[terrain] keep_hours`:

```
{symbol, date, spot, lo, hi, ts,
 rows: [{exp, dte, net: [bins numbers]}]}     # nearest expiration first
```

`net` is `compute_term_grid`'s `net_gex_usd` summed into `bins` equal price
steps from `lo` to `hi` (the price plus and minus `band_pct`). Raw sums: the
page smooths. Cache views are readable by the public process; per-strike gamma
is already public on the website's Dealer Positioning page.

## The drawing

`snapshot_svg.stage_svg` keeps its camera and floor. With a whole terrain:

- the mesh stands on the far part of the floor (`_T_NEAR`..`_T_FAR`); the bars
  lie on the near part, one line of words each, beside the bar;
- each row is spread by a normal curve (`smooth_bins`), because real per-strike
  gamma is a comb; between two expirations the mesh is a straight join;
- the largest reading is the full height, and the stage prints it in dollars;
- lines of one colour and strength share one `<path>`: about 45 KB a board.

The SVG is static, as the board is: no rotation. A terrain that is not whole
(wrong shape, a non-finite number, all zero, outside the price axis) draws the
flat stage, byte for byte what it was.

## Settings

`config/symbol_snapshot.toml [terrain]`: `enabled`, `band_pct`, `bins`,
`max_dte`, `keep_hours`, `smooth_bins`. All in Settings → Configuration.

## Steps taken

1. `gamma_terrain.py` (build, collect, take, publish) with tests.
2. `run_full_scan(on_chains=)`; `compute.run_scan` passes `gamma_terrain.collect`;
   `handlers.rescan` publishes.
3. `[terrain]` in the config loader, the TOML and the catalogue.
4. `snapshot_facts`: the view joins `views()`, and `stage["terrain"]`.
5. `snapshot_svg`: `_grid`, `_mesh`, `_meteor`, the near bars.
6. Manuals, page help, routes, CHANGELOG.

## Not done

- No rotation or drag on the page.
- No implied-volatility height.
- Not yet seen on live chains.
