"""The weekly stock-call review: what each Blog call is, and how it is holding up.

``tools/weekly_stock_review.py`` runs this once a week. It is stateless: every
figure, today's and the ones for a week and a month ago, is computed from the
same daily bars, cut at the day in question. So there is no store to keep, and
"a week ago" is what this code would have said a week ago.

**The calls** are ``config/stock_calls.toml``: one ``[[call]]`` per stock a
post made a call on. Three kinds:

* ``buy``: own it from the post's date.
* ``avoid``: do not own it (also "underweight" and "wait" with no price named).
* ``wait``: do not buy here, buy at or under ``zone_high``. Until a session's
  low reaches ``zone_high`` the call is read as "avoid" from the post's price;
  from that session on it is read as "buy" from the lower of ``zone_high`` and
  that session's close (a stock that gapped far under the zone was not bought at
  the zone).

**Confidence is a score, not a measured probability.** Fourteen posts and three
months cannot calibrate one. It says how well the call is holding up today:
50 is neutral, and three terms move it, each signed by the call's direction
and each capped (``config/stock_review.toml [score]``):

* the return against SPY since the call's base date,
* the return against SPY over the last month,
* the price against its own moving average.

Pure: ``math``-free stdlib, ``shared.config_toml`` and ``repo_paths`` only.
"""
from __future__ import annotations

import datetime as dt

import repo_paths
from shared.config_toml import toml_loader

CONFIG_DIR = repo_paths.REPO_ROOT / "config"
REVIEW_TOML = CONFIG_DIR / "stock_review.toml"
CALLS_TOML = CONFIG_DIR / "stock_calls.toml"

KINDS = ("buy", "avoid", "wait")

DEFAULTS = {
    "score": {
        # Points each term can add or take, and the move that earns all of them.
        "since_points": 25.0, "since_cap_pct": 30.0,
        "month_points": 15.0, "month_cap_pct": 15.0,
        "trend_points": 10.0, "trend_cap_pct": 10.0,
        "trend_days": 50,
        # At or over `holding` the call reads Holding up; under `failing`, Not working.
        "holding": 65.0, "failing": 40.0,
    },
    "windows": {"week_sessions": 5, "month_sessions": 21},
    "fetch": {"benchmark": "SPY", "years": 2, "pause_sec": 0.4,
              "timeout_sec": 25, "min_priced_pct": 80.0},
}

load, reset_cache = toml_loader(REVIEW_TOML, DEFAULTS, label="stock_review.toml")
_load_calls, reset_calls_cache = toml_loader(CALLS_TOML, {"call": []},
                                             label="stock_calls.toml")


def _number(section: str, key: str, minimum: float):
    """A config number of the default's own type at or over ``minimum``, else
    the default. A bool is refused: ``True`` would read as 1."""
    default = DEFAULTS[section][key]
    table = load().get(section)
    raw = table.get(key, default) if isinstance(table, dict) else default
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or raw < minimum:
        return default
    return type(default)(raw)


def settings() -> dict:
    """The validated settings, flat."""
    s = {k: _number("score", k, 0) for k in DEFAULTS["score"]}
    for k in ("since_cap_pct", "month_cap_pct", "trend_cap_pct"):
        s[k] = _number("score", k, 0.1)
    s["trend_days"] = _number("score", "trend_days", 2)
    s["week_sessions"] = _number("windows", "week_sessions", 1)
    s["month_sessions"] = _number("windows", "month_sessions", 2)
    return s


def fetch_settings() -> dict:
    out = {k: _number("fetch", k, 0) for k in DEFAULTS["fetch"] if k != "benchmark"}
    out["years"] = _number("fetch", "years", 1)
    table = load().get("fetch")
    bench = table.get("benchmark") if isinstance(table, dict) else None
    out["benchmark"] = (bench.strip().upper() if isinstance(bench, str) and bench.strip()
                        else DEFAULTS["fetch"]["benchmark"])
    return out


def _day(v) -> dt.date | None:
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    try:
        return dt.date.fromisoformat(str(v))
    except ValueError:
        return None


def _positive(v) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not v > 0:
        return None
    return float(v)


def parse_calls(raw) -> list[dict]:
    """The usable calls, in file order. A row with no symbol, no date, an
    unknown kind, or a ``wait`` with no ``zone_high`` is dropped: a call that
    cannot be scored must not appear as a scored one."""
    out = []
    for row in raw if isinstance(raw, list) else []:
        if not isinstance(row, dict):
            continue
        symbol = str(row.get("symbol") or "").strip().upper()
        day = _day(row.get("date"))
        kind = str(row.get("kind") or "").strip().lower()
        zone_high = _positive(row.get("zone_high"))
        if not symbol or day is None or kind not in KINDS:
            continue
        if kind == "wait" and zone_high is None:
            continue
        out.append({"symbol": symbol, "date": day, "kind": kind,
                    "zone_high": zone_high if kind == "wait" else None,
                    "zone_low": _positive(row.get("zone_low")) if kind == "wait" else None,
                    "post": str(row.get("post") or "").strip(),
                    "slug": str(row.get("slug") or "").strip(),
                    "note": str(row.get("note") or "").strip()})
    return out


def calls() -> list[dict]:
    return parse_calls(_load_calls().get("call"))


# --- the arithmetic ---------------------------------------------------------
# A bar is (date, close, low), oldest first.

def cut(bars: list, asof: dt.date) -> list:
    """The bars on or before ``asof``."""
    return [b for b in bars if b[0] <= asof]


def _close_on(bars: list, day: dt.date) -> float | None:
    """The last close on or before ``day``."""
    hit = None
    for b in bars:
        if b[0] > day:
            break
        hit = b[1]
    return hit


def _clamp(x: float) -> float:
    return max(-1.0, min(1.0, x))


def base_of(call: dict, bars: list) -> dict | None:
    """Where the call is measured from: ``{date, price, direction, filled}``.

    ``None`` when there is no close on or before the call's date."""
    entry = _close_on(bars, call["date"])
    if entry is None:
        return None
    entry_day = max(b[0] for b in bars if b[0] <= call["date"])
    if call["kind"] == "buy":
        return {"date": entry_day, "price": entry, "direction": 1, "filled": None}
    if call["kind"] == "wait":
        for day, close, low in bars:
            if day > call["date"] and low <= call["zone_high"]:
                return {"date": day, "price": min(call["zone_high"], close),
                        "direction": 1, "filled": day}
    return {"date": entry_day, "price": entry, "direction": -1, "filled": None}


def score(call: dict, bars: list, bench: list, cfg: dict) -> dict | None:
    """The call's reading at the last bar of ``bars``, or ``None`` when it
    cannot be read there (no price, no benchmark, or the call is not yet made).

    ``bars`` and ``bench`` are already cut to the day being read."""
    if not bars or not bench or bars[-1][0] < call["date"]:
        return None
    base = base_of(call, bars)
    if base is None:
        return None
    last_day, price = bars[-1][0], bars[-1][1]
    bench_now, bench_base = _close_on(bench, last_day), _close_on(bench, base["date"])
    if not bench_now or not bench_base or not base["price"]:
        return None
    since = (price / base["price"] - 1) * 100
    bench_since = (bench_now / bench_base - 1) * 100

    held = sum(1 for b in bars if b[0] > base["date"])
    back = min(cfg["month_sessions"], held)
    month_rel = 0.0
    if back > 0 and len(bars) > back:
        then = bars[-1 - back]
        bench_then = _close_on(bench, then[0])
        if then[1] and bench_then:
            month_rel = ((price / then[1] - 1) - (bench_now / bench_then - 1)) * 100

    window = [b[1] for b in bars[-cfg["trend_days"]:]]
    trend = (price / (sum(window) / len(window)) - 1) * 100 if window else 0.0

    d = base["direction"]
    points = d * (cfg["since_points"] * _clamp((since - bench_since) / cfg["since_cap_pct"])
                  + cfg["month_points"] * _clamp(month_rel / cfg["month_cap_pct"])
                  + cfg["trend_points"] * _clamp(trend / cfg["trend_cap_pct"]))
    confidence = max(0.0, min(100.0, 50.0 + points))
    return {"day": last_day, "price": price, "base_date": base["date"],
            "base_price": base["price"], "direction": d, "filled": base["filled"],
            "since_pct": since, "vs_bench_pct": since - bench_since,
            "confidence": confidence, "band": band(confidence, cfg)}


def band(confidence: float, cfg: dict) -> str:
    if confidence >= cfg["holding"]:
        return "holding"
    return "mixed" if confidence >= cfg["failing"] else "failing"


def _change(bars: list, back: int) -> float | None:
    if len(bars) <= back or not bars[-1 - back][1]:
        return None
    return (bars[-1][1] / bars[-1 - back][1] - 1) * 100


def review(call_rows: list[dict], prices: dict, bench: list, cfg: dict) -> dict | None:
    """Every call read now, a week ago and a month ago.

    ``prices`` is ``{symbol: bars}``. Returns ``None`` with no benchmark bars.
    A call whose symbol has no bars is listed in ``unpriced``, never scored."""
    if not bench:
        return None
    today = bench[-1][0]
    week_day = bench[max(0, len(bench) - 1 - cfg["week_sessions"])][0]
    month_day = bench[max(0, len(bench) - 1 - cfg["month_sessions"])][0]
    rows, unpriced = [], []
    for call in call_rows:
        bars = cut(prices.get(call["symbol"]) or [], today)
        now = score(call, bars, bench, cfg)
        if now is None:
            unpriced.append(call)
            continue
        was = {}
        for key, day in (("week", week_day), ("month", month_day)):
            was[key] = score(call, cut(bars, day), cut(bench, day), cfg)
        rows.append({"call": call, "now": now,
                     "week": was["week"], "month": was["month"],
                     "week_pct": _change(bars, cfg["week_sessions"]),
                     "month_pct": _change(bars, cfg["month_sessions"]),
                     "new": call["date"] > week_day,
                     "filled_this_week": bool(now["filled"] and now["filled"] > week_day)})

    def mean(key):
        vals = [r[key]["confidence"] for r in rows if r[key]]
        return sum(vals) / len(vals) if vals else None

    return {"day": today, "week_day": week_day, "month_day": month_day,
            "rows": rows, "unpriced": unpriced,
            "mean": {k: mean(k) for k in ("now", "week", "month")},
            "bands": {b: sum(1 for r in rows if r["now"]["band"] == b)
                      for b in ("holding", "mixed", "failing")}}


def week_key(day: dt.date) -> str:
    year, week, _ = day.isocalendar()
    return f"{year}-W{week:02d}"
