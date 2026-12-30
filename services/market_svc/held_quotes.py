"""The held symbols' quotes, for the Symbol Snapshot's tiles and boards.

The Macro Board's poll already asks Schwab for one batch of quotes every three
seconds in the session (fifteen outside it). The symbols the options service
holds join that one request, so a board's price moves on the Macro Board's
cadence at the cost of no extra request. ``compute.collect`` calls ``symbols``
before the fetch and ``publish`` after it.

A symbol Schwab did not answer, or whose price is not a usable number, is left
out of the view: absent, never zero. The view carries no timestamp, so an
unchanged tape bumps no version.

Outside the regular session a stock's quote also says how far its last trade
is from the regular close (Schwab's ``postMarketPercentChange``, which it
fills before the open as well as after the close). That rides the view as
``ext``, named by WHEN the last trade printed: before a session's open is
pre-market, after its close is post-market. An index or a future carries no
such figure, and a stock that has not traded since the close carries none.

⚠ In those hours Schwab's quote falls back to the regular close for some
seconds and returns (measured 2026-12-30: TSLA 387, 384.24 with a change of 0,
387.05, each with a fresh trade time). ``fell_back`` names it, and ``publish``
keeps the symbol's last extended price through one.

Design: docs/plans/2026-12-27-symbol-snapshot-design.md
"""
from datetime import datetime

from services.market_svc import classify
from shared import market_calendar as mc
from shared import symbol_snapshot_config as cfg
from shared.numeric import finite

CACHE = "cache:market:held_quotes"
MATRIX_KEY = "cache:options:matrix"


# The last answer and what it was read at. The poll asks every few seconds and
# the matrix is hundreds of KB, so the payload is parsed once per VERSION; a
# poll in between costs one small counter read.
_memo = {}


def symbols(bus) -> list:
    """The held symbols: the options matrix's rows less ``[scope] exclude``."""
    exclude = tuple(cfg.config()["scope"]["exclude"])
    key = (bus, bus.cache_version(MATRIX_KEY), exclude)
    if _memo.get("key") != key or key[1] is None:
        env = bus.cache_get(MATRIX_KEY)
        _memo.update(key=key, held=cfg.held_from_matrix(
            env.payload if env is not None else None, list(exclude)))
    return list(_memo["held"])


def _session(trade_ms):
    """``"pre"`` / ``"post"`` for a last trade outside the regular session,
    ``None`` for one inside it. A day with no session of its own (a weekend's
    overnight trading) leads to the next open, so it is pre-market."""
    at = datetime.fromtimestamp(trade_ms / 1000, tz=mc.CT)
    day = at.date()
    if not mc.is_trading_day(day) or at < mc.regular_open_on(day):
        return "pre"
    return "post" if at > mc.session_close_on(day) else None


def extended(raw):
    """``{"session", "pct"}`` when the quote's last trade is outside the
    regular session and has moved off the close, else ``None`` (pure)."""
    q = raw.get("quote", raw) if isinstance(raw, dict) else {}
    pct, move = finite(q.get("postMarketPercentChange")), finite(q.get("postMarketChange"))
    traded = finite(q.get("tradeTime"))
    if pct is None or not move or traded is None:
        return None
    session = _session(traded)
    return {"session": session, "pct": pct} if session else None


def fell_back(raw) -> bool:
    """True when a quote says its price IS the regular close, no change: a
    fall-back or a trade at exactly the close, which cannot be told apart
    (pure). It means nothing inside the regular session."""
    q = raw.get("quote", raw) if isinstance(raw, dict) else {}
    last = finite(q.get("lastPrice"))
    return (last is not None and last == finite(q.get("closePrice"))
            and finite(q.get("postMarketChange")) == 0)


# symbol -> (the stretch it was read in, its last extended reading).
_extended = {}


def _keep_extended(quotes, raw, now) -> None:
    """Put each fallen-back symbol's last extended reading back, when it is
    from this same stretch of the day (changes ``quotes``)."""
    stretch = (now.date(), mc.day_phase(now))
    for symbol, quote in quotes.items():
        if "ext" in quote:
            _extended[symbol] = (stretch, quote)
        elif fell_back(raw.get(symbol)):
            kept = _extended.get(symbol)
            if kept and kept[0] == stretch:
                quotes[symbol] = kept[1]


def _now():
    return datetime.now(mc.CT)


def build(raw, held, now=None) -> dict:
    """``{"quotes": {symbol: {"last", "change", "change_pct"[, "ext"]}}}``
    (pure). In the regular session (``now`` inside it) no ``ext`` is carried,
    whatever a quote's last trade says: a stock that has not traded since the
    open would otherwise show its pre-market move all morning."""
    in_session = now is not None and mc.is_session_open(now)
    quotes = {}
    for symbol in held:
        got = classify.normalize_quote(raw.get(symbol) or {})
        if got is not None:
            last, change, pct = got
            quotes[symbol] = {"last": last, "change": change, "change_pct": pct}
            ext = None if in_session else extended(raw.get(symbol))
            if ext is not None:
                quotes[symbol]["ext"] = ext
    return {"quotes": quotes}


def publish(bus, raw, held) -> None:
    now = _now()
    view = build(raw, held, now=now)
    if not mc.is_session_open(now):
        _keep_extended(view["quotes"], raw, now)
    bus.cache_set(CACHE, view, skip_unchanged=True)
