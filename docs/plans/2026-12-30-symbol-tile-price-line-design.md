# Symbol page tiles: the price line, and the missing logos

2026-12-30. The owner supplied a tile mock-up ("A · Session") and asked for every tile on
`/symbol` to follow it, and for eleven stocks without a logo to get one.

## The tile

Logo and ticker with the company name under them on the left; the price with the day's change in
dollars and percent on the right; then a 320 x 64 price line with two captions.

| When (Central) | Left stretch | Right stretch | Captions |
|---|---|---|---|
| Pre-market | the last session | from 06:00 to the open | Closed at · Pre-market · 8:30 |
| The session | the last session | the open to the close | Closed at · Today · 15:00 |
| After the close, overnight, closed days | the session that just ended | its post-market, to 19:00 | Closed at · Post-market · its move |

- The mock-up shows only the pre-market. The other two rows are our reading of it.
- Times are Central, like the rest of the app (the mock-up's 9:30 is New York).
- Colours and type are the app's own (`config/theme.toml`), not the mock-up's Archivo and hex values.
- The mock-up has no sector and no bull or bear mark, so the tiles lost both; the board has them.

### The raised line (second mock-up, same day)

The owner's second file changes only the drawing: a fill between each line and the close, a line
with a dark copy, a shadow and a highlight, and a lit ball for the newest price.

- The mock-up shows a price above its close. Below it, the fill hangs from the rule and takes the
  loss colour. Each fill is strongest at the point furthest from the close.
- The light and dark shades are mixed from the theme's colours, so a changed `[semantic]` pair
  carries through.
- An SVG id is the whole page's. Each tile's four ids carry a digest of its symbol; a shared id
  would paint every tile with the first one's colours.
- It costs about 3.4 KB of markup a tile, sent again only when that tile's line moves.

## Where the line comes from

`market_svc/held_lines.py` publishes `cache:market:held_lines`. Schwab's 15-minute bars, extended
hours included, are fetched once per symbol after a start and after each close, four symbols beside
one quote poll and outside the options scan's minutes: about 110 to 150 calls each time. The Macro
Board's quote poll, which already carries the held symbols, supplies every newer price.

- A price is placed at the time it traded, so last evening's price is never drawn as this morning's.
- The close is the quote's price less its change (after the close, less its post-market change).
- Outside the session Schwab's quote falls back to the regular close for some seconds and
  returns. The tile price flickered with it; `held_quotes` now keeps the last extended price
  through one, and the line ignores it.
- Schwab's pre-market bars begin at 06:00, measured on prod 2026-12-30; the panel starts there.

## Logos

The lookup takes public domain files from Wikimedia Commons only. Why the eleven had none: NVDA and
APP are under other licences; AAL's logo is on a different Wikidata entry than its listing; ASML was
searched under its full share-class name (fixed in `pictures/logos.full_name`; that miss is remembered for 14 days, so ASML also has a site entry); the rest have no
logo on Wikidata.

The owner chose to use the companies' own icons for these (2026-12-30): `[logos] sites` in
`config/symbol_snapshot.toml`, fetched daily, the last good one kept when a site is down. NVDA and
COHR are files the owner supplied (`services/trade_svc/logo_files/`; COHR is the emblem cut from
the wordmark, which cannot be read at 28 pixels). None of these reach a card the app posts: the
cards call `services/pictures/logos.py`, which stays public domain only. A stock with no logo shows
its first two letters.
