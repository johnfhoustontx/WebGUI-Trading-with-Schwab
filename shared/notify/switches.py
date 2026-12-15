"""Per-category push-notification channel switches (config/notify.toml).

Settings -> General flips these by writing ``config/local/notify.toml``. They are
read at SEND time through the layered, mtime-cached ``toml_loader``, so a switch
applies on the next send with no service restart.

Enforced at the two routing chokepoints, ``channels.discord_target`` and
``channels.telegram_target``: a switched-off category resolves to no target, and
every sender already treats that as a no-op.

A missing or malformed value reads as the DEFAULT - ON for discord/telegram, OFF
for calendar - because a typo must never silently mute a feed, and must never
start writing to someone's calendar either.
"""
from repo_paths import APP_HOST, NOTIFY_TOML
from shared.config_toml import toml_loader

_DEFAULT_ON = ("discord", "telegram")
# lead_min 5: at 1 minute the popup never arrived (the device had not synced the
# event before its reminder was due); 4 worked on phone and browser (2026-09-28).
_CAL_DEFAULTS = {"calendar_id": "", "lead_min": 5, "duration_min": 5}
_CAL_FLOOR = {"lead_min": 0, "duration_min": 1}
# [site]: each posted trade idea is also written into deploy/site (the public
# site's home-page strip and ideas.html). keep_days counts POSTING days.
# refresh_min: how often each open idea's result is recomputed from the stock price.
# live_sec: how often an open idea's Paper Ledger P&L (live marks) is re-read into
# the site, and how often the page re-reads it; 0 = off.
_SITE_DEFAULTS = {"trade_ideas": True, "keep_days": 6, "refresh_min": 15, "live_sec": 30,
                  "new_glow_min": 10}
_SITE_RANGES = {"keep_days": (1, 30), "refresh_min": (5, 60), "live_sec": (0, 300),
                "new_glow_min": (0, 1440)}
# [system]: the server alerts (shared/notify/system_alert.py).
_SYSTEM_DEFAULTS = {"token_warn_hours": 48, "failure_repeat_hours": 6}
_SYSTEM_RANGES = {"token_warn_hours": (1, 168), "failure_repeat_hours": (1, 168)}
# [send]: a Telegram or Discord message refused with 429 or a 5xx is sent once
# more after the wait the service asks for, if that is no longer than this.
_SEND_DEFAULTS = {"retry_max_wait_sec": 5}
_SEND_RANGES = {"retry_max_wait_sec": (0, 30)}
# [signals]: a new scanner signal is posted as the trade idea's card (image = true)
# or as the older text message (false). A signal the card cannot draw goes as text.
_SIGNALS_DEFAULTS = {"image": True}
# [market_snapshot]: the caption's link to the Sentiment page. "" = the app's.
_SNAPSHOT_DEFAULTS = {"page_url": ""}
# [trade_idea]: the most a posted (or shadow) trade idea may lose per contract;
# an idea over it is swapped within the scan (services/options_svc/trade_idea.py
# pick_within_risk). 0 = off. Mirrors trade_idea.DEFAULT_MAX_RISK.
_TRADE_IDEA_DEFAULTS = {"max_risk": 1500.0}
_MAX_RISK_CEILING = 100000.0


def _make_loader(path):
    return toml_loader(path, {"channels": {}, "calendar": dict(_CAL_DEFAULTS),
                              "site": dict(_SITE_DEFAULTS),
                              "system": dict(_SYSTEM_DEFAULTS),
                              "send": dict(_SEND_DEFAULTS),
                              "signals": dict(_SIGNALS_DEFAULTS),
                              "market_snapshot": dict(_SNAPSHOT_DEFAULTS),
                              "trade_idea": dict(_TRADE_IDEA_DEFAULTS)},
                       label="notify.toml")


_load, reset = _make_loader(NOTIFY_TOML)


def enabled(category, channel) -> bool:
    """Is ``channel`` ("discord" | "telegram" | "calendar") on for ``category``?"""
    default = channel in _DEFAULT_ON
    try:
        row = _load().get("channels", {}).get(category)
        value = row.get(channel) if isinstance(row, dict) else None
    except Exception:  # noqa: BLE001 - a switch read must never break a send
        return default
    return value if isinstance(value, bool) else default


def calendar_settings() -> dict:
    """``{"calendar_id", "lead_min", "duration_min"}`` - bad values read as the
    defaults, one key at a time."""
    out = dict(_CAL_DEFAULTS)
    try:
        block = _load().get("calendar")
    except Exception:  # noqa: BLE001
        return out
    if not isinstance(block, dict):
        return out
    if isinstance(block.get("calendar_id"), str):
        out["calendar_id"] = block["calendar_id"].strip()
    for key, floor in _CAL_FLOOR.items():
        v = block.get(key)
        if isinstance(v, int) and not isinstance(v, bool) and v >= floor:
            out[key] = v
    return out


def system_settings() -> dict:
    """``{"token_warn_hours", "failure_repeat_hours"}`` for the server alerts.
    A value that is not a whole number inside its range reads as the default,
    one key at a time; never raises."""
    out = dict(_SYSTEM_DEFAULTS)
    try:
        block = _load().get("system")
    except Exception:  # noqa: BLE001
        return out
    if not isinstance(block, dict):
        return out
    for key, (lo, hi) in _SYSTEM_RANGES.items():
        v = block.get(key)
        if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi:
            out[key] = v
    return out


def send_settings() -> dict:
    """``{"retry_max_wait_sec"}``; a value that is not a whole number in its
    range reads as the default. Never raises."""
    out = dict(_SEND_DEFAULTS)
    try:
        block = _load().get("send")
    except Exception:  # noqa: BLE001
        return out
    if not isinstance(block, dict):
        return out
    for key, (lo, hi) in _SEND_RANGES.items():
        v = block.get(key)
        if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi:
            out[key] = v
    return out


def signals_settings() -> dict:
    """``{"image"}`` for the new-scanner-signal push. A value that is not a
    true/false reads as the default; never raises."""
    out = dict(_SIGNALS_DEFAULTS)
    try:
        block = _load().get("signals")
    except Exception:  # noqa: BLE001
        return out
    if isinstance(block, dict) and isinstance(block.get("image"), bool):
        out["image"] = block["image"]
    return out


def snapshot_page_url() -> str:
    """The Market Snapshot caption's link to the Sentiment page: the
    configured ``[market_snapshot] page_url`` when it is an https address,
    else the app's own page. Never raises."""
    default = f"https://{APP_HOST}/sentiment"
    try:
        block = _load().get("market_snapshot")
    except Exception:  # noqa: BLE001
        return default
    url = block.get("page_url") if isinstance(block, dict) else None
    if isinstance(url, str) and url.strip().startswith("https://") \
            and not any(c.isspace() for c in url.strip()):
        return url.strip()
    return default


def site_settings() -> dict:
    """``{"trade_ideas", "keep_days", "refresh_min", "live_sec", "new_glow_min"}`` for publishing trade ideas
    to the site. Bad values read as the defaults, one key at a time; never raises."""
    out = dict(_SITE_DEFAULTS)
    try:
        block = _load().get("site")
    except Exception:  # noqa: BLE001
        return out
    if not isinstance(block, dict):
        return out
    if isinstance(block.get("trade_ideas"), bool):
        out["trade_ideas"] = block["trade_ideas"]
    for key, (lo, hi) in _SITE_RANGES.items():
        v = block.get(key)
        if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi:
            out[key] = v
    return out


def trade_idea_settings() -> dict:
    """``{"max_risk"}``: the trade idea's risk cap in dollars per contract, 0 =
    off. A value that is not a number from 0 to 100,000 reads as the default;
    never raises. Read at run time, so a change applies from the next idea."""
    out = dict(_TRADE_IDEA_DEFAULTS)
    try:
        block = _load().get("trade_idea")
    except Exception:  # noqa: BLE001
        return out
    v = block.get("max_risk") if isinstance(block, dict) else None
    if isinstance(v, (int, float)) and not isinstance(v, bool) \
            and 0 <= v <= _MAX_RISK_CEILING:     # NaN fails both comparisons
        out["max_risk"] = float(v)
    return out
