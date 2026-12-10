# /sentiment: the Desk's dials and regime slabs — design

Date: 2026-12-10. Size: a small change to one page (four page modules, their
tests, the hover guide and three manuals).

## Intent

The operator asked for the Sentiment, Trend and Regime tiles on `/sentiment` to
look like the Desk's: needle gauges and the five glass regime slabs. The page
keeps being the detail screen — nothing it shows today is lost; the readings
move from number-and-bar cards onto dials.

Agreed through three harness previews (2026-12-10): layout A (dial inside the
card, detail kept below it), then the Signals card as a dial, then the Bias dial
dropped.

## Approaches

- **A — dial inside each card, detail kept (chosen).** The Desk's gauge replaces
  each card's hero number and Day/Week/Month bars; the card keeps its pill,
  verdict, confidence and links.
- **B — the Desk's strip as is.** Gauges and slabs only, detail on hover. Rejected:
  the trend verdict, confidence and the horizons' numbers would leave the page
  that exists to show them, and it would be a copy of the Desk.
- **Bias dial in Signals — dropped.** The operator asked for one; the preview
  showed it always points where the Sentiment needle points (same score, same
  five bands — why the Desk dropped its Bias tile on 2026-11-30). Bias stays as
  the Sentiment dial's own word.

## The design

Top row, three cards, unchanged grid (`1fr 1fr 1.05fr`):

1. **Market Sentiment** — head and scale/close note as today; the Desk's
   Sentiment gauge (`desk_gauges.sentiment_gauge`, drawn by `gauge3d`), needle
   at Day, W / M rim marks; its hover the Desk's sentence. Under it the Bias pill
   (`LEANS BEARISH 3.47`) and `Day 35 · Week 42 · Month 47`. Footer: model
   confidence and its segmented bar, **position size** (moved here from the
   dropped Bias tile, since it is the Bias word's size), `COMPONENTS →`.
2. **Market Trend** — the Desk's Trend gauge, its close note beside the title;
   the state pill (`GLIDING`) and the three horizons; the verdict block
   (`LACK OF BEARISHNESS` + guidance) and `TREND DETAIL →` as today.
3. **Signals** — one full-width **Momentum** gauge (`desk_gauges.momentum_gauge`)
   with its word and the 3-session change; then Yesterday / Change, the
   rate-of-change bars and the divergence box, as today. The Bias and Momentum
   number tiles go.

Below, full width, the **Regime** tile: `regime_strip`'s five slabs (sweep on the
first paint and on a changed commit, then the committed regime lit; Trending
wears its direction), and under them, in the same card, a **collapsed**
expander "Regime share, lead and diagnostic tags" with the regime's as-of note.
Inside: the Lead / Tightest Today pair and the diagnostic tags on the left, the
Regime Share table and its three callouts on the right. The round regime dial
card goes. The footer line stays under everything.

## Constraints and decisions for the builder

- **Persistent, not rebuilt.** `console_page.apply` rebuilds the console on each
  version bump (every 2 min). The regime tile and the expander must be mounted
  ONCE in `render()` and painted in place (`regime_strip.paint`), so the sweep
  does not replay and the expander keeps the state the operator left it in. The
  three cards and the expander's inside may still be rebuilt.
- Tier-1 only; every reading already arrives in the views the page reads.
  `console_*` modules must not import `pages.desk` (desk imports them): the
  tile/title classes the Desk passes to `regime_strip.mount` move to where both
  can read them, or the console defines its own.
- Tailwind-only, no new colours: the gauges and slabs bring their own.
- Click on the slabs toggles the expander (my call; on the Desk the click goes to
  this page).
- No reading: gauges draw no needle ("No reading yet." hover), slabs stay dim —
  the Desk's behaviour, already tested in `desk_gauges` / `regime_strip`.
- The public site publishes `/sentiment`; both modules already render there on
  the public Desk.
- The pushed phone image is a separate renderer and is not changed (see the
  follow-up below, which changed it).
- Remove what no longer has a caller (`_hero`, `_meters`, `render_dial_card`, …);
  keep anything another page or the service still imports (`console_dial` is
  used by `options_svc/market_console.py`).
- Docs in the same change: `page_help.py` `/sentiment`, the User Guide,
  Reference Guide and Technical Reference passages on this screen,
  `docs/webgui-routes.md`, and a CHANGELOG entry.

## Left to the builder

Gauge widths inside the cards, the expander's exact label styling, and test
shape — following `test_sentiment.py`, `test_console*.py`, `test_desk.py`.

## Follow-up (same day): the pushed Market Snapshot image

**Asked.** "The push to Discord and Telegram should also display the same
graphic"; then, instead of the share table and tags, "just include the http link
to the page".

**Approaches considered.**
1. *Draw the dials and slabs again in the service* (the old mirror pattern).
   Cheap to start, and it drifts: the image had already fallen a design behind
   once.
2. *Move the drawing code to `shared/` and have both tiers call it* (chosen).
   `gauge3d` and `desk_gauges` were already pure (no NiceGUI); only the slabs
   needed splitting into values (`shared/regime_slabs.py`) and each tier's
   styling (Tailwind classes on the page, CSS in the image).
3. *Screenshot the live page.* Needs a signed-in browser on the server and ties
   the push to the page being up; rejected.

**Decisions.**
- The image shows the three cards and the five slabs, committed regime lit, no
  sweep. The share table, lead, tags and callouts are not drawn; the caption
  links the page (`config/notify.toml [market_snapshot] page_url`, blank = the
  app's own `/sentiment`, https only) and a line under the slabs names it.
- The Trending tones use the image palette's `trend_down` / `trend_mixed`,
  pinned to `config/theme.toml [semantic]` by a test (Tier 2 cannot import the
  page's theme module).
- Icons: the Material Icons font is read from the installed NiceGUI package's
  `static/fonts.css` (hashed file names are looked up, not written down); with
  no font the slabs have no pictures, never the icon's name as text.
- The Pillow fallback card (`snapshot_card.py`, used with no browser) is
  unchanged.
