"""Trade service command handlers (Tier-2 to Tier-3 write path).

``cmd:trade`` carries three commands since the Trade Analyzer and its swing
model were removed on 2026-12-28: ``deepdive`` and ``deepdive_query`` (the
Symbol page's two report buttons) and ``dividends_refresh`` (the scheduler's
daily dividend pull, on demand). Anything else is a no-op, so an old
``analyze`` or ``rank_board`` left in the stream is ignored.

Kept synchronous: the scaffold's consumer loop handles sync handlers.
"""
import datetime as _dt
import logging

from services.trade_svc import compute

log = logging.getLogger(__name__)

# EquityDeepDive on-demand views: loose {html|markdown, symbol, ts} dicts the
# webgui serves raw (the report) or in a copyable page (the query).
CACHE_DEEPDIVE = "cache:trade:deepdive"
CACHE_DEEPDIVE_QUERY = "cache:trade:deepdive_query"


def deepdive(bus, args) -> None:
    """Run the EquityDeepDive quant report for the symbol; cache the HTML + publish."""
    res = compute.run_deep_dive((args or {}).get("symbol", ""))
    bus.cache_set(CACHE_DEEPDIVE, res)


def deepdive_query(bus, args) -> None:
    """Build the chat-prompt query for the symbol; cache the markdown + publish."""
    res = compute.build_deep_dive_query((args or {}).get("symbol", ""))
    bus.cache_set(CACHE_DEEPDIVE_QUERY, res)


# A ``dividends_refresh`` older than this is a REPLAY, not a request: acted on
# only while someone could still be waiting for it (options_svc's
# ``STALE_OPEN_MAX_AGE_SEC`` budget, the same missing-ts back-compat rule).
DIVIDENDS_REFRESH_MAX_AGE_SEC = 180


def _command_age_seconds(command):
    """Seconds since ``command.ts`` (ISO-8601 UTC), or None when absent or
    unparseable - the caller then treats it as fresh (a legacy command)."""
    ts = getattr(command, "ts", None)
    if not ts:
        return None
    try:
        when = _dt.datetime.fromisoformat(ts)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=_dt.timezone.utc)
    return (_dt.datetime.now(_dt.timezone.utc) - when).total_seconds()


def dividends_refresh(bus, args=None) -> None:
    """Run the watchlist dividend pull NOW (the scheduler's job, on demand).

    ``force=True`` bypasses ``refresh``'s once-a-day guard (an operator asking
    now means now, e.g. after editing the ticker list), and the scheduler's
    trading-day / ``refresh_at`` gate is not applied. ``[calendar.dividends]
    enabled`` is still honoured. Writes the store only; news_svc reads it on
    its calendar cycle.

    ⚠ Because it is forced it is NOT idempotent - each run is ~80 proxy calls -
    so :func:`handle_command` drops a replay by AGE
    (``DIVIDENDS_REFRESH_MAX_AGE_SEC``) before this runs: a fresh consumer
    group re-delivers the stream from id 0."""
    from services.trade_svc import dividends, scheduler
    if not scheduler.dividends_config().get("enabled"):
        log.info("dividends_refresh ignored: [calendar.dividends] enabled = false")
        return
    dividends.refresh(force=True)


def handle_command(bus, command) -> None:
    """Dispatch a ``cmd:trade`` command: ``deepdive`` / ``deepdive_query`` (args
    ``symbol``) cache the report / the chat-prompt query; ``dividends_refresh``
    runs today's dividend pull (store write only); anything else is a no-op."""
    if command.type == "deepdive":
        deepdive(bus, command.args)
    elif command.type == "deepdive_query":
        deepdive_query(bus, command.args)
    elif command.type == "dividends_refresh":
        age = _command_age_seconds(command)
        if age is not None and age > DIVIDENDS_REFRESH_MAX_AGE_SEC:
            log.warning("dividends_refresh dropped: enqueued %.0f s ago (a replay)", age)
            return
        dividends_refresh(bus, command.args)
