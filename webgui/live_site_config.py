"""``config/live_site.toml``: the website's own defaults.

The website (``live_main``) freezes its settings when it starts
(``app_settings.freeze``), so a visitor can change nothing. ``pins()`` is what
this file adds to that frozen store, on top of ``live_screens.SETTINGS_PINS``.
The app's own settings never read it.

Stdlib + ``repo_paths`` + ``shared.config_toml``: nothing outside the Tier-1
allow-list.
"""
import pathlib

import repo_paths
from shared.config_toml import toml_loader

PATH = pathlib.Path(repo_paths.REPO_ROOT) / "config" / "live_site.toml"
DEFAULTS = {
    "ticker": {"show": False},
    "gamma": {"level_movement": False, "spot": "line", "gravity_well": True,
              "ridge_plot": True, "value": "net", "show": "level",
              "scale": "adaptive", "frame": "strike", "smooth": "medium",
              "contours": True},
}

# [gamma] key -> the app setting the Dealer Positioning page reads.
GAMMA_KEYS = {
    "level_movement": "gamma_level_tracks", "spot": "gamma_spot_style",
    "gravity_well": "gamma_well", "ridge_plot": "gamma_ridge",
    "value": "gamma_heat_value", "show": "gamma_heat_show",
    "scale": "gamma_heat_scale", "frame": "gamma_heat_frame",
    "smooth": "gamma_heat_smooth", "contours": "gamma_heat_contours",
}
# What each picker offers. Written here because no page module may be imported
# before the freeze; tests/test_live_site_config.py holds it to the page's own.
GAMMA_CHOICES = {
    "spot": ("line", "candle", "ohlc"),
    "value": ("net", "call", "put", "size"),
    "show": ("level", "open", "window"),
    "scale": ("locked", "adaptive", "share"),
    "frame": ("strike", "spot"),
    "smooth": ("off", "light", "medium", "strong"),
}

load, reset = toml_loader(PATH, DEFAULTS, label="live_site.toml")


def ticker_shown(cfg=None) -> bool:
    """Whether the market-summary ticker runs along the website's screens.
    Only a real ``true`` turns it on: a typo leaves it off."""
    cfg = load() if cfg is None else cfg
    section = cfg.get("ticker") if isinstance(cfg, dict) else None
    return isinstance(section, dict) and section.get("show") is True


def gamma_pins(cfg=None) -> dict:
    """How the website's Dealer Positioning page opens, as app settings. A
    missing or unusable value is the shipped one."""
    cfg = load() if cfg is None else cfg
    section = cfg.get("gamma") if isinstance(cfg, dict) else None
    section = section if isinstance(section, dict) else {}
    out = {}
    for key, setting in GAMMA_KEYS.items():
        value, shipped = section.get(key), DEFAULTS["gamma"][key]
        ok = (value in GAMMA_CHOICES[key] if key in GAMMA_CHOICES
              else isinstance(value, bool))
        out[setting] = value if ok else shipped
    return out


def pins() -> dict:
    """The app settings this file pins on the website."""
    return {"ticker_enabled": ticker_shown(), **gamma_pins()}
