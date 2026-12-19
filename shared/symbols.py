"""The traded symbol universe, from ``config/symbols.toml``.

The same lists lived as **four separate literals** across all three tiers:

* ``options-scanner/gex_collector.py``   - what the 1-min GEX collector polls
* ``services/options_svc/net_premium.py`` - the Net Prem display groups + BIG10
* ``services/market_svc/symbols.py``      - the BIG10 basket again
* ``webgui/pages/options/gamma.py``       - a byte-copy of the display groups,
  because Tier 1 may not import ``services.*``

Tests pinned them equal to each other, so drift was caught - but adding one
ticker still meant editing four files, and the webgui copy carried a comment
explaining that it was a copy. A config file genuinely deduplicates this rather
than relocating it: **the Tier-1 rule bans Python imports of `services.*`, not
reading a file**, and ``theme.toml`` is the standing precedent for Tier 1 reading
config directly.

⚠ Adding to ``[collection]`` costs real Schwab API budget - see the header
comment in the TOML for the arithmetic.

Missing file / bad TOML / missing key -> the built-in defaults, never a raise.
"""
import re

from repo_paths import SYMBOLS_TOML
from shared.config_toml import toml_loader

DEFAULTS = {
    "collection": {
        "base": ["$SPX", "$VIX", "SPY", "QQQ", "$NDX"],
        "broad": ["IWM", "DIA"],
        "sectors": ["XLB", "XLC", "XLE", "XLF", "XLI", "XLK",
                    "XLP", "XLRE", "XLU", "XLV", "XLY"],
        "megacaps": ["NVDA", "MSFT", "GOOGL", "AMZN", "META",
                     "AAPL", "TSLA", "AVGO", "PLTR", "AMD"],
    },
    "baskets": {
        "big10": ["NVDA", "MSFT", "GOOGL", "AMZN", "META",
                  "AAPL", "TSLA", "AVGO", "PLTR", "AMD"],
    },
    "netprem_groups": [
        {"key": "indices", "label": "Indices & Broad",
         "symbols": ["$SPX", "$NDX", "BIG10", "SPY", "QQQ", "IWM", "DIA"]},
        {"key": "sectors", "label": "SPDR Sectors",
         "symbols": ["XLB", "XLC", "XLE", "XLF", "XLI", "XLK",
                     "XLP", "XLRE", "XLU", "XLV", "XLY"]},
        {"key": "megacaps", "label": "Mega-caps",
         "symbols": ["NVDA", "AVGO", "AAPL", "META", "MSFT",
                     "TSLA", "PLTR", "AMZN", "GOOGL", "AMD"]},
    ],
    "futures": {
        "roll_days_before_expiry": 8,
        "gamma_symbols": ["/ES", "/NQ"],
    },
    "indices": {
        "schwab_indices": ["$SPX", "$NDX", "$RUT", "$DJI", "$OEX",
                           "$VIX", "$VXN", "$VIX1D", "$VIX9D", "$VIX3M",
                           "$SKEW", "$DXY"],
    },
}

# The widest roll offset the loader accepts. The Settings editor's upper bound
# in webgui/config_schema.py is a second copy (that module imports nothing), so
# test_config_schema pins the two equal. A month is already far past any real
# roll; the cap is what keeps a typo from skipping a whole contract.
FUTURES_ROLL_DAYS_MAX = 30

load, reset_cache = toml_loader(SYMBOLS_TOML, DEFAULTS, label="symbols.toml")


def _list(section, key):
    sec = load().get(section)
    val = sec.get(key) if isinstance(sec, dict) else None
    if not isinstance(val, list) or not all(isinstance(s, str) for s in val):
        val = DEFAULTS[section][key]
    return list(val)


def collection_base() -> list:
    """The GEX collector's poll list, in the documented order: indices first,
    then the broad ETFs, sectors and mega-caps added for the Net Prem view.

    De-duplicated while PRESERVING order - a symbol repeated across two sections
    would otherwise be fetched twice every minute.
    """
    out, seen = [], set()
    for key in ("base", "broad", "sectors", "megacaps"):
        for sym in _list("collection", key):
            if sym not in seen:
                seen.add(sym)
                out.append(sym)
    return out


def big10() -> tuple:
    """The BIG10 basket, as a tuple (both consumers index and compare it)."""
    return tuple(_list("baskets", "big10"))


def netprem_groups() -> tuple:
    """The Net Prem display groups: ``({"key","label","symbols": tuple}, ...)``.

    Returned in the nested-tuple shape both the service and the page already use,
    so neither consumer changes shape. A malformed group is dropped rather than
    breaking the subtab.
    """
    raw = load().get("netprem_groups")
    if not isinstance(raw, list):
        raw = DEFAULTS["netprem_groups"]
    out = []
    for g in raw:
        try:
            out.append({"key": str(g["key"]), "label": str(g["label"]),
                        "symbols": tuple(str(s) for s in g["symbols"])})
        except Exception:
            continue
    if not out:
        out = [{"key": g["key"], "label": g["label"],
                "symbols": tuple(g["symbols"])} for g in DEFAULTS["netprem_groups"]]
    return tuple(out)


def futures_roll_days() -> int:
    """Days before a futures contract's expiry that the Macro Board's /ES and
    /NQ tiles (and the NQ/ES HUD) switch to the next one. See shared/futures.py.

    A whole number from 0 to ``FUTURES_ROLL_DAYS_MAX``; anything else - text, a
    decimal, a negative, ``true`` - is the shipped default. ``bool`` is refused
    by name because it is an ``int`` in Python and would read as a 1-day roll.
    """
    default = DEFAULTS["futures"]["roll_days_before_expiry"]
    sec = load().get("futures")
    val = sec.get("roll_days_before_expiry") if isinstance(sec, dict) else None
    if isinstance(val, bool) or not isinstance(val, int):
        return default
    return val if 0 <= val <= FUTURES_ROLL_DAYS_MAX else default


def futures_gamma_symbols() -> tuple:
    """The futures whose options the gamma pages may show (``/ES``, ``/NQ``).

    The ONE list a typed ``/ES`` is checked against (``clean_symbol``). Each
    entry must be a slash and one to three capital letters; a list with
    anything else, an empty list, or a non-list is the shipped default.
    """
    default = tuple(DEFAULTS["futures"]["gamma_symbols"])
    sec = load().get("futures")
    val = sec.get("gamma_symbols") if isinstance(sec, dict) else None
    if (not isinstance(val, list) or not val
            or not all(isinstance(s, str) and _FUTURE_RE.fullmatch(s) for s in val)):
        return default
    return tuple(val)


# One ticker allow-list for every tier that accepts a typed symbol. A leading
# letter or ``$``, then up to seven letters, digits, ``$`` or ``.`` - measured
# 2026-09-18 against every symbol the app handles: plain equities, ``BRK.B``,
# the ``$``-indices including ``$VIX1D`` / ``$VIX9D`` / ``$VIX3M``, and the two
# 8-character extremes ``$SPXA50R`` and ``$NYHGH.X``. A leading ``.`` is refused,
# so ``.`` and ``..`` cannot pass; ``/`` is refused, which also excludes the
# futures roots (``/ES``) - Schwab serves no futures chains, so a dossier for
# one could never be built. The two futures the gamma pages show are the one
# exception, and not through this pattern: ``clean_symbol(futures=True)`` returns
# a member of ``futures_gamma_symbols()`` and nothing else that starts with a slash.
SYMBOL_RE = re.compile(r"[A-Z$][A-Z0-9$.]{0,7}")
_FUTURE_RE = re.compile(r"/[A-Z]{1,3}")


def clean_symbol(raw, *, futures=False):
    """Normalise a user-supplied ticker, or ``None``.

    ⚠ The result is interpolated into a Redis KEY NAME (the dossier cache key).
    webgui/main.py records the Gamma page deliberately refusing a ``symbol``
    query parameter because it had "no allow-list behind it"; this IS that
    allow-list, shared by the page and the service so the two ends cannot
    accept different tickers. ``futures=True`` lets a member of
    ``futures_gamma_symbols()`` through; the default refuses every slash.
    """
    cleaned = str(raw or "").strip().upper()
    if cleaned.startswith("/"):
        # Only a caller that asks (the gamma path) may take a listed future;
        # every other writer and page refuses a slash, as before.
        return cleaned if futures and cleaned in futures_gamma_symbols() else None
    # A typed plain index name ("SPX") is the index Schwab calls "$SPX": the
    # screens show it without the dollar sign, so a reader types it that way.
    return schwab_symbol(cleaned) if SYMBOL_RE.fullmatch(cleaned) else None


_INDEX_RE = re.compile(r"\$[A-Z][A-Z0-9]{0,6}")


def schwab_indices() -> frozenset:
    """The indices Schwab names with a leading ``$`` that a typed plain name is
    mapped to (``[indices] schwab_indices``). Each entry must be ``$`` and one to
    seven capitals or digits; a bad list is the shipped default."""
    default = frozenset(DEFAULTS["indices"]["schwab_indices"])
    sec = load().get("indices")
    val = sec.get("schwab_indices") if isinstance(sec, dict) else None
    if (not isinstance(val, list) or not val
            or not all(isinstance(s, str) and _INDEX_RE.fullmatch(s) for s in val)):
        return default
    return frozenset(val)


def schwab_symbol(sym):
    """The symbol as Schwab names it: a plain index name gains its ``$``
    (``SPX`` -> ``$SPX``); everything else, a future's slash included, is
    returned as given. The back end's half of the display rule
    (``display_symbol``): screens show ``SPX``, Schwab is asked for ``$SPX``."""
    if not isinstance(sym, str):
        return sym
    s = sym.strip().upper()
    if s and not s.startswith(("$", "/")) and f"${s}" in schwab_indices():
        return f"${s}"
    return sym


def display_symbol(sym):
    """A symbol as a reader sees it: an index without Schwab's ``$``
    (``$SPX`` -> ``SPX``); a future keeps its slash (``/ES``), so it is never
    read as a stock. The webgui applies the same rule to every screen's text
    (``webgui/symbol_display.py``); this is the one for Python-built strings."""
    if isinstance(sym, str) and len(sym) > 1 and sym[0] == "$" and sym[1].isalpha():
        return sym[1:]
    return sym
