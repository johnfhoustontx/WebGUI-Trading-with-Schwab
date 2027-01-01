# CLAUDE.md — WebGUI Trading with Schwab

Guidance for Claude Code sessions working in this repository. Read this first,
then the per-app `CLAUDE.md` for the folder you are editing.

> **Maintenance:** This document is the living architecture/tech record for the
> project and is **updated regularly** as the build progresses (an explicit
> standing requirement). After any structural change — new page, new dependency,
> port change, copied/removed module — update the relevant section here.

### Where a fact belongs (read before adding anything to this file)

This file is loaded **in full at the start of every session**, so its length is a
per-session cost paid by every future conversation. It holds the **durable** record only.
Six homes, and the test for each is what a future session needs to *act*:

| Write it in | When |
|---|---|
| **CLAUDE.md** (here) | A durable invariant, convention, standard, or gotcha — something still true next month that changes how you write code |
| **[docs/CHANGELOG.md](docs/CHANGELOG.md)** | Dated shipping narrative: what shipped, the pieces, commit SHAs, test counts at the time, live-verification logs |
| **[docs/webgui-routes.md](docs/webgui-routes.md)** | Per-page behaviour detail — what a specific route renders, its cache keys, its own quirks |
| **`docs/plans/<date>-<feature>-{design,plan}.md`** | The reasoning and step plan for a feature, written as you build it |
| **`docs/reference/<topic>.md`** | The DETAIL behind an invariant: the incident, the measurement, the worked numbers, the reasoning. This file keeps the rule in a line or two and links there |
| **[docs/manuals/](docs/manuals/README.md)** | Anything a **user** reads: the five built manuals. A user-visible behaviour change lands here too, not only in the CHANGELOG |

⚠ **The manuals rot silently, because nothing fails when they go stale.** A
2026-08-16 audit against the running stack found the User Guide still documenting
the order-approval queue removed in July, three of four cadences wrong in the
Technical Reference, and `driver_svc` commands in the API Reference that no longer
exist. If a change moves a cadence, renames a page, or removes a control, fix the
manual in the same commit — and remember `webgui/page_help.py` is a manual too.

**Three rules that keep it that way:**

1. **A shipped feature is not an entry here.** Add a design/plan pair and a CHANGELOG
   entry. Touch this file only if the feature changed an invariant — a new port, a new
   convention, a new trap. Prose beginning "**Feature X — DONE (date)**" belongs in the
   CHANGELOG, always.
2. **Correct in place; never append a correction.** When something is superseded, **edit
   the sentence**. Do not add "⚠ SUPERSEDED — the text below is wrong" and leave the wrong
   text underneath; that is how this file reached 285 KB, and it makes the file actively
   misleading rather than merely long.
3. **No test counts, no "verified live", no commit SHAs.** They are stale within a week.
   The one exception is the dated baselines in `docs/reference/testing.md`, which exist
   precisely to be compared against — and even there, compare the failing *set*, never
   the count.

**History:** the *Last updated / Prior —* chain moved to the CHANGELOG on 2026-08-07. On
**2026-08-16** the file was audited again and cut **285 KB → ~100 KB**: per-route detail to
`docs/webgui-routes.md`, and ~60 accumulated feature narratives to the CHANGELOG. Nothing
was deleted — it was relocated. The rules above exist because the 2026-08-07 split fixed the
symptom and the file refilled in nine days.

On **2026-10-04** it was cut a third time, **327 KB → under 100 KB** (audit CQ-09):
eight blocks of detail moved, verbatim, to `docs/reference/`, and each left its
rules behind here. `tests/test_claude_md_size.py` now fails when this file passes
its ceiling, so the next refill is caught by a test rather than by an audit.
**Before changing code in an area, open that area's reference file** — the rules
below say what not to break; the reference says why and how it was found.

## What this project is

A **self-contained NiceGUI web GUI** for the Schwab trading stack. It is a fork
of the active backend of the original `D:\Trading With Schwab` monorepo, with the
old per-app UIs (Dash, built React, Tk desktop) **replaced by a single NiceGUI
multi-page web app** (`webgui/`).

The original repo (`D:\Trading With Schwab`) is **reference only** — this project
does not import from it or depend on it at runtime.

## Tech stack

| Layer            | Technology                                                        |
|------------------|-------------------------------------------------------------------|
| Web GUI          | **NiceGUI** (`>=2.0`) — single multi-page app, Python-only        |
| Charts / gauges  | **Highcharts** (`ui.highchart`) and **Plotly** (`pages/plot_kit.py`), migrating page by page: Dealer Positioning is on Plotly ([design](docs/plans/2026-12-24-plotly-charts-design.md)) |
| API gateway      | FastAPI + uvicorn (`schwab-proxy`)                                |
| Brokerage SDK    | `schwab-py` (`schwab` package) — auth, market data, streaming     |
| Data / numerics  | pandas, numpy, scipy                                              |
| Scheduling       | per-service asyncio loops (`services/*/scheduler.py`)            |
| Notifications    | Telegram · Discord · SMS-over-SMTP · X — all HTTP/SMTP, no OS hooks |
| Spreadsheet I/O  | openpyxl                                                          |
| Testing          | pytest                                                            |
| Runtime          | Python 3.11+, **Linux** (Ubuntu 24.04 LTS), systemd user units, single-user |

## Architecture

```
schwab-proxy (:8100)  ──HTTP──>  webgui NiceGUI app (:8500)
        │                              │
   owns Schwab auth/                   ├─ Options  page  → options-scanner engines
   tokens + market data               ├─ Sentiment page → sentiment-dashboard scoring
                                       ├─ Symbol   page  → trade_svc (figures, Deep Dive)
                                       └─ Portfolio page → portfolio-analyzer src (live)
        │
   shared/analysis_lib  ← shared library (technical, sector_analysis, config)
```

**The proxy must be running first.** All feature backends resolve their Schwab
client and market data through `http://127.0.0.1:8100`.

## 3-tier architecture (approved 2026-06-15 — migration COMPLETE)

The monorepo was re-tiered (strangler-fig) into three **physically separate** tiers over a
**Redis backbone**. **All five domains are migrated** — sentiment, options,
portfolio, trade, market — and every page reads Redis (the autonomous driver,
once a sixth, was removed 2026-09-22). The sixth, seventh and eighth services were born
in the tiers rather than migrated. **`news_svc`** (2026-09-26) polls free public
feeds and calls neither the proxy nor Claude, and reads one optional credential,
`FRED_API_KEY` (from the stack `.env`, never `.env.live` or config; without it the
calendar's values come from FRED's key-free CSV). **`blog_svc`** (2026-10-06)
keeps the public site's Blog; it never calls Schwab, copies typefaces from Google
Fonts, and asks Claude and the proxy only for an entry's picture (`services/pictures/`). **`xfeed_svc`**
(2026-11-13, :8219) polls the FxEmbed API for the X accounts the operator watches
(Market News → X Feed, `/news/x`); no Schwab, proxy or Claude call, no key. The shape:

**The Tier-1 import allow-list, stated exactly** (audited 2026-08-21 across all
153 non-test `webgui/**/*.py`, extended 2026-08-21, and again 2026-08-25, and 2026-09-15):
`nicegui` · `shared.bus`
(never `redis` directly) · `shared.market_calendar` · `shared.symbols` (which
also holds the ONE ticker allow-list, `SYMBOL_RE` / `clean_symbol`: a
user-typed ticker becomes part of a Redis KEY NAME — `cache:trade:symbol_profile:<SYMBOL>`
— so the `/symbol` page and the services must refuse exactly the same strings,
and neither may grow a regex of its own) ·
`shared.calibration` (pure arithmetic — `import math` and nothing else; Tier 1
takes only `bucket_key` from it, so the DB's `scanner_type` '0DTE' and the
page's `trade_type` '0-DTE' cannot key differently — exactly the cross-tier
mirror `test_cross_tier_mirrors.py` exists to prevent) ·
`shared.book_caps` (since 2026-09-15; pure — `math` only; the Paper
dialog's preview (`pages/options/book_fit.py`) — and, through it, the
checklist's Paper book line (`pages/options/checks.py`, which also takes
`book_caps.describe` for the blocked wording) — evaluates the SAME rungs the
service enforces, so it imports the one cap module rather than a Tier-1 copy, and
`webgui/tests/test_book_caps_tier1.py` pins its exact import set) ·
`shared.numeric` (since 2026-11-28; `math` only, pinned by
`webgui/tests/test_numeric_tier1.py`: the named numeric guards `finite`,
`parsed_finite` and `positive_finite`, so a page and a service read "is this a
usable number" the same way) ·
`shared.quotes` (since 2026-11-28; `shared.numeric` only, pinned by
`webgui/tests/test_quotes_tier1.py`: the ONE mid price, `mid` / `contract_mid`
/ `mark_or_mid`; a crossed, non-finite or bool quote is never a market, and
whether a zero bid is one is the caller's `zero_bid_max_ask`) ·
`shared.expected_move` (since 2026-11-28; `math` + `shared.numeric` only, pinned
by `webgui/tests/test_expected_move_tier1.py`: the ONE `spot * iv * sqrt(days/365)`,
`one_sigma`, its inversion and the percent/decimal IV idiom; the day-count floor
stays the caller's) ·
`shared.console_read` (since 2026-11-28; `shared.numeric` only, pinned by
`webgui/tests/test_console_read_tier1.py`: the market console's decisions -
bands, tones, the regime ranking and its words - held once for the phone image
and the console pages; each tier keeps its own palette; and `desk_strip`, the
Desk strip's readings as words, which the market reports' collector on the box
quotes, so a report never names a reading of its own:
`test_desk_strip_parity.py`) ·
`shared.gauge3d` + `shared.desk_gauges` + `shared.regime_slabs` (since
2026-12-10; `math` / `colorsys` + `shared.console_read` / `shared.numeric`,
pinned by `webgui/tests/test_gauges_tier1.py`: the Desk's dials and the
regime slabs' colours, icons and shapes, which `/sentiment`, the Desk and the
pushed Market Snapshot image all draw from) ·
`shared.news_format` (since 2026-11-28; no imports, pinned by
`webgui/tests/test_news_format_tier1.py`: the news feed's `$136.4M` money
figure, one formatter for a Form 4 reason and the page's detail line) ·
`shared.config_toml` (since 2026-09-19; stdlib-only — `tomllib`/`os`/`json`/`re`
— used by `config_store.py` behind Settings → Configuration to read the shipped
files and write the operator's `config/local/` overrides) ·
`shared.public_scan` (since 2026-09-21; the public Strategy Finder's stream
name, request builder, result keys and config - `shared.symbols` +
`shared.config_toml` and nothing else, pinned by
`shared/tests/test_public_scan.py`) ·
`shared.public_rescue` (since 2026-09-21; the public Rescue form's stream,
request builders, field validators, result keys and config - the same import
set, pinned by `shared/tests/test_public_rescue.py`) ·
`shared.public_tools` (since 2026-09-21; the public Calculator and Simulator's
two streams, request builders, validators, result keys and config - pinned by
`shared/tests/test_public_tools.py`, and imported by `bus_client`, `live_main`
(the tab-storage age) and the pages `public_handoff`, `calc_live` and
`sim_live`) ·
`shared.public_gamma` (since 2026-09-22; the public Gamma page's
stream, request builder, status and dropdown-list keys and hot-set config -
`shared.symbols` + `shared.config_toml` only, pinned by
`shared/tests/test_public_gamma.py`) ·
`shared.public_reports` (since 2026-12-29; the public Symbol page's report
stream, request builder, result keys and config - the same import set, pinned by
`shared/tests/test_public_reports.py`) ·
`shared.x_text` (since 2026-09-22; X's weighted length, hashtags and
fitting a post into 280 - stdlib only, pinned by `shared/tests/test_x_text.py`,
so the Social Cards (`/social`) live count is the service's own computation) ·
`shared.news_config` (since 2026-09-26; `config/news.toml`'s loader - stdlib +
`shared.config_toml` + `shared.symbols` + `repo_paths` only; Tier 1 reads just
the ticker set, `[trending] window_h` and `[desk] headlines` from it) ·
`shared.gamma_heat_config` (since 2026-10-09; `config/gamma_heat.toml`'s loader -
stdlib + `shared.config_toml` + `repo_paths` only, pinned by
`shared/tests/test_gamma_heat_config.py`) ·
`shared.symbol_snapshot_config` (since 2026-12-27; `config/symbol_snapshot.toml`'s
loader - the same import set, pinned by
`shared/tests/test_symbol_snapshot_config.py`) ·
`shared.social_cards` (since 2026-11-08; the card lists' view names, keys, caption
and `listed` rule - stdlib + `shared.config_toml` + `repo_paths` only) ·
`shared.blog_inbox` (since 2026-10-06; the Blog's command builders, validators,
view names, the frame's `sandbox` and policy strings, and the two file readers
behind the preview routes - stdlib + `repo_paths` + `shared.config_toml` only,
pinned by `shared/tests/test_blog_inbox.py`) ·
`shared.site_nav` (since 2026-10-29; the public site's menu for the live
screens' rail foot and the framed documents - stdlib + `repo_paths` only, pinned by
`shared/tests/test_site_nav.py`) ·
`shared.live_unlock_proof` (since 2026-12-06; `hashlib`/`hmac`/`os`/`pathlib`/`time`
+ `repo_paths`, pinned by `shared/tests/test_live_unlock_proof.py`: the Send's
signed proof that the authenticator code was passed, which `options_svc` checks
before it places) ·
`shared.live_order` + `shared.live_orders_config` + `shared.tos_order_config`
(since 2026-11-05; the live-order ticket's stream, view keys, sizing and exit
arithmetic, the switch and the ThinkorSwim percentages - `math` / `re` /
`datetime` + `shared.symbols` + `shared.quotes` + `repo_paths` + `shared.config_toml` only, so the
ticket page prices exactly what the service will send, and a detail panel's
trade is checked by the same `read_spec` in both tiers; `pages/options/detail.py`,
which the public Calculator draws too, reaches it only through a LAZY import of
`live_order_link` that runs off the public origin) ·
`repo_paths` · `requests` — **only** for the
`/health` fan-out the shell and Status page run, the proxy helper's calls
(`webgui/proxy.py`: API-usage counts, and the Schwab sign-in's link and
exchange, all to the proxy on loopback), and `login_push.publish` (the
sign-in approval push to ntfy; a lazy import) · `fastapi.responses` for the
report routes · the lazy `edge_tts` in `voice.py` · and, since 2026-09-06, the
three **credential primitives** the login uses — `argon2` (password hashing),
`pyotp` (the TOTP second factor) and `itsdangerous` (the signed session and
remember-device cookies). They join the list on the same footing `edge_tts` did:
none is an engine, none touches a DB or Schwab, and each is a leaf library over
bytes. They live in `auth.py`, `auth_store.py`, `auth_middleware.py`,
`login_page.py` and `live_unlock.py` (the live-order code, once a day) and
nowhere else. **Zero** engine imports, zero
`sqlite3`, zero Schwab calls, and — since 2026-08-21 — zero `sys.path` glue into
a hyphenated app folder (`webgui/proxy.py` held the last of it for two dead
client singletons; `test_proxy.py` now guards it at source level). ⚠ The
shorthand "only nicegui + shared.bus + shared.contracts" was repeated in several
places and was wrong on the last term: **the webgui imports `shared.contracts`
nowhere at all** — see the contracts note below.

⚠ **Tier 1 has TWO entrypoints since 2026-09-07** — `webgui/main.py` (the app,
behind the login) and `webgui/live_main.py` (the public read-only screens). The
allow-list binds both; the public one adds a stricter rule of its own — **no page
may `import main`** — for the reason in “The public live screens” below.

**Contracts are a WRITE-side gate on SOME views, not the typed API both tiers
share.** The design says "both tiers import them; validated on write and read".
Measured 2026-08-21: the webgui reads ~50 distinct cache views, `shared/contracts/`
defines 18 models, and services validate at ~15 of 74 `cache_set` sites. Read-side
validation does not exist. Treat a contract as a guarantee only for the views that
actually construct one (`ScanResult`, `NetPremiumSnapshot`, `MatrixSnapshot`, …);
for the rest the payload shape is whatever the builder last emitted. ⚠ Documenting
a view as "validated by X" does not make it so — `cache:options:matrix` carried
that claim in this file and its design doc while `MatrixSnapshot` was used only in
its own unit test, from 2026-07-20 until it was actually wired on 2026-08-21.
Since 2026-10-04 the five money-path views (paper account, rescue summary, Paper
Ledger, the Ledger's caps book, the Paper button's answer) are gated on write by
small models; a payload that fails is not published and is counted as a degrade.

The shape:

```
TIER 1 GUI         webgui/ NiceGUI (:8500) — render() only; reads Redis cache on
                   page build, probes :ver counters for repaints, enqueues commands.
                   No engine imports, no Schwab calls, no sys.path glue.
        ▲ cache read / :ver probe         │ commands
TIER 3 STORE+COMM  Redis (:6379): cache:{domain}:{view} (replaces _CACHE/_LAST_RESULTS),
                   cmd:{domain} Redis Streams (GUI→service RPC). shared/contracts/ (typed
                   payloads = the API) + shared/bus/ (redis-py wrapper, fakeredis under pytest).
                   On-disk DBs unchanged. sentiment_bridge.json kept as dual-write shim.
        ▲ publish                          │ consume
TIER 2 PROCESSING  services/{domain}_svc FastAPI (options/sentiment/trade/portfolio/market/news/blog):
                   each imports ONLY its engines, owns its scheduler/auto-scan + command
                   consumer, validates+caches. Separate processes ⇒ the scoring/
                   notifier sys.path collision class CANNOT occur (options_scoring() guard is
                   DELETED, not ported). Calls schwab-proxy (:8100) for data.
```

**Unit order: Redis → proxy → services → webgui**, expressed as `Requires=`/`After=`.** Ports: `memurai=6379` plus one
per service (8210–8213, 8215–8217, 8219; 8214 was the removed driver's). One shim survives by decision — `sentiment_bridge.json` is still
dual-written for `regime_filter`; retiring it (making `regime_filter` read Redis) is the last
open migration item. Full design:
[3-tier design doc](docs/plans/2026-06-15-three-tier-architecture-design.md).

## Folder map (what was copied in)

| Folder                 | Role                                                        | UI status        |
|------------------------|------------------------------------------------------------|------------------|
| `schwab-proxy/`        | Central Schwab API gateway / token manager, plus an in-memory store of what it has fetched (`market_store.py`; it answers from that store only when `config/marketdata.toml` `mode = "on"`). A second feed, tastytrade's DXLink stream, can serve chosen symbols' chains behind `config/feeds.toml` (ships `mode = "off"`; its three `TASTY_*` keys are in vps2's `.env` only; **`read` scope: orders stay on Schwab**). **Start FIRST.**| backend, :8100   |
| `options-scanner/`     | GEX/options scanner engines, scoring, paper engine, simulator. **`gex_history.db` stores FIVE view strings per symbol per minute** — `gex`/`charm`/`dex`/`vanna` plus **`prem`** (2026-08-15, per-strike traded premium from `flow_skew.premium_by_strike`, feeding the Premium Divergence strike ladder). `view` is free-form and a premium cell is `{call, put, net}` floats — exactly what the columnar float32 packer gates on — so the fifth view needed **no schema change**, and costs ~**+25%** on that DB. A SIXTH, **`tprem`**, is written by `options_svc/traded_premium.py` (not by the collector) only while `config/marketdata.toml` `[collection] traded_premium` is on. | engines only (Dash UI dropped) |
| `sentiment-dashboard/` | Market sentiment `scoring/` + `history_backfill` + `live_composite.py` (live intraday composite + bridge payload) + `publish_bridge.py` (headless bridge writer) + bridge + `sectors_ref.py`. **Its `market_calendar.py` was absorbed into `shared/market_calendar.py` and DELETED (2026-08-02)** — same module name and same three function names, but *inclusive* `prev/next_trading_day` vs the shared module's *exclusive*, an invisible one-day trap. | ported to NiceGUI `/sentiment` |
| `trade-analyzer/`      | `src/analysis` and `research/`: the factor library, the pattern research and the swing model's fit, run by hand. `trade_svc` imports only `src.analysis.fundamentals`; the Trade Analyzer pages and the live model were removed 2026-12-28. | research tools |
| `portfolio-analyzer/`  | `src/` — sector breakdown, vs-sector perf, live streaming.  | engines only (Tk UI dropped) |
| `services/`            | The eight Tier-2 services — `sentiment`/`options`/`portfolio`/`trade`/`market`/`news`/`blog`/`xfeed` `_svc` (:8210–8213, 8215–8217, 8219) — plus `_scaffold`/`_degrade`/`_heartbeat`. **`news_svc`** and **`blog_svc`** are the two with no copied engine and no Schwab call (`blog_svc` asks Claude for pictures only): `news_svc` is RSS/EDGAR and economic-calendar adapters → `services/news_svc/data/news.db` → eight views; `blog_svc` cleans an uploaded document into `services/blog_svc/data/` and is the only writer of the site's blog files; `xfeed_svc` (also no Schwab or Claude call) polls FxEmbed → `services/xfeed_svc/data/xfeed.db` → two views, a public pair for `live.`'s X Feed (only the `[public]` accounts, no error text), per-request answers on `cmd:xfeed`, and (when `config/xfeed.toml [discord]` is on) each new post's FxEmbed link to Discord, once (the posts the page shows, never the baseline), through `channels.discord_route_only` (its own `routes.x_feed` webhook, never a fall back to another channel's), with `shared/http_watchdog.py` (shared with `news_svc`) as its fetch deadline. `market_svc` makes one outside call besides the proxy: TradingView's unofficial screener, for the Macro Board's new highs / lows (`new_highs.py`, no sign-in). **`trade_svc` runs a scheduler** with two daily pulls: dividends (the watchlist plus the stocks under the open option trades) through the proxy into `shared/dividends.py`'s store, and the earnings calendar every earnings gate reads; `news_svc` opens that store read-only and never calls the proxy. `cmd:trade` carries only the Symbol page's two reports (`deepdive`, `deepdive_query`) and `dividends_refresh`; a visitor's reports come on `cmd:reports_public`. | backend          |
| `services/options_svc/data/scalp.db` | The Opening Scalp's store: price bars, the 08:36 chain slices, the study, the published calls and their grades, the `intraday_*` tables of the 15-minute calls and their recorded readings, and `range_live`, each live range forecast as it was said (write-once; Model Health scores it). **Kept forever and in the nightly backup**: it holds price history Schwab no longer serves (1-minute about 6 weeks, 5-minute about 7 months), so never add it to `DB_EXCLUDE`. | backend |
| `services/trade_svc/data/symbol_profile.db` | The Symbol Snapshot's store: each held symbol's profile, filed financials (SEC EDGAR) and price performance, refreshed once a trading day by `trade_svc/symbol_profile.py` and published as `trade:symbol_profile:<SYMBOL>` and `trade:symbol_tiles`, so a board needs no Schwab call. It also keeps each night's bull and bear case (`symbol_case.py`: one Claude call a symbol on the subscription; code writes the facts, gives Claude only the PUBLIC news and X views, and refuses an answer carrying a number the facts lack). **Kept and in the nightly backup**: never add it to `DB_EXCLUDE` ([design](docs/plans/2026-12-27-symbol-snapshot-design.md)). | backend |
| `services/options_svc/data/idea_context.db` | The vetted idea's store: each hourly slot's two picks (the hourly's and the vetted), their verdicts (the facts as text) and the per-rule counts (`idea_context_db.py`). **Kept forever and in the nightly backup**: those verdicts are the only record of what the market said at each slot (breadth, dealer, flow are not otherwise kept), and the comparison needs them. Never add it to `DB_EXCLUDE` ([design](docs/plans/2026-12-19-trade-idea-market-context-design.md), [first study](docs/reference/idea-context-study.md)). | backend |
| `services/options_svc/data/alert_log.db` | The alert record: every flow alert of every type, written once when it fires (`alert_log.py`). **Kept forever and in the nightly backup**: the alert list lasts a day and `flow_contract_days` 20 sessions, so this is the only alert history Model Health's Alert quality can score past them. Never add it to `DB_EXCLUDE` ([design](docs/plans/2026-11-14-alert-quality-design.md)). | backend |
| `options-scanner/gex_archive_months/` + `gex_archive.db` | The Gamma Archive: each closed session of `gex_history.db`, thinned, written nightly by `tools/archive_gex.py` into its month's file (`YYYY-MM.db`); the single `gex_archive.db` is the archive up to December 2026, read and never written. A reader goes through `gex_archive.archive_files()`. The backup hard-links an unchanged file (`backup_local.LINK_UNCHANGED`). **Kept forever and in the nightly backup**: `gex_history.db` keeps 5 sessions, so this is the only per-strike history past them. Never add it to `DB_EXCLUDE` ([design](docs/plans/2026-10-31-gamma-archive-design.md)). | backend |
| `shared/data/breadth.db` | The breadth history: one value per series per session (NYSE advancers, decliners, TRIN and up-volume share, index closes, our own new highs / lows), written after the close by `market_svc`'s `breadth_daily.py` and loaded by `tools/breadth_backfill.py`. **Kept forever and in the nightly backup**: our own counts exist nowhere else once a day has passed. Never add it to `DB_EXCLUDE`. A `tv_` series is TradingView's, for study only, and never reaches a cache view or a site file ([design](docs/plans/2026-11-27-market-cycle-design.md)). | backend |
| `shared/`              | `analysis_lib/` (technical · sector_analysis · config) + secret templates/values. `shared/ml/` is the one machine learning library (fit, walk-forward, baselines, metrics): pure numpy, no store or config, Tier 2 and tools only; a new model builds on it, never on a private copy ([roadmap](docs/plans/2026-11-14-machine-learning-roadmap.md)). | library          |
| `tools/`               | `check_env.py`, `db_admin.py` maintenance utilities.        | CLI              |
| `webgui/`              | **NEW** NiceGUI multi-page front-end. Shell + Options section built. | the new UI, :8500 |

> The old UI entrypoints (`dashboard.py`, `sentiment_dashboard.py`,
> `trade_analyzer.py`, `portfolio_analyzer.py`, the React `frontend/dist`) were
> **not copied**. When porting a feature to NiceGUI, read those from the source
> repo `D:\Trading With Schwab` for reference.

## The web tier (`webgui/`)

Detail: [the shell](docs/reference/webgui-shell.md) · [development notes and NiceGUI gotchas](docs/reference/webgui-dev-notes.md) · [the public live screens](docs/reference/public-live-screens.md) · [website vs app, screen by screen](docs/reference/website-vs-app-screens.md) · per-page behaviour in [docs/webgui-routes.md](docs/webgui-routes.md).

**The shell.** `webgui/main.py` is the server; the frame it wraps every page in
(rail, header, tab strip) is `webgui/frame.py`, which the public process builds
too. Pages live in `webgui/pages/`, each exposing `render()`. The left rail's
ORDER is data (`frame.NAV_SECTIONS`), entries name their group or page so a typo raises at import, and
`SYSTEM_RAIL` (System Status, Settings, Stop All Services, Sign out) sits at the
foot. A group's child pages are a tab strip under the header. A colour set on a
rail element needs three classes and `!important`, or it is decorative.

**Adding a page.** A leaf module with `render()`; a `@ui.page` in `main.py` inside
`_layout`; the route in `test_shell.py`; the page in `test_no_inline_style.py`.
A screen's name lives ONCE, in `webgui/screen_names.py`: the rail row
(`frame._row`), the header (`kit.header(screen_names.name(route))`) and a
public `Screen.title` read it, and `test_screen_names.py` fails on a header
that spells it. Build it from the page kit (`pages/ui_kit.py`): `kit.page`, `kit.header`,
`kit.button`, `kit.table`, `kit.confirm`, `kit.toast`. `tests/test_ui_kit_guard.py`
fails on a raw `ui.button` / `ui.dialog` / `ui.notify` / `ui.table`.
A tab strip wears `compact-tabs` or `compact-subtabs`, the classes the active-tab
glow keys on (`theme.tab_glow_css`; `test_active_tab_glow.py`).

**Styling is Tailwind-first (mandatory).** All component styling is utility
classes through `.classes()`. Banned: `.style(...)`, inline `style=`,
`.props("style=…")`. A data-driven colour maps a finite state to a FIXED class;
never a runtime-built colour class. Theme tokens are Python constants in
`pages/options/theme.py`; `config/theme.toml` restyles without code. Profit
and loss, up and down, take the ONE `[semantic]` pair: `TXT_POS` / `TXT_NEG`,
`FILL_POS` / `FILL_NEG` and the badges for a class, `POS_HEX` / `NEG_HEX` /
`POS_RGB` for a chart or an SVG; `test_pnl_colours.py` fails on a green or
red a page writes itself. A Quasar `color=` is a state name (`positive`,
`negative`, `warning`, `info`), which `theme.build_quasar_colors` maps from
`[semantic]`, never a stock name like `red` (`test_quasar_state_colours.py`),
and a filled state colour carries dark text. A literal hex class
(`text-[#…]`) may only become rarer: `test_no_literal_hex_classes.py` holds a
shrink-only count per file. The Dealer
Positioning colours are the operator's (`[gamma]`, Settings → Appearance): a
new colour on that page comes from `gamma.palette`, never a hex literal. The one
escape hatch is `ui.add_css` for Quasar-internal or teleported DOM. Out of scope:
raw `HTMLResponse` documents, `ui.html` fragments, Highcharts option dicts, Plotly figures.
⚠ The bundled Tailwind JIT does not generate a class containing `var(...)`.
The public site shares the App's look: its colours and fonts are
`deploy/site/assets/tokens.css`, GENERATED from the tracked `theme.toml` by
`tools/build_site_tokens.py` (rerun and commit after a `theme.toml` colour or
font change; a test fails until you do). Fonts are self-hosted; never link
Google Fonts.

**Shared page vocabulary.** `pages/fmt.py` (numbers: `num` is strict, `float_or`
permissive, and they differ on purpose; a price, strike, ratio, percentage or
dollar total prints TWO decimals through `price` / `strike` / `ratio` / `pct` /
`money`, a table's such columns go in `kit.table(decimals=...)`, and `:g` is
banned outside `fmt.plain`), `pages/copy.py` (sentences more than one
screen shows), `pages/view_watch.watch_view` (the version-gated poll),
`pages/ui_guard` (wrap every timer and handler: a deleted client must be a no-op).
**Index symbols on screen have no `$`** (SPX, not `$SPX`); a future keeps its slash
(`/ES`). Everything behind the screen keeps Schwab's `$` name. The browser drops it
from every page's text (`webgui/symbol_display.py`; opt out with its `RAW_CLASS`, as
Settings → Configuration and the X Feed do); a Symbol box is `kit.SymbolInput` and a
typed-into symbol dropdown takes `kit.symbol_choices`, and a typed plain index reaches
a service as `$SPX` through `shared.symbols.clean_symbol` / `schwab_symbol`, never a
private `"$SPX" if sym == "SPX"`.
Labels are written from the reader's side; a `Credit` column is wrong wherever a
book holds debits, and an `entry_*` field under a bare label reads as live.

**Reading the bus.** `bus_client.read` hands each caller its own parse.
`read_shared` hands every tab at one version the SAME parsed object: use it for a
large view and treat what it returns as READ-ONLY. `read_gated` deserializes only
when the version moved. A poll probes `:ver` counters; payload reads go off the
event loop (`run.io_bound`).

**NiceGUI traps that have each cost real time** (the reference has the full list):
- `ui.html` strips `<style>`/`<iframe>` and sanitizes through DOMPurify: SVG
  `dominant-baseline` and `vector-effect` are stripped. Use `dy="0.35em"`, and
  percentage `<line>`s instead of a scaled `viewBox`. Test each builder's tags
  against the shipped allow-list.
- A `@ui.page` function's parameters become query parameters a stranger can set.
  Bind a loop variable in an enclosing function, never as a default.
- `ui.highchart` reflows once at mount: a chart that mounts hidden collapses. Give
  it an explicit height and reflow it when shown.
- A PLAIN chart that updates in place must not load the Highcharts `stock` module
  (it blanks the chart). `type="stockChart"` elements are a separate case.
- **A Plotly chart is made through `pages/plot_kit.py`** (`chart`, `set_figure`), and
  its `config` is ONE constant: NiceGUI rebuilds the plot when it changes. It resizes
  itself, so it needs no reflow. A figure is a plain dict from a pure builder
  (`pages/options/gamma_plot.py`) and may be shared between tabs: never write to it.
- A blended Plotly heatmap (`zsmooth: "fast"`) needs even rows, or it is refused:
  `gamma.uniform_strike_grid`.
- A Highcharts series drawn in the ORDER of its points (a scatter with a line width) is
  scrambled by an in-place update, even one with the SAME data: points are matched by
  x. Give it a `pointStart` that is new on every build, and check it with a repaint.
- `ui.slider` keeps `min`/`max` in `_props`; assigning `slider.max` does nothing.
- A server-paged `ui.table` announces its own pagination when it mounts and
  NiceGUI writes it over the element's. Keep the pagination the page last sent in
  page state and put it back (`scanner.py`). The pager is `kit.page_of`.
- A CSS animation on a row a painter rebuilds restarts; `forwards` outranks hover.
- In the automation browser, transitions freeze and `getComputedStyle` lies.

**Verify in a browser.** There is no dev environment: `tools/ui_harness.py` renders
one page on a fake bus (loopback only; stop it when done). A failed bind is silent,
so confirm the port is free. For a 3-tier check, enqueue a command and read the
cache view through `Bus()`.

**The public live screens are a SECOND Tier-1 process** (`webgui/live_main.py`,
unauthenticated, `live.neuralstrike.co`). It renders the real page modules; the set
is data in `webgui/live_screens.py`.
- ⚠ **No page may `import main`, and neither may `live_main` or `frame`**:
  importing `main` registers every private route. The seams are
  `webgui/shell.py` (what a page needs) and `webgui/frame.py` (the rail, the
  header and the tab strip, which BOTH origins build; its import list is closed).
- **One frame, two modes.** `frame.build(active, owner=...)`: the app passes its
  `OwnerHooks` (dots, badges, the status card, the System rows, the pin);
  the website passes `owner=None` and gets only the routes it publishes
  (`shell.route_for`), never the ACCOUNT section or the System rows, the logo
  a link to the site's Home, and the site's menu at the rail's foot. A row or
  control that belongs to the owner is built only from `OwnerHooks`. Below
  `config/theme.toml [frame] phone_width` the rail is a slide-out on both
  origins. `frame_geometry.py` holds the rail width and header height, and
  imports nothing, so a reader can take them without loading NiceGUI.
- Read-only is four layers: the Redis ACL user (`REDIS_LIVE_URL`; prod refuses to
  serve without it and proves at start that a `SET` and an `XADD` are refused),
  `bus_client.set_read_only(True)`, `app_settings.freeze(pins)`, and no private
  route existing in the process. All three in-process layers install BEFORE any
  page import.
- Exactly five write paths exist, each one XADD-only stream with its own worker
  loop: the Strategy Finder (`cmd:finder_public`), the Rescue form
  (`cmd:rescue_public`), and the Strategy Tools - Calculator, Simulator and
  Expected Move (`cmd:tools_public`, `cmd:tools_public_math`), Dealer Positioning's
  symbol pick (`cmd:gamma_public`), and the Symbol page's Deep Dive and AI Query
  (`cmd:reports_public`, answered by `trade_svc`). A new one needs its ACL
  selector on prod BEFORE the promote (runbook section 2, step 4). A symbol
  handed between public pages rides in the address (`pages/address.py`), never in
  `handoff.py`'s stash, which every visitor would share. `test_bus_client.py` pins the set of writers.
- ⚠ Redis is readable by the public process, so a quote written there is a quote
  published. A new public reader of the news feed, the X feed or flow alerts must
  take the public view or the `flow._shown` filter; the ACL is no layer for those.
- A published page gates on the PROCESS (`shell.is_public()`), never on a
  `public=True` it could be published without. One that holds a large view
  shares ONE build per process (`scanner_shared`, behind Option Signals) and
  never stamps a shared row: per-visitor state goes on a copy of the page sent.
- A figure read off a contract's own quote follows the one switch,
  `public_scan.show_leg_quotes` (`checks_feed.quotes_withheld`).
- The unit loads `.env.live`, never the stack's `.env`. Never bind it to `0.0.0.0`.

**Approving a sign-in from the phone** (`login_push.py`, ntfy). The push
carries only LINKS to `/approve-sign-in`, a gated page: never put an approve
action in the push itself, because a public ntfy topic is readable by whoever
learns its name. The waiting browser holds a different id (`ns_pending`)
than the push, and the gate's open list stays `/login` + `/favicon.ico`.

**The site's Blog.** `deploy/site/blog/` and `deploy/site/blog.json` are generated,
gitignored state like `ideas/` and `reports/`: only `blog_svc` writes them, from
its own store ([the site blog](docs/reference/blog.md)).

**One logo per page.** A document the site frames (a Blog entry, the market
report) carries the site's top bar and has its own `.lockup` hidden
(`shared/site_nav.inject_into_document`); a frame must load it through
`site_nav.framed_src` (`…#ns-framed`), which hides that bar, or the page shows two.

**Social cards.** Every market report, published blog entry and posted trade idea has
one card, drawn at 2400 x 1260 on the service side, never in Tier 1,
its essentials inside the middle 3:4 strip for Instagram's grid (a report's is wider,
to the operator's own layout). The private
`/social` page lists the cards from `blog:social_cards`, `options:social_cards` and
`options:report_cards`
and posts nothing by itself. A card from before `[cards] listed_from` is drawn for
the site but never listed ([design](docs/plans/2026-11-08-social-cards-design.md)).
A report's or entry's picture is made from its text by `services/pictures/`
([design](docs/plans/2026-12-27-generated-pictures-design.md)): Claude only PLANS it,
the app draws it, and `studio.make` returns nothing unless a separate checker passed
it; the caller then uses the plain card. A market report has a fixed layout of its own
(`studio.make_report`, [design](docs/plans/2026-12-29-report-picture-design.md)): code
reads every figure off the page (`report_facts.py`), Claude only words it, and without
Claude it is drawn with the report's own sentences; never let Claude supply a figure
there. It runs on the worker's own thread, never a
command lane, and must be settled BEFORE a report's page is written or a new entry
joins `blog.json`: the watcher takes a card's image once. A logo comes only from
`services/pictures/logos.py` (same ticker on Wikidata, public domain file).
The Symbol page alone may also show a company's own icon (`symbol_snapshot.toml [logos] sites`,
`trade_svc/logo_files/`; the owner's choice): never on a card the app posts.

## Sentiment and regime scoring

Detail: [development notes](docs/reference/webgui-dev-notes.md) (the NaN section, ADX, the two RRG engines, the regime names).

- ⚠ **A NaN clamps to the HIGH bound**, so "no reading" renders as an extreme
  reading. Filter non-finite inputs at the CALL SITE (`_finite_pcts`,
  `_finite_score_price`, each scorer's `_finite`); never change `clamp` itself,
  because only the caller knows what a missing input means.
- `is not None` and `or default` do not mean "present": a score of exactly 0.0 is
  a real, maximally bearish reading.
- A total function has no absence branch: `signal_band` publishes `None, None,
  None` when `live_composite.composite_reading` says there is no composite, and
  the producer publishes `total_score: None`. A consumer-side guard proves nothing
  until a test drives it from the PRODUCER.
- The volatility scorers never rise as volatility rises. `sectors_score` is `None`
  for no data and 1..10 for a real day. The Week and Month gauges score price with
  no VWAP term and one timeframe of one. Velocity, the regime-break flag and
  `derived.prev_total` compare the live composite with LIVE closes, never with the
  stored history.
- After the session close the composite and the trend are HELD at the last
  in-session reading (`handlers._held_composite`, `_trend_is_held`;
  `config/sentiment.toml [after_close]`), and the composite is live again from
  the pre-market start (03:00): until about 02:30 Schwab's `lastPrice` is the
  evening's last trade, and the overnight price is in the `extended` block. The sentiment gates end at
  `session_close_on`, so a half day stops at its early close.
- A session-scoped scorer gets ONE session (`_session_frame`);
  `calculate_ema_alignment` raises on a timeframe name it does not know.
- `technical.calculate_adx` and the reference `_adx_series` (in
  `trade_svc/tests/test_technical.py`) seed differently on purpose: compare them
  on a long series or not at all. A characterization test pins what code
  DOES; only a test against an independent reference pins what it should.
- There are TWO RRG engines with different momentum definitions
  (`scoring/rotation` and `sector_rotation_assessment`). Characterise a rotation
  change on real bars, never on synthetic series.
- ⚠ Open: Sector & Industry and Sector Rotation can print opposite regime verdicts
  (different quantities on different scales). Do not "align the thresholds".
- The five regime KEYS are a contract and never renamed; the display words
  (Balanced, Whipsaw, Stressed, and the direction words) are mirrored across three
  tiers and pinned by `test_cross_tier_mirrors.py`. A direction is named only when
  both direction reads agree.

## Paths, ports and configuration

Detail: [configuration files](docs/reference/config-files.md).

`repo_paths.py` at the repo root is the single source for cross-app paths and
ports (`config/ports.toml`); each entrypoint puts the repo root on `sys.path` and
imports what it needs. **Never hard-code a `D:\` path or a port number.**

**STANDING RULE — configurable by default (the user's instruction, 2026-09-19).**
A value an operator could reasonably want to tune — a threshold, a window, a
cadence, a limit, a symbol list, a model name, a TTL — lives in a `config/*.toml`
read through `shared/config_toml.toml_loader`, **not** as a literal in code:
1. **New code** puts every such value in config from the start.
2. **Code you touch** that already hard-codes one moves it while you are there.
Each value also gets an entry in `webgui/config_schema.py` (Settings →
Configuration); `webgui/tests/test_config_schema.py` fails on a key the catalogue
lacks. Exceptions: mathematical constants, unit conventions, data-driven colour
maps, and anything whose change needs code to follow it.

- Loaders return built-in defaults for a missing file, key or bad value and never
  raise. Load order: defaults ← tracked `config/<name>.toml` ← the operator's
  gitignored `config/local/<name>.toml`. **The app writes only the override**; a
  tracked config file written by the app dirties the checkout and blocks a promote.
  Under pytest the override layer is ignored.
- Consumers resolve module constants at import (edit + restart). So the test that
  proves a value is READ monkeypatches the accessor and `importlib.reload`s the
  consumer; asserting equality proves nothing. `config/marketdata.toml` is the
  exception: read per request, no restart.
- A config dict is the CACHED mapping: treat it as read-only.
- The files: `ports`, `environments`, `sessions` (windows, `[slots]`, activation),
  `scanner` (selection floors and, since 2026-10-04, `[selection]` strike rules),
  `trade_mgmt`, `paper`, `symbols`, `sectors`, `marketdata`, `services`,
  `overnight`, `flow_alerts`, `notify`, `commissions`, `theme` (`[frame] phone_width` too), `news`, `edge`, `market_read`, `breadth`,
  `blog`, `pattern_lab` (and one file per chart pattern in `config/patterns/`, overridden in
  `config/patterns/local/`; [writing one](docs/reference/pattern-plugins.md)), `social_cards`, `meta_post`, `gamma_heat`, `gex_archive`, `listed_stocks`, `login_push`, `scalp`, `model_health`, `tos_order`, `live_orders`, `portfolio`,
  `sentiment` (when the live composite refuses a pre-open input),
  `net_premium`, `symbol_snapshot`, `stock_review` (and `stock_calls`, the Blog's
  calls it scores: a hand-edited list, not in Settings), `live_site` (the website's own defaults: the ticker ships off), and
  the public tools' files.
- `shared/market_calendar.py` is the single source for the NYSE calendar and the
  session/window predicates. Add no holiday literal or window constant elsewhere.
  ⚠ Half days (`[early_close]` in `sessions.toml`) reach a caller only through
  `session_close_on` (and `is_session_open`, the paper books' gate);
  `regular_close_on`, `mins_to_close`, `session_at` and `is_regular_hours` still
  say 15:00 on one. A caller that should end at the early close must move to it.
- `options_calculator.RISK_FREE_RATE` is the one pricing rate; import it.
- ⚠ **A timezone-naive datetime means CENTRAL time.** There is one settlement
  instant (16:00 New York) and one helper per tier
  (`options_calculator.expiry_time_to_years`,
  `options_svc.compute.time_to_expiry_years`). Never compute a time-to-expiry
  inline. `proxy_client` history frames are naive UTC: convert before pricing.

## Secrets

Live in `shared/` and are **all gitignored**. Real values were copied locally so
the app runs out-of-the-box; only the `*.example.*` templates are committed.

| Real file (gitignored)         | Template                                | Holds               |
|--------------------------------|-----------------------------------------|---------------------|
| `shared/appsettings.json`      | `shared/appsettings.example.json`       | Schwab API keys     |
| `shared/tokens.json`           | `shared/tokens.example.json`            | Schwab OAuth tokens |
| `shared/sentiment_bridge.json` | `shared/sentiment_bridge.example.json`  | Sentiment bridge    |
| `shared/notifications.json`    | `shared/notifications.example.json`     | Telegram/Discord/Fi-SMS push creds; the X keys and the Meta (Facebook + Instagram) token |

`schwab-proxy/proxy_tokens.json` and `**/config_notifications.py` are also
gitignored. **Never commit real keys, tokens, or account numbers.**

## Running, environments and deployment

Detail: [running and environments](docs/reference/running-and-environments.md) · operator runbook [docs/dev-prod-environments.md](docs/dev-prod-environments.md).

The stack is `systemd --user` units behind `trading-<env>.target`, GENERATED by
`deploy/systemd/generate_units.py --install` from `repo_paths` (no `.service` file
is in git; `--install` also arms the timers). Start order: Redis (a system unit)
→ proxy `:8100` → the eight services (8210–8213, 8215–8217, 8219) → `webgui` `:8500`;
`webgui_live` `:8501` needs only Redis. Logs are the journal.

- ⚠ **This box runs ONE checkout, at `/home/administrator/dev`, and it is PROD.**
  There is no dev environment and `/home/administrator/prod` does not exist. The
  dev profile (ports +1000, Redis db 1, schedulers / Claude / notifications off,
  borrows prod's proxy) is working code with nothing running it.
- **THE DEVELOPMENT RULE (mandatory).** Work is committed in a worktree, verified,
  merged to `main`, pushed, and reaches prod ONLY through `tools/promote.sh`. Never
  `git pull`, `merge`, `checkout` or `reset` in the prod checkout
  (`.claude/hooks/guard_prod_promote.py` blocks it). With no dev environment the
  "verified running" step has nowhere to run: say which substitute you used (the
  local page harness, a Redis-driven check, or verifying a read-only change on
  prod after it lands). The promote, verbatim:

  ```bash
  ssh vps2 'cd /home/administrator/dev && tools/promote.sh'
  ```

  Nothing goes after it. It checks everything that can fail BEFORE the stop, and
  rolls back to the previous commit if anything after the stop fails
  (`--rollback` does it on request).
- ⚠ A new dependency goes in `requirements.lock` by hand, not only
  `requirements.txt`: prod has its own venv and reinstalls only when the lock
  moves. Never regenerate the lock with `pip freeze`.
- Under pytest the process presents as PROD with every suppression forced on; a
  dev branch is exercised only by monkeypatch.
- **Which box is prod** is `~/.config/neuralstrike/box.toml` (`self`, `role`, `taking_over`),
  never the checkout or a backup. Every prod service requires the start fence, so a
  new unit gets it from `generate_units.render_all`; the standby is
  [runbook section 13](docs/dev-prod-environments.md).
- The apps bind `127.0.0.1` and Caddy fronts them (`app.` behind password + TOTP,
  `live.` with no login). **Never change a bind to `0.0.0.0`.** The proxy is
  never on the public domain; a link a browser opens uses `PROXY_PUBLIC_URL`.
- ⚠ `generate_caddyfile.py --install` rewrites ALL of `/etc/caddy/Caddyfile`, so
  a host it does not emit is deleted (`cos.` was, on 2026-11-18). Every host on
  the box goes in the generator, never by hand; any secret a host needs is read
  from a gitignored `shared/` file, because this repo is public. On a standby
  the file holds only that box's mail host (Mailcow behind Caddy, `mail_hosts`
  in `config/standby.toml`); the role in `box.toml` decides.
- The Schwab sign-in lasts 7 days from the SIGN-IN and is renewed in the app
  (Status → Authorize → `proxy.auth_exchange` → the proxy's `/auth/exchange`).
  A token refresh must never move `RefreshTokenExpiresAt`, and the recovery
  path must not need the tailnet.
- The proxy's account routes fail CLOSED without `PROXY_SHARED_SECRET`
  (`X-Proxy-Secret`), so do `/track` and `/untrack`. `trader_request` is GET-only;
  the three brokerage writes are `POST /orders/preview` (Schwab's `previewOrder`,
  which places nothing; off unless `config/live_orders.toml mode` is `preview` or
  `live`), `POST /orders/place` (`trader_place`: ONE attempt, never retried; a
  timeout or 5xx is `unknown`, reconciled by reading the account's orders, never
  by sending again; off unless the mode is `live`) and
  `DELETE /orders/{hash}/{order_id}` (`trader_cancel`, one attempt; off only while
  the mode is `off`, so turning `live` back to `preview` still lets a working
  order be pulled). The proxy reads the switch
  itself on every request. Orders are placed from ONE place: the private
  ticket page (`/send-order`) → `cmd:live_order` → `options_svc`'s
  `live_order_handlers.place`, which sends only a stored, previewed, unexpired
  ticket, once, in the regular session, carrying the Send's signed unlock proof
(`live_unlock.proof`). The ticket sends the OPENING order alone
(`live_orders.toml attach_exits = false`); its exits are ThinkorSwim text priced
off the fill (the fill watch, `cache:live_order:fills`), never an order the app
places. A cancel reaches only an order a ticket
  of its own sent, after Schwab's own order says it can be cancelled. It ships
  `mode = "off"`, and until the
  operator turns `live` on the app is paper-only: nothing else may place,
  replace or cancel an order. No account
  number or hash reaches Tier 1 or a cache view (`cache:*` is publicly
  readable): an alias goes up, the service looks the hash up per send, and
  Schwab's answers are scrubbed
  ([design](docs/plans/2026-11-05-live-order-to-thinkorswim-design.md)).
- A unit that ends FAILED sends a push; `/health` reports `up: false` with a
  reason when a scheduler has stopped or gone silent. Three units carry a memory
  cap (`webgui_live`, `webgui`, `options_svc`), sized in `config/services.toml
  [memory]`; never add one to another service or the proxy as a drive-by. Path
  isolation is silently not applied in a `--user` unit here, so `webgui_live`
  runs as a SYSTEM unit under its own `DynamicUser` once the owner installs it
  (`live_system_unit_text`; [design](docs/plans/2026-12-06-public-site-own-user-design.md)):
  it then leaves the user target, and promote, Restart, the takeover and the
  stand-downs reach it only through the one sudoers grant (`sudo -n
  /usr/bin/systemctl restart|start|stop` of that unit). Each box's addresses
  live in its own `config/local/standby.toml`; the tracked file holds none.
- The nightly backup's file list is derived from `.gitignore` by a test; restore
  with `tools/restore_backup.py`. It does not restore Redis.
- The intraday copy (`tools/intraday_*.py`) follows the nightly sweep; a new
  `gex_history.db` table needs a rule in `intraday_gex.GEX_TABLES`;
  `~/backups/intraday` is never a generation; its `mode` is set on each box
  ([runbook section 13](docs/dev-prod-environments.md)).
- Never name a service module after a stdlib module (`secrets`, `token`, `types`,
  `queue`, …): a service's own folder is on `sys.path` when its `app.py` runs as a
  script, so the module shadows the stdlib one and the service dies on launch
  while the suite stays green. Putting several hyphenated app folders on
  `sys.path` makes same-named modules (`scoring`, `notifier`, `config`) collide.
- A child process started with a cut-down environment must be handed `TZ`.
  `repo_paths` refuses a clock that is not Central at import, and that guard is
  inert under pytest in the parent but live in a child: without `TZ` the child
  dies on any host whose own zone is not Central, and the suite on a Central
  box stays green (the blog's clean worker, `clean_bound._SAFE_ENV`).
- `shared/analysis_lib` is a LIBRARY of three modules (`technical`,
  `sector_analysis`, `config`); `shared/tests/test_analysis_lib_surface.py` fails
  if the old app grows back.
- `schwab_client.get_quotes` returns a FLATTENED mapping (`last`, `change`,
  `change_pct`, `high`, `low`, `volume`), not Schwab's envelope: reading
  `q["quote"][…]` yields `None` for every symbol with no error. A `0.00%` cell is
  not proof of a flat tape; only an omitted symbol is a real absence.
- ⚠ An option quote's `closePrice` is the PRIOR close only until some time after
  the close, then today's: after the close use a close read during the session
  (`services/portfolio_svc/prior_closes.py`).
- ⚠ Schwab's `/ES` bars ignore the contract month and STEP to the next contract
  over the weekend into expiry week (about 1%, not a market move): a figure
  measured across that weekend uses `market_svc/overnight.rolled`. The overnight
  line (`cache:market:overnight`) feeds nothing: no score, regime, alert or trade.
- ⚠ Schwab price history with no `endDate` ENDS AT THE PREVIOUS BUSINESS DAY'S
  CLOSE. The proxy's `/pricehistory` adds `endDate` = now to a MINUTE series once
  today's session has opened (`_minute_end_ms`); before the open, on a closed
  day and for a daily series it sends none. A `/passthrough` call sets its own.
- A tool that calls the proxy's `/passthrough` by hand (`tools/scalp_backfill.py`)
  needs the stack's `.env` loaded (`set -a; . ./.env; set +a`): without
  `PROXY_SHARED_SECRET` every request is a 401 and nothing is written.
- Data flows one way: `tools/snapshot_from_prod.py`, run from dev, copies prod's
  stores and never `cmd:*` (a stream is a queue dev would execute).
- Three suppressions and where each is enforced: notifications
  (`shared/notify/channels.load_config`), Claude (the client factory), schedulers
  (`_scaffold._schedulers_enabled`). X has ONE posting path
  (`shared/notify/x_post.post`), and Facebook and Instagram have ONE
  (`shared/notify/meta_post.post`); both are called only from `options_svc`.
  `x-poster/` is a separate Node.js app the stack does not run or call; it has its
  own daily cap, so on the same X account the two caps add up.

## Tests

Detail: [testing](docs/reference/testing.md) (the commands per suite, the baselines, the infrastructure).

Each app's tests run from inside its folder; each service suite runs on its own
from the repo root (never `pytest services` over several: hyphenated app folders
collide on `config` / `scoring` / `notifier`). The venv lives inside the checkout;
a worktree needs its absolute path.

- **There are no known baseline failures.** Compare the failing SET and the
  skipped SET, never the count: `pytest` defaults to `-rf`.
- The fake bus is ONE Redis per running test, as in prod. A test that needs an
  empty cache says so (`reset_fake_bus()`).
- The suite cannot open a live SQLite store or reach the network: the repo-root
  `conftest.py` guards `sqlite3.connect` and the three HTTP stacks (`requests`,
  `urllib`, `httpx`), the HTTP ones for the whole session. A test that starts its
  own local server carries `@pytest.mark.allow_network`; a test expecting "down"
  needs a partner expecting "up", or it passes on the guard alone. No sub-folder
  may hold a pytest config: it moves rootdir and switches both guards off
  (`tests/test_conftest_reach.py`). The blog service suite adds a stricter
  request guard of its own (`services/blog_svc/tests/conftest.py`): code that
  catches every `Exception` swallows the root guard's refusal. Prefer
  `db_path=None` resolved at call time in a new store; a default bound at `def`
  time cannot be redirected.
- CI runs every suite as blocking, with a `typecheck` job;
  `tests/test_ci_covers_every_suite.py` fails when a suite loses its row. A new
  test folder needs a row.
- The lint gate runs at commit (`tools/git-hooks/pre-commit`) with `E9, F63, F7,
  F82, F401, F811`. The last two are reported and NEVER fixed automatically: the
  editor hook runs `ruff --fix` on every edit, and would otherwise delete an
  import the moment it was added and the second of two same-named tests. A
  deliberate re-export carries `# noqa: F401` with who reads it.
- `pyrightconfig.json` is deliberately narrow (the bus, the contracts, the config
  loader, `bus_client`). It is clean and stays clean; do not widen it.
- Three size ceilings can only be lowered: `options_svc/compute.py`'s line count
  and the size of `gamma.render`, `desk.render`, `calculator.render`. New service
  code goes in a sibling module that imports nothing from `compute`.
- Cross-tier duplicates are pinned by `shared/tests/test_cross_tier_mirrors.py`.
  `scoring/_common.py` holds `clamp` and `num`; `shared/numeric.py` holds the
  named numeric guards (`finite`, `parsed_finite`), and
  `shared/tests/test_numeric.py` fails on a NEW private `_num` / `_finite`.
  A mid price is `shared/quotes.py`; never write `(bid + ask) / 2` again. An
  expected move is `shared/expected_move.py`; never write `sqrt(days / 365)` again.
  The market console's image and pages decide through `shared/console_read.py`;
  `shared/tests/test_console_read.py` fails on a copy growing back. The normal
  CDF is `options_calculator.norm_cdf` (`tests/test_one_normal_cdf.py`).
- A heredoc mangles backslash escapes into a test that asserts nothing: write
  test files with the editor, not `cat <<EOF`.

## Options, paper books and trade selection

Detail: [options engine invariants](docs/reference/options-engine-invariants.md). **Read it before changing the paper engine, Rescue, the scanner's gates or settlement**: every rule below has an incident and a measurement behind it there. The Opening Scalp's measured verdict (no usable edge) is in [the study](docs/reference/opening-scalp-study.md), and its 15-minute calls' in [the intraday study](docs/reference/scalp-intraday-study.md); negative dealer gamma does lift their long trades' win rate, afternoon and midday only ([the regime study](docs/reference/scalp-regime-study.md)).

**The two paper books.**
- An equity lot is cash CONVERTED, never a buying-power reservation: a lot never
  touches `buying_power_reserved`, the purchase is `debit_cash`, never
  `realize_pnl`, and `_assign_shares` releases nothing a second time.
- The risk envelope has SIX rungs (per trade, per symbol count and risk, per
  expiry, deployment, sector), evaluated in ONE module, `shared/book_caps.py`;
  the Account's `concentration_reject` is an adapter over it. Edit the rungs
  there. A concentration breach on the Account SKIPS without recording an order.
- The Ledger checks the risk it would BOOK (`book_caps.booked_risk`), refuses a
  non-positive or non-finite risk before evaluating, and answers every Paper click
  on `cache:options:paper_create`. The dialog previews the same decision
  (`book_fit.preview`), and a dialog that cannot preview never blocks.
- Every mutation of either book runs under `paper_lock.BOOK_LOCK`
  (`@paper_lock.serialized`); a close is one transaction on a row still OPEN. The
  lock covers one process.
- The five money-path views (paper account, rescue summary, ledger, ledger caps,
  the Paper answer) are validated by small models before they are published; an
  invalid payload is not published and is counted as a degrade.
- **Self-managed rows live in the Ledger**: the trade ideas (`source == "trade_idea"`),
  the daily 0-DTE condor (`"daily_condor"`, booked at 08:45 CT by
  `options_svc/daily_condor.py`) and the shadow ideas (`"idea_shadow"`, booked after
  a scan by `options_svc/idea_shadow.py` and never posted) and the vetted ideas
  (`"idea_vetted"`, booked by `idea_vetted` / `handlers.run_idea_vetted` after each
  hourly idea, only when the vetted pick differs from the hourly's, never posted;
  `[idea_context]` ships `mode = "shadow"`). A new source goes in
  both `SELF_MANAGED_SOURCES`, the Ledger page's `_TAGS`, and the `_MEASURED_SOURCES`
  of `/eod` and the Symbol page, or it counts as the operator's own trade. `source` alone identifies them, through
  `idea_ledger.is_self_managed` / `SELF_MANAGED_SOURCES` (twin:
  `trades_db.SELF_MANAGED_SOURCES`). They book with no cap, are followed only by
  `idea_ledger.mark_cycle` (5-minute marks, stop/target/expiry), and are skipped by
  the Ledger's caps, equity, manage, expiry and reprice passes; **Delete all closed**
  never deletes one, it stamps a closed one `cleared_at` and the page hides it.
  **Every new Ledger pass must skip them too: test `is_self_managed`, never
  `is_idea`.** `is_idea` is the narrower "a posted idea", for the readers that
  must never see a condor: the weekly review (`shared/idea_review.py`,
  `tools/weekly_idea_review.py`, archive in `webgui/data/idea_review/`) rates the
  ideas and checks Claude's numbers against the computed facts
  ([design](docs/plans/2026-10-20-trade-idea-paper-tracking-design.md)), and the
  site's idea results. `[idea_trades] enabled` stops booking ideas only.
- **The operator's own Ledger rows exit through ONE decision**,
  `options_svc/ledger_exits.decide`, asked by the hourly pass and by
  `ledger_live` (streamed quotes, every `[live_marks] interval_sec`, after
  `confirm_sec`, under the book lock on a re-read row). ⚠ A CREDIT Ledger row has
  no `legs`: price it with `reprice_swing`, never `reprice_legs`, which marks it
  0.00 ([design](docs/plans/2026-11-24-ledger-live-marks-design.md)).

**Selection.**
- ⚠ The "0-DTE" bucket spans DTE 0..4. The earnings gate's decision is
  `scanner_engine.earnings_gate_applies(trade_type, dte)`, called per signal by
  both mirror sites; `compute.scan_earnings` is the one lookup. The Strategy
  Finder FLAGS a trade open through a report; the Scanner and Income Window DROP it.
- Selling premium has a volatility floor, `shared/vol_gate.blocks`, keyed on the
  candidate's own VEGA SIGN, never its name. A raw scanner row's `net_vega` /
  `net_theta` are `short − long`, not position-signed: read a sign through
  `shared.structures.position_greek`. Absence skips the gate; 0 means off. The
  drop count is its own field (`vol_filtered`).
- A short-delta band governs the SHORT legs only, aims at its midpoint, and
  enforces only its ceiling.
- The width search sizes against the real per-trade limit
  (`config_paper.MAX_RISK_PER_TRADE`); a width nothing can size is not emitted.
- The NAKED reward gate is an annualised rate; `dte <= 0` returns `None`.
- The scanner's strike rules are `config/scanner.toml [selection]`.
- Everything the scan builds that is not a credit spread (`structure_scan`,
  `[structures]`) goes in `structures_0dte` / `structures_swing`, never in the
  credit lists: those are what the Account enters from. Its cap is per FAMILY;
  through an earnings report it keeps and flags LONG premium and drops short.
  `_front_pair`'s 7-day floor is the Finder's default, and the Scanner passes
  its window's own minimum.
- Those rows and the Directional tab's are recorded as TRACKED rows
  (`shared.structures.TRACKED_SCANNER_TYPES`): measured, never traded. They
  share `signals.db` in a different shape (a signed `entry_credit`, a
  `legs_json` blob, a cost-to-close that is NEGATIVE for a position worth
  money), so every `signal_db` reader hides them unless called with
  `tracked=True`, and a reader with its own SQL carries
  `structures.not_tracked_sql`; `tests/test_tracked_rows_stay_hidden.py` names
  who may ask. The Account's entry cycle is an ALLOW-list by structure
  (`ACCOUNT_AUTO_ENTRY`). A two-expiry tracked row is never settled at
  intrinsic, and a NULL outcome P&L means "not valued", never zero. Their marks
  live in `structure_marks.py`, never in `signal_repricer._LEG_LAYOUT`.

**Exits and marks.**
- Exit rules are PER STRUCTURE: `shared/trade_mgmt.structure_rules(strategy)`.
  `loss_rules = false` for a cash-secured put and a covered call (each loss rule
  is inverted for them); `manage_dte` closes a PROFITABLE position.
- A DEBIT position stores `entry_credit` NEGATIVE: `recommend` dispatches it to
  `_recommend_debit` before any credit rule, and `close_paper_trade` books by
  direction. Debit levels are sourced, not fitted; the loss side ships off.
- `entry_short_delta` of `None` means "not recorded"; never write `0.0`.
- A single-leg mark is the OPTION LEG only (`realistic_single_fill`); a covered
  call's `unrealized_pnl` is not the position's economics.
- A quote or Greek that is not usable is ABSENT: `shared/greeks.py` refuses
  Schwab's `-999`; a zero bid under a small offer is still a market. A price
  under its no-arbitrage floor (`shared.quotes.below_floor`) is not one: the
  strategy builders' parse drops the contract and a Ledger mark is skipped.
- Book Greeks are net per position and signed by side; `None` is "not computed",
  never zero; a cross-symbol delta total is a direction, not a hedge ratio.
- The profit-lock ladder can only RAISE a stop; the peak passed is this cycle's.
- `shared/structures.py` is the one taxonomy (side, shape, legs, canonical name);
  a test fails on a new copy. A CCS keeps its strikes in `short_strike` /
  `long_strike`; only an IC uses `call_short` / `call_long`.

**Settlement.** `paper_engine.settlement_underlying` is the ONE rule for all three
books: the regular-session last on expiry day at or after its close
(`session_close_on`: 15:00 CT, or a half day's early close), the expiration
date's daily close on any later day, and `None` (defer) with no usable price.
`[slots.paper_settle]` (15:05 CT, moved with a half day's close) is settle-ONLY
and must never become a manage cycle. A paper-book session gate is
`market_calendar.is_session_open`, never `is_regular_hours`. `signal_repricer.expiry_value` values a captured signal; `intrinsic_value`
is the Account's.

**Rescue.**
- Single-leg positions route to `single_candidates` (advisory).
- A roll or a narrow reserves the REMAINING position's own risk; a convert's
  credit joins `entry_credit`.
- `rescue_apply` applies the SERVICE's own candidate from the menu it published,
  found by `rescue.candidate_key` (the action and the contracts); the page's echo
  supplies an identity and nothing else.
- Earnings and an expiry-day pin are modifiers on the risk read, never triggers.

**Commands.** `cmd:options` is a table (`handlers._COMMANDS`, one `_cmd_*` each;
never a branch in `handle_command`). Replay is stopped twice: the consumer drops
a command older than `[age] replay_max_sec` unless it is `SAFE_LATE`, and the
dispatcher refuses a `_REPLAY_GUARDED` command older than 180 s. That is an age
gate, not idempotency. The long, self-contained commands (`handlers.SLOW_LANE`:
the scans, the briefings, the rating, the Symbol lookup, X posts) run on the
queue's slow lane; nothing that changes a paper book may be put there.

**Other standing facts.**
- The one-minute GEX poll is `fetch_minute` → `derive_minute`, and a collected
  minute is derived AT its minute: `calc_all_from_chain(now=)`, and the
  `on_chain` hooks run on `collect_derive`'s minute clock. `derive_minute` never
  commits. The raw feed re-derives stored minutes later, in one transaction with
  a cursor; a wall-clock read or a commit there breaks replay
  ([raw feed design](docs/plans/2026-10-14-raw-feed-and-catch-up-design.md)).
- **Futures gamma** (`[futures] gamma`, ships off): a /ES or /NQ session is 17:00 CT to 16:00 CT dated by the NEXT trading day (`market_calendar.futures_session_date`), never the calendar day; the futures collector writes only gex/charm/dex/vanna and never the raw feed; and the proxy serves a futures chain from tastytrade alone (503 when off), never Schwab.
- A STOCK leg counts 100-share LOTS; go through `leg_editor.legs_ready`; only the
  Calculator offers the stock structures; a Finder covered call must never gain a
  Paper button.
- The Finder's payoff math has two valuation paths and the single-expiry one must
  stay byte-identical; a later leg is priced at the volatility ITS OWN MARK
  implies. Its probability of profit is lognormal over the time left.
- The Income board is captured for calibration under `scanner_type = "INCOME"` and
  `run_entry_cycle` refuses that type: capturing is not trading. Captured rows are
  per SHARE.
- "Vol Rank" ranks IV inside REALIZED volatility; the true IV history is
  `shared/iv_history.py`, and a clamped reading is never stored.
- The scheduled briefings bill the subscription (`claude_cli.py`); the child
  environment strips `ANTHROPIC_API_KEY`, and the API counter counts billed calls.
- The bought / sold figure on a flow alert is an ESTIMATE (`flow_sides.py`,
  `flow_sides_tick.py`) and its tally must always sum to the contract's volume:
  volume nobody watched print (before a restart, across a poll gap, a stream's
  first tick after a connect) is booked UNLABELLED, never dropped or guessed. The
  poll figure and the stream figure are shown apart, never blended. The poll hook
  works in memory and must never open the store.
- A five-minute bar's volume is on a different basis from a daily bar and a quote's
  `totalVolume` (bars sum to about 0.6 to 0.7 of them): compare bars with bars, as
  `market_svc/volume_read.py` does. Heavy volume was measured to go with a wider range
  later, and not to predict direction: a sentence or a chip must not claim more
  ([design](docs/plans/2026-11-01-volume-in-read-and-reports-design.md)).
- The stored premium (`prem`, `call_prem` / `put_prem`) is the day's volume at the
  CURRENT mark and falls when marks fall: never difference it or read a fall as
  money leaving. `tprem` is the running total that cannot fall
  (`options_svc/traded_premium.py`); a fall in it is a bug
  (`tools/check_traded_premium.py`).
- **The Opening Scalp's 15-minute calls** ([design](docs/plans/2026-10-20-scalp-intraday-calls-design.md))
  keep their data in NEW `intraday_*` tables in `scalp.db`: never alter the
  original tables, which prod holds. The bucket study's rates stay price only.
  The page's **chance of target** ([design](docs/plans/2026-10-22-scalp-weighted-probability-design.md))
  is a separate fitted weighted model: price, moving-average slope and RSI on
  5-minute / 15-minute / hourly bars, dealer read, net premium, flow,
  sentiment and, at midday and in the afternoon only, the sign of net dealer
  gamma (never signed by the call's direction), with assumed priors, refitted every Saturday (`scalp_prob_fit`),
  frozen with each call. No factor is read at or after the entry, and a gap
  scales to 0, never to disagreement. The confirmation word is still recorded
  (`intraday_readings`) but no longer shown. A recorded `intraday_readings` row is
  write-once, save the one-way upgrade from no direction to a direction. An
  UNTRUSTED wall (net GEX of 0 or missing: Schwab sent no Greeks) is no reading,
  never "no room".

## Observability and performance

Detail: [observability and performance](docs/reference/observability-and-performance.md).

- **A swallowed exception must leave a trace.** A guard of 15 lines or more calls
  `_degrade.degraded("<area>")` (WARNING with traceback, counted on `/health` as
  `degrades_total`, shown on the Status card). `test_no_silent_degrades.py` reads
  the handler's call nodes across `services/`, `options-scanner/` and `shared/`.
  Small parse guards stay silent. Do not enable ruff `BLE001` instead.
- **Version probes are cheap; payload reads are not.** `cache_set` keeps `:ver`,
  `:ts` and `:sig` side keys. `skip_unchanged=True` decides from the `:sig`
  digest without reading the payload back, refreshes `:ts`, and bumps no version.
  ⚠ A `skip_unchanged` view must carry no timestamp of its own.
- **Measure before optimising a localhost read**: a few hundred KB once per click
  is single-digit milliseconds. Optimise what runs 43,200 times a day.
- A cropped payload is not a bounded payload: split what the reader does not read
  (the gamma history keys), and write history keys BEFORE the main key.
- **Threads.** Each command stream has a thread of its own (read and handler);
  scheduler branches share a bounded pool (`config/services.toml [pool]`). A due
  scheduler branch is a keyed background task and can only delay itself.
- **A command stream's length is per stream** (`config/services.toml
  [stream_keep]`, 1000 by default). Past the cap the OLDEST commands are dropped
  whether or not they ran; `cmd:blog` ships at 50 because one command there
  carries a whole document. A new stream whose commands carry a document needs
  a cap of its own BEFORE anything writes it. A dead letter's fields are cut to
  `[dead_letters] max_field_kb`.
- **Every service shares the proxy's 5 requests a second.** The autoscan starts
  `windows.scan.offset_min` (2) minutes after each quarter hour and fetches for
  about two minutes, so a scheduled chain burst stays out of :02-:05, :17-:20,
  :32-:35 and :47-:50, and out of the first minute after the hour and half
  hour, where Schwab refuses calls (429) whatever the rate; read the
  proxy's access log before scheduling a new fan-out. It logs only failed
  requests unless `config/marketdata.toml [access_log] successes` is on. The one-minute poll's
  requests go first (`X-Priority`, a header, never a parameter); that lane is the
  poll's alone. The options scheduler ticks on a fixed second of the minute
  (`[collection] start_sec`, `scheduler.tick_sleep_sec`), never a flat sleep: a
  poll that starts in the minute's first seconds is refused about twice as often.
  On the 5-minute marks it starts later (`mark_start_sec`, 20), where three
  quarters of the 429s fall. The proxy tries a market-data 429 once more after
  about 5 s (`[retry] rate_limited_retries`); a still-refused TAIL symbol is
  carried from the store, a core symbol never is.
- **The proxy can answer from memory** (`schwab-proxy/market_store.py`,
  `config/marketdata.toml`, shipped `mode = "shadow"`). A local answer is not a
  Schwab call. A chain is cut to a narrower window only between PLAIN requests. An
  entry never crosses a session change and is never served past its limit because
  Schwab failed. A caller that must have a real fetch sends `maxAge=0`; a paper
  fill and a Rescue apply do. With a tail interval above 1, watchlist-only symbols
  are CARRIED between fetches (stored rows carry `carried_age_sec`; studies filter
  on `gex_history_db.fetched_only_clause`), not handed to the volume detectors,
  and refetched in the same poll when the carry's gamma cap binds. A changed store
  rule goes through `shadow` before `on`.
- I/O-bound proxy fan-outs use `services/_parallel.parallel_map`, pools of 8 or
  fewer. Highcharts update in place; data pages version-gate their repaints.

## External processes (not in this repo)

None. The ML prediction servers (MES 8000 / MNQ 8001 / ES 8004 / NQ 8005) and the
options analytics service on 8200 are separate processes this repo no longer
calls: the claude-driver scripts that did were removed 2026-09-11, and the
`claude-driver/` folder, its `config.py` and those ports' `config/ports.toml`
entries (plus `approval` and `dashboard_frontend`) went on 2026-09-19.

## Design / plan docs

- [`docs/plans/2026-06-15-three-tier-architecture-design.md`](docs/plans/2026-06-15-three-tier-architecture-design.md) — **3-tier re-architecture** (GUI / per-domain services / Redis-Memurai backbone)
- [`docs/plans/2026-06-15-three-tier-architecture-plan.md`](docs/plans/2026-06-15-three-tier-architecture-plan.md) — bite-sized TDD implementation plan for the above
- [`docs/plans/2026-06-14-nicegui-webgui-design.md`](docs/plans/2026-06-14-nicegui-webgui-design.md)
- [`docs/plans/2026-06-14-nicegui-webgui-plan.md`](docs/plans/2026-06-14-nicegui-webgui-plan.md)
- [`docs/plans/2026-08-14-sentiment-trend-ring-graphics-design.md`](docs/plans/2026-08-14-sentiment-trend-ring-graphics-design.md) — **`/sentiment` Day/Week/Month ring graphics** (four gauges → two concentric SVG rings; the Week structural horizon; the Signals tile stack)
- [`docs/plans/2026-08-14-sentiment-trend-ring-graphics-plan.md`](docs/plans/2026-08-14-sentiment-trend-ring-graphics-plan.md) — bite-sized TDD implementation plan for the above
- [`docs/plans/2026-08-15-gamma-plasma-palette-design.md`](docs/plans/2026-08-15-gamma-plasma-palette-design.md) — **Dealer Positioning plasma palette + wash** (GEX/Charm/DEX/Vanna + Term recoloured cyan/magenta; why the `plotBackgroundColor` ban was narrower than it read)
- [`docs/plans/2026-08-16-app-reference-guide-design.md`](docs/plans/2026-08-16-app-reference-guide-design.md) — **the Reference Guide** (a fourth manual; the per-page template, and why the audience level drives the plain-language + external-citation rules)
- [`docs/plans/2026-08-17-sector-heat-grid-design.md`](docs/plans/2026-08-17-sector-heat-grid-design.md) — **Sector & Industry heat grid** (magnitude-forward tiles; why the column scale is p90 and not the max)
- [`docs/plans/2026-08-17-sector-rotation-board-design.md`](docs/plans/2026-08-17-sector-rotation-board-design.md) — **Sector Rotation board** (diverging spread gauge, weight-proportional flow band, quadrant panels)
- [`docs/plans/2026-08-17-rrg-plot-design.md`](docs/plans/2026-08-17-rrg-plot-design.md) — **RRG hand-drawn plot** (marker area = S&P weight, smoothed 5-reading trails; why the domain is computed and `vector-effect` unusable)
- [`docs/plans/2026-08-17-momentum-guided-page-design.md`](docs/plans/2026-08-17-momentum-guided-page-design.md) — **Momentum guided page** (a numbered argument; leaderboard behind a toggle; the ragged `rank_history` trap)
- [`docs/plans/2026-10-03-market-data-store-design.md`](docs/plans/2026-10-03-market-data-store-design.md) — **the proxy's local market-data store** (what one day's calls were, what a store can and cannot remove, the collector's two tiers, what review changed)
- [`docs/plans/2026-10-03-market-data-store-plan.md`](docs/plans/2026-10-03-market-data-store-plan.md) — bite-sized TDD implementation plan for the above

## User-facing manuals

**Five** manuals under [`docs/manuals/`](docs/manuals/README.md), each authored once
in Markdown and built by `build_docs.py` into HTML + `.docx`. They are surfaced
in-app at **More → User Manuals** via `webgui/pages/manuals.py:MANUALS` — **a new
manual must be added in BOTH places** (`build_docs.py:MANUALS` to build it,
`pages/manuals.py:MANUALS` to serve it; the latter is also the path whitelist, so an
unlisted file is refused rather than served). Architecture diagrams are drawn in
`docs/manuals/diagrams/make_diagrams.py` and placed with
`{{diagram: <name> | Caption}}`; a diagram is a manual too, so a moved port,
process or flow is redrawn in the same commit.

| Manual | Answers |
|---|---|
| **User Guide** | *How do I do this?* — task-oriented operation |
| **Reference Guide** | *What is this tab for, and when do I open it?* — per-tab depth over a one-page orientation |
| **Technical Reference** | *Where does this number come from?* — formulas, weights, cadences |
| **API / Developer Reference** | *How do I integrate with this?* — contracts, bus, commands, proxy |
| **Options Glossary** | *What does this word mean?* — the vocabulary the other four assume |

⚠ **`webgui/page_help.py` is a manual too — and the most-read prose in the app** —
the per-page hover guides. It is the least likely thing to be touched when a feature
moves, so it rots first: the 2026-08-16 audit found it claiming a 5-minute paper
cycle that is hourly, a fixed $500 driver target that ratchets $250–$1,000, and
three flow-alert detectors where there are four. Treat it as documentation with a
test suite, not as code.
