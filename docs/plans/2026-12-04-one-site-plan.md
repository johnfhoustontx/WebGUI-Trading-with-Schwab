# One site, phase 1 (one frame) — implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The public website renders the app's own frame (left rail, header,
breadcrumb, group tab strips) from one module both processes build with; the
owner's block is absent from it, a site-links section takes its place, and the
frame has a phone layout on both origins.

**Architecture:** Move the frame out of `webgui/main.py` into a new seam module
`webgui/frame.py` that imports nothing private. `main._layout` calls
`frame.build(...)` with an `OwnerHooks` object (badges, status card, the
System foot, the pin setting); `live_main._render` calls it with
`owner=None` and the site's links. In public mode the frame filters the menu
to published routes and links through `shell.route_for`.

**Tech Stack:** Python 3.11, NiceGUI (Quasar drawer/header/tabs), pytest.

**Spec:** [docs/plans/2026-12-04-one-site-design.md](2026-12-04-one-site-design.md)
(sections 1, 2 and "Phasing → Phase 1").

**Run tests with** (from the worktree root; the worktree has no venv):

```bash
PY="D:/WebGUI Trading with Schwab/.venv/Scripts/python.exe"
(cd webgui && "$PY" -m pytest . -q)          # webgui suite
(cd shared && "$PY" -m pytest tests -q)      # shared suite (site_nav)
```

Before Task 1, run both suites once and save the failing SET and skipped SET
(`-rfs`) as the baseline; every later run is compared by set, never count.

## Global Constraints

- No page may `import main`, and neither may `live_main` or `frame`.
  `frame.py`'s non-stdlib imports are CLOSED: `nicegui` (`ui` only),
  `shell`, `page_help`, `pages.session_clock`, `pages.options.theme`,
  `pages.ui_guard`, `shared.market_calendar`, `repo_paths` (plus
  `frame_geometry` if Task 6 creates it). Stdlib is free. Never `bus_client`, `app_settings`, `auth*`, `login_page`,
  `proxy`, `alerts`, or any page module.
- The owner's app above the phone width is unchanged: same rows, order,
  badges, dots, status card, toasts, pin behaviour, breadcrumb, tab strips.
- In public mode nothing owner-only is BUILT (not built-then-hidden): no
  ACCOUNT section, no status card, no System rows, no badges or dots, no
  audio element, no watcher timer, no proxy or idea banner.
- Every link a public page carries is either a route `shell.route_for`
  resolves (a published screen) or a page on `https://{repo_paths.SITE_HOST}/`.
  Never `app.`'s host.
- Tailwind-first styling; `ui.add_css` only for Quasar-internal DOM, media
  queries and rules keyed on an ancestor state, as `_NAV_CSS` already is.
- Configurable by default: the phone width lives in `config/theme.toml`.
- Correct `CLAUDE.md` and the reference docs in place; no appended
  corrections, no test counts, no SHAs in `CLAUDE.md`.

## Review Focus

1. **A visitor clicking any rail row or tab** must land on that screen's
   PUBLIC address (`/flow`, not `/options/flow`) — Task 3 asserts every
   href/`to` the public frame builds is in `PUBLIC_ROUTES.values()` or on the
   site host.
2. **A group whose children are only partly published** (Options: Market
   Scanner and Rescue public, five private) must show only the published
   tabs, and its rail row must land on the first PUBLISHED child, not
   `children[0]` (`/options/scanner` happens to be both; Trend & Sentiment's
   first child `/market` is published as `/macro`) — Task 3 tests a group
   whose first child is unpublished with a stub route map.
3. **Two visitors at once**: `_alert_refs`, `_badge_refs`, `_status_refs` are
   module-level dicts in `main`; the public frame must not touch them or any
   module-level dict of its own — Task 3 asserts building twice leaves no
   module-level state in `frame` changed.
4. **A phone-width owner session** must still reach Settings, Status and Sign
   out (the drawer opens from the logo) — Task 4 asserts the drawer's props
   and that the logo handler opens it below the width.
5. **The site's menu file missing** (`blog.html` unreadable): the public frame
   still renders, with no site-links section and the logo linking home —
   Task 1 returns `[]`, Task 3 tests the empty case.

---

### Task 1: `site_nav.site_links` — the site's links as data

**Files:**
- Modify: `shared/site_nav.py` (beside `site_nav_html`)
- Test: `shared/tests/test_site_nav.py`

**Interfaces:**
- Produces: `site_links(*, site_host: str | None = None, page=None) -> list[tuple[str, str]]`
  — `[(label, absolute_url), ...]` in the menu's order, `"Home"` first
  (`https://{host}/`), then each `ns-navlink` and the Live Desk button, labels
  from the anchor text with tags stripped and whitespace collapsed. `[]` on
  any failure `site_nav_html` answers `""` to (bad host, unreadable file, not
  exactly one nav, any href not plain).

- [ ] **Step 1: Write the failing tests** in `shared/tests/test_site_nav.py`:
  - `test_site_links_follow_the_menu_in_order` — against the real
    `MENU_PAGE`, labels equal `["Home", "Market report", "Trade ideas",
    "Blog", "Glossary", "Community", "Live Desk"]`, and every URL starts with
    `f"https://{repo_paths.SITE_HOST}/"`; Community's ends `index.html#community`
    → `"#community"` on the home URL (as `_absolute` does).
  - `test_site_links_are_empty_when_the_menu_cannot_be_read` — `page=` a
    missing path → `[]`.
  - `test_site_links_refuse_a_menu_with_a_foreign_address` — a tmp page whose
    nav holds `href="https://evil.example/x"` → `[]`.
  - `test_site_links_refuse_a_bad_host` — `site_host="not a host"` → `[]`.
- [ ] **Step 2:** run `(cd shared && "$PY" -m pytest tests/test_site_nav.py -q)`; expect the four to fail (no attribute).
- [ ] **Step 3:** implement `site_links` reusing `_NAV_RE`, `_HREF_RE`,
  `_PLAIN_HREF_RE`, `_HOST_RE` and `_absolute`; share the validation with
  `site_nav_html` through one private helper rather than a second copy.
- [ ] **Step 4:** run the shared suite; the new tests pass and the set of failures equals the baseline.
- [ ] **Step 5:** commit `feat(site_nav): the site's menu links as data`.

---

### Task 2: `webgui/frame.py` — the frame moves out of `main`, app unchanged

A pure move plus one seam. No behaviour change in the app.

**Files:**
- Create: `webgui/frame.py`
- Modify: `webgui/main.py` (remove the moved code; `_layout` calls
  `frame.build`; re-export every moved name main's tests import, each line
  `# noqa: F401` naming the reader)
- Modify: `webgui/login_page.py` only if needed to keep `LOGOUT_ROUTE` (it stays defined there)
- Test: `webgui/tests/test_shell_seam.py` (add the frame's import pin), `webgui/tests/test_frame.py` (new)

**Moves to `frame.py`** (names unchanged): `OPTIONS_CHILDREN`,
`SENTIMENT_CHILDREN`, `OPTIONS_RAIL`, `MARKET_NEWS_CHILDREN`,
`STRATEGY_TOOLS_CHILDREN`, `TRADE_CHILDREN`, `FLAT_NAV`, `MORE_CHILDREN`,
`SETTINGS_CHILDREN`, `SYSTEM_RAIL`, `SYSTEM_DANGER_ROUTE`, `SYSTEM_SECTION`,
`_NAV_GROUPS`, `_sec_group`, `_sec_page`, `NAV_SECTIONS`, `_group_children`,
`_NAV_LABEL`, `_TAB_COLOR` (and the favicon helpers it feeds only if they
need nothing private), `breadcrumb_trail`, `nav_pin_tooltip`, `window_title`,
`market_status_parts`, `market_pill_parts`, `mount_market_pill`,
`_PILL_REFRESH_SEC`, `NAV_WIDTH_RAIL`, `NAV_WIDTH_OPEN`, `drawer_width`,
`_NAV_CSS` (both halves), `_help_tooltip`, `_count_badge`, `_set_badge`,
`_alert_dot`, `_set_alert`, `_nav_icon`, `_nav_link`, `_nav_group_link`,
`_nav_danger_link`, `_nav_section_header`.

**Stays in `main`:** `_NAV_BADGES`, `_badge_refs`, `_group_badge_refs`,
`_alert_refs`, `_group_alert_refs`, `_status_refs`, `_STATUS_CARD`,
`_status_card`, `_apply_status_card`, `_toggle_pin`'s `app_settings` read and
write, `_acknowledge`, `_recompute_badges`, the watcher, the audio element,
the ticker call, the content column, the proxy banner, the idea banner,
`_page` and the favicon wiring.

**`SYSTEM_RAIL`'s logout route:** `frame.py` holds the literal `"/logout"` as
`LOGOUT_ROUTE`; `test_frame.py` pins `frame.LOGOUT_ROUTE == login_page.LOGOUT_ROUTE`.

**Interfaces:**
- Produces:
  ```python
  @dataclass(frozen=True)
  class OwnerHooks:
      badge_count: Callable[[str], int]                    # route -> count (main: _NAV_BADGES.get(r, 0))
      on_row_dots: Callable[[str, tuple], None]            # route, (rail_dot, open_dot)
      on_group_dots: Callable[[str, tuple, list[str]], None]  # label, dots, child paths
      on_tab_badge: Callable[[str, Any], None]             # route, ui.badge
      foot: Callable[[str], None]                          # active -> builds status card + SYSTEM_RAIL rows
      pinned: bool                                         # app_settings "nav_pinned" at build
      on_pin: Callable[[bool], None]                       # persist the new pin state

  def build(active: str, *, owner: OwnerHooks | None,
            site_links: Sequence[tuple[str, str]] = ()) -> None
  ```
  `build` emits the frame CSS, the drawer, the header and the tab strip /
  subtab slot (filling `shell._SUBTAB_SLOT` and `shell._breadcrumb_leaf` as
  `_layout` does today). It does NOT build the content column, the ticker,
  the audio element or any timer other than the pill's and the session clock's.
  `owner=None` is public mode (Task 3).
- Consumes: `shell.route_for`, `shell.is_public` (Task 3 uses them).

- [ ] **Step 1: Write the failing tests:**
  - `test_shell_seam.py::test_frame_imports_only_its_closed_list` — parse
    `webgui/frame.py`'s AST; the set of imported NON-stdlib modules
    (`sys.stdlib_module_names` filters the rest) equals the Global
    Constraints list exactly.
  - `test_shell_seam.py::test_frame_never_imports_main_transitively` — in a
    fresh interpreter (the pattern `test_live_main.py` uses), `import frame`
    leaves `main`, `bus_client`, `app_settings`, `auth`, `login_page` out of
    `sys.modules`.
  - `test_frame.py::test_logout_route_matches_the_login_page`.
  - `test_frame.py::test_main_reexports_the_moved_names` — for each moved
    name, `getattr(main, name) is getattr(frame, name)`.
- [ ] **Step 2:** run them; expect failure (no module `frame`).
- [ ] **Step 3:** create `frame.py` with the moved code and `OwnerHooks` /
  `build`; replace the drawer/header/strip part of `main._layout` with
  `frame.build(active, owner=_owner_hooks())`, where `_owner_hooks()` wraps
  the globals that stay in `main` (the drawer foot moves into `foot`; the
  pin's `_toggle_pin` becomes `on_pin`).
- [ ] **Step 4:** run the whole webgui suite: the new tests pass; the failing
  set equals the baseline (every existing `test_shell.py` / `test_trade_shell.py`
  assertion still holds — that is the proof the app is unchanged).
- [ ] **Step 5:** commit `refactor(webgui): the frame moves to frame.py`.

---

### Task 3: the frame's public mode

**Files:**
- Modify: `webgui/frame.py`
- Test: `webgui/tests/test_frame.py`

**Behaviour when `owner is None`:**
- A rail entry is built only if its route (a page) or ANY child route (a
  group) resolves through `shell.route_for`. A caption (MARKETS, STRATEGY)
  is built only if its section keeps at least one entry, and its count is the
  number kept. The ACCOUNT section and `SYSTEM_RAIL` are never built, by
  rule (named in a module constant `PUBLIC_HIDDEN_SECTIONS = ("ACCOUNT",)`),
  even if a route in them were published.
- Every link target is `shell.route_for(private_route)`; a group row targets
  its first PUBLISHED child.
- The tab strip shows only published children; `on_value_change` navigates
  with `shell.navigate_to(private_route)`.
- No dots and no badges are built; the help tooltip is built (`page_help`).
- The logo is a link to `f"https://{repo_paths.SITE_HOST}/"` (with the brand
  mark image), not the pin button; the drawer is the unpinned rail.
- The foot (where `owner.foot` goes in the app) holds a site-links section:
  a hairline, a caption `repo_paths.SITE_HOST.upper()` (e.g.
  `NEURALSTRIKE.CO`) rather than a literal, and one row per `site_links` entry, each an
  external `ui.link(label, url)` with icon `open_in_new`, styled as
  `_nav_link` rows. Empty `site_links` → no section at all.
- `breadcrumb_trail`, the session clock and the market pill are built as in
  the app.

- [ ] **Step 1: Write the failing tests** in `test_frame.py`, driving
  `frame.build` under the real `ui` and collecting the new elements (the
  `_rendered` pattern in `test_live_main.py`), with `shell.publish(live_screens.PUBLIC_ROUTES)`
  in a fixture and `shell.unpublish()` after:
  - `test_public_frame_links_only_to_published_routes_or_the_site` — every
    `href`/`to` prop and every `href=` in `ui.html` markup is in
    `PUBLIC_ROUTES.values()` or starts with the site URL. (Review Focus 1)
  - `test_public_frame_builds_no_account_or_system_rows` — no element's text
    is any of `Portfolio`, `More`, `System Status`, `Settings`,
    `Stop All Services`, `Sign out`, `Data feed`. (Global Constraints)
  - `test_public_frame_hides_unpublished_pages` — no `Symbol`,
    `Opening Scalp`, `Trade Analyzer` row; `Dealer Positioning`,
    `Flow Alerts`, `Strategy Finder` rows present.
  - `test_a_partly_published_group_lands_on_its_first_published_child` — with
    a stub route map publishing only `/sentiment/rrg` of Trend & Sentiment,
    that group's row targets the RRG public route and its strip (when
    `active="/sentiment/rrg"`) holds one tab. (Review Focus 2)
  - `test_public_frame_builds_no_dots_or_badges` — no element carries
    `nav-alert-rail`, `nav-alert-open` or a `ui.badge`.
  - `test_building_twice_leaves_no_module_state` — snapshot every module-level
    dict/list/set in `frame` before, build twice, compare equal. (Review Focus 3)
  - `test_the_logo_goes_home_on_the_public_origin` — one link with the site
    URL wraps the brand mark; no button carries `nav_pin_tooltip()`.
  - `test_site_links_section_lists_each_link` / `test_no_site_links_no_section`
    (Review Focus 5).
  - `test_the_owner_frame_is_unchanged_by_public_mode` — with
    `shell.unpublish()` and a stub `OwnerHooks`, the ACCOUNT caption and every
    `SYSTEM_RAIL` label are built, `foot` is called once with `active`.
- [ ] **Step 2:** run `test_frame.py`; expect these to fail.
- [ ] **Step 3:** implement public mode in `frame.build` and the row builders
  (pass `owner` down; a `None` owner skips dots/badges).
- [ ] **Step 4:** run the webgui suite; new tests pass, failing set equals baseline.
- [ ] **Step 5:** commit `feat(frame): the public mode of the frame`.

---

### Task 4: the phone layout (both origins)

**Files:**
- Modify: `webgui/frame.py`, `webgui/pages/options/theme.py`, `config/theme.toml`
- Modify: `webgui/pages/settings_appearance.py` (or wherever `appearance.GROUPS` lives) only if `test_appearance.py::test_every_editable_key_is_on_the_screen_exactly_once` enumerates the new key
- Modify: `tools/ui_harness.py` (a `--frame ROUTE` flag)
- Test: `webgui/tests/test_frame.py`, `webgui/tests/test_theme.py`

**Decisions:**
- Config: `config/theme.toml` new section `[frame]` with
  `phone_width = 960  # px: below this the rail becomes a slide-out menu`.
  `theme.py` exposes `FRAME_PHONE_PX: int`, default 960, any non-integer or
  value outside 320..2000 → 960 (never raises).
- Drawer: `behavior=default breakpoint={FRAME_PHONE_PX}` replaces
  `behavior=desktop`, with `show-if-above` so above the width it opens laid
  out exactly as today; below it Quasar makes it an overlay, closed.
- Logo: one click handler for both modes. It asks the browser
  `await ui.run_javascript("window.innerWidth")`; below `FRAME_PHONE_PX` it
  calls `drawer.toggle()`; at or above it runs the existing pin
  (`owner.on_pin`, app) or follows the home link (public — on the public
  origin the logo is a link, so below the width a separate menu button
  `ui.button(icon="menu")` shown only under the media query toggles the
  drawer).
- Below the width, the overlay drawer shows the OPEN menu (labels visible,
  `NAV_WIDTH_OPEN` wide), as `.nav-pinned` does; the header hides the brand
  wordmark, the context crumbs (keeps the leaf) and the session clock, and
  keeps the market pill. All of it is one `@media (max-width: {FRAME_PHONE_PX - 1}px)`
  block appended to `_NAV_CSS`.
- Harness: `tools/ui_harness.py --frame /options/flow` wraps the page in
  `frame.build(route, owner=None if args.public else <stub OwnerHooks with zero badges and an empty foot>, site_links=site_nav.site_links() if args.public else ())`.

- [ ] **Step 1: Write the failing tests:**
  - `test_theme.py::test_frame_phone_width_defaults_and_refuses_junk` — 960
    when absent; `"wide"`, `0`, `100000` → 960; `720` → 720 (monkeypatch the
    loader and `importlib.reload(theme)`, per `CLAUDE.md`).
  - `test_frame.py::test_the_drawer_switches_to_an_overlay_below_the_phone_width`
    — the drawer's props carry `behavior=default`, `breakpoint=` the configured
    value and `show-if-above`.
  - `test_frame.py::test_the_frame_css_carries_the_phone_block` — the injected
    CSS contains `@media (max-width: 959px)` for the default.
  - `test_frame.py::test_the_logo_opens_the_drawer_on_a_phone` — owner mode, with
    `ui.run_javascript` monkeypatched to return 390, the logo handler calls the
    drawer's `toggle` and not `on_pin`; with 1600 it calls `on_pin(True)` and
    not `toggle`. (Review Focus 4)
  - `test_frame.py::test_the_public_frame_has_a_phone_menu_button` — public
    mode builds a menu button carrying the phone-only class.
- [ ] **Step 2:** run them; expect failure.
- [ ] **Step 3:** implement the config read, the drawer props, the handler, the
  media block and the harness flag.
- [ ] **Step 4:** run the webgui suite; failing set equals baseline.
- [ ] **Step 5: Verify in a browser.** Start
  `"$PY" tools/ui_harness.py desk --frame /desk --port 9591` and, separately,
  `... --public --port 9592`; in the in-app browser at 1600x1000 confirm the
  owner frame looks as the app does today and the public frame shows no
  ACCOUNT/System block and a site-links foot; at 390x844 confirm on both that
  the rail is gone, the logo (owner) or menu button (public) opens the full
  menu, and Settings/Sign out are reachable in the owner one. Screenshot both
  widths. Stop both harnesses.
- [ ] **Step 6:** commit `feat(frame): a phone layout for both origins`.

---

### Task 5: the website renders the frame

**Files:**
- Modify: `webgui/live_main.py` (`_render`, remove `_header`, `_HEADER`,
  `_SITE_BAR`, `_SCREEN_NAME`, `LIVE_HEADER_CSS` and the `site_nav` CSS/font
  injection; keep `site_nav` for `site_links`)
- Delete: `webgui/pages/options/strategy_strip.py`, `webgui/pages/news_strip.py`
- Modify: `webgui/pages/options/calc_live.py`, `sim_live.py`, `em_live.py`,
  `webgui/pages/news_live.py`, `webgui/pages/xfeed.py` (drop the strip calls),
  `webgui/pages/desk.py` (drop the `if _shell.is_public(): _clock.mount()` block),
  `webgui/live_screens.py` (comments that name the strips)
- Test: `webgui/tests/test_live_main.py`, `test_live_navigation.py`, and the
  strip tests (delete those that test only the deleted modules; keep or move
  any assertion about which tabs a visitor sees into `test_frame.py`)

**Decisions:**
- `_render(screen)` keeps its CSS/typography/colour injection, then calls
  `frame.build(screen.private_route, owner=None, site_links=site_nav.site_links())`,
  then the page inside the same content column `main._layout` uses
  (`ns-app w-full p-4 gap-3 pb-10`), then `ticker.render_ticker(screen.route)`.
- The browser tab title stays `f"{screen.title} · {theme.BRAND_NAME}"` and the
  one site favicon stays (the per-route favicons remain app-only).
- `/net-premium`'s `private_route` is `/options/gamma`, so its rail highlight
  and breadcrumb read Dealer Positioning — accepted until phase 2 makes Net
  Prem a Gamma subtab (design, "Calls made").

- [ ] **Step 1: Rewrite the header tests** in `test_live_main.py` (they are
  the safeguard; each keeps its intent):
  - `test_every_published_screen_carries_the_site_menu` →
    `test_every_published_screen_carries_the_frame` — each screen's render
    builds a `q-drawer` and a `q-header`.
  - `test_the_header_names_the_screen_it_is` → the breadcrumb leaf of each
    screen equals `frame.breadcrumb_trail(screen.private_route)[-1]`, and no
    other screen's leaf appears.
  - `test_the_public_header_links_only_to_the_public_site` →
    `test_the_public_frame_links_only_to_this_origin_or_the_site`: every
    href/`to` is in `PUBLIC_ROUTES.values()` or on the site host, for EVERY
    screen.
  - The two "new on Blog" tests and the two fallback tests are deleted (the
    tag and the fallback header no longer exist); `test_the_public_render_injects_the_menu_and_brand_css`
    → asserts the frame CSS is injected.
  - Keep untouched: `test_live_main_does_not_import_main`,
    `test_a_real_public_process_holds_no_route_of_the_apps`, the route-set,
    static-mount, ACL and read-only tests.
- [ ] **Step 2:** run `test_live_main.py`; expect the rewritten tests to fail.
- [ ] **Step 3:** change `_render`, delete the strips and their calls, drop the
  Desk's public clock.
- [ ] **Step 4:** run the webgui suite; failing set equals baseline (minus the
  deleted strip tests).
- [ ] **Step 5: Verify in a browser:** the harness with `--public --frame`
  over `desk`, `options.flow`, `options.calculator --kwargs '{"public": true}'`
  and `news --kwargs '{"public": true}'`; confirm one tab strip each (not two),
  one session clock on the Desk, and that clicking a rail row lands on the
  public address. Stop the harness.
- [ ] **Step 6:** commit `feat(live): the website wears the app's frame`.

---

### Task 6: Live Desk pictures without the frame

**Files:**
- Modify: `webgui/frame.py` (expose `HEADER_PX`), `tools/capture_live_shots.py`
- Test: `tests/test_capture_live_shots.py` (or the file that pins the tile ratio today — find it with `grep -rn TILE_WIDTH tests webgui/tests`)

**Decisions:**
- `frame.py` fixes the header's height in `_NAV_CSS` as `HEADER_PX = 56`
  (`.q-header{height:56px}`) — measure the current header in the browser
  first and use that value, so the app's look does not move.
- `capture_live_shots.py` reads `NAV_WIDTH_RAIL` and `HEADER_PX` from
  `frame.py` by file path with `importlib.util` (as it already loads
  `live_screens`), renders at `(VIEWPORT_WIDTH + NAV_WIDTH_RAIL) x
  (VIEWPORT_HEIGHT + HEADER_PX)`, and crops `(NAV_WIDTH_RAIL, HEADER_PX,
  NAV_WIDTH_RAIL + VIEWPORT_WIDTH, HEADER_PX + VIEWPORT_HEIGHT)` with Pillow
  before the WebP encode. Tile size and ratio unchanged.
- If loading `frame.py` by path drags in NiceGUI, move `NAV_WIDTH_RAIL`,
  `NAV_WIDTH_OPEN` and `HEADER_PX` to a dependency-free `webgui/frame_geometry.py`
  that `frame.py` imports (add it to frame's closed import list).

- [ ] **Step 1: Write the failing tests:** `test_the_capture_window_adds_the_frame`
  (the argv carries `--window-size=1668,1056` for a 68/56 frame) and
  `test_the_crop_removes_the_rail_and_header` (a synthetic PNG of that size
  with a red rail and header comes out 1600x1000 with no red pixel).
- [ ] **Step 2:** run; expect failure.
- [ ] **Step 3:** implement.
- [ ] **Step 4:** run the suite that holds the capture tests; failing set equals baseline.
- [ ] **Step 5:** commit `fix(live): Live Desk pictures crop the frame off`.

---

### Task 7: documentation

**Files:**
- Modify: `CLAUDE.md` — "The web tier → The public live screens": the seam is
  now `webgui/shell.py` AND `webgui/frame.py`; the public screens wear the
  app's frame filtered to published routes; remove the "site's menu" sentence
  this replaces. Keep under the size ceiling (`tests/test_claude_md_size.py`).
- Modify: `docs/reference/public-live-screens.md` — replace the header
  paragraph (site menu, fallback lockup) with the frame; note the ACCOUNT and
  System block is never built there.
- Modify: `docs/reference/website-vs-app-screens.md` — the "What differs on
  every screen" table: top of page, left menu, tab strips, hover help rows.
- Modify: `docs/manuals/` — the User Guide's and Reference Guide's
  description of the public screens' header, if any (`grep -rn "site's menu\|menu bar" docs/manuals`), and the phone layout in the User Guide's navigation section.
- Modify: `webgui/page_help.py` only where a guide describes the rail or header.
- Modify: `docs/CHANGELOG.md` — dated entry: what shipped, the pieces.
- Modify: `docs/plans/2026-12-04-one-site-design.md` — "Calls made": the
  pin state on the website is not persisted (the logo there is a home link;
  the drawer opens unpinned), replacing "per browser".

- [ ] **Step 1:** make the edits; run `(cd webgui && "$PY" -m pytest . -q)` and
  `"$PY" -m pytest tests/test_claude_md_size.py -q` from the root; failing
  set equals baseline.
- [ ] **Step 2:** rebuild the manuals (`"$PY" docs/manuals/build_docs.py`) if a manual changed.
- [ ] **Step 3:** commit `docs: the website wears the app's frame`.

---

## After the last task

Merge to `main`, push, and promote only at a quiet time (promote stops the
whole target; not during the session). Read-only verification on prod after
it lands: open `live.neuralstrike.co/flow` at desktop and phone width and the
app at both widths.
