"""The TradingView chart in a Macro Board tile's hover, from ``config/market_charts.toml``.

Read on every poll, so a saved override applies without a restart. Tier 1 reads it
through ``shared.config_toml`` only; nothing here touches a service or a store.

Missing file / bad TOML / missing key / unusable value -> the built-in default
for that key, never a raise. ``load()`` returns a fresh, cleaned mapping.
"""
from repo_paths import MARKET_CHARTS_TOML
from shared.config_toml import toml_loader
from shared.numeric import finite

INTERVALS = ("1", "5", "15", "30", "60")
THEMES = ("dark", "light")

DEFAULTS = {
    "enabled": True,
    # Minutes per bar, as the TradingView widget names them.
    "interval": "5",
    "theme": "dark",
    # How long the pointer rests on a tile before the chart opens.
    "hover_delay_ms": 500,
    "timezone": "America/Chicago",
    # Tile key -> TradingView name; "" means the tile has no chart.
    "symbols": {},
    # Tile keys whose chart is opened by Expand only.
    "link_only": [],
}

load_raw, reset_cache = toml_loader(MARKET_CHARTS_TOML, DEFAULTS,
                                    label="market_charts.toml")


def _choice(value, allowed, default):
    return value if isinstance(value, str) and value in allowed else default


def _delay(value, default):
    f = finite(value)
    return int(f) if f is not None and 0 <= f <= 5000 else default


def _text(value, default):
    return value.strip() if isinstance(value, str) and value.strip() else default


def _symbols(value) -> dict[str, str]:
    out: dict[str, str] = {}
    for key, name in (value.items() if isinstance(value, dict) else ()):
        if isinstance(key, str) and key.strip() and isinstance(name, str):
            out[key.strip()] = name.strip()
    return out


def _names(value) -> list[str]:
    return [v.strip() for v in value
            if isinstance(v, str) and v.strip()] if isinstance(value, list) else []


def load() -> dict:
    """The cleaned settings, as a fresh mapping the caller may keep."""
    raw = load_raw()
    return {
        "enabled": raw.get("enabled") is not False,
        "interval": _choice(raw.get("interval"), INTERVALS, DEFAULTS["interval"]),
        "theme": _choice(raw.get("theme"), THEMES, DEFAULTS["theme"]),
        "hover_delay_ms": _delay(raw.get("hover_delay_ms"), DEFAULTS["hover_delay_ms"]),
        "timezone": _text(raw.get("timezone"), DEFAULTS["timezone"]),
        "symbols": _symbols(raw.get("symbols")),
        "link_only": _names(raw.get("link_only")),
    }
