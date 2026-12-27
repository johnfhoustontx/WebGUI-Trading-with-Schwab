"""JSON-backed, single-user GUI settings store (pure stdlib, unit-testable).

Persists to webgui/data/settings.json (data/ is gitignored — regenerates from
DEFAULTS on a fresh clone). No engine imports; the GUI tier stays thin.
"""
import json
import time
import os
import logging
import pathlib

DEFAULTS = {
    "alert_enabled": True,
    "alert_sound": "chime",          # chime | bell | ping
    "alert_volume": 0.6,             # 0.0–1.0
    "alert_market_hours_only": True,
    "alert_min_score": 0,            # only alert on signals with score >= this
    "desktop_notifications": False,
    "flow_alerts_enabled": True,     # put/call premium crossover + unusual-activity toasts
    # Desk spoken alerts. There is deliberately NO voice_market_hours_only key:
    # the existing alert_market_hours_only gate is honoured instead, because two
    # market-hours switches sitting beside each other is a drift hazard, not a
    # feature.
    "voice_enabled": True,           # master switch for every Desk announcement
    # Per-section switches UNDER the master one: each only narrows what it
    # already allows, so ``voice_enabled`` off is silence whatever these say
    # (and the public origin's single pin keeps covering all of them).
    "voice_board": True,             # a symbol joins the Opportunity Board
    "voice_flow": True,              # a new Live Flow Alert
    "voice_name": "en-US-AriaNeural",  # see voice.VOICES
    "voice_volume": 0.8,             # 0.0–1.0
    "captured_autoclose_enabled": True,  # auto-manage captured signals (break-even trail + auto-close)
    "manual_paper_lifecycle_enabled": False,  # opt-in: manual paper account break-even lifecycle (experimental)
    "ticker_enabled": True,          # bottom market-summary marquee on every page
    "ticker_speed": 60,              # marquee duration seconds (higher = slower)
    "nav_pinned": False,             # nav drawer locked open (else a hover icon rail)
    "gamma_level_tracks": False,     # heatmap overlay: intraday flip/wall movement
    "gamma_spot_style": "line",      # heatmap spot overlay: line | candle | ohlc
    "gamma_spot_interval": 5,        # candle/OHLC bucket size in minutes (1|5|15)
    "gamma_heat_value": "net",       # heatmap cell: net | call | put | size
    "gamma_heat_scale": "locked",    # heatmap colours: locked | adaptive | share
    "gamma_heat_frame": "strike",    # heatmap vertical axis: strike | spot
    "gamma_heat_show": "level",      # heatmap cell: level | open | window (change)
    "gamma_heat_contours": False,    # heatmap overlay: lines of equal value
    # Medium by the user's choice (2026-10-11): they asked for real smoothing.
    "gamma_heat_smooth": "medium",   # heatmap values averaged: off | light | medium | strong
    "gamma_well": False,             # GEX: the gravity-well panel under the charts
    "gamma_ridge": False,            # Greek views: the ridge plot under the charts
    "gamma_netprem_group": "all",              # Net Prem board: all | a group key
    "gamma_netprem_mode": "skew",              # Net Prem scale: skew | dollars
    "gamma_netprem_symbols": ["$SPX", "SPY", "QQQ"],   # plotted symbols
    # Flow Alerts: the alert types the reader switched OFF. Stored as the HIDDEN
    # set, not the shown one, so a type added later is shown by default.
    "flow_hidden_kinds": [],
    "macro_skin": "A",               # Macro Board skin: A (Instrument) | B (Heat Lattice)
    # Social Cards: which posts were opened from the page, {card key: "x" | "m" |
    # "xm"}, newest last and capped (pages/social_cards.py).
    "social_opened": {},
    # Portfolio: each table's last sort, {"OPTION:<account>": {"sortBy",
    # "descending"}, ...} (pages/portfolio.py), so a reload keeps it.
    "portfolio_sort": {},
    # Calculator/Simulator chain grid columns (entry_panel; parsed by
    # chain_grid.parse_columns, which always keeps Bid and Ask).
    "chain_grid_columns": ["delta", "openInterest", "totalVolume", "bid", "ask"],
}

_PATH = pathlib.Path(__file__).resolve().parent / "data" / "settings.json"

# Single-user, single-process: the only writer is set() (the Settings page), so an
# in-memory cache is safe and lets the 2s alert watcher read settings without a
# disk read every tick. Invalidated by set() (updates it) and reset_cache() (tests).
_cache = {"data": None}

# A frozen store is the public live screens' settings layer: DEFAULTS with a
# fixed overlay, and set() disabled. Two jobs in one primitive — it pins the
# published screens' state, and it stops the public process reading or racing
# the single-user settings.json the app writes.
_frozen: dict | None = None


def freeze(overrides: dict) -> None:
    """Pin settings to DEFAULTS + ``overrides`` and disable ``set``."""
    global _frozen
    _frozen = {**DEFAULTS, **overrides}
    _cache["data"] = None


def unfreeze() -> None:
    """Undo :func:`freeze` (test helper; the live process never calls it)."""
    global _frozen
    _frozen = None
    _cache["data"] = None


def is_frozen() -> bool:
    return _frozen is not None


log = logging.getLogger("webgui.settings")


def _write_whole(path, text: str) -> None:
    """Write ``text`` to ``path`` all-or-nothing: a temp file beside it, then one
    rename. A plain write that is interrupted leaves a truncated file, and this
    is the only copy (audit AR-09)."""
    p = pathlib.Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, p)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


def _set_aside(path) -> None:
    """Move an unreadable file to ``<name>.corrupt-<time>`` so the next save
    cannot overwrite what is left of it. Never raises."""
    p = pathlib.Path(path)
    try:
        dest = p.with_name(f"{p.name}.corrupt-{time.strftime('%Y%m%d-%H%M%S')}")
        os.replace(p, dest)
        log.error("%s could not be read; it was moved to %s and a new one will "
                  "be started", p.name, dest.name)
    except OSError:
        log.exception("could not set aside the unreadable %s", p.name)


def _load_from_disk():
    try:
        text = _PATH.read_text()
    except OSError:
        return dict(DEFAULTS)          # no file yet, or unreadable right now
    try:
        raw = json.loads(text)
        if not isinstance(raw, dict):
            raise ValueError("settings.json is not an object")
        return {**DEFAULTS, **raw}
    except Exception:
        # Corrupt. DEFAULTS for now - but the file is SET ASIDE first, because
        # the next set() saves the whole dict, and saving DEFAULTS plus one key
        # over it was how one bad write lost every other preference.
        _set_aside(_PATH)
        return dict(DEFAULTS)


def load():
    """Full settings dict: file values merged over DEFAULTS; DEFAULTS on any error.

    Cached in memory after the first read (see ``_cache``); a fresh copy is
    returned each call so callers can't mutate the cache.

    A frozen store (see ``freeze``) never touches disk or the cache.
    """
    if _frozen is not None:
        return dict(_frozen)
    if _cache["data"] is None:
        _cache["data"] = _load_from_disk()
    return dict(_cache["data"])


def reset_cache():
    """Drop the in-memory cache so the next ``load()`` re-reads disk (test helper)."""
    _cache["data"] = None


def get(key):
    """Single setting value (None for unknown keys)."""
    return load().get(key)


def starting(key):
    """What ``key`` holds before anyone changes it: the public screens' pin, or
    the shipped default. What a page's own Reset goes back to."""
    return (DEFAULTS if _frozen is None else _frozen).get(key)


def all():
    """Alias for load() — the full merged settings dict."""
    return load()


def set(key, value):
    """Persist one setting (writes the full merged dict back to disk + cache)."""
    if _frozen is not None:
        return  # read-only store: the public live screens cannot write
    data = load()
    data[key] = value
    _write_whole(_PATH, json.dumps(data, indent=2))
    # Only after the write landed: a failed save must not leave the cache ahead
    # of the disk, showing a preference that a restart would lose.
    _cache["data"] = data
    return data
