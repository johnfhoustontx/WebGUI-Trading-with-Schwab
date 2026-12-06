# One Visual System Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The public site wears the app's colours, fonts and wordmark, generated from the tracked `config/theme.toml` (audit UI-03).

**Architecture:** A pure `shared/site_tokens.py` turns the tracked theme dict into a `:root` CSS block; `tools/build_site_tokens.py` writes it to the committed `deploy/site/assets/tokens.css`, which every site page links before `nocturne.css` and which `shared/site_nav.py` re-scopes for the live screens' menu. Fonts are self-hosted on both origins.

**Tech Stack:** Python 3.11 stdlib (`tomllib`, `colorsys`-free OKLCH arithmetic), static CSS, pytest.

**Spec:** `docs/plans/2026-12-06-one-visual-system-design.md`

## Global Constraints

- The generator reads the TRACKED `config/theme.toml` only (`tomllib.load`), never `config/local/` and never `webgui/pages/options/theme.py`.
- `render_tokens` raises `KeyError` naming `section.key` for any mapped key missing.
- `shared/site_tokens.py` and `shared/site_nav.py` import stdlib (+ `repo_paths` for site_nav) only — `test_site_nav.py::test_it_imports_nothing_but_the_stdlib_and_repo_paths` stays green.
- Custom property names in `tokens.css` are exactly those `nocturne.css` declares today, plus `--color-up`, `--color-down`, `--font-mono`, `--font-brand`, `--font-brand-weight`, `--brand-tracking`.
- Site body stays 15 px; app stays 13 px. No layout, spacing, radius change.
- No page may reach an external origin (`test_site.py::test_no_page_reaches_an_external_origin`).
- Site readers reference fonts at `/assets/fonts/…` only; `/static/fonts/…` is the app and live origins'.
- Styling rules from CLAUDE.md apply to any webgui change (no `.style()`).
- Write test files with the editor, never a heredoc.

## Review Focus

1. **A `theme.toml` colour written with uppercase hex or 3 digits** (`#6B86FF`, `#fff`) → the generator normalises to lowercase 6-digit, so the drift test is stable. Test in Task 1.
2. **An accent whose ramp step falls outside sRGB** → gamut-clipped by lowering chroma, never a channel outside 0–255. Test in Task 1 with a saturated green.
3. **`tokens.css` missing or unreadable when the live process starts** → `site_nav` builds an empty variable block and still serves; never raises. Test in Task 3.
4. **An operator override in `config/local/theme.toml`** → `tokens.css` unchanged. Test in Task 2 (write a scratch override, run the builder's render path, compare).
5. **A Blog entry built by `blog_svc` after the change** → its styles include `tokens.css` before `nocturne.css` (it takes them from the ideas page through `site_nav.page_parts`). Test in Task 2 (`test_sitewriter.py` expectation updated, not loosened).

---

### Task 1: `shared/site_tokens.py` — the renderer

**Files:**
- Create: `shared/site_tokens.py`
- Test: `shared/tests/test_site_tokens.py`

**Interfaces:**
- Produces: `render_tokens(theme: dict) -> str` (the full `tokens.css` text: header comment + one `:root { … }` block, ending `\n`); `oklch_ramp(hex_colour: str, lightness: tuple[float, ...], chroma_profile: tuple[float, ...]) -> list[str]`; `MAPPED_KEYS: tuple[tuple[str, str], ...]` (every `(section, key)` read); `LIGHTNESS: tuple[float, ...]` (nine steps, 100→900).

- [ ] **Step 1: Derive the constants.** In a scratch script, convert the current `nocturne.css` ramps (`--color-neutral-*`, `--color-accent-*`) to OKLCH. `LIGHTNESS` = the neutral ramp's nine L values (rounded to 3 dp). Accent chroma profile = each accent step's C ÷ C of `#9184d9`; neutral profile likewise against `#9397ab` (the neutral-500 step). Section lightness = L of `#262a60`, `#353b80`, `#4c5397`, with C profile against `#9184d9`. Record the numbers as module constants with a comment naming their source.

- [ ] **Step 2: Write the failing tests** in `shared/tests/test_site_tokens.py`:
  - `test_maps_the_shipped_values`: `render_tokens(tomllib.load(config/theme.toml))` contains `--color-bg: #0c1020;`, `--color-surface: #0f1428;`, `--color-text: #eef1f6;`, `--color-accent: #6b86ff;`, `--color-accent-2: #5877f2;`, `--color-up: #4dd6a0;`, `--color-down: #f08183;`, `--font-body: 'IBM Plex Sans', system-ui, sans-serif;`, `--font-brand: Montserrat`, `--font-brand-weight: 800;`, `--brand-tracking: .14em;`.
  - `test_every_nocturne_property_is_declared`: every `--color-*`/`--font-*` name in git's HEAD-version list (hard-code the 39 names from today's `nocturne.css`) appears once.
  - `test_a_missing_key_names_itself`: delete `palette.card_bg` → `pytest.raises(KeyError, match="palette.card_bg")`.
  - `test_hex_is_normalised`: `#6B86FF` and `#68f` in `[menu] accent` render `#6b86ff` / `#6688ff`.
  - `test_ramp_stays_in_gamut`: `oklch_ramp("#00ff00", LIGHTNESS, profile)` → nine `#rrggbb` strings.
  - `test_ramp_reproduces_todays_accent_ramp`: `oklch_ramp("#9184d9", …accent profile)` is within 2/255 per channel of today's `--color-accent-100…900` (proves the arithmetic).
  - `test_section_bands_are_lighter_than_the_surface`: OKLCH L of `--color-section` > L of `--color-surface` + 0.05.
  - `test_imports_only_the_stdlib`: every top-level module the AST imports is in `sys.stdlib_module_names`.

- [ ] **Step 3: Run** `.venv/Scripts/python.exe -m pytest shared/tests/test_site_tokens.py -q` → FAIL (module missing).

- [ ] **Step 4: Implement.** sRGB↔OKLab↔OKLCH with Björn Ottosson's published matrices; gamut clip by bisecting chroma down until all linear channels are in [0, 1]. Mapping exactly as the design's table; `--color-divider: color-mix(in srgb, <title> 16%, transparent)`; `--color-section*` from the accent at the section lightness steps; `--font-heading-weight: 500`. Header comment: `/* GENERATED by tools/build_site_tokens.py from config/theme.toml. Do not edit: edit theme.toml and rerun. */`.

- [ ] **Step 5: Run** the tests → PASS.

- [ ] **Step 6: Commit** `feat(site): render the site's tokens from theme.toml (UI-03)`.

### Task 2: The builder, `tokens.css`, and the site reading it

**Files:**
- Create: `tools/build_site_tokens.py`, `deploy/site/assets/tokens.css` (generated), `deploy/tests/test_site_tokens.py`
- Modify: `deploy/site/{index,blog,glossary,ideas,live,report}.html` (one `<link>` each), `deploy/site/assets/nocturne.css:7-66` (remove colour/font declarations; shadows → `var(--color-neutral-800/700/500)`), `services/blog_svc/tests/test_sitewriter.py:157` (expected styles), `config/theme.toml` header (one sentence: changes reach the site after `tools/build_site_tokens.py` and a commit)

**Interfaces:**
- Consumes: `render_tokens`, `MAPPED_KEYS` (Task 1).
- Produces: `tools/build_site_tokens.py [--check]` (exit 0 / 1); `deploy/site/assets/tokens.css`.

- [ ] **Step 1: Write the failing tests** in `deploy/tests/test_site_tokens.py`:
  - `test_tokens_css_is_current`: file text == `render_tokens(tomllib.load(THEME_TOML))`.
  - `test_an_override_never_reaches_the_site(tmp_path, monkeypatch)`: point the builder's override dir at a scratch `config/local/theme.toml` with `[menu] accent = "#ff0000"`; the builder's `render()` output is unchanged.
  - `test_every_page_links_tokens_before_nocturne`: for each of the six pages, index of `assets/tokens.css` < index of `assets/nocturne.css`.
  - `test_no_violet_left`: no file under `deploy/site/` except `tokens.css` contains `9184d9`, `a7a1db`, `968ae0`, `796cbf` (case-insensitive).
  - `test_stylesheets_declare_no_colour_or_font_tokens`: `nocturne.css` and `site.css` contain no `--color-…:` or `--font-…:` declaration.
- [ ] **Step 2: Run** `pytest deploy/tests/test_site_tokens.py -q` → FAIL.
- [ ] **Step 3: Implement** the builder (`render()` returns the string; `main(argv)` writes or checks), run it to write `tokens.css`, add the links, strip `nocturne.css`, recolour `favicon.svg`/`mark.svg` bars only if Task 5 has not run (else skip), update the sitewriter expectation to `('<link rel="stylesheet" href="assets/tokens.css">', '<link rel="stylesheet" href="assets/nocturne.css">', …)`.
- [ ] **Step 4: Run** `pytest deploy/tests -q`, `pytest services/blog_svc/tests/test_sitewriter.py -q` (from repo root), `pytest shared/tests -q` → PASS (the 8 Windows-only blog worker failures are not in these files).
- [ ] **Step 5: Add a CI row** if `deploy/tests` lacks one (`tests/test_ci_covers_every_suite.py` says).
- [ ] **Step 6: Commit** `feat(site): the site reads the app's tokens (UI-03)`.

### Task 3: The live screens' menu reads `tokens.css`

**Files:**
- Modify: `shared/site_nav.py:299-330` (`SITE_NAV_CSS` variable block), `shared/site_nav.py:200-205` (delete `FONT_HEAD_HTML`), its callers (`grep -rn FONT_HEAD_HTML webgui` — the site_nav one only)
- Test: `shared/tests/test_site_nav.py:211-226`

**Interfaces:**
- Consumes: `deploy/site/assets/tokens.css` (Task 2).
- Produces: `site_nav.SITE_NAV_CSS` (str), unchanged name; `site_nav._token_block(path=None) -> str`.

- [ ] **Step 1: Update tests:** `test_the_tokens_are_the_sites_tokens` compares the menu's declarations with `tokens.css`'s `:root` (every property the menu uses has the same value); new `test_an_unreadable_tokens_file_gives_an_empty_block(tmp_path)` → `_token_block(tmp_path / "none.css") == ""`; new `test_no_google_font_link` → `"googleapis" not in inspect.getsource(site_nav)` minus comments (or assert the attribute is gone).
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement:** `_token_block` reads the file, takes the `:root{…}` body, returns its declarations; `SITE_NAV_CSS` = `.ns-site-bar {` + that block + the non-token lines kept (`--ns-nav-pad`, font-size 15px, …). Remove `FONT_HEAD_HTML` and its use in `webgui/live_main.py` / `webgui/frame.py` if any.
- [ ] **Step 4: Run** `pytest shared/tests/test_site_nav.py -q` and `cd webgui && pytest tests -q -k "site_nav or frame or live"` → PASS.
- [ ] **Step 5: Commit** `feat(live): the site menu takes the shared tokens (UI-03)`.

### Task 4: Self-hosted fonts

**Files:**
- Create: `webgui/static/fonts/*.woff2`, `webgui/static/fonts/fonts.css`, `webgui/static/fonts/OFL.txt`; the same three under `deploy/site/assets/fonts/`
- Modify: `config/theme.toml` (`[typography] font_url`, `[brand] font_url` → `/static/fonts/fonts.css`), `webgui/pages/options/theme.py:660-700` (preconnect only when the URL host is `fonts.googleapis.com`), `deploy/site/assets/site.css:24-55` (Inter `@font-face` → removed), every site page (`<link rel="stylesheet" href="assets/fonts/fonts.css">` first), `shared/site_nav.py:436-470` (`_DOC_FONT_CSS` → Plex Sans + Montserrat from `/assets/fonts/`, family names `NS Site Plex` / `NS Site Brand`)
- Delete: `deploy/site/assets/inter-latin.woff2`, `inter-latin-ext.woff2`
- Test: `deploy/tests/test_site_fonts.py`, `webgui/tests/test_theme_fonts.py`, update `shared/tests/test_site_nav.py::test_the_bar_takes_the_sites_own_font_files_by_root_path`

- [ ] **Step 1: ASK THE OWNER** before downloading: source = the woff2 URLs Google's `css2` API returns for the two `theme.toml` URLs (latin + latin-ext only), total size measured from the CSS responses' file list. Do not fetch until they say yes.
- [ ] **Step 2: Fetch** into a scratch dir, keep latin + latin-ext faces, rename `<family>-<weight>-<subset>.woff2`, write `fonts.css` with relative `url(...)` and the `unicode-range`s from Google's CSS; copy to both folders; add the OFL text.
- [ ] **Step 3: Write tests:** two folders byte-identical (file set + bytes); `fonts.css` references only files that exist; no site file references `inter-` or `fonts.googleapis.com`/`fonts.gstatic.com`; `theme.build_font_head_html(load_theme())` and the brand one contain no Google host and no preconnect; with a Google `font_url` passed in, the preconnect is still emitted.
- [ ] **Step 4: Implement** the theme.py, theme.toml, site.css, pages and `_DOC_FONT_CSS` changes.
- [ ] **Step 5: Run** `pytest deploy/tests shared/tests/test_site_nav.py -q`; `cd webgui && pytest tests -q -k "theme or font or appearance"` → PASS; rerun Task 2's builder (`--check` must pass; family string unchanged).
- [ ] **Step 6: Commit** `feat(fonts): self-host Plex and Montserrat on both origins; drop Inter (UI-03)`.

### Task 5: Wordmark and marks

**Files:**
- Modify: `deploy/site/assets/site.css` (`.ns-lockup` text: `font-family: var(--font-brand); font-weight: var(--font-brand-weight); letter-spacing: var(--brand-tracking)`; "Neural" `var(--color-text)`, "Strike" `var(--color-accent)` — find the lockup's text spans in `index.html` first), `deploy/site/assets/mark.svg` (copy of `webgui/static/img/neuralstrike-mark.svg` if the shapes match; else recolour only), `deploy/site/assets/favicon.svg` (bar → `#6b86ff`), `config/theme.toml [brand]` comment (one palette now), `site.css:126-134` comment
- Create: `tools/build_site_icons.py` (favicon.ico 16/32/48, apple-touch-icon 180, social.png at its current size, from the SVG; uses whatever rasteriser the venv has — if none, report and stop rather than hand-edit)
- Test: extend `deploy/tests/test_site.py`'s existing four-places mark test to assert the accent fill; `deploy/tests/test_site_tokens.py::test_lockup_uses_brand_tokens`

- [ ] **Step 1: Write the tests**; **Step 2: run** → FAIL; **Step 3: implement**; **Step 4: run** `pytest deploy/tests -q` → PASS; **Step 5: commit** `feat(site): the app's wordmark and mark on the site (UI-03)`.

### Task 6: Measure, verify, document

**Files:**
- Modify: `deploy/tests/test_site.py:1343` (`MENU_FITS_FROM`) and the matching breakpoint in `site.css`, `docs/reference/website-vs-app-screens.md`, `docs/reference/blog.md`, `docs/manuals/user-guide/*.md` (Settings → Appearance changes the app, not the website), `webgui/page_help.py` (Appearance entry, if it says otherwise), `docs/CHANGELOG.md`, `docs/audits/2026-12-05-app-audit.md` (UI-03 row)

- [ ] **Step 1:** Open `deploy/site/index.html` in the built-in browser (file preview) at 1280 and 375 px; measure the menu's natural width as the existing test's comment describes; update `MENU_FITS_FROM` and the breakpoint together; screenshot every page at both widths.
- [ ] **Step 2:** `tools/ui_harness.py` a live screen; confirm the rail-foot menu is Plex and blue and no request goes to Google (network panel).
- [ ] **Step 3:** Docs as listed; rebuild manuals (`python docs/manuals/build_docs.py`).
- [ ] **Step 4:** Run every suite the batch touched (shared, deploy, webgui, blog_svc, root tests) — compare the failing SET to the 8 known Windows-only blog worker failures.
- [ ] **Step 5: Commit** `docs: one visual system (UI-03)`; ask the owner "merge and push".
