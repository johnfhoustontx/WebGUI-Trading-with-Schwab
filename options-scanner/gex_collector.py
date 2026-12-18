#!/usr/bin/env python
"""Background GEX/Charm snapshot collector.

Now runs primarily in-tool: the gamma tool auto-starts the collector on a
background thread. This script is a manual standalone fallback for running the
collector without the gamma tool open; an advisory lock (data/gex_collector.lock)
ensures only one collector runs at a time. Polls Schwab every 5 minutes on
wall-clock boundaries and writes snapshots to gex_history.db.
"""
from __future__ import annotations

import contextlib
import json
import logging
import math
import os
import sys
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import chain_carry
import flow_skew
from gamma_tool import GammaEngine
import gex_history_db as db

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # repo root
from shared import symbols as _symbols  # noqa: E402
from shared.raw_minute import RawMinute  # noqa: E402
import iv_analysis

TZ = ZoneInfo("America/Chicago")
# POLICY: every symbol a named UI surface renders lives in this STATIC base, not
# in `Top 20.xlsx`. That workbook is GITIGNORED, so anything load-bearing left to
# it works on this box and silently degrades on a fresh clone (or the moment
# someone edits a row). Two surfaces depend on that guarantee:
#
#   $NDX      — tools/nq_hud.py. It was already collected, but only because it
#               happens to sit in the workbook; without it the HUD degrades to
#               its QQQ proxy, whose structural call-overwriting flow can invert
#               the apparent gamma sign. (When $NDX was added the universe was 82
#               symbols before and after — it was already in the workbook, so
#               that particular change fetched no extra chains.)
#   Net Prem  — the Dealer Positioning group view (services/options_svc/
#               net_premium.py). A symbol it groups but nobody collects has no
#               premium history, so it renders as a permanently empty line.
#               test_net_premium.py pins this against SYMBOLS, not against
#               collection_symbols(), for exactly the fail-open reason above.
#
# COST of the 2026-08-05 Net Prem additions, which is NOT uniform — state both:
# the 11 SPDR sectors were collected by nothing, while IWM/DIA and the ten
# mega-caps merely happen to be in this box's workbook already. So
# collection_symbols() goes 82 -> 93 (+11) WITH the workbook, but 5 -> 28 (+23)
# on a fresh clone. Over the 440-min 1-min-poll window that is ~4.8k extra
# /chains calls/day here, ~10.1k on a clone — quote BOTH, never just the local
# one; which number applies depends on a file you cannot see in git.
# Two further costs are easy to miss: poll_once's pool overlaps the FETCH only
# (see its docstring on historically dropping ~37% of 1-min slots), so each added
# symbol also costs a SERIAL engine calc + SQLite insert inside the 60s budget;
# and each writes one gex_history.db row per poll, on a DB that has already
# needed a manual ~1 GB VACUUM.
SYMBOLS = _symbols.collection_base()
POLL_INTERVAL_MIN = 1
START_HOUR, START_MIN = 8, 0
STOP_HOUR, STOP_MIN = 15, 20
# Chain-fetch pool for poll_once: modest, because the proxy still spaces upstream
# calls ~0.2s apart — the pool's job is to overlap per-call LATENCY, not to burst.
POLL_FETCH_WORKERS = 6

log = logging.getLogger("gex_collector")


def collection_symbols():
    """Dynamic collection universe: the index base (SYMBOLS) unioned with the
    scan watchlist (BASE ∪ Top 20.xlsx), deduped + order-preserving.

    SYMBOLS is listed FIRST so ``$VIX`` (absent from the watchlist) is always
    retained. Defensive: any watchlist import/read failure falls back to the
    static SYMBOLS so a poll never crashes over the watchlist."""
    try:
        import watchlist
        extra = watchlist.get_scan_symbols()
    except Exception:
        log.warning("watchlist unavailable; collecting index base only",
                    exc_info=True)
        return list(SYMBOLS)
    out, seen = [], set()
    for s in list(SYMBOLS) + list(extra or []):
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


LOCK_PATH = Path(__file__).parent / "data" / "gex_collector.lock"
# Derived from POLL_INTERVAL_MIN (defined above) so it can't silently drift if
# the poll interval changes. == 120 at POLL_INTERVAL_MIN=1.
LOCK_TTL_SEC = POLL_INTERVAL_MIN * 60 * 2  # 2 poll intervals; matches gex_status.STALE_AFTER_SEC


def read_lock(path):
    """Parse the lock file. Missing or corrupt -> None (never raises)."""
    try:
        return json.loads(Path(path).read_text())
    except (FileNotFoundError, ValueError, OSError):
        return None


def is_lock_fresh(lock, now, *, ttl=LOCK_TTL_SEC):
    """True if the lock dict's heartbeat is within ttl seconds of now."""
    if not lock:
        return False
    hb = lock.get("heartbeat")
    return hb is not None and (now - hb) <= ttl


def acquire_collector_lock(path, *, source, owner, now, ttl=LOCK_TTL_SEC):
    """Try to take ownership of the collector lock.

    Returns True (and writes our identity + heartbeat) when the lock is
    absent, stale, or already ours. Returns False (defer) when a FRESH lock
    owned by someone else exists.

    NOTE: this is an ADVISORY, best-effort lock. The check is read-then-write,
    not atomic (no O_EXCL), so a tiny TOCTOU window lets two processes both
    acquire. Correctness ultimately rests on the idempotent per-boundary
    snapshot writes in poll_once: rows share a snapped `ts`, so a concurrent
    writer replaces rather than duplicates. Do not assume hard mutual exclusion.
    """
    path = Path(path)
    existing = read_lock(path)
    if (existing and is_lock_fresh(existing, now, ttl=ttl)
            and existing.get("owner") != owner):
        return False
    _write_lock(path, source=source, owner=owner, now=now)
    return True


def touch_lock(path, *, source, owner, now):
    """Refresh the heartbeat (called after each successful poll)."""
    _write_lock(Path(path), source=source, owner=owner, now=now)


def release_lock(path, *, owner):
    """Delete the lock iff we own it (never raises)."""
    path = Path(path)
    existing = read_lock(path)
    if existing and existing.get("owner") == owner:
        try:
            path.unlink()
        except OSError:
            pass


def _write_lock(path, *, source, owner, now):
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(
            {"owner": owner, "source": source, "heartbeat": now}))
    except OSError as e:
        log.warning("Could not write collector lock %s: %s", path, e)


def next_boundary(now: datetime) -> datetime:
    """Next POLL_INTERVAL_MIN-aligned wall-clock time strictly after `now`."""
    minute = (now.minute // POLL_INTERVAL_MIN + 1) * POLL_INTERVAL_MIN
    base = now.replace(second=0, microsecond=0)
    if minute >= 60:
        return base.replace(minute=0) + timedelta(hours=1)
    return base.replace(minute=minute)


def _maybe_lock(lock):
    return lock if lock is not None else contextlib.nullcontext()


def live_spots(quotes_payload) -> dict:
    """``{symbol: last_price}`` from a raw Schwab ``/quotes`` payload.

    The shape is ``{SYM: {"quote": {"lastPrice": ...}}}``. Only positive, real
    numbers survive: a zero or absent ``lastPrice`` is the off-hours "no print"
    sentinel, and letting it through would overwrite a merely-stale spot with 0
    and collapse every GEX number computed from it. Fully defensive — a
    malformed payload yields ``{}``, i.e. "re-anchor nothing".
    """
    out: dict = {}
    if not isinstance(quotes_payload, dict):
        return out
    for symbol, info in quotes_payload.items():
        if not isinstance(info, dict):
            continue
        quote = info.get("quote")
        if not isinstance(quote, dict):
            continue
        last = quote.get("lastPrice")
        # bool is an int subclass; a True here would price the chain at 1.0.
        if isinstance(last, bool) or not isinstance(last, (int, float)):
            continue
        if last > 0:
            out[symbol] = float(last)
    return out


def _is_regular_hours(now) -> bool:
    """Whether ``now`` is inside the regular cash session. Defensive: if the
    shared calendar can't be reached, claim REGULAR — that is the no-change
    answer, and a broken import must not start rewriting spot prices."""
    try:
        root = str(Path(__file__).resolve().parents[1])
        if root not in sys.path:
            sys.path.insert(0, root)
        from shared import market_calendar as mc

        return mc.is_regular_hours(now)
    except Exception:  # noqa: BLE001 — never let a calendar hiccup break a poll
        log.debug("market_calendar unavailable; treating as regular hours",
                  exc_info=True)
        return True


def _reanchor_spots(client, symbols, fetched, now, spots_out=None) -> int:
    """Overwrite each chain's STALE ``underlyingPrice`` with the live quote.

    Outside the regular session Schwab's chain payload pins ``underlyingPrice``
    to the previous close while ``/quotes`` reports the live print. Measured on
    2026-08-17 at 06:44 CT, the first Cboe extended-hours session: NVDA's chain
    said 225.16 (Friday's close, to the cent) against a live 226.58. Because GEX
    is computed as a function of spot, that ONE field freezes net_total, the flip
    and the walls for the entire session — the first 13 GTH snapshots of all 17
    ETH-eligible symbols were identical.

    The rest of the chain is genuinely fresh (post-expiry open interest, a moved
    flip), so this re-anchors the single stale field rather than distrusting the
    payload. Returns the number of chains corrected (for the caller's log line).

    Scoped to NON-regular hours deliberately: intraday the two agree, so
    overriding would perturb an established series to no benefit — and it also
    covers the 08:00-08:30 CT pre-open stretch, where the same freeze has been
    happening unnoticed since long before extended hours existed.

    ONE batched ``/quotes`` call per poll, not one per symbol: across the
    90-minute GTH window that is ~90 extra calls rather than ~1,500.

    ``spots_out`` — an optional dict. When the quote call was MADE (so only
    outside the regular session) its ``"spots"`` key is set to what came back,
    ``{}`` if the call failed. ``poll_once`` hands that to the carry-forward so
    a poll never asks for quotes twice. The return value is unchanged.
    """
    if _is_regular_hours(now):
        return 0
    try:
        resp = client.get_quotes(list(symbols), **_priority_kwargs(client))
        payload = resp.json() if getattr(resp, "status_code", 500) == 200 else None
        spots = live_spots(payload)
    except Exception as e:  # noqa: BLE001 — a stale spot beats a dead poll
        log.warning("Live-spot re-anchor unavailable (%s); "
                    "using the chain's own underlyingPrice", e)
        if spots_out is not None:
            spots_out["spots"] = {}
        return 0
    if spots_out is not None:
        spots_out["spots"] = spots
    corrected = 0
    for symbol, chain in fetched:
        if not chain or symbol not in spots:
            continue
        try:
            if chain.get("underlyingPrice") != spots[symbol]:
                corrected += 1
            chain["underlyingPrice"] = spots[symbol]
        except Exception:  # noqa: BLE001 — a non-mapping chain isn't ours to fix
            log.debug("Could not re-anchor %s", symbol, exc_info=True)
    return corrected


# Slack added to the tail interval when asking the proxy for a STORED chain, so
# a chain fetched a little late in its own minute is still inside the limit.
# The setting is config/marketdata.toml [collection] carry_slack_sec; this is
# its built-in value, used when the tiers carry no usable one (pinned to the
# shipped setting by shared/tests/test_marketdata_config.py).
CARRY_SLACK_SEC = 30
# The most symbols one poll refetches because the carry's gamma cap bound on
# them. Each is one more chain call inside the poll's minute, and after a
# market-wide jump the cap can bind on most of the tail at once. 0 = never
# refetch (write the capped chain). The setting is config/marketdata.toml
# [collection] cap_refetch_max; this is its built-in value.
CAP_REFETCH_MAX = 8

# A symbol whose chain came back with NOTHING LISTED inside the collection
# window is not asked again for this many minutes. A name with monthly options
# only has no expiration inside seven days for most of the month; Schwab answers
# 200 with both maps empty, nothing is written, and the proxy's store never
# keeps an empty answer - so a watchlist-only symbol that should cost one real
# fetch in three minutes cost one every minute (measured 2026-10-06: eight such
# symbols, about 8 wasted calls a minute). 0 = ask every minute, as before. The
# setting is config/marketdata.toml [collection] empty_retry_min; this is its
# built-in value, and the ceiling keeps a typo from parking a symbol for days.
EMPTY_RETRY_MIN = 60
EMPTY_RETRY_MAX_MIN = 720

# symbol -> the moment (epoch seconds) it may be asked again. Read and written
# on the polling thread only. Lost on a restart, which costs one fetch a symbol.
_NOTHING_LISTED: dict = {}


def reset_nothing_listed() -> None:
    """Forget every resting symbol (tests; a restart does the same)."""
    _NOTHING_LISTED.clear()


def resting_symbols() -> set:
    """The symbols currently remembered as listing nothing."""
    return set(_NOTHING_LISTED)


def _nothing_listed(chain) -> bool:
    """Schwab's own answer for a window holding no expiration: ``status:
    "SUCCESS"`` with both expiration maps empty (measured 2026-10-03 on SOFI and
    2026-10-06 on AON). Anything less certain - no answer, ``FAILED``, no status
    at all - is not it: resting a symbol that does list would blank its rows."""
    return (isinstance(chain, dict) and chain.get("status") == "SUCCESS"
            and not chain.get("callExpDateMap") and not chain.get("putExpDateMap"))


def _empty_retry_sec(tiers) -> float:
    """How long a symbol with nothing listed rests, in seconds, from the tiers'
    ``empty_retry_min``. Missing or unusable is the built-in hour; 0 is off."""
    raw = None
    try:
        raw = tiers.get("empty_retry_min") if tiers else None
    except Exception:  # noqa: BLE001 — a settings shape never stops a poll
        raw = None
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 0:
        raw = EMPTY_RETRY_MIN
    return float(min(raw, EMPTY_RETRY_MAX_MIN) * 60)


# What has already been said at WARNING this process, so a setting that is
# clamped every minute is reported once, not 440 times a day.
_WARNED: set = set()


def _priority_kwargs(client) -> dict:
    """``{"priority": True}`` for a client that can mark a request for the
    proxy's priority lane, else ``{}``.

    The one-minute poll shares the proxy's 5 calls a second with everything
    else. Measured over four sessions (2026-09-29..10-02), 20 of the 22 slots
    it lost were in the minute after a quarter-hour scan started: first come,
    first served, the poll ran past 60 seconds. Marked, its requests go ahead
    of the scan's (schwab-proxy/rate_gate.py).

    A literal ``True`` only: a client double with a fixed signature must be
    called exactly as before, and every attribute of a Mock is truthy."""
    return {"priority": True} if getattr(client, "supports_priority", None) is True else {}


def _warn_once(key, msg, *args) -> None:
    if key not in _WARNED:
        _WARNED.add(key)
        log.warning(msg, *args)


def _number(v) -> bool:
    """A real, finite number. Never a bool."""
    return (isinstance(v, (int, float)) and not isinstance(v, bool)
            and math.isfinite(v))


def fresh_age_ceiling(slack=CARRY_SLACK_SEC):
    """The most ``fresh_max_age_sec`` may be: one poll interval less the slack.

    The setting does two jobs. It is the line above which an answer counts as
    carried, AND it is the age limit sent for every one-minute symbol. Above
    this ceiling a one-minute symbol's request is regularly answered with the
    PREVIOUS minute's chain and treated as new: its rows repeat and the
    detectors see no new volume."""
    return max(0, POLL_INTERVAL_MIN * 60 - slack)


def tail_due(symbol, minute_index: int, interval: int) -> bool:
    """Whether a watchlist-only symbol gets a REAL fetch this minute.

    One minute in ``interval``, offset by a stable hash of the symbol so each
    minute fetches about ``1/interval`` of them. ``zlib.crc32`` rather than
    ``hash()``: the built-in is salted per process, which would move every
    symbol's minute on each restart."""
    if interval <= 1:
        return True
    return (minute_index + zlib.crc32(symbol.encode()) % interval) % interval == 0


def _usable_tiers(tiers):
    """``tiers`` checked once per poll, or None for "send no age limit at all".

    ``_chain_max_age`` runs inside each symbol's fetch guard, so a mapping it
    could not read would fail EVERY fetch and leave the poll with no chains. A
    bad mapping costs the saving, never the collection.

    An EMPTY tail, or an interval of 1, is a usable mapping and is kept: no
    symbol waits for its minute, and every request still carries the fresh-age
    limit, which is what stops the proxy answering with an older stored chain."""
    if not tiers:
        return None
    try:
        tail = frozenset(tiers["tail"])
        interval = max(1, int(tiers["interval_min"]))
        fresh = tiers["fresh_max_age_sec"]
        if (isinstance(fresh, bool) or not isinstance(fresh, (int, float))
                or not math.isfinite(fresh) or fresh < 0):
            raise ValueError(f"fresh_max_age_sec={fresh!r}")
    except Exception:  # noqa: BLE001 — never let a settings shape stop a poll
        log.warning("Unusable collection tiers %r; fetching every chain", tiers,
                    exc_info=True)
        return None
    # The carry's two limits ride in with the tiers (config/marketdata.toml
    # [collection]). Missing or unusable, each is its built-in value.
    slack = tiers.get("carry_slack_sec")
    if not _number(slack) or slack < 0:
        slack = CARRY_SLACK_SEC
    ratio = tiers.get("max_gamma_ratio")
    if not _number(ratio) or ratio < 1:
        ratio = chain_carry.MAX_GAMMA_RATIO
    refetch_max = tiers.get("cap_refetch_max")
    if (isinstance(refetch_max, bool) or not isinstance(refetch_max, int)
            or refetch_max < 0):
        refetch_max = CAP_REFETCH_MAX
    ceiling = fresh_age_ceiling(slack)
    if fresh > ceiling:
        _warn_once(("fresh_max_age_sec", fresh, ceiling),
                   "collection fresh_max_age_sec=%s is above %s (one poll "
                   "interval less the slack); using %s", fresh, ceiling, ceiling)
        fresh = ceiling
    # A refused tail symbol falls back to its stored chain unless the setting
    # is literally false; anything else is the built-in (on).
    refused_carry = tiers.get("refused_carry", True) is not False
    return {"tail": tail, "interval_min": interval, "fresh_max_age_sec": fresh,
            "max_gamma_ratio": ratio, "carry_slack_sec": slack,
            "cap_refetch_max": refetch_max, "refused_carry": refused_carry}


def _chain_max_age(symbol, minute_index, tiers):
    """The age limit to send for ``symbol``'s chain, or None to send none
    (``tiers`` off: exactly the request made before tiers existed)."""
    if not tiers:
        return None
    fresh = tiers["fresh_max_age_sec"]
    interval = int(tiers["interval_min"])
    if symbol in tiers["tail"] and not tail_due(symbol, minute_index, interval):
        return interval * 60 + tiers.get("carry_slack_sec", CARRY_SLACK_SEC)
    return fresh


def _refused_carry_limit(symbol, tiers):
    """The age limit to ask the proxy's store with when Schwab refused
    ``symbol``'s chain (429), or None to leave the refusal as it is.

    Only a TAIL symbol, one collected because it is on the watchlist, falls
    back: its rows are already carried between real fetches, and nothing that
    must read a fresh chain (the gamma-flip alert, the hedging-flow rows, the
    open Dealer Positioning symbol) watches it. The limit is the carry's own,
    the tail interval plus the slack. ``[collection] refused_carry`` turns it
    off; tiers come only while the store is on, and the tail is empty without
    it."""
    if not tiers or symbol not in tiers.get("tail", ()):
        return None
    if tiers.get("refused_carry", True) is not True:
        return None
    interval = max(1, int(tiers["interval_min"]))
    slack = tiers.get("carry_slack_sec", CARRY_SLACK_SEC)
    return interval * 60 + slack


def _answer_age(resp):
    """Seconds since the chain left Schwab, or None when the proxy did not say.
    Strict on type: a test double's attribute, or anything that is not a real,
    finite number at or above zero, must read as "fresh", never as carried —
    or the detectors would be skipped for a chain that is new."""
    age = getattr(resp, "store_age", None)
    if isinstance(age, bool) or not isinstance(age, (int, float)):
        return None
    if not math.isfinite(age) or age < 0:
        return None
    return float(age)


def _carry_forward(client, fetched, ages, tiers, now, spots=None, refetch=None,
                   report=None):
    """Re-price every carried chain at the live quote, in place in ``fetched``.
    Returns ``(carried symbols, how many were re-priced)``.

    ``refetch(symbol)`` — ``(chain or None, its age)`` from a REAL fetch, or
    None to never refetch. When the carry's gamma cap binds on a symbol the
    carried chain is biased against the move (growth is held, shrinkage is
    not): near the close on a symbol's expiration day, or after a jump, its net
    exposure can change sign. That symbol is refetched in this poll, up to
    ``cap_refetch_max`` symbols, and is then a fetched chain: no longer in the
    carried set, and handed to the detectors like any other. A refetch that
    fails, or one past the limit, writes the carried chain as before.
    ``report``, when given, receives ``refetched`` and ``left_capped``.

    ``spots`` — live prices this poll ALREADY fetched (the re-anchor's, outside
    the regular session), or None to fetch them here. Given, no quote call is
    made, even when it is empty: one quote call a poll in every session state.

    Carried is decided by the ANSWER: a chain older than the fresh limit, for
    whatever reason the proxy handed it back. A symbol that was not due but got
    a real fetch (the store was empty) is fresh; so is a due one answered from
    a five-second-old chain.

    ONE batched ``/quotes`` call for all of them. Any failure leaves the chains
    as stored: a price up to a few minutes old beats a dead poll, and a chain is
    never priced at a quote that is not a real, positive number."""
    limit = tiers["fresh_max_age_sec"]
    carried = {s for s, chain in fetched
               if chain and ages.get(s) is not None and ages[s] > limit}
    if not carried:
        return carried, 0
    # Outside the regular session a chain's own price is the previous close and
    # the poll has already re-anchored the others on these quotes.
    reanchored = spots is not None
    budget = tiers.get("cap_refetch_max", CAP_REFETCH_MAX) if refetch else 0
    refetched = left_capped = 0
    if spots is None:
        try:
            resp = client.get_quotes(sorted(carried), **_priority_kwargs(client))
            payload = (resp.json()
                       if getattr(resp, "status_code", 500) == 200 else None)
            spots = live_spots(payload)
        except Exception as e:  # noqa: BLE001 — a stored price beats a dead poll
            log.warning("Carry-forward quotes unavailable (%s); "
                        "using stored prices", e)
            return carried, 0
    repriced = 0
    for i, (symbol, chain) in enumerate(fetched):
        if symbol not in carried or symbol not in spots:
            continue
        try:
            moved, capped = chain_carry.carry_counted(
                chain, spots[symbol], age_sec=ages[symbol], now=now,
                max_ratio=tiers.get("max_gamma_ratio", chain_carry.MAX_GAMMA_RATIO))
        except Exception:  # noqa: BLE001 — one symbol never breaks the poll
            # Its stored chain is written as it is. Said at WARNING the first
            # time a symbol fails in this process, at DEBUG every minute after.
            if ("carry_failed", symbol) in _WARNED:
                log.debug("Carry-forward failed for %s; writing its stored chain",
                          symbol, exc_info=True)
            else:
                _WARNED.add(("carry_failed", symbol))
                log.warning("Carry-forward failed for %s; writing its stored chain",
                            symbol, exc_info=True)
            continue
        if capped and budget > 0:
            budget -= 1
            fresh, age = refetch(symbol)
            if fresh and (age is None or age <= limit):
                if reanchored and isinstance(fresh, dict):
                    fresh["underlyingPrice"] = spots[symbol]
                fetched[i] = (symbol, fresh)
                ages[symbol] = age
                carried.discard(symbol)
                refetched += 1
                continue
            left_capped += 1
        elif capped:
            left_capped += 1
        if moved is not chain:
            fetched[i] = (symbol, moved)
            repriced += 1
    if report is not None:
        report["refetched"], report["left_capped"] = refetched, left_capped
    return carried, repriced


def poll_once(client, engine, conn, lock=None, symbols=None, on_chain=None,
              poll_term=None, now=None, tiers=None, on_minute=None) -> None:
    """Fetch + store one snapshot per symbol. Per-symbol exceptions are logged,
    not propagated, so one bad symbol doesn't kill the whole poll.

    ``symbols`` defaults to ``collection_symbols()`` (the index base unioned
    with the scan watchlist).

    ``on_chain(symbol, chain)`` — optional callback invoked with each
    successfully-fetched chain (never for failed/empty fetches), so the caller
    can reuse a chain this tick already paid for (e.g. the options service hands
    the currently-viewed symbol's chain to ``gamma_snapshot`` instead of
    refetching it seconds later). Best-effort: a raising callback is logged and
    the poll continues.

    ``now`` — the CT wall clock, injectable for tests. Outside the regular
    session each fetched chain's stale ``underlyingPrice`` is re-anchored on the
    live quote before anything downstream sees it; see ``_reanchor_spots``.

    ``tiers`` — ``{"tail": frozenset, "interval_min": int, "fresh_max_age_sec":
    int}`` or None, optionally with ``max_gamma_ratio`` and ``carry_slack_sec``
    (each its built-in value when missing or unusable). With tiers, a watchlist-only symbol gets a real fetch one
    minute in ``interval_min`` and the proxy's stored chain otherwise; a stored
    chain is carried forward to the live quote, is NOT passed to ``on_chain``
    (it has no new volume for the detectors), and IS written like any other:
    the four Greek views from the carried chain, the skew readings (``rr_25d``,
    ``atm_iv``), the volume and premium totals and the per-strike premium grid
    from the chain as stored, so they repeat the last fetched values exactly.
    With an EMPTY tail no symbol waits, and every request still carries the
    fresh-age limit: that is what the options service hands in whenever the
    proxy's chain store is on. None keeps every request exactly as it was
    before tiers existed (no age limit sent).

    A symbol whose last answer listed NOTHING inside the window is left out of
    the poll until its wait is over (``empty_retry_min`` in the tiers, else the
    built-in hour; see ``EMPTY_RETRY_MIN``). It is not fetched, quoted, computed
    or handed to ``on_chain``; nothing was being written for it anyway.

    Since 2026-10-14 it is two halves, so a fetched minute can be stored and
    derived later (docs/plans/2026-10-14-raw-feed-and-catch-up-design.md):
    ``fetch_minute`` returns a ``RawMinute`` and ``derive_minute`` writes its
    rows. This function is exactly the two, then one commit.

    ``on_minute(minute)`` -- optional, called with the fetched ``RawMinute``
    before anything is derived from it (the raw feed's ``tee`` keeps it). A
    raising callback is logged and the poll continues."""
    minute = fetch_minute(client, symbols=symbols, now=now, tiers=tiers,
                          lock=lock, poll_term=poll_term)
    if on_minute is not None:
        try:
            on_minute(minute)
        except Exception:
            log.warning("on_minute callback failed", exc_info=True)
    derive_minute(engine, conn, minute, on_chain=on_chain)
    conn.commit()


# symbol -> feed of its latest fetched chain. LIVE ONLY, for the alert record
# (``last_feed``): derive_minute never reads it, so a replayed minute cannot
# pick up another minute's feed. Written from the poll thread, one key per
# symbol, read from another: a plain dict assignment/get is atomic in CPython.
_LAST_FEED: dict = {}


def last_feed(symbol) -> str:
    """The feed of ``symbol``'s latest live chain; ``"schwab"`` when unknown."""
    return _LAST_FEED.get(symbol, "schwab")


def _chain_feed(chain) -> str:
    feed = chain.get("feed") if isinstance(chain, dict) else None
    return feed if feed in ("schwab", "tastytrade") else "schwab"


def fetch_minute(client, symbols=None, now=None, tiers=None, lock=None,
                 poll_term=None) -> RawMinute:
    """The FETCH half of ``poll_once``: every chain of this minute, re-anchored
    on the live quote off-hours and carried where the tiers say so, plus the
    ``$SPX`` term chain on its cadence. Computes nothing and writes nothing.

    The arguments mean what they mean on ``poll_once``. Per-symbol failures are
    logged and leave that symbol out of ``chains``; it stays in ``symbols``."""
    if symbols is None:
        symbols = collection_symbols()
    retry_sec = _empty_retry_sec(tiers)
    tiers = _usable_tiers(tiers)
    now = now if now is not None else datetime.now(TZ)
    now_ts = now.timestamp()
    if not retry_sec:
        _NOTHING_LISTED.clear()
    polled = set(symbols)
    for symbol in [s for s, at in _NOTHING_LISTED.items()
                   if s not in polled and now_ts >= at]:
        del _NOTHING_LISTED[symbol]            # no longer polled, wait over
    symbols = [s for s in symbols if now_ts >= _NOTHING_LISTED.get(s, 0.0)]
    # snap down to nearest POLL_INTERVAL_MIN boundary so all rows in one poll
    # cycle share the same ts (idempotent re-runs replace, don't duplicate).
    snapped_min = (now.minute // POLL_INTERVAL_MIN) * POLL_INTERVAL_MIN
    ts_boundary = int(now.replace(minute=snapped_min, second=0, microsecond=0).timestamp())
    today = now.date()
    minute_index = ts_boundary // 60
    # Seconds since each answer left Schwab. Written from the pool threads, one
    # key per symbol; a plain dict is safe for that.
    ages: dict = {}

    def _fetch(symbol, fresh=False):
        """(symbol, chain|None); fetch failures are logged here, never raised.
        ``fresh``: ask with the fresh-age limit whatever the symbol's tier."""
        try:
            kwargs = _priority_kwargs(client)
            limit = (tiers["fresh_max_age_sec"] if fresh
                     else _chain_max_age(symbol, minute_index, tiers))
            if limit is not None:
                kwargs["max_age"] = limit
            with _maybe_lock(lock):
                r = client.get_option_chain(
                    symbol,
                    contract_type=client.Options.ContractType.ALL,
                    from_date=today,
                    to_date=today + timedelta(days=7),
                    **kwargs,
                )
            if (not fresh and getattr(r, "status_code", None) == 429
                    and _refused_carry_limit(symbol, tiers) is not None):
                # Schwab refused a watchlist-only symbol (the proxy has already
                # tried once more). Ask for the copy the proxy holds instead: it
                # comes back older than the fresh limit, so it is carried like
                # any between-fetch minute - re-priced at the live quote and
                # kept from the volume detectors - rather than lost.
                kwargs["max_age"] = _refused_carry_limit(symbol, tiers)
                with _maybe_lock(lock):
                    r = client.get_option_chain(
                        symbol,
                        contract_type=client.Options.ContractType.ALL,
                        from_date=today,
                        to_date=today + timedelta(days=7),
                        **kwargs,
                    )
                if getattr(r, "status_code", 500) == 200:
                    log.info("%s refused by Schwab; using the proxy's stored chain",
                             symbol)
            chain = r.json() if getattr(r, "status_code", 500) == 200 else None
            ages[symbol] = _answer_age(r)
            if not chain:
                log.warning("No chain for %s", symbol)
            return symbol, chain
        except Exception as e:  # noqa: BLE001 — one bad symbol can't kill the poll
            log.error("Poll failed for %s: %s", symbol, e)
            return symbol, None

    # The per-symbol chain fetches are independent, I/O-bound round-trips —
    # OVERLAP them in a small pool. Serially they consumed 15-35s of the 60s
    # collection slot and (measured 2026-07-17) ~37% of 1-min slots were dropped.
    # The proxy's rate limiter only SPACES upstream calls ~0.2s (no lock held
    # across the Schwab round-trip), so concurrency genuinely overlaps latency.
    # Engine compute + SQLite inserts stay on THIS thread below: the connection
    # has thread affinity and the engine mutates _last_dte per calc.
    if len(symbols) > 1:
        with ThreadPoolExecutor(
                max_workers=min(POLL_FETCH_WORKERS, len(symbols))) as ex:
            fetched = list(ex.map(_fetch, symbols))
    else:
        fetched = [_fetch(s) for s in symbols]

    # Remember the symbols with nothing listed; forget the ones that list again.
    # A fetch that failed is neither: it is asked again next minute.
    for symbol, chain in fetched:
        if retry_sec and _nothing_listed(chain):
            if symbol not in _NOTHING_LISTED:
                log.info("%s lists no expiration in the next 7 days; not asked "
                         "again for %d minutes", symbol, int(retry_sec // 60))
            _NOTHING_LISTED[symbol] = now_ts + retry_sec
        elif chain:
            _NOTHING_LISTED.pop(symbol, None)

    # Outside RTH the chain's underlyingPrice is the PREVIOUS CLOSE. Fix it here,
    # before on_chain / the engine / the term poll — every one of them prices off
    # spot, so a single correction upstream serves them all.
    reanchor: dict = {}
    corrected = _reanchor_spots(client, symbols, fetched, now, spots_out=reanchor)
    if corrected:
        log.info("Re-anchored %d chain(s) on live quotes (extended hours)",
                 corrected)

    # Watchlist-only symbols between real fetches: the proxy handed back its
    # stored chain. Move it to the live price before anything prices off it.
    carried: set = set()
    # Each chain as the proxy handed it back, before any carry. Empty without
    # tiers, where the fetched chain is the only chain there is.
    as_stored: dict = {}
    if tiers:
        as_stored = {s: ch for s, ch in fetched if ch}

        def _refetch(symbol):
            _symbol, chain = _fetch(symbol, fresh=True)
            return chain, ages.get(symbol)

        cap: dict = {}
        carried, repriced = _carry_forward(client, fetched, ages, tiers, now,
                                           spots=reanchor.get("spots"),
                                           refetch=_refetch, report=cap)
        # A refetched symbol's stored chain IS its new one.
        for symbol, chain in fetched:
            if chain and symbol not in carried:
                as_stored[symbol] = chain
        # One line a poll, zeros included: a run of zeros is how the operator
        # sees that the proxy's store is not answering.
        log.info("Carried %d of %d chain(s) forward (%d on a live quote)",
                 len(carried), sum(1 for _s, ch in fetched if ch), repriced)
        if cap.get("refetched") or cap.get("left_capped"):
            log.info("Refetched %d chain(s) whose carried gamma hit the cap "
                     "(%d left capped)", cap.get("refetched", 0),
                     cap.get("left_capped", 0))

    # Term-structure chain for SPXW, every TERM cadence rather than every 1-min
    # slot (the widest SPX fetch in the system; Schwab has 502'd on it).
    # ``poll_term=None`` derives the gate from the snapped minute; an explicit
    # bool forces it (tests / manual runs).
    do_term = (snapped_min % TERM_POLL_INTERVAL_MIN == 0) if poll_term is None else poll_term
    term = None
    if do_term:
        term = fetch_term_chain(
            client, datetime.now(TZ).date(), lock=lock,
            ts_iso=datetime.fromtimestamp(ts_boundary, TZ).isoformat())

    feeds = {s: _chain_feed(c) for s, c in fetched if c}
    _LAST_FEED.update(feeds)
    return RawMinute(
        ts=ts_boundary,
        feeds=feeds,
        chains=[(s, c) for s, c in fetched if c],
        carried=set(carried),
        carried_age={s: ages.get(s) for s in carried},
        # Before the carry, a carried symbol's chain as the proxy held it. A
        # symbol that was not carried reads its own chain, so it is not kept.
        stored={s: as_stored[s] for s in carried if s in as_stored},
        term=term,
        symbols=list(symbols),
    )


def derive_minute(engine, conn, minute: RawMinute, on_chain=None,
                  premium: bool = True) -> None:
    """The DERIVE half of ``poll_once``: the five views per symbol and the term
    rows for one fetched minute, written on ``conn``. Does NOT commit: the
    caller commits, so a minute's rows can share a transaction with whatever
    the caller writes beside them.

    ``on_chain`` as on ``poll_once``: called for every chain that is not
    carried, before its rows are written; a raising callback is logged.

    ``premium=False`` writes no ``prem`` view and leaves the rows' premium
    totals (``call_prem`` / ``put_prem``) empty: both are priced at 100 a
    contract, which a futures option is not (the futures gamma collection,
    ``services/options_svc/futures_collect.py``). The default is unchanged."""
    ts_boundary = minute.ts
    minute_dt = datetime.fromtimestamp(ts_boundary, TZ)
    carried = minute.carried
    for symbol, chain in minute.chains:
        if not chain:
            continue
        try:
            # A carried chain has no new volume: the detectors behind on_chain
            # would read last fetch's trades as this minute's.
            if on_chain is not None and symbol not in carried:
                try:
                    on_chain(symbol, chain)
                except Exception:
                    log.debug("on_chain callback failed for %s", symbol,
                              exc_info=True)
            # Options-flow skew computed ONCE per symbol from the already-fetched
            # chain (NO extra get_option_chain call) and merged into EACH view's
            # summary so any view row persists the scalars. Fully defensive: a
            # skew-compute failure must never break the poll — degrade to None.
            #
            # Read from the chain AS STORED, never from a carried one. rr_25d
            # picks a contract by delta and atm_iv a strike by price; on a carried
            # chain those are a live price and modelled deltas beside volatilities
            # from the fetch, so the two readings would hop between strikes on
            # carried minutes. A carried minute repeats the last fetched values
            # exactly; only the four Greek views below come from the carried chain.
            # For a chain that was not carried this is the same object.
            skew_chain = minute.stored.get(symbol, chain)
            try:
                rr = flow_skew.risk_reversal_25d(skew_chain)
                vol = flow_skew.index_call_put_volume(skew_chain)
                prem = flow_skew.index_call_put_premium(skew_chain)
                # ATM IV LEVEL (percent, e.g. 25.5) — the forward-only column that
                # feeds the IV-direction regime (collapsing vs spiking). Pure +
                # defensive: extract_atm_iv returns None on a thin/absent chain.
                skew_fields = {
                    "rr_25d": (rr or {}).get("rr"),
                    "call_vol": (vol or {}).get("call_vol"),
                    "put_vol": (vol or {}).get("put_vol"),
                    "call_prem": (prem or {}).get("call_prem"),
                    "put_prem": (prem or {}).get("put_prem"),
                    "atm_iv": iv_analysis.extract_atm_iv(skew_chain),
                }
            except Exception:
                log.debug("skew compute failed for %s", symbol, exc_info=True)
                skew_fields = {"rr_25d": None, "call_vol": None, "put_vol": None,
                               "call_prem": None, "put_prem": None, "atm_iv": None}
            if not premium:
                skew_fields["call_prem"] = skew_fields["put_prem"] = None
            # Every view of a carried minute says so, with the age of the chain
            # it came from: its Greeks are modelled and its volume and premium
            # repeat the last fetch. None for a chain fetched this minute.
            skew_fields["carried_age_sec"] = (minute.carried_age.get(symbol)
                                              if symbol in carried else None)
            # The feed travels with the minute (never module state), so a
            # replay writes what the live derive wrote. A minute read back from
            # the raw store has no ``feeds``; its chain still carries the key.
            feed = minute.feeds.get(symbol) or _chain_feed(chain)
            skew_fields["feed"] = None if feed == "schwab" else feed
            # Single pass yields GEX, Charm, DEX, Vanna — all persisted below.
            # Priced AT the minute, not at the wall clock: a minute derived later
            # (the raw feed) must price exactly as it did live.
            gex, charm, dex, vanna = engine.calc_all_from_chain(
                chain, use_volume=False, now=minute_dt)
            dte = engine._last_dte
            if gex:
                gex_summary = GammaEngine.snapshot_summary(gex)
                gex_summary["ts"] = ts_boundary
                gex_summary.update(skew_fields)
                db.insert_snapshot(
                    conn, symbol, "gex",
                    gex_summary, gex["gex"], dte,
                )
            if charm:
                charm_summary = GammaEngine.snapshot_summary(charm)
                charm_summary["ts"] = ts_boundary
                charm_summary.update(skew_fields)
                db.insert_snapshot(
                    conn, symbol, "charm",
                    charm_summary, charm["gex"], dte,
                )
            if dex:
                dex_summary = GammaEngine.snapshot_summary(dex, view="dex")
                dex_summary["ts"] = ts_boundary
                dex_summary.update(skew_fields)
                db.insert_snapshot(
                    conn, symbol, "dex",
                    dex_summary, dex["gex"], dte,
                )
            if vanna:
                vanna_summary = GammaEngine.snapshot_summary(vanna)
                vanna_summary["ts"] = ts_boundary
                vanna_summary.update(skew_fields)
                db.insert_snapshot(
                    conn, symbol, "vanna",
                    vanna_summary, vanna["gex"], dte,
                )
            # Per-strike traded PREMIUM, stored as a FIFTH view string ("prem")
            # rather than a new table: ``snapshots.view`` is free-form and a
            # premium cell is {call, put, net} floats — exactly the shape the
            # columnar float32 packer accepts. So this reuses insert_snapshot,
            # _encode_grid and load_date_with_grid with no schema change at all.
            # It feeds the Premium Divergence panel's strike ladder, which needs
            # premium BY STRIKE at each timestamp (index_call_put_premium above
            # collapses the same chain to two scalars).
            #
            # Its own try/except, and additive by construction: the ladder is one
            # section of one view, while the four Greek rows above back the
            # heatmap the whole page is built around. A premium failure costs the
            # ladder, never them. An empty/None grid writes NO row, so the panel
            # can tell "not collected yet" from "collected, nothing traded".
            try:
                # Volume times mark, neither of which a carry changes: the stored
                # chain, like the totals above. Its spot still comes from the
                # Greek pass, so the ladder sits at the price the heatmap uses.
                prem_grid = flow_skew.premium_by_strike(skew_chain) if premium else None
                if prem_grid:
                    db.insert_snapshot(
                        conn, symbol, "prem",
                        {"ts": ts_boundary,
                         # Spot comes from the Greek pass so the ladder is drawn
                         # against the SAME underlying the cursor reads; the
                         # premium sums carry no spot of their own.
                         "spot": (gex or {}).get("spot"),
                         "net_total": sum(c["net"] for c in prem_grid.values()),
                         **skew_fields},
                        prem_grid, dte,
                    )
            except Exception:
                log.debug("premium_by_strike failed for %s", symbol, exc_info=True)
        except Exception as e:
            log.error("Poll failed for %s: %s", symbol, e)
    # Term-structure snapshot for SPXW (additive; a failure is isolated).
    if minute.term is not None:
        derive_term(engine, conn, minute.term,
                    ts_iso=datetime.fromtimestamp(ts_boundary, TZ).isoformat())


# SPX weeklies (SPXW root) come back inside the regular $SPX chain — the
# chain endpoint returns all expirations for a given underlying, both
# monthly third-Friday and weekly. We filter to the next 5 client-side.
TERM_SYMBOL = "$SPX"
TERM_TOP_N = 5
# Term structure updates slowly (5-expiration display); poll it every 5 min, not
# every 1-min slot — saves ~4/5 of the heaviest chain fetch + term-table writes.
TERM_POLL_INTERVAL_MIN = 5
# Cap how far out we ask for. Schwab 502s with "protocol.http.TooBigBody"
# on wider SPX windows — 30 days returns too much data to serialize.
# SPX has Mon/Wed/Fri weekly expirations + Fri monthly, so a 10-day
# horizon comfortably yields 5+ expirations to pick the nearest from.
# Matches the proven envelope of the existing 0-DTE collector (7 days).
TERM_DTE_HORIZON_DAYS = 10


def poll_term_once(client, engine, conn, ts_iso: str = None, lock=None) -> None:
    """Fetch the SPX chain (which includes SPXW weeklies), compute the
    term grid, persist the nearest TERM_TOP_N expirations.

    On HTTP error or empty grid: log + return (does not raise).
    Per design: never let a term-collection failure break the main 0-DTE poll.

    ``fetch_term_chain`` then ``derive_term`` (2026-10-14, the raw feed).
    """
    if ts_iso is None:
        ts_iso = datetime.now(TZ).replace(second=0, microsecond=0).isoformat()
    chain = fetch_term_chain(client, datetime.now(TZ).date(), lock=lock, ts_iso=ts_iso)
    if chain:
        derive_term(engine, conn, chain, ts_iso)
        conn.commit()


def fetch_term_chain(client, today, lock=None, ts_iso=None):
    """The ``$SPX`` term chain (``today`` .. +``TERM_DTE_HORIZON_DAYS``), or None
    on an HTTP error, an empty answer or any exception (logged, never raised).
    ``ts_iso`` only names the minute in the log line."""
    try:
        with _maybe_lock(lock):
            r = client.get_option_chain(
                TERM_SYMBOL,
                contract_type=client.Options.ContractType.ALL,
                from_date=today,
                to_date=today + timedelta(days=TERM_DTE_HORIZON_DAYS),
                **_priority_kwargs(client),
            )
        status = getattr(r, "status_code", "?")
        chain = r.json() if status == 200 else None
        if not chain:
            log.warning(
                "No chain for %s at %s (status=%s)",
                TERM_SYMBOL, ts_iso, status,
            )
            return None
        return chain
    except Exception as e:
        log.error("Term poll failed for %s: %s", TERM_SYMBOL, e)
        return None


def derive_term(engine, conn, chain, ts_iso: str) -> None:
    """Compute the term grid from a fetched ``$SPX`` chain and write the nearest
    ``TERM_TOP_N`` expirations' rows on ``conn`` (no commit). Logs, never raises."""
    status = 200
    try:
        # Diagnostic: how many expirations did we get back?
        n_call_exps = len(chain.get("callExpDateMap", {}))
        n_put_exps = len(chain.get("putExpDateMap", {}))
        if n_call_exps == 0 and n_put_exps == 0:
            log.warning(
                "Chain returned for %s but expiration maps are empty "
                "(status=%s, top-level keys=%s)",
                TERM_SYMBOL, status, list(chain.keys())[:10],
            )
            return
        grid = engine.compute_term_grid(chain, top_n=TERM_TOP_N)
        if not grid["expirations"]:
            log.warning("Term grid empty for %s at %s", TERM_SYMBOL, ts_iso)
            return
        underlying = grid["underlying_price"]
        rows = []
        total_abs_net = 0.0
        for exp in grid["expirations"]:
            for K, cell in grid["cells"][exp].items():
                rows.append((
                    ts_iso, "SPX", exp, float(K),
                    cell["call_gex_usd"], cell["put_gex_usd"],
                    cell["net_gex_usd"], underlying,
                ))
                total_abs_net += abs(cell["net_gex_usd"])
        if rows:
            db.insert_term_snapshot_rows(conn, rows, commit=False)
        # Heuristic: if EVERY cell across 5 expirations is zero, Schwab is
        # almost certainly returning OI=0 (their feed wipes/withholds OI
        # outside trading hours). Loud warning so a blank heatmap doesn't
        # look like a code bug.
        if rows and total_abs_net == 0.0:
            log.warning(
                "Term snapshot persisted at %s but ALL cells are $0 "
                "across %d expirations -- Schwab open-interest fields "
                "are empty (typical for off-hours requests). Heatmap "
                "will show '%s' colors only. Retry during market hours.",
                ts_iso, len(grid["expirations"]), "midpoint",
            )
    except Exception as e:
        log.error("Term poll failed for %s: %s", TERM_SYMBOL, e)


def _publish_sentiment_bridge():
    """Best-effort: publish the sentiment bridge in a clean subprocess. Never raises."""
    try:
        import subprocess, sys, pathlib
        root = pathlib.Path(__file__).resolve().parents[1]
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
        from repo_paths import SENTIMENT
        script = SENTIMENT / "publish_bridge.py"
        result = subprocess.run([sys.executable, str(script)], timeout=150,
                                capture_output=True)
        if result.returncode == 0:
            log.info("sentiment bridge published")
        else:
            log.warning("sentiment publish exited %s: %s", result.returncode,
                        (result.stderr or b'')[-300:].decode('utf-8', 'replace'))
    except Exception:
        log.exception("sentiment bridge publish failed; continuing")


def _default_clock():
    return datetime.now(TZ)


def run_collector_loop(client, engine, conn, *, stop_event=None,
                       clock=_default_clock, sleeper=time.sleep,
                       poll=None, lock=None) -> None:
    """Collection loop. Polls on POLL_INTERVAL_MIN boundaries between
    START and STOP hours; exits past STOP. Stops promptly when stop_event
    is set. `lock` (a threading.Lock or None) is threaded into the default
    poll to serialize the shared client."""
    if poll is None:
        poll = lambda c, e, cn: poll_once(c, e, cn, lock=lock)

    def _interrupted(timeout):
        # True if we should stop; honors stop_event when present.
        if stop_event is not None:
            return stop_event.wait(timeout)
        sleeper(timeout)
        return False

    while True:
        if stop_event is not None and stop_event.is_set():
            break
        now = clock()
        if (now.hour, now.minute) >= (STOP_HOUR, STOP_MIN):
            log.info("Past stop time; exiting")
            break
        target = next_boundary(now)
        if _interrupted(max(0, (target - now).total_seconds())):
            break
        now = clock()
        if (now.hour, now.minute) < (START_HOUR, START_MIN):
            continue
        if (now.hour, now.minute) >= (STOP_HOUR, STOP_MIN):
            break
        log.info("Polling at %s", now.strftime("%H:%M:%S"))
        # A single poll failure (transient Schwab/network error, a SQLite
        # "database is locked" on commit, etc.) must NOT kill the loop —
        # otherwise the in-tool collector silently stops for the rest of the
        # session. Log it and continue to the next boundary; the next poll
        # recovers once the transient condition clears.
        try:
            poll(client, engine, conn)
        except Exception:
            log.exception(
                "Poll failed at %s; continuing to next boundary",
                now.strftime("%H:%M:%S"))
        try:
            _publish_sentiment_bridge()
        except Exception:
            log.exception("sentiment hook crashed; continuing")


def main(
    client=None,
    engine=None,
    clock=_default_clock,
    sleeper=time.sleep,
    poll=None,
) -> None:
    """Main collection loop. Exits cleanly past STOP_HOUR:STOP_MIN CT.

    Parameters are injectable for testing; defaults build real objects.
    """
    conn = db.connect()
    db.init_schema(conn)
    db.purge_old(conn)
    log.info("Collector started")
    try:
        run_collector_loop(client, engine, conn, clock=clock,
                           sleeper=sleeper, poll=poll)
    finally:
        conn.close()
        log.info("Collector exited cleanly")


DEFAULT_LOG_PATH = Path(__file__).parent / "logs" / "gex_collector.log"


def ensure_file_logging(log_path=DEFAULT_LOG_PATH):
    """Attach a durable FileHandler to the ``gex_collector`` logger (idempotent).

    Used by BOTH the standalone entry and the in-tool collector so a poll
    failure / crash traceback always lands in gex_collector.log. Previously the
    in-tool collector configured no file handler, so its failures were invisible
    (logged to the root logger / console only). Safe to call repeatedly — it
    adds at most one FileHandler for a given path.
    """
    log_path = Path(log_path)
    # FileHandler stores baseFilename as os.path.abspath(filename); match that
    # normalization so the idempotency check is reliable on Windows.
    target = os.path.abspath(str(log_path))
    for h in log.handlers:
        if isinstance(h, logging.FileHandler) and \
                getattr(h, "baseFilename", None) == target:
            return  # already attached
    log_path.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(str(log_path), encoding="utf-8")
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)


def _init_logging():
    ensure_file_logging()


def _build_live_deps():
    """Construct production client + engine. Kept separate so tests don't trip
    on Schwab auth when importing the module.

    This webgui repo has no ``dashboard.py`` (the old Tk UI was not copied), so
    the Schwab client is resolved through the schwab-proxy — the canonical
    client source for every app in this repo — rather than dashboard.init_client.
    """
    import pathlib
    import sys as _sys
    repo_root = pathlib.Path(__file__).resolve().parents[1]
    for _p in (str(repo_root), str(repo_root / "schwab-proxy")):
        if _p not in _sys.path:
            _sys.path.insert(0, _p)
    from proxy_client import SchwabPyProxyClient
    client = SchwabPyProxyClient()
    if client is None:
        raise RuntimeError("Schwab proxy client init failed - is the proxy on :8100 up?")
    engine = GammaEngine()
    return client, engine


def make_heartbeat_poll(lock_path, *, source, owner, client_lock=None):
    """Return a poll(client, engine, conn) that polls once then refreshes the
    lock heartbeat — shared by the standalone entry and the in-tool collector.

    ``client_lock`` (a threading.Lock or None) is threaded into ``poll_once`` to
    serialize the shared Schwab client across the refresh and collector threads.
    """
    def _poll(c, e, conn):
        poll_once(c, e, conn, lock=client_lock)
        touch_lock(lock_path, source=source, owner=owner, now=int(time.time()))
    return _poll


def _entrypoint(lock_path=LOCK_PATH, owner=None, source="standalone"):
    """Standalone run guarded by the collector lock. Defers (no-op) if an
    in-tool collector already owns a fresh lock."""
    if owner is None:
        owner = f"pid:{os.getpid()}"
    now = int(time.time())
    if not acquire_collector_lock(lock_path, source=source, owner=owner,
                                  now=now):
        log.info("Another collector owns %s; standalone deferring.", lock_path)
        return
    # Heartbeat each poll by composing poll_once + touch_lock.
    _poll = make_heartbeat_poll(lock_path, source=source, owner=owner)
    try:
        client, engine = _build_live_deps()
        main(client=client, engine=engine, poll=_poll)
    finally:
        release_lock(lock_path, owner=owner)


if __name__ == "__main__":
    _init_logging()
    try:
        _entrypoint()
    except Exception:
        log.exception("Fatal error in collector")
        sys.exit(1)
