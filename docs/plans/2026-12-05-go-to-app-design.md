# Go to App, rail-foot icons, a Trade Idea button, the ticker off (design)

Date: 2026-12-05. Follows [one site](2026-12-04-one-site-design.md): the website
(`live.neuralstrike.co`) now wears the app's own menu, so the Live Desk grid on
`neuralstrike.co/live.html` no longer adds a way in.

## What the owner asked for

1. On `neuralstrike.co`, the menu's **Live Desk** button becomes **Go to App**,
   pointing at `live.neuralstrike.co/desk`.
2. On `live.neuralstrike.co`, the rail foot's site rows (Home, Market report,
   Trade ideas, Blog, Glossary, Community) get icons that say what each is,
   instead of one generic "open in new" icon on every row.
3. The Live Desk menu item and page go, since every screen it reached is in
   the website's menu (checked: all twenty-seven `live_screens.SCREENS`
   routes are reachable from `frame.NAV_SECTIONS`, `/net-premium` through
   Dealer Positioning's Net Prem tab).
4. The Desk gets a **Trade idea** button to the right of **Market report**. It
   glows for 10 minutes after a new idea and opens the site's Trade ideas page.
5. The market-summary ticker along the bottom of the website is off by default.

## Decisions

- **Trade idea opens `neuralstrike.co/ideas.html`** (the owner's choice over
  the newest idea's own page), from the Desk on both origins: one page, one
  view.
- **The Live Desk is retired fully** (the owner's choice): `live.html`'s grid
  and its wall script go, the home page's buttons point at the desk, and the
  live-capture timer and `tools/capture_live_shots.py` go with the tiles they
  existed to photograph. That timer has slowed the proxy before.
- **`live.html` stays as a forwarding page** to `live.neuralstrike.co/desk`
  (my call): posts, bookmarks and search results link it, and a forwarding
  page needs no Caddy change on the box.
- **The glow reads the site's own `ideas.json`** (my call), the manifest the
  Trade ideas page draws, so the button never glows for an idea the page it
  opens does not show. The website reads no private view for it. The window
  is a config value (10 minutes as shipped).
- **The ticker's website default is a config switch** (my call, under the
  configurable-by-default rule), shipped off. The app's own ticker is
  unchanged.
- **The rail foot keeps no Go to App row**: a visitor reading it is already
  in the app.

## Not changed

The app's private Desk keeps its Market report button and glow as they are;
the Trade idea button sits beside it there too.
