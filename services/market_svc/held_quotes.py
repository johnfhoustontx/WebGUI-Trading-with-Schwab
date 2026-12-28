"""The held symbols' quotes, for the Symbol Snapshot's tiles and boards.

The Macro Board's poll already asks Schwab for one batch of quotes every three
seconds in the session (fifteen outside it). The symbols the options service
holds join that one request, so a board's price moves on the Macro Board's
cadence at the cost of no extra request. ``compute.collect`` calls ``symbols``
before the fetch and ``publish`` after it.

A symbol Schwab did not answer, or whose price is not a usable number, is left
out of the view: absent, never zero. The view carries no timestamp, so an
unchanged tape bumps no version.

Design: docs/plans/2026-12-27-symbol-snapshot-design.md
"""
from services.market_svc import classify
from shared import symbol_snapshot_config as cfg

CACHE = "cache:market:held_quotes"
MATRIX_KEY = "cache:options:matrix"


def symbols(bus) -> list:
    """The held symbols: the options matrix's rows less ``[scope] exclude``."""
    env = bus.cache_get(MATRIX_KEY)
    return cfg.held_from_matrix(env.payload if env is not None else None,
                                cfg.config()["scope"]["exclude"])


def build(raw, held) -> dict:
    """``{"quotes": {symbol: {"last", "change", "change_pct"}}}`` (pure)."""
    quotes = {}
    for symbol in held:
        got = classify.normalize_quote(raw.get(symbol) or {})
        if got is not None:
            last, change, pct = got
            quotes[symbol] = {"last": last, "change": change, "change_pct": pct}
    return {"quotes": quotes}


def publish(bus, raw, held) -> None:
    bus.cache_set(CACHE, build(raw, held), skip_unchanged=True)
