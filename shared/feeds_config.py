"""Which market-data feed serves which symbol, from ``config/feeds.toml``.

Read by ``schwab-proxy`` (the router) and anything that reports on it. Every
accessor reads at CALL time, so a saved override applies without a restart.

Missing file / bad TOML / missing key -> the built-in defaults, never a raise.
"""
import math

from repo_paths import FEEDS_TOML
from shared.config_toml import toml_loader

MODES = ("off", "shadow", "on")
FUTURES_GAMMA_MODES = ("off", "collect", "show")

OWNER_TASTY = "tastytrade"
OWNER_SCHWAB = "schwab"

DEFAULTS = {
    "mode": "off",
    "assign": {
        "tastytrade": ["IWM", "DIA",
                       "XLB", "XLC", "XLE", "XLF", "XLI", "XLK",
                       "XLP", "XLRE", "XLU", "XLV", "XLY",
                       "NVDA", "MSFT", "GOOGL", "AMZN", "META",
                       "AAPL", "TSLA", "AVGO", "PLTR", "AMD"],
    },
    "symbols": {"$SPX": "SPX", "$NDX": "NDX", "$VIX": "VIX"},
    "roots": {"$SPX": ["SPX", "SPXW"]},
    "tasty": {"sessions": 3, "max_subscriptions_per_session": 24000,
              "fresh_sec": 5, "auth_backoff_max_min": 60,
              "auth_failures_alarm": 3, "healthy_cycle_sec": 300,
              "refusal_backoff_sec": 900, "nested_timeout_sec": 15,
              "nested_backoff_max_sec": 1800, "restart_min_sec": 60,
              "subscription_changes_per_min": 9000},
    "futures": {"band_pct": 5, "gamma": "off", "recentre_pct": 2,
                "day_interval_min": 1, "night_interval_min": 5,
                "night_end": "07:00", "stale_sec": 60, "settle_time": "15:00",
                "band_roll_days": 0, "stale_walls_min": 10},
    "window": {"days": 7},
    "health": {"schwab_fail_streak": 5, "bad_greeks_pct": 50,
               "tasty_grace_sec": 60, "tasty_stale_sec": 30,
               "failure_dedupe_sec": 1.0, "bad_greeks_chains": 2},
    "failover": {"to_tasty": ["$SPX", "$VIX", "SPY", "QQQ"],
                 "failback_after_min": 15, "max_switches_per_session": 2},
    "shadow": {"compare_every_sec": 60},
    "runtime": {"work_queue_max": 64, "health_queue_max": 256},
}

# Ceilings (and floors) applied whatever the file says. Code, not config: a
# limit the same edit can raise is not a limit.
#: tastytrade allows a handful of DXLink sessions per account.
SESSIONS_MIN, SESSIONS_MAX = 1, 5
#: tastytrade's own cap on streamed symbols per DXLink connection.
SUBSCRIPTIONS_MAX = 25000
#: tastytrade's own cap on subscription changes a minute.
CHANGES_PER_MIN_MAX = 10000

load, reset = toml_loader(FEEDS_TOML, DEFAULTS, label="feeds.toml")


def mode() -> str:
    """``off`` / ``shadow`` / ``on``. Anything else is ``off``: a typo in this
    file must never switch the second feed on."""
    m = load().get("mode")
    return m if isinstance(m, str) and m in MODES else "off"


def futures_gamma() -> str:
    """``off`` / ``collect`` / ``show``: whether /ES and /NQ gamma is built and
    whether it is shown. Anything else is ``off``."""
    got = load().get("futures")
    m = got.get("gamma") if isinstance(got, dict) else None
    return m if isinstance(m, str) and m in FUTURES_GAMMA_MODES else "off"


def _usable(value, default):
    """``value`` if it is the same kind of thing as ``default`` and usable."""
    if isinstance(default, bool):
        return value if isinstance(value, bool) else default
    if isinstance(default, (int, float)):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return default
        try:
            finite = math.isfinite(value)
        except OverflowError:       # an int too large to be a float
            return default
        return value if finite and value >= 0 else default
    if isinstance(default, list):
        return value if isinstance(value, list) else default
    if isinstance(default, str):
        return value if isinstance(value, str) else default
    return value


def section(name: str) -> dict:
    """One table of the file with every value checked against its default's
    type, and the clamped ones held to their ceilings. A table an override
    replaced with a scalar reads as the defaults."""
    base = DEFAULTS.get(name)
    if not isinstance(base, dict):
        return {}
    got = load().get(name)
    if not isinstance(got, dict):
        got = {}
    out = {k: _usable(got.get(k, d), d) for k, d in base.items()}
    if name == "tasty":
        out["sessions"] = min(max(int(out["sessions"]), SESSIONS_MIN), SESSIONS_MAX)
        out["max_subscriptions_per_session"] = min(
            int(out["max_subscriptions_per_session"]), SUBSCRIPTIONS_MAX)
        out["subscription_changes_per_min"] = min(
            int(out["subscription_changes_per_min"]), CHANGES_PER_MIN_MAX)
    return out


def _symbols(value) -> list:
    """The non-empty strings of a list; anything else is no symbols."""
    if not isinstance(value, list):
        return []
    return [s for s in value if isinstance(s, str) and s]


def assigned_to_tasty() -> list:
    """Every symbol an ``[assign] tastytrade`` list names."""
    got = load().get("assign")
    raw = got.get("tastytrade") if isinstance(got, dict) else None
    if not isinstance(raw, list):
        raw = DEFAULTS["assign"]["tastytrade"]
    return _symbols(raw)


def owner_of(symbol: str) -> str:
    """``"tastytrade"`` for a symbol assigned to it, else ``"schwab"``. This is
    the assignment only, not whether the second feed is switched on or healthy:
    the router combines it with :func:`mode` and the feeds' health."""
    return OWNER_TASTY if symbol in assigned_to_tasty() else OWNER_SCHWAB


def failover_to_tasty() -> list:
    """The symbols that move to tastytrade while Schwab is down."""
    raw = section("failover")["to_tasty"]
    return _symbols(raw)


def tasty_name(symbol: str) -> str:
    """tastytrade's name for a proxy symbol (``$SPX`` -> ``SPX``); the symbol
    itself when ``[symbols]`` does not list it."""
    got = load().get("symbols")
    if isinstance(got, dict):
        name = got.get(symbol)
        if isinstance(name, str) and name:
            return name
    return symbol


def option_roots(symbol: str):
    """The option roots a symbol's tastytrade chain is built from (``$SPX`` ->
    ``{"SPX", "SPXW"}``), or ``None`` for every root the chain lists. A root
    Schwab's own chain does not carry must not reach the gamma numbers."""
    got = load().get("roots")
    raw = got.get(symbol) if isinstance(got, dict) else None
    if raw is None and not isinstance(got, dict):
        raw = DEFAULTS["roots"].get(symbol)
    roots = _symbols(raw)
    return set(roots) if roots else None
