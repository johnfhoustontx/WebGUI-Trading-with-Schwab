"""The overnight reading's settings, from ``config/overnight.toml``.

Read by ``services/market_svc/overnight.py`` at each refresh, so a saved override
applies without a restart. Tier 1 does not read it: what the pages need rides in
the published view.

Missing file / bad TOML / missing key / unusable value -> the built-in default
for that key, never a raise. ``load()`` returns a fresh, cleaned mapping.
"""
import copy

from repo_paths import OVERNIGHT_TOML
from shared.config_toml import toml_loader
from shared.numeric import finite
from shared.symbols import clean_symbol

DEFAULTS = {
    "enabled": True,
    "refresh_min": 5,
    "settle_sec": 90,
    "retry_sec": 60,
    "stale_after_min": 20,
    "stock_max_age_min": 60,
    "stocks": ["SPY", "QQQ"],
    "futures": {"bars_roll_days": 4},
    "range": {"nights": 20, "min_nights": 10, "quiet_below": 0.333, "wide_above": 0.667},
    "path": {"share": 0.5, "min_move_pct": 0.10},
}

# key -> (smallest, largest). A whole-number default takes a whole number.
_BOUNDS = {
    "refresh_min": (1, 60), "settle_sec": (0, 240), "retry_sec": (15, 3600),
    "stale_after_min": (5, 240), "stock_max_age_min": (5, 720), "futures.bars_roll_days": (0, 30),
    "range.nights": (5, 60), "range.min_nights": (3, 60),
    "range.quiet_below": (0.0, 1.0), "range.wide_above": (0.0, 1.0),
    "path.share": (0.0, 1.0), "path.min_move_pct": (0.0, 5.0),
}

load_raw, reset_cache = toml_loader(OVERNIGHT_TOML, DEFAULTS, label="overnight.toml")


def _number(value, key, default):
    lo, hi = _BOUNDS[key]
    f = finite(value)
    if f is None or not lo <= f <= hi:
        return default
    return int(f) if isinstance(default, int) else f


def _stocks(value, default):
    """A list of tickers, or the default if any one of them is not a ticker."""
    if not isinstance(value, list):
        return list(default)
    out = [clean_symbol(v) if isinstance(v, str) else None for v in value]
    return list(default) if any(s is None or s == "" for s in out) else out


def load() -> dict:
    """The cleaned settings, as a fresh mapping the caller may keep."""
    raw = load_raw()
    out = copy.deepcopy(DEFAULTS)
    out["enabled"] = raw.get("enabled") is not False
    out["stocks"] = _stocks(raw.get("stocks", DEFAULTS["stocks"]), DEFAULTS["stocks"])
    for key in _BOUNDS:
        table, _, name = key.rpartition(".")
        src = raw.get(table) if table else raw
        dst = out[table] if table else out
        if isinstance(src, dict):
            dst[name] = _number(src.get(name), key, dst[name])
    r, d = out["range"], DEFAULTS["range"]
    if not r["quiet_below"] < r["wide_above"]:
        r["quiet_below"], r["wide_above"] = d["quiet_below"], d["wide_above"]
    if r["min_nights"] > r["nights"]:
        r["nights"], r["min_nights"] = d["nights"], d["min_nights"]
    return out
