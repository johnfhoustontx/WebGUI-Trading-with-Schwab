"""The proxy's local market-data store settings, from ``config/marketdata.toml``.

Read by three things that cannot import each other: ``schwab-proxy`` (the
store), ``options-scanner`` (the collector's tiers and the scan's wide fetch)
and ``services/options_svc``. Every accessor reads at CALL time, so a saved
override applies without a restart.

Missing file / bad TOML / missing key -> the built-in defaults, never a raise.
"""
import logging
import math

from repo_paths import MARKETDATA_TOML
from shared.config_toml import toml_loader

log = logging.getLogger(__name__)

MODES = ("off", "shadow", "on")
TODAY_BARS = ("ttl", "quote")

DEFAULTS = {
    "mode": "shadow",
    "chains": {
        "enabled": True,
        "max_age_sec": 45,
        "closed_max_age_sec": 1800,
        "max_entries": 400,
        "shadow_compare_max_age_sec": 120,
        "wide_refetch_max_days": 7,
    },
    "quotes": {"enabled": True, "max_age_sec": 5, "max_symbols": 5000},
    "bars": {
        "enabled": True,
        "today_bar": "ttl",
        "session_ttl_sec": 1740,
        "session_spread": True,
        "today_quote_max_age_sec": 120,
        "settle_min": 10,
        "max_entries": 4000,
    },
    "scan": {"wide_fetch": False, "wide_fetch_exclude": ["$SPX", "$NDX", "SPY", "QQQ"]},
    "collection": {"tail_interval_min": 1, "fresh_max_age_sec": 20,
                   "max_gamma_ratio": 10.0, "carry_slack_sec": 30,
                   "cap_refetch_max": 8, "empty_retry_min": 60,
                   "traded_premium": False, "traded_premium_late_sec": 90,
                   "start_sec": 15, "mark_every_min": 5, "mark_start_sec": 20,
                   "refused_carry": True},
    # The proxy's request gate (schwab-proxy/rate_gate.py): how many requests
    # the one-minute collection poll may send ahead of a waiting ordinary one
    # before an ordinary one goes. 0 = no lane, arrival order.
    "limiter": {"priority_run": 4},
    # The proxy's retries (audit API-06): one attempt's timeout, and the longest
    # deadline a caller's X-Deadline-Sec header may set.
    "retry": {"attempt_timeout_sec": 30.0, "max_client_deadline_sec": 300.0,
              "rate_limited_retries": 1, "rate_limited_wait_sec": 5.0},
    # The proxy's paper-trade tracker: the longest wait before it retries a
    # trade it could not start tracking.
    "tracker": {"retry_max_sec": 1800, "fetch_retry_max_sec": 300},
    # The proxy's access log (schwab-proxy/access_log_filter.py): off keeps
    # only the requests that did not succeed (a 429, a 401, a 5xx).
    "access_log": {"successes": False},
}

# The most each store AGE limit may be, whatever the file says. Only a caller's
# own ``maxAge`` used to be capped; these are the limits every caller that
# sends none gets, and one Settings edit could set them to hours (audit AC-104).
# Code, not config: a ceiling the same edit can raise is not a ceiling.
AGE_CEILINGS = {
    "chains": {"max_age_sec": 300, "closed_max_age_sec": 3600,
               "shadow_compare_max_age_sec": 300},
    "quotes": {"max_age_sec": 60},
    "bars": {"today_quote_max_age_sec": 600},
}
_CLAMP_WARNED = set()

load, reset_cache = toml_loader(MARKETDATA_TOML, DEFAULTS, label="marketdata.toml")


def mode() -> str:
    """``off`` / ``shadow`` / ``on``. Anything else is ``off``: a typo in this
    file must never switch local answers on."""
    m = load().get("mode")
    return m if isinstance(m, str) and m in MODES else "off"


def _usable(value, default):
    """``value`` if it is the same kind of thing as ``default`` and usable."""
    if isinstance(default, bool):
        return value if isinstance(value, bool) else default
    if isinstance(default, (int, float)):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return default
        try:
            finite = math.isfinite(value)
        except OverflowError:       # an int too large to be a float
            return default
        return value if finite and value >= 0 else default
    if isinstance(default, list):
        return value if isinstance(value, list) else default
    if isinstance(default, str):
        return value if isinstance(value, str) else default
    return value


def section(name: str) -> dict:
    """One table of the file with every value checked against its default's
    type. A table an override replaced with a scalar reads as the defaults,
    except a store's ``enabled``, which is always :func:`store_on`'s answer so
    the two readers of one switch cannot disagree."""
    base = DEFAULTS.get(name)
    if not isinstance(base, dict):
        return {}
    got = load().get(name)
    if not isinstance(got, dict):
        got = {}
    out = {k: _usable(got.get(k, d), d) for k, d in base.items()}
    for key, ceiling in AGE_CEILINGS.get(name, {}).items():
        if key in out and out[key] > ceiling:
            if (name, key, out[key]) not in _CLAMP_WARNED:
                _CLAMP_WARNED.add((name, key, out[key]))
                log.warning("marketdata.toml [%s] %s=%s is above its ceiling of "
                            "%s seconds; using %s", name, key, out[key], ceiling,
                            ceiling)
            out[key] = ceiling
    if "enabled" in base:
        out["enabled"] = store_on(name)
    return out


def store_on(name: str) -> bool:
    """Whether one store (``chains`` / ``quotes`` / ``bars``) is switched on.
    Must be literally ``true``: a hand-typed ``"false"`` is a truthy string."""
    base = DEFAULTS.get(name)
    if not isinstance(base, dict) or "enabled" not in base:
        return False
    got = load().get(name)
    return isinstance(got, dict) and got.get("enabled") is True


#: The options scheduler looks twice a minute, so a start second names one
#: start a minute only below this.
POLL_START_SEC_LIMIT = 30


def poll_start_sec() -> int:
    """The second of each minute the options scheduler's tick, and so the
    one-minute collection poll, starts on. A whole number from 0 to 29; anything
    else is the built-in value."""
    default = DEFAULTS["collection"]["start_sec"]
    v = section("collection")["start_sec"]
    if isinstance(v, float):
        if not v.is_integer():
            return default
        v = int(v)
    return v if 0 <= v < POLL_START_SEC_LIMIT else default


#: The most minutes apart the late-start marks may be: a mark every half hour.
POLL_MARK_EVERY_LIMIT = 30


def poll_mark() -> tuple:
    """``(every, second)``: on a minute that is a multiple of ``every`` (the
    5-minute marks, :00 :05 :10 ...) the options scheduler's first tick, and so
    the one-minute collection poll, starts on ``second`` instead of
    :func:`poll_start_sec`. Schwab refuses most chain requests in the first
    twenty seconds of those minutes, when everyone else's scheduled jobs land
    (measured 2026-11-15 to 2026-12-14). ``every`` 0 turns the marks off. An
    ``every`` outside 0 to 30, or a second outside 0 to 29, is its built-in
    value."""
    cfg = section("collection")
    every, second = cfg["mark_every_min"], cfg["mark_start_sec"]
    d_every = DEFAULTS["collection"]["mark_every_min"]
    d_second = DEFAULTS["collection"]["mark_start_sec"]
    every = _whole(every, d_every, POLL_MARK_EVERY_LIMIT + 1)
    second = _whole(second, d_second, POLL_START_SEC_LIMIT)
    return every, second


def _whole(v, default, limit):
    """``v`` as a whole number from 0 below ``limit``, else ``default``."""
    if isinstance(v, float):
        if not v.is_integer():
            return default
        v = int(v)
    return v if 0 <= v < limit else default


#: The most times the proxy tries a refused (429) request again, and the
#: longest wait it may take before one: past these a refusal is answered.
RATE_LIMITED_RETRIES_LIMIT = 3
RATE_LIMITED_WAIT_LIMIT = 30.0


def rate_limited_retry() -> tuple:
    """``(retries, wait_sec)``: how many times the proxy tries a market-data
    request Schwab refused with 429 again, and how long it waits first. 0
    retries answers the refusal at once, as before 2026-12-15. A count outside
    0 to 3, or a wait outside 0.5 to 30 seconds, is its built-in value."""
    cfg = section("retry")
    d_n = DEFAULTS["retry"]["rate_limited_retries"]
    d_w = DEFAULTS["retry"]["rate_limited_wait_sec"]
    n = _whole(cfg["rate_limited_retries"], d_n, RATE_LIMITED_RETRIES_LIMIT + 1)
    w = cfg["rate_limited_wait_sec"]
    w = float(w) if 0.5 <= w <= RATE_LIMITED_WAIT_LIMIT else d_w
    return n, w


def today_bar() -> str:
    """How today's daily bar is handled: one of :data:`TODAY_BARS`. Anything
    else is ``ttl``, the behaviour that needs no live quote."""
    v = section("bars")["today_bar"]
    return v if v in TODAY_BARS else "ttl"
