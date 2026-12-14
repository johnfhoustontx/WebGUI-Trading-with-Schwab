"""What the overnight session has said about the day that followed it.

The measurement behind the overnight reading's hovers (``services/market_svc/
overnight.py``): does the night's direction carry into the session, and does a
wide night go before a wide day? It reads the same nights the same way the
service does, so the table and the word on the screen cannot use two definitions.

    set -a; . ./.env; set +a
    python tools/overnight_study.py

Run on the box where the proxy is up. READ-ONLY, about 25 market-data calls, off a
busy minute. Schwab serves about seven months of ``/ES`` 5-minute bars. Rerun it once
a few months of nights with overnight STOCK trading exist (it began 2026-12-06), and
then update ``MEASURED`` in ``webgui/pages/overnight_strip.py``.
"""
import argparse
import datetime as dt
import math
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from shared import market_calendar as mc  # noqa: E402
from shared import overnight_config as oc  # noqa: E402

CT = mc.CT
CHUNK_DAYS = 10
MAX_CHUNKS = 40
# A session with fewer than this share of its 5-minute bars has a hole in it.
MIN_BARS_SHARE = 0.9


def _engine():
    """The service's own module. Lazy: it builds the proxy session at import."""
    from services.market_svc import overnight
    return overnight


def fetch_all(now=None):
    """Every ``/ES`` 5-minute bar Schwab will serve, oldest first."""
    from services.market_svc import compute
    end, seen = now or dt.datetime.now(CT), {}
    for _ in range(MAX_CHUNKS):
        start = end - dt.timedelta(days=CHUNK_DAYS)
        fresh = [b for b in compute.fetch_window("/ES", start, end) or []
                 if b["datetime"] not in seen]
        if not fresh:
            break
        seen.update((b["datetime"], b) for b in fresh)
        end = start
        time.sleep(0.5)
    return [seen[k] for k in sorted(seen)]


def pair(bars, at):
    """One row a session: its night as read at ``at`` (a time), and its day. A night
    or a session with a hole is left out; a roll night has a range and no move."""
    ov, cfg = _engine(), oc.load()
    by_session = {}
    for b in bars:
        t = dt.datetime.fromtimestamp(b["datetime"] / 1000, CT)
        s = t.date()
        if not mc.is_trading_day(s) or t >= mc.regular_close_on(s):
            s = mc.next_trading_day(s)
        by_session.setdefault(s, []).append((t, b))
    out = []
    for s in sorted(by_session):
        prev = by_session.get(mc.prev_trading_day(s), [])
        opens, closes = mc.regular_open_on(s), mc.session_close_on(s)
        day = [b for t, b in by_session[s] if opens <= t < closes]
        if len(day) < MIN_BARS_SHARE * (closes - opens) / dt.timedelta(minutes=5):
            continue
        got = ov.night([b for _, b in prev + by_session[s]], s,
                       dt.datetime.combine(s, at, CT), cfg)
        if got is None or not got["whole"]:
            continue
        op = day[0]["open"]
        out.append({"session": s, "move": got["move_pct"], "night_range": got["range_pct"],
                    "day_range": (max(b["high"] for b in day) - min(b["low"] for b in day))
                    / op * 100,
                    "day_change": (day[-1]["close"] / op - 1) * 100})
    return out


def corr(x, y):
    n = len(x)
    a, b = sum(x) / n, sum(y) / n
    top = sum((p - a) * (q - b) for p, q in zip(x, y))
    return top / math.sqrt(sum((p - a) ** 2 for p in x) * sum((q - b) ** 2 for q in y))


def partial(x, y, held):
    """The correlation of x and y with ``held`` held equal."""
    a, b, c = corr(x, y), corr(x, held), corr(y, held)
    return (a - b * c) / math.sqrt((1 - b * b) * (1 - c * c))


def _median(values):
    v = sorted(values)
    return v[len(v) // 2]


def by_word(rows):
    """``{word: {nights, median_day_range, wider_than_usual}}``: each night ranked
    against the ones before it, as the service ranks it."""
    ov, cfg = _engine(), oc.load()
    back, got = cfg["range"]["nights"], {}
    for i in range(back, len(rows)):
        before, r = rows[i - back:i], rows[i]
        word = ov.range_word(r["night_range"], [p["night_range"] for p in before], cfg)
        usual = _median(p["day_range"] for p in before)
        got.setdefault(word, []).append((r["day_range"], r["day_range"] > usual))
    return {w: {"nights": len(v), "median_day_range": _median(d for d, _ in v),
                "wider_than_usual": sum(x for _, x in v) / len(v)} for w, v in got.items()}


def same_way(rows, min_move):
    """``(went the same way, nights)`` over nights that moved at least ``min_move``."""
    big = [r for r in rows if r["move"] is not None and abs(r["move"]) >= min_move]
    return sum(r["move"] * r["day_change"] > 0 for r in big), len(big)


def report(bars):
    for at in (dt.time(3, 0), dt.time(8, 25)):
        rows = pair(bars, at)
        n = len(rows)
        if n < 60:
            print(f"{at:%H:%M}: {n} sessions, too few to read")
            continue
        night, day = [r["night_range"] for r in rows], [r["day_range"] for r in rows]
        k, big = same_way(rows, 0.25)
        moved = [r for r in rows if r["move"] is not None]
        print(f"{at:%H:%M}  {n} sessions, {rows[0]['session']} to {rows[-1]['session']}; "
              f"chance alone is within +/-{1.96 / math.sqrt(n):.2f}")
        print(f"  direction against open to close: "
              f"{corr([r['move'] for r in moved], [r['day_change'] for r in moved]):+.2f}; "
              f"moves of 0.25% or more went the same way {k} of {big} ({k / big:.0%})")
        print(f"  range against the day's range:   {corr(night, day):+.2f}; with yesterday's "
              f"held equal {partial(night[1:], day[1:], day[:-1]):+.2f}")
        for word, t in by_word(rows).items():
            print(f"    {word:6} {t['nights']:3} nights, middle day {t['median_day_range']:.2f}%, "
                  f"wider than usual {t['wider_than_usual']:.0%}")


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__.split("\n")[0]).parse_args()
    report(fetch_all())
