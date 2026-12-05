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
DEFAULTS = {"ticker": {"show": False}}

load, reset = toml_loader(PATH, DEFAULTS, label="live_site.toml")


def ticker_shown(cfg=None) -> bool:
    """Whether the market-summary ticker runs along the website's screens.
    Only a real ``true`` turns it on: a typo leaves it off."""
    cfg = load() if cfg is None else cfg
    section = cfg.get("ticker") if isinstance(cfg, dict) else None
    return isinstance(section, dict) and section.get("show") is True


def pins() -> dict:
    """The app settings this file pins on the website."""
    return {"ticker_enabled": ticker_shown()}
