"""Options service rescan handler (Tier-2 → Tier-3 write path).

The service-side analog of ``webgui/pages/options/scanner.py``'s scan call.
Instead of holding the result in an in-process page state, it computes via
``compute.run_scan`` (a dict), projects it onto the ``ScanResult`` contract as a
validation gate (so gross shape drift raises loudly BEFORE caching), writes the
full validated payload into the Redis bus (Tier 3) under ONE cache key, and
publishes a change event for the GUI to react to.

Single cache view (``cache:options:scan``): a single scan produces BOTH the
0-DTE and swing signal lists, so one cache view holds the whole result. The
GUI's two tabs (0-DTE / Swing) both read from it — there is no scan/swing split.

Kept synchronous: the scaffold's consumer loop handles sync handlers.
"""
import base64
import binascii
import datetime as _dt
import logging
import math
import threading
import time

from services.options_svc import alert_log
from services.options_svc import compute
# Symbol Dossier (design 2026-09-17): one ticker's on-demand fetch.
from services.options_svc import dossier
from services.options_svc import exit_levels
from services.options_svc import gain_moves
from services.options_svc import flow_alerts
from services.options_svc import flow_sides_tick
from services.options_svc import gamma_public
from services.options_svc import gamma_terrain
# HIRO-model hedging flow rules (design 2026-10-01). Pure, stdlib only.
from services.options_svc import hiro
from services.options_svc import push_notify
# Rate my trade (design 2026-09-16): the Calculator's legs graded by the
# Strategy Finder's own scorer.
from services.options_svc import rate_trade
# The rescue menu's own vocabulary: what a candidate IS, for rescue_apply.
from services.options_svc import model_health
from services.options_svc import rescue
from services.options_svc import scalp_call
from services.options_svc import scalp_intraday_call
from services.options_svc import scalp_prob_fit
from services.options_svc import tracked
from services.options_svc import trade_review
# X (design 2026-09-22): the image card posted with each market report.
from services.options_svc import report_card
from services.options_svc import report_pictures
import os
import json as _json
from repo_paths import OPTIONS_TOGGLES as _OPTIONS_TOGGLES  # noqa: E402
from shared import service_limits as _service_limits  # noqa: E402
from shared import market_calendar as mc
from shared import portfolio_config
from shared import public_gamma
from shared import x_text
from shared.notify import meta_post, x_post
from shared.notify.channels import _today_ct
from shared.symbols import clean_symbol
from shared.contracts.options import (LedgerCaps, PaperAccountView,
                                      PaperCreateResult, PaperTradesView,
                                      RescueCandidate, RescueSummary)
from shared.contracts.options import (IncomeScan, MatrixSnapshot,
                                      NetPremiumSnapshot, ScanFunnel,
                                      ScanResult)
from services import _degrade
from services._parallel import parallel_map

log = logging.getLogger(__name__)

# ── R5: stale trade-opening command gate ────────────────────────────────────
# A trade-OPENING command (``paper_create``) consumed
# long after it was enqueued (e.g. the service was down for hours and the stream
# replays it on restart) would open on STALE economics — corrupting the measured
# book. We reject any opening command whose enqueue ``ts`` is older than this.
# Idempotent refresh/manage/reset commands are NOT gated (re-running them is safe).
# Missing ts (a legacy command serialized before the field existed) → treated as
# fresh (never reject a legacy command). See shared/contracts/envelope.Command.ts.
# The value is ``[age] side_effect_max_sec`` in config/services.toml (180 as
# shipped), read once at import: edit, then restart the service.
STALE_OPEN_MAX_AGE_SEC = _service_limits.side_effect_max_sec()

# ``paper_adjust`` (the rescue-apply primitives) lives in options-scanner and
# transitively pulls in ``paper_engine`` → ``scoring``. Importing it at module top
# would (a) require options-scanner on ``sys.path`` before ``compute`` adds it, and
# (b) bind the process-wide ``sys.modules['scoring']`` to options-scanner's module
# merely by importing this module — which breaks the sentiment service's ``scoring``
# package in the *combined* pytest run (all services share one process). So it is
# imported LAZILY inside ``run_rescue_apply`` (mirrors ``compute``'s lazy-import
# convention for ``paper_engine``/``paper_account_db``/``signal_db``). ``compute``
# (imported above) has already put OPTIONS_SCANNER on ``sys.path`` by the time the
# handler runs, so the lazy import resolves. The module attribute is created on
# first use so tests can ``monkeypatch.setattr(handlers, "paper_adjust", ...)``.
paper_adjust = None


def _paper_adjust():
    """Lazy-import + cache the ``paper_adjust`` engine module (see note above)."""
    global paper_adjust
    if paper_adjust is None:
        import paper_adjust as _pa
        paper_adjust = _pa
    return paper_adjust

def _command_age_seconds(command) -> float | None:
    """Age of ``command`` in seconds from its enqueue ``ts``, or None when the ts
    is missing/unparseable (→ caller treats as NOT stale, back-compat).

    ``Command.ts`` is an ISO-8601 UTC stamp set at enqueue time; a legacy command
    serialized before the field existed decodes with a fresh stamp (age ~0), and
    an explicit ``ts=None`` yields None here."""
    ts = getattr(command, "ts", None)
    if not ts:
        return None
    try:
        when = _dt.datetime.fromisoformat(ts)
        if when.tzinfo is None:
            when = when.replace(tzinfo=_dt.timezone.utc)
        return (_dt.datetime.now(_dt.timezone.utc) - when).total_seconds()
    except Exception:  # noqa: BLE001 — unparseable ts → treat as not-stale.
        log.warning("command ts unparseable (%r); treating as fresh", ts)
        return None


def _is_stale_open(command) -> bool:
    """True if a trade-OPENING command is older than ``STALE_OPEN_MAX_AGE_SEC``.

    Missing/unparseable ts → False (never reject a legacy command)."""
    age = _command_age_seconds(command)
    return age is not None and age > STALE_OPEN_MAX_AGE_SEC


# Side-effectful commands that are NOT trade-opens but must not re-run on a
# replay. Consumer groups start at id ``0``, so a fresh group re-delivers the
# whole backlog - the documented incident where a first launch "burned a day's
# API budget in one go".
#
#   rescue_apply  - MUTATES the paper book. Its own guards are "is the position
#                   still OPEN" and a 15% price-drift check, and a fast replay
#                   passes BOTH, re-applying a partial close or paying a second
#                   roll's commission.
#   gamma_analyze - a PAID Claude call.
#
# ⚠ This is an age gate, not true idempotency: two genuinely FRESH duplicates
# still both run. It closes the REPLAY case with machinery the service already
# trusts; a dedup store keyed on the stream message id would be the stronger fix.
# ``calc_rate`` is harmless to repeat but spends Schwab calls (price history, IV
# chains, earnings) answering a dialog nobody has open.
# ``dossier``     -> 4-5 Schwab calls per queued lookup, for a page that has long
#                   since moved on.
# ``x_post`` / ``x_post_report`` -> a PUBLIC post on X: a replayed stream must
#                   never re-post (the report dedup covers reports only).
# ``scalp_refresh`` -> the Opening Scalp's bars and three 0DTE chains, about 30
#                   Schwab calls, for a page that has long since moved on.
# ``scalp_prob_refit`` -> a fit of the chance's weights stored as a NEW version:
#                   a replayed command would store another one for nothing.
# The paper-book and operator-state commands (audit AR-05): each one deletes
# or overwrites something, and none was gated. A replayed ``paper_reset`` wiped
# the account; a replayed ``set_autoclose`` put a toggle back to an old value.
#   paper_reset, paper_close, paper_delete, paper_delete_closed, captured_close,
#   set_autoclose, set_manual_paper_lifecycle
# (``paper_create`` and ``income_open`` keep their own check, ``_is_stale_open``,
# because they answer the page with a ``stale`` outcome.)
_REPLAY_GUARDED = ("rescue_apply", "gamma_analyze", "calc_rate", "dossier",
                   "trade_review",
                   "x_post", "x_post_report", "scalp_refresh",
                   "scalp_prob_refit",
                   "paper_reset", "paper_close", "paper_delete",
                   "paper_delete_closed", "captured_close",
                   "set_autoclose", "set_manual_paper_lifecycle")

# Commands that only re-read a local store and republish it. They cost no Schwab
# call and change nothing, so they run at any age; every OTHER command older
# than ``[age] replay_max_sec`` is dropped by the consumer loop before it gets
# here (services/_scaffold.py).
SAFE_LATE = frozenset({"refresh_paper", "paper_reload", "captured_reload",
                       "calibration_refresh"})

# Commands that run on ``cmd:options``'s SLOW lane (services/_scaffold.py): the
# ones that take many seconds to minutes and that no follow-up command depends
# on. A watchlist rescan is about three minutes of chain fetches, a whole-chain
# Strategy Finder scan up to forty seconds, a Claude briefing longer. On the one
# serial queue each of them held up every paper, reprice and rescue command
# behind it, and a paper open that waited past 180 seconds was refused.
#
# Deliberately NOT here: anything that changes a paper book (those must never
# wait on a scan), and the Calculator's and Simulator's loads, whose follow-up
# math reads what they loaded and so must stay behind them on the same lane.
# The two lanes run at the same time, which the paper books allow since every
# writer takes ``paper_lock.BOOK_LOCK``.
SLOW_LANE = frozenset({"rescan", "swing_scan", "gamma_analyze", "gamma_explain",
                       "gamma_history", "calc_rate", "dossier",
                       "x_post", "x_post_report", "scalp_refresh",
                       "scalp_prob_refit", "model_health_rebuild",
                       "trade_review"})


def _market_state(bus):
    """The committed five-state market classifier (``cache:sentiment:composite``
    ``derived.trend.state``), or None. Every level guarded: an absent composite
    means no family-ranking tilt, never an error."""
    env = bus.cache_get("cache:sentiment:composite")
    payload = env.payload if env is not None else None
    return (((payload or {}).get("derived") or {}).get("trend") or {}).get("state")


def _is_stale_side_effect(command) -> bool:
    """True if a replay-guarded command was enqueued too long ago to act on.

    Same age budget and the same missing-ts back-compat rule as
    ``_is_stale_open`` - a legacy command with no ``ts`` is never rejected.
    """
    if getattr(command, "type", None) not in _REPLAY_GUARDED:
        return False
    age = _command_age_seconds(command)
    return age is not None and age > STALE_OPEN_MAX_AGE_SEC


CACHE_SCAN = "cache:options:scan"

# The day's accumulated signal union — read by the Scanner page ONLY. Deliberately
# a SEPARATE key from CACHE_SCAN, which stays live-only: it is the latest scan, and
# a signal that no longer qualifies must not be offered from it.
CACHE_SCAN_DAY = "cache:options:scan_day"

# Why each symbol did or did not produce a signal. A THIRD key rather than a
# field on either of the two above: ScanResult does not declare it (so the
# projection would drop it) and every scan reader would pay for bytes it never
# shows. See shared.contracts.options.ScanFunnel.
CACHE_SCAN_FUNNEL = "cache:options:scan_funnel"


CACHE_SWING = "cache:options:swing"

# The 30-45 DTE income window's published board. One view for the WHOLE
# watchlist (see publish_income) — unlike cache:options:swing, which is one
# on-demand symbol at a time.
CACHE_INCOME = "cache:options:income"

# The OUTCOME of one ``income_open`` — what the Income page turns into a toast.
# A separate view from the board, because it is a different kind of thing: the
# board is a once-daily reading of the market and this is the answer to one
# click. Folding a per-click result into the board would repaint every reader's
# table for one reader's button, and would make the board's own version — which
# the page uses to decide whether to repaint — move for a reason that has
# nothing to do with the candidates.
#
# ⚠ Written on EVERY outcome including a refusal, and short-TTL'd. A refusal
# that is not published is a button that does nothing, which is the single worst
# reading here: the user cannot tell "the account refused" from "the service is
# down". The TTL keeps a stale answer from being read as a fresh one after a
# restart.
CACHE_INCOME_OPEN = "cache:options:income_open"
INCOME_OPEN_TTL_SEC = 600

# The OUTCOME of one ``paper_create`` - opened, refused by a risk cap, stale, or
# an error - which the Scanner and Strategy Finder turn into a toast. Same shape
# and reasoning as CACHE_INCOME_OPEN: written on EVERY outcome, a per-publish
# ``seq`` so two identical refusals are two visible answers, and a TTL so an old
# answer is not read as fresh after a restart. Until 2026-09-15 a refused
# paper_create raised and was dead-lettered: a button that did nothing.
CACHE_PAPER_CREATE = "cache:options:paper_create"
PAPER_CREATE_TTL_SEC = 600

# The Paper LEDGER's book as the risk caps see it - open trades, equity, the
# limits in force, and the WHOLE symbol -> sector table plus the unmapped-bucket
# prefix - so the Paper dialog can preview whether a trade fits BEFORE the click
# (design 2026-09-15, Part 1). The web tier may not import shared.sectors, so it
# runs ``shared.book_caps.sector_bucket`` over the published table: the same rule
# ``sectors.group_key`` delegates to, for ANY symbol. Republished by every
# ``refresh_paper_trades``; the service still enforces on the click.
CACHE_LEDGER_CAPS = "cache:options:ledger_caps"
# The command consumer and the manage tick run refresh_paper_trades on different
# executor threads. Without this lock two refreshes can interleave read-book and
# write, and an OLDER book overwrites a newer one - staying wrong until the next
# Ledger change.
_LEDGER_CAPS_LOCK = threading.Lock()

CACHE_PAPER = "cache:options:paper_account"
# Manual (scanner-baseline) book performance analytics (equity curve + MAE/MFE; no
# posture post-mortem).
CACHE_PAPER_ANALYTICS = "cache:options:paper_analytics"

CACHE_PAPER_TRADES = "cache:options:paper_trades"

CACHE_PAPER_ANALYZE = "cache:options:paper_analyze"

CACHE_CAPTURED = "cache:options:captured"

CACHE_CAPTURED_FLAGS = "cache:options:captured_flags"

# Captured auto-manage: today's closed captured outcomes (EOD page) + the
# Settings auto-close master toggle (default ON; only an explicit False disables).
CACHE_CAPTURED_CLOSED = "cache:options:captured_closed"
CACHE_CAPTURED_PERF = "cache:options:captured_perf"
# The TRACKED structures (services/options_svc/tracked.py): what the scanner
# records that is not a credit spread, measured and never traded. Its own view,
# because every reader of the captured views excludes these rows.
CACHE_TRACKED = "cache:options:tracked"
CACHE_AUTOCLOSE_ENABLED = "cache:options:autoclose_enabled"

# MANUAL paper account's opt-in break-even lifecycle toggle — the INVERSE
# default of CACHE_AUTOCLOSE_ENABLED (default OFF; only an explicit True
# enables).
CACHE_MANUAL_PAPER_LIFECYCLE = "cache:options:manual_paper_lifecycle"

# Date-scoped seen-sets for server-side phone push (Telegram/Discord/Fi-SMS).
# See services/options_svc/push_notify.py.
CACHE_NOTIFIED_SCAN = "cache:options:notified_scan"
CACHE_NOTIFIED_CAPTURED = "cache:options:notified_captured"

#: What the hourly trade idea last did (posted / skipped + why) and today's posted
#: set, which is what stops the same trade or symbol posting twice in a day.
CACHE_TRADE_IDEA = "cache:options:trade_idea"
#: The quality-triggered ideas in shadow (``idea_shadow.py``): today's state (the
#: last scan's keys, the posts counted) and the last decision with its reason.
CACHE_IDEA_SHADOW = "cache:options:idea_shadow"
CACHE_IDEA_VETTED = "cache:options:idea_vetted"

CACHE_GAMMA = "cache:options:gamma"

# Each view's intraday history lives in its OWN key, not inline in CACHE_GAMMA.
# Measured 2026-08-20 in prod: the main payload had regrown to 4.53 MB, of which
# the four `history` blobs were ~4.59 MB (376 rows x cropped grid, ~1.1 MB each)
# against ~400 KB of everything else. The page draws ONE view at a time, so every
# publish serialized -- and every open tab deserialized -- 4x what it could use,
# once a minute, all session. A new history row lands every minute so the payload
# can never `skip_unchanged`; splitting is the only way to stop paying for it.
GAMMA_HISTORY_VIEWS = ("GEX", "Charm", "DEX", "Vanna")


def gamma_history_key(view: str) -> str:
    """Cache key holding one view's intraday history rows."""
    return f"cache:options:gamma_hist_{str(view).lower()}"


# ── The PUBLISHED per-symbol Gamma snapshots ────────────────────────────────
# CACHE_GAMMA above is ONE symbol-agnostic key holding whatever the private app
# last looked at — and ``refresh_gamma_current`` reads the symbol back out of it,
# so the slot is sticky and driven by the private page. Four of the public live
# screens are views of /options/gamma, and three of them name a symbol, so a
# shared slot means the screen labelled "$SPX" renders whatever the app last
# selected and the SPY/QQQ ones render $SPX.
#
# These keys are strictly ADDITIVE: CACHE_GAMMA and its history keys keep their
# exact shape and meaning, and the private page reads them unchanged. Re-keying
# the existing cache would change the app's behaviour for a public feature, and
# the app's screens are the source of truth the public ones mirror, never the
# reverse.
#
# ⚠ CROSS-TIER MIRROR. These symbols are the ones webgui/live_screens.py's gamma
# SCREENS entries name, duplicated because `services` may not import `webgui`.
# shared/tests/test_cross_tier_mirrors.py pins the pair.
#
# The VALUE is which of that symbol's four view histories gets a key of its own,
# and it is a table rather than a flag because the answer differs per screen and
# the reason has to survive. A published screen renders exactly its PINNED view —
# the view picker is not built on a pinned page (see
# webgui/pages/options/gamma.py's ``shows_view_picker``) — so:
#
#   $SPX  pins GEX, Charm, DEX, Vanna → one heatmap screen per view, each
#                      drawing its own history rows; its Term screen draws the
#                      MAIN payload's ``term`` grid and needs none
#   SPY   pins GEX + Flow  → the GEX screen draws history; the Flow branch of
#   QQQ   pins GEX + Flow    ``_render_view`` draws from the MAIN payload's
#                            ``flow`` + ``prem_ladder`` and needs none
#
# The histories exist for the screens that DRAW them; a screen that draws none
# must not pay for one. Measured through this publish path on a close-of-session
# shape, publishing all four views for all three symbols took the tick's gamma
# writes to ~4x the private page's own — a multiplication of exactly the cost the
# 2026-08-20 history split was written to remove, on a store that has already
# needed a manual ~1 GB VACUUM. The six listed here (2026-09-21) are ~2.5x: each
# is a key REWRITTEN every minute, so the cost is write bandwidth, not memory.
#
# ⚠ Un-pinning a public screen's view (rendering the picker on it again) means
# adding that symbol's views back HERE, or the screen shows an empty heatmap on
# every view but the one it used to pin — silently, since a missing key reads as
# "no history yet".
# Since 2026-09-22 the public screens are ONE Gamma page with a dropdown and
# the four heatmap subtabs, not a screen per (symbol, view). It opens on $SPX,
# before any visitor has leased anything, so $SPX publishes every view that page
# offers, permanently. SPY and QQQ keep the GEX history their old screens drew,
# so they still show a session off-hours; a visitor watching one gets its other
# views as TTL'd keys through the lease (see the note below this table).
# shared/tests/test_cross_tier_mirrors.py pins $SPX to the page's views.
PUBLISHED_GAMMA_HISTORY_VIEWS = {
    "$SPX": ("GEX", "Charm", "DEX", "Vanna"),
    "SPY": ("GEX",),
    "QQQ": ("GEX",),
}

# The published symbols ARE that table's keys — one list, so a symbol cannot be
# published without an entry saying which of its histories are worth writing.
PUBLISHED_GAMMA_SYMBOLS = tuple(PUBLISHED_GAMMA_HISTORY_VIEWS)
_PUBLISHED_GAMMA_BY_UPPER = {s.upper(): frozenset(v)
                          for s, v in PUBLISHED_GAMMA_HISTORY_VIEWS.items()}


# The public Gamma page's HOT symbols (visitor-picked, leased; see
# services/options_svc/gamma_public.py) publish into these SAME per-symbol keys,
# so the page reads one key family for every symbol. A hot symbol's keys carry a
# TTL (config/gamma_public.toml [hot] keep_min) because visitors choose them; the
# three above carry none. A lease on one of the three adds the history views
# this table leaves out, as TTL'd keys, for as long as it is held.

def is_published_gamma_symbol(symbol) -> bool:
    """Whether a public live screen reads ``symbol``'s own gamma snapshot."""
    return str(symbol or "").strip().upper() in _PUBLISHED_GAMMA_BY_UPPER


def published_gamma_history_views(symbol) -> frozenset:
    """The views whose history is published for ``symbol`` — often none at all."""
    return _PUBLISHED_GAMMA_BY_UPPER.get(str(symbol or "").strip().upper(),
                                      frozenset())


def gamma_pub_key(symbol) -> str:
    """Cache key holding ONE symbol's published Gamma snapshot."""
    return f"cache:options:gamma_pub:{str(symbol).strip().upper()}"



# One symbol's on-demand dossier. PER-SYMBOL, following gamma_pub_key rather
# than the single shared cache:options:gamma slot: that one is symbol-agnostic
# and refresh_gamma_current reads the symbol back out of it, so a dossier
# written there would move the symbol under whoever has the Gamma page open.
def dossier_key(symbol) -> str:
    return f"cache:options:dossier:{str(symbol).strip().upper()}"



# A full dossier costs 4-5 Schwab calls (quote, GEX chain, price history, IV
# chain, and run_iv_analysis' own fallback). Fifteen minutes is one autoscan
# slot, so a repeat lookup inside it reads this key and spends nothing.
# The fetch runs INLINE on the single cmd:options consumer, so its 4-5
# sequential proxy calls hold up paper_create, rescue_apply and every other
# command queued behind it - accepted at this cost.
DOSSIER_TTL_SEC = 900

# A dossier written this recently is not fetched again. The page waits 30 s for
# an answer; a dossier queued behind a 26-40 s Strategy Finder scan outlasts
# that, the user presses Refresh, and a SECOND command queues behind the first.
# Two tabs opened on one uncovered symbol within seconds do the same. Because
# options_svc runs ONE consumer processing cmd:options in order, the queued
# duplicate always runs AFTER the first has written, so reading the key's own
# envelope ts catches both cases. It deliberately cannot catch two commands
# both processed before either writes - with one in-order consumer that cannot
# happen. 60 s: long enough to cover a slow queue and a double tap, short
# enough that a Refresh a minute later really fetches.
#
# ⚠ A recent ``fetch_failed`` does NOT suppress a retry. It records an outage,
# not an answer, and the user asked again; the page's own reuse rule
# (``pages/symbol.reusable_dossier``) already treats it as not reusable. The
# cost of honouring the retry is bounded: the fetch short-circuits after the
# quote leg, so a retry during an outage spends at most ONE quote call - and
# none at all when the proxy itself is down (its client answers a synthetic
# 502 without reaching Schwab). A success or a ``no_quote`` does suppress:
# neither can change inside a minute.
DOSSIER_DEDUP_SEC = 60


def _recent_dossier(bus, symbol):
    """The envelope ts age (s) of ``symbol``'s dossier when it was written
    under ``DOSSIER_DEDUP_SEC`` ago and is not a ``fetch_failed``; else None.

    Uses the envelope's OWN ``ts`` - the write time, since the dossier is never
    written ``skip_unchanged`` - not the ``:ts`` side key. An unreadable
    envelope or ts is "no recent dossier": the fetch runs, as it did before."""
    try:
        env = bus.cache_get(dossier_key(symbol))
        if env is None:
            return None
        if (env.payload or {}).get("error") == dossier.FETCH_FAILED:
            return None
        when = _dt.datetime.fromisoformat(env.ts)
        if when.tzinfo is None:
            when = when.replace(tzinfo=_dt.timezone.utc)
        age = (_dt.datetime.now(_dt.timezone.utc) - when).total_seconds()
    except Exception:  # noqa: BLE001 - a dedup that raises must not block a fetch
        log.warning("dossier dedup read failed for %s; fetching", symbol,
                    exc_info=True)
        return None
    return age if 0 <= age < DOSSIER_DEDUP_SEC else None


def gamma_pub_history_key(symbol, view) -> str:
    """Cache key holding one published symbol's history rows for one view.

    Per SYMBOL as well as per view, unlike ``gamma_history_key``: that one carries
    the symbol inside the payload for the reader to check, which is enough when a
    single slot is being overwritten but cannot hold three symbols at once."""
    return (f"cache:options:gamma_pub_hist_{str(symbol).strip().upper()}"
            f"_{str(view).lower()}")

CACHE_GAMMA_EXPLAIN = "cache:options:gamma_explain"

CACHE_GAMMA_ANALYZE = "cache:options:gamma_analyze"

# Scheduled (auto-run) $SPX/SPY/QQQ Gamma Analyze briefings — one cache key per
# daily slot so each is independently viewable and persists in Redis until the next
# day's run overwrites it. Kept SEPARATE from CACHE_GAMMA_ANALYZE (the ad-hoc button
# key) so a scheduled run does NOT trip an open Gamma page's _watch_analyze (which
# would auto-open a browser tab). Driven by scheduler.analyze_slot_due at premarket /
# ~18 min after the open / midday / close on each trading day.
ANALYZE_SLOT_TITLES = {
    "premarket": "Premarket",
    "open": "After open",
    "midday": "Midday",
    "close": "EOD recap",
}
CACHE_GAMMA_ANALYZE_SCHED = {
    slot: f"cache:options:gamma_analyze_{slot}" for slot in ANALYZE_SLOT_TITLES}

# Gamma briefing HISTORY (the persisted Auto/ad-hoc briefings) — an index of stored
# briefings for the in-app picker, and the latest on-demand regenerated history report
# (HTML rebuilt from the stored structured analysis via the gamma_history command).
CACHE_GAMMA_BRIEFINGS = "cache:options:gamma_briefings"
CACHE_GAMMA_HISTORY = "cache:options:gamma_history"

CACHE_GAMMA_SYMBOLS = "cache:options:gamma_symbols"

CACHE_SIM_META = "cache:options:sim_meta"
# The Simulator entry panel's chain grid - the thinned chain from sim_fetch's
# own /chains call. Its own key, so a Simulator load never changes the
# Calculator's chain (cache:options:calc_chain).
CACHE_SIM_CHAIN = "cache:options:sim_chain"

CACHE_SIM_RESULT = "cache:options:sim_result"

CACHE_SIM_REPLAY = "cache:options:sim_replay"

CACHE_CALC_CHAIN = "cache:options:calc_chain"

CACHE_CALC_RESULT = "cache:options:calc_result"

CACHE_CALC_IV = "cache:options:calc_iv"

# Rate my trade: one answer per request, matched page-side by ``request_id``.
CACHE_CALC_RATING = "cache:options:calc_rating"

CACHE_CALIBRATION = "cache:options:calibration"

CACHE_GEX_STATUS = "cache:options:gex_status"

# Per-index 25-delta options-flow skew (level + change since the prior snapshot).
# No strict contract (mirrors gex_status): a small read-only dict the sentiment
# service reads defensively as an aggression input. Published on each 2-min GEX
# tick right after collection (rides collect_gex_history).
CACHE_FLOW_SKEW = "cache:options:flow_skew"

# Options Matrix — a per-symbol hotness roll-up (signal/alert counts + flip) built
# from the just-written GEX rows. Published on each 1-min GEX tick right after the
# flow-skew + flow-alert publishes (rides collect_gex_history). skip_unchanged so an
# unchanged matrix doesn't wake GUI version-pollers.
CACHE_MATRIX = "cache:options:matrix"

# Net Prem — intraday net options premium per symbol for the Dealer Positioning
# "Net Prem" view. Published on each 1-min GEX tick right after the matrix, over
# the rows collect_gex_snapshots just wrote. Its own read (NOT a slice of the
# matrix's) — see publish_net_premium's docstring for why they cannot share.
CACHE_NET_PREMIUM = "cache:options:net_premium"

# Options-flow alerts (premium crossover + unusual call/put activity). Detected on
# each 1-min GEX tick over the collected universe, pushed to the phone (best-effort),
# and published as a day-scoped rolling list for the webgui popup/badge. The cooldown
# map is persisted in its own key so a signal doesn't re-fire every minute.
CACHE_FLOW_ALERTS = "cache:options:flow_alerts"
EVENT_FLOW_ALERTS = "events:options:flow_alerts"
_FLOW_COOLDOWN_KEY = "cache:options:flow_alert_cooldowns"
# HIRO-model dealer hedging flow: a small per-symbol summary for the screen
# (docs/plans/2026-10-01-hiro-alert-design.md). Its alerts join CACHE_FLOW_ALERTS.
CACHE_HIRO = "cache:options:hiro"
# Per-symbol last-alerted gamma regime ('positive'/'negative'), date-scoped so the
# first snapshot each day sets the baseline without firing an open-time alert.
_GAMMA_REGIME_KEY = "cache:options:gamma_regime_state"
# Cap on the day's published list. 50 dropped the morning's alerts before anyone
# could read them; ~45 symbols with a 30-min crossover cooldown, a $5M UOA floor
# and 4 gamma-flip names fit comfortably in 300.
_FLOW_ALERTS_MAX = 300
# Trailing flow rows the crossover detector needs (it compares the last two
# premium-bearing rows; a couple extra guard against a forward-only NULL-premium
# row). UOA no longer reads the series — it rides the poll's on_chain stash — so
# this is small (the aggregate volume-spike detector that needed ~22 rows is gone).
_FLOW_CROSSOVER_TAIL = 4

CACHE_EXPECTED_MOVE = "cache:options:expected_move"

CACHE_EM_CHAIN = "cache:options:em_chain"

CACHE_RESCUE = "cache:options:rescue"            # per-id: f"{CACHE_RESCUE}:{position_id}"
# Per-position boards are TRANSIENT: one key per rescued position, written on
# demand and never deleted (the bus has no delete API), so they accumulated one
# per rescued trade forever — 37 in prod, including boards for long-closed
# trades. A board prices live legs, so it is stale within minutes; 6h simply
# outlives any realistic review session and the key then goes away by itself.
# The rescue SUMMARY beside it is a single rolling key and is NOT expired.
RESCUE_BOARD_TTL_SEC = 6 * 3600
CACHE_RESCUE_SUMMARY = "cache:options:rescue_summary"
# The Portfolio page's Review button (``trade_review``): ONE answer at a time,
# matched by the page on its ``request_id``.
CACHE_TRADE_REVIEW = "cache:options:trade_review"
NEWS_FEED_VIEW = "cache:news:feed"

# Defaults for a key the command omits: the Strategy Finder's UNTOUCHED scan
# (webgui/pages/options/finder_view.py - DEFAULT_DTE "All", the Balanced risk
# bands, DEFAULT_MIN_CREDIT_PCT), so a partial command runs the scan the page
# would. The page always sends every key but ``families``, so only a scan
# enqueued from outside it reads these. Tier 2 cannot import the page's values;
# shared/tests/test_cross_tier_mirrors.py pins them, because a value test here
# pinned the old 5-30 in place for two months. ``dte_max`` None is no upper
# limit, so a large chain answers with the expiry choices, as it does on the page.
_SWING_DEFAULTS = {
    "symbol": "SPY",
    "dte_min": 0,
    "dte_max": None,
    "put_d_min": -0.20,
    "put_d_max": -0.10,
    "call_d_min": 0.10,
    "call_d_max": 0.20,
    "min_cr_fraction": 0.10,
    "families": None,
    # Which expirations of a large chain to scan (compute.EXPIRY_CHOICES); None
    # answers a large range with the choices instead of scanning it.
    "expiry_choice": None,
}

# The fields ScanResult validates — we project the engine dict onto exactly
# these (dropping the extra keys the GUI ignores). ``.get`` with a default of
# the field's container type keeps missing optional keys from crashing, while
# the ScanResult construction validates the *types* of whatever is present.
_SCAN_DEFAULTS = {
    "signals_0dte": [],
    "signals_swing": [],
    # Single-leg directional candidates ride their own list (own scorer, own
    # signal shape) — see ScanResult's docstring.
    "signals_directional": [],
    # Everything else the scan builds for the two windows (structure_scan):
    # the normalized shape again, in their own lists - see ScanResult.
    "structures_0dte": [],
    "structures_swing": [],
    "vix_term_structure": {},
    # The sentiment regime filter's verdict (scanner_engine sets it); the vetted
    # shadow reads it, so it must reach the cached scan.
    "sentiment_regime": None,
    "timestamp": None,
    "errors": [],
    "warnings": [],
}


def _stamp_scan(result) -> None:
    """Stamp every candidate list of a raw scan result (design 2026-09-15).

    Before the ScanResult projection, which drops ``iv_data``. Earnings are read
    ONCE per symbol. A Directional row's floor is its WINDOW's (DTE 0-4 is the
    0-DTE bucket, the scanner's own rule). Best-effort PER ROW: one bad row
    cannot strip the stamps from the rows after it, and a pass with failures
    records ONE degrade, never a lost scan."""
    earnings = {}
    iv_data = result.get("iv_data") or {}
    failed, first = 0, None
    for key, trade_type in (("signals_0dte", "0-DTE"), ("signals_swing", "SWING"),
                            ("signals_directional", None),
                            ("structures_0dte", "0-DTE"),
                            ("structures_swing", "SWING")):
        for row in result.get(key) or []:
            try:
                sym = row.get("symbol")
                if sym not in earnings:
                    earnings[sym] = _stamp_earnings(sym)
                rank = (iv_data.get(sym) or {}).get("iv_rank")
                compute.stamp_candidate(row, trade_type=trade_type or _directional_window(row),
                                        earnings=earnings[sym],
                                        iv_rank_known=rank is not None)
            except Exception as exc:  # noqa: BLE001 - counted, one degrade below.
                failed, first = failed + 1, first or exc
    _report_stamp_failures("options.stamp_scan", failed, first)


def _stamp_earnings(sym):
    """``compute.scan_earnings`` for the stamps; a failed lookup speaks and falls
    back to ``("not_listed", None)``, which is what ``swing_scan`` does too."""
    try:
        return compute.scan_earnings(sym)
    except Exception:  # noqa: BLE001
        _degrade.degraded("options.stamp_scan_earnings", detail=sym)
        return ("not_listed", None)


def _directional_window(row) -> str:
    """The trade type whose volatility floor a Directional row answers to.

    Mirrors ``zerodte_max_dte = 4`` in options-scanner
    ``scanner_engine.run_full_scan`` (a function local, so not importable): DTE
    0-4 is the 0-DTE window, anything later SWING. A directional row always
    carries an int ``dte`` (``strategy_scanner._assemble`` -> ``_dte_for``, which
    folds an unparseable expiry to 0), so a missing or non-numeric dte is not a
    row the scanner emits; it takes SWING rather than the tighter 0-DTE bucket."""
    dte = row.get("dte")
    numeric = isinstance(dte, (int, float)) and not isinstance(dte, bool)
    return "0-DTE" if numeric and dte <= 4 else "SWING"


def _report_stamp_failures(area, failed, first) -> None:
    """ONE degrade per publish for rows whose stamping raised, carrying the first
    failure's traceback (``degraded`` is called outside the ``except`` here, so
    the live exception would otherwise be gone)."""
    if failed:
        _degrade.degraded(area, detail=f"{failed} rows", exc_info=first)


def rescan(bus) -> None:
    """Run a scan, validate its shape, cache the full result, publish an event."""
    result = compute.run_scan()
    _stamp_scan(result)

    # Validation gate: project onto ScanResult fields and construct the model so
    # a gross shape drift (e.g. signals_0dte not a list) raises BEFORE caching.
    scan = ScanResult(**{k: result.get(k, default)
                         for k, default in _SCAN_DEFAULTS.items()})

    # One cache view holds the whole result (both signal lists + metadata).
    bus.cache_set(CACHE_SCAN, scan.model_dump())

    # Day-persistent union for the Scanner page. A SEPARATE key on purpose:
    # cache:options:scan stays live-only - it is the latest scan, and a signal that
    # no longer qualifies must not be offered from it. Best-effort —
    # a merge failure must not break the live publish above.
    try:
        # CT, via the SAME helper push_notify uses below — rescan would otherwise
        # carry three date bases (scheduler: CT, push_notify: CT, this: local).
        # NOT scheduler.active_session_date(): that flips to today at 08:30 CT
        # (it is tuned to the GEX collector's window) while scans start at 08:00,
        # so the 08:00/08:15 scans would read as YESTERDAY and the 08:30 one would
        # look like a date change and wipe the morning's union.
        today = _today_ct()
        prev = bus.cache_get(CACHE_SCAN_DAY)
        day = compute.merge_day_signals(
            prev.payload if prev is not None else None, scan.model_dump(), today)
        bus.cache_set(CACHE_SCAN_DAY, day)
    except Exception:  # noqa: BLE001
        log.exception("scan day-union merge failed (non-fatal)")

    # The per-symbol funnel — instrumentation, published AFTER the product it
    # describes and inside its own guard. ``or {}`` so a scan run with
    # ``collect_funnel=False`` (and any engine older than the funnel) publishes an
    # empty view rather than degrading: "nothing was collected" is a true
    # statement, and a degrade counter that ticks on the normal case is noise.
    # The constructor IS the gate — a funnel that is not a mapping raises here and
    # nothing is cached. ⚠ ``skip_unchanged`` cannot fire while ``timestamp``
    # moves on every scan (the same thing publish_income documents about its own
    # fresh ``ts``) — and the timestamp STAYS, because ``funnel_view.stale_note``
    # compares it with the live scan's to say "From an earlier scan." It is kept
    # because it is the safe default on a republisher, not because it suppresses
    # anything today.
    try:
        snap = ScanFunnel(timestamp=result.get("timestamp"),
                          symbols=result.get("funnel") or {})
        bus.cache_set(CACHE_SCAN_FUNNEL, snap.model_dump(),
                      skip_unchanged=True)
    except Exception:  # noqa: BLE001
        _degrade.degraded("options.scan_funnel")

    # The Symbol board's gamma terrain, built by the scan from the chains it
    # fetched (gamma_terrain.collect). A picture: it must never break the scan.
    try:
        gamma_terrain.publish(bus, gamma_terrain.take(), time.time())
    except Exception:  # noqa: BLE001
        _degrade.degraded("options.gamma_terrain")

    # Server-side phone push on genuinely-new signals (Telegram/Discord/Fi-SMS).
    # Best-effort; must never break the scan/publish path. First run after start
    # seeds silently so a restart mid-session doesn't blast every open signal.
    try:
        all_sigs = (scan.signals_0dte or []) + (scan.signals_swing or [])
        seed = push_notify.load_seen(bus, CACHE_NOTIFIED_SCAN) is None
        push_notify.notify_signals(bus, all_sigs, kind="scanner",
                                   seen_key=CACHE_NOTIFIED_SCAN, seed=seed)
    except Exception:  # noqa: BLE001
        log.exception("scanner push-notify failed (non-fatal)")


def _cache_matrix(bus, view) -> None:
    """Validate against MatrixSnapshot, then publish. The ONE way this view is
    written - both publish sites go through here.

    The constructor IS the gate, same shape as publish_net_premium: every field
    defaults (so a payload cached before a field existed still validates),
    pydantic drops extras, and a non-dict raises TypeError at the ** expansion.
    Publishing hangs off ``else`` so "only a clean payload is cached" is
    structural.

    NOTE the caching of ``snap.model_dump()``: a top-level key the contract does
    not declare is a key the pages LOSE. Verified 2026-08-21 against the live
    prod payload (92 rows) - date/session_date/ts/rows/premium/error all survive
    the round trip. ``error`` in particular is rendered by the Opportunity Board
    status line, so adding a top-level key here means adding it to the contract
    in the same commit.
    """
    try:
        snap = MatrixSnapshot(**view)
    except Exception:
        log.exception("matrix payload could not be validated against "
                      "MatrixSnapshot - NOT publishing (shape regression)")
    else:
        bus.cache_set(CACHE_MATRIX, snap.model_dump(),
                      skip_unchanged=True)


def refresh_matrix_spots(bus) -> None:
    """Overlay live spot + day% onto the last-published matrix (best-effort).

    Rides the ~30 s header tick: reads the last matrix, does ONE batched quote
    fetch for its symbols, overlays live spot/day% via ``compute.apply_live_spots``,
    and republishes with ``skip_unchanged`` so the Spot/Day% columns feel live
    without re-decoding grids. Fully defensive — no matrix yet / empty rows / quote
    failure / missing symbol → a no-op that never raises. Deep-copies each row
    before overlay so the cached-read payload's dicts are never aliased/mutated."""
    try:
        env = bus.cache_get(CACHE_MATRIX)
        if env is None or not (env.payload or {}).get("rows"):
            return
        payload = dict(env.payload)
        payload["rows"] = [dict(r) for r in payload.get("rows", [])]
        # Never a future: Schwab's /ES root quote can be another contract
        # month than the tastytrade chain its row was built from.
        from services.options_svc import futures_matrix
        symbols = [r["symbol"] for r in payload["rows"]
                   if r.get("symbol") and not futures_matrix.is_future(r["symbol"])]
        if not symbols:
            return
        raw = compute.matrix_quotes(symbols)
        view = compute.apply_live_spots(payload, raw)
        _cache_matrix(bus, view)
    except Exception:
        log.exception("refresh_matrix_spots degraded")


def swing_scan(bus, args: dict) -> None:
    """Run a user-parameterized swing scan, cache the result, publish an event.

    On-demand only (not scheduled): the GUI Swing page enqueues a ``swing_scan``
    command with the user's inputs in ``args``; we extract them (falling back to
    the page-default for any missing key), call ``compute.swing_scan`` with the
    raw client objects, and cache the scored ``signals`` + the inferred market
    ``view`` (plus the symbol + original args, for the page to display/debug)
    under ``cache:options:swing``.

    ``filtered_out`` (how many scored candidates compute's quality cut dropped)
    is carried through so the page can tell "nothing cleared the quality bar"
    apart from "the scan found nothing"; it defaults to 0 rather than being
    omitted, so the page never has to special-case a missing key.

    No ScanResult gate: this is a flat signal list (not the dual-list scan
    contract), and the page reads ``payload["signals"]`` directly.

    Cross-service read: the live committed five-state market classifier lives in
    ``cache:sentiment:composite`` under ``derived.trend.state`` (published by the
    sentiment service). We read it DEFENSIVELY here — every level guarded, any
    missing level / absent composite -> ``None`` -> ``compute.swing_scan`` applies
    no family-ranking tilt — and pass it as ``market_state``. This keeps
    ``compute.swing_scan`` proxy-only (no bus dependency); the handler is the
    natural cross-service reader (mirrors the ``cache_get`` reads in
    ``remove_closed_from_captured`` / ``refresh_gamma_current``)."""
    args = args or {}
    params = {k: args.get(k, default) for k, default in _SWING_DEFAULTS.items()}
    payload = finder_payload(bus, params, echo_args=args, ask_if_large=True)
    bus.cache_set(CACHE_SWING, payload)


def finder_payload(bus, params: dict, *, echo_args, ask_if_large: bool,
                   degrade_area: str = "options.swing") -> dict:
    """Run one Strategy Finder scan and build the payload the page renders.

    Shared by the private page's ``swing_scan`` (``ask_if_large=True``: a large
    chain answers with the expiry choices) and the public site's worker
    (``public_scan.handle``, ``ask_if_large=False``: the public page has no
    buttons to pick a choice). Writes NOTHING - each caller decides where the
    payload goes, which is what keeps a public scan out of the owner's
    ``cache:options:swing`` slot.

    ``params`` holds every ``_SWING_DEFAULTS`` key. ``echo_args`` is published as
    ``params`` for the page to display, exactly as the command sent it.
    ``degrade_area`` prefixes the two degrade counters, so a public scan's
    failures are counted apart from the owner's in ``/health``.
    """
    market_state = _market_state(bus)
    # The earnings gate (gap assessment A5). ``swing_scan`` has gated per signal
    # since the 0-DTE-bucket fix and ``income_scan`` supplied a date, but this
    # handler passed NONE — so ``if earnings_date and ...`` was always False and
    # the gate was a no-op on this whole surface while reading like protection.
    # Guarded: a gate that raises costs the user the page, and ``not_listed``
    # deliberately does not block (with no vendor key it is every symbol).
    try:
        status, earnings_date = compute.scan_earnings(params["symbol"])
    except Exception:  # noqa: BLE001 — see above.
        _degrade.degraded(f"{degrade_area}_earnings")
        status, earnings_date = "not_listed", None
    # The Strategy Finder's whole-chain scan: every listed expiry, a report TAGGED
    # rather than dropped, and the best FINDER_PER_TYPE_LIMIT of each strategy type
    # (design docs/plans/2026-09-14-strategy-finder-whole-chain-design.md).
    #
    # A scan that RAISES still answers its request. Before, the scaffold swallowed
    # the exception and nothing was published, so the page could not tell a dead
    # scan from a slow one and waited out its ceiling (design section 5). The
    # answer names the exception CLASS; the traceback is in the degrade's log line.
    try:
        result = compute.swing_scan(**params, market_state=market_state,
                                   earnings_date=earnings_date, every_expiry=True,
                                   earnings_mode="flag",
                                   per_type_limit=compute.FINDER_PER_TYPE_LIMIT,
                                   # More than LARGE_CHAIN_EXPIRIES in range and
                                   # no expiry_choice: answer with the choices.
                                   ask_if_large=ask_if_large)
    except Exception as exc:  # noqa: BLE001 — see above.
        _degrade.degraded(f"{degrade_area}_scan", detail=params["symbol"])
        result = {"signals": [], "view": {}, "spot": None, "expiries_failed": None,
                  "needs_choice": False, "choices": None, "expiry_choice": None,
                  "error": type(exc).__name__}
    # STAMP every row with the coverage it actually got, the same field the
    # income board carries: a row that skipped the check must not look like a row
    # that passed it.
    signals = result["signals"]
    for sig in signals:
        sig["earnings_status"] = status
    # The checklist stamps (design 2026-09-15). Best-effort: a stamp failure is a
    # degrade, never a lost answer - the earnings_status stamp above stays outside.
    # Per row, so one bad row cannot strip the rows after it; one degrade a pass.
    failed, first = 0, None
    for sig in signals:
        try:
            compute.stamp_candidate(sig, trade_type="SWING",
                                    earnings=(status, earnings_date),
                                    iv_rank_known=sig.get("iv_rank") is not None)
        except Exception as exc:  # noqa: BLE001 - counted, one degrade below.
            failed, first = failed + 1, first or exc
    _report_stamp_failures("options.stamp_swing", failed, first)
    payload = {"signals": signals, "view": result.get("view"),
               "filtered_out": result.get("filtered_out") or 0,
               # Kept SEPARATE from filtered_out, which the page renders as
               # "below the quality bar": a volatility drop says the environment
               # is wrong for selling premium, not that the candidate was poor.
               # Gap assessment B2.
               "vol_filtered": result.get("vol_filtered") or 0,
               # Lower-scoring rows past the per-type limit: counted, not shown.
               "not_shown": result.get("not_shown") or 0,
               # The price the scan was asked at, on every answer - None when no
               # price was read, never 0.
               "spot": result.get("spot"),
               # Why an answer can be empty before anything was built; the page
               # words them differently. ``expiries_failed`` is published as is:
               # None means the count was never taken, which is not zero.
               "chain_missing": bool(result.get("chain_missing")),
               "no_expiries_in_range": bool(result.get("no_expiries_in_range")),
               "expiries_failed": result.get("expiries_failed"),
               # The large-chain chooser: whether this answer is the choices
               # rather than a scan, the in-range count, how many of them were
               # scanned, and which choice was applied (None: none was).
               "needs_choice": bool(result.get("needs_choice")),
               "expiration_count": result.get("expiration_count"),
               "expirations_scanned": result.get("expirations_scanned"),
               "choices": result.get("choices"),
               "expiry_choice": result.get("expiry_choice"),
               # Why credit spreads were not built: rejections BEFORE scoring,
               # which filtered_out and vol_filtered cannot see. Counts only.
               "credit_spreads": result.get("credit_spreads"),
               "symbol": params["symbol"], "params": echo_args}
    if result.get("error"):
        payload["error"] = result["error"]
    return payload


# ── the 30-45 DTE income window ─────────────────────────────────────────────
# One pass a day over the watchlist (scheduler.income_slot_due), plus the page's
# Refresh command. Design:
# docs/plans/2026-09-05-income-window-and-share-inventory-design.md.

# Fan-out width for the per-symbol chain fetches. Kept at the shared default
# (<= 8 by house rule): the proxy only SPACES upstream calls ~0.2 s apart, so a
# wider pool queues rather than going faster, and this pass has no deadline.
_INCOME_WORKERS = 6


def _income_symbols():
    """The income window's universe: the autoscan's watchlist, verbatim.

    ``scanner_engine.run_full_scan`` scans ``watchlist.get_scan_symbols()``, so
    that is what this reads — an income board over a DIFFERENT universe than the
    scanner's would be a silently different product (a name you can find a 0-DTE
    signal on but never a 35-DTE one, with nothing on either screen to say why).
    The accessor is mtime-cached in options-scanner, so calling it per pass costs
    a ``stat``.

    Imported LAZILY, per this tier's cross-app collision discipline. Degrades to
    ``[]`` — publish an honest empty pass — rather than guessing a universe.
    """
    try:
        import watchlist
        return list(watchlist.get_scan_symbols())
    except Exception:  # noqa: BLE001 — a missing workbook must not kill the pass.
        _degrade.degraded("options.income_symbols")
        return []


def _income_lots(db_path=None):
    """Open equity lots from the paper account — the covered-call screen's input.

    ``options_svc`` is Tier 2 and already imports these engines, so this is a
    normal import rather than a tier violation; it stays LAZY for the same
    reason ``_income_symbols`` does (this module must not bind a hyphenated
    app dir's module names merely by being imported).

    Degrades to ``[]``. A checkout with no paper database has no shares, which
    must cost the covered calls and NOTHING ELSE — losing the whole 23-symbol
    spread scan because a fresh clone has no ``paper_account.db`` would be the
    tail wagging the dog. ``_degrade`` keeps it from being silent.

    ``db_path=None`` resolves at CALL time (``paper_account_db``'s own shape,
    the one ``signal_db`` gets wrong). Under pytest with no explicit path it
    returns ``[]`` without connecting: the repo-root conftest refuses a connect
    into a live data directory, and this is the same guard ``_income_earnings``
    carries two functions up. Tests pass a tmp path to exercise the real read.
    """
    import os

    if db_path is None and os.environ.get("PYTEST_CURRENT_TEST"):
        return []
    try:
        import paper_account_db
        return list(paper_account_db.fetch_open_lots(db_path))
    except Exception:  # noqa: BLE001 — a missing paper DB must not kill the pass.
        _degrade.degraded("options.income_lots")
        return []


def _income_rank(row) -> float:
    """Sort key for the merged board: ``composite_score``, absent/NaN LAST.

    ``score_all`` neutralizes an unscorable signal to 0.0, but the key can be
    missing outright on a shape drift — and ``sorted`` over a mixed None/float
    raises, which would lose the whole pass for one bad row. ``-inf`` (with
    ``reverse=True``) also refuses the documented NaN trap in the other
    direction: a non-reading must never sort to the TOP of a board a human picks
    a trade from.
    """
    try:
        v = float(row.get("composite_score"))
    except (TypeError, ValueError, AttributeError):
        return float("-inf")
    return v if v == v else float("-inf")       # NaN != NaN


INCOME_SCANNER_TYPE = "INCOME"


def record_income_signals(candidates) -> int:
    """Capture today's income board into the signal tracking DB (gap assessment
    C1). Returns the number inserted.

    The 30-45 DTE window had produced **no outcome data at all** — nothing
    recorded it — so the nightly calibration could never test the playbook's
    central claim against this app's own trades. ``scanner_type = "INCOME"``
    lands it in its own bucket: ``shared.calibration.family_key`` passes an
    unrecognised family through rather than folding it into 0DTE or SWING.

    ⚠ Recording is TRACKING, never trading. ``paper_engine.run_entry_cycle``
    refuses this scanner type outright, because it reads every open captured
    signal with no type filter and most income candidates are ordinary spreads
    it would happily size — so without that refusal this function would have
    converted a hand-picked screen into an auto-traded feed.

    Lazy import for the documented reason the rest of this module has one:
    binding ``signal_recorder`` at module load pulls options-scanner's
    ``scoring`` into ``sys.modules`` process-wide.
    """
    import signal_recorder

    rows = [r for r in (compute.income_capture_row(c) for c in candidates or [])
            if r]
    if not rows:
        return 0
    return signal_recorder.record_signals(rows, INCOME_SCANNER_TYPE)


def publish_income(bus, symbols=None) -> None:
    """Scan the 30-45 DTE income window across the watchlist; publish one view.

    ``compute.income_scan`` answers for ONE symbol (``swing_scan``'s per-symbol
    ``signals``/``view``/``filtered_out`` shape). This merges every symbol's rows
    into ONE jointly-ranked ``candidates`` list, because a reader picking today's
    income trade compares across the whole watchlist rather than within a symbol
    — hence the deliberate naming split the ``IncomeScan`` contract documents.

    **Fanned out concurrently** (``parallel_map``): ~23 symbols x one chain
    round-trip is the house shape for an I/O-bound proxy loop, and serially that
    is minutes of an executor thread for work the proxy overlaps happily.

    **One symbol's failure must not cost the other 22** — a halted name, a thin
    off-hours book, a proxy blip. Each one lands in ``errors`` (so the page can
    say which) AND in ``_degrade`` (so /health counts the case where the outage
    took all 23). An error list alone would leave a whole-watchlist failure
    looking like a quiet tape to everyone not reading that page.

    ``scanned_symbols`` is what was ATTEMPTED, not what succeeded: reporting 1
    after 22 failures would read as a thin market rather than a broken pass.

    ``market_state`` is read ONCE per pass (not per symbol) from
    ``cache:sentiment:composite`` and threaded to every scan, mirroring
    ``swing_scan`` above — the handler is the natural cross-service reader, which
    keeps ``compute`` proxy-only. Every level is guarded; a missing composite
    means no family-ranking tilt, exactly as it does on the Swing page.

    Only each scan's ``signals`` are forwarded. That is not incidental tidiness:
    ``cache:options:calc_chain`` reached 8.77 MB — 53% of all prod Redis string
    bytes — by caching a raw chain beside what the page reads, and a 30-45 DTE
    chain is wider than the 0-DTE one that caused it.

    **Covered calls join the SAME ranked list**, and the interesting part is
    what they cost. A covered call needs a chain for each HELD symbol, and a
    naive version would fetch one per lot and double the pass. Instead:

    * a held symbol the watchlist already scans has its chain handed back in
      memory by ``income_scan(return_chain=True)`` — **zero** extra calls, and
      the chain is requested per symbol so the pass retains a handful rather
      than all 23;
    * only a held symbol OUTSIDE the watchlist is fetched, and then through
      ``compute.income_chain`` (chain + quote, two calls) rather than a full
      scan — which would cost more AND publish spreads on a name outside the
      universe this board documents itself as mirroring.

    That is the design's *0-10 extra calls/day*. The earnings gate over the held
    names costs nothing at all: ``income_earnings_map`` is a local SQLite read.

    Three separate guards, because these are three independent failures and
    collapsing them would let one cost the others: the lots read (a fresh clone
    has no paper database), the per-symbol chain fetch, and the builder itself.
    The spreads are the bulk of the board and must survive all three.
    """
    syms = list(symbols) if symbols is not None else _income_symbols()
    market_state = _market_state(bus)

    # The covered-call half. ``held`` decides which chains are worth carrying
    # back out of the scan, so the pass retains a handful of chains rather than
    # all 23 — the fan-out already holds up to _INCOME_WORKERS of them anyway,
    # and a chain per watchlist symbol for no reader is exactly the payload
    # mistake this window's contract warns about.
    lots = _income_lots()
    held = {(lot or {}).get("symbol") for lot in lots}
    held.discard(None)
    held.discard("")

    chains: dict = {}
    spots: dict = {}

    def _scan_one(symbol):
        """``(symbol, rows, error or None, chain, spot)``. Self-contained +
        defensive, as ``parallel_map`` requires — a raising ``fn`` propagates on
        result iteration exactly as it would in the serial loop it replaces.

        ⚠ The SYMBOL rides back explicitly. Keying the reuse map off the rows
        would drop the chain for exactly the held name that produced no spreads
        — which is a normal outcome, and the one case where the covered call is
        the only thing this pass has to say about a stock the account owns."""
        try:
            out = compute.income_scan(symbol, market_state=market_state,
                                      return_chain=symbol in held) or {}
            return (symbol, list(out.get("signals") or []), None,
                    out.get("chain"), out.get("spot"),
                    out.get("vol_filtered") or 0)
        except Exception as exc:  # noqa: BLE001 — see the docstring.
            _degrade.degraded("options.publish_income", detail=symbol)
            return (symbol, [], f"{symbol}: {type(exc).__name__}: {exc}", None,
                    None, 0)

    candidates: list = []
    errors: list = []
    # Summed across the watchlist, so the page can say the board is short because
    # nothing had enough volatility to sell - not because the tape was quiet. Gap
    # assessment B2; per-symbol counts would be noise on a 23-symbol pass.
    vol_filtered = 0
    for symbol, rows, err, chain, spot, n_vol in parallel_map(
            _scan_one, syms, workers=_INCOME_WORKERS):
        candidates.extend(rows)
        vol_filtered += n_vol
        if err:
            errors.append(err)
        if chain is not None:
            chains[symbol] = chain
            spots[symbol] = spot

    def _fetch_one(symbol):
        """One chain + quote for a held symbol the scan did not cover."""
        try:
            return (symbol, *compute.income_chain(symbol))
        except Exception:  # noqa: BLE001 — one held name must not cost the pass.
            _degrade.degraded("options.income_chain", detail=symbol)
            return (symbol, None, None)

    # ONLY a held symbol the watchlist does not cover — the design's 0-10 extra
    # calls. Membership of ``syms``, not of ``chains``: a scanned symbol whose
    # chain came back None already tried and failed (off-hours, halted, no
    # book), and refetching it would spend a call to be told the same thing.
    scanned = set(syms)
    missing = [s for s in sorted(held) if s not in scanned]
    if missing:
        for symbol, chain, spot in parallel_map(_fetch_one, missing,
                                                workers=_INCOME_WORKERS):
            if chain is not None:
                chains[symbol] = chain
                spots[symbol] = spot

    if lots and chains:
        try:
            candidates.extend(compute.covered_call_candidates(
                lots, chains, spots,
                earnings=compute.income_earnings_map(sorted(held))))
        except Exception:  # noqa: BLE001 — the spreads are the bulk of the board.
            _degrade.degraded("options.covered_calls")

    candidates.sort(key=_income_rank, reverse=True)

    # The checklist stamps (design 2026-09-15). No ``earnings`` passed: an income
    # row already carries its own coverage. Best-effort, never a lost board.
    # Per row, so one bad row cannot strip the rows after it; one degrade a pass.
    failed, first = 0, None
    for row in candidates:
        try:
            compute.stamp_candidate(row, trade_type="INCOME",
                                    iv_rank_known=row.get("iv_rank") is not None)
        except Exception as exc:  # noqa: BLE001 - counted, one degrade below.
            failed, first = failed + 1, first or exc
    _report_stamp_failures("options.stamp_income", failed, first)

    # Validation gate BEFORE the write, like rescan/publish_matrix: a gross shape
    # drift raises here rather than reaching the page as a half-valid board.
    snap = IncomeScan(
        candidates=candidates,
        scanned_symbols=len(syms),
        vol_filtered=vol_filtered,
        errors=errors,
        # CT, tz-aware: the page renders this as "scanned at 08:35", and the two
        # other user-facing stamps in this module are CT for the same reason.
        ts=_dt.datetime.now(mc.CT).isoformat(),
    )
    # ⚠ ``skip_unchanged`` cannot fire while ``ts`` moves on every pass (the same
    # thing publish_net_premium documents about its own fresh ``ts``). It is kept
    # because it is the safe default on a republisher and costs one small read on
    # a twice-a-day path — not because it suppresses anything today.
    bus.cache_set(CACHE_INCOME, snap.model_dump(),
                  skip_unchanged=True)

    # Capture the board for the nightly calibration (C1) — AFTER the publish and
    # in its own guard, because the board is what the reader came for and this is
    # bookkeeping behind it. A locked signals DB must not empty the page.
    try:
        record_income_signals(candidates)
    except Exception:  # noqa: BLE001 — see above.
        _degrade.degraded("options.record_income_signals")


def _coerce_pid(pid):
    """Coerce a position id to int for overlay lookup (rows/keys may be int or
    str). Returns None when it can't be coerced (so the lookup falls back to
    the 'ok' default)."""
    try:
        return int(pid)
    except (TypeError, ValueError):
        return None


def _apply_rescue_overlay(data) -> None:
    """Tag each open-position row in the paper-account view with ``rescue_state``
    + ``heat`` from ``compute.assess_open_positions`` (cheap — stored marks only,
    no chain fetch). Mutates ``data["positions"]`` in place. Fully defensive: any
    failure leaves the view unchanged so the core paper refresh still publishes.

    ``per_position`` is keyed by ``position_id`` (possibly int); the row's
    ``position_id`` field may be int or str — both are coerced to int to match."""
    try:
        per_position = compute.assess_open_positions().get("per_position", {}) or {}
        # Re-key by int so an int-row / str-row id both resolve.
        overlay = {_coerce_pid(k): v for k, v in per_position.items()}
        for row in data.get("positions") or []:
            entry = overlay.get(_coerce_pid(row.get("position_id"))) or {}
            row["rescue_state"] = entry.get("state", "ok")
            row["heat"] = entry.get("heat", 0.0)
    except Exception:
        # Never let the overlay break the core paper-account publish.
        log.exception("rescue overlay degraded (paper-account publish continues)")


def _valid(model, payload, area) -> bool:
    """Whether ``payload`` validates against ``model``, its write-side contract.

    False is counted as a degrade (``options.contract.<area>``) and the caller
    does not publish: the last good view stays. The payload itself is what gets
    published when it is valid, never ``model_dump()``, so no key is lost."""
    try:
        model(**payload)
    except Exception:  # noqa: BLE001 — a bad payload is reported, never raised.
        _degrade.degraded(f"options.contract.{area}")
        return False
    return True


def refresh_paper_account(bus) -> None:
    """Read the paper account view, tag rows with the rescue overlay, publish it.

    Gated by ``PaperAccountView`` (audit AR-08): a view whose rows are not
    lists of rows is not published, and the last good one stays. The overlay
    ADDS ``rescue_state``/``heat`` per position row (Task 6.2) without changing
    the existing view shape."""
    data = compute.paper_account_view()
    _apply_rescue_overlay(data)
    # The Stop and Target columns, read off the switch the manage cycle obeys.
    exit_levels.account((data or {}).get("positions"), manual_paper_lifecycle_enabled(bus))
    if _valid(PaperAccountView, data, "paper_account"):
        bus.cache_set(CACHE_PAPER, data)
    # Manual-book analytics (equity curve + MAE/MFE) — defensive; can't block the account
    # republish above.
    try:
        analytics = compute.manual_analytics()
        bus.cache_set(CACHE_PAPER_ANALYTICS, analytics)
    except Exception:
        log.exception("manual analytics publish degraded")


def publish_rescue_summary(bus) -> None:
    """Publish the small rescue summary view for the nav badge (Task 6.2).

    Reuses ``compute.assess_open_positions`` (cheap — stored marks only) and
    caches its ``summary`` (``n_tested``/``n_critical``/``position_ids``) under
    ``cache:options:rescue_summary``, skipping the version bump when unchanged so
    an idle manage tick doesn't wake the GUI's badge poller."""
    res = compute.assess_open_positions()
    summary = res.get("summary", {"n_tested": 0, "n_critical": 0, "position_ids": []})
    if _valid(RescueSummary, summary, "rescue_summary"):
        bus.cache_set(CACHE_RESCUE_SUMMARY, summary,
                      skip_unchanged=True)


def run_manage_and_refresh(bus) -> None:
    """Run the paper auto-manage cycle (reprice open positions + auto-close
    target/stop hits + expiration-settle) then republish the paper views.

    Guarded on an existing account — with no account it just refreshes so the
    page shows the no-account state. Also auto-settles expired **ledger** trades
    (``compute.expire_ledger_trades`` — the Paper Trades tab otherwise never
    closes on expiration) and republishes the ledger view when any settled.
    Shared by the ``paper_manage`` command (manual button) and the scheduler's
    hourly Paper Portfolio cycle (``scheduler.paper_cycle_due`` →
    ``run_paper_entry_and_manage``) so both run identical logic.

    Threads ``manual_paper_lifecycle_enabled(bus)`` (the Settings toggle, default
    OFF) into ``compute.run_manage_cycle(lifecycle=...)`` — this is the ONE
    chokepoint both the manual button and the scheduler pass through, so the
    manual paper account's opt-in break-even lifecycle needs no separate wiring
    at either call site."""
    if compute.has_paper_account():
        compute.run_manage_cycle(lifecycle=manual_paper_lifecycle_enabled(bus))
    # Apply the LEDGER's pre-expiry exit rules to its DEBIT positions (D3 — the
    # target and the time exit; long options and debit spreads otherwise rode to
    # expiry whatever they did in between).
    #
    # ⚠ BEFORE the settlement below, and the order is load-bearing: a position at
    # its target ON its expiration day should book the target it reached, not an
    # intrinsic settlement — ``should_settle`` fires from 15:00 CT while the
    # target may have been hit hours earlier. Exits first, then settle whatever
    # is left.
    try:
        compute.manage_ledger_trades()
    except Exception:
        log.exception("manage_ledger_trades degraded")
    # Auto-settle expired LEDGER trades (the Paper Trades tab otherwise never
    # closes on expiration). Defensive so a settlement hiccup never skips the
    # refreshes below; the piggyback ledger refresh further down republishes the
    # settled rows.
    try:
        compute.expire_ledger_trades()
    except Exception:
        log.exception("expire_ledger_trades degraded")
    refresh_paper_account(bus)
    # Piggyback the manage tick (no new cadence): refresh the paper-trade LEDGER
    # too so its open positions get fresh live P&L each hourly cycle (and reflect any
    # expiration settlement above; the account view is a separate book).
    # Defensive so a reprice hiccup never blocks the core paper refresh.
    try:
        refresh_paper_trades(bus)
    except Exception:
        log.exception("piggyback refresh_paper_trades degraded")
    # Also publish the rescue summary for the nav badge.
    try:
        publish_rescue_summary(bus)
    except Exception:
        log.exception("publish_rescue_summary degraded")


def run_paper_entry_and_manage(bus) -> None:
    """Hourly MANUAL Paper Portfolio cycle: open new paper trades from the current
    captured signals, then reprice open positions + auto-close hits and republish.

    Entry mirrors the ``paper_entry`` command (guarded on an existing account, in
    its OWN try/except so an entry failure can NEVER skip the manage/refresh);
    manage reuses ``run_manage_and_refresh`` (which itself guards on an account
    and republishes the paper account + ledger + rescue-summary views). Shared by
    the scheduler's hourly ``paper_cycle_due`` tick (09:00–14:00 CT) — this is the
    manual account's cadence."""
    if compute.has_paper_account():
        try:
            compute.run_entry_cycle()
        except Exception:
            log.exception("hourly paper entry cycle degraded (manage still runs)")
    run_manage_and_refresh(bus)


def run_paper_settle(bus) -> None:
    """The 15:05 CT settle slot: expiration-settle the Account and the Ledger,
    then republish. Settle ONLY - no entry, no reprice, no exit rule.

    The hourly cycle (``run_paper_entry_and_manage``) stops at 14:00 CT, an hour
    before any option settles, so this is the only run that can settle a
    position on its own expiry day. It must not become a full manage cycle:
    after the close an option quote is a stale or one-sided market, and an exit
    rule acting on one would close positions at prices nobody could trade.

    Each book is guarded on its own, so one failing never costs the other its
    settlement or the page its refresh. The Ledger is republished WITHOUT a
    reprice for the same after-close reason."""
    if compute.has_paper_account():
        try:
            compute.run_settle_cycle()
        except Exception:
            log.exception("paper settle: account pass degraded")
    try:
        compute.expire_ledger_trades()
    except Exception:
        log.exception("paper settle: ledger pass degraded")
    # The posted trade ideas' rows settle in their own pass (the user's Ledger
    # pass above skips them); their 5-minute cycle stops at 15:00.
    try:
        from services.options_svc import idea_ledger
        idea_ledger.mark_cycle(_now_ct(), settle_only=True)
    except Exception:
        log.exception("paper settle: idea pass degraded")
    refresh_paper_account(bus)
    try:
        refresh_paper_trades(bus, reprice=False)
    except Exception:
        log.exception("paper settle: refresh_paper_trades degraded")
    try:
        publish_rescue_summary(bus)
    except Exception:
        log.exception("paper settle: publish_rescue_summary degraded")


def _now_ct():
    from zoneinfo import ZoneInfo as _ZI
    return _dt.datetime.now(_ZI("America/Chicago"))


def run_idea_marks_and_publish(bus) -> None:
    """The posted trade ideas' 5-minute cycle (``idea_ledger.mark_cycle``), then the
    Ledger view - only when the pass wrote a row.

    Published WITHOUT a chain reprice: an idea row shows its own recorded mark
    (``paper_trades_view`` puts it on with no fetch), and a 5-minute publish must
    never chain-reprice the user's own rows, which keep the live P&L the last
    repricing publish gave them (``keep_live_pnl``)."""
    from services.options_svc import idea_ledger
    done = idea_ledger.mark_cycle(_now_ct())
    if done["marked"] or done["settled"]:
        refresh_paper_trades(bus, reprice=False, keep_live_pnl=True)


def run_daily_condor(bus) -> dict:
    """Book today's 0-DTE condor (``daily_condor.book``), then publish the Ledger view
    - only when a row was written, and without a chain reprice (the row shows its
    own mark; the user's rows keep their last live P&L). Never raises: a failure
    is a degrade on /health and ``{"status": "failed", ...}``."""
    from services.options_svc import daily_condor
    try:
        out = daily_condor.book(_now_ct())
    except Exception as exc:  # noqa: BLE001 - the scheduler tick must survive it
        _degrade.degraded("options.run_daily_condor")
        return {"status": "failed", "trade_id": None, "reason": str(exc)}
    if out.get("status") == "booked":
        refresh_paper_trades(bus, reprice=False, keep_live_pnl=True)
    return out


def _carry_live_pnl(bus, data) -> None:
    """Put the cached view's live ``unrealized_pnl`` back on the user's OPEN rows
    that this publish did not reprice (never on an idea row: it shows its own
    mark). Without it a publish that does not reprice blanks the column until the
    next one that does. Best-effort: no cached view, nothing carried."""
    from services.options_svc import idea_ledger
    try:
        env = bus.cache_get(CACHE_PAPER_TRADES)
        prev = (env.payload if env is not None else None) or {}
        live = {t.get("trade_id"): t.get("unrealized_pnl")
                for t in prev.get("trades") or [] if isinstance(t, dict)}
    except Exception:  # noqa: BLE001
        log.exception("carry live P&L: cached ledger view unreadable")
        return
    for t in (data or {}).get("trades") or []:
        if ((t.get("status") or "").upper() == "OPEN" and not idea_ledger.is_self_managed(t)
                and t.get("unrealized_pnl") is None
                and live.get(t.get("trade_id")) is not None):
            t["unrealized_pnl"] = live[t.get("trade_id")]


def refresh_paper_trades(bus, reprice: bool = True, keep_live_pnl: bool = False) -> None:
    """Read the paper-trade ledger view and publish it to the bus.

    ``reprice`` (default True) attaches a live ``unrealized_pnl`` to each OPEN
    trade during market hours so the Paper Trades page shows running P&L instead
    of a blank column (the reprice is skipped off-hours inside the view).
    ``keep_live_pnl`` (with ``reprice=False``) keeps the P&L the cached view's
    user rows already carry (``_carry_live_pnl``). No strict
    contract: the view is a loosely-shaped read-only dict (``{"trades": [...]}``)
    that only the Paper Trades page consumes, and ``compute.paper_trades_view`` is
    already fully defensive.

    The Ledger's caps book is republished in a ``finally`` so it follows every
    Ledger change even when this view or its publish raises. The trades just
    read are forwarded (the reprice only adds ``unrealized_pnl``, which the book
    ignores) - but NOT an empty list: ``paper_trades_view`` answers ``[]`` on a
    read failure too, and forwarding that would publish an empty book as fact.
    An empty ledger just costs the book its own read."""
    trades = None
    try:
        data = compute.paper_trades_view(reprice=reprice)
        if keep_live_pnl and not reprice:
            _carry_live_pnl(bus, data)
        exit_levels.ledger((data or {}).get("trades"))   # the Stop and Target columns
        if _valid(PaperTradesView, data, "paper_trades"):
            trades = (data or {}).get("trades") or None
            bus.cache_set(CACHE_PAPER_TRADES, data)
    finally:
        if trades is None:
            refresh_ledger_caps(bus)
        else:
            refresh_ledger_caps(bus, trades=trades)


def refresh_ledger_caps(bus, trades=None) -> None:
    """Publish the Paper Ledger's book for the Paper dialog preview (design
    2026-09-15, Part 1). Republished whenever the Ledger refreshes.

    Carries the whole ``sectors.toml`` table and ``unmapped_prefix``; the page
    buckets any symbol with ``book_caps.sector_bucket`` over it, the rule
    ``sectors.group_key`` itself delegates to. ``unmapped_prefix`` is
    informational only: the page buckets through ``book_caps.sector_bucket``,
    which carries the same constant. ``trades`` (all Ledger trades,
    already read) skips a second DB read.

    An unchanged book (``skip_unchanged``) bumps no version, so the page's
    version probe sees no change. Never raises: a failure is a degrade.
    """
    try:
        from shared import book_caps as _book_caps
        from shared import sectors as _sectors
        with _LEDGER_CAPS_LOCK:
            state = (compute.ledger_book_state() if trades is None
                     else compute.ledger_book_state(trades=trades))
            state["sectors"] = dict(_sectors.load().get("sectors") or {})
            state["unmapped_prefix"] = _book_caps.UNMAPPED_PREFIX
            # A book whose equity is not a real number is not published: the
            # dialog keeps the last book that was one.
            if _valid(LedgerCaps, state, "ledger_caps"):
                bus.cache_set(CACHE_LEDGER_CAPS, state,
                              skip_unchanged=True)
    except Exception:  # noqa: BLE001
        _degrade.degraded("options.ledger_caps")


def _publish_captured(bus, signals) -> None:
    """Cache + publish the captured view, ALWAYS carrying the day footer block.

    Every writer of ``CACHE_CAPTURED`` goes through here. Two of the three
    rebuild the payload from scratch (a reprice replaces the signal list, a
    close filters it), so before this helper existed they silently dropped the
    ``day`` block and the page's footer went blank until the next full refresh
    — a failure only visible by opening the page after one of those actions.
    The summary is RE-READ on every publish rather than carried over, because a
    close changes the day's closed count and booked total as it happens.
    """
    exit_levels.captured(signals)      # the Stop and Target columns, from the rules
    bus.cache_set(CACHE_CAPTURED,
                            {"signals": signals, "day": compute.captured_day_summary()})


def refresh_captured(bus) -> None:
    """Read the open-signals view and publish it to the bus.

    No strict contract: the view is a loosely-shaped read-only dict
    (``{"signals": [...], "day": {...}}``) that only the Captured Signals page
    consumes, and ``compute.captured_view`` is already fully defensive."""
    data = compute.captured_view()
    _publish_captured(bus, (data or {}).get("signals") or [])
    _notify_captured(bus, (data or {}).get("signals"))


def _notify_captured(bus, signals) -> None:
    """Best-effort server-side phone push on new captured signals.

    Shared by ``refresh_captured`` and the ``captured_reprice`` command path so the
    notify logic is DRY. Never fatal — a notify failure must not stop the publish.
    First run after start seeds silently (see ``push_notify.notify_signals``)."""
    try:
        seed = push_notify.load_seen(bus, CACHE_NOTIFIED_CAPTURED) is None
        push_notify.notify_signals(bus, signals or [], kind="captured",
                                   seen_key=CACHE_NOTIFIED_CAPTURED, seed=seed)
    except Exception:  # noqa: BLE001
        log.exception("captured push-notify failed (non-fatal)")


def publish_captured_closed(bus) -> None:
    """Publish today's closed-captured outcomes view (``cache:options:captured_closed``).

    Read-only — published regardless of the auto-close toggle, since MANUAL closes
    land in ``signal_outcomes`` too (the EOD 'Captured — closed today' section reads
    this). ``compute.captured_closed_today`` is fully defensive."""
    data = compute.captured_closed_today()
    bus.cache_set(CACHE_CAPTURED_CLOSED, data)


def publish_captured_performance(bus) -> None:
    """Publish the captured score's rows (``cache:options:captured_perf``).

    Read-only, and published regardless of the auto-close toggle for the same
    reason ``publish_captured_closed`` is: MANUAL closes land in
    ``signal_outcomes`` too, so a score gated on auto-close would quietly stop
    counting the ones you closed yourself.

    ``compute.captured_performance`` is fully defensive - it returns an empty
    row list rather than raising, so a bad read costs the EOD section its
    numbers and never the publish.
    """
    data = compute.captured_performance()
    bus.cache_set(CACHE_CAPTURED_PERF, data)


def publish_tracked(bus) -> None:
    """Publish the tracked structures' view (``cache:options:tracked``).

    Reads ``signals.db`` only - no Schwab call. ``tracked.view`` is defensive,
    and an unchanged view is a skipped write (it carries no clock of its own)."""
    bus.cache_set(CACHE_TRACKED, tracked.view(),
                  skip_unchanged=True)


def run_tracked_manage_and_publish(bus) -> None:
    """Settle, mark and exit the open tracked structures, then republish them.

    The scheduler's tracked tick. Writes outcomes to ``signals.db`` and never a
    paper book or a broker order; nothing here pushes to a phone, since a
    tracked row is a measurement and not a position."""
    res = tracked.manage_cycle()
    publish_tracked(bus)
    for c in (res or {}).get("closed") or []:
        log.info("tracked close: %s %s %s @ %s", c.get("symbol"),
                 c.get("strategy"), c.get("reason"), c.get("exit_val"))


# The two operator switches, on disk as well as in Redis. Redis was their only
# store, so a flush put each back to its default with nothing on screen to say
# so: the Settings page reads its own file and went on showing the operator's
# choice while the service acted on the default (audit AR-12).
TOGGLES_PATH = _OPTIONS_TOGGLES


def _saved_toggles() -> dict:
    """What the file holds, ``{}`` for a missing or unusable one. Never raises."""
    try:
        data = _json.loads(TOGGLES_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _save_toggle(name: str, enabled: bool) -> None:
    """Record one switch on disk, whole-file (temp + rename). Never raises: the
    switch still takes effect through Redis if the disk refuses."""
    try:
        data = _saved_toggles()
        data[name] = bool(enabled)
        TOGGLES_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = TOGGLES_PATH.with_name(f".{TOGGLES_PATH.name}.{os.getpid()}.tmp")
        try:
            tmp.write_text(_json.dumps(data, indent=2), encoding="utf-8")
            os.replace(tmp, TOGGLES_PATH)
        finally:
            try:
                tmp.unlink()
            except OSError:
                pass
    except Exception:  # noqa: BLE001
        log.exception("could not save the %s switch to %s", name, TOGGLES_PATH)


def _toggle(bus, cache_key: str, name: str, default: bool) -> bool:
    """One switch: Redis when it has an answer, else the saved file (and Redis
    is given the answer back), else ``default``."""
    try:
        env = bus.cache_get(cache_key)
    except Exception:  # noqa: BLE001
        env = None
    if env is not None:
        return bool((env.payload or {}).get("enabled", default))
    saved = _saved_toggles().get(name)
    if not isinstance(saved, bool):
        return default
    try:
        bus.cache_set(cache_key, {"enabled": saved})
    except Exception:  # noqa: BLE001
        pass
    return saved


def autoclose_enabled(bus) -> bool:
    """Whether captured auto-close is enabled. Defaults **True** when neither
    Redis nor the saved file has an answer — so only an EXPLICIT off (from the
    Settings toggle write-through) disables the cycle."""
    return _toggle(bus, CACHE_AUTOCLOSE_ENABLED, "autoclose", True)


def manual_paper_lifecycle_enabled(bus) -> bool:
    """Whether the MANUAL paper account has opted into the captured-style
    break-even lifecycle (arm at +50% credit, ride under a break-even stop).
    Defaults **False** when neither Redis nor the saved file has an answer —
    the INVERSE of ``autoclose_enabled`` — so only an EXPLICIT on (from the
    Settings toggle write-through) opts in."""
    return _toggle(bus, CACHE_MANUAL_PAPER_LIFECYCLE, "manual_paper_lifecycle", False)


def _notify_captured_closes(bus, closed) -> None:
    """Best-effort record of the cycle's auto-closes (never fatal).

    The refreshed open + closed views already repaint the GUI; this logs each close
    (symbol / reason) so the server trace shows what the unattended cycle did."""
    for c in closed or []:
        log.info("captured auto-close: %s %s @ %s",
                 c.get("symbol"), c.get("reason"), c.get("exit_val"))


def run_captured_manage_and_publish(bus) -> None:
    """Run the captured auto-manage cycle then republish the open + closed views.

    Reprices/arms/auto-closes the OPEN captured signals
    (``compute.run_captured_manage_cycle`` — paper-only, writes outcomes, never a
    broker order), republishes the open-signals view (``refresh_captured`` — which
    also phone-pushes any NEW signal) and the closed-today view
    (``publish_captured_closed``). Run by the scheduler's 5-min captured-manage
    tick (the ``captured_manage`` command, which nothing sent, went in audit DC-405). Each close is logged
    best-effort; a notify failure never blocks the publishes."""
    res = compute.run_captured_manage_cycle()
    refresh_captured(bus)
    publish_captured_closed(bus)
    publish_captured_performance(bus)
    try:
        _notify_captured_closes(bus, (res or {}).get("closed"))
    except Exception:  # noqa: BLE001
        log.exception("captured close notify degraded (non-fatal)")


def remove_closed_from_captured(bus, signal_id) -> None:
    """Republish the captured view with one signal removed, PRESERVING live marks.

    Used after a manual close instead of ``refresh_captured``: it drops just the
    closed ``signal_id`` from the CURRENT cached view (which may carry the live
    marks merged by a prior ``captured_reprice`` / "Refresh marks (live)") and
    republishes. This keeps the remaining rows' live marks intact — closing one
    trade no longer reverts the whole table to the persisted (pre-refresh) view.
    Falls back to a full persisted ``refresh_captured`` when no cached view exists
    yet (cold start), so the table is still correct."""
    env = bus.cache_get(CACHE_CAPTURED)
    if env is None or not isinstance(env.payload, dict):
        refresh_captured(bus)
        return
    signals = env.payload.get("signals") or []
    kept = [s for s in signals if s.get("signal_id") != signal_id]
    _publish_captured(bus, kept)


def refresh_gamma(bus, symbol="$SPX") -> None:
    """Compute the Gamma snapshot for ``symbol``, cache it, publish an event.

    No strict contract: the snapshot is a loosely-shaped read-only dict (per-view
    data/summary/walls/flip/history + term grid) that only the Gamma page
    consumes, and ``compute.gamma_snapshot`` is defensive. When the chain fetch
    fails it returns None — we cache a graceful-empty view (``{"symbol", views:{}}``)
    so the page shows a "no data" state instead of staling on a prior symbol's
    snapshot.

    A symbol the public live screens name lands in its published key too — the
    snapshot is already computed, so that write costs no chain fetch and no engine
    pass, and it keeps the public screen fresh on this path (the ``gamma_refresh``
    command and the startup seed) for free."""
    snap = _futures_last_good(bus, symbol, _gamma_snapshot_or_empty(symbol))
    _publish_gamma(bus, snap, symbol, targets=_gamma_targets(symbol))


def futures_last_good_key(symbol):
    """The key keeping a future's last snapshot that built, or None for any
    symbol that is not one of ``shared.symbols.futures_gamma_symbols()``. Built
    from the symbol WITHOUT its slash (``/ES`` -> ``...:ES``). Private: no
    public screen reads it."""
    from shared import symbols as _symbols
    sym = str(symbol or "").strip().upper()
    if sym not in _symbols.futures_gamma_symbols():
        return None
    return f"cache:options:gamma_futures_last:{sym.lstrip('/')}"


def _futures_last_good(bus, symbol, snap, now=None) -> dict:
    """A future's snapshot, kept or stood in for (Rulings I and K of the
    futures build).

    The proxy refuses a futures chain whenever the future is not trading (the
    16:00-17:00 halt, the weekend, a holiday), and a snapshot needs a chain to
    build. So each one that builds is written to ``futures_last_good_key``
    BEFORE ``_publish_gamma`` pops its history rows, and while the future is
    NOT trading (``market_calendar.in_futures_window(now)`` is False) that copy
    is served unchanged, its ``futures_session`` naming the session it shows.
    Inside the window an empty build stays empty -- a feed gap mid-session
    (tastytrade silent, not warm, a refused band) shows the honest blank, never
    an unlabelled picture hours old -- and the kept copy is left as it was.
    Redis survives a service restart; after a Redis flush the page is blank
    until the future next trades. Any other symbol passes through untouched.
    ``now`` defaults to the scheduler's clock."""
    key = futures_last_good_key(symbol)
    if key is None:
        return snap
    if snap.get("views"):
        try:
            bus.cache_set(key, snap)
        except Exception:
            _degrade.degraded("options.futures_last_good", detail=symbol)
        return snap
    if now is None:
        from services.options_svc import scheduler
        now = scheduler._market_now()
    if mc.in_futures_window(now):
        return snap
    try:
        env = bus.cache_get(key)
    except Exception:
        _degrade.degraded("options.futures_last_good", detail=symbol)
        return snap
    kept = env.payload if env is not None else None
    if isinstance(kept, dict) and kept.get("views") and kept.get("symbol") == snap.get("symbol"):
        log.info("gamma %s: not trading; serving the last good snapshot "
                 "(session %s)", symbol, kept.get("futures_session"))
        return kept
    return snap


def refresh_gamma_published(bus, symbol) -> None:
    """Publish ONLY ``symbol``'s per-symbol key, for the public live screens.

    The private page's shared key is deliberately untouched: a public screen must
    never move the symbol under the app someone is trading from."""
    _publish_gamma(bus, _gamma_snapshot_or_empty(symbol), symbol,
                   targets=_gamma_pub_targets(symbol))


def refresh_gamma_hot(bus, symbol) -> bool:
    """Publish one HOT symbol of the public Gamma page; return whether it did.

    Built ONLY from the chain this tick's collect kept for it, and without Term
    (the public page has none): a hot symbol must cost no Schwab call. With no
    kept chain -- the collect failed for it, or it was granted after the tick
    took its hot set -- it is skipped this minute, never fetched."""
    chain = compute._take_tick_chain(symbol)
    if chain is None:
        log.info("public gamma %s: no kept chain this tick; skipped", symbol)
        return False
    snap = compute.gamma_snapshot(symbol, chain=chain, with_term=False)
    if snap is None:
        snap = {"symbol": symbol, "spot": None, "dte": None, "views": {},
                "term": {}}
    _publish_gamma(bus, snap, symbol, targets=_gamma_pub_targets(symbol))
    return True


def _gamma_snapshot_or_empty(symbol) -> dict:
    """The snapshot, or the graceful-empty view when the chain fetch failed.

    ``compute.gamma_snapshot`` returns None then; caching this shape makes the
    page show its "no data" state instead of staling on another symbol's
    snapshot — which for a published key is the difference between an honest
    blank screen and one labelled SPY showing $SPX."""
    snap = compute.gamma_snapshot(symbol)
    if snap is None:
        snap = {"symbol": symbol, "spot": None, "dte": None, "views": {}, "term": {}}
    from services.options_svc import futures_matrix
    from shared import feeds_config
    if futures_matrix.is_future(symbol):
        # What the page words its note from: how far from the price the strikes
        # are kept, and which feed they came from. An equity payload gets neither.
        snap = {**snap, "banded_pct": feeds_config.section("futures")["band_pct"],
                "feed": "tastytrade"}
    return snap


# A publish target: (main key, per-view history key builder, the views
# whose history it wants). ``None`` for the last means EVERY view — the private
# page has a picker, so every view it can be switched to must have its rows.
_GAMMA_PRIVATE_TARGET = (CACHE_GAMMA, gamma_history_key, None)


def _gamma_pub_target(symbol):
    return (gamma_pub_key(symbol),
            lambda view: gamma_pub_history_key(symbol, view),
            published_gamma_history_views(symbol))


def _gamma_hot_ttl() -> int:
    return public_gamma.hot()["keep_min"] * 60


def _gamma_pub_targets(symbol, hot=None):
    """Every PUBLIC destination of one symbol's snapshot.

    A permanent symbol ($SPX, SPY, QQQ) gets its published key with the views
    PUBLISHED_GAMMA_HISTORY_VIEWS lists. A hot symbol (``hot``, default the
    running tick's hot set) gets the public page's views, TTL'd: all of them
    plus the main key for a visitor-picked symbol, only the missing views for a
    permanent one."""
    if hot is None:
        hot = gamma_public.tick_symbols()
    sym = str(symbol).strip().upper()
    out = []
    permanent = is_published_gamma_symbol(sym)
    if permanent:
        out.append(_gamma_pub_target(symbol))
    if sym in {str(h).strip().upper() for h in hot}:
        views = frozenset(public_gamma.HISTORY_VIEWS)
        history = (lambda view: gamma_pub_history_key(sym, view))
        if permanent:
            extra = views - published_gamma_history_views(sym)
            if extra:
                out.append((None, history, extra, _gamma_hot_ttl()))
        else:
            out.append((gamma_pub_key(sym), history, views,
                        _gamma_hot_ttl()))
    return tuple(out)


def _gamma_targets(symbol):
    """Where a snapshot computed FOR THE PRIVATE PAGE should land: its shared key,
    plus the symbol's published keys when a public screen names that symbol or
    the public Gamma page holds it hot."""
    return (_GAMMA_PRIVATE_TARGET,) + _gamma_pub_targets(symbol)


def _publish_gamma(bus, snap, symbol, *, targets) -> None:
    """Write the history keys FIRST, then the slim main payload.

    That order matters: the page reacts to the MAIN key's version bump and then
    reads the history it needs, so history-already-written is the only skew it can
    observe. The reverse order would hand it a new snapshot pointing at rows that
    have not landed yet. Within one symbol a stale history is benign anyway (the
    rows are append-only for the session); across symbols it would be wrong, which
    is why every history payload carries the symbol for the page to check.

    A view the snapshot does not carry is published EMPTY rather than skipped --
    leaving the previous symbol's rows in the key would let the page pair them
    with this symbol's bars.

    ``targets`` — the ``(main key, per-view history key builder, wanted
    views)`` tuples this snapshot goes to. It is a LIST rather than a second call
    per destination because the history rows are POPPED out of the snapshot here:
    a second call would find them already gone and would publish empty rows over
    good ones. The pop is UNCONDITIONAL for the same reason it always was — a
    target that wants no history still must not carry the rows inline, which is
    the 4.99 MB payload the 2026-08-20 split removed.
    """
    views = snap.get("views")
    rows_by_view, band_by_view = {}, {}
    if isinstance(views, dict):
        for view in set(GAMMA_HISTORY_VIEWS) | set(views):
            entry = views.get(view)
            rows = entry.pop("history", None) if isinstance(entry, dict) else None
            rows_by_view[view] = rows or []
            # The view's projected afternoon travels WITH its rows (the page reads
            # only the view on screen), never in the main key.
            band_by_view[view] = (entry.pop("forward", None)
                                  if isinstance(entry, dict) else None)
    for target in targets:
        main_key, history_key, wanted = target[:3]
        # A fourth element is a TTL for every key the target writes (the public
        # Gamma page's hot symbols). A main key of None writes history only: a
        # lease on a permanent symbol adds views, never a second main write.
        ttl = target[3] if len(target) > 3 else None
        for view, rows in rows_by_view.items():
            if wanted is not None and view not in wanted:
                continue      # no screen draws it — see PUBLISHED_GAMMA_HISTORY_VIEWS
            bus.cache_set(history_key(view),
                          {"symbol": symbol, "view": view, "rows": rows,
                           "forward": band_by_view.get(view)},
                          skip_unchanged=True, ttl=ttl)
        if main_key is None:
            continue
        bus.cache_set(main_key, snap, ttl=ttl)


def _current_gamma_symbol(bus) -> str:
    """The symbol currently in the cached Gamma snapshot ($SPX when nothing is
    cached / on any read failure). Shared by the same-tick collect→refresh pair
    so both agree on which symbol's chain to capture + refresh."""
    try:
        env = bus.cache_get(CACHE_GAMMA)
        return ((env.payload if env else None) or {}).get("symbol") or "$SPX"
    except Exception:  # noqa: BLE001
        return "$SPX"


def refresh_gamma_current(bus) -> None:
    """Refresh the Gamma snapshot for the symbol CURRENTLY in the cache, so the
    intraday heatmap + candles stay current server-side even when no Gamma page is
    open. Driven on the GEX-collection cadence (every 2 min in-window): without it
    the gamma cache only refreshed while a page was open (its 120 s timer) / at
    startup, so after a gap the heatmap showed a stale, cut-off session on next load.

    Reads the symbol from the cached snapshot so it NEVER forces a fixed $SPX (which
    would reintroduce the symbol-revert bug); falls back to $SPX only when nothing is
    cached. Defensive — ``refresh_gamma`` is itself guarded.

    It also refreshes the PUBLISHED per-symbol keys the public live screens read,
    on this same tick and in this same function, because that is what makes them
    free: the collector has just stashed all three chains and the stash is
    consume-once, so a second pass over the same symbols would find it empty and
    go back to Schwab. Each symbol is computed exactly ONCE — the common case
    (the private page parked on $SPX, which is also published) writes one
    snapshot to both key families rather than computing it twice. Per symbol
    guarded: one symbol's proxy failure must not cost the other two their
    screens."""
    current = _current_gamma_symbol(bus)
    try:
        refresh_gamma(bus, current)
    except Exception:
        _degrade.degraded("options.refresh_gamma", detail=current)
    for symbol in PUBLISHED_GAMMA_SYMBOLS:
        if symbol.upper() == str(current).strip().upper():
            continue        # already written by refresh_gamma, via _gamma_targets
        try:
            refresh_gamma_published(bus, symbol)
        except Exception:
            _degrade.degraded("options.refresh_gamma_published", detail=symbol)
    # The public Gamma page's hot symbols -- the set this tick's collect
    # captured chains for (gamma_public.begin_tick), so each is built from a
    # kept chain. The current and permanent ones were written above.
    for symbol in gamma_public.tick_symbols():
        if (symbol.upper() == str(current).strip().upper()
                or is_published_gamma_symbol(symbol)):
            continue
        try:
            refresh_gamma_hot(bus, symbol)
        except Exception:
            _degrade.degraded("options.refresh_gamma_hot", detail=symbol)


def collect_gex_history(bus=None) -> None:
    """Write one round of intraday GEX/Charm/DEX/Vanna (+term) snapshots.

    Tier-2 owner of intraday history collection — replaces the standalone
    ``gex_collector.py`` window so collection runs whenever this service is up
    (driven by ``scheduler.gex_due`` on a 5-min cadence within market hours).
    This is a pure write to the on-disk Tier-3 history store
    (``gex_history.db``); the Gamma page reads that history live on its own
    refresh, so there is no Redis cache view to publish here. ``bus`` is accepted
    only for handler-signature uniformity with the other scheduler-invoked
    refreshers. Guarded by the caller; ``compute.collect_gex_snapshots`` is
    itself defensive (per-symbol failures are logged, not raised).

    After collection, publishes the views built FROM the rows just written, so they
    ride the SAME 1-min tick: flow-skew (``cache:options:flow_skew``), the flow
    alerts, the Options Matrix (``cache:options:matrix``) and the Net Prem series
    (``cache:options:net_premium``). Each is its own best-effort block — a failure
    must never affect the collection that already succeeded, nor the sibling
    publishes (and ``bus`` is None for legacy callers, which skip all of them).

    The currently-viewed gamma symbol's chain is CAPTURED during the poll (see
    ``compute.collect_gex_snapshots(capture_symbols=…)``) so the same tick's
    ``refresh_gamma_current`` reuses it instead of refetching it seconds later.
    The three PUBLISHED symbols ride the same capture for the same reason: they
    are all in ``config/symbols.toml`` ``[collection] base``, so the poll fetches
    their chains anyway and the published snapshots cost no Schwab call. Leaving
    one out of the capture set would cost it ~440 /chains a day.

    The public Gamma page's HOT symbols join the capture set too, taken ONCE
    here (``gamma_public.begin_tick``) so the refresh that follows builds exactly
    the symbols whose chains were kept -- every dropdown symbol is in the
    collection, so that also costs no Schwab call."""
    capture = None
    if bus is not None:
        try:
            hot = set(gamma_public.begin_tick(bus))
        except Exception:
            log.exception("gamma_public begin_tick degraded")
            hot = set()
        capture = ({_current_gamma_symbol(bus)} | set(PUBLISHED_GAMMA_SYMBOLS)
                   | hot)
    compute.collect_gex_snapshots(capture_symbols=capture)
    _shadow_check(bus)
    if bus is not None:
        try:
            publish_flow_skew(bus)
        except Exception:
            log.exception("publish_flow_skew after collect degraded")
        try:
            _started = time.perf_counter()
            run_flow_alerts(bus)
            _time_alerts(_started)
        except Exception:
            log.exception("run_flow_alerts after collect degraded")
        try:
            publish_matrix(bus)
        except Exception:
            log.exception("publish_matrix after collect degraded")
        try:
            publish_net_premium(bus)
        except Exception:
            log.exception("publish_net_premium after collect degraded")


def collect_futures_gex(bus=None, now=None) -> None:
    """One /ES and /NQ gamma round (``futures_collect.collect``), driven by
    ``scheduler.futures_gex_due``. Only the four dealer views are written: no
    flow alert, net premium or HIRO work follows, as none runs for a future.

    The publishes run only when ``[futures] gamma`` is ``show`` (in ``collect``
    no page shows a future, so there is nothing to refresh), and only while the
    equity collection is NOT running (overnight, and the tail from its stop to
    the 16:00 halt): while it runs, its own branch publishes the matrix (which
    then carries the futures rows) and refreshes the symbol on screen every
    minute, so each publish has one owner. Then: the matrix and the Gamma
    dropdown, each its own guarded block. The Gamma snapshot is refreshed
    only when the symbol on screen IS a future: ``refresh_gamma_current`` would
    also rebuild the equity symbols the equity collection already refreshes
    every minute, and at night, with no equity chain stashed, refetch each from
    Schwab every five minutes."""
    from services.options_svc import futures_collect
    from shared import feeds_config, symbols as _symbols
    from services.options_svc import scheduler
    futures_collect.collect()
    if bus is None or feeds_config.futures_gamma() != "show":
        return
    if scheduler.equity_gex_open(now or scheduler._market_now()):
        return
    for publish in (publish_matrix, publish_gamma_symbols):
        try:
            publish(bus)
        except Exception:
            log.exception("%s after futures collect degraded", publish.__name__)
    current = _current_gamma_symbol(bus)
    if str(current).strip().upper() in _symbols.futures_gamma_symbols():
        try:
            refresh_gamma(bus, current)
        except Exception:
            _degrade.degraded("options.refresh_gamma", detail=current)


CACHE_FEED_SHADOW = "cache:feed:shadow"


def _time_alerts(started) -> None:
    """In the raw feed's ``tee``, record what the flow alerts cost this minute:
    the deriver runs them for every minute it works through."""
    from shared import feed_config
    if feed_config.mode() == "tee":
        from services.options_svc import raw_shadow
        raw_shadow.record_cost("alerts", (time.perf_counter() - started) * 1000.0)


def _shadow_check(bus) -> None:
    """In the raw feed's ``tee``, compare the minute just collected with a
    re-derivation from the raw store (on the shadow's own thread), and publish
    the running counters to ``cache:feed:shadow``. Never raises; costs nothing
    outside ``tee``."""
    from services.options_svc import raw_shadow
    from shared import feed_config
    if feed_config.mode() != "tee":
        return
    try:
        raw_shadow.submit_latest()
        if bus is not None:
            bus.cache_set(CACHE_FEED_SHADOW, raw_shadow.stats())
    except Exception:
        log.exception("raw shadow check degraded")


def _alert_now():
    """Now, in CT, for the flow-window gate. Its own hook so tests can pin it
    (the options_svc conftest pins it suite-wide, so no test depends on the
    wall clock)."""
    return _dt.datetime.now(mc.CT)


def _half_day_flow_stop(now):
    """When flow detection stops on ``now``'s day if it is a half day, else
    ``None``: the early close plus the tail an ordinary day has between its
    15:00 close and the collection stop (20 minutes as shipped; index options
    trade for 15 of them). Exclusive, as the collection stop is. A naive ``now``
    is Central."""
    day = (now.replace(tzinfo=mc.CT) if now.tzinfo is None else now.astimezone(mc.CT)).date()
    early = mc.early_close_on(day)
    if early is None:
        return None
    _start, stop = mc.window_bounds("collection")
    tail = _dt.datetime.combine(day, stop, tzinfo=mc.CT) - mc.regular_close_on(day)
    return early + max(tail, _dt.timedelta(0))


def _flow_window_open(now=None) -> bool:
    """Whether flow DETECTION (and the flow-skew publish) may run right now.

    The predicate is ``mc.in_collection_window(now)`` with ``eth_eligible``
    left FALSE — i.e. 08:00–15:20 CT on a trading day, the collection window as
    it stands *without* extended hours. That is exactly the set of moments
    ``run_flow_alerts`` can be reached in today (its only caller is
    ``collect_gex_history`` ← ``scheduler.gex_due`` ← ``in_collection_window(…,
    eth_eligible=True)``), so this gate is **provably inert before the
    activation date** and only ever closes over the newly-added GTH stretch
    (06:30–08:00 CT).

    **Why not the REGULAR session (08:30–15:00), and why not the push window?**
    Both would be a live regression. ``send_flow_alert`` has NO market-hours
    gate — the ``market_hours_only`` / ``_in_market_hours`` check lives in
    ``push_notify.notify_signals`` (scanner + captured signals) and
    ``sentiment_svc.state_alert``, neither of which is on the flow path. So
    flow alerts detect AND push across the whole 08:00–15:20 window today;
    narrowing to 08:30–15:00 would silently delete the first 30 and last 20
    minutes of a working feature.

    **Why gate DETECTION rather than emission.** The cooldown map doubles as a
    day-scoped seen-set and is mutated the moment a signal is *detected*
    (``flow_alerts.detect_flow_alerts`` writes ``cooldowns[key]`` in place; the
    UOA loop writes ``cooldowns[cid]`` before pushing). A signal detected at
    06:45 with only the push suppressed would be marked seen and would never
    fire again — not during GTH, and not at the open. Gating emission alone
    destroys the alert; gating detection defers it.

    ``[alerts].fire_in_extended_hours = true`` (``config/sessions.toml``,
    default false) opts back in for GTH and Curb.

    **A half day** (``[early_close]``) ends the window with its close: the same
    tail past the close as any other day (``_half_day_flow_stop``), 12:20 CT for
    a 12:00 close, and no Curb after it. Collection itself still runs to 15:20
    on a half day, so without this the detectors read a closed market's chains
    for three hours (2026-12-24: alerts pushed until past 13:15)."""
    now = now if now is not None else _alert_now()
    stop = _half_day_flow_stop(now)
    if stop is not None and now >= stop:
        return False
    if mc.in_collection_window(now):
        return True
    return mc.alerts_fire_in_extended_hours() and mc.is_extended_hours(now)


def publish_flow_skew(bus) -> None:
    """Compute the per-index flow-skew view and publish it to the bus.

    No strict contract: the view is a small read-only dict keyed by index symbol
    (``{symbol: {rr_25d, rr_delta, call_vol, put_vol, ts}}``) that the sentiment
    service consumes defensively, and ``compute.flow_skew_view`` is already fully
    defensive (any failure degrades to ``{}``). Guarded so a bus hiccup never
    escapes into the caller.

    Skipped outside ``_flow_window_open`` (i.e. during GTH). The view is built
    from ``$SPX``/``SPY``/``QQQ``, but **only ``$SPX`` is ETH-eligible**, and
    ``gex_history_db.latest_skew_by_symbol`` has no date filter — so a GTH
    publish would emit a MIXED-FRESHNESS payload: a fresh ``rr_delta`` computed
    off thin 06:30 GTH prints for ``$SPX`` beside ``SPY``/``QQQ`` frozen at
    yesterday's 15:19 close, all presented as one current snapshot to the
    five-state classifier's aggression axis. Skipping simply leaves yesterday's
    value cached until the 08:00 tick republishes it fresh — exactly what
    happens overnight today."""
    if not _flow_window_open():
        return
    try:
        view = compute.flow_skew_view()
        bus.cache_set(CACHE_FLOW_SKEW, view)
    except Exception:
        log.exception("publish_flow_skew degraded")


def _cache_payload(bus, key):
    """Unwrap ``bus.cache_get(key).payload`` → the raw payload (or None if absent)."""
    env = bus.cache_get(key)
    return env.payload if env is not None else None


def publish_matrix(bus) -> None:
    """Assemble the Options Matrix view and publish it to the bus.

    Rides the 1-min GEX tick right after the flow-skew + flow-alert publishes,
    reusing the rows ``collect_gex_snapshots`` just wrote to ``gex_history.db``.
    Feeds ``compute.build_matrix`` the scan_day day-union + the flow-alert cooldown
    SEEN-MAP (``cache:options:flow_alert_cooldowns`` — the uncapped daily record of
    distinct flow-alert events per symbol, so the Flow column reflects the true daily
    count rather than the ``cache:options:flow_alerts`` rolling list, capped at
    ``_FLOW_ALERTS_MAX`` = 300).
    That builder is fully defensive (a DB-connect failure degrades to empty rows).
    ``skip_unchanged`` so an unchanged matrix doesn't wake GUI version-pollers.
    Guarded so a matrix failure never escapes into the caller (the 1-min GEX
    collection + the flow-alert publish must be unaffected)."""
    try:
        # scheduler imports handlers at its module top, so import it lazily here to
        # avoid a module-top import cycle.
        from services.options_svc import scheduler
        today = _today_ct()
        session_date = scheduler.active_session_date()
        now_ts = int(time.time())
        scan_day = _cache_payload(bus, CACHE_SCAN_DAY)
        flow_cooldowns = _cache_payload(bus, _FLOW_COOLDOWN_KEY)
        view = compute.build_matrix(
            scan_day, flow_cooldowns, today, session_date, now_ts)
        _cache_matrix(bus, view)
    except Exception:
        log.exception("publish_matrix degraded")


def publish_net_premium(bus) -> None:
    """Assemble the Net Prem view and publish it to the bus.

    Rides the 1-min GEX tick right after ``publish_matrix``, over the rows
    ``collect_gex_snapshots`` just wrote. ``compute.build_net_premium`` is fully
    defensive about DATA (a DB failure degrades to an empty-series payload with
    ``error`` set). Guarded so a net-premium failure never escapes into the caller
    — the collection and the earlier publishes must be unaffected.

    **Its own DB read, deliberately.** ``build_matrix`` has just read the same six
    flow columns over an overlapping symbol set, so it is tempting to hand those
    rows over instead. Three reasons not to.

    1. **The universes are independently sourced and need not overlap.**
       ``net_premium.GROUPS`` is a static hardcoded tuple, while
       ``compute._matrix_symbols()`` derives from
       ``gex_collector.collection_symbols()`` (the index base ∪ the *gitignored*
       ``Top 20.xlsx``) and degrades to ``[]`` when that import fails. They happen
       to be equal locally (27 each), but on a fresh clone — or any watchlist
       edit — this view's symbols are a strict SUPERSET, so sharing would starve
       it of most of its lines year-round.
    2. **They are not the same rows.** Matrix reads ``session_date`` while net
       premium reads ``_display_session_date(now, …)``, and between the 08:00
       collection start and the 08:30 RTH open those DIFFER by a day — sharing
       would silently plot the wrong session in exactly the window this view is
       most fragile in.
    3. **Independence.** A matrix build failure returns early with ``error`` and
       no rows, which would then take this view down with it.

    The duplicated read is six narrow columns over an indexed range (no grid blob)
    for 27 symbols — cheap enough that correctness and isolation win.

    **No ``skip_unchanged``** (unlike ``publish_matrix``): it could not fire, for two
    independent reasons. The payload carries a fresh ``ts`` from every build, so the
    comparison never matches; and even ignoring ``ts``, the sole caller is
    ``collect_gex_history`` under ``scheduler.gex_due`` (08:00–15:20 CT), so this only
    ever runs inside the window where the series gains a row every minute. There is
    nothing to suppress — the flag would only add a full cache read plus a deep
    compare of a many-thousand-point series on every tick of a branch that has
    historically dropped slots under load.

    A payload that fails the ``NetPremiumSnapshot`` gate is logged as an ERROR
    naming the contract and NOT cached. That loudness is the point: this publish
    sits inside a try/except, so a quiet skip would reach the user as an empty
    chart — indistinguishable from "not collected yet", which is the honest state
    of several of these series for a while after ship."""
    try:
        # scheduler imports handlers at its module top, so import it lazily here to
        # avoid a module-top import cycle.
        from services.options_svc import scheduler
        # ONE clock read, threaded into both consumers (mirrors compute.gamma_snapshot):
        # active_session_date and build_net_premium's RTH crop straddle the 08:00 and
        # 08:30 boundaries, and reasoning about those is only sound if they agree on
        # the instant. active_session_date returns a datetime.date OBJECT — pass it
        # through untouched; build_net_premium raises TypeError on a string by design.
        now = scheduler._market_now()
        view = compute.build_net_premium(scheduler.active_session_date(now), now=now)
        # The constructor IS the gate: every field carries a default (so a missing
        # key validates) and _Base inherits pydantic's extra="ignore" (so an engine
        # extra is dropped rather than cached). A non-dict return raises TypeError at
        # the ** expansion and lands on the same handler. The write hangs off ``else``
        # so "publish only on a clean payload" is structural, not inferred.
        try:
            snap = NetPremiumSnapshot(**view)
        except Exception:
            log.exception("net-premium payload could not be validated against "
                          "NetPremiumSnapshot — NOT publishing (shape regression)")
        else:
            bus.cache_set(CACHE_NET_PREMIUM, snap.model_dump())
    except Exception:
        log.exception("publish_net_premium degraded")


def _live_feed_of():
    """``gex_collector.last_feed`` for the alert record, or None if the engine
    cannot be imported (the record then stores NULL = Schwab). Lazy for the
    same reason as ``_flow_alert_symbols``."""
    try:
        import gex_collector
        return gex_collector.last_feed
    except Exception:
        return None


def _flow_alert_symbols():
    """The collected universe to run flow alerts over. Defensive → [].

    ``gex_collector`` (options-scanner) is imported LAZILY — ``compute`` (imported
    at module top) has already put OPTIONS_SCANNER on ``sys.path``, and the lazy
    import avoids binding process-wide module names at handler-module import time
    (the documented cross-app collision discipline).

    This derives from the SAME ``collection_symbols()`` the Net Prem view needs,
    so the 2026-08-05 additions to ``gex_collector.SYMBOLS`` (the 11 SPDR sectors
    + IWM/DIA + the ten mega-caps) also widened the UOA + crossover push to
    Discord/Telegram. The user was asked and CHOSE to keep sector alerts — "a
    large XLE or XLF sweep is a real rotation signal".

    **If they ever prove too noisy, exclude them HERE — do NOT remove them from
    ``gex_collector.SYMBOLS``.** The Net Prem view reads those same collected
    rows, so dropping them from collection would silently empty its entire SPDR
    Sectors group: eleven blank lines, no error, no log. This function is the
    right cut point precisely because it is downstream of collection.
    """
    try:
        import gex_collector
        # $VIX-options premium crossovers are noise (mirrors the gamma symbol
        # dropdown, which also drops $VIX) — exclude it from the flow universe.
        return [s for s in gex_collector.collection_symbols() if s != "$VIX"]
    except Exception:
        log.exception("flow-alert symbol list degraded")
        return []


def _load_flow_series_for(conn, symbol, limit):
    """The trailing ``limit`` flow rows for one symbol over an already-open
    read-only connection (the caller owns it). Bounded — the detectors need only
    the last ~22 rows, not the whole day. Defensive → []."""
    try:
        import gex_history_db as gh
        return gh.load_flow_tail(conn, symbol, limit)
    except Exception:
        log.debug("load_flow_tail degraded for %s", symbol, exc_info=True)
        return []


def _load_spot_flip_for(conn, symbol):
    """The most-recent (ts, spot, flip) for a symbol's gex view over an already-open
    read-only connection. Defensive → None."""
    try:
        import gex_history_db as gh
        return gh.latest_spot_flip(conn, symbol)
    except Exception:
        log.debug("latest_spot_flip degraded for %s", symbol, exc_info=True)
        return None


def _run_gamma_flip(conn, cfg, bus, today, cooldowns, now_ts, universe):
    """Detect dealer gamma-regime flips (spot crossing the flip level) for the
    configured symbols and return a list of fresh alert dicts. Persists the
    per-symbol regime state; honors a per-symbol cooldown. Best-effort → []."""
    gf = flow_alerts.section(cfg, "gamma_flip")
    if not gf.get("enabled", True) or conn is None:
        return []
    gf_symbols = gf.get("symbols") or list(universe)
    band = gf.get("band_pct", 0.0015)
    cd_sec = gf.get("cooldown_min", 60) * 60

    env = bus.cache_get(_GAMMA_REGIME_KEY)
    payload = env.payload if (env and isinstance(env.payload, dict)) else {}
    state = payload.get("map", {}) if payload.get("date") == today else {}

    out = []
    for sym in gf_symbols:
        row = _load_spot_flip_for(conn, sym)
        if not row:
            continue
        ts, spot, flip = row
        prev = state.get(sym)
        alert, new_regime = flow_alerts.detect_gamma_flip(sym, spot, flip, prev, band, ts)
        if alert:
            key = f"{sym}|gamma_flip"
            last = cooldowns.get(key)
            on_cd = isinstance(last, (int, float)) and (now_ts - last) < cd_sec
            if on_cd:
                continue        # suppress; keep prior state so it can fire post-cooldown
            cooldowns[key] = now_ts
            state[sym] = new_regime
            alert["id"] = f"{sym}|gamma_flip|{alert['side']}|{int(ts)}"
            alert["text"] = flow_alerts.alert_text(alert)
            out.append(alert)
        else:
            state[sym] = new_regime

    bus.cache_set(_GAMMA_REGIME_KEY, {"date": today, "map": state}, skip_unchanged=True)
    return out


def _load_hiro_today(conn, symbol, day):
    """The stored hiro_minutes rows for one symbol on ``day`` (the CT session
    date, passed explicitly rather than the host's local date), ASC, over an
    already-open read-only connection. Defensive → []."""
    try:
        import gex_history_db as gh
        return gh.load_hiro_day(conn, symbol, day)
    except Exception:
        log.debug("load_hiro_day degraded for %s", symbol, exc_info=True)
        return []


def _load_hiro_prior(conn, symbol, n, day):
    """The last ``n`` stored sessions strictly before ``day`` (the CT session
    date) for one symbol, newest first. Defensive → []."""
    try:
        import gex_history_db as gh
        return gh.load_hiro_prior_sessions(conn, symbol, n, before=day)
    except Exception:
        log.debug("load_hiro_prior_sessions degraded for %s", symbol, exc_info=True)
        return []


# The prior-session HIRO baseline cannot change within a day, and recomputing it
# (5 sessions x ~390 rows of O(n^2) window sums) cost ~0.15 s a tick for four
# symbols. Keyed (symbol, today, window_min, baseline_sessions); ONLY a usable
# prior sigma is stored. A None (too little history) is never cached: today's
# fallback moves every minute, and it must not hide history that arrives later.
_HIRO_SIGMA_MEMO: dict = {}
_HIRO_SIGMA_LOCK = threading.Lock()


def reset_hiro_sigma_memo():
    """Drop the per-day prior-sigma memo (test helper)."""
    with _HIRO_SIGMA_LOCK:
        _HIRO_SIGMA_MEMO.clear()


def _hiro_sigma(conn, sym, rows, h, today, day):
    """A symbol's baseline sigma: the memoized prior-session sigma when there is
    one, else today's own full windows (``hiro.baseline_sigma`` with no prior).
    ``today`` is the CT date string (the memo key), ``day`` the same as a date."""
    key = (sym, today, int(h["window_min"]), int(h["baseline_sessions"]))
    with _HIRO_SIGMA_LOCK:
        cached = _HIRO_SIGMA_MEMO.get(key)
    if cached is not None:
        return cached
    prior = _load_hiro_prior(conn, sym, int(h["baseline_sessions"]), day)
    sigma = hiro.prior_sigma(prior, h)
    if isinstance(sigma, float) and math.isfinite(sigma) and sigma > 0:
        with _HIRO_SIGMA_LOCK:
            for k in [k for k in _HIRO_SIGMA_MEMO if k[1] != today]:
                del _HIRO_SIGMA_MEMO[k]
            _HIRO_SIGMA_MEMO[key] = sigma
        return sigma
    return hiro.baseline_sigma([], rows, h)


def _hiro_symbols(h):
    """The [hiro] symbols with collection's tolerance: a list/tuple of strings,
    a bare string as one symbol, anything else nothing."""
    raw = h.get("symbols")
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, (list, tuple)):
        return []
    return [s for s in raw if isinstance(s, str)]


def _run_hiro(conn, cfg, bus, today, cooldowns, now_ts):
    """HIRO-model Surge + Reversal for the [hiro] symbols; returns fresh alerts
    and publishes the small cache:options:hiro view. Best-effort -> [], never
    raises; one symbol's failure degrades and the next still runs.

    The reversal's seen marker is ``hiro_flip_seen:<SYM>`` -- deliberately with
    no ``|``: compute._count_flow_alerts reads every ``SYMBOL|...`` key in the
    cooldown map as one alert event (Hotness, the EOD briefing), so a marker is
    kept out of that shape rather than relying on a filter to skip it. The surge
    and flip COOLDOWN keys do NOT count either: _count_flow_alerts skips any key
    whose second segment starts with ``hiro_``, because HIRO is an unvalidated
    model that must not move a ranking until its daily report validates it.
    Design: docs/plans/2026-10-01-hiro-alert-design.md."""
    try:
        h = cfg.get("hiro") if isinstance(cfg, dict) else None
        if not isinstance(h, dict) or h.get("enabled") is not True or conn is None:
            return []
        # Every numeric key coerced ONCE, per key back to its default on a bad
        # value: a hand-edited cooldown_min = "30" would otherwise raise inside
        # the per-symbol loop and kill that symbol on every tick. The same
        # helper the daily report uses, so the two cannot read it differently.
        h = hiro.clean_cfg(h, flow_alerts._DEFAULTS["hiro"])
        symbols = _hiro_symbols(h)
        # Stamped on every alert so Tier 1 decides from the ALERT, never from
        # this service's config: ``quiet`` = unvalidated (no phone push, and the
        # Desk does not speak it); ``public`` = may appear on the public live
        # screens. Both fail closed: only a real True opens either.
        flags = {"quiet": h.get("push") is not True,
                 "public": h.get("public") is True}
        day = _dt.date.fromisoformat(today)     # the CT session date, not the host's
        flips_on = h.get("flip_enabled") is True
        not_before = None
        if flips_on:
            try:
                not_before = hiro.ct_ts(today, h.get("flip_not_before", "09:00"))
            except Exception:
                _degrade.degraded("options.run_hiro.flip_not_before",
                                  detail=repr(h.get("flip_not_before")))
                flips_on = False
    except Exception:
        _degrade.degraded("options.run_hiro.setup")
        return []

    out, view = [], {}
    for sym in symbols:
        try:
            rows = _load_hiro_today(conn, sym, day)
            if not rows:
                continue
            sigma = _hiro_sigma(conn, sym, rows, h, today, day)

            # id and text are built BEFORE the cooldown is set, so a failure in
            # between cannot burn a cooldown with no alert to show for it.
            a = hiro.detect_surge(sym, rows, sigma, h, now_ts=now_ts)
            if a:
                key = f"{sym}|hiro_surge|{a['side']}"
                if not flow_alerts._on_cooldown(cooldowns, key, now_ts,
                                                h["cooldown_min"] * 60):
                    a["id"] = f"{key}|{int(a['ts'])}"
                    a["text"] = flow_alerts.alert_text(a)
                    a.update(flags)
                    cooldowns[key] = now_ts
                    out.append(a)

            if flips_on:
                seen_key = f"hiro_flip_seen:{sym}"
                f = hiro.detect_flip(sym, rows, sigma, h, not_before,
                                     cooldowns.get(seen_key), now_ts=now_ts)
                if f:
                    cooldowns[seen_key] = f["ts"]       # seen once, fired or not
                    key = f"{sym}|hiro_flip"
                    if not flow_alerts._on_cooldown(cooldowns, key, now_ts,
                                                    h["flip_cooldown_min"] * 60):
                        f["id"] = f"{sym}|hiro_flip|{f['side']}|{int(f['ts'])}"
                        f["text"] = flow_alerts.alert_text(f)
                        f.update(flags)
                        cooldowns[key] = now_ts
                        out.append(f)

            view[sym] = hiro.symbol_view(rows, sigma, h)
        except Exception:
            _degrade.degraded("options.run_hiro", detail=sym)

    # Only once a symbol has a stored minute. No reader needs an empty dated
    # view: a reader must already gate on payload["date"] == today AND on each
    # symbol's own ts against the clock (a stalled collector also leaves a
    # today-dated view), and an empty one would pass the first check while
    # saying nothing. (With skip_unchanged an identical empty view would only
    # be a read-and-compare, so this is about meaning, not write cost.)
    if view:
        try:
            bus.cache_set(CACHE_HIRO, {"date": today, "symbols": view},
                          skip_unchanged=True)
        except Exception:
            _degrade.degraded("options.run_hiro.publish")
    return out


def _flow_now_ts():
    import time
    return int(time.time())


def run_flow_alerts(bus) -> None:
    """Detect + push + publish options-flow alerts (crossover + unusual activity) for
    the whole collected universe. Rides the 1-min GEX poll; best-effort, never raises.

    The cooldown map is persisted (day-scoped) in its own key so a fired signal
    doesn't re-push every minute; fresh alerts are pushed to the phone (best-effort)
    and appended to a day-scoped rolling list the webgui reads.

    Gated on ``_flow_window_open`` — DETECTION, not just the push. That gate sits
    ahead of the cooldown read for a reason: the cooldown map is the day-scoped
    seen-set and is mutated at detection time, so suppressing only the push would
    burn the signal instead of deferring it (see ``_flow_window_open``)."""
    try:
        cfg = flow_alerts.load_thresholds()
        if not cfg.get("enabled", True):
            return
        # Before ANY detection or cooldown mutation — see the docstring.
        if not _flow_window_open():
            return
        today = _today_ct()
        cd_env = bus.cache_get(_FLOW_COOLDOWN_KEY)
        cd_payload = cd_env.payload if (cd_env and isinstance(cd_env.payload, dict)) else {}
        cooldowns = cd_payload.get("map", {}) if cd_payload.get("date") == today else {}
        now_ts = _flow_now_ts()
        push_cfg = push_notify.load_config()
        # The crossover detector reads only the trailing rows (last-vs-prior premium);
        # UOA now rides the poll's on_chain stash, not the series. Load a small bounded
        # tail (a couple extra rows so a forward-only NULL-premium row can't hide the
        # crossover), never the whole day's ~440 rows/symbol every minute.
        tail_limit = _FLOW_CROSSOVER_TAIL

        # Capture the flow universe ONCE (excludes $VIX) and reuse it for both the
        # crossover loop and the UOA drain so both share the exact same universe.
        symbols = _flow_alert_symbols()
        allowed = set(symbols)

        conn = None
        try:
            import gex_history_db as gh
            conn = gh.connect(read_only=True)
        except Exception:
            log.debug("flow-alert history connect degraded", exc_info=True)
        try:
            fresh = []
            for sym in symbols:
                series = _load_flow_series_for(conn, sym, tail_limit) if conn is not None else []
                for a in flow_alerts.detect_flow_alerts(sym, series, cfg, cooldowns, now_ts):
                    fresh.append(a)
            # Dealer gamma-regime flips (spot crossing the flip level) — reuses the
            # same open read-only connection + cooldown map.
            fresh.extend(_run_gamma_flip(conn, cfg, bus, today, cooldowns, now_ts, allowed))
            # HIRO-model hedging flow (Surge + Reversal) — same open read-only conn
            # and cooldown map; returns [] when [hiro] is off or conn is None.
            fresh.extend(_run_hiro(conn, cfg, bus, today, cooldowns, now_ts))
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    log.debug("flow-alert history conn close failed", exc_info=True)

        # Contract-level UOA (from the poll's on_chain stash — no re-fetch). Once per
        # contract per day: the cooldown map doubles as a date-scoped seen-set (vol/OI
        # is monotonic, so a contract crosses K once and stays — alert it a single time).
        for sym, contracts in compute.take_uoa_stash().items():
            if sym not in allowed:      # same universe as crossover (excludes $VIX)
                continue
            for c in contracts:
                cid = f"{sym}|uoa|{c['side']}|{c['strike']:g}|{c['expiry']}"
                if cid in cooldowns:
                    continue
                cooldowns[cid] = now_ts
                a = dict(c)
                a["id"] = cid
                # detect_uoa emits no ts (crossover/gamma_flip do) — stamp the
                # detecting tick so every alert can be placed on a timeline.
                a["ts"] = now_ts
                a["text"] = flow_alerts.alert_text(a)
                fresh.append(a)

        # Contract-level big_delta (relative delta-notional) — same stash pattern,
        # same shared cooldown seen-set (once per contract per day) as UOA above.
        for sym, contracts in compute.take_big_delta_stash().items():
            if sym not in allowed:      # same universe as crossover/UOA (excludes $VIX)
                continue
            for c in contracts:
                cid = f"{sym}|big_delta|{c['side']}|{c['strike']:g}|{c['expiry']}"
                if cid in cooldowns:
                    continue
                cooldowns[cid] = now_ts
                a = dict(c)
                a["id"] = cid
                a["ts"] = now_ts
                a["text"] = flow_alerts.alert_text(a)
                fresh.append(a)

        if fresh:
            # big_delta pushes are gated SEPARATELY from firing: every fire still
            # lands on the screen (cached below), but only a fire clearing
            # [big_delta].push_threshold (with push=true) earns a phone push —
            # flow_alerts.big_delta_should_push. Every other alert type is unaffected.
            for a in fresh:
                if a.get("type") == "big_delta" and not flow_alerts.big_delta_should_push(a, cfg):
                    continue
                # HIRO: same screen-always / phone-gated split ([hiro].push, push_k).
                if (a.get("type") in flow_alerts.HIRO_TYPES
                        and not flow_alerts.hiro_should_push(a, cfg)):
                    continue
                try:
                    push_notify.send_flow_alert(a, config=push_cfg)
                except Exception:
                    log.exception("send_flow_alert degraded")
            env = bus.cache_get(CACHE_FLOW_ALERTS)
            prior = (env.payload.get("alerts", []) if (env and isinstance(env.payload, dict)
                     and env.payload.get("date") == today) else [])
            seen_ids = {a.get("id") for a in prior}
            deduped = [a for a in fresh if a.get("id") not in seen_ids]
            if deduped:
                alerts = (prior + deduped)[-_FLOW_ALERTS_MAX:]
                bus.cache_set(CACHE_FLOW_ALERTS, {"date": today, "alerts": alerts},
                              event=EVENT_FLOW_ALERTS)
            # The permanent record (alert_log): after the pushes and the list, so a
            # slow store holds back neither. Every fresh alert; the store ignores
            # an id it already holds.
            try:
                if alert_log.logged_enabled():
                    alert_log.record(fresh, feed_of=_live_feed_of())
            except Exception:
                _degrade.degraded("options.alert_log")
        # skip_unchanged: a quiet tick leaves the cooldown map identical, so don't
        # bump the key's version (and wake version-pollers) every minute.
        bus.cache_set(_FLOW_COOLDOWN_KEY, {"date": today, "map": cooldowns},
                      skip_unchanged=True)
        # Bought/sold tally + next-day open interest for the contract-level
        # alerts (flow_sides_tick). LAST: it opens the store, and a slow store
        # must not hold back a phone push, the alert list or the cooldown map.
        # Every tick, not only when an alert fired: a flagged contract's
        # tally keeps moving. Never raises.
        flow_sides_tick.after_alerts(bus, fresh, today, now_ts)
    except Exception:
        log.exception("run_flow_alerts degraded")


def publish_gex_status(bus) -> None:
    """Compute the GEX-collector status view and publish it to the bus.

    No strict contract: the view is a small read-only dict (collector status
    label/color + last/next scan times) that only the Gamma page's status bar
    consumes, and ``compute.gex_status_view`` is already fully defensive (any
    failure degrades to a safe default dict). Called once at startup and on each
    scheduler tick so the page's status bar tracks collector health live."""
    data = compute.gex_status_view()
    # Per-tick republisher: skip the version bump + publish when the status view
    # is unchanged (e.g. off-hours), so it doesn't wake the GUI poller needlessly.
    bus.cache_set(CACHE_GEX_STATUS, data, skip_unchanged=True)


def refresh_calibration(bus) -> None:
    """Rebuild the realized-outcome calibration and publish it.

    Nightly (``scheduler.calibration_due``) plus once at startup, so the Trade
    detail panel has buckets on first load rather than waiting for 16:30 CT.

    ``skip_unchanged`` matters more here than on a per-tick view: on a day that
    closed no trades the payload is byte-identical and the GUI poller is never
    woken. ``build_calibration`` deliberately carries no timestamp so that can
    happen -- see its docstring.

    ``load_and_build`` is already fully defensive (a missing signals.db is the
    fresh-clone case and degrades to an empty payload), so a failure here cannot
    take the nightly slot down.
    """
    from services.options_svc.calibration import load_and_build

    bus.cache_set(CACHE_CALIBRATION, load_and_build(),
                  skip_unchanged=True)


def _persist_briefing(res, slot, now) -> None:
    """Append a successful briefing to the on-disk history (gamma_briefing_history_db).

    Stores the STRUCTURED analysis payload (source of truth) per (date, slot) so a
    report can be regenerated on demand — see the gamma_briefing_report.py utility.
    Best-effort: only runs with a real ``analysis`` are recorded (degraded no-chains/
    no-key/error pages have none); any failure is logged, never raised — persistence
    must not break the generation/cache path."""
    analysis = (res or {}).get("analysis")
    if not analysis:
        return
    try:
        import gamma_briefing_history_db as gbh
        conn = gbh.connect()
        try:
            gbh.insert_briefing(
                conn, date=now.date().isoformat(), slot=slot,
                generated_at=now.isoformat(), symbol_scope="$SPX/SPY/QQQ",
                model=getattr(compute, "_ANALYZE_MODEL", None),
                bias=analysis.get("bias"), headline=analysis.get("headline"),
                analysis=analysis)
        finally:
            conn.close()
    except Exception:
        log.exception("gamma briefing history persist degraded")


def publish_gamma_briefing_index(bus) -> None:
    """Publish the stored-briefings index (metadata only) for the in-app history
    picker (``cache:options:gamma_briefings``). Called at startup and after each
    persist. Defensive — a cold/absent DB just yields an empty list."""
    briefings = []
    try:
        import gamma_briefing_history_db as gbh
        conn = gbh.connect()
        try:
            briefings = gbh.list_briefings(conn)  # metadata, newest date first
        finally:
            conn.close()
    except Exception:
        log.exception("gamma briefing index degraded")
    bus.cache_set(CACHE_GAMMA_BRIEFINGS, {"briefings": briefings},
                  skip_unchanged=True)


def run_gamma_history(bus, date, slot=None) -> None:
    """Regenerate a history report (HTML) from the stored briefings for ``date`` — a
    single slot if given, else all of that day's slots — and cache it for the page to
    open in a new tab (``cache:options:gamma_history``). The HTML is rebuilt from the
    stored structured analysis (compute.analyze_history_doc); a no-match yields a
    readable 'no briefings' page. Defensive throughout."""
    rows, title = [], f"Gamma Briefings — {date}"
    try:
        import gamma_briefing_history_db as gbh
        conn = gbh.connect()
        try:
            if slot:
                r = gbh.get_briefing(conn, date, slot)
                rows = [r] if r else []
                title = f"Gamma Briefing — {date} · {slot}"
            else:
                rows = gbh.briefings_for_date(conn, date)
        finally:
            conn.close()
    except Exception:
        log.exception("gamma history load degraded")
    html = compute.analyze_history_doc(rows, title=title)
    bus.cache_set(CACHE_GAMMA_HISTORY,
                            {"html": html, "date": date, "slot": slot})


def run_scheduled_gamma_analyze(bus, slot) -> None:
    """Auto-run the $SPX/SPY/QQQ Gamma Analyze for a scheduled ``slot`` and cache it
    under that slot's OWN key (NOT the ad-hoc ``gamma_analyze`` key — so an open
    Gamma page's _watch_analyze doesn't auto-open a browser tab for it).

    Driven by ``scheduler.analyze_slot_due`` at premarket / ~18 min after the open /
    midday / close on each trading day, in addition to the ad-hoc Analyze button.
    The ``close`` slot (15:15 CT, after the cash close) is the EOD RETROSPECTIVE —
    ``compute.eod_briefing``, not the intraday playbook. It returns the same
    ``{"html", "analysis"}`` shape, so caching / history / the PNG push below are
    identical for all four slots.
    The result persists in Redis under its slot key until the next day's run
    overwrites it; the Gamma page opens it on demand via ``/options/analyze?slot=``.
    Defensive: ``compute.gamma_analyze`` never raises (every failure → a readable
    HTML page), so this only guards the slot-key lookup. After caching + persisting,
    the briefing is pushed to the phone (Telegram + Discord) as a self-contained HTML
    attachment — last and guarded, so a channel outage can't cost us the briefing."""
    key = CACHE_GAMMA_ANALYZE_SCHED.get(slot)
    if not key:
        return
    import datetime as _dt
    from zoneinfo import ZoneInfo as _ZI
    now = _dt.datetime.now(_ZI("America/Chicago"))
    title = ANALYZE_SLOT_TITLES.get(slot, slot)
    hr = (now.strftime("%I").lstrip("0") or "12")  # portable 12-hour (no %-I on Windows)
    label = f"Auto · {title} · {now.strftime('%b %d')} {hr}:{now.strftime('%M %p')} CT"
    # Both Claude phases (news + analysis) run on the Claude subscription through
    # the Claude Code CLI when it is installed, falling back per call to the API
    # key; with no CLI client the briefing calls exactly as it always did. The
    # ad-hoc Analyze button deliberately stays on the API (claude_cli docstring).
    from services.options_svc import claude_cli
    cli_client = claude_cli.make_briefing_client(
        api_factory=compute._make_analyze_client,
        count_api_call=compute._count_anthropic_call)
    via = {"client": cli_client, "news_client": cli_client} if cli_client else {}
    res = (compute.eod_briefing(label=label, **via) if slot == "close"
           else compute.gamma_analyze(label=label, **via))
    res = {**res, "slot": slot, "generated_at": now.isoformat()}
    bus.cache_set(CACHE_GAMMA_ANALYZE_SCHED[slot], res)
    _persist_briefing(res, slot, now)      # record to history (best-effort)
    publish_gamma_briefing_index(bus)      # refresh the in-app history picker
    # Phone push: render the briefing to a PNG and send it inline (Telegram +
    # Discord). An image, not the HTML doc — Discord auto-previews an .html
    # attachment as raw syntax-highlighted source, which no flag suppresses.
    # LAST and guarded — publish/persist first, notify second (the house pattern
    # from rescan/refresh_captured), so a channel outage can never cost us the
    # cached briefing or its history row.
    try:
        push_notify.send_gamma_briefing(res, slot=slot)
    except Exception:
        log.exception("gamma briefing push degraded")


def run_action_alert(bus, slot=None) -> None:
    """Collect trades needing action + push a digest to Telegram/Discord (+ SMS).

    Driven by ``scheduler.action_alert_due`` at 10:00 / 13:00 / 15:00 CT on each
    trading day. Publishes no view: nothing read ``cache:options:action_alert``
    (audit DC-402), so the run is a log line. Fully defensive — a collect
    or push hiccup never raises into the scheduler; an empty digest pushes nothing
    (see ``push_notify.send_action_digest``)."""

    slot_label = push_notify.action_slot_label(slot)
    try:
        items = compute.collect_action_items()
    except Exception:
        log.exception("collect_action_items degraded → empty digest")
        items = {}
    sent = False
    try:
        sent = push_notify.send_action_digest(items, slot_label=slot_label)
    except Exception:
        log.exception("send_action_digest degraded")
    log.info("action digest %s: %d item(s), sent=%s", slot,
             push_notify.action_total(items), bool(sent))


def run_market_snapshot(bus, slot):
    """Build + push the 30-min Market Snapshot PNG (Telegram + Discord).

    Reads six caches (market dashboard + sentiment composite/regime + the two
    intraday histories), pushes via ``push_notify.send_market_snapshot``. Best-effort —
    ANY failure logs and returns, never raises into the scheduler."""
    def _snap_payload(env):
        # Bus.cache_get returns a CacheEnvelope (or None), never the bare payload.
        return env.payload if env is not None else None

    try:
        dashboard = _snap_payload(bus.cache_get("cache:market:dashboard")) or {}
        comp = _snap_payload(bus.cache_get("cache:sentiment:composite")) or {}
        trend = (comp.get("derived") or {}).get("trend") or {}
        sentiment = (comp.get("live") or {}).get("composite") or {}
        regime = _snap_payload(bus.cache_get("cache:sentiment:regime")) or {}
        intraday = _snap_payload(bus.cache_get("cache:sentiment:intraday_history")) or {}
        regime_hist = _snap_payload(bus.cache_get("cache:sentiment:regime_history")) or {}
        # The sentiment ring's WEEK (last 5 scored sessions) and MONTH (full
        # history) horizons come from the session snapshots, not the composite —
        # this read exists solely for them.
        hist = _snap_payload(bus.cache_get("cache:sentiment:history")) or {}
    except Exception:  # noqa: BLE001 — a down bus must not break the tick.
        log.exception("market snapshot %s: cache read failed", slot)
        return
    try:
        push_notify.send_market_snapshot(dashboard, trend, sentiment, regime,
                                         intraday, regime_hist, slot=slot,
                                         derived=(comp.get("derived") or {}),
                                         snaps=(hist.get("snaps") or []),
                                         composite_at=comp.get("composite_at"))
    except Exception:  # noqa: BLE001 — the push primitives shouldn't raise, belt+braces.
        log.exception("market snapshot %s: push failed", slot)
    # No ``cache:options:market_snapshot`` record: nothing read it (audit DC-402).


def _after_session_close(now) -> bool:
    """True at or after today's close, the EARLY close on a half day
    (``[early_close]`` in config/sessions.toml). ``is_regular_hours`` and the scan
    window still run to 15:00 on a half day, so the ideas ask this as well: a scan
    of a closed market is fresh by age but prices a trade nobody can enter."""
    return now >= mc.session_close_on(now.date())


def run_trade_idea(bus, slot, now=None) -> dict:
    """Pick one graded trade off the live scan and post it (Telegram + Discord).

    Driven by ``scheduler.trade_idea_due`` on the ``[slots.trade_idea]`` marks.
    Reads ``cache:options:scan`` only -- no Schwab call, no Claude call. Always
    writes ``cache:options:trade_idea`` with what happened, because "no post this
    hour" has several causes (off, stale scan, nothing eligible) and a skipped
    hour must say which. Never raises into the scheduler."""
    from zoneinfo import ZoneInfo as _ZI
    from services.options_svc import trade_idea

    now = now or _dt.datetime.now(_ZI("America/Chicago"))
    today = now.date().isoformat()
    prev = None
    try:
        env = bus.cache_get(CACHE_TRADE_IDEA)
        prev = env.payload if env is not None else None
    except Exception:  # noqa: BLE001 -- a missing state only risks a repeat post
        log.exception("trade idea %s: state read failed", slot)
    posted = trade_idea.todays_posted((prev or {}).get("posted"), today)
    result = {"slot": slot, "at": now.isoformat(), "status": "skipped",
              "reason": None, "candidates": 0, "idea": None, "posted": posted,
              "swapped_from": None}

    # What the vetted shadow compares, set once the slot reaches its pick (a
    # disabled, closed or stale-scan slot never does, so it runs no shadow).
    vetted_in = {}

    def _finish():
        try:
            bus.cache_set(CACHE_TRADE_IDEA, result)
        except Exception:  # noqa: BLE001
            log.exception("trade idea %s: cache_set failed", slot)
        if vetted_in:
            # After the hourly's own record, and never able to cost it: any fault
            # here is counted and swallowed.
            try:
                run_idea_vetted(bus, slot, vetted_in["ideas"], vetted_in["pick"],
                                vetted_in["posted"], now, scan=vetted_in["scan"],
                                grades=vetted_in["grades"],
                                max_risk=vetted_in["max_risk"])
            except Exception:  # noqa: BLE001
                _degrade.degraded("options.run_idea_vetted")
        log.info("trade idea %s: %s %s", slot, result["status"],
                 (result["idea"] or {}).get("id") or result["reason"])
        return result

    block = push_notify.trade_idea_config()
    if not block:
        result["reason"] = "disabled"
        return _finish()
    if _after_session_close(now):
        close = mc.session_close_on(now.date()).strftime("%H:%M")
        result["reason"] = f"market closed at {close}"
        return _finish()
    try:
        env = bus.cache_get("cache:options:scan")
        scan = env.payload if env is not None else None
    except Exception:  # noqa: BLE001
        log.exception("trade idea %s: scan read failed", slot)
        scan = None
    if not isinstance(scan, dict):
        result["reason"] = "no scan"
        return _finish()
    age = trade_idea.scan_age_min(scan, now)
    max_age = block.get("max_age_min", trade_idea.DEFAULT_MAX_AGE_MIN)
    if age is None or age > max_age:
        result["reason"] = ("stale scan (unknown age)" if age is None
                            else f"stale scan ({age:.0f} min old)")
        return _finish()
    grades = tuple(block.get("grades") or trade_idea.DEFAULT_GRADES)
    ideas = trade_idea.candidates(
        scan, grades=grades, min_score=block.get("min_score") or 0,
        today=now.date(), min_dte=block.get("min_dte", trade_idea.DEFAULT_MIN_DTE),
        other_structures=block.get("other_structures", True) is not False)
    result["candidates"] = len(ideas)
    from shared.notify import switches as _switches
    max_risk = _switches.trade_idea_settings()["max_risk"]
    idea, passed = trade_idea.pick_within_risk(ideas, posted, grades=grades,
                                               max_risk=max_risk)
    # The over-cap pick set aside, if any: recorded so a swapped or skipped hour
    # says what it passed over (the card shows only the trade that posts).
    vetted_in.update(ideas=ideas, pick=idea, posted=posted, scan=scan,
                     grades=grades, max_risk=max_risk)
    result["swapped_from"] = None if passed is None else {
        "id": passed["id"], "symbol": passed["symbol"], "label": passed["label"],
        "max_loss": passed["max_loss"]}
    if passed is not None:
        log.info("trade idea %s: %s %s risks %s, over the %s cap; %s",
                 slot, passed["symbol"], passed["label"],
                 trade_idea.money(passed["max_loss"]), trade_idea.money(max_risk),
                 f"swapped for {idea['id']}" if idea else "nothing under it")
    if idea is None:
        result["reason"] = ("nothing eligible" if passed is None else
                            f"nothing under the {trade_idea.money(max_risk)} risk cap")
        return _finish()
    result["idea"] = idea
    png = None
    try:
        from repo_paths import TRADE_IDEAS_DIR
        png = push_notify.trade_idea_png(idea, now=now)
        sent = push_notify.send_trade_idea(idea, now=now, archive_dir=TRADE_IDEAS_DIR,
                                           png=png)
    except Exception:  # noqa: BLE001 -- the primitives never raise; belt and braces
        _degrade.degraded("options.run_trade_idea.send")
        sent = False
    if sent:
        result["status"] = "posted"
        result["posted"] = trade_idea.next_posted(posted, idea, today)
        # The site first, so the trade's own page exists when X links it.
        result["site"], result["page"] = _publish_trade_idea_site(idea, png, now)
        result["x"] = _post_trade_idea_x(bus, idea, png, now, link=result["page"])
        publish_idea_cards(bus)
        result["ledger"] = _book_trade_idea_ledger(idea, now)
        # Last: Meta's calls can take minutes (Instagram waits on its image),
        # and the Ledger and today's posted set must not wait on them.
        result["meta"] = _post_trade_idea_meta(bus, idea, result["page"], now)
    else:
        result["reason"] = "send failed"
    return _finish()


def run_idea_shadow(bus, now=None) -> dict:
    """Check the newest published scan for a quality-triggered idea, IN SHADOW.

    Driven by the scheduler when ``cache:options:scan``'s version moves. Reads the
    scan and the hourly idea's last result (no Schwab call, no Claude call), decides
    with ``idea_shadow.decide``, and books a pick into the Paper Ledger as an
    ``idea_shadow`` row. Nothing is posted. Always writes ``CACHE_IDEA_SHADOW`` with
    the decision, so a day with no pick says why. Never raises into the scheduler."""
    from zoneinfo import ZoneInfo as _ZI
    from services.options_svc import idea_ledger, idea_shadow
    from shared import paper_limits

    now = now or _dt.datetime.now(_ZI("America/Chicago"))
    cfg = paper_limits.idea_shadow()
    result = {"at": now.isoformat(), "mode": cfg["mode"], "reason": None,
              "idea": None, "ledger": None, "state": None}
    if cfg["mode"] == "off":
        result["reason"] = "off"
        try:
            bus.cache_set(CACHE_IDEA_SHADOW, result)
        except Exception:  # noqa: BLE001
            log.exception("idea shadow: cache_set failed")
        return result

    def _payload(key):
        try:
            env = bus.cache_get(key)
            return env.payload if env is not None else None
        except Exception:  # noqa: BLE001 -- a missing read is a skipped check
            log.exception("idea shadow: %s read failed", key)
            return None

    prev = _payload(CACHE_IDEA_SHADOW)
    try:
        from shared.notify import switches as _switches
        out = idea_shadow.decide(
            _payload("cache:options:scan"), (prev or {}).get("state"), now, cfg,
            push_notify.trade_idea_config() or {}, _payload(CACHE_TRADE_IDEA),
            in_session=mc.is_session_open(now),
            max_risk=_switches.trade_idea_settings()["max_risk"])
    except Exception:  # noqa: BLE001
        _degrade.degraded("options.run_idea_shadow.decide")
        result["reason"] = "decide failed"
        return result
    state, idea = out["state"], out["idea"]
    result.update(reason=out["reason"], idea=idea, state=state)
    if idea is not None:
        try:
            booked = idea_ledger.book(idea, now, source=idea_ledger.SHADOW_SOURCE)
        except Exception:  # noqa: BLE001
            _degrade.degraded("options.run_idea_shadow.book")
            booked = {"status": "failed", "trade_id": None}
        result["ledger"] = booked
        if booked.get("status") in ("booked", "duplicate"):
            result["state"] = idea_shadow.record_pick(state, idea, now)
        if booked.get("status") == "booked":
            refresh_paper_trades(bus, reprice=False, keep_live_pnl=True)
    try:
        bus.cache_set(CACHE_IDEA_SHADOW, result)
    except Exception:  # noqa: BLE001
        log.exception("idea shadow: cache_set failed")
    log.info("idea shadow: %s %s", result["reason"],
             (idea or {}).get("symbol") or "")
    return result


def run_idea_vetted(bus, slot, ideas, hourly_pick, posted_before, now, *,
                    scan=None, grades=None, max_risk=None) -> dict:
    """The vetted shadow for one hourly slot: the hourly's candidate pool with the
    ones the market contradicts dropped, picked with the hourly's own rules.

    Called by ``run_trade_idea`` after the hourly's own record is written, with the
    pool and the posted set as they were BEFORE the post, so the hourly's pick is
    still in the pool. A pick that differs from the hourly's is booked as an
    ``idea_vetted`` row and nothing is posted. Writes ``CACHE_IDEA_VETTED`` and one
    ``idea_context_db`` slot row; its day state (the trades already booked) lives in
    the cache payload, as the shadow's does. Each write has its own guard."""
    from services.options_svc import (idea_context_db, idea_context_inputs,
                                      idea_ledger, idea_shadow, idea_vetted,
                                      trade_idea)
    from shared import paper_limits

    cfg = paper_limits.idea_context()
    if cfg["mode"] == "off":
        result = {"reason": "off"}
        try:
            bus.cache_set(CACHE_IDEA_VETTED, result)
        except Exception:  # noqa: BLE001
            log.exception("idea vetted: cache_set failed")
        return result
    today = now.date().isoformat()
    try:
        env = bus.cache_get(CACHE_IDEA_VETTED)
        prev = env.payload if env is not None else None
    except Exception:  # noqa: BLE001 -- a lost state risks one repeat booking
        log.exception("idea vetted: state read failed")
        prev = None
    state = idea_vetted.day_state((prev or {}).get("state"), today)
    ideas = list(ideas or [])
    ctx = idea_context_inputs.gather(bus, now, cfg, scan,
                                     sorted({i["symbol"] for i in ideas}))
    if grades is None:
        grades = trade_idea.DEFAULT_GRADES
    out = idea_vetted.decide(ideas, hourly_pick, posted_before, state, ctx, cfg,
                             grades=tuple(grades), max_risk=max_risk)
    pick = out["pick"]
    booked = None
    if out["reason"] == "differs" and pick is not None:
        try:
            booked = idea_ledger.book(pick, now, source=idea_ledger.VETTED_SOURCE)
        except Exception:  # noqa: BLE001
            _degrade.degraded("options.run_idea_vetted.book")
            booked = {"status": "failed", "trade_id": None}
        if booked.get("status") in ("booked", "duplicate"):
            state = idea_vetted.record(state, pick)
        if booked.get("status") == "booked":
            try:
                refresh_paper_trades(bus, reprice=False, keep_live_pnl=True)
            except Exception:  # noqa: BLE001
                _degrade.degraded("options.run_idea_vetted.refresh")
    result = {"at": now.isoformat(), "slot": slot, "reason": out["reason"],
              "hourly": None if hourly_pick is None else {
                  "id": hourly_pick.get("id"), "symbol": hourly_pick.get("symbol")},
              "pick": None if pick is None else {
                  "id": pick.get("id"), "symbol": pick.get("symbol"),
                  "label": pick.get("label")},
              "veto_counts": out["veto_counts"], "state": state, "ledger": booked}
    try:
        idea_context_db.record_slot({
            "slot_at": now.isoformat(), "session_date": today, "slot": slot,
            "reason": out["reason"],
            "hourly_id": (hourly_pick or {}).get("id"),
            "hourly_key": None if hourly_pick is None else idea_shadow.trade_key(hourly_pick),
            "hourly_symbol": (hourly_pick or {}).get("symbol"),
            "vetted_id": (pick or {}).get("id"),
            "vetted_key": None if pick is None else idea_shadow.trade_key(pick),
            "vetted_symbol": (pick or {}).get("symbol"),
            "booked_trade_id": (booked or {}).get("trade_id"),
            "hourly_verdict": out["hourly_verdict"],
            "vetted_verdict": out["pick_verdict"],
            "veto_counts": out["veto_counts"], "fired_counts": out["fired_counts"]})
    except Exception:  # noqa: BLE001
        _degrade.degraded("options.run_idea_vetted.record_slot")
    try:
        bus.cache_set(CACHE_IDEA_VETTED, result)
    except Exception:  # noqa: BLE001
        log.exception("idea vetted: cache_set failed")
    log.info("idea vetted %s: %s %s", slot, out["reason"], (pick or {}).get("symbol") or "")
    return result


def _book_trade_idea_ledger(idea, now) -> dict:
    """Book a POSTED idea into the Paper Ledger (``idea_ledger.book``). Runs after
    every other send and never raises: ``book`` can fail on a malformed idea, or
    after its row is committed (the proxy tracker call), and neither may cost the
    post. The answer is ``book``'s own dict, or ``{"status": "failed"}``."""
    try:
        from services.options_svc import idea_ledger
        return idea_ledger.book(idea, now)
    except Exception:  # noqa: BLE001
        _degrade.degraded("options.run_trade_idea.ledger")
        return {"status": "failed"}


def _publish_trade_idea_site(idea, png, now):
    """Put a POSTED card on the public site (neuralstrike.co: the home page strip,
    ideas.html and the trade's own page) through ``site_ideas.publish``. Runs
    before X, so X can link the page, and never raises: a site write must never
    cost a post. A text-only post (the card failed to render) has nothing to
    show, so it publishes nothing.

    Returns ``(published, page)``: whether the card reached the site, and the
    address of the trade's own page, or None when it has none (the switch off, a
    page write that failed)."""
    if not png:
        return False, None
    try:
        from services.options_svc import site_ideas, trade_idea
        from shared.notify import switches
        cfg = switches.site_settings()
        if not cfg["trade_ideas"]:
            return False, None
        if not site_ideas.publish(idea, png, trade_idea.caption(idea), now,
                                  keep_days=cfg["keep_days"],
                                  glow_min=cfg.get("new_glow_min", 0)):
            return False, None
        row = site_ideas.entry(idea.get("symbol"), None, None, None, now)
        return True, site_ideas.page_address(row)
    except Exception:  # noqa: BLE001
        _degrade.degraded("options.run_trade_idea.site")
        return False, None


def write_site_sitemaps() -> None:
    """Write the trade and report pages' sitemaps (robots.txt names both), so
    each exists, empty if need be, from this service's first start. Never raises."""
    try:
        from services.options_svc import report_pages, site_ideas, trade_pages
        trade_pages.write_sitemap(site_ideas.SITE_ROOT)
        report_pages.write_sitemap(site_ideas.SITE_ROOT)
    except Exception:  # noqa: BLE001
        log.warning("site sitemaps: write failed", exc_info=True)


CACHE_SOCIAL_CARDS = "cache:options:social_cards"


def publish_idea_cards(bus) -> None:
    """Publish the posted trade ideas' social cards as ``cache:options:social_cards``
    for the private Social page: one row per idea that has a JPEG, read from the
    site's manifest. With the site switch off the list is empty (``site_enabled``
    says why). Never raises: a view that cannot be written costs nothing."""
    try:
        from services.options_svc import site_ideas
        from shared.notify import switches
        enabled = bool(switches.site_settings()["trade_ideas"])
        manifest = site_ideas.read_manifest() if enabled else None
        rows = site_ideas.card_rows(manifest) if enabled else []
        bus.cache_set(CACHE_SOCIAL_CARDS, {"cards": rows, "site_enabled": enabled},
                      skip_unchanged=True)
    except Exception:  # noqa: BLE001
        _degrade.degraded("options.publish_idea_cards")


def refresh_site_idea_results(now=None, bus=None) -> int:
    """Recompute how each posted trade idea on the public site has done. An idea
    booked into the Paper Ledger shows that row's own status and P&L
    (``idea_ledger.site_rows``, one read of the book), so the site matches the
    Ledger; any other is modelled from the STOCK price under the app's exit rules.
    One batched quote call, one 1-minute history call per symbol with modelled
    open ideas, and a daily close for each one that has expired. Driven by
    ``scheduler.site_results_due`` every ``[site] refresh_min``. Returns the ideas
    updated; never raises."""
    from zoneinfo import ZoneInfo as _ZI
    now = now or _dt.datetime.now(_ZI("America/Chicago"))
    try:
        from services.options_svc import site_ideas
        from shared.notify import switches
        cfg = switches.site_settings()
        if not cfg["trade_ideas"]:
            return 0
        n = site_ideas.refresh(compute.site_idea_quotes, compute.daily_close, now,
                               minutes_fn=compute.minute_candles,
                               ledger_fn=lambda: _site_ledger_rows(bus),
                               live_sec=cfg["live_sec"])
        if n:
            log.info("site trade idea results: %d updated", n)
        if bus is not None:
            publish_idea_cards(bus)
        return n
    except Exception:  # noqa: BLE001
        _degrade.degraded("options.refresh_site_idea_results")
        return 0


# The live view is re-confirmed every [live_marks] interval_sec (3 s), so its
# ``:ts`` stops moving only when the evaluator has stopped. Past this a mark is
# not live and the site shows the row's stored 5-minute mark instead. It follows
# the evaluator, not an operator's choice, so it is a constant.
SITE_LIVE_MAX_AGE_SEC = 60


def live_idea_marks(bus, now_utc=None):
    """``(marks, as_of)`` from the Paper Ledger's live view, or ``({}, None)``
    when there is no bus, no view, or the view is older than
    ``SITE_LIVE_MAX_AGE_SEC``. ``as_of`` is the view's own ``:ts`` (ISO, UTC)."""
    if bus is None:
        return {}, None
    from services.options_svc import ledger_live
    try:
        _ver, ts = bus.cache_metas([ledger_live.CACHE_LIVE]).get(ledger_live.CACHE_LIVE,
                                                                (None, None))
        if not ts:
            return {}, None
        made = _dt.datetime.fromisoformat(str(ts))
        if made.tzinfo is None:
            made = made.replace(tzinfo=_dt.timezone.utc)
        now_utc = now_utc or _dt.datetime.now(_dt.timezone.utc)
        if (now_utc - made).total_seconds() > SITE_LIVE_MAX_AGE_SEC:
            return {}, None
        env = bus.cache_get(ledger_live.CACHE_LIVE)
        marks = ((env.payload if env else None) or {}).get("marks")
        return (marks, made.isoformat(timespec="seconds")) if isinstance(marks, dict) \
            and marks else ({}, None)
    except Exception:  # noqa: BLE001 -- no live marks: the stored mark is shown
        _degrade.degraded("options.site_ideas.live_marks")
        return {}, None


def _site_ledger_rows(bus):
    """The posted ideas' Ledger rows, each OPEN one carrying the Ledger's live
    mark where there is a fresh one: what the site's results read."""
    from services.options_svc import idea_ledger, site_ideas
    marks, as_of = live_idea_marks(bus)
    return site_ideas.with_live_marks(idea_ledger.site_rows(), marks, as_of)


def refresh_site_idea_live(bus) -> int:
    """The open ideas' P&L on the public site brought up to the Paper Ledger's
    live marks: the LIGHT pass (``site_ideas.refresh_ledger``), no Schwab call.
    Driven by ``scheduler.site_live_due`` every ``[site] live_sec`` in the regular
    session. Returns the ideas updated; never raises."""
    try:
        from services.options_svc import site_ideas
        from shared.notify import switches
        cfg = switches.site_settings()
        if not cfg["trade_ideas"] or not cfg["live_sec"]:
            return 0
        n = site_ideas.refresh_ledger(lambda: _site_ledger_rows(bus),
                                      live_sec=cfg["live_sec"])
        if n:
            log.debug("site trade idea open P&L: %d updated", n)
        return n
    except Exception:  # noqa: BLE001
        _degrade.degraded("options.refresh_site_idea_live")
        return 0


def _post_trade_idea_x(bus, idea, png, now, link=None) -> dict:
    """X after the private sends and the site; a failure here is recorded, never
    raised. ``link`` is the trade's own page when it has one, else the post links
    ``[x] link``.

    Returns ``x_post.post``'s result dict (JSON-safe) for ``cache:options:trade_idea``."""
    from services.options_svc import trade_idea
    try:
        cfg = push_notify.load_config()
        text = trade_idea.x_text(idea, cfg.get("x") or {}, today=now.date(), link=link)
        out = x_post.post(bus, text, png, kind="trade_idea", now=now, config=cfg,
                          meta={"symbol": idea.get("symbol"), "id": idea.get("id")})
        return out if isinstance(out, dict) else {"ok": False, "error": "no result"}
    except Exception as exc:  # noqa: BLE001 -- X must never cost the private post
        _degrade.degraded("options.run_trade_idea.x")
        return {"ok": False, "error": type(exc).__name__}


META_IDEAS_KEY = "cache:options:meta_ideas"
META_REPORTS_KEY = "cache:options:meta_reports"
META_SEEN_KEEP = 100


def _meta_seen(bus, key):
    """``{network: [ids…]}`` already posted (or maybe posted), newest first."""
    env = bus.cache_get(key)
    p = env.payload if env is not None else None
    p = p if isinstance(p, dict) else {}
    return {n: [str(i) for i in p.get(n) or [] if i is not None]
            if isinstance(p.get(n), list) else [] for n in meta_post.NETWORKS}


def _meta_remember(bus, key, seen, ident, networks):
    for n in networks:
        seen[n] = ([ident] + [i for i in seen[n] if i != ident])[:META_SEEN_KEEP]
    bus.cache_set(key, seen)


def _post_meta(bus, key, ident, *, kind, body, symbol, address, now, meta):
    """Post ``body`` to the networks that do not yet hold ``ident``, linking
    ``address`` (its ``card.jpg`` is Instagram's image), and remember each network
    that posted or may have. Returns ``meta_post.post``'s answer."""
    from services.options_svc import trade_pages   # its CARD_JPG is report_pages' too
    from shared import meta_text
    seen = _meta_seen(bus, key)
    todo = tuple(n for n in meta_post.NETWORKS if ident not in seen[n])
    if not todo:
        return {"skipped": "already posted"}
    settings = meta_text.config()
    out = meta_post.post(
        bus, kind=kind, networks=todo, now=now, config=push_notify.load_config(),
        settings=settings, link=address, image_url=address + trade_pages.CARD_JPG,
        fb_text=meta_text.facebook_text(body, meta_text.tags(kind, "facebook", symbol,
                                                             cfg=settings)),
        ig_text=meta_text.instagram_text(body, kind, address,
                                         meta_text.tags(kind, "instagram", symbol,
                                                        cfg=settings), cfg=settings),
        meta=meta)
    done = [n for n in todo
            if (out.get(n) or {}).get("status") in ("posted", "unknown")]
    if done:
        _meta_remember(bus, key, seen, ident, done)
    return out


def _post_trade_idea_meta(bus, idea, address, now) -> dict:
    """Facebook and Instagram after X. Needs the trade's own page: Facebook links
    it and Instagram's image is its ``card.jpg``, so with no page nothing is
    posted, and a ``refused`` row says so on /social. Never raises: Meta must
    never cost the post, the Ledger or the cards."""
    if not address:
        meta_post.record_skip(bus, "trade_idea", "no page", now=now,
                              config=push_notify.load_config(),
                              meta={"symbol": idea.get("symbol")})
        return {"skipped": "no page"}
    try:
        from services.options_svc import trade_idea
        pid = str(address).rstrip("/").rsplit("/", 1)[-1]
        return _post_meta(bus, META_IDEAS_KEY, pid, kind="trade_idea",
                          body=trade_idea.caption(idea), symbol=idea.get("symbol"),
                          address=address, now=now,
                          meta={"symbol": idea.get("symbol"), "page": pid})
    except Exception as exc:  # noqa: BLE001
        _degrade.degraded("options.run_trade_idea.meta")
        return {"error": type(exc).__name__}


def run_eod_summary(bus, slot=None) -> None:
    """Assemble the per-book end-of-day P&L summary + push it (Telegram/Discord/SMS).

    Driven by ``scheduler.eod_summary_due`` at ~15:10 CT on each trading day. Publishes no
    view: nothing read ``cache:options:eod_summary`` (audit DC-402), so the run is a log
    line. Fully defensive — a collect or push hiccup never raises into the
    scheduler; the push sends nothing when no paper book is seeded (see
    ``push_notify.send_eod_summary``)."""

    try:
        summary = compute.collect_eod_summary()
    except Exception:
        log.exception("collect_eod_summary degraded → empty summary")
        summary = {}
    sent = False
    try:
        sent = push_notify.send_eod_summary(summary)
    except Exception:
        log.exception("send_eod_summary degraded")
    log.info("eod summary %s: %d book(s), sent=%s", slot,
             push_notify.eod_book_count(summary), bool(sent))


def publish_gamma_symbols(bus) -> None:
    """Compute the Gamma dropdown universe (collected symbols minus $VIX) and
    publish it to the bus so the Tier-3 Gamma page can populate its symbol
    dropdown without importing any engine. No strict contract: a small read-only
    ``{"symbols":[...]}`` dict; ``compute.gamma_symbol_options`` is defensive."""
    data = {"symbols": compute.gamma_symbol_options()}
    bus.cache_set(CACHE_GAMMA_SYMBOLS, data)
    # The same list for the public Gamma page, in a key written FOR it: the
    # public process never reads the private page's key, and the hot-set worker
    # validates a visitor's pick against exactly what the page offers. Never a
    # future: /ES and /NQ are the private page's alone in this build.
    from services.options_svc import futures_matrix
    bus.cache_set(public_gamma.SYMBOLS_KEY,
                  {"symbols": futures_matrix.without_futures(data["symbols"])})


def run_rescue(bus, position_id, source: str = "paper") -> None:
    """Compute the ranked rescue advisory for ONE position and cache it.

    On-demand only (the GUI's per-position Rescue button enqueues a ``rescue``
    command). ``source`` selects the data path: ``"paper"`` (default, int
    position_id) loads a real paper position; ``"captured"`` (string signal_id)
    loads a captured signal and returns advisory-only candidates.
    ``compute.compute_rescue`` is fully defensive — it returns a
    ``RescueAdvisory``-shaped dict, or ``{"error": ...}`` on any failure, never
    raising — so the GUI always sees a payload (an advisory or an error note)
    rather than hanging on a missing cache view. Cached per-id under
    ``cache:options:rescue:<position_id>`` (the string signal_id works as a key)."""
    adv = compute.compute_rescue(position_id, source)
    key = f"{CACHE_RESCUE}:{position_id}"
    bus.cache_set(key, adv, ttl=RESCUE_BOARD_TTL_SEC)


#: Where an ad-hoc rescue menu is answered: ``adhoc`` is the Rescue page's
#: Ad-hoc tab, ``portfolio`` the Portfolio page's Rescue dialog. Each has a key
#: of its own so neither page ever paints the other's menu.
RESCUE_SLOTS = ("adhoc", "portfolio")


def run_rescue_adhoc(bus, spec, slot: str = "adhoc") -> None:
    """Compute the ranked rescue advisory for a user-defined ad-hoc trade + cache it.

    On-demand only (the Rescue page's Ad-hoc tab, and the Portfolio page's
    Rescue button, enqueue a ``rescue_adhoc`` command with the trade's
    ``spec``). ``compute.compute_rescue_adhoc`` is fully defensive — it returns
    a ``RescueAdvisory``-shaped dict (advisory-only) or ``{"error": ...}`` on
    any failure, never raising. Cached under ``cache:options:rescue:<slot>``
    (advisory-only, so no Apply flow); a ``slot`` that is not one of
    :data:`RESCUE_SLOTS` is answered on ``adhoc``, never on a key of its own."""
    if slot not in RESCUE_SLOTS:
        slot = "adhoc"
    adv = compute.compute_rescue_adhoc(spec)
    key = f"{CACHE_RESCUE}:{slot}"
    bus.cache_set(key, adv, ttl=RESCUE_BOARD_TTL_SEC)


def _review_client(settings):
    """The Claude client a trade review asks: the subscription through the
    Claude Code CLI (falling back per call to the API key) when ``engine`` is
    ``claude_code`` and the CLI is installed, else the API key; None when
    neither is configured (and always in an environment that clears
    ``allow_claude``)."""
    if settings.get("engine") == "claude_code":
        from services.options_svc import claude_cli
        cli = claude_cli.make_briefing_client(
            api_factory=compute._make_analyze_client,
            count_api_call=compute._count_anthropic_call)
        if cli is not None:
            return cli
    return compute._make_analyze_client()


def _review_gains(spec, adv, price_leg, steps):
    """The gain-side moves (``gain_moves``) for a trade in profit, each with
    the whole trade's outcome after it, validated as rescue candidates."""
    mark = (adv or {}).get("mark") or {}
    engine_mark = {"current_underlying": mark.get("underlying"),
                   "current_value": mark.get("current_value"),
                   "unrealized_pnl": mark.get("unrealized_pnl"),
                   "dte": mark.get("dte")}
    found = gain_moves.moves(spec, engine_mark, price_leg, steps)
    if not found:
        return []
    found, _hold, _verdict = compute._rescue_outcomes(
        spec, found, mark.get("underlying"), price_leg)
    out = []
    for c in found:
        try:
            out.append(RescueCandidate(**c).model_dump())
        except Exception:  # noqa: BLE001 - one bad move must not sink the review
            continue
    return out


def run_trade_review(bus, spec, request_id) -> None:
    """One Claude review of one Holdings option trade (the Portfolio page's
    Review button), cached at :data:`CACHE_TRADE_REVIEW` with the page's
    ``request_id``.

    Gathers what the app knows (the rescue advisory with its priced menu, the
    gain-side moves, the symbol's dossier, its headlines, the market regime)
    and hands it to ``trade_review.review``, which writes the facts, asks
    Claude once and withholds a reply that writes a figure of its own. Nothing
    is sent to Schwab. Each section is guarded: a missing dossier or headline
    list leaves its facts out, never the review."""
    settings = portfolio_config.review()
    spec = dict(spec) if isinstance(spec, dict) else {}
    symbol = clean_symbol(spec.get("symbol"))
    now = _dt.datetime.now(compute._PROJ_CT_TZ)
    if not settings["enabled"] or not symbol:
        answer = {"request_id": request_id, "symbol": spec.get("symbol"), "ok": False,
                  "note": ("Review is switched off." if symbol
                           else "That trade has no symbol the app can read."),
                  "moves": [], "facts": [], "picks": [], "at": now.isoformat()}
    else:
        spec["symbol"] = symbol
        answer = _reviewed(bus, spec, symbol, settings, request_id, now)
    bus.cache_set(CACHE_TRADE_REVIEW, answer, ttl=RESCUE_BOARD_TTL_SEC)


def _reviewed(bus, spec, symbol, settings, request_id, now):
    """:func:`run_trade_review`'s gathering and the review itself."""
    adv = compute.compute_rescue_adhoc(spec)
    gains = []
    if not adv.get("error"):
        try:
            gains = _review_gains(spec, adv, compute._make_leg_pricer(symbol),
                                  settings["roll_steps"])
            adv = {**adv, "candidates": gain_moves.reword_for_gain(
                adv.get("candidates"), (adv.get("mark") or {}).get("unrealized_pnl"))}
        except Exception:  # noqa: BLE001
            _degrade.degraded("options.trade_review_gains", detail=symbol)
    try:
        dos = dossier.build_dossier(symbol)
    except Exception:  # noqa: BLE001
        _degrade.degraded("options.trade_review_dossier", detail=symbol)
        dos = {}
    env = bus.cache_get(NEWS_FEED_VIEW)
    news = trade_review.headlines_for(
        env.payload if env is not None else None, symbol,
        settings["news_days"], settings["news_max"], now)
    return trade_review.review(
        spec, adv, gains, dos, news, _market_state(bus),
        client=_review_client(settings), settings=settings,
        request_id=request_id, today=now.date(), at=now.isoformat(),
        count=compute._count_anthropic_call, market_open=mc.is_session_open(now))


@compute._paper_lock.serialized
def run_rescue_apply(bus, position_id, candidate) -> None:
    """Execute an approved rescue candidate against a paper position.

    Flow:
      1. Load the position via the SAME loader ``compute_rescue`` uses
         (``compute._load_position`` → ``paper_account_db``). If it isn't a real
         OPEN paper position (None / not found — covers captured-signal ids and
         bogus ids, which never live in ``paper_account_db``) we cache an advisory
         carrying an error note and return WITHOUT mutating anything.
      2. Find the SERVICE's own candidate. ``candidate`` is what the page
         echoed; only its identity is read (the action and the contracts it
         trades, ``rescue.candidate_key``). The candidate applied is the one on
         the menu this service published for the position
         (``cache:options:rescue:<id>``). No menu, or no row with that
         identity, applies nothing and says so: until 2026-10-04 the echo was
         applied as sent, strikes, cash and max loss included (audit AR-08).
      2b. Reprice-and-dispatch via ``paper_adjust.apply_adjustment`` with a live
         leg pricer (``compute._make_leg_pricer``) — its built-in stale-price
         guard aborts (``stale``) without mutating when prices have drifted.
      3. On a stale/failed apply, re-cache the (unchanged) advisory with the apply
         result attached so the GUI sees *why* it didn't apply. On success, refresh
         the paper view, then re-cache the advisory (now reflecting the adjusted /
         closed position) with the apply result attached.

    Fully defensive: any unexpected failure caches a minimal error advisory so the
    GUI poller isn't left hanging, never raising into the command consumer."""
    key = f"{CACHE_RESCUE}:{position_id}"
    try:
        pos = compute._load_position(position_id)
        if not pos:
            # Not a paper position (captured-signal / bogus id) — refuse cleanly.
            adv = {
                "position_id": position_id,
                "error": "not a paper position (cannot apply rescue)",
                "apply_result": {
                    "ok": False,
                    "error": "position not found — only open paper positions can be rescued",
                    "position_id": position_id,
                },
            }
            bus.cache_set(key, adv, ttl=RESCUE_BOARD_TTL_SEC)
            return

        own = _own_rescue_candidate(bus, key, position_id, candidate)
        if own is None:
            result = {"ok": False, "stale": True, "position_id": position_id,
                      "action": candidate.get("action")
                      if isinstance(candidate, dict) else None,
                      "error": "that option is no longer on this position's "
                               "rescue menu — review the refreshed options"}
        else:
            symbol = pos.get("symbol")
            price_leg = compute._make_leg_pricer(symbol, max_age=0)
            result = _paper_adjust().apply_adjustment(
                None, pos, own, price_leg=price_leg)

        ok = bool(result.get("ok"))
        if ok:
            # The position changed — refresh the paper view so the page + nav badge
            # reflect the adjustment/close, then recompute the advisory.
            refresh_paper_account(bus)

        # Recompute the advisory against the (now current) position. If the apply
        # closed/rolled it, compute_rescue returns position-not-found — fall back
        # to a minimal advisory so the GUI still gets the apply result.
        adv = compute.compute_rescue(position_id)
        if not isinstance(adv, dict) or adv.get("error"):
            adv = {"position_id": position_id, "error": (adv or {}).get("error")
                   if isinstance(adv, dict) else "advisory unavailable"}
        adv["apply_result"] = result

        bus.cache_set(key, adv, ttl=RESCUE_BOARD_TTL_SEC)
    except Exception as e:
        # Never let a bad apply kill the consumer; surface the error to the GUI.
        _degrade.degraded("options.run_rescue_apply")
        adv = {
            "position_id": position_id,
            "error": f"{type(e).__name__}: {e}",
            "apply_result": {"ok": False, "error": str(e), "position_id": position_id},
        }
        bus.cache_set(key, adv, ttl=RESCUE_BOARD_TTL_SEC)


def _own_rescue_candidate(bus, key, position_id, echoed):
    """The candidate this service published for ``position_id`` that ``echoed``
    names, or None. Read from the service's own menu; the echo supplies an
    identity and nothing else."""
    env = bus.cache_get(key)
    menu = env.payload if env is not None else None
    if not isinstance(menu, dict) or str(menu.get("position_id")) != str(position_id):
        return None
    return rescue.find_candidate(menu, echoed)


def _publish_income_open(bus, result: dict) -> None:
    """Cache one ``income_open`` outcome and publish its event.

    Stamps ``ts`` so the page can age it, and — load-bearing — a ``seq`` that
    increments per publish. Two identical refusals in a row (click Open twice on
    the same under-funded row) would otherwise be a byte-identical payload, and
    ``cache_set`` would be right to skip the write; the reader would see one
    toast for two clicks and reasonably conclude the second did nothing. The
    default ``skip_unchanged=False`` already writes, but the version alone is
    what the page gates on, so the counter makes the difference visible in the
    payload as well.
    """
    global _INCOME_OPEN_SEQ
    _INCOME_OPEN_SEQ += 1
    payload = dict(result or {})
    payload["seq"] = _INCOME_OPEN_SEQ
    payload.setdefault("ts", _dt.datetime.now(mc.CT).isoformat())
    bus.cache_set(CACHE_INCOME_OPEN, payload, ttl=INCOME_OPEN_TTL_SEC)


_INCOME_OPEN_SEQ = 0

_PAPER_CREATE_SEQ = 0


def _publish_paper_create(bus, result: dict) -> None:
    """Cache one ``paper_create`` outcome with a ``seq`` and ``ts`` (see
    CACHE_PAPER_CREATE). The booked trade dict is dropped: the page needs the
    answer, not the row, and the Ledger view carries the row."""
    global _PAPER_CREATE_SEQ
    _PAPER_CREATE_SEQ += 1
    payload = {k: v for k, v in (result or {}).items() if k != "trade"}
    payload.setdefault("status", "error")
    payload["seq"] = _PAPER_CREATE_SEQ
    payload.setdefault("ts", _dt.datetime.now(mc.CT).isoformat())
    if not _valid(PaperCreateResult, payload, "paper_create"):
        # Publishing nothing would leave the click unanswered. Say that the
        # answer could not be read, and where the truth is.
        payload = {"status": "error", "symbol": payload.get("symbol")
                   if isinstance(payload.get("symbol"), str) else None,
                   "rungs": [], "seq": _PAPER_CREATE_SEQ, "ts": payload["ts"]
                   if isinstance(payload.get("ts"), str)
                   else _dt.datetime.now(mc.CT).isoformat(),
                   "message": "The result could not be read. Check the Paper "
                              "Ledger before trying again."}
    bus.cache_set(CACHE_PAPER_CREATE, payload, ttl=PAPER_CREATE_TTL_SEC)


def run_income_open(bus, command) -> None:
    """Open one Income-board candidate into the manual paper ACCOUNT.

    ``income_open`` is a trade-OPENING command, so it takes ``_is_stale_open`` —
    the same gate ``paper_create`` takes, for the same
    reason and on the same budget. A consumer group created at id ``0`` replays
    the whole backlog, and this one MUTATES the book: it reserves collateral and
    writes a position. ``_is_stale_side_effect`` would work identically, but it
    is the gate for commands that are *not* opens, and this is an open.

    Every outcome — opened, refused, or failed — is published to
    ``cache:options:income_open``. A refusal that stayed in the log would leave
    the reader unable to tell a rule they broke from a service that is down.
    The paper view is refreshed on a successful open only: a refusal changed
    nothing, and republishing the account for it would repaint three screens to
    say so.
    """
    args = getattr(command, "args", None) or {}
    row = args.get("row") or {}
    if _is_stale_open(command):
        age = _command_age_seconds(command)
        log.warning("REJECTED stale income_open for %s: age %.0fs > %ds "
                    "(enqueue ts=%s)", row.get("symbol"), age or -1,
                    STALE_OPEN_MAX_AGE_SEC, getattr(command, "ts", None))
        _publish_income_open(bus, {
            "status": "rejected", "reason": "stale_command",
            "symbol": row.get("symbol"), "age_sec": round(age or 0, 1),
            "message": ("That request sat too long to act on — nothing was "
                        "opened. Try again from the current board.")})
        return
    result = compute.open_income_position(row, args.get("qty", 1))
    _publish_income_open(bus, result)
    if (result or {}).get("status") == "opened":
        # The book changed: the account view feeds the Paper Account page, the
        # Shares page and the nav badge, and all three are now out of date.
        refresh_paper_account(bus)


# --- X: the published market report, and ad-hoc marketing posts -------------
X_REPORTS_KEY = "cache:options:x_reports"
X_REPORTS_KEEP = 50
_X_IMAGE_MAX = 5 * 1024 * 1024
_REPORT_TAGS = ("$SPY", "$QQQ")
_REPORT_MAX_AGE_DEFAULT = 45


def _x_config():
    """(the full notifications config, its ``x`` block) - both always dicts."""
    cfg = push_notify.load_config()
    cfg = cfg if isinstance(cfg, dict) else {}
    x = cfg.get("x")
    return cfg, (x if isinstance(x, dict) else {})


def _x_configured_tags(x, kind):
    tags = x.get("hashtags")
    tags = tags.get(kind) if isinstance(tags, dict) else None
    return [t for t in tags if isinstance(t, str)] if isinstance(tags, list) else []


def _report_identity(report):
    return "|".join(str(report.get(k) or "")
                    for k in ("report_date", "slot", "as_of", "headline"))


def _report_max_age_min(x):
    """``report_max_age_min``; malformed or non-positive -> the 45-min default."""
    raw = x.get("report_max_age_min", _REPORT_MAX_AGE_DEFAULT)
    if isinstance(raw, bool):
        return _REPORT_MAX_AGE_DEFAULT
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return _REPORT_MAX_AGE_DEFAULT
    return val if val > 0 else _REPORT_MAX_AGE_DEFAULT


def _posted_reports(bus):
    env = bus.cache_get(X_REPORTS_KEY)
    p = env.payload if env is not None else None
    posted = p.get("posted") if isinstance(p, dict) else None
    return [str(i) for i in posted] if isinstance(posted, list) else []


def _remember_report(bus, ident, done):
    bus.cache_set(X_REPORTS_KEY, {"posted": ([ident] + done)[:X_REPORTS_KEEP]})


def _report_page(report, png):
    """The report's own page on the site, written when it is missing; its address,
    or None. Never raises: a page must never cost a post."""
    try:
        from services.options_svc import report_pages, site_ideas
        return report_pages.write(site_ideas.SITE_ROOT, report, png)
    except Exception:  # noqa: BLE001
        log.warning("x report: page write failed", exc_info=True)
        return None


def run_x_post_report(bus, args, now=None, picture=None, asked=None):
    """Post one published market report to X, once. Never raises.

    market_svc enqueues this whenever the published report file changes - and
    once on every market_svc restart - so a report is identified by its date,
    slot, as-of and headline and handled at most once. A report older than
    ``report_max_age_min`` (by the file's ``mtime``) is skipped AND remembered;
    so is one of unknown age (fail closed: it may be yesterday's). A dry run
    counts as done, and so does an UNCONFIRMED post (it may already be live);
    only a definite failure is retried by the next command. Returns
    ``x_post.post``'s result, or None when nothing was attempted.

    ``picture`` is the report's own picture (``report_pictures``); None draws the
    plain card. ``asked`` is when the command came in, so the minutes a picture took
    do not age the report."""
    try:
        args = args if isinstance(args, dict) else {}
        report = args.get("report")
        if not isinstance(report, dict) or not str(report.get("headline") or "").strip():
            log.info("x report: no headline; nothing to post")
            return None
        cfg, x = _x_config()
        done = _posted_reports(bus)
        ident = _report_identity(report)
        x_done = ident in done
        try:
            age_min = ((asked or time.time()) - float(args.get("mtime"))) / 60.0
        except (TypeError, ValueError):
            age_min = None
        max_age = _report_max_age_min(x)
        # ``not (<=)`` so a NaN age is stale too.
        if age_min is None or not (age_min <= max_age):
            log.info("x report: skipping %s (age %s min, max %s)", ident,
                     "unknown" if age_min is None else f"{age_min:.0f}", max_age)
            # Remembered everywhere: a stale report may be yesterday's, so it
            # never posts, even when it comes back with a fresh mtime.
            if not x_done:
                _remember_report(bus, ident, done)
            _meta_remember(bus, META_REPORTS_KEY, _meta_seen(bus, META_REPORTS_KEY),
                           ident, meta_post.NETWORKS)
            return None
        label = str(report.get("slot_label") or "").strip() or "Market report"
        headline = str(report["headline"]).strip()
        png = picture or report_card.render_report_png(report, now=now)
        # The report's own page (report_pages.py): report.html shows a newer
        # report by the next slot, so a post links the page when it has one.
        address = _report_page(report, png)
        out = None
        if x_done:
            log.info("x report: %s already handled", ident)
        else:
            tags = x_text.hashtags(_REPORT_TAGS, _x_configured_tags(x, "report"),
                                   max_tags=x_text.max_tags_from(x.get("max_tags")))
            link = (address or str(report.get("report_url") or "").strip()
                    or str(x.get("link") or ""))
            text = x_text.fit_text(f"{label}: {headline}", link, tags)
            out = x_post.post(bus, text, png, kind="report", config=cfg, now=now,
                              meta={"report": ident})
            if out.get("ok") or out.get("unknown"):
                _remember_report(bus, ident, done)
        _post_report_meta(bus, report, address, ident, f"{label}: {headline}", now)
        return out
    except Exception:
        _degrade.degraded("options.x_post_report")
        return None


def _finish_report(bus, asked):
    def finish(args, png):
        run_x_post_report(bus, args, picture=png, asked=asked)
        report_pictures.publish_cards(bus)
    return finish


def hand_off_report(bus, args):
    """Make the report's picture, then its page and posts (``report_pictures``)."""
    report_pictures.hand_off(bus, args, _finish_report(bus, time.time()),
                             max_age_min=_report_max_age_min(_x_config()[1]))


def start_report_pictures(bus):
    """At start: list the reports' cards and pick up a picture a restart cut short."""
    report_pictures.publish_cards(bus)
    report_pictures.resume(bus, _finish_report(bus, time.time()))


def _post_report_meta(bus, report, address, ident, body, now):
    """Facebook and Instagram for a report, each once (``META_REPORTS_KEY``). Needs
    the report's own page. Never raises."""
    if not address:
        log.info("meta report: %s has no page; not posted", ident)
        meta_post.record_skip(bus, "report", "no page", now=now,
                              config=push_notify.load_config(), meta={"report": ident})
        return {"skipped": "no page"}
    try:
        return _post_meta(bus, META_REPORTS_KEY, ident, kind="report", body=body,
                          symbol=None, address=address, now=now,
                          meta={"report": ident})
    except Exception as exc:  # noqa: BLE001
        _degrade.degraded("options.x_post_report.meta")
        return {"error": type(exc).__name__}


def run_x_post(bus, args, now=None):
    """One ad-hoc marketing post from Social Cards (/social). Never raises.

    ``image_b64`` (optional) must be strict base64 decoding to at most 5 MB; a
    bad or oversized image is refused and logged - the post is never sent
    without the image the author attached."""
    try:
        args = args if isinstance(args, dict) else {}
        cfg, x = _x_config()
        raw_tags = args.get("tags")
        tags = x_text.hashtags(
            [], [t for t in raw_tags if isinstance(t, str)]
            if isinstance(raw_tags, list) else [],
            max_tags=x_text.max_tags_from(x.get("max_tags")))
        text = x_text.fit_text(str(args.get("text") or ""),
                               str(args.get("link") or ""), tags)
        png = None
        b64 = args.get("image_b64")
        if b64:
            if not isinstance(b64, str):
                x_post.record_refusal(bus, "marketing", text, "image did not decode",
                                      now=now, image=True)
                return None
            b64 = b64.strip()
            # Cheap guard BEFORE decoding: every 4 characters carry 3 bytes.
            if len(b64) * 3 // 4 - b64[-2:].count("=") > _X_IMAGE_MAX:
                x_post.record_refusal(bus, "marketing", text, "image over 5 MB",
                                      now=now, image=True)
                return None
            try:
                png = base64.b64decode(b64, validate=True)
            except (binascii.Error, ValueError):
                x_post.record_refusal(bus, "marketing", text, "image did not decode",
                                      now=now, image=True)
                return None
            if len(png) > _X_IMAGE_MAX:
                x_post.record_refusal(bus, "marketing", text, "image over 5 MB",
                                      now=now, image=True)
                return None
        return x_post.post(bus, text, png or None, kind="marketing", config=cfg, now=now)
    except Exception:
        _degrade.degraded("options.x_post")
        return None


# ── the command table ─────────────────────────────────────────────────────────
# One function per ``cmd:options`` command, registered by name. ``handle_command``
# (below) is the lookup; what each command means is documented in ITS docstring,
# which two tests in test_handlers.py hold equal to this table.
#
# Until 2026-10-04 this was one 370-line if/elif chain (audit CQ-03). The bodies
# below are that chain's branches, moved without change, with one exception: the
# replay guard is applied by the dispatcher for every name in _REPLAY_GUARDED, so
# a handler no longer has to remember it. ``calc_rate`` was listed there and
# documented as guarded, and its branch never checked.
_COMMANDS: dict = {}


def _command(*names):
    """Register the decorated function as the handler for each of ``names``."""
    def register(fn):
        for name in names:
            if name in _COMMANDS:
                raise ValueError(f"command {name!r} is registered twice")
            _COMMANDS[name] = fn
        return fn
    return register


# Why each replay-guarded command must not run again, for the refusal's log line.
_STALE_WHY = {
    "rescue_apply": "a replayed adjustment would re-mutate the book",
    "gamma_analyze": "a replayed command must not re-bill a Claude call",
    "calc_rate": "a replayed rating would re-spend its Schwab calls for a dialog "
                 "nobody has open",
    "dossier": "a replayed lookup must not re-spend its Schwab calls",
    "trade_review": "a replayed review must not re-bill a Claude call for a "
                    "dialog nobody has open",
    "scalp_refresh": "a replayed refresh must not re-fetch the scalp's bars and "
                     "chains",
    "scalp_prob_refit": "a replayed refit would fit and store another version "
                        "for nothing",
    "x_post": "a replayed command must not re-post to X",
    "x_post_report": "a replayed command must not re-post to X",
    "paper_reset": "a replayed reset would wipe the paper account",
    "paper_close": "a replayed close would act on a price that has moved",
    "paper_delete": "a replayed delete would remove a ledger row",
    "paper_delete_closed": "a replayed delete would remove the ledger's closed history",
    "captured_close": "a replayed close would act on a price that has moved",
    "set_autoclose": "a replayed toggle would put the switch back to an old value",
    "set_manual_paper_lifecycle": "a replayed toggle would put the switch back to "
                                  "an old value",
}


def _refuse_stale(bus, command) -> None:
    """Log a replay-guarded command that waited too long, and tell the one page
    that is watching for an answer."""
    args = command.args if isinstance(command.args, dict) else {}
    subject = args.get("position_id", args.get("symbol"))
    log.warning("REJECTED stale %s%s: age %.0fs > %ds (ts=%s) — %s",
                command.type, f" for {subject!r}" if subject is not None else "",
                _command_age_seconds(command) or -1, STALE_OPEN_MAX_AGE_SEC,
                getattr(command, "ts", None),
                _STALE_WHY.get(command.type, "a replayed command must not run again"))
    if command.type == "x_post":
        # Social Cards (/social) is watching its log; a silent drop reads as a hang.
        x_post.record_refusal(bus, "marketing", str(args.get("text") or ""),
                              "expired in the queue")


def command_dropped(bus, command, why) -> None:
    """A command on ``cmd:options`` that will never run (see the scaffold's
    ``on_dropped``): stranded by a restart, or expired in the queue. Answer the
    page that is still waiting on it. Never raises.

    Only two commands have somebody waiting on a result view: the Paper button
    (``cache:options:paper_create``) and Social Cards (/social)'s post. For the rest the
    page shows its last good view, which is the truth."""
    try:
        kind = getattr(command, "type", None)
        args = command.args if isinstance(getattr(command, "args", None), dict) else {}
        if kind == "paper_create":
            raw = args.get("signal")
            sig = raw if isinstance(raw, dict) else {}
            _publish_paper_create(bus, {
                "status": "error", "symbol": sig.get("symbol"),
                "type": sig.get("type"), "expiration": sig.get("expiration"),
                "rungs": [],
                "message": "The request was not processed ("
                           + ("the service restarted" if why == "restart"
                              else "it waited too long")
                           + "). Try again."})
        elif kind == "x_post":
            x_post.record_refusal(bus, "marketing", str(args.get("text") or ""),
                                  "the service restarted" if why == "restart"
                                  else "expired in the queue")
    except Exception:  # noqa: BLE001 — telling the page must never raise
        log.exception("command_dropped failed")


@_command("rescan")
def _cmd_rescan(bus, command):
    rescan(bus)


@_command("calibration_refresh")
def _cmd_calibration_refresh(bus, command):
    # Also runs from the scheduler's startup one-shot and its nightly slot.
    # It is a command as well because dev suppresses schedulers, and a page
    # feature that can never populate in dev is one no future change to it
    # can be verified against.
    refresh_calibration(bus)


@_command("swing_scan")
def _cmd_swing_scan(bus, command):
    swing_scan(bus, command.args)


@_command("income_open")
def _cmd_income_open(bus, command):
    run_income_open(bus, command)


@_command("refresh_paper")
def _cmd_refresh_paper(bus, command):
    refresh_paper_account(bus)


@_command("paper_entry")
def _cmd_paper_entry(bus, command):
    # No account -> don't run the cycle; refresh so the page shows the
    # no-account state.
    if compute.has_paper_account():
        compute.run_entry_cycle()
    refresh_paper_account(bus)


@_command("paper_manage")
def _cmd_paper_manage(bus, command):
    run_manage_and_refresh(bus)


@_command("paper_reset")
def _cmd_paper_reset(bus, command):
    compute.reset_paper_account(float(command.args.get("starting_balance", 25000.0)))
    refresh_paper_account(bus)


@_command("paper_create")
def _cmd_paper_create(bus, command):
    # R5: refuse a stale manual paper-open (a restart replay would open on
    # stale economics). Surfaced via the R1 results list + logged; the ledger
    # is still refreshed so the page repaints.
    raw = command.args.get("signal")
    sig = raw if isinstance(raw, dict) else {}
    if _is_stale_open(command):
        age = _command_age_seconds(command)
        log.warning(
            "REJECTED stale paper_create for %s: age %.0fs > %ds (enqueue ts=%s)",
            sig.get("symbol"), age or -1, STALE_OPEN_MAX_AGE_SEC,
            getattr(command, "ts", None))
        _publish_paper_create(bus, {"status": "stale", "symbol": sig.get("symbol"),
                                    "type": sig.get("type"),
                                    "expiration": sig.get("expiration"),
                                    "qty": None, "rungs": [],
                                    "message": "The request waited too long to be "
                                               "processed. Try again."})
    else:
        try:
            outcome = compute.create_paper_trade(sig, command.args.get("qty", 1)) or {}
        except Exception:
            # Answer the page before the scaffold dead-letters the command: a
            # raise (a locked trades.db, say) must not be a button that does
            # nothing. Re-raised so the traceback and dead-letter still happen.
            _publish_paper_create(bus, {
                "status": "error", "symbol": sig.get("symbol"),
                "type": sig.get("type"), "expiration": sig.get("expiration"),
                "rungs": [],
                "message": "The paper ledger could not process the request."})
            raise
        if outcome.get("status") == "refused":
            log.info("REFUSED paper_create %s %s: %s", sig.get("symbol"),
                     outcome.get("code"), outcome.get("message"))
        elif outcome.get("status") == "error":
            log.warning("paper_create error for %s: %s", sig.get("symbol"),
                        outcome.get("message"))
        _publish_paper_create(bus, outcome)
    refresh_paper_trades(bus)


@_command("paper_reload")
def _cmd_paper_reload(bus, command):
    refresh_paper_trades(bus)


@_command("paper_close")
def _cmd_paper_close(bus, command):
    compute.close_paper(command.args.get("trade_id"),
                        command.args.get("debit", 0.0))
    refresh_paper_trades(bus)


@_command("paper_delete")
def _cmd_paper_delete(bus, command):
    compute.delete_paper(command.args.get("trade_id"))
    refresh_paper_trades(bus)


@_command("paper_delete_closed")
def _cmd_paper_delete_closed(bus, command):
    compute.delete_closed_paper()
    refresh_paper_trades(bus)


@_command("paper_analyze")
def _cmd_paper_analyze(bus, command):
    res = compute.analyze_paper(command.args.get("trade_id"))
    bus.cache_set(CACHE_PAPER_ANALYZE, res)


@_command("captured_reload")
def _cmd_captured_reload(bus, command):
    refresh_captured(bus)
    publish_tracked(bus)


@_command("captured_reprice")
def _cmd_captured_reprice(bus, command):
    res = compute.reprice_captured()
    # Cache the repriced signal list (so the table shows fresh marks) +
    # the flags list (so the page can notify) under separate views.
    _publish_captured(bus, res["signals"])
    bus.cache_set(CACHE_CAPTURED_FLAGS, {"flags": res["flags"]})
    _notify_captured(bus, res.get("signals"))


@_command("captured_close")
def _cmd_captured_close(bus, command):
    sid = command.args.get("signal_id")
    compute.close_captured(sid,
                           command.args.get("exit_val", 0.0),
                           command.args.get("reason", "MANUAL_CLOSE"))
    # Drop ONLY the closed signal from the cached view, preserving the live
    # marks on the remaining rows (don't revert to the persisted view).
    remove_closed_from_captured(bus, sid)


@_command("site_idea_performance")
def _cmd_site_idea_performance(bus, command):
    # The EOD Report's Trade ideas rows, for the public Ideas page's tile.
    from services.options_svc import site_ideas
    if not site_ideas.set_performance(command.args or {}):
        log.info("site idea performance: not written")


@_command("set_autoclose")
def _cmd_set_autoclose(bus, command):
    # Settings toggle write-through: gate the SCHEDULED captured-manage cycle.
    enabled = bool((command.args or {}).get("enabled", True))
    bus.cache_set(CACHE_AUTOCLOSE_ENABLED, {"enabled": enabled})
    _save_toggle("autoclose", enabled)


@_command("set_manual_paper_lifecycle")
def _cmd_set_manual_paper_lifecycle(bus, command):
    # Settings toggle write-through: gate the MANUAL paper account's opt-in
    # break-even lifecycle. Defaults False — only an explicit enable turns it
    # on.
    enabled = bool((command.args or {}).get("enabled", False))
    bus.cache_set(CACHE_MANUAL_PAPER_LIFECYCLE, {"enabled": enabled})
    _save_toggle("manual_paper_lifecycle", enabled)


@_command("gamma_refresh")
def _cmd_gamma_refresh(bus, command):
    refresh_gamma(bus, command.args.get("symbol", "$SPX"))


@_command("gamma_explain")
def _cmd_gamma_explain(bus, command):
    res = compute.gamma_explain(command.args.get("symbol", "$SPX"))
    bus.cache_set(CACHE_GAMMA_EXPLAIN, res)


@_command("gamma_analyze")
def _cmd_gamma_analyze(bus, command):
    # Replay-guarded (see _REPLAY_GUARDED): a PAID Claude call.
    res = compute.gamma_analyze()
    bus.cache_set(CACHE_GAMMA_ANALYZE, res)
    # Record ad-hoc runs to history too, under a time-stamped slot so repeated
    # clicks in a day are each kept (distinct from the scheduled slots).
    import datetime as _dt
    from zoneinfo import ZoneInfo as _ZI
    _now = _dt.datetime.now(_ZI("America/Chicago"))
    _persist_briefing(res, f"adhoc-{_now.strftime('%H%M')}", _now)
    publish_gamma_briefing_index(bus)


@_command("gamma_history")
def _cmd_gamma_history(bus, command):
    run_gamma_history(bus, command.args.get("date"), command.args.get("slot"))


@_command("sim_fetch")
def _cmd_sim_fetch(bus, command):
    a = command.args or {}
    lazy = {"lazy": True, "expiries": a.get("expiries")} if a.get("lazy") else {}
    meta = compute.sim_fetch(a.get("symbol", "SPY"), **lazy)
    # The chain goes FIRST: the page reacts to the meta version and then
    # reads the chain, so chain-already-written is the only skew it can see
    # (the gamma history ordering, for the same reason).
    chain = meta.pop("chain", None) if isinstance(meta, dict) else None
    bus.cache_set(CACHE_SIM_CHAIN, {"symbol": (meta or {}).get("symbol"),
                                           "chain": chain})
    bus.cache_set(CACHE_SIM_META, meta)


@_command("sim_fetch_expiry")
def _cmd_sim_fetch_expiry(bus, command):
    a = command.args or {}
    meta = compute.sim_fetch_expiry(a.get("symbol"), a.get("expiry"))
    if meta is not None:
        # Merge the one new expiry into the cached grid chain for the same
        # symbol, then write chain BEFORE meta, as sim_fetch does.
        extra = meta.pop("chain", None)
        env = bus.cache_get(CACHE_SIM_CHAIN)
        cached = env.payload if env is not None else None
        base = ((cached or {}).get("chain")
                if (cached or {}).get("symbol") == meta.get("symbol") else None)
        bus.cache_set(CACHE_SIM_CHAIN, {"symbol": meta.get("symbol"),
                                               "chain": compute.merge_chains(base, extra)})
        bus.cache_set(CACHE_SIM_META, meta)


@_command("sim_run")
def _cmd_sim_run(bus, command):
    a = command.args or {}
    result = compute.sim_run(
        a.get("symbol"), a.get("expiry"), a.get("kind"), a.get("strike"),
        a.get("direction"), a.get("dt", 5.0), a.get("mult", 1.5),
        legs=a.get("legs"))
    bus.cache_set(CACHE_SIM_RESULT, result)


@_command("sim_replay")
def _cmd_sim_replay(bus, command):
    a = command.args or {}
    res = compute.sim_replay(
        a.get("symbol"), a.get("expiry"), a.get("kind"),
        a.get("strike"), a.get("direction"), a.get("lookback", "auto"),
        legs=a.get("legs"))
    bus.cache_set(CACHE_SIM_REPLAY, res)


@_command("calc_load")
def _cmd_calc_load(bus, command):
    a = command.args or {}
    # Both the Calculator and Rescue's ad-hoc form ask for a lazy load: every
    # listed expiration, strikes for the nearest two. The eager branch below
    # survives for a symbol whose expiration list cannot be fetched.
    lazy = {"lazy": True, "expiries": a.get("expiries")} if a.get("lazy") else {}
    cc = compute.calc_load_symbol(a.get("symbol", "SPY"), **lazy)
    bus.cache_set(CACHE_CALC_CHAIN, cc)


@_command("calc_load_expiry")
def _cmd_calc_load_expiry(bus, command):
    a = command.args or {}
    env = bus.cache_get(CACHE_CALC_CHAIN)
    cc = compute.calc_load_expiry(env.payload if env is not None else None,
                                  a.get("symbol"), a.get("expiry"))
    if cc is not None:          # a stale click writes nothing
        bus.cache_set(CACHE_CALC_CHAIN, cc)


@_command("calc_compute")
def _cmd_calc_compute(bus, command):
    result = compute.calc_compute(**(command.args or {}))
    bus.cache_set(CACHE_CALC_RESULT, result)


@_command("calc_iv")
def _cmd_calc_iv(bus, command):
    a = command.args or {}
    res = compute.calc_iv(a.get("spot"), a.get("strike"),
                          a.get("option_type"), a.get("mark"),
                          a.get("expiry"), a.get("rate", 0.045))
    bus.cache_set(CACHE_CALC_IV, res)


@_command("calc_rate")
def _cmd_calc_rate(bus, command):
    # Replay-guarded (see _REPLAY_GUARDED): harmless to repeat, but it spends
    # Schwab calls answering a dialog nobody has open.
    a = command.args or {}
    env = bus.cache_get(CACHE_CALC_CHAIN)
    out = rate_trade.rate(a.get("symbol"), a.get("structure"), a.get("legs"),
                          env.payload if env is not None else None,
                          market_state=_market_state(bus))
    # Always answers its request - a refusal is a sentence the dialog shows,
    # never a silence it would wait out.
    bus.cache_set(CACHE_CALC_RATING, {
        "request_id": a.get("request_id"), "symbol": a.get("symbol"),
        "legs": a.get("legs"), "row": out.get("row"), "error": out.get("error")})


@_command("dossier")
def _cmd_dossier(bus, command):
    # The Symbol page's lookup for a ticker the cache cannot answer.
    # Replay-guarded (see _REPLAY_GUARDED): each fetch is 4-5 Schwab calls.
    #
    # The symbol becomes part of a Redis KEY NAME, and build_dossier stores
    # it exactly as passed - so it is cleaned here, once, and that one value
    # is used for both the fetch and the key.
    symbol = clean_symbol((command.args or {}).get("symbol"))
    if symbol is None:
        log.warning("dossier: refusing malformed symbol %r",
                    (command.args or {}).get("symbol"))
        return
    # A duplicate queued behind a slow command, or a second tab: the cache
    # answered moments ago (see DOSSIER_DEDUP_SEC).
    recent = _recent_dossier(bus, symbol)
    if recent is not None:
        log.info("dossier: %s written %.0fs ago (< %ds) — not re-fetching",
                 symbol, recent, DOSSIER_DEDUP_SEC)
        return
    payload = dossier.build_dossier(symbol)
    bus.cache_set(dossier_key(symbol), payload,
                  ttl=DOSSIER_TTL_SEC)


@_command("scalp_refresh")
def _cmd_scalp_refresh(bus, command):
    # The Opening Scalp page's refresh: rebuild and republish cache:options:scalp.
    # Replay-guarded (see _REPLAY_GUARDED): a build re-fetches bars and chains.
    # Slow lane: tens of seconds of fetches, and it touches no paper book. A
    # probability already shown today is not recomputed (scalp_call freezes it).
    scalp_call.run(bus)
    # Then the intraday section, which that republish leaves out: inside a slot's
    # window its call is filled (or reused, if the slot already made it); off a
    # window today's published slots are put back - never an off-slot call. Run
    # after the 08:36 call, not inside it: each takes the run lock itself.
    try:
        scalp_intraday_call.run_slot(bus, scalp_intraday_call.current_slot())
    except Exception:
        log.exception("scalp_refresh: the intraday section degraded")


@_command("scalp_prob_refit")
def _cmd_scalp_prob_refit(bus, command):
    # Fit the chance-of-target weights now, as the Saturday slot does. Replay-
    # guarded (see _REPLAY_GUARDED): each run stores a new version. Slow lane:
    # a fit takes seconds to minutes and touches no paper book. Publishes
    # nothing: the next call reads the new weights (scalp_prob_fit.refit never
    # raises; it counts its own failure).
    out = scalp_prob_fit.refit()
    log.info("scalp_prob_refit: version %s, rows %s, %.1fs",
             out.get("version"), out.get("rows"), out.get("seconds") or 0.0)


@_command("model_health_rebuild")
def _cmd_model_health_rebuild(bus, command):
    # Model Health's Recompute button: score the stated chances now, as the
    # nightly step does, whatever [model_health] enabled says. Report only.
    # Slow lane: it reads the scalp and signal stores for seconds and touches no
    # paper book. Not replay-guarded: a replay recomputes the same view, and an
    # unchanged payload bumps no version (run never raises; it counts its own
    # failure).
    out = model_health.run(bus)
    log.info("model_health_rebuild: %s",
             "published" if out is not None else "failed (degraded)")


@_command("x_post")
def _cmd_x_post(bus, command):
    # A public post on X. Replay-guarded (see _REPLAY_GUARDED).
    # ``x_post`` carries its image as base64 in the command itself, so it stays
    # in cmd:options until the stream trims (~1000 commands) - acceptable at a
    # handful of posts a day.
    run_x_post(bus, command.args or {})


@_command("x_post_report")
def _cmd_x_post_report(bus, command):
    # A public post on X. Replay-guarded (see _REPLAY_GUARDED). The report's picture
    # is made first, on a thread of its own, so this lane never waits on it.
    hand_off_report(bus, command.args or {})


@_command("expected_move")
def _cmd_expected_move(bus, command):
    a = command.args or {}
    res = compute.compute_expected_move(
        a.get("symbol"), a.get("expiry"), a.get("legs") or [],
        a.get("lookback", "auto"))
    bus.cache_set(CACHE_EXPECTED_MOVE, res)


@_command("em_chain")
def _cmd_em_chain(bus, command):
    res = compute.em_chain_meta((command.args or {}).get("symbol", "SPY"))
    bus.cache_set(CACHE_EM_CHAIN, res)


@_command("rescue")
def _cmd_rescue(bus, command):
    # position_id may be a paper int OR a captured signal_id string. Coerce
    # to int only for the paper path (the paper loader expects an int id); a
    # captured signal_id is passed through as-is.
    source = command.args.get("source", "paper")
    pid = command.args["position_id"]
    if source == "paper":
        pid = int(pid)
    run_rescue(bus, pid, source)


@_command("rescue_adhoc")
def _cmd_rescue_adhoc(bus, command):
    # The page sends {"type":"rescue_adhoc","args":{"spec": {...}}}; tolerate
    # the spec being the args dict itself as a fallback.
    # ``slot`` says which page asked (``RESCUE_SLOTS``).
    slot = command.args.get("slot")
    run_rescue_adhoc(bus, command.args.get("spec") or command.args,
                     slot if isinstance(slot, str) else "adhoc")


@_command("trade_review")
def _cmd_trade_review(bus, command):
    # Replay-guarded and on the slow lane: one Claude call and a few Schwab
    # calls, for the dialog that asked.
    run_trade_review(bus, command.args.get("spec"), command.args.get("request_id"))


@_command("rescue_apply")
def _cmd_rescue_apply(bus, command):
    # Replay-guarded (see _REPLAY_GUARDED): it MUTATES the paper book.
    run_rescue_apply(bus, int(command.args["position_id"]),
                     command.args["candidate"])


def handle_command(bus, command) -> None:
    """Dispatch a ``cmd:options`` command. ``rescan`` → full rescan;
    ``swing_scan`` → on-demand parameterized swing scan;
    ``income_open`` (args row, qty) → open one income candidate (a cash-secured
    put or a covered call) into the manual paper ACCOUNT — note the ACCOUNT, not
    the ledger ``paper_create`` writes;
    ``refresh_paper`` →
    re-read the paper account; ``paper_entry``/``paper_manage`` → run the cycle
    (guarded on an existing account) then refresh; ``paper_reset`` → reset the
    account then refresh; ``paper_create`` (args signal, qty) → create + persist a
    paper trade from a signal then refresh the ledger; ``paper_reload`` → re-read
    the trade ledger;
    ``paper_close``/``paper_delete``/``paper_delete_closed`` → run the lifecycle
    action then refresh the ledger; ``paper_analyze`` → analyze the selected
    trade, cache the result + publish; ``captured_reload`` → re-read open signals;
    ``captured_reprice`` → reprice all open signals, cache the repriced list +
    flags (two views) + publish both; ``captured_close`` → manually close a signal
    then refresh; ``set_autoclose`` (args enabled) → write the auto-close master toggle;
    ``site_idea_performance`` (args as_of, periods) → the EOD Report's Trade ideas
    rows, written to the public Ideas page's tile;
    ``set_manual_paper_lifecycle`` (args enabled) → write the MANUAL paper
    account's opt-in break-even-lifecycle toggle (default OFF);
    ``gamma_refresh`` (args symbol, default ``$SPX``) → recompute the
    Gamma snapshot; ``gamma_explain`` (args symbol) → build the Explain body, cache
    + publish; ``gamma_analyze`` → build the bundled SPX/SPY/QQQ prompt, cache +
    publish; ``sim_fetch`` (args symbol, lazy?, expiries?) → fetch the simulator
    ChainSnapshot (stashed in-process), cache the grid chain then the selector meta
    + publish; ``sim_fetch_expiry`` (args symbol/expiry) → add one expiry to the
    stashed snapshot, merge its chain into the grid chain, cache meta + publish
    (nothing on a stale click); ``sim_run`` (args
    symbol/expiry/kind/strike/direction/dt/mult) → compute both sweeps, cache the
    result + publish; ``calc_load`` (args symbol, lazy?, expiries?) → fetch the
    quote + option chain, cache the loader payload (chain dict + price + range, and
    every listed expiration when lazy) + publish; ``calc_load_expiry`` (args
    symbol/expiry) → merge one expiry's strikes into the cached loader payload +
    publish (nothing on a stale click); ``calc_compute``
    (args = the calc params dict) → run the summary + P&L grid math, cache the
    result + publish; ``calc_iv`` (args spot/strike/option_type/mark/expiry/rate) →
    imply IV from the option mark at the intraday time-to-expiry, cache + publish;
    ``calc_rate`` (args request_id/symbol/structure/legs) → grade the Calculator's
    legs with the Strategy Finder's scorer and checklist stamps against the cached
    calc chain, cache ``{request_id, symbol, legs, row, error}`` + publish
    (replay-guarded);
    ``dossier`` (args symbol) → fetch one ticker's dossier, cache it per symbol
    under ``dossier_key`` for ``DOSSIER_TTL_SEC`` + publish (replay-guarded; a
    symbol failing ``shared.symbols.clean_symbol`` writes nothing);
    ``expected_move`` (args symbol/expiry/legs) → build the
    expected-move cone payload, cache the result + publish; ``em_chain`` (args
    symbol) → expirations + strike ladders for the Expected Move dropdowns;
    ``rescue`` (args
    position_id) → compute the ranked rescue advisory for one paper position, cache
    per-id + publish; ``rescue_adhoc`` (args = a user-defined trade spec) → the same
    ranked advisory for a trade the paper book does not hold (advisory-only, cached
    under the ``:adhoc`` id); ``trade_review`` (args spec/request_id) → the
    Portfolio page's Review: the rescue menu plus the gain-side moves, the
    symbol's dossier and headlines, one Claude call whose figures are checked
    against the app's facts, cached with the ``request_id`` + publish
    (replay-guarded, slow lane); ``rescue_apply`` (args position_id, candidate) →
    execute the approved candidate against the paper position (stale-price guarded),
    refresh the paper view + re-cache the advisory; ``sim_replay`` (args symbol/legs)
    → step the position along the underlying's recent path, cache the six-panel
    trace + publish; ``gamma_history`` (args symbol, date) → build the standalone
    intraday history report, cache the HTML + publish; ``calibration_refresh`` →
    rebuild the realized-outcome calibration from signals.db + publish;
    ``x_post_report`` (args report, mtime) → post a published market report to X
    with its image card, once per report and only while fresh (replay-guarded);
    ``x_post`` (args text/link/tags/image_b64) → one ad-hoc marketing post to X
    (replay-guarded); ``scalp_refresh`` → rebuild the Opening Scalp's morning call
    and publish ``cache:options:scalp`` (replay-guarded; before the 08:36 call
    time or on a closed day it republishes the last call and fetches nothing;
    one run at a time with the 08:36 slot), then fill the current intraday slot
    inside its window, or put today's published slots back off one (never an
    off-slot call); ``scalp_prob_refit`` → fit the Opening Scalp's chance-of-target
    weights from the stored history and keep them as a new version (replay-guarded,
    slow lane; publishes nothing - the next call reads the new weights);
    ``model_health_rebuild`` → score the stated chances against their outcomes and
    republish ``cache:options:model_health`` plus the dated report (report only,
    slow lane, runs whatever ``[model_health] enabled`` says); else no-op.

    ⚠ This list IS the API the GUI codes against, and prose drifts:
    ``gamma_history``/``rescue_adhoc``/``sim_replay`` were implemented and missing
    from here until 2026-08-20. Two tests in test_handlers.py now fail on drift in
    either direction, so registering a command without a line here is a red suite.

    The code is the ``_COMMANDS`` table above: one ``_cmd_*`` function per
    command, registered by name. This function only looks the name up, refuses a
    replay-guarded command that waited too long (``_REPLAY_GUARDED`` — applied
    HERE, so a handler cannot forget it), and calls the handler."""
    handler = _COMMANDS.get(getattr(command, "type", None))
    if handler is None:
        return
    if _is_stale_side_effect(command):
        _refuse_stale(bus, command)
        return
    handler(bus, command)
