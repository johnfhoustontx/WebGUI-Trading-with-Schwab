"""``config/symbol_snapshot.toml``: the Symbol Snapshot page's tunables.

Read by the page and its data route (Tier 1), by trade_svc (the daily refresh
of the stored figures) and by market_svc (which held symbols ride the quote
poll). Stdlib, ``shared.config_toml`` and ``repo_paths`` only: Tier 1 imports
it, and ``shared/tests/test_symbol_snapshot_config.py`` pins that set. Design:
docs/plans/2026-12-27-symbol-snapshot-design.md
"""
import datetime as dt

from repo_paths import SYMBOL_SNAPSHOT_TOML
from shared.config_toml import toml_loader

DEFAULTS = {
    "scope": {"exclude": ["$VIX"]},
    "tiles": {"kinds": ["stock"]},
    "refresh": {"enabled": True, "at": "06:50", "retry_min": 15,
                "financials_after_days": 7},
    "performance": {"periods_days": [21, 63, 126, 252]},
    "board": {"poll_sec": 3, "signals_shown": 3, "alerts_shown": 3,
              "revenue_years": 5},
}

# (section, key) -> (minimum, maximum) for every whole-number setting.
_INT_RANGES = {
    ("refresh", "retry_min"): (1, 1440),
    ("refresh", "financials_after_days"): (1, 365),
    ("board", "poll_sec"): (1, 3600),
    ("board", "signals_shown"): (0, 6),
    ("board", "alerts_shown"): (0, 6),
    ("board", "revenue_years"): (1, 10),
}

load, reset_config = toml_loader(SYMBOL_SNAPSHOT_TOML, DEFAULTS,
                                 label="symbol_snapshot.toml")


def _table(raw, section):
    table = raw.get(section) if isinstance(raw, dict) else None
    return table if isinstance(table, dict) else {}


def _int(raw, section, key):
    default = DEFAULTS[section][key]
    value = _table(raw, section).get(key, default)
    lo, hi = _INT_RANGES[(section, key)]
    if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
        return default
    return value


def _hhmm(value, default):
    try:
        dt.datetime.strptime(value, "%H:%M")
    except (TypeError, ValueError):
        return default
    return value


def _symbols(value, default):
    if not isinstance(value, list) or not all(
            isinstance(s, str) and s.strip() for s in value):
        return list(default)
    return [s.strip().upper() for s in value]


# What a held symbol can be. trade_svc's symbol_profile._kind names them.
KINDS = ("stock", "fund", "index", "future")


def kind_by_name(symbol):
    """``"index"`` / ``"future"`` when the symbol's own name says so, else
    ``None``: a plain ticker may be a stock or a fund, and only the stored
    profile knows which."""
    text = str(symbol or "")
    return "index" if text.startswith("$") else "future" if text.startswith("/") else None


def _kinds(value, default):
    if (not isinstance(value, list) or not value or not all(
            isinstance(k, str) and k.strip().lower() in KINDS for k in value)):
        return list(default)
    out = []
    for k in value:
        if k.strip().lower() not in out:
            out.append(k.strip().lower())
    return out


def _periods(value, default):
    if (not isinstance(value, list) or not value or not all(
            isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= 2520
            for n in value)):
        return list(default)
    return list(value)


def config() -> dict:
    """The whole file, validated: every value is of its default's type and
    inside its range, or it is the default. A fresh mapping on every call."""
    raw = load()
    out = {section: {} for section in DEFAULTS}
    for (section, key) in _INT_RANGES:
        out[section][key] = _int(raw, section, key)
    enabled = _table(raw, "refresh").get("enabled", True)
    out["refresh"]["enabled"] = enabled if isinstance(enabled, bool) else True
    out["refresh"]["at"] = _hhmm(_table(raw, "refresh").get("at"),
                                 DEFAULTS["refresh"]["at"])
    out["tiles"]["kinds"] = _kinds(
        _table(raw, "tiles").get("kinds", DEFAULTS["tiles"]["kinds"]),
        DEFAULTS["tiles"]["kinds"])
    out["scope"]["exclude"] = _symbols(
        _table(raw, "scope").get("exclude", DEFAULTS["scope"]["exclude"]),
        DEFAULTS["scope"]["exclude"])
    out["performance"]["periods_days"] = _periods(
        _table(raw, "performance").get("periods_days",
                                       DEFAULTS["performance"]["periods_days"]),
        DEFAULTS["performance"]["periods_days"])
    return out


def held_from_matrix(matrix, exclude) -> list:
    """The held symbols: the options matrix's rows, in its order, without
    repeats and without ``exclude``. One rule for the three readers (trade_svc's
    refresh, market_svc's quote poll and the page), so none can hold a symbol
    the others do not. Empty when the matrix is absent or malformed."""
    rows = matrix.get("rows") if isinstance(matrix, dict) else None
    skip = set(exclude or ())
    out = []
    for row in rows if isinstance(rows, list) else []:
        sym = row.get("symbol") if isinstance(row, dict) else None
        if isinstance(sym, str) and sym and sym not in skip and sym not in out:
            out.append(sym)
    return out
