"""Single source of truth for cross-app paths and service ports in the
Trading With Schwab monorepo. Apps prepend the repo root to sys.path and
import the constants they need from here."""
from pathlib import Path
import datetime as _dt
import sys
import tomllib
from zoneinfo import ZoneInfo as _ZoneInfo

REPO_ROOT       = Path(__file__).resolve().parent
SCHWAB_PROXY    = REPO_ROOT / "schwab-proxy"
OPTIONS_SCANNER = REPO_ROOT / "options-scanner"
SENTIMENT       = REPO_ROOT / "sentiment-dashboard"
TRADE_ANALYZER  = REPO_ROOT / "trade-analyzer"
SWING_MODEL        = TRADE_ANALYZER / "data" / "swing_model.json"
SWING_MODEL_REPORT = TRADE_ANALYZER / "data" / "swing_model_report.md"
PORTFOLIO_ANALYZER = REPO_ROOT / "portfolio-analyzer"
SHARED          = REPO_ROOT / "shared"
SHARED_DIR      = SHARED  # alias used by services importing shared-dir-relative files
WEBGUI          = REPO_ROOT / "webgui"

BRIDGE_PATH = SHARED / "sentiment_bridge.json"
APPSETTINGS = SHARED / "appsettings.json"
TOKENS      = SHARED / "tokens.json"
NOTIFICATIONS_CONFIG = SHARED / "notifications.json"
# Google Cloud service-account key for the trade idea's Calendar event
# (shared/notify/gcal.py). Gitignored; absent = the calendar step is a no-op.
GCAL_SERVICE_ACCOUNT = SHARED / "google_calendar_sa.json"

# App styling config (webgui theme) — edit + restart the webgui to restyle the
# app without touching code. Missing file/keys fall back to the built-in
# dark-navy defaults in webgui/pages/options/theme.py.
THEME_TOML = REPO_ROOT / "config" / "theme.toml"

# Options-flow alert thresholds (crossover + unusual-activity spike). Edit +
# restart options_svc to tune. Missing file/keys fall back to the built-in
# defaults in services/options_svc/flow_alerts.py.
FLOW_ALERTS_TOML = REPO_ROOT / "config" / "flow_alerts.toml"

# Per-category push-notification channel switches (Discord / Telegram, plus the
# trade idea's Google Calendar event). Written by Settings -> General as a
# config/local override; read at send time by shared/notify/switches.py, so a
# switch applies on the next send with no restart.
NOTIFY_TOML = REPO_ROOT / "config" / "notify.toml"

# Market session windows + the extended-hours activation date. Read by
# shared/market_calendar.py (mtime-cached). Edit + restart the affected service
# to change a window.
SESSIONS_TOML = REPO_ROOT / "config" / "sessions.toml"

# The two paper books' per-trade loss caps: the automatic Account's (which also
# sizes the scanner's width search) and the Paper Ledger's (what the Paper button
# books into). Read by shared/paper_limits.py through options-scanner/
# config_paper.py. Edit + restart options_svc.
PAPER_TOML = REPO_ROOT / "config" / "paper.toml"

# Approving a sign-in from the phone (webgui/login_push.py): the ntfy server,
# how long an approval waits, how many may wait at once.
LOGIN_PUSH_TOML = REPO_ROOT / "config" / "login_push.toml"

# Net Premium & Flow (webgui/pages/options/net_prem_config.py): how many symbols
# are plotted, how the spotlight chooses, how long a replay takes.
NET_PREMIUM_TOML = REPO_ROOT / "config" / "net_premium.toml"

# The momentum cascade's GICS sub-industry baskets and the Bull / Bear Map's live
# quote batching. Read by services/sentiment_svc/momentum_config.py. Edit +
# restart sentiment_svc.
MOMENTUM_TOML = REPO_ROOT / "config" / "momentum.toml"

# The live sentiment composite's input checks: when an advance / decline count
# or a VIX1D / VIX9D print is too thin or too old to score. Read by
# sentiment-dashboard/composite_config.py on every composite refresh (no restart).
SENTIMENT_TOML = REPO_ROOT / "config" / "sentiment.toml"

# Trade-management stop/target rules (take-profit fraction, stop multiple, delta
# drift + hard ceiling, cut-DTE, the trail ladders). Read by shared/trade_mgmt.py,
# which BOTH options-scanner/signal_recommender.py (the auto-manage cycle) and
# services/options_svc/rescue.py (the at-risk detector) use, so the two cannot
# drift apart. Edit + restart options_svc.
TRADE_MGMT_TOML = REPO_ROOT / "config" / "trade_mgmt.toml"

# Scanner selection floors - IV-rank minimums, per-VIX-regime credit floors,
# directional delta band, score cutoffs. These are the knobs that decide whether a
# signal fires at all (and the documented reason index names rarely do). Read by
# shared/scanner_config.py. Edit + restart options_svc.
SCANNER_TOML = REPO_ROOT / "config" / "scanner.toml"

# The traded symbol universe: what GEX collection polls, the Net-Prem display
# groups, and the BIG10 basket. Read by shared/symbols.py from all three tiers -
# the same lists were previously duplicated in four modules and held together only
# by tests. Adding a symbol has a real Schwab API-budget cost; see the file.
SYMBOLS_TOML = REPO_ROOT / "config" / "symbols.toml"

# Symbol -> GICS sector, behind the paper engine's SECTOR concentration cap (gap
# assessment B4). Read by shared/sectors.py. A file rather than a derivation
# because nothing in this repo can derive it: the sector workbook that already
# existed covered 48 of 80 watchlist names and missed every semiconductor, so a
# cap keyed on it would have policed a third of the book while reading as
# protection. Edit + restart options_svc.
SECTORS_TOML = REPO_ROOT / "config" / "sectors.toml"

# The public Strategy Finder: the pinned scan filters, the per-symbol reuse and
# dedup windows, the daily scan budget. Read by shared/public_scan.py from both
# options_svc (the worker) and the public live process. Edit + restart both.
FINDER_PUBLIC_TOML = REPO_ROOT / "config" / "finder_public.toml"
# The public Gamma page's hot set (visitor-picked symbols kept live). Read by
# shared/public_gamma.py from both options_svc (the worker) and the public site.
GAMMA_PUBLIC_TOML = REPO_ROOT / "config" / "gamma_public.toml"
# Deep Dive and AI Query on the public Symbol page: the reuse window, the daily
# run budget, the per-visitor limit. Read by shared/public_reports.py from both
# trade_svc (the worker) and the public site.
REPORTS_PUBLIC_TOML = REPO_ROOT / "config" / "reports_public.toml"

# The Dealer Positioning heatmap's controls: which strikes it marks and how its
# colour scale is set. Read by shared/gamma_heat_config.py.
GAMMA_HEAT_TOML = REPO_ROOT / "config" / "gamma_heat.toml"

FEED_TOML = REPO_ROOT / "config" / "feed.toml"

# The Symbol Snapshot page (/symbol, public /ticker): which held symbols get a
# tile, when the stored figures refresh, how often a board asks for new figures.
# Read by shared/symbol_snapshot_config.py.
SYMBOL_SNAPSHOT_TOML = REPO_ROOT / "config" / "symbol_snapshot.toml"

# The Gamma Archive: what is kept of each session past the 5-session purge. Read
# by options-scanner/gex_archive.py.
GEX_ARCHIVE_TOML = REPO_ROOT / "config" / "gex_archive.toml"

# The nightly backup's offsite compression. Read by tools/backup_local.py.
BACKUP_TOML = REPO_ROOT / "config" / "backup.toml"

# The warm standby: the sync schedule, the two boxes and the neighbour apps
# copied with them. Read by shared/standby_config.py.
STANDBY_TOML = REPO_ROOT / "config" / "standby.toml"

# Which box this is (name, role, taking_over). MACHINE-LOCAL, never in the repo:
# the same checkout runs on both boxes. Read/written by shared/standby_config.py.
BOX_IDENTITY = Path.home() / ".config" / "neuralstrike" / "box.toml"

# The Social Cards (blog and idea preview images): sizes, line limits, the first
# day cards are listed. Read by shared/social_cards.py.
SOCIAL_CARDS_TOML = REPO_ROOT / "config" / "social_cards.toml"

# Facebook and Instagram posting (shared/notify/meta_post.py): Graph version,
# caps, hashtags and caption wording. Read by shared/meta_text.py. The
# credentials live in shared/notifications.json's `meta` block, never here.
META_POST_TOML = REPO_ROOT / "config" / "meta_post.toml"

# Model Health: how the app's stated chances are scored each night. Read by
# shared/model_health_config.py. Its report lands under MODEL_HEALTH_DIR.
MODEL_HEALTH_TOML = REPO_ROOT / "config" / "model_health.toml"
MODEL_HEALTH_DIR = REPO_ROOT / "services" / "options_svc" / "data" / "model_health"

# Opening Scalp: its tunables (shared/scalp_config.py) and its bar / chain store.
SCALP_TOML = REPO_ROOT / "config" / "scalp.toml"
SCALP_DB = REPO_ROOT / "services" / "options_svc" / "data" / "scalp.db"
# Live-order tickets (live_order_store.py): never DB_EXCLUDE, it is the journal
# of every order sent to the Schwab account.
LIVE_ORDERS_DB = REPO_ROOT / "services" / "options_svc" / "data" / "live_orders.db"

# The public Rescue form: its budgets, reuse windows and per-visitor limits.
# Read by shared/public_rescue.py from both options_svc (the worker) and the
# public live process. Edit + restart both.
RESCUE_PUBLIC_TOML = REPO_ROOT / "config" / "rescue_public.toml"

# The public Calculator and Simulator: their reuse windows, caps and per-visitor
# limits. Read by shared/public_tools.py from both options_svc (the worker) and
# the public live process. Edit + restart both.
TOOLS_PUBLIC_TOML = REPO_ROOT / "config" / "tools_public.toml"

# The public edge (Caddy): the rate limit on live.neuralstrike.co. Read by
# deploy/caddy/generate_caddyfile.py only; a change needs the Caddyfile
# regenerated and Caddy reloaded, as root.
EDGE_TOML = REPO_ROOT / "config" / "edge.toml"
# The site Blog: whether the site is written, the size and count limits on a
# draft, and the typeface copy. Read by shared/blog_inbox.py from blog_svc (the
# worker) and the private app, through accessors that re-read the file each
# time they are called. Edit + restart blog_svc; the private app needs none.
BLOG_TOML = REPO_ROOT / "config" / "blog.toml"
# The swing model refit's ship gate (trade-analyzer/fit_swing_model.py).
SWING_MODEL_TOML = REPO_ROOT / "config" / "swing_model.toml"
# The pattern, regime and trend research pipeline
# (trade-analyzer/research/patterns): its settings, and the folder its snapshots,
# ledgers, reports and trial log go in. Research only; no service reads either.
PATTERN_LAB_TOML = REPO_ROOT / "config" / "pattern_lab.toml"
PATTERN_SETTINGS_DIR = REPO_ROOT / "config" / "patterns"
PATTERN_LAB_DATA = TRADE_ANALYZER / "data" / "research" / "patterns"
# The listed-stocks classification file and its weekly popularity re-rank
# (tools/rank_listed_stocks.py). The CSV is a hand-curated roster: the tool
# rewrites only its own rank columns.
LISTED_STOCKS_CSV = OPTIONS_SCANNER / "data" / "us_listed_stocks_classification.csv"
LISTED_STOCKS_TOML = REPO_ROOT / "config" / "listed_stocks.toml"
# The proxy's local market-data store and the collector cadence built on it.
MARKETDATA_TOML = REPO_ROOT / "config" / "marketdata.toml"
# Which market-data feed (Schwab or tastytrade) serves which symbol.
FEEDS_TOML = REPO_ROOT / "config" / "feeds.toml"
MARKET_READ_TOML = REPO_ROOT / "config" / "market_read.toml"
# The Macro Board's ETF hover card: each fund's top holdings
# (shared/etf_holdings_config.py). Read by market_svc on every refresh.
ETF_HOLDINGS_TOML = REPO_ROOT / "config" / "etf_holdings.toml"
NEW_HIGHS_TOML = REPO_ROOT / "config" / "new_highs.toml"
MARKET_CHARTS_TOML = REPO_ROOT / "config" / "market_charts.toml"
# The overnight reading (shared/overnight_config.py, market_svc/overnight.py).
OVERNIGHT_TOML = REPO_ROOT / "config" / "overnight.toml"
# The Portfolio page (shared/portfolio_config.py): which accounts Holdings
# shows last. Read by portfolio_svc on every account fetch.
PORTFOLIO_TOML = REPO_ROOT / "config" / "portfolio.toml"
# The daily breadth history (shared/breadth_history.py, written by market_svc's
# breadth_daily and tools/breadth_backfill.py). Kept forever and in the nightly
# backup. Design: docs/plans/2026-11-27-market-cycle-design.md.
BREADTH_TOML = REPO_ROOT / "config" / "breadth.toml"
BREADTH_DB = SHARED / "data" / "breadth.db"
SERVICES_TOML = REPO_ROOT / "config" / "services.toml"
# The Trade detail panel's "Copy ThinkorSwim order" bracket percentages
# (webgui/pages/options/tos_order.py). Read on each click; no restart.
TOS_ORDER_TOML = REPO_ROOT / "config" / "tos_order.toml"
# Live orders to the Schwab account (shared/live_orders_config.py). Phase 0:
# preview only. Read by the proxy on every request; no restart.
LIVE_ORDERS_TOML = REPO_ROOT / "config" / "live_orders.toml"

# History of Gamma Analyze briefings (the 4×/day Auto briefings + ad-hoc/manual runs).
# Stores the STRUCTURED analysis payload (the source of truth) per (date, slot); the
# HTML report is regenerated on demand from it. Written by options_svc; read by the
# gamma_briefing_report.py utility. One row per (CT date, slot).
GAMMA_BRIEFING_DB = OPTIONS_SCANNER / "data" / "gamma_briefings.db"

# Every hourly trade-idea card options_svc posts, kept as <day>/trade-idea-*.png
# plus a .txt caption, for posting to social media by hand. The workstation's
# "NeuralStrike social pull" task copies them into D:\NeuralStrike Reports.
# Gitignored with the rest of options-scanner/data/.
TRADE_IDEAS_DIR = OPTIONS_SCANNER / "data" / "trade_ideas"
# The raw chain store: one SQLite file per session of every chain the one-minute
# collection fetched (shared/raw_store.py). ~1 GB a session; gitignored and
# never backed up (tools/backup_local.db_paths skips it).
RAW_DIR = REPO_ROOT / "services" / "feed_svc" / "data" / "raw"
# The two operator switches options_svc keeps (auto-close, the manual book's
# break-even lifecycle), on disk so a Redis flush cannot put them back to default.
OPTIONS_TOGGLES = OPTIONS_SCANNER / "data" / "operator_toggles.json"
# Every X post attempt (posted / dry run / refused / failed), one JSON line each.
X_POSTS_LOG = OPTIONS_SCANNER / "data" / "x_posts.jsonl"
# Every Facebook / Instagram post attempt, one JSON line each (meta_post.py).
META_POSTS_LOG = OPTIONS_SCANNER / "data" / "meta_posts.jsonl"

# Intraday 2-min sentiment + trend series for the /sentiment "Daily Sentiment &
# Trend" graphs. Rolling last 5 trading days; written by sentiment_svc each refresh.
SENTIMENT_INTRADAY_DB = SENTIMENT / "data" / "sentiment_intraday.db"

# Daily cap-weighted cross-sector Put/Call ratio for the 5-trading-day
# options-flow-direction delta. One row per LOCAL calendar date; written by
# sentiment_svc each RTH refresh.
SECTOR_PCR_HISTORY_DB = SENTIMENT / "data" / "sector_pcr.db"

# Daily bars + scored momentum levels for the Momentum Cascade. max_date() on the
# bars table drives the nightly delta fetch; the scores table is what the webgui
# page reads, so the page never calls the proxy. Written by sentiment_svc nightly.
MOMENTUM_DB = SENTIMENT / "data" / "momentum.db"

# Daily committed market-state (the five-state classifier's RTH output) recorded
# for later validation/backtesting. One row per LOCAL calendar date (today's row
# REPLACE-updates each RTH recompute); written by sentiment_svc.
MARKET_STATE_HISTORY_DB = SENTIMENT / "data" / "market_state.db"

# Offline five-state-classifier validation study outputs (markdown report + JSON
# artifact) written by sentiment-dashboard/validate_market_state.py. Run manually;
# sentiment-dashboard/data/ is gitignored, mirroring SWING_MODEL_REPORT.
MARKET_STATE_VALIDATION_REPORT = SENTIMENT / "data" / "market_state_validation.md"
MARKET_STATE_VALIDATION_JSON   = SENTIMENT / "data" / "market_state_validation.json"

# Trade-service on-disk stores. All three are FORWARD-ACCRUING: none can be
# backfilled, because each records something the source does not serve as
# history. They are worth starting long before their readers exist, since they
# pay in calendar time rather than effort. services/trade_svc/data/ is
# gitignored (generated).
TRADE_SVC_DATA = REPO_ROOT / "services" / "trade_svc" / "data"

# EquityDeepDive IV/RV history. Schwab serves no IV history, so IV rank
# accumulates forward from the first run; each on-demand Deep Dive records a
# snapshot. On-demand only (no scheduled job yet).
IV_HISTORY_DB = TRADE_SVC_DATA / "iv_history.db"

# The Trade Analyzer's two stores, kept as the RECORD of its swing model: what
# it said per symbol per day with the realized returns beside it, and its own
# paper book. Nothing writes them since the Trade Analyzer was removed on
# 2026-12-28; the files stay on disk and in the nightly backup.
REC_JOURNAL_DB = TRADE_SVC_DATA / "rec_journal.db"
MODEL_BOOK_DB = TRADE_SVC_DATA / "model_book.db"

# Point-in-time fundamentals. Live-parsed ratios describe TODAY, so validating
# the Investor verdict against forward returns is impossible without a store
# that remembers what each field read on the day it was read.
FUNDAMENTALS_HISTORY_DB = TRADE_SVC_DATA / "fundamentals_history.db"

# FINRA's bi-monthly short-interest cycles. Schwab ships both short-interest
# fields as a 0.0 sentinel for every symbol, so the short side's squeeze gate
# needs the regulatory filing itself; the float denominator still comes from
# Schwab (``marketCapFloat``, which is float in SHARES despite the name).
SHORT_INTEREST_DB = TRADE_SVC_DATA / "short_interest.db"

# Forward earnings dates (Alpha Vantage). Schwab carries none, and no official
# source exists — 8-K Item 2.02 is retrospective and no exchange publishes a
# forward calendar — so this is a vendor product by necessity.
EARNINGS_CALENDAR_DB = TRADE_SVC_DATA / "earnings_calendar.db"

# Forward ex-dividend dates, beside the earnings calendar and shaped like it
# (``shared/dividends.py`` holds the store and its read path).
DIVIDENDS_DB = TRADE_SVC_DATA / "dividends.db"

# The Symbol Snapshot's slow figures: company profile, yearly financials and
# price performance per held symbol, refreshed once a day by trade_svc so a
# board opens without a Schwab call. Kept in the nightly backup.
SYMBOL_PROFILE_DB = TRADE_SVC_DATA / "symbol_profile.db"

# news_svc: the public-feed collector's own store (gitignored data/).
NEWS_SVC_DATA = REPO_ROOT / "services" / "news_svc" / "data"
NEWS_DB = NEWS_SVC_DATA / "news.db"

# blog_svc: the site Blog's drafts and entries (gitignored data/). The folder
# also holds the cleaned drafts waiting for the operator (staging/), which
# nothing serves but the private preview; what the PUBLIC site serves is written
# under SITE_ROOT / "blog" and nowhere in here.
BLOG_DATA = REPO_ROOT / "services" / "blog_svc" / "data"
BLOG_DB = BLOG_DATA / "blog.db"

# xfeed_svc: the X accounts feed's own store (gitignored data/).
XFEED_SVC_DATA = REPO_ROOT / "services" / "xfeed_svc" / "data"
XFEED_DB = XFEED_SVC_DATA / "xfeed.db"

# ------------------------------------------------------------------ environment
# Which environment this CHECKOUT is (dev or prod), and the behavior flags that
# follow from it. Resolution lives here rather than in a new module because this
# file already parses config TOML and is imported by ~40 others — adding a module
# in front of it would create an import-order hazard for no gain.
#
# Design: docs/plans/2026-08-08-dev-prod-environments-design.md

_ENV_DEFAULTS = {
    "port_offset": 0,
    "proxy_port": None,        # None -> port_offset applies to ports.toml's proxy
    # WHERE this checkout reaches the proxy. Loopback in both profiles, so a
    # co-located dev behaves exactly as before. Overridable machine-locally from
    # env.local.toml (like peer_root) for the case the two checkouts are on
    # DIFFERENT HOSTS -- the migration's parallel-run week, where a VPS shadow
    # borrows the Windows box's proxy over Tailscale.
    # It moves PROXY_URL and nothing else: SERVICE_URLS / NICEGUI_URL /
    # MEMURAI_URL stay on loopback because each host runs its own.
    "proxy_host": "127.0.0.1",
    "redis_db": 0,
    "owns_proxy": True,
    "allow_claude": True,
    "allow_notifications": True,
    "schedulers": True,
}


def _load_env_local(root, *, warn=True):
    """The gitignored ``config/env.local.toml`` as a mapping. NEVER raises.

    Missing, unreadable or malformed all give ``{}`` — see ``_read_env_marker``
    for why failing safe beats reporting.

    ``warn=False`` exists because this file is read TWICE at import: once for the
    environment identity and once for the public hostnames. A malformed marker
    must announce itself, but only once; a doubled warning reads as two problems.
    """
    path = root / "config" / "env.local.toml"
    if not path.exists():
        return {}
    try:
        return tomllib.loads(path.read_text(encoding="utf-8-sig"))
    except Exception as exc:  # noqa: BLE001 — bad TOML, encoding, permissions.
        if warn:
            print(f"repo_paths: {path} exists but could not be read ({exc}); "
                  f"resolving to prod", file=sys.stderr)
        return {}


def _read_env_marker(root):
    """``(name, peer_root, proxy_host)`` from gitignored ``config/env.local.toml``.

    NEVER raises. A missing, unreadable or malformed marker resolves to
    ``("prod", None, None)`` — the behavior this repo had before environments
    existed.
    Failing safe matters more than reporting the error: a half-applied profile on
    a live trading stack is worse than no profile.

    A marker that EXISTS but will not parse is different from one that is absent:
    it is positive evidence someone meant to select a non-default environment, so
    it warns on stderr (which the launchers already capture to logs/<name>.err.log)
    before falling back. Two ways to get there are easy and silent otherwise:
    PowerShell's ``>`` writes UTF-8 *with BOM*, and a Windows path typed the
    natural way (``peer_root = "D:\\WebGUI Trading Prod"``) is an invalid ``\\W``
    escape that discards the WHOLE document, ``name`` included. ``utf-8-sig``
    handles the first; the warning surfaces the second. See
    config/env.local.example.toml, which sidesteps the escape by construction.
    """
    raw = _load_env_local(root)
    if not raw:
        return "prod", None, None
    name = str(raw.get("name") or "prod").strip().lower() or "prod"
    peer = raw.get("peer_root") or None
    host = raw.get("proxy_host") or None
    return name, (Path(str(peer)) if peer else None), (str(host) if host else None)


def _resolve_env(root, under_pytest=None):
    """``(name, flags, peer_root)`` for a checkout root. Never raises.

    Takes ``root`` explicitly so it is unit-testable against a tmp_path — this
    module is imported long before any test runs, so reloading it is not a
    workable alternative.

    ``under_pytest`` defaults to detecting pytest. It is a parameter rather than
    a bare ``sys.modules`` check inside the body so BOTH branches are testable
    against a tmp_path — including the one that matters most, that a dev marker
    still yields prod ports under pytest.

    Downstream tests come in two shapes: patch a FLAG with
    ``monkeypatch.setitem(repo_paths.ENV_FLAGS, "schedulers", True)`` (safe — the
    dict is a fresh ``dict(_ENV_DEFAULTS)`` copy, so it never aliases the defaults,
    and every value is an immutable scalar), but patch a by-value export like
    ``OWNS_PROXY`` with ``monkeypatch.setattr`` **on the module that consumed it**,
    since ``from repo_paths import OWNS_PROXY`` binds a copy.
    """
    name, peer, local_host = _read_env_marker(root)
    try:
        profiles = tomllib.loads(
            (root / "config" / "environments.toml").read_text(encoding="utf-8-sig"))
    except Exception:  # noqa: BLE001 — missing file, bad TOML, encoding.
        profiles = {}
    if name not in profiles:
        name = "prod"
    flags = dict(_ENV_DEFAULTS)
    over = profiles.get(name)
    if isinstance(over, dict):
        flags.update(over)
    # A machine-local marker outranks the tracked profile, same precedence
    # peer_root already has: the profile says what this ENVIRONMENT is, the
    # marker says where this MACHINE sits.
    if local_host:
        flags["proxy_host"] = local_host
    # Under pytest the process PRESENTS AS PROD regardless of the marker — the
    # ports, the Redis DB index, proxy ownership, AND the environment's identity.
    # Tests are hermetic (the bus is already fakeredis), so these are inert
    # constants, and forcing them is what lets the existing suites pass unchanged
    # inside a dev checkout: tests/test_repo_paths_ports.py asserts the literal
    # 8210-8214 and a MEMURAI_URL ending "/0". `owns_proxy` belongs to that
    # topology even though it is not a port — it says WHOSE the port is, and a
    # consumer that branches on it (tools/stop_all.py drops the proxy from its
    # kill list) would otherwise behave one way under a dev checkout's tests and
    # another under prod's, which is the divergence this whole branch exists to
    # rule out. `name` is pinned for exactly the same reason, one level up: it
    # drives IS_DEV, so an unpinned name leaves every `if IS_DEV:` branch
    # checkout-dependent — found the hard way, when webgui/pages/status.py began
    # withholding the Redis restart in dev and its "every card is restartable"
    # test would have failed only inside a dev checkout. Pinning it here means an
    # IS_DEV consumer needs no special handling; a test that wants the dev branch
    # monkeypatches IS_DEV on the module that consumed it, as with OWNS_PROXY.
    # The profile lookup above is deliberately left alone — every flag is
    # explicitly overridden below, so where they came from no longer matters.
    # Every suppression is forced ON so no test can reach Anthropic or a
    # notification channel.
    if under_pytest is None:
        under_pytest = "pytest" in sys.modules
    if under_pytest:
        name = "prod"
        flags.update(port_offset=0, proxy_port=None, redis_db=0, owns_proxy=True,
                     proxy_host="127.0.0.1",
                     allow_claude=False, allow_notifications=False,
                     schedulers=False)
    return name, flags, peer


# ENV_FLAGS, not ENV: ENV_NAME is the string, so a bare `repo_paths.ENV` at a call
# site invites `if ENV == "dev"` (silently always False) or `if ENV:` (always True).
ENV_NAME, ENV_FLAGS, PEER_ROOT = _resolve_env(REPO_ROOT)
IS_DEV = ENV_NAME == "dev"

# The public website runs as a SYSTEM unit under a user of its own once the
# owner has installed it (audit SE-09, docs/plans/2026-12-06-public-site-own-
# user-design.md). Its presence in /etc is the switch: the unit generator, the
# promote, and the restart buttons ask ``live_is_system_unit``.
SYSTEMD_SYSTEM_DIR = Path("/etc/systemd/system")
LIVE_SYSTEM_UNIT = SYSTEMD_SYSTEM_DIR / f"trading-{ENV_NAME}-webgui_live.service"


def live_is_system_unit() -> bool:
    """True when the public website's system unit is installed on this box."""
    try:
        return LIVE_SYSTEM_UNIT.is_file()
    except OSError:
        return False
OWNS_PROXY = bool(ENV_FLAGS.get("owns_proxy", True))

_ports = tomllib.loads(
    (REPO_ROOT / "config" / "ports.toml").read_text(encoding="utf-8-sig"))


def _derive_ports(ports: dict, flags: dict) -> dict:
    """Apply an environment profile to the base port table. PURE.

    ``port_offset`` shifts the ports this repo OWNS (the six services and both
    webgui processes — the app and the public live screens). The **Memurai
    port** is deliberately left alone: both environments share one Redis server
    and are separated by logical DB index instead, so there is no second service
    to install or monitor.

    ``proxy_port`` overrides the offset entirely, which is how dev borrows prod's
    proxy on :8100 rather than holding a second copy of the one rotating Schwab
    OAuth refresh token.

    Returns bare numbers, ``redis_db`` among them — the URLs are assembled at the
    constants block below, and the snapshot tooling wants the DB index as an int
    rather than something to parse back out of a URL.

    The ``int()`` coercions are deliberately unguarded: a non-numeric value in
    config/environments.toml must fail loudly at import, because the plausible
    fallback is worse — a malformed ``redis_db`` quietly becoming 0 would point a
    dev checkout at prod's live cache. tests/test_env_profile.py type-checks the
    shipped profiles so that crash cannot reach a running stack.
    """
    off = int(flags.get("port_offset") or 0)
    override = flags.get("proxy_port")
    proxy = int(override) if override else int(ports["proxy"]) + off
    return {
        "proxy_port": proxy,
        "nicegui_port": int(ports["nicegui"]) + off,
        "nicegui_live_port": int(ports["nicegui_live"]) + off,
        "service_ports": {k: int(v) + off for k, v in ports["services"].items()},
        "memurai_port": int(ports["memurai"]),
        "redis_db": int(flags.get("redis_db") or 0),
    }


_derived = _derive_ports(_ports, ENV_FLAGS)

PROXY_PORT       = _derived["proxy_port"]
PROXY_HOST       = str(ENV_FLAGS.get("proxy_host") or "127.0.0.1")
PROXY_URL        = f"http://{PROXY_HOST}:{PROXY_PORT}"
NICEGUI_PORT     = _derived["nicegui_port"]
NICEGUI_URL      = f"http://127.0.0.1:{NICEGUI_PORT}"
NICEGUI_LIVE_PORT = _derived["nicegui_live_port"]
NICEGUI_LIVE_URL  = f"http://127.0.0.1:{NICEGUI_LIVE_PORT}"
MEMURAI_PORT  = _derived["memurai_port"]
# The logical Redis DB index this environment owns. Exported as an int rather
# than left for callers to parse back out of MEMURAI_URL or re-coerce from
# ENV_FLAGS: tools/snapshot_from_prod.py compares it against PROD's index before
# it FLUSHDBs, and that comparison must not hinge on a string that might be "1"
# in one place and 1 in another. Already int()-coerced by _derive_ports.
REDIS_DB      = _derived["redis_db"]
MEMURAI_URL   = f"redis://127.0.0.1:{MEMURAI_PORT}/{REDIS_DB}"
SERVICE_PORTS = dict(_derived["service_ports"])
SERVICE_URLS  = {k: f"http://127.0.0.1:{v}" for k, v in SERVICE_PORTS.items()}

# ── the public edge: two hostnames, two ORIGINS ──────────────────────────────
# `deploy/caddy/generate_caddyfile.py` derives the whole edge config from these,
# for the same reason the systemd units derive theirs from the ports above.
#
# SITE_HOST carries a static one-pager with third-party links; APP_HOST carries
# the web GUI behind the login. They are separate ORIGINS and not separate paths
# on one host deliberately: the public page hosts other people's embeds, and
# sharing an origin would put a compromised widget inside the app's cookie scope.
#
# Machine-local like `peer_root` and `proxy_host`, and for the same reason — the
# domain is a property of the box that answers on :443, not of which environment
# a checkout is. The default is this project's own domain so a checkout with no
# marker still renders something inspectable; the generator refuses to run
# outside prod, so a wrong default cannot reach a live edge.
#
# A SECOND read of the same marker. warn=False because _resolve_env's read above
# has already reported a malformed file, once — a doubled warning reads as two
# problems.
_env_local = _load_env_local(REPO_ROOT, warn=False)
SITE_HOST = str(_env_local.get("site_host") or "neuralstrike.co").strip().lower()
APP_HOST  = str(_env_local.get("app_host") or f"app.{SITE_HOST}").strip().lower()

# The public read-only origin. Sibling of APP_HOST, and deliberately NOT a path
# under it: the app is behind a login and the live screens are not, so they are
# separated by ORIGIN rather than by a path filter someone has to get right.
LIVE_HOST = str(_env_local.get("live_host") or f"live.{SITE_HOST}").strip().lower()

# The Chief of Staff host: cos-hub (the phone app's sync) and X News Feed, two
# services from OTHER repos on this box. This repo owns no code behind it, only
# its block in the one Caddyfile there is: the generator rewrites the whole
# file, so a host it does not know is a host `--install` deletes (2026-11-18).
COS_HOST = str(_env_local.get("cos_host") or f"cos.{SITE_HOST}").strip().lower()


def _public_proxy_url(raw, proxy_url):
    """The proxy's address as a BROWSER reaches it, or ``proxy_url``. Never raises.

    ``PROXY_URL`` is where this PROCESS reaches the proxy — loopback on the VPS.
    A link a human clicks (the Status page's Authorize button) opens in the
    viewer's browser, where 127.0.0.1 is the viewer's own device, so it needs the
    address the proxy is published at: the ``tailscale serve`` URL. Anything that
    is not an http(s) URL falls back rather than rendering a dead link.
    """
    value = raw.get("proxy_public_url")
    if not isinstance(value, str):
        return proxy_url
    value = value.strip().rstrip("/")
    if not value.lower().startswith(("http://", "https://")):
        return proxy_url
    return value


# Machine-local like proxy_host — the tailnet name is a property of the box.
# Pinned to PROXY_URL under pytest so a marker cannot change what a suite sees.
PROXY_PUBLIC_URL = (PROXY_URL if "pytest" in sys.modules
                    else _public_proxy_url(_env_local, PROXY_URL))

# ⚠ WHAT THE PUBLIC FILE SERVER IS ROOTED AT, and the single most damaging value
# in this file to get wrong. One level up publishes shared/tokens.json,
# shared/appsettings.json, shared/webgui_auth.json and config/env.local.toml to
# the internet — and the site would look perfect while it happened, with nothing
# to alert anyone. Nothing but site assets belongs under it; a test in
# deploy/caddy/tests/ fails on anything else that lands there.
SITE_ROOT = REPO_ROOT / "deploy" / "site"


# ── the clock this whole codebase assumes ────────────────────────────────────
# A TZ-NAIVE datetime in this project means CENTRAL time. That is not a
# convention anyone can opt out of: 95 naive `datetime.now()` / `date.today()`
# calls in non-test code depend on it, and `options_calculator` settles option
# expiries against it.
#
# On Windows it held because the box was set to CT, and NOTHING enforced it. On
# a Linux host it is one command to get right and one omission to get wrong --
# and getting it wrong is SILENT. Every session window, roll-date and expiry
# calculation shifts five or six hours, and each one degrades to a plausible
# number rather than an error. Containers default to UTC, which is why this
# guard exists at all.
#
# Same zone string the pricing code already uses; deliberately not a second
# spelling that could drift.
NAIVE_WALLCLOCK_TZ = "America/Chicago"


def _fmt_offset(td):
    """A UTC offset as ``UTC-05:00``.

    ``str(timedelta(hours=-5))`` renders ``-1 day, 19:00:00``, which is correct
    and useless in an error message whose entire job is to tell an operator
    which way the clock is wrong.
    """
    if td is None:
        return "unknown"
    total = int(td.total_seconds())
    sign = "-" if total < 0 else "+"
    total = abs(total)
    return f"UTC{sign}{total // 3600:02d}:{total % 3600 // 60:02d}"


def _is_central(local_utcoffset, when):
    """True when `local_utcoffset` is Central's offset AT THE INSTANT `when`.

    Compares OFFSETS, not zone names -- an OS may spell the zone differently
    (``US/Central``, ``CST6CDT``) while keeping the same clock, and that is fine.
    Comparing at a given instant is what makes it DST-correct: -5 is Central in
    August and wrong in December.
    """
    return local_utcoffset == when.astimezone(_ZoneInfo(NAIVE_WALLCLOCK_TZ)).utcoffset()


def assert_central_time(*, _force=False):
    """Refuse to start on a host whose clock is not Central. Returns None.

    ⚠ Inert under pytest, keyed on ``"pytest" in sys.modules`` and NOT on
    ``PYTEST_CURRENT_TEST``. Measured 2026-08-29: that env var does not exist at
    import/collection time and appears only once a test is RUNNING -- and this
    module is imported at COLLECTION, by conftest and by ~40 others. Keying on
    it would leave the guard live during collection, so a CI runner or a laptop
    on another zone could not collect the suite at all.
    """
    if not _force and "pytest" in sys.modules:
        return None
    now = _dt.datetime.now(_dt.timezone.utc)
    local = now.astimezone().utcoffset()
    if _is_central(local, now):
        return None
    want = now.astimezone(_ZoneInfo(NAIVE_WALLCLOCK_TZ)).utcoffset()
    raise RuntimeError(f"""refusing to start: this host's clock is not {NAIVE_WALLCLOCK_TZ}.
  local UTC offset  : {_fmt_offset(local)}
  {NAIVE_WALLCLOCK_TZ} is : {_fmt_offset(want)}
A tz-naive datetime in this codebase MEANS Central; on the wrong clock every
session window, roll-date and expiry silently shifts hours.
Fix it with:  sudo timedatectl set-timezone America/Chicago""")


assert_central_time()
