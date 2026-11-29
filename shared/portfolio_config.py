"""The Portfolio page's settings, from ``config/portfolio.toml``.

Read by ``services/portfolio_svc/compute.py`` each time it fetches the
accounts, so a saved override applies at the next refresh without a restart.
Tier 1 does not read it: the order travels in ``cache:portfolio:positions``.

Missing file / bad TOML / missing key / unusable value -> the built-in default
for that key, never a raise.
"""
import re

from repo_paths import PORTFOLIO_TOML
from shared.config_toml import toml_loader

DEFAULTS = {
    "holdings": {
        # Account names holding one of these as a whole word go last.
        "last": ["IRA"],
    },
}

load_raw, reset_cache = toml_loader(PORTFOLIO_TOML, DEFAULTS, label="portfolio.toml")


def holdings_last() -> list[str]:
    """The words that send an account to the bottom of Holdings, cleaned: a
    list that is not a list is the default; an entry that is not a non-blank
    string is dropped. An empty list is a real answer (no account moves)."""
    section = load_raw().get("holdings")
    value = section.get("last") if isinstance(section, dict) else None
    if not isinstance(value, list):
        return list(DEFAULTS["holdings"]["last"])
    return [w.strip() for w in value if isinstance(w, str) and w.strip()]


def goes_last(label, words) -> bool:
    """Whether an account named ``label`` holds one of ``words`` as a whole
    word, in any letter case."""
    if not isinstance(label, str):
        return False
    return any(re.search(rf"(?<!\w){re.escape(w)}(?!\w)", label, re.IGNORECASE)
               for w in words)


def order_accounts(accounts: list, words=None) -> list:
    """``accounts`` (``[{"label", ...}]``) with the ones :func:`goes_last`
    names moved after the others; each side keeps the order it came in."""
    words = holdings_last() if words is None else words
    return sorted(accounts, key=lambda a: goes_last(a.get("label"), words))
