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
    "refresh": {"enabled": True, "at": "06:50", "retry_min": 15,
                "financials_after_days": 7},
    "performance": {"periods_days": [21, 63, 126, 252]},
    "board": {"poll_sec": 3, "signals_shown": 3, "alerts_shown": 3,
              "revenue_years": 5},
    "stale": {"price_sec": 60, "levels_sec": 180},
}

# (section, key) -> (minimum, maximum) for every whole-number setting.
_INT_RANGES = {
    ("refresh", "retry_min"): (1, 1440),
    ("refresh", "financials_after_days"): (1, 365),
    ("board", "poll_sec"): (1, 3600),
    ("board", "signals_shown"): (0, 6),
    ("board", "alerts_shown"): (0, 6),
    ("board", "revenue_years"): (1, 10),
    ("stale", "price_sec"): (1, 86400),
    ("stale", "levels_sec"): (1, 86400),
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
    out["scope"]["exclude"] = _symbols(
        _table(raw, "scope").get("exclude", DEFAULTS["scope"]["exclude"]),
        DEFAULTS["scope"]["exclude"])
    out["performance"]["periods_days"] = _periods(
        _table(raw, "performance").get("periods_days",
                                       DEFAULTS["performance"]["periods_days"]),
        DEFAULTS["performance"]["periods_days"])
    return out
