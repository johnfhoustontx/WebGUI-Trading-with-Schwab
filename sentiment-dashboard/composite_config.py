"""The live composite's input checks, from ``config/sentiment.toml``.

* ``min_breadth_issues`` — fewest NYSE issues (advancing + declining) that
  count as a live advance / decline reading.
* ``vix_max_skew_min`` — how much older than $VIX's print a $VIX1D or $VIX9D
  print may be and still be paired with it.
* ``highs_lows_window`` — which window of the market service's new highs / lows
  view (``cache:market:new_highs``) breadth reads: ``52w``, ``13w`` or ``4w``.
* ``momentum_bands`` — how far the composite must have moved in three sessions
  to read as rising or falling, and as fast (``[momentum] flat`` / ``fast``).
* ``hold_after_close`` — whether the composite and the trend stop at the
  session's last reading once it has closed (``[after_close] hold``).

Missing file, bad TOML, or a missing or unusable value -> the built-in default,
never a raise. Read per call: the loader is mtime-cached, so an edit applies on
the next refresh with no restart.
"""
from repo_paths import SENTIMENT_TOML
from shared.config_toml import toml_loader

DEFAULTS = {
    "breadth": {"min_issues": 500, "highs_lows_window": "52w"},
    "vix": {"max_skew_min": 30},
    "after_close": {"hold": True},
    "momentum": {"flat": 0.5, "fast": 1.5},
}

# The windows ``services/market_svc/new_highs.py`` publishes (its ``WINDOWS``
# keys; pinned by shared/tests/test_cross_tier_mirrors.py).
HIGHS_LOWS_WINDOWS = ("52w", "13w", "4w")

load, reset_cache = toml_loader(SENTIMENT_TOML, DEFAULTS, label="sentiment.toml")


def _count(section, key):
    """``[section].key`` as a whole number >= 1, else the shipped default."""
    sec = load().get(section)
    raw = sec.get(key) if isinstance(sec, dict) else None
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 1:
        return DEFAULTS[section][key]
    return raw


def min_breadth_issues() -> int:
    return _count("breadth", "min_issues")


def vix_max_skew_min() -> int:
    return _count("vix", "max_skew_min")


def highs_lows_window() -> str:
    """``[breadth] highs_lows_window`` when it is a window the view carries."""
    sec = load().get("breadth")
    raw = sec.get("highs_lows_window") if isinstance(sec, dict) else None
    return raw if raw in HIGHS_LOWS_WINDOWS else DEFAULTS["breadth"]["highs_lows_window"]


def hold_after_close() -> bool:
    """``[after_close] hold``: a true / false value, else the shipped default."""
    sec = load().get("after_close")
    raw = sec.get("hold") if isinstance(sec, dict) else None
    return raw if isinstance(raw, bool) else DEFAULTS["after_close"]["hold"]


def momentum_bands():
    """``([momentum] flat, fast)`` in composite points: two positive numbers
    with ``fast`` above ``flat``, else the shipped pair."""
    sec = load().get("momentum")
    sec = sec if isinstance(sec, dict) else {}
    pair = []
    for key in ("flat", "fast"):
        raw = sec.get(key)
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raw = DEFAULTS["momentum"][key]
        pair.append(float(raw))
    flat, fast = pair
    if not (0 < flat < fast < float("inf")):
        return DEFAULTS["momentum"]["flat"], DEFAULTS["momentum"]["fast"]
    return flat, fast
