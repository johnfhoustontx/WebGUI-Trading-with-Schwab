"""``config/model_health.toml``: how Model Health scores the app's stated
chances. Read per call by ``services/options_svc/model_health.py``, so a saved
change applies at the next run. Stdlib, ``shared.config_toml`` and
``repo_paths`` only. Design: docs/plans/2026-11-14-model-health-design.md
"""
import math
import re

from repo_paths import MODEL_HEALTH_TOML
from shared.config_toml import toml_loader

DEFAULTS = {
    "enabled": True,
    "min_days": 20,
    "recent_sessions": 5,
    "min_reference_sessions": 8,
    "psi_moved": 0.10,
    "psi_shifted": 0.25,
    "bootstrap_draws": 2000,
    "drift_permutations": 200,
    "drift_p": 0.05,
    "range": {
        "enabled": True,
        "symbols": {"SPY": "$VIX", "QQQ": "$VXN", "$SPX": "$VIX"},
        "volume_from": {"$SPX": "SPY"},
        "horizons_min": [30, 60, 0],
        "first": "08:45",
        "last": "14:30",
        "step_min": 15,
        "min_train_days": 40,
        "min_days": 40,
        "ridge": 1.0,
        "floor": 1e-8,
        "volume_sessions": 20,
        "live": {"enabled": True, "max_lag_min": 10},
    },
    "replay": {"target_frac": 0.25, "stop_frac": 1.0, "first_mark_max_min": 60},
    "stated": {"enabled": True, "min_train_days": 15, "min_days": 40, "penalty": 1.0},
    "entry": {
        "enabled": True,
        "types": ["SWING", "0DTE", "INCOME"],
        "ideas": True,
        "idea_target_frac": 0.5,
        "min_train_days": 15,
        "min_days": 40,
        "penalty": 1.0,
    },
    "exit": {
        "enabled": True,
        "types": ["SWING", "0DTE", "INCOME"],
        "thin_min": 30,
        "min_train_days": 15,
        "min_days": 40,
        "penalty": 1.0,
        "buckets": [-1.0, -0.5, -0.25, 0.0, 0.25],
    },
    "alerts": {
        "enabled": True,
        "types": ["uoa", "big_delta", "hiro_surge", "hiro_flip", "crossover"],
        "horizon_min": 30,
        "history_sessions": 20,
        "min_history": 10,
        "min_days": 40,
    },
}

load, reset_cache = toml_loader(MODEL_HEALTH_TOML, DEFAULTS, label="model_health.toml")


def _number(key, *, minimum, maximum, integer=False):
    """The setting, or its default when missing, not a number, or out of range."""
    default = DEFAULTS[key]
    cfg = load()
    raw = cfg.get(key, default) if isinstance(cfg, dict) else default
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return default
    if integer and raw != int(raw):
        return default
    if not minimum <= raw <= maximum:
        return default
    return int(raw) if integer else float(raw)


def enabled() -> bool:
    cfg = load()
    raw = cfg.get("enabled") if isinstance(cfg, dict) else None
    return raw if isinstance(raw, bool) else DEFAULTS["enabled"]


def min_days() -> int:
    return _number("min_days", minimum=1, maximum=500, integer=True)


def recent_sessions() -> int:
    return _number("recent_sessions", minimum=1, maximum=60, integer=True)


def min_reference_sessions() -> int:
    return _number("min_reference_sessions", minimum=1, maximum=250, integer=True)


def psi_moved() -> float:
    return _number("psi_moved", minimum=0.0, maximum=5.0)


def psi_shifted() -> float:
    """At least ``psi_moved``: a shifted band below the moved one is refused."""
    value = _number("psi_shifted", minimum=0.0, maximum=5.0)
    return value if value >= psi_moved() else max(DEFAULTS["psi_shifted"], psi_moved())


def bootstrap_draws() -> int:
    return _number("bootstrap_draws", minimum=100, maximum=20000, integer=True)


def drift_permutations() -> int:
    return _number("drift_permutations", minimum=20, maximum=5000, integer=True)


def drift_p() -> float:
    return _number("drift_p", minimum=0.001, maximum=0.5)


# ── [range]: the range forecast (docs/plans/2026-11-14-range-forecast-design.md)
_SYMBOL_OK = re.compile(r"^\$?[A-Z][A-Z0-9.]{0,9}$")


def _range() -> dict:
    cfg = load()
    raw = cfg.get("range") if isinstance(cfg, dict) else None
    return raw if isinstance(raw, dict) else {}


def _range_number(key, *, minimum, maximum, integer=False):
    default = DEFAULTS["range"][key]
    raw = _range().get(key, default)
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return default
    if integer and raw != int(raw):
        return default
    if not minimum <= raw <= maximum:
        return default
    return int(raw) if integer else float(raw)


def _symbol_map(key) -> dict:
    raw = _range().get(key)
    if not isinstance(raw, dict):
        return dict(DEFAULTS["range"][key])
    out = {k: v for k, v in raw.items()
           if isinstance(k, str) and isinstance(v, str)
           and _SYMBOL_OK.match(k) and _SYMBOL_OK.match(v)}
    return out if out or not raw else dict(DEFAULTS["range"][key])


def range_enabled() -> bool:
    raw = _range().get("enabled")
    return raw if isinstance(raw, bool) else DEFAULTS["range"]["enabled"]


def range_symbols() -> dict:
    """``{symbol: its volatility index}``, in the file's order."""
    return _symbol_map("symbols")


def range_volume_from() -> dict:
    """``{symbol: the symbol whose volume stands in}`` for one with no volume."""
    raw = _range().get("volume_from")
    if isinstance(raw, dict) and not raw:
        return {}
    return _symbol_map("volume_from")


def range_horizons() -> list:
    """Minutes ahead; 0 is the rest of the session. Duplicates dropped."""
    raw = _range().get("horizons_min")
    if not isinstance(raw, list):
        return list(DEFAULTS["range"]["horizons_min"])
    out = []
    for v in raw:
        if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 390                 and v % 5 == 0 and v not in out:
            out.append(v)
    return out or list(DEFAULTS["range"]["horizons_min"])


def _clock(key) -> int:
    """Minutes after midnight Central of an ``HH:MM`` setting."""
    raw = _range().get(key, DEFAULTS["range"][key])
    try:
        hh, mm = str(raw).split(":")
        value = int(hh) * 60 + int(mm)
        if 0 <= value < 24 * 60 and value % 5 == 0:
            return value
    except ValueError:
        pass
    hh, mm = DEFAULTS["range"][key].split(":")
    return int(hh) * 60 + int(mm)


def range_first() -> int:
    return _clock("first")


def range_last() -> int:
    """At least ``range_first``."""
    value, first = _clock("last"), range_first()
    return value if value >= first else first


def range_step_min() -> int:
    return _range_number("step_min", minimum=5, maximum=120, integer=True)


def range_min_train_days() -> int:
    return _range_number("min_train_days", minimum=10, maximum=500, integer=True)


def range_min_days() -> int:
    return _range_number("min_days", minimum=1, maximum=500, integer=True)


def range_ridge() -> float:
    return _range_number("ridge", minimum=0.0, maximum=1e6)


def range_floor() -> float:
    return _range_number("floor", minimum=1e-12, maximum=1e-3)


def range_volume_sessions() -> int:
    return _range_number("volume_sessions", minimum=5, maximum=120, integer=True)


# ── [range.live]: the forecast made during the session (range_live) ─────────
def _range_live() -> dict:
    raw = _range().get("live")
    return raw if isinstance(raw, dict) else {}


def range_live_enabled() -> bool:
    """Off when the whole range forecast is off."""
    raw = _range_live().get("enabled")
    on = raw if isinstance(raw, bool) else DEFAULTS["range"]["live"]["enabled"]
    return on and range_enabled()


def range_live_max_lag_min() -> int:
    """The oldest the newest closed bar may be, in minutes, for a forecast."""
    default = DEFAULTS["range"]["live"]["max_lag_min"]
    raw = _range_live().get("max_lag_min", default)
    if isinstance(raw, bool) or not isinstance(raw, int) or not 5 <= raw <= 60:
        return default
    return raw


# ── [exit]: the exit chance (docs/plans/2026-11-14-exit-chance-design.md) ────
_TYPE_OK = re.compile(r"^[A-Z0-9_]{1,12}$")


def _exit() -> dict:
    cfg = load()
    raw = cfg.get("exit") if isinstance(cfg, dict) else None
    return raw if isinstance(raw, dict) else {}


def _table_number(table, key, *, minimum, maximum, integer=False):
    """``[table] key`` as a number in range, else the shipped default."""
    default = DEFAULTS[table][key]
    cfg = load()
    raw = cfg.get(table) if isinstance(cfg, dict) else None
    raw = raw.get(key, default) if isinstance(raw, dict) else default
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return default
    if integer and raw != int(raw):
        return default
    if not minimum <= raw <= maximum:
        return default
    return int(raw) if integer else float(raw)


def _exit_number(key, *, minimum, maximum, integer=False):
    return _table_number("exit", key, minimum=minimum, maximum=maximum, integer=integer)


def exit_enabled() -> bool:
    raw = _exit().get("enabled")
    return raw if isinstance(raw, bool) else DEFAULTS["exit"]["enabled"]


def exit_types() -> list:
    """Scanner types scored, in the file's order; a bad entry is dropped."""
    return _types(_exit().get("types"), DEFAULTS["exit"]["types"])


def _types(raw, default) -> list:
    if not isinstance(raw, list):
        return list(default)
    out = []
    for v in raw:
        if isinstance(v, str) and _TYPE_OK.match(v) and v not in out:
            out.append(v)
    return out or list(default)


def exit_thin_min() -> int:
    return _exit_number("thin_min", minimum=5, maximum=240, integer=True)


def exit_min_train_days() -> int:
    return _exit_number("min_train_days", minimum=5, maximum=120, integer=True)


def exit_min_days() -> int:
    return _exit_number("min_days", minimum=10, maximum=250, integer=True)


def exit_penalty() -> float:
    return _exit_number("penalty", minimum=1e-6, maximum=1e3)


def exit_buckets() -> list:
    """The P&L-fraction bucket edges of the distance baseline, sorted; a list
    holding anything but finite numbers (or empty, or over 12) is refused."""
    raw = _exit().get("buckets")
    ok = (isinstance(raw, list) and 1 <= len(raw) <= 12
          and all(isinstance(v, (int, float)) and not isinstance(v, bool)
                  and math.isfinite(v) for v in raw))
    if not ok:
        return list(DEFAULTS["exit"]["buckets"])
    return sorted({float(v) for v in raw})


# ── [replay] and [entry]: the shared label and the entry chance ─────────────
# (docs/plans/2026-12-26-trade-outcome-models-design.md)
def replay_target_frac() -> float:
    """The replay's profit line, a share of the credit."""
    return _table_number("replay", "target_frac", minimum=0.05, maximum=1.0)


def replay_stop_frac() -> float:
    """The replay's loss line, a multiple of the credit."""
    return _table_number("replay", "stop_frac", minimum=0.25, maximum=5.0)


def replay_first_mark_max_min() -> int:
    """The latest a trade's first mark may come after its entry, in minutes."""
    return _table_number("replay", "first_mark_max_min", minimum=5, maximum=1440,
                         integer=True)


def _entry() -> dict:
    cfg = load()
    raw = cfg.get("entry") if isinstance(cfg, dict) else None
    return raw if isinstance(raw, dict) else {}


def entry_enabled() -> bool:
    raw = _entry().get("enabled")
    return raw if isinstance(raw, bool) else DEFAULTS["entry"]["enabled"]


def entry_ideas() -> bool:
    """Score the trade ideas beside the scanner's signals."""
    raw = _entry().get("ideas")
    return raw if isinstance(raw, bool) else DEFAULTS["entry"]["ideas"]


def entry_types() -> list:
    return _types(_entry().get("types"), DEFAULTS["entry"]["types"])


def entry_idea_target_frac() -> float:
    """The share of an idea's own profit target that counts as a win."""
    return _table_number("entry", "idea_target_frac", minimum=0.1, maximum=1.0)


def entry_min_train_days() -> int:
    return _table_number("entry", "min_train_days", minimum=5, maximum=120, integer=True)


def entry_min_days() -> int:
    return _table_number("entry", "min_days", minimum=10, maximum=250, integer=True)


def entry_penalty() -> float:
    return _table_number("entry", "penalty", minimum=1e-6, maximum=1e3)


# ── [stated]: the stated chances and their correction ──
#    (docs/plans/2026-12-26-stated-chance-correction-design.md)
def stated_enabled() -> bool:
    cfg = load()
    raw = cfg.get("stated") if isinstance(cfg, dict) else None
    on = raw.get("enabled") if isinstance(raw, dict) else None
    return on if isinstance(on, bool) else DEFAULTS["stated"]["enabled"]


def stated_min_train_days() -> int:
    return _table_number("stated", "min_train_days", minimum=5, maximum=120, integer=True)


def stated_min_days() -> int:
    return _table_number("stated", "min_days", minimum=10, maximum=250, integer=True)


def stated_penalty() -> float:
    """How strongly the correction is held towards changing nothing."""
    return _table_number("stated", "penalty", minimum=1e-6, maximum=1e3)


# ── [alerts]: alert quality (docs/plans/2026-11-14-alert-quality-design.md) ──
# Every type a flow alert can have. ``gamma_flip`` is known but not scored by
# default: the gamma regime study has spoken for its sessions.
ALERT_TYPES = ("uoa", "big_delta", "hiro_surge", "hiro_flip", "crossover", "gamma_flip")


def _alerts() -> dict:
    cfg = load()
    raw = cfg.get("alerts") if isinstance(cfg, dict) else None
    return raw if isinstance(raw, dict) else {}


def _alerts_int(key, *, minimum, maximum):
    default = DEFAULTS["alerts"][key]
    raw = _alerts().get(key, default)
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or raw != int(raw):
        return default
    return int(raw) if minimum <= raw <= maximum else default


def alerts_enabled() -> bool:
    raw = _alerts().get("enabled")
    return raw if isinstance(raw, bool) else DEFAULTS["alerts"]["enabled"]


def alerts_types() -> list:
    """Alert types scored, in the file's order; an unknown entry is dropped."""
    raw = _alerts().get("types")
    if not isinstance(raw, list):
        return list(DEFAULTS["alerts"]["types"])
    out = []
    for v in raw:
        if isinstance(v, str) and v in ALERT_TYPES and v not in out:
            out.append(v)
    return out or list(DEFAULTS["alerts"]["types"])


def alerts_horizon_min() -> int:
    return _alerts_int("horizon_min", minimum=5, maximum=120)


def alerts_history_sessions() -> int:
    return _alerts_int("history_sessions", minimum=5, maximum=60)


def alerts_min_history() -> int:
    """Earlier sessions a slot needs before it has a usual range; never more
    than ``alerts_history_sessions``."""
    history = alerts_history_sessions()
    value = _alerts_int("min_history", minimum=3, maximum=60)
    if value > history:
        value = DEFAULTS["alerts"]["min_history"]
    return min(value, history)


def alerts_min_days() -> int:
    return _alerts_int("min_days", minimum=5, maximum=250)


__all__ = ["DEFAULTS", "load", "reset_cache", "enabled", "min_days", "recent_sessions",
           "min_reference_sessions", "psi_moved", "psi_shifted", "bootstrap_draws",
           "drift_permutations", "drift_p", "range_enabled", "range_symbols",
           "range_volume_from", "range_horizons", "range_first", "range_last",
           "range_step_min", "range_min_train_days", "range_min_days", "range_ridge",
           "range_floor", "range_volume_sessions", "exit_enabled", "exit_types",
           "exit_thin_min", "exit_min_train_days", "exit_min_days", "exit_penalty",
           "exit_buckets", "ALERT_TYPES", "alerts_enabled", "alerts_types",
           "alerts_horizon_min", "alerts_history_sessions", "alerts_min_history",
           "alerts_min_days", "replay_target_frac", "replay_stop_frac",
           "replay_first_mark_max_min",
           "entry_enabled", "entry_types", "entry_ideas", "entry_idea_target_frac",
           "entry_min_train_days", "entry_min_days", "entry_penalty",
           "stated_enabled", "stated_min_train_days", "stated_min_days", "stated_penalty"]
