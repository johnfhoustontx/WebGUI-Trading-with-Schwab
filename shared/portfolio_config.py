"""The Portfolio page's settings, from ``config/portfolio.toml``.

Read by ``services/portfolio_svc/compute.py`` each time it fetches the
accounts, so a saved override applies at the next refresh without a restart.
Tier 1 does not read it: the order travels in ``cache:portfolio:positions``.

Missing file / bad TOML / missing key / unusable value -> the built-in default
for that key, never a raise.
"""
import math
import re

from repo_paths import PORTFOLIO_TOML
from shared.config_toml import toml_loader

DEFAULTS = {
    "refresh": {
        # Seconds between full re-reads of the positions from Schwab.
        "positions_sec": 120,     # in the regular session
        "offhours_sec": 3600,     # outside it
        # Seconds the account list (/accounts: each account's hash) is reused
        # before it is read again (audit API-07).
        "accounts_sec": 3600,
    },
    "holdings": {
        # Account names holding one of these as a whole word go last.
        "last": ["IRA"],
        # Two spreads that are one trade (a butterfly, an iron condor) are one row.
        "combine": True,
        # Days of fills read to rebuild each option contract's lots.
        "lots_lookback_days": 90,
    },
    "stop_alerts": {
        "enabled": True,
        # Accounts whose name holds one of these as a whole word are not watched.
        "skip": ["IRA"],
        # "schwab": the working stop order at Schwab.
        "stop": "schwab",
        # What a trade with no working stop order is judged against.
        "fallback": "thinkorswim",
        "near_pct": 20.0,
        "interval_sec": 5,
        "confirm_sec": 15,
        "orders_sec": 60,
        "orders_lookback_days": 60,
    },
    "progress": {
        "enabled": True,
        "near_target_pct": 80.0,
        "flat_pct": 10.0,
        "at_risk_pct": 50.0,
        "late_dte": 2,
        "notify": True,
        "notify_verdicts": ["Target reached", "Near target", "Behind", "At risk"],
        "notify_hold_sec": 60,
    },
    "rescue": {
        "enabled": True,
        # The Progress words whose Options row gets a Rescue button: every one,
        # because the button is also the chance thermometer.
        "verdicts": ["Target reached", "Near target", "On track", "Little change",
                     "Behind", "At risk", "Past its stop", "No price"],
    },
    "chances": {
        "enabled": True,
        # Seconds one trade's three chances are kept before they are worked out again.
        "refresh_sec": 30,
    },
    "review": {
        "enabled": True,
        # The Claude model one review asks (the current Sonnet; never Opus).
        "model": "claude-sonnet-5",
        # "claude_code": the subscription through the Claude Code CLI, falling
        # back to the API key per call; "api": the API key only.
        "engine": "claude_code",
        "max_picks": 3,
        "news_days": 3,
        "news_max": 5,
        # How many spread widths (or steps) a roll toward the price looks.
        "roll_steps": 2,
    },
    "digest": {
        "enabled": True,
        # Minutes after the session's open, and before its own close.
        "after_open_min": [30],
        "before_close_min": [30],
        "grace_min": 20,
    },
    "events": {
        "enabled": True,
        "notify": True,
        "earnings_days": 3,
        "dividend_days": 3,
        "assign_dte": 3,
        "assign_time_value": 0.10,
        "pin_pct": 0.5,
        "notify_hold_sec": 60,
        "price_max_age_sec": 900,
        "calendar_sec": 600,
        "calendar_max_age_days": 7,
        # Funds: they report no earnings, so "not known" would be noise.
        "no_earnings": ["SPY", "QQQ", "IWM", "DIA", "VOO", "VTI", "RSP", "MDY",
                        "XLB", "XLC", "XLE", "XLF", "XLI", "XLK", "XLP", "XLRE",
                        "XLU", "XLV", "XLY", "SMH", "SOXX", "XBI", "IBB", "KRE",
                        "XOP", "GDX", "SHLD", "XHB", "XRT", "IGV", "ARKK", "GLD", "SLV",
                        "USO", "UNG", "IBIT", "TLT", "IEF", "HYG", "LQD", "EEM",
                        "EFA", "FXI", "EWZ", "TQQQ", "SQQQ", "SOXL", "SOXS",
                        "UVXY", "VXX"],
    },
}
_EVENT_RANGES = {"earnings_days": (0, 60), "dividend_days": (0, 60), "assign_dte": (0, 60),
                 "assign_time_value": (0.0, 50.0), "pin_pct": (0.0, 10.0),
                 "notify_hold_sec": (0, 3600), "price_max_age_sec": (30, 86400),
                 "calendar_sec": (10, 86400), "calendar_max_age_days": (1, 60)}
#: The regular session is 390 minutes long.
_DIGEST_MAX_MIN = 390
_DIGEST_GRACE = (1, 120)
_PROGRESS_RANGES = {"near_target_pct": (1.0, 99.0), "flat_pct": (0.0, 50.0),
                    "at_risk_pct": (1.0, 99.0), "late_dte": (0, 60),
                    "notify_hold_sec": (0, 3600)}
#: The verdicts a push may be asked for ("No price" is no verdict).
NOTIFY_VERDICTS = ("Target reached", "Near target", "On track", "Little change",
                   "Behind", "At risk", "Past its stop")

#: The words a Rescue button may be asked for.
RESCUE_VERDICTS = NOTIFY_VERDICTS + ("No price",)
_CHANCES_REFRESH = (5, 3600)

#: The computed stops: "thinkorswim" follows the stop type the ThinkorSwim
#: paste order uses (config/tos_order.toml ``stop_type``).
COMPUTED_STOPS = ("thinkorswim", "fixed", "trailing")
#: Where the watched stop comes from: the working order at Schwab, or computed.
STOP_KINDS = ("schwab",) + COMPUTED_STOPS
#: What stands in for a trade with no working stop order ("schwab" only).
FALLBACKS = ("none",) + COMPUTED_STOPS
_STOP_RANGES = {"near_pct": (1.0, 90.0), "interval_sec": (2, 300),
                "confirm_sec": (0, 600), "orders_sec": (15, 900),
                "orders_lookback_days": (1, 365)}

#: How a review reaches Claude.
REVIEW_ENGINES = ("claude_code", "api")
_REVIEW_RANGES = {"max_picks": (1, 5), "news_days": (1, 14), "news_max": (0, 10),
                  "roll_steps": (1, 3)}

_REFRESH_RANGES = {"positions_sec": (30, 3600), "offhours_sec": (60, 86400),
                   "accounts_sec": (60, 86400)}

load_raw, reset_cache = toml_loader(PORTFOLIO_TOML, DEFAULTS, label="portfolio.toml")


def refresh() -> dict:
    """How often the positions are read again (``[refresh]``), validated one
    key at a time: a missing, mistyped or out-of-range value is that key's
    default."""
    base = DEFAULTS["refresh"]
    raw = load_raw().get("refresh")
    raw = raw if isinstance(raw, dict) else {}
    out = {}
    for key, (lo, hi) in _REFRESH_RANGES.items():
        v = raw.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)) \
                or not math.isfinite(v) or not lo <= v <= hi:
            v = base[key]
        out[key] = int(v)
    return out


def holdings_last() -> list[str]:
    """The words that send an account to the bottom of Holdings, cleaned: a
    list that is not a list is the default; an entry that is not a non-blank
    string is dropped. An empty list is a real answer (no account moves)."""
    section = load_raw().get("holdings")
    value = section.get("last") if isinstance(section, dict) else None
    return _words(value, DEFAULTS["holdings"]["last"])


def holdings_combine() -> bool:
    """Whether two spreads that are one trade are shown, and judged, as one
    (``[holdings] combine``). Anything but a true or false is the default."""
    section = load_raw().get("holdings")
    value = section.get("combine") if isinstance(section, dict) else None
    return value if isinstance(value, bool) else DEFAULTS["holdings"]["combine"]


def holdings_lots_lookback_days() -> int:
    """How many days of each account's fills are read to rebuild an option
    contract's lots (``[holdings] lots_lookback_days``, 1..365; anything else
    is the default). A contract opened before the window has no lots and is
    split between spreads by contract count."""
    section = load_raw().get("holdings")
    v = section.get("lots_lookback_days") if isinstance(section, dict) else None
    if isinstance(v, bool) or not isinstance(v, (int, float)) \
            or not math.isfinite(v) or not 1 <= v <= 365:
        return DEFAULTS["holdings"]["lots_lookback_days"]
    return int(v)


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


def _words(value, default) -> list[str]:
    if not isinstance(value, list):
        return list(default)
    return [w.strip() for w in value if isinstance(w, str) and w.strip()]


def stop_alerts() -> dict:
    """The stop monitor's settings (``[stop_alerts]``), validated one key at a
    time: a missing, mistyped or out-of-range value is that key's default."""
    base = DEFAULTS["stop_alerts"]
    raw = load_raw().get("stop_alerts")
    raw = raw if isinstance(raw, dict) else {}
    out = dict(base)
    if isinstance(raw.get("enabled"), bool):
        out["enabled"] = raw["enabled"]
    out["skip"] = _words(raw.get("skip"), base["skip"])
    kind = raw.get("stop")
    kind = kind.strip().lower() if isinstance(kind, str) else None
    out["stop"] = kind if kind in STOP_KINDS else base["stop"]
    fallback = raw.get("fallback")
    fallback = fallback.strip().lower() if isinstance(fallback, str) else None
    out["fallback"] = fallback if fallback in FALLBACKS else base["fallback"]
    for key, (lo, hi) in _STOP_RANGES.items():
        v = raw.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float))                 or not math.isfinite(v) or not lo <= v <= hi:
            v = base[key]
        out[key] = float(v) if key == "near_pct" else int(v)
    return out


def progress() -> dict:
    """The Trade progress table's settings (``[progress]``), validated one key
    at a time like :func:`stop_alerts`."""
    base = DEFAULTS["progress"]
    raw = load_raw().get("progress")
    raw = raw if isinstance(raw, dict) else {}
    out = dict(base)
    if isinstance(raw.get("enabled"), bool):
        out["enabled"] = raw["enabled"]
    for key, (lo, hi) in _PROGRESS_RANGES.items():
        v = raw.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)) \
                or not math.isfinite(v) or not lo <= v <= hi:
            v = base[key]
        out[key] = int(v) if key in ("late_dte", "notify_hold_sec") else float(v)
    if isinstance(raw.get("notify"), bool):
        out["notify"] = raw["notify"]
    wanted = raw.get("notify_verdicts")
    if isinstance(wanted, list):
        # Matched in any letter case, stored in the app's own spelling.
        by_name = {v.lower(): v for v in NOTIFY_VERDICTS}
        out["notify_verdicts"] = [by_name[w.strip().lower()] for w in wanted
                                  if isinstance(w, str) and w.strip().lower() in by_name]
    else:
        out["notify_verdicts"] = list(base["notify_verdicts"])
    return out


def rescue() -> dict:
    """The Rescue button on a Holdings option row (``[rescue]``): whether it
    is shown at all, and for which Progress words. A word that is not one of
    :data:`RESCUE_VERDICTS` is dropped; an empty list is a real answer (no
    button)."""
    base = DEFAULTS["rescue"]
    raw = load_raw().get("rescue")
    raw = raw if isinstance(raw, dict) else {}
    out = {"enabled": raw["enabled"] if isinstance(raw.get("enabled"), bool)
           else base["enabled"]}
    wanted = raw.get("verdicts")
    if isinstance(wanted, list):
        by_name = {v.lower(): v for v in RESCUE_VERDICTS}
        out["verdicts"] = [by_name[w.strip().lower()] for w in wanted
                           if isinstance(w, str) and w.strip().lower() in by_name]
    else:
        out["verdicts"] = list(base["verdicts"])
    return out


def chances() -> dict:
    """The chance thermometer on the Rescue button (``[chances]``): whether it
    is worked out, and how long each trade's reading is kept."""
    base = DEFAULTS["chances"]
    raw = load_raw().get("chances")
    raw = raw if isinstance(raw, dict) else {}
    v = raw.get("refresh_sec")
    lo, hi = _CHANCES_REFRESH
    return {"enabled": raw["enabled"] if isinstance(raw.get("enabled"), bool)
            else base["enabled"],
            "refresh_sec": v if type(v) is int and lo <= v <= hi else base["refresh_sec"]}


def review() -> dict:
    """The Review button on every Holdings option row (``[review]``), read by
    the portfolio service (whether rows carry ``review_spec``) and by the
    options service (the Claude call and the moves). One key at a time: a bad
    value is that key's default."""
    base = DEFAULTS["review"]
    raw = load_raw().get("review")
    raw = raw if isinstance(raw, dict) else {}
    out = {"enabled": raw["enabled"] if isinstance(raw.get("enabled"), bool)
           else base["enabled"]}
    model = raw.get("model")
    out["model"] = model.strip() if isinstance(model, str) and model.strip()         else base["model"]
    engine = raw.get("engine")
    out["engine"] = engine.strip().lower() if isinstance(engine, str)         and engine.strip().lower() in REVIEW_ENGINES else base["engine"]
    for key, (lo, hi) in _REVIEW_RANGES.items():
        v = raw.get(key)
        out[key] = v if type(v) is int and lo <= v <= hi else base[key]
    return out


def digest() -> dict:
    """The scheduled summary's settings (``[digest]``). A list that is not a
    list is the default; an entry that is not a whole number of minutes inside
    the session is dropped. An empty list is a real answer (no such summary)."""
    base = DEFAULTS["digest"]
    raw = load_raw().get("digest")
    raw = raw if isinstance(raw, dict) else {}
    out = {"enabled": raw["enabled"] if isinstance(raw.get("enabled"), bool)
           else base["enabled"]}
    for key in ("after_open_min", "before_close_min"):
        value = raw.get(key)
        out[key] = sorted({int(v) for v in value if type(v) in (int, float)
                           and 0 <= v <= _DIGEST_MAX_MIN and v == int(v)}) \
            if isinstance(value, list) else list(base[key])
    grace = raw.get("grace_min")
    lo, hi = _DIGEST_GRACE
    out["grace_min"] = grace if type(grace) is int and lo <= grace <= hi \
        else base["grace_min"]
    return out


def events() -> dict:
    """What is watched for coming up (``[events]``), validated one key at a
    time like :func:`stop_alerts`."""
    base = DEFAULTS["events"]
    raw = load_raw().get("events")
    raw = raw if isinstance(raw, dict) else {}
    out = {}
    for key in ("enabled", "notify"):
        out[key] = raw[key] if isinstance(raw.get(key), bool) else base[key]
    for key, (lo, hi) in _EVENT_RANGES.items():
        v = raw.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)) \
                or not math.isfinite(v) or not lo <= v <= hi:
            v = base[key]
        out[key] = float(v) if key in ("assign_time_value", "pin_pct") else int(v)
    out["no_earnings"] = [w.upper() for w in _words(raw.get("no_earnings"),
                                                    base["no_earnings"])]
    return out
