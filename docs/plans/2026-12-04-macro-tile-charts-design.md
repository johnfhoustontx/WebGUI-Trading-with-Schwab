# Macro Board tile charts (TradingView) — design

2026-12-04. Size: a small change. Approved approach: A (TradingView's embedded chart).

## Why

The operator checks a tile on the Market Dashboard (Macro Board, `/market`, and the
public `/macro` on `live.`) when it moves or flashes. Today the hover shows only text:
the tile's description, or a fund's top-holdings card. A chart of today's move answers
"what did it actually do" without leaving the board.

## What it does

- Hovering a tile opens its popup **after the pointer has rested on the tile for
  500 ms** (the operator's choice; today the holdings card waits 250 ms and the
  description tooltip opens at once). The delay applies to the whole popup, text and
  chart alike, so sweeping the pointer across the board opens nothing and loads no
  chart. It is a config value (`hover_delay_ms = 500`). The popup's content is as
  today: description or holdings card on top, unchanged. Below it, a TradingView chart of that tile's symbol: **5-minute bars,
  today's session**.
- The popup **stays open while the pointer is on it** (as the new-highs count menus
  do), so its controls can be used. Leaving both tile and popup closes it.
- An **Expand** button in the popup opens TradingView's own chart page for that symbol
  in a **new window/tab**, with every timeframe and tool.
- Same behaviour on the private app and the public `/macro` page (one page module
  renders both).

## Goals / non-goals / anti-goals

- Goal: a quick look at a tile's day, from the hover.
- Non-goal: a charting workstation in the app; drawing, indicators and other
  timeframes are what Expand is for.
- Non-goal: Schwab data in the chart. The tile keeps Schwab's live price beside it.
- Anti-goal: a slower board. No chart loads until a hover; at most ONE chart frame
  exists at a time, and closing the popup drops it. The 2 s repaint must not reload
  an open chart.
- Anti-goal: a chart of the wrong thing. A tile with no honest TradingView equivalent
  shows its text and no chart, never a guess.

## Approaches (decided)

- **A — TradingView's embedded chart widget in the popup; Expand links to
  tradingview.com. CHOSEN.** Small build, no Schwab request budget, no new write path
  on the public process. Cost: 1–2 s to draw per hover; futures and CBOE indices are
  delayed (~10–15 min) on the free widget; TradingView's logo is required.
- B — TradingView's open-source Lightweight Charts drawing Schwab 5-minute bars.
  Rejected: needs ~85 symbols' bars published by `market_svc` (a real share of the
  proxy's 5/s budget) or a fetch on hover, which the public process cannot send; a
  new JS dependency; much larger for a quick check.
- C — a Highcharts line from Schwab bars. Rejected: B's data cost, and not TradingView.

## Constraints (from the codebase)

- Tier 1 stays engine-free; the chart is a frame (`ui.element("iframe")`, as the Blog
  and Desk already use), never `ui.html` (it strips iframes) and never a `<script>`.
- Tailwind-first; no `.style()`. Page kit for any button (`kit.button`).
- **Configurable by default:** the symbol map, interval, theme, hover delay and an on/off switch go
  in a new `config/market_charts.toml` with `webgui/config_schema.py` entries. A loader
  in `shared/` that Tier 1 may import (stdlib + `shared.config_toml` + `repo_paths`),
  added to the Tier-1 allow-list in CLAUDE.md with its own import-set test, OR the
  service attaches the TradingView name to each tile — builder's choice, see below.
- No security header blocks it today: the app host sends only `frame-ancestors 'self'`
  (about who frames *us*), and `live.` sends none on pages.
- Manuals: `webgui/page_help.py` (the Market Dashboard guide), the User Guide and
  Reference Guide's Market Dashboard sections, `docs/webgui-routes.md`, and a
  CHANGELOG entry, in the same change.

## Symbol mapping (my calls, correctable)

- A plain stock/ETF tile (SPY, XLK, NVDA, EWJ, …) passes through as-is.
- `$`-indices and futures map explicitly: e.g. `VIX`→`CBOE:VIX`, `SPX`→`SP:SPX`,
  `NDX`→`NASDAQ:NDX`, `/ES`→`CME_MINI:ES1!` (continuous front month, so no quarterly
  roll to maintain), `$TICK`→`USI:TICK`, `$ADVN`/`$DECN`→`USI:ADVN.NY`/`USI:DECL.NY`.
  The builder confirms each name resolves on TradingView before shipping it.
- `$DXY` (quoted via UUP) charts `TVC:DXY`, the index the tile names.
- No chart: the computed and in-house tiles — `$ADVN-$DECN`, Put/Call, Net Prem, BIG10,
  and any symbol absent from the map that is not a plain ticker.

## Left to the builder

- One shared popup re-anchored per tile vs. a popup per tile with the frame created on
  open — either is fine within the "one frame at a time" rule.
- The exact widget URL and parameters for 5-minute / today (verify in a browser that
  the range is today's session and the theme matches the dark board).
- Where the mapping is resolved (Tier-1 loader vs. a `chart_symbol` field the service
  adds to each tile; the latter keeps Tier 1's allow-list unchanged — preferred).
- Popup size (about 400 × 220 for the chart) and what a touch screen does (today a
  long-press opens the tooltip; keep parity).
- Verification: the local page harness (`tools/ui_harness.py`) on a fake bus, in a
  browser, hovering a mapped, a futures and an unmapped tile.
