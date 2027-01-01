"""``config/symbol_snapshot.toml``: the Symbol Snapshot page's tunables.

Read by the page and its data route (Tier 1), by trade_svc (the daily refresh
of the stored figures), by market_svc (which held symbols ride the quote
poll) and by options_svc (the stage's gamma terrain). Stdlib, ``shared.config_toml`` and ``repo_paths`` only: Tier 1 imports
it, and ``shared/tests/test_symbol_snapshot_config.py`` pins that set. Design:
docs/plans/2026-12-27-symbol-snapshot-design.md
"""
import datetime as dt
import re

from repo_paths import SYMBOL_SNAPSHOT_TOML
from shared.config_toml import toml_loader

DEFAULTS = {
    "scope": {"exclude": ["$VIX"]},
    "tiles": {"kinds": ["stock"]},
    "refresh": {"enabled": True, "at": "06:50", "retry_min": 15,
                "financials_after_days": 7},
    "performance": {"periods_days": [21, 63, 126, 252]},
    "board": {"poll_sec": 3, "signals_shown": 3, "alerts_shown": 3,
              "revenue_years": 5},
    "case": {"enabled": True, "at": "16:30", "model": "sonnet",
             "kinds": ["stock", "fund", "index"], "retries": 1,
             "line_chars": 70, "reason_chars": 110, "headlines": 6,
             "headline_hours": 72, "posts": 4, "post_hours": 48,
             "timeout_sec": 240, "pause_sec": 2,
             "plain_terms": ["S&P 500", "S&P 100", "Nasdaq-100", "Nasdaq 100",
                             "Russell 2000", "Russell 1000", "Dow 30",
                             "52-week", "10-K", "10-Q", "Q1", "Q2", "Q3", "Q4"]},
    "line": {"bar_min": 15, "premarket_from": "06:00", "publish_sec": 60,
             "fetch_batch": 4, "retry_min": 10},
    "logos": {"enabled": True, "px": 96, "pause_sec": 10,
              "sites": [
                       "IREN https://iren.com/favicon.ico",
                       "AAL https://www.aa.com/apple-touch-icon.png",
                       "CMG "
                       "https://www.chipotle.com/etc.clientlibs/cmgaemacs/clientlibs/clientlib-base/resources/apple-touch-icon-180x180.png",
                       "CRDO "
                       "https://credosemi.com/wp-content/uploads/cropped-credo-logo-no-tagline-rgb-1-180x180.png",
                       "AAOI https://ao-inc.com/apple-touch-icon.png",
                       "ASML https://www.asml.com/favicon.ico",
                       "AXTI https://www.axt.com/apple-icon.png",
                       "CEG https://www.constellationenergy.com/apple-touch-icon.png",
                       "APP https://github.com/AppLovin.png?size=200",
                       "ANT https://www.anthropic.com/images/icons/apple-touch-icon.png",
              ]},
    "earnings": {"refresh_per_day": 4, "pause_sec": 15, "record_quarters": 4},
    "terrain": {"enabled": True, "band_pct": 15, "bins": 61, "max_dte": 45,
                "keep_hours": 96, "smooth_bins": 2, "smooth_rows": 1},
}

# (section, key) -> (minimum, maximum) for every whole-number setting.
_INT_RANGES = {
    ("refresh", "retry_min"): (1, 1440),
    ("refresh", "financials_after_days"): (1, 365),
    ("board", "poll_sec"): (1, 3600),
    ("board", "signals_shown"): (0, 6),
    ("board", "alerts_shown"): (0, 6),
    ("board", "revenue_years"): (1, 10),
    ("case", "retries"): (0, 3),
    ("case", "line_chars"): (40, 240),
    ("case", "reason_chars"): (40, 300),
    ("case", "headlines"): (0, 20),
    ("case", "headline_hours"): (1, 720),
    ("case", "posts"): (0, 20),
    ("case", "post_hours"): (1, 720),
    ("case", "timeout_sec"): (30, 900),
    ("case", "pause_sec"): (0, 600),
    ("line", "bar_min"): (5, 30),
    ("line", "publish_sec"): (15, 3600),
    ("line", "fetch_batch"): (0, 20),
    ("line", "retry_min"): (1, 1440),
    ("logos", "px"): (32, 512),
    ("logos", "pause_sec"): (0, 120),
    ("earnings", "refresh_per_day"): (0, 20),
    ("earnings", "pause_sec"): (0, 120),
    ("earnings", "record_quarters"): (2, 8),
    ("terrain", "band_pct"): (5, 50),
    ("terrain", "bins"): (21, 121),
    ("terrain", "max_dte"): (7, 60),
    ("terrain", "keep_hours"): (1, 240),
    ("terrain", "smooth_bins"): (0, 6),
    ("terrain", "smooth_rows"): (0, 4),
}

load, reset_config = toml_loader(SYMBOL_SNAPSHOT_TOML, DEFAULTS,
                                 label="symbol_snapshot.toml")


def _table(raw, section):
    table = raw.get(section) if isinstance(raw, dict) else None
    return table if isinstance(table, dict) else {}


def _int(raw, section, key):
    default = DEFAULTS[section][key]
    value = _table(raw, section).get(key, default)
    lo, hi = _INT_RANGES[(section, key)]
    if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
        return default
    return value


def _bool(raw, section, key):
    value = _table(raw, section).get(key, DEFAULTS[section][key])
    return value if isinstance(value, bool) else DEFAULTS[section][key]


def _word(value, default):
    return value.strip() if isinstance(value, str) and value.strip() else default


def _hhmm(value, default):
    try:
        dt.datetime.strptime(value, "%H:%M")
    except (TypeError, ValueError):
        return default
    return value


def _symbols(value, default):
    if not isinstance(value, list) or not all(
            isinstance(s, str) and s.strip() for s in value):
        return list(default)
    return [s.strip().upper() for s in value]


# What a held symbol can be. trade_svc's symbol_profile._kind names them.
KINDS = ("stock", "fund", "index", "future")


def kind_by_name(symbol):
    """``"index"`` / ``"future"`` when the symbol's own name says so, else
    ``None``: a plain ticker may be a stock or a fund, and only the stored
    profile knows which."""
    text = str(symbol or "")
    return "index" if text.startswith("$") else "future" if text.startswith("/") else None


def _kinds(value, default):
    if (not isinstance(value, list) or not value or not all(
            isinstance(k, str) and k.strip().lower() in KINDS for k in value)):
        return list(default)
    out = []
    for k in value:
        if k.strip().lower() not in out:
            out.append(k.strip().lower())
    return out


def _periods(value, default):
    if (not isinstance(value, list) or not value or not all(
            isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= 2520
            for n in value)):
        return list(default)
    return list(value)


# The bar lengths Schwab serves that fit a session's half hours.
BAR_MINUTES = (5, 10, 15, 30)
_SITE = re.compile(r"([A-Z][A-Z.]{0,7}) (https://[^\s\"<>]+)")


def _sites(value, default) -> dict:
    """``{ticker: address}`` from ``"TICKER https://..."`` entries. One entry
    that is not that is left out; a value that is no list is the default."""
    if not isinstance(value, list):
        value = default
    found = (_SITE.fullmatch(v.strip()) for v in value if isinstance(v, str))
    return {m.group(1): m.group(2) for m in found if m}


def config() -> dict:
    """The whole file, validated: every value is of its default's type and
    inside its range, or it is the default. A fresh mapping on every call."""
    raw = load()
    out = {section: {} for section in DEFAULTS}
    for (section, key) in _INT_RANGES:
        out[section][key] = _int(raw, section, key)
    for section in ("refresh", "case", "logos", "terrain"):
        out[section]["enabled"] = _bool(raw, section, "enabled")
    if out["line"]["bar_min"] not in BAR_MINUTES:
        out["line"]["bar_min"] = DEFAULTS["line"]["bar_min"]
    out["line"]["premarket_from"] = _hhmm(
        _table(raw, "line").get("premarket_from"),
        DEFAULTS["line"]["premarket_from"])
    out["logos"]["sites"] = _sites(_table(raw, "logos").get("sites"),
                                   DEFAULTS["logos"]["sites"])
    case = _table(raw, "case")
    out["case"]["at"] = _hhmm(case.get("at"), DEFAULTS["case"]["at"])
    out["case"]["model"] = _word(case.get("model"), DEFAULTS["case"]["model"])
    out["case"]["kinds"] = _kinds(case.get("kinds", DEFAULTS["case"]["kinds"]),
                                  DEFAULTS["case"]["kinds"])
    terms = case.get("plain_terms", DEFAULTS["case"]["plain_terms"])
    out["case"]["plain_terms"] = (
        [t.strip() for t in terms]
        if isinstance(terms, list) and all(isinstance(t, str) and t.strip() for t in terms)
        else list(DEFAULTS["case"]["plain_terms"]))
    out["refresh"]["at"] = _hhmm(_table(raw, "refresh").get("at"),
                                 DEFAULTS["refresh"]["at"])
    out["tiles"]["kinds"] = _kinds(
        _table(raw, "tiles").get("kinds", DEFAULTS["tiles"]["kinds"]),
        DEFAULTS["tiles"]["kinds"])
    out["scope"]["exclude"] = _symbols(
        _table(raw, "scope").get("exclude", DEFAULTS["scope"]["exclude"]),
        DEFAULTS["scope"]["exclude"])
    out["performance"]["periods_days"] = _periods(
        _table(raw, "performance").get("periods_days",
                                       DEFAULTS["performance"]["periods_days"]),
        DEFAULTS["performance"]["periods_days"])
    return out


def held_from_matrix(matrix, exclude) -> list:
    """The held symbols: the options matrix's rows, in its order, without
    repeats and without ``exclude``. One rule for the three readers (trade_svc's
    refresh, market_svc's quote poll and the page), so none can hold a symbol
    the others do not. Empty when the matrix is absent or malformed."""
    rows = matrix.get("rows") if isinstance(matrix, dict) else None
    skip = set(exclude or ())
    out = []
    for row in rows if isinstance(rows, list) else []:
        sym = row.get("symbol") if isinstance(row, dict) else None
        if isinstance(sym, str) and sym and sym not in skip and sym not in out:
            out.append(sym)
    return out
