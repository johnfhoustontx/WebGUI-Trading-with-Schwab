"""The real price bars behind a picture, from the proxy, with the dates they cover.

The label is worked out from the bars themselves, so a chart can only ever say
the period it shows.
"""
import datetime as _dt
import logging
from zoneinfo import ZoneInfo

import requests

from repo_paths import PROXY_URL
from shared.symbols import schwab_symbol

log = logging.getLogger(__name__)

_CT = ZoneInfo("America/Chicago")
_MINUTE = {"day": (2, 5), "week": (10, 30)}
_DAYS = {"month": 31, "3 months": 92, "6 months": 183}
MIN_BARS, MAX_BARS = 5, 60


def _day(t):
    return f"{t:%b} {t.day}"


def _query(symbol, period):
    if period in _MINUTE:
        days, step = _MINUTE[period]
        return {"symbol": symbol, "periodType": "day", "period": days, "frequencyType": "minute",
                "frequency": step, "needExtendedHoursData": "false"}
    if period == "year":
        return {"symbol": symbol, "periodType": "year", "period": 1, "frequencyType": "weekly", "frequency": 1}
    return {"symbol": symbol, "periodType": "year", "period": 1, "frequencyType": "daily", "frequency": 1}


def _merge(rows, most):
    """At most ``most`` candles, by joining neighbours."""
    k = -(-len(rows) // most)
    groups = [rows[i:i + k] for i in range(0, len(rows), k)]
    return [[g[0][0], max(r[1] for r in g), min(r[2] for r in g), g[-1][3]] for g in groups]


def shape(candles, period):
    """``{"rows", "label"}`` from raw candles, or None when there are too few. PURE."""
    rows = []
    for c in candles or []:
        try:
            o, h, l, z = (float(c[k]) for k in ("open", "high", "low", "close"))
            t = _dt.datetime.fromtimestamp(float(c["datetime"]) / 1000, _dt.timezone.utc).astimezone(_CT)
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if 0 < l <= min(o, z) and max(o, z) <= h < float("inf"):
            rows.append((t, [o, h, l, z]))
    rows.sort(key=lambda r: r[0])
    if not rows:
        return None
    last = rows[-1][0].date()
    if period == "day":
        rows = [r for r in rows if r[0].date() == last]
    elif period == "week":
        monday = last - _dt.timedelta(days=last.weekday())
        rows = [r for r in rows if r[0].date() >= monday]
    elif period in _DAYS:
        rows = [r for r in rows if (last - r[0].date()).days <= _DAYS[period]]
    if len(rows) < MIN_BARS:
        return None
    first = rows[0][0].date()
    label = _day(last) if first == last else f"{_day(first)} to {_day(last)}"
    if first.year != last.year:
        label = f"{first:%b %Y} to {last:%b %Y}"
    return {"rows": _merge([r[1] for r in rows], MAX_BARS), "label": label}


def fetch(symbol, period, *, session=requests):
    """``shape`` of the proxy's answer, or None. Never raises."""
    try:
        r = session.get(f"{PROXY_URL}/pricehistory", params=_query(schwab_symbol(symbol), period), timeout=20)
        r.raise_for_status()
        return shape((r.json() or {}).get("candles"), period)
    except Exception:  # noqa: BLE001 -- a picture without its price chart is still a picture
        log.warning("picture: no price bars for %s (%s)", symbol, period, exc_info=True)
        return None
