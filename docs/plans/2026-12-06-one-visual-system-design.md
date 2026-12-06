# One visual system for the site and the app (audit UI-03)

Date: 2026-12-06. Audit row: UI-03 in `docs/audits/2026-12-05-app-audit.md`.

## Intent

A visitor moves from the public site (`neuralstrike.co`, static files under
`deploy/site/`) into the live screens (`live.`, the second Tier-1 process) and
then, as the operator, into the app (`app.`). Today that is two visual systems
one click apart: the site is violet `#9184d9` on charcoal `#161826`, in Inter;
the app and the live screens are blue `#6b86ff` on navy `#0c1020`, in IBM Plex.
The live screens show both at once — app pages in Plex and blue, with the
site's Inter menu at the rail's foot (`shared/site_nav.py`).

The owner decided (2026-12-06):

1. **One system** — one palette and one typeface for site and app.
2. **The app's look wins** (option A): blue accent, navy surfaces, IBM Plex,
   the app's wordmark.
3. **Approach 2** (below): the site's tokens are generated from the shipped
   `config/theme.toml` into one committed file, with a drift test.

## Goals

- The site's colours, fonts and wordmark are the app's, taken from ONE source:
  the tracked `config/theme.toml` (merged over the defaults in
  `webgui/pages/options/theme.py`).
- Every surface loads its fonts from its own origin; nothing loads Google Fonts
  for the site, the app or the live screens.
- A test fails when the site's generated tokens fall out of step with
  `theme.toml`, and when any site file grows a violet literal again.

## Non-goals

- **Text size stays per surface.** The site keeps 15 px body for prose; the app
  keeps 13 px for dense tables. Size is density, not identity.
- **Layout does not change.** No page structure, spacing scale, radius or menu
  geometry moves. This is colours, fonts and the wordmark.
- **UI-02** (one profit/loss green and red across app pages) and **UI-04** (the
  entry panel's pre-Deep-Slate navy) are their own later batches.
- **Data colours are out of scope**: `weather.js`'s readings, the Dealer
  Positioning palette, `[console]`, `[flow]`, chart colourscales.
- **Social cards** (`shared/card_draw.py`, `services/blog_svc/card.py`) keep
  their own drawing palette in this batch.
- **The Blog's uploaded documents** keep whatever fonts their authors chose;
  `services/blog_svc/fonts.py` (which localises an upload's Google Fonts) is
  untouched.

## Anti-goals

- The operator's personal Settings → Appearance edits (`config/local/theme.toml`)
  must **never** reach the public site. The generator reads the tracked file only.
- The site must stay plain static files served by Caddy: no new process, no
  request to the live process to fetch colours, no change to `tools/promote.sh`.
- No layout regression on the site at 375 px (the menu's measured fit,
  `MENU_FITS_FROM` in `test_site.py`, is a MEASURED width: re-measure it with
  Plex in the browser and update the constant and the wrap breakpoint in
  `site.css` together, as that test's message asks. A wrap below the new value
  is fine; an overflow at 375 px is not).

## Approaches considered

1. **Copy the values by hand** into `nocturne.css` and `site_nav.SITE_NAV_CSS`,
   with a test comparing them to `theme.toml`. Smallest change; two copies
   forever.
2. **Generate the site's tokens from `theme.toml`** into one committed file,
   `deploy/site/assets/tokens.css`, which `nocturne.css` and `site_nav` read; a
   test fails when the file is stale. One source, nothing new at run time.
   **Chosen.**
3. **Serve the site's colours live** from the operator's current settings.
   Rejected: every site page would depend on the live process, and a bad colour
   edit would publish instantly.

## Design

### 1. The generator

Two pieces (decided after the builder check):

- **`shared/site_tokens.py`** — pure, stdlib only: `render_tokens(theme) -> str`
  takes the parsed TRACKED `theme.toml` dict (sections → keys) and returns the
  CSS. It reads only the keys in the mapping table and **raises** naming the
  missing key if one is absent: the tracked file ships every one of them, and a
  silent fallback would publish a colour nobody chose. It does not read
  `theme.py`'s defaults (a Tier-1 module; `shared/` must not import `webgui/`).
- **`tools/build_site_tokens.py`** — the CLI: `tomllib.load` of the tracked
  `config/theme.toml` itself (never `config_toml.read_layered`, which adds the
  operator's `config/local/` layer), then `render_tokens`, then writes
  `deploy/site/assets/tokens.css`. `--check` exits non-zero when the file
  differs. Run by hand after a `theme.toml` change.

`tokens.css` holds a header comment saying it is generated and by what, then
one `:root { … }` block of the custom properties `nocturne.css` declares today
(names unchanged, so `site.css` needs no edit). `deploy/site/assets/` is
tracked in git, so `tokens.css` and the font files reach prod through the
checkout like the existing `inter-*.woff2` do.

**Token mapping** (site property ← app key). The builder may adjust a pairing
if a rendered page shows a contrast problem, and records the change here.

| Site property | From `theme.toml` | Notes |
|---|---|---|
| `--color-bg` | `[palette] page_bg2` | `#0c1020` |
| `--color-surface` | `[palette] card_bg` | `#0f1428` |
| `--color-text` | `[palette] title` | `#eef1f6`; prose at 15 px wants the brighter step (current site `#e9e9ed` is the same role) |
| `--color-accent` | `[menu] accent` | `#6b86ff` |
| `--color-accent-2` | `[palette] primary_hover` | `#5877f2` |
| `--color-divider` | `color-mix(... [palette] title 16% ...)` | same expression as today |
| `--color-neutral-100…900` | ramp from `[palette] muted` | see ramps |
| `--color-accent-100…900`, `--color-accent-2-100…900` | ramps from the two accents | see ramps |
| `--color-section`, `-glow`, `-ghost` | the `[menu] accent` ramp, at the OKLCH lightness of today's `#262a60` / `#353b80` / `#4c5397` | the section bands must stay visibly lighter than `--color-surface`; the app's `input_bg` / `btn_hover` / `btn_border` were considered and rejected because they nearly merge with the surface (builder check) |
| `--color-up` / `--color-down` (new) | `[semantic] positive` / `negative` | for the site's card figures (`site.css` ~line 931 borrows them today) |
| `--font-heading`, `--font-body` | `[typography] family` | `'IBM Plex Sans', system-ui, sans-serif` |
| `--font-mono` (new) | `"'IBM Plex Mono', ui-monospace, monospace"` | |
| `--font-brand`, `--font-brand-weight`, `--brand-tracking` (new) | `[brand] font_family`, `font_weight`, `tracking` | the wordmark |

**Ramps.** `nocturne.css` generated its ramps in OKLCH on one shared lightness
scale (its comment at line 22). The generator does the same: keep the nine
lightness steps the current ramps use, take hue and chroma from the source
colour, and gamut-clip to sRGB. Pure arithmetic, in the tool (no new dependency).

Properties `nocturne.css` declares that are not colours or fonts (`--space-*`,
`--radius-*`, `--shadow-*`) stay in `nocturne.css` as they are. The shadows'
literal greys move to the neutral ramp's matching steps.

### 2. The site reads it

- Every site page (`index`, `blog`, `glossary`, `ideas`, `live`, `report`)
  links `assets/tokens.css` **before** `nocturne.css`.
- `nocturne.css` loses its colour and font declarations (they now live in
  `tokens.css`) and keeps everything else.
- Documents the site frames (Blog entries, the market report) get the bar from
  `site_nav.inject_into_document`; their font block (`_DOC_FONT_CSS`) switches
  from Inter to the self-hosted Plex files under `/assets/fonts/`.
- Blog entries written by `blog_svc` that link the site's stylesheets
  (`services/blog_svc/sitewriter.py`; see its test) link `tokens.css` too.

### 3. The live screens' menu

`site_nav.SITE_NAV_CSS`'s variable block is built at import from the committed
`tokens.css` (its `:root` declarations, re-scoped under `.ns-site-bar`), not
hand-copied; on an unreadable file it falls back to an empty block, as
`site_nav` already does for a missing menu page. `test_site_nav.py`'s
comparison against the site stylesheets then compares against `tokens.css`.
`site_nav.FONT_HEAD_HTML` (the Google Inter link) is removed: the live process
already loads Plex for its pages.

### 4. Self-hosted fonts

- Files (woff2, latin + latin-ext subsets, the weights in use):
  IBM Plex Sans 400/500/600/700, IBM Plex Mono 400/500/600, Montserrat 800.
  All three are SIL Open Font License; the licence text ships beside them.
- Two copies, because there are two origins and a Blog entry's policy allows
  fonts from the site origin only:
  - `webgui/static/fonts/` — served at `/static/fonts/` by both `main.py` and
    `live_main.py` (both already mount `/static`).
  - `deploy/site/assets/fonts/` — served by Caddy.
  A test asserts the two sets are byte-identical.
- One `fonts.css` beside each copy holds the `@font-face` rules (relative
  URLs, so the same file works on both origins).
- `config/theme.toml`: `[typography] font_url` and `[brand] font_url` become
  `/static/fonts/fonts.css`. `theme.build_font_head_html` and
  `build_brand_font_head_html` stop emitting the `fonts.googleapis.com`
  preconnect when the URL is local (a Google URL typed in Settings → Appearance
  still works and still gets its preconnect).
- Inter (`assets/inter-latin*.woff2`, `site.css`'s two `@font-face`) is deleted
  once nothing references it.
- **Which origin each reader uses.** Site pages, framed documents
  (`inject_into_document`) and `blog_svc`'s entry pages reference ONLY the
  site-origin copy, `/assets/fonts/…`, so a Blog entry's `font-src 'self'`
  policy (`services/blog_svc/clean.py`) is unchanged. `/static/fonts/` is for
  the app and the live screens only. No content-security policy changes.
- **Source and size.** The woff2 files Google Fonts' `css2` API serves today
  for exactly the URLs in `theme.toml` (latin + latin-ext subsets), so the
  glyphs are byte-for-byte what the app already shows. Budget: about 25 files,
  roughly 500 KB in all; the builder reports the real total. Fetching them is a
  download: the builder asks the owner first, naming the source and size.

### 5. The wordmark and images

- The site's lockup (`.ns-lockup` in `site.css`) takes `--font-brand`,
  `--font-brand-weight` and `--brand-tracking`: "Neural" in the title tone,
  "Strike" in the accent — the app's header lockup.
- **The site takes the app's mark.** `config/theme.toml [brand]` kept the
  app's mark (`webgui/static/img/neuralstrike-mark.svg`) apart from the site's
  (`deploy/site/assets/mark.svg`) only "since the two surfaces run different
  palettes"; with one palette that reason is gone. `assets/mark.svg` becomes a
  copy of the app's file, a test asserts the two are byte-identical, and the
  `[brand]` comment is corrected. `assets/favicon.svg` is redrawn from the
  same mark (its `#9184d9` bar becomes the accent).
- `favicon.ico`, `apple-touch-icon.png` and `assets/social.png` are
  regenerated from the recoloured SVG (a small script in `tools/`, kept, so the
  next accent change is one command). If a raster cannot be regenerated
  faithfully, the builder says so rather than shipping a hand-edited one.

### 6. Guards

- `deploy/tests/test_site_tokens.py`:
  - `tokens.css` equals `render_tokens(<tracked theme.toml>)` (the drift test);
  - no file under `deploy/site/` other than `tokens.css` contains the old
    violet family (`#9184d9`, `#a7a1db`, and the accent ramps' hexes), and
    `nocturne.css` / `site.css` declare no `--color-*` or `--font-*` property;
  - no site page or `site_nav` output references `fonts.googleapis.com` or
    `fonts.gstatic.com`;
  - every page links `tokens.css` before `nocturne.css`.
- `webgui` test: `FONT_HEAD_HTML` / `BRAND_FONT_HEAD_HTML` under the shipped
  config contain no Google host.
- The font-copies-identical test (above).
- A new tests folder or file needs its CI row (`tests/test_ci_covers_every_suite.py`).

### 7. Documentation

- `docs/reference/website-vs-app-screens.md` and `docs/reference/blog.md`:
  the site now wears the app's tokens; how to regenerate.
- `config/theme.toml` header comment: a change here reaches the public site
  only after `tools/build_site_tokens.py` is run and committed.
- User Guide / Reference Guide: Settings → Appearance changes the app, not the
  website (one sentence where Appearance is described). `page_help.py` for the
  Appearance page if it says otherwise.
- CHANGELOG entry; audit row UI-03 marked done.

## Verification

There is no dev environment. Substitutes, each stated in the CHANGELOG:

- The site's static files opened locally in the browser at 1280 px and 375 px:
  every page, the menu fit, the lockup, a Blog entry and the report frame.
- `tools/ui_harness.py` for a live screen with the site menu at the rail foot.
- After promote: the three origins checked read-only for no Google Fonts
  request (network panel) and the new accent.

## Left to the builder

- The exact OKLCH lightness steps (read them off the current ramps).
- Small contrast adjustments to the mapping table, recorded here.

## Calls made after the builder check (owner to confirm while reading)

1. The site takes the app's mark file, not a recolour of its own (section 5).
2. Section bands come from the accent ramp at today's lightness, not from the
   app's darker input/button steps (mapping table).
3. The generator reads the tracked `theme.toml` alone and fails on a missing
   key; `site_nav` reads the committed `tokens.css` (section 1, 3).
4. Font files: Google's own woff2 for the current URLs, ~500 KB, site-origin
   copy for every site reader; no policy change (section 4).
5. `MENU_FITS_FROM` is re-measured with Plex, not held (anti-goals).
