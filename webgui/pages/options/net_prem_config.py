"""``config/net_premium.toml``: the numbers behind Net Premium & Flow.

``value(section, key)`` returns the file's number when it is usable and in
range, else the built-in default. It never raises."""
from repo_paths import NET_PREMIUM_TOML
from shared.config_toml import toml_loader
from shared.numeric import finite

DEFAULTS = {
    "board": {"max_plotted": 11},
    "spotlight": {"window_min": 120, "margin_pts": 5.0},
    "side_change": {"settle_readings": 3, "skip_min": 15},
    "replay": {"play_sec": 14, "hold_sec": 20, "min_readings": 10},
    "alerts_headline": {"min_alerts": 10, "turn_points": 40, "lead_share": 60},
}
# (section, key) -> lowest and highest usable value.
BOUNDS = {
    ("board", "max_plotted"): (1, 30),
    ("spotlight", "window_min"): (5, 420),
    ("spotlight", "margin_pts"): (0, 100),
    ("side_change", "settle_readings"): (1, 30),
    ("side_change", "skip_min"): (0, 120),
    ("replay", "play_sec"): (4, 60),
    ("replay", "hold_sec"): (5, 120),
    ("replay", "min_readings"): (3, 120),
    ("alerts_headline", "min_alerts"): (2, 200),
    ("alerts_headline", "turn_points"): (5, 100),
    ("alerts_headline", "lead_share"): (51, 100),
}

load, reset_cache = toml_loader(NET_PREMIUM_TOML, DEFAULTS, label="net_premium.toml")


def value(section, key):
    """The configured number, of the default's own type (int or float)."""
    default = DEFAULTS[section][key]
    table = load().get(section)
    got = finite(table.get(key)) if isinstance(table, dict) else None
    lo, hi = BOUNDS[section, key]
    if got is None or not lo <= got <= hi:
        return default
    if isinstance(default, int):
        return int(got) if got == int(got) else default
    return got
