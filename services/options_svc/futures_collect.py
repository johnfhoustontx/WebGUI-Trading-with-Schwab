"""Collecting /ES and /NQ gamma on the Globex cadence (the futures gamma build).

``scheduler.futures_gex_due`` decides when; ``handlers.collect_futures_gex``
calls ``collect`` and then publishes. The futures poll is a separate thing from
the equity collection (``compute.collect_gex_snapshots``) and shares nothing
with it but the store and ``gex_collector.derive_minute``:

* It asks the proxy for each futures symbol's chain (``/chains?symbol=/ES``,
  served by tastytrade only, never Schwab), OFF the one-minute poll's priority
  lane, with no stored-answer age, under its own caller name. It asks for no
  quote: the tastytrade chain's underlying price is the future's own live
  trade, so there is no off-hours re-anchor to do.
* It writes only the four dealer views (``gex``, ``charm``, ``dex``,
  ``vanna``) per symbol, with ``feed = 'tastytrade'`` taken off the chain.
  No ``prem`` view, no premium totals (both are priced at 100 a contract), no
  ``tprem``, no term rows (the term grid is ``$SPX``'s alone).
* It passes no ``on_chain`` hook: no flow alert, bought/sold tally, traded
  premium or HIRO detector ever sees a futures chain, and nothing is written
  to ``hiro_minutes`` or ``flow_contract_days``.
* Its minutes never enter the raw feed's store, so the raw feed's re-derivation
  never touches them (``raw_shadow`` leaves futures rows out of its compare).
* It never runs ``gex_collector``'s legacy ``main`` / ``purge_old`` (which cut
  at local midnight, in the middle of a futures session) and takes neither the
  collector lock nor the equity poll's carry, tiers or nothing-listed state.

A refused chain (the proxy's 503: the feed is not running, or no band is held)
writes no row and is logged once when a symbol's state changes, not once a
minute. Imports nothing from ``compute``.
"""
from __future__ import annotations

import logging
import sys
import threading
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from shared import feeds_config
from shared import market_calendar as mc
from shared import symbols as _symbols
from shared.raw_minute import RawMinute

log = logging.getLogger(__name__)

CT = ZoneInfo("America/Chicago")
#: The proxy counts this poll's requests under this name.
CALLER = "futures_gamma"
#: How long a write waits for the equity collection's transaction (seconds).
BUSY_TIMEOUT_MS = 30_000

_STATE_LOCK = threading.Lock()
_STATE: dict = {}            # symbol -> "ok" | the last reason it was not
_SCHEMA_READY = False


def reset_state() -> None:
    """Forget each symbol's last state (a test hook)."""
    with _STATE_LOCK:
        _STATE.clear()


def _note(symbol: str, state: str) -> None:
    """Log ``symbol``'s state only when it changes."""
    with _STATE_LOCK:
        before = _STATE.get(symbol)
        _STATE[symbol] = state
    if before == state:
        return
    if state == "ok":
        if before is not None:
            log.info("futures gamma: %s chain is back", symbol)
    else:
        log.warning("futures gamma: no %s chain (%s); no row until it returns",
                    symbol, state)


def _engines():
    import repo_paths
    path = str(repo_paths.OPTIONS_SCANNER)
    if path not in sys.path:
        sys.path.insert(0, path)
    import gex_collector
    import gex_history_db
    from gamma_tool import GammaEngine
    return gex_collector, gex_history_db, GammaEngine


def _ct(now) -> datetime:
    if now is None:
        return datetime.now(CT)
    return now.replace(tzinfo=CT) if now.tzinfo is None else now.astimezone(CT)


def _window_days() -> int:
    """Expirations asked for, from the session date: the window the proxy
    holds (``config/feeds.toml [window] days``)."""
    return int(feeds_config.section("window")["days"])


def _fetch(client, symbol, session_date):
    """``symbol``'s chain, or None (the reason noted). Never raises."""
    kwargs = {}
    if getattr(client, "supports_caller", None) is True:
        kwargs["caller"] = CALLER
    try:
        r = client.get_option_chain(
            symbol,
            contract_type=client.Options.ContractType.ALL,
            from_date=session_date,
            to_date=session_date + timedelta(days=_window_days()),
            **kwargs,
        )
        status = getattr(r, "status_code", None)
        chain = r.json() if status == 200 else None
    except Exception as e:  # noqa: BLE001 -- one symbol never stops the other
        _note(symbol, f"request failed: {type(e).__name__}")
        return None
    if status != 200:
        _note(symbol, f"HTTP {status}")
        return None
    if not isinstance(chain, dict) or not (chain.get("callExpDateMap")
                                           or chain.get("putExpDateMap")):
        _note(symbol, "empty chain")
        return None
    _note(symbol, "ok")
    return chain


def derive(conn, ts: int, chains, engine=None) -> None:
    """Write the four dealer views of ``chains`` (``[(symbol, chain)]``) at
    minute ``ts`` on ``conn``. No hook, no premium; does not commit.

    Every row's feed is ``tastytrade``, whatever the chain's own ``feed`` key
    says or lacks: the proxy serves a futures chain from tastytrade only, so
    a missing or unknown key must never be recorded as Schwab."""
    gc, _gh, GammaEngine = _engines()
    minute = RawMinute(
        ts=int(ts), chains=list(chains), symbols=[s for s, _c in chains],
        feeds={s: "tastytrade" for s, _c in chains})
    gc.derive_minute(engine if engine is not None else GammaEngine(), conn, minute,
                     on_chain=None, premium=False)


def _connect(gh):
    global _SCHEMA_READY
    conn = gh.connect()
    conn.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
    if not _SCHEMA_READY:
        gh.init_schema(conn)
        _SCHEMA_READY = True
    return conn


def collect(now=None, *, client=None, conn=None, engine=None) -> int:
    """One futures round: fetch each futures symbol's chain and write its rows
    at the collection minute. Returns the number of symbols written; 0 when
    ``[futures] gamma`` is off (nothing is asked). ``client`` / ``conn`` are
    the proxy client and the store, injectable for tests."""
    if feeds_config.futures_gamma() == "off":
        return 0
    ct = _ct(now)
    ts = int(ct.replace(second=0, microsecond=0).timestamp())
    session_date = mc.futures_session_date(ct)
    if client is None:
        from services import _proxy
        client = _proxy.schwab_py_client
    chains = []
    for symbol in _symbols.futures_gamma_symbols():
        chain = _fetch(client, symbol, session_date)
        if chain is not None:
            chains.append((symbol, chain))
    if not chains:
        return 0
    _gc, gh, _GE = _engines()
    own = conn is None
    if own:
        conn = _connect(gh)
    try:
        started = time.perf_counter()
        derive(conn, ts, chains, engine=engine)
        conn.commit()
        # The write lock is held from the first insert to the commit: logged
        # each poll so a live session measures what the equity writer waits.
        log.info("futures gamma: %s derived and committed in %.0f ms",
                 ", ".join(s for s, _c in chains),
                 (time.perf_counter() - started) * 1000.0)
    finally:
        if own:
            conn.close()
    return len(chains)
