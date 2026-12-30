"""The public Symbol page's report request, its keys, and its config.

A visitor on ``live.neuralstrike.co/ticker`` clicks Deep Dive or AI Query; the
public process asks trade_svc for that symbol's reports. ONE run builds both
(they are two renderings of one analysis), so there is one request and one
result per symbol. Both ends import this module, so the stream name, the command
shape and the keys cannot drift between the process that asks and the service
that answers. Design: docs/plans/2026-12-29-public-symbol-reports-design.md.

⚠ ``STREAM`` is also named in the live Redis ACL user's write selector
(``(%W~cmd:reports_public +xadd)``, docs/dev-prod-environments.md, step 4h).
Renaming it here without the ACL makes every public request fail with NOPERM.

On the Tier-1 allow-list beside ``shared.public_scan`` for the same reason: it
holds a validator and config, imports no engine, no bus and nothing that calls
Schwab. ``shared/tests/test_public_reports.py`` pins its import set.

Missing file / bad TOML / bad value -> the built-in defaults, never a raise.
"""
from repo_paths import REPORTS_PUBLIC_TOML
from shared.config_toml import toml_loader
from shared.symbols import clean_symbol

# ── the request ──────────────────────────────────────────────────────────────

STREAM = "cmd:reports_public"
COMMAND_TYPE = "public_report"

# The day's run count. Names no symbol anyone asked for.
STATUS_VIEW = "trade:reports_public_status"
STATUS_KEY = f"cache:{STATUS_VIEW}"


def result_view(symbol) -> str:
    """The cache VIEW holding one symbol's public reports. Never the owner's
    ``trade:deepdive`` / ``trade:deepdive_query``, which hold whatever the owner
    last asked for."""
    return f"trade:reports_pub:{symbol}"


def answer_view(symbol) -> str:
    """The cache VIEW holding how the last request for ``symbol`` ended. A page
    reads its own symbol's answer, never a map of everyone's."""
    return f"trade:reports_pub_answer:{symbol}"


def cache_key(view) -> str:
    return f"cache:{view}"


def request_command(raw_symbol):
    """The command dict for the reports on ``raw_symbol``, or ``None`` for a
    string ``shared.symbols.clean_symbol`` refuses: it becomes part of a Redis
    KEY NAME on the service side."""
    symbol = clean_symbol(raw_symbol)
    if symbol is None:
        return None
    return {"type": COMMAND_TYPE, "args": {"symbol": symbol}}


# How a request ended. "done" and "cached" carry reports; the rest are refusals.
READY = ("done", "cached")
OUTCOMES = READY + ("no_data", "budget", "expired", "invalid", "error")

OUTCOME_TEXT = {
    "done": "The report is ready.",
    "cached": "The report is ready.",
    "no_data": "No market data was found for this symbol. Check the ticker, or "
               "try again later.",
    "budget": "Today's public reports are used up. They reset tomorrow.",
    "expired": "The request waited too long in the queue. Please try again.",
    "invalid": "That is not a ticker.",
    "error": "The report could not be built. Please try again later.",
}


# ── the config ───────────────────────────────────────────────────────────────

DEFAULTS = {
    "limits": {
        # Reports younger than this are served instead of being built again.
        "result_ttl_min": 15,
        # A symbol that could not be read is not tried again for this long.
        "negative_ttl_min": 15,
        # A request older than this is dropped: it covers a replayed backlog and
        # a queue that has fallen behind.
        "max_wait_sec": 300,
        # Runs per CT day, all visitors together. A refusal costs nothing.
        "daily_budget": 150,
        # How long a symbol's reports stay readable. Visitors choose the
        # symbols, so every key must expire.
        "result_keep_min": 120,
    },
    "visitor": {
        # Clicks one visitor may make an hour, counted in the public process by
        # address and never stored.
        "reports_per_hour": 20,
    },
}

load, reset_cache = toml_loader(REPORTS_PUBLIC_TOML, DEFAULTS,
                                label="reports_public.toml")


def _num(section, key):
    """A whole number of at least 1, or the default. A bool is refused:
    ``True`` is an int and would read as 1."""
    default = DEFAULTS[section][key]
    raw = (load().get(section) or {}).get(key, default)
    if isinstance(raw, bool) or not isinstance(raw, int):
        return default
    return raw if raw >= 1 else default


def limits() -> dict:
    return {k: _num("limits", k) for k in DEFAULTS["limits"]}


def reports_per_hour() -> int:
    return _num("visitor", "reports_per_hour")
