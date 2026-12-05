# One site: the website and the app as one version — design

> 2026-12-04. Status: design, approved by the owner 2026-12-04. Builds on
> [website-vs-app-screens.md](../reference/website-vs-app-screens.md), the
> screen-by-screen comparison this was decided from, and
> [the public live screens](../reference/public-live-screens.md), the security
> model it must keep.

## Intent

The owner wants **one version of the code and one view** for the public
website (`live.neuralstrike.co`) and the private app (`app.neuralstrike.co`).
A change to a page is made once and looks the same to the owner and to a
visitor. Today it is not: five pages are written twice (a private page and a
`*_live.py` public copy, about 3,000 lines of copies), and the two origins wear
different frames (the app's left rail and header against the public site's
menu bar).

What the owner decided, in their words and choices:

- **The same.** A visitor sees the app's own menu, frame and pages.
- **Hidden, not locked.** The menu's Account block (Portfolio, More), the
  data-feed status card, System Status, Settings, Stop All Services and Sign
  out are not shown to a visitor at all.
- **The control stays mine.** The public version is read-only: every control
  that acts on the owner's book or spends the owner's money (Run scan,
  Refresh, Analyze, Paper, Send Live Order, Apply) is the owner's alone.
- **Keep the visitor tools** (their choice A). What a visitor can do today —
  scan a symbol in the Finder, price a trade in the Calculator, Simulator and
  Expected Move, ask Rescue for repair ideas, pick a symbol on Gamma — stays,
  each on its own capped public path, but folded into the ONE page rather
  than a public copy.
- **Two programs, one code** (their choice of approach 1, below).
- **Visitors keep a way back to neuralstrike.co** in the menu (choice 1A),
  and **the frame works on a phone** for both origins (choice 2A); see the
  frame section.

## Goals

1. One frame: the website renders the app's left rail, header, breadcrumb and
   group tab strips, from the same code the app uses.
2. One menu: one table says what the menu holds; the website shows the entries
   it publishes and hides the rest.
3. One page per screen: the seven public copies (`finder_live`, `rescue_live`,
   `calc_live`, `sim_live`, `em_live`, `news_live`, `xfeed_live`) and the two
   public-only tab strips (`strategy_strip`, `news_strip`) are folded back
   into their pages.
4. In time, every menu entry above the hidden block has a visitor version:
   the ones not published today (Symbol, Opening Scalp, Trade Analyzer, the
   Options group's Income) get read-only or capped versions of their own.

## Non-goals

- Signing in on the website. The owner signs in at `app.` as today. The
  website has no Sign in link (the block that would hold it is hidden).
- Merging the two programs or the two hostnames.
- Changing what a visitor may see inside a page: the quotes switch
  (`public_scan.show_leg_quotes`), the never-public Greeks, the `public`
  flags on flow alerts, news feeds and X accounts all keep their meaning.
- New visitor abilities beyond the tools that exist today (phase 3 adds
  read-only views; any new capped lookup is its own design).

## Anti-goals (a failure even if it works)

- **The owner's book, settings or controls reachable by a stranger.** A
  private page or control existing in the public program at all counts as
  this failure, even if a check hides it.
- **A visitor spending the owner's Claude credits or the shared Schwab
  allowance** outside the capped public paths that exist today.
- **One visitor's click showing in another visitor's tab** (shared state:
  badges, the "new" set, saved settings, hand-offs).
- **The owner's app getting worse**: slower pages, lost badges or toasts, a
  changed menu on the desktop (the phone layout is the one deliberate
  change, and it applies only below the phone width).
- Two copies again by another name: a `public=True` branch that duplicates a
  whole page body.

## Constraints (from the code and `CLAUDE.md`)

- **The four read-only layers stay** (see the public live screens reference):
  the Redis ACL user, `bus_client.set_read_only(True)`, `app_settings.freeze`,
  and no private route existing in the public process.
- **No page may `import main`, and neither may `live_main`.** Importing it
  registers every private route. Everything both programs need moves to a
  seam module; `main` keeps only what is the owner's.
- A published page gates on the PROCESS (`shell.is_public()`), never on an
  argument it could be published without.
- Per-visitor state never lives in a module-level store (`scanner._SEEN`,
  `shared_position`, `app_settings` are each ONE store per process).
- A visitor's addresses stay public-site addresses; no link on the website
  may point at `app.` (the reference explains why: it advertises the private
  host). The menu therefore links only to routes `shell.route_for` resolves.
- Tier-1 import allow-list and the page kit rules (Tailwind-first, `kit.*`)
  apply to everything moved.
- `tests/test_live_main.py`, `test_shell_seam.py`, `test_live_screens.py`,
  `test_live_navigation.py`, `test_live_commands.py`,
  `test_auth_covers_every_route.py` and every `test_*_live.py` encode the
  current safeguards. They are re-pointed at the folded code, never weakened.

## Approaches

1. **Two programs, one set of code — CHOSEN.** The website and the app stay
   separate processes on separate hosts, but both render the same frame and
   the same pages. The frame moves out of `main.py` into a seam module; one
   menu table marks each entry, and the public process leaves out the private
   ones. Each page has one body that asks "visitor or owner?". Keeps all four
   security layers, above all that the owner's pages and controls do not
   exist in the public process. Cost: two processes to run, as today.
2. **One program, one site, the login decides.** Rejected: security would rest
   on one layer (a login check on every route and button) in a process that
   holds full Redis write credentials and every private route; visitor load
   would share the owner's process; the single-user settings store would have
   to become per-person. A much larger rewrite for a weaker result.
3. **Copy the app's menu onto the website.** Rejected: it does not give one
   version of the code.

## The design

### 1. The frame (one module both processes build with)

Move from `main.py` into a new seam module, `webgui/frame.py` (name is the
builder's), everything that draws the frame and is safe for a stranger:

- the menu tables (`NAV_SECTIONS`, `_NAV_GROUPS`, the `*_CHILDREN` lists,
  `OPTIONS_RAIL`, `FLAT_NAV`, `SYSTEM_RAIL`) and their builders
  (`_sec_group`, `_sec_page`, `_group_children`, `breadcrumb_trail`);
- the rail (`_nav_link`, `_nav_group_link`, `_nav_section_header`,
  `_nav_icon`, the pin toggle, `drawer_width`, `_NAV_CSS`), the header (logo,
  brand lockup, breadcrumb, `session_clock.mount`, `mount_market_pill`) and
  the group tab strip with its subtab slot;
- `_help_tooltip` and `page_help`.

`main.py` keeps, and passes into the frame as owner-only extras: the alert
watcher (badges, dots, toasts, chimes, desktop notices), the status card, the
`_nav_danger_link` Stop All Services row, the proxy-down banner and the
new-idea banner. The frame draws a slot for them; the public process passes
nothing, so they are not built there, not merely hidden.

`main._layout` becomes a thin wrapper over the frame. `live_main._render`
replaces its site menu bar (`site_nav`) with the frame. The market-summary
ticker is already shared.

**The way back to neuralstrike.co (the owner's choice 1A).** On the website
the frame draws a site-links section where the owner's hidden block sits in
the app: Home, Market report, Trade ideas, Blog, Glossary, Community and Live
Desk, read from `shared/site_nav.py` (the same list the site's own pages use,
so it cannot drift, and `site_nav` keeps refusing anything but plain site
pages). On the website the logo links to the site's Home page; in the app it
stays the menu's pin button. The frame therefore has TWO slots: an owner-only
one (filled by `main`) and a public-only one (filled by `live_main`). The
app's frame is unchanged.

**Phones (the owner's choice 2A).** The frame gets a phone layout used by
BOTH origins. Below a width set in `config/theme.toml` (the site's own menu
collapses at 960px; start there), the icon rail becomes a slide-out menu
opened from the logo, and the header keeps the breadcrumb's last crumb and
the market pill, dropping the rest. Above that width the owner's desktop app
is exactly as it is today. Verified at phone width in the page harness on
both origins before phase 1 lands.

`frame.py` joins `shell.py` under the "closed import list" rule:
`test_shell_seam.py` pins that it imports no page module, `bus_client`,
`app_settings`, `auth*` or `main`.

### 2. One menu, filtered

The menu stays ONE table. An entry is shown:

- in the app: always (as today);
- on the website: only if its route is published
  (`shell.route_for(route)` resolves, i.e. it is in
  `live_screens.PUBLIC_ROUTES`), and never if it is in the hidden block.

Derived, so there is no second list to keep in step. A group shows on the
website if any child is published, and its tab strip shows only the
published children (Options shows Market Scanner and Rescue until phase 3).
The ACCOUNT section and the whole `SYSTEM_RAIL` foot are hidden by rule, not
by route, so a future public page there cannot appear by accident.

Menu links resolve through `shell.route_for`, so a visitor's click on Flow
Alerts lands on `/flow`, the website's own address. The website keeps its
current addresses (`/opportunity`, `/macro`, …): shared links and the Live
Desk tiles depend on them, and `test_auth_covers_every_route.py` relies on
public routes not equalling private ones.

The breadcrumb, the active highlight and the page title follow the PRIVATE
route the page renders, so both origins label a page the same way.

### 3. One page per screen

Each of the seven public copies is folded back into its page. The shape the
folded page takes: the decision is made ONCE, at the top of `render()`, from
`shell.is_public()`, and selects a **source** — the object the page asks for
data and sends requests through:

- the owner source: today's `cmd:options` commands, `shared_position`,
  `page_state`, `app_settings`;
- the visitor source: today's public streams and limits
  (`request_public_scan`, `request_public_ladder` / `request_public_rescue`,
  `request_public_tool` / `request_public_math`), `public_handoff` tab storage,
  `visitor_limit`, the after-hours notice.

The page body (layout, tables, cards, charts) is written once and draws what
the source offers. Owner-only controls are built only when the source says so
(Paper, Apply, Send Live Order, the At-Risk Board, the priced chain grid while
quotes are withheld, the Simulator's Volatility and History tabs). Everything
the public copies withhold today stays withheld: quotes, Greeks, single-option
prices, the owner's caps.

`strategy_strip.py` and `news_strip.py` are deleted: the frame's group tab
strip (filtered) draws Calculator | Simulator | Expected Move and
Headlines | X Feed on both origins.

Order: News and X Feed first (smallest; `xfeed` already hands off inside its
own module), then Expected Move, Simulator, Calculator (they share the
hand-off), then Rescue, then the Finder.

### 4. Visitor versions of the rest of the menu (phase 3)

Not public today, so hidden from the website's menu until each has a visitor
version:

| Entry | Likely visitor version |
|---|---|
| Opening Scalp | Read-only: the published calls and their record. Reader only. **Published 2026-12-04** at `/opening-scalp`. |
| Income (Options group) | **Published read-only 2026-12-04** at `/income`: no open-in-account button. |
| Symbol | **Published read-only 2026-12-04** at `/ticker`: covered tickers only, no lookup. A capped lookup path is still open. |
| Trade Analyzer | **Rank Board published read-only 2026-12-04** at `/rank-board`; Overview, Evidence and Trade Plan stay hidden (the owner's last analysis). |
| Captured Signals, Paper Ledger, Shares | **Published read-only 2026-12-04** at `/captured-signals`, `/paper-ledger`, `/shares`, at the owner's request (this row had said "never"): every Refresh, Close, Delete, Analyze and Expected Move left out. |
| Paper Account | Stays private. |

Each is published by adding a `Screen` to `live_screens.py`, which is what
makes its menu entry appear.
The three published on 2026-12-04: [their design](2026-12-04-publish-symbol-scalp-rank-board-design.md).

### Phasing (smallest usable slice first)

- **Phase 1 — one frame.** Sections 1 and 2. The visible result: the website
  looks like the app, with the hidden block absent. The only page changes are
  the ones the frame makes redundant, so nothing is drawn twice: delete
  `strategy_strip.py` and `news_strip.py` (the frame's tab strip replaces
  them) and the Desk's own public session countdown (the header has one).
- **Phase 2 — one page each.** Section 3, one page per commit.
- **Phase 3 — the rest of the menu.** Section 4, one entry at a time; Symbol
  and Trade Analyzer each get a design of their own first.

Each phase lands and is promoted on its own.

## What the visitor sees after phase 1 (sketch)

```
┌────┬──────────────────────────────────────────────────────────────┐
│ ▦  │ NeuralStrike ▸ Markets ▸ Flow Alerts      ⏱ 2:41 left  ● Open│
│ ⌕  ├──────────────────────────────────────────────────────────────┤
│────│  (the Flow Alerts page, as today)                            │
│ ≈  │                                                              │
│ ▦  │                                                              │
│ ϟ  │                                                              │
│ ▤  │                                                              │
│ ◔  │                                                              │
│────│                                                              │
│ 🔧 │                                                              │
│ ▮▮ │   (no Account block, no status card, no System Status,       │
│ ⇅  │    Settings, Stop All Services or Sign out)                  │
└────┴──────────────────────────────────────────────────────────────┘
```

Symbol, Opening Scalp and Trade Analyzer are absent from the visitor's rail
until phase 3.

## Calls made in writing this up (the owner may overrule any)

- **Owner-only code is not even loaded on the website.** A folded page imports
  its owner source (`shared_position`, `page_state`, the `cmd:options`
  request code) only inside the owner branch, and a test runs the public
  process alone and asserts those modules never enter `sys.modules`, as
  `test_live_main.py` already does for `main`. Reason: it keeps today's
  guarantee exactly, and the owner prefers the tighter control.
- **Where a public copy and the private page differ only in layout or wording,
  one version wins for both**, chosen per page and named in that page's
  commit; the default is the private page's layout, and a visitor layout wins
  where it is plainly better (the Finder's stacking cards, Rescue's phone
  layout). Notices that describe the visitor's own path (hourly limits,
  waiting and timeout messages, the after-hours warning, "price not shown")
  are drawn only for visitors, because they describe nothing the owner
  meets. Reason: one view is the goal, and keeping both layouts behind a
  flag is the duplicated body the anti-goals forbid.
- **Net Prem becomes the public Gamma page's sixth subtab**, as it is in the
  app, and Gamma moves from its `public=True` argument to `shell.is_public()`
  (phase 2). `/net-premium` keeps serving for shared links and its tile, with
  no menu entry of its own. Reason: one view; the original reason for a
  separate screen (Net Prem has no symbol) is handled in the app by hiding
  the symbol controls on that subtab, and the public page can do the same.
- **The Live Desk pictures are taken of the page area only**:
  `tools/capture_live_shots.py` opens the browser the frame's size larger than
  the page and crops the rail and header off before the encode
  (`webgui/frame_geometry.py`, the header fixed at 60px), so tiles keep showing
  the data rather than the menu. Reason: no capture-only mode a stranger could
  switch on is needed.
- **The rail's pinned state is not kept on the website.** There the logo is a
  link to the site's Home, so there is no pin control, and the rail always
  opens unpinned (hover widens it, as in the app). Nothing is stored, in the
  browser or in `app_settings`, which is frozen there.

## Left to the builder

- The seam module's name and exact split; whether `main` re-exports for
  compatibility (it already does for `shell`).
- How the frame's owner-only slot is shaped (a callback, a flag, a small
  object).
- The source objects' interface per page.
- Test re-pointing: each `test_*_live.py` follows its code into the folded
  page; no safeguard test is deleted without a replacement that asserts the
  same thing.
