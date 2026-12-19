"""Gather the market context the vetted shadow judges an idea against.

``gather`` returns the ``ctx`` dict ``idea_context.verdict`` reads, from the views the
other services already publish (nothing here calls Schwab or Claude) and three
read-only stores. Every read is its own guard: a view or store that is missing,
unreadable or the wrong shape is that key ``None`` (or ``{}`` for the alert book),
logged through ``_degrade``, never raised, so a fault costs the shadow one layer and
the hourly post nothing.
Design: docs/plans/2026-12-19-trade-idea-market-context-design.md
"""
from __future__ import annotations

import logging
import sqlite3
from pathlib import Path

import repo_paths
from services import _degrade
from services.options_svc import alert_log
from shared import sectors

log = logging.getLogger(__name__)

CACHE_REGIME = "cache:sentiment:regime"
CACHE_COMPOSITE = "cache:sentiment:composite"
CACHE_MOMENTUM = "cache:sentiment:momentum"
CACHE_SECTORS = "cache:sentiment:sectors"
CACHE_ROTATION = "cache:sentiment:rotation"
CACHE_MARKET_READ = "cache:market:read"
CACHE_MATRIX = "cache:options:matrix"
CACHE_FLOW_SIDES = "cache:options:flow_sides"

#: The eleven SPDR sector ETFs by the GICS sector name ``shared.sectors`` uses. The
#: sentiment views key a sector by its ETF (quotes, rotation) or by this name
#: (momentum), so the ETF views are keyed back through here.
ETF_SECTOR = {
    "XLK": "Information Technology", "XLF": "Financials", "XLE": "Energy",
    "XLY": "Consumer Discretionary", "XLI": "Industrials", "XLB": "Materials",
    "XLC": "Communication Services", "XLP": "Consumer Staples",
    "XLU": "Utilities", "XLV": "Health Care", "XLRE": "Real Estate",
}


def _safe(area, fn, default=None):
    """``fn()``, or ``default`` (and a counted degrade) when it raises."""
    try:
        return fn()
    except Exception:  # noqa: BLE001 -- one failed read is one absent layer
        _degrade.degraded(f"options.idea_context.{area}")
        return default


def _payload(bus, key):
    """The view's payload, or None when it is missing; raises when the bus does."""
    env = bus.cache_get(key)
    return env.payload if env is not None else None


def _dict(value):
    return value if isinstance(value, dict) else None


def _regime_key(bus):
    p = _dict(_payload(bus, CACHE_REGIME))
    key = p.get("committed_label") if p else None
    return key if isinstance(key, str) and key else None


def _current_state(bus):
    """The live five-state reading: the committed state of the composite's trend."""
    p = _dict(_payload(bus, CACHE_COMPOSITE))
    trend = _dict((_dict(p.get("derived")) or {}).get("trend")) if p else None
    state = trend.get("state") if trend else None
    return state if isinstance(state, str) and state else None


def _market_read(bus, today):
    p = _dict(_payload(bus, CACHE_MARKET_READ))
    return p if p and p.get("date") == today else None


def _momentum(bus):
    return _dict(_payload(bus, CACHE_MOMENTUM))


def _stock_momentum(momentum):
    rows = ((momentum or {}).get("levels") or {}).get("stock")
    if not isinstance(rows, list):
        return None
    return {r["symbol"]: r.get("percentile") for r in rows
            if isinstance(r, dict) and isinstance(r.get("symbol"), str)}


def _sector_readings(bus, momentum):
    """``{sector name: {day_pct, momentum_pct, quadrant}}`` from three views; a
    view that is down leaves its field None, and all three down gives None."""
    readings = {name: {"day_pct": None, "momentum_pct": None, "quadrant": None}
                for name in ETF_SECTOR.values()}
    got = False
    rows = ((momentum or {}).get("levels") or {}).get("sector")
    for r in rows if isinstance(rows, list) else ():
        if isinstance(r, dict) and r.get("label") in readings:
            readings[r["label"]]["momentum_pct"] = r.get("percentile")
            got = True
    sec = _dict(_safe("sector_day", lambda: _payload(bus, CACHE_SECTORS)))
    quotes = _dict((_dict(sec.get("sector")) or {}).get("quotes")) if sec else None
    for etf, name in ETF_SECTOR.items():
        q = _dict((quotes or {}).get(etf))
        if q and "change_pct" in q:
            readings[name]["day_pct"] = q["change_pct"]
            got = True
    rot = _dict(_safe("sector_rotation", lambda: _payload(bus, CACHE_ROTATION)))
    sectors_rows = (_dict((rot or {}).get("assessment")) or {}).get("sectors")
    for r in sectors_rows if isinstance(sectors_rows, list) else ():
        name = ETF_SECTOR.get(r.get("etf")) if isinstance(r, dict) else None
        if name and isinstance(r.get("quadrant"), str):
            readings[name]["quadrant"] = r["quadrant"].lower()
            got = True
    return readings if got else None


def _board(bus):
    p = _dict(_payload(bus, CACHE_MATRIX))
    rows = p.get("rows") if p else None
    if not isinstance(rows, list):
        return None
    return {r["symbol"]: r for r in rows
            if isinstance(r, dict) and isinstance(r.get("symbol"), str)}


def _sides(bus):
    p = _dict(_payload(bus, CACHE_FLOW_SIDES))
    return _dict(p.get("contracts")) if p else None


def _ro(path):
    """A read-only connection, or None when the file is not there."""
    p = Path(path)
    if not p.exists():
        return None
    return sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True)


def _one(path, sql, args):
    conn = _ro(path)
    if conn is None:
        return None
    try:
        row = conn.execute(sql, args).fetchone()
    finally:
        conn.close()
    return row[0] if row else None


def _prior_state(today):
    """The committed market state of the last session before today."""
    value = _one(repo_paths.MARKET_STATE_HISTORY_DB,
                 "SELECT committed_state FROM market_state WHERE date < ? "
                 "ORDER BY date DESC LIMIT 1", (today,))
    return value if isinstance(value, str) and value else None


def _prior_up_share(today):
    """The share of NYSE volume that rose on the last session before today."""
    value = _one(repo_paths.BREADTH_DB,
                 "SELECT value FROM daily WHERE series = 'nyse_up_share' AND day < ? "
                 "ORDER BY day DESC LIMIT 1", (today,))
    return float(value) if isinstance(value, (int, float)) else None


def gather(bus, now, cfg, scan, symbols) -> dict:
    """The ``ctx`` for ``idea_context.verdict`` over ``symbols`` at ``now``."""
    today = now.date().isoformat()
    scan = scan if isinstance(scan, dict) else {}
    symbols = [s for s in symbols or () if isinstance(s, str)]
    momentum = _safe("momentum", lambda: _momentum(bus))
    since = now.timestamp() - float(cfg.get("flow_window_min", 60)) * 60.0
    return {
        "regime_verdict": _dict(scan.get("sentiment_regime")),
        "regime_key": _safe("regime_key", lambda: _regime_key(bus)),
        "current_state": _safe("current_state", lambda: _current_state(bus)),
        "prior_state": _safe("prior_state", lambda: _prior_state(today)),
        "prior_up_share": _safe("prior_up_share", lambda: _prior_up_share(today)),
        "market_read": _safe("market_read", lambda: _market_read(bus, today)),
        "stock_momentum": _safe("stock_momentum", lambda: _stock_momentum(momentum)),
        "sector_of": {s: _safe("sector_of", lambda s=s: sectors.sector_of(s))
                      for s in symbols},
        "sector_readings": _safe("sector_readings",
                                 lambda: _sector_readings(bus, momentum)),
        "board": _safe("board", lambda: _board(bus)),
        "alerts": _safe("alerts", lambda: alert_log.recent(symbols, since)),
        "sides": _safe("sides", lambda: _sides(bus)),
    }
