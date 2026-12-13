"""``config/pattern_lab.toml``, and each pattern's own ``config/patterns/<name>.toml``.

``DEFAULTS`` mirrors the shipped shared file (a test pins it). A pattern's file has no
such copy: without it the pattern is refused, not run on values nobody chose. Read at
run time, so an edit needs no restart; a changed value is a new trial in the trial log,
because the log stores ``config_hash``.
"""
import hashlib
import json
import pathlib
import sys

_ROOT = str(pathlib.Path(__file__).resolve().parents[3])
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from repo_paths import PATTERN_LAB_TOML, PATTERN_SETTINGS_DIR    # noqa: E402
from shared.config_toml import read_layered, toml_loader        # noqa: E402

DEFAULTS = {
    "data": {"years": 5, "warmup_bars": 300, "min_bars": 300,
             "split_suspect_pct": 45.0, "index_symbol": "SPY"},
    "sealed": {"start": "2016-12-12", "end": "2021-12-11"},
    "regime": {"fast_ma": 50, "slow_ma": 200, "slope_lookback": 20,
               "vol_window": 20, "vol_ref_window": 252, "vol_hi_q": 0.80,
               "breadth_ma": 50, "breadth_min": 50.0, "confirm_days": 2,
               "allowed_long": ["trend_up_quiet", "trend_up_volatile"]},
    "trend": {"fast_ma": 50, "slow_ma": 200, "atr_period": 14, "rs_min": 0.0},
    "short": {"allowed": ["range", "trend_down"]},
    "entry": {"max_gap_atr": 1.0},
    "stop": {"mode": "atr", "atr_mult": 2.0},
    "target": {"mode": "r_multiple", "r_mult": 2.0},
    "time_limit_bars": {"trend_up_quiet": 20, "trend_up_volatile": 20,
                        "range": 10, "trend_down": 10},
    "flip": {"action": "hold", "tighten_atr": 1.5},
    "size": {"equity": 100000.0, "risk_pct": 0.5},
    "costs": {"commission_per_share": 0.0, "slippage_bps": 5.0,
              "breakout_entry_slippage_bps": 15.0},
    "control": {"draws": 200, "seed": 20261212, "nearest": 20, "min_matches": 5},
    "chance": {"shuffles": 10, "lucky_pass_pct": 8.0, "support_splits": 2000},
    "verdict": {"min_trades": 100, "control_percentile": 95.0},
}

_shared, reset = toml_loader(PATTERN_LAB_TOML, DEFAULTS, label="pattern_lab.toml")


def pattern_settings(table):
    """One pattern file's table of the same name; its ``[about]`` is for Settings only."""
    return read_layered(PATTERN_SETTINGS_DIR / f"{table}.toml")[table]


def _halves():
    from research.patterns import pairs                  # it reads this module
    return pairs.halves()


def load():
    """The shared settings with every pattern's table beside them."""
    return {**_shared(), **{t: pattern_settings(t) for t in {h.table for h in _halves().values()}}}


REPORT_TABLES = ("chance",)           # change what a report says, and no trade


def _plain(value):
    """45 and 45.0 are the same setting; True is not 1."""
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return float(value) if isinstance(value, int) and not isinstance(value, bool) else value


def config_hash(cfg, pattern=None) -> str:
    """A short digest of every value, whatever order the tables came in. With a
    ``pattern``, the other patterns' tables and the report's are left out, and ``[short]``
    unless it is sold short: adding one must not make an earlier result look like a run on
    other settings."""
    if pattern is not None:
        mine = _halves()[pattern]
        others = {h.table for h in _halves().values()} - {mine.table} | {*REPORT_TABLES}
        if mine.side > 0:
            others.add("short")
        cfg = {k: v for k, v in cfg.items() if k not in others}
    blob = json.dumps(_plain(cfg), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]
