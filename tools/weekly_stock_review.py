"""Write the week's stock-call review, unattended.

A Saturday systemd timer runs this ([slots.stock_review]). It reads the Blog's
calls from ``config/stock_calls.toml``, asks the proxy for each stock's daily
bars, scores every call (``shared/stock_review.py``) as it stands now, a week
ago and a month ago, and writes one HTML document to
``webgui/data/stock_review/<YYYY-Www>/report.html``, which More -> Stock Calls
Review shows.

No Claude call and no store: every figure is arithmetic on the bars, and the
earlier readings are the same arithmetic on the bars cut at the earlier day.

Exit codes: 0 written, 1 nothing written (no calls, no benchmark bars, or too
few calls priced: a page of gaps would replace a real week's review).
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import pathlib
import sys
import time
from html import escape

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from repo_paths import PROXY_URL  # noqa: E402
from shared import stock_review  # noqa: E402

ARCHIVE_ROOT = _REPO_ROOT / "webgui" / "data" / "stock_review"
CALLER = "weekly_stock_review"
BLOG_URL = "https://neuralstrike.co/blog/"
KIND_WORDS = {"buy": "Buy", "avoid": "Avoid", "wait": "Wait for price"}
BAND_WORDS = {"holding": "Holding up", "mixed": "Mixed", "failing": "Not working"}


# --- prices -----------------------------------------------------------------
def _proxy_get(path, params, timeout):
    """One GET to the proxy on loopback -> its JSON, or None. Never raises."""
    import json
    import urllib.parse
    import urllib.request
    url = f"{PROXY_URL}{path}?{urllib.parse.urlencode(params)}"
    try:
        req = urllib.request.Request(url, headers={"X-Caller": CALLER})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception:  # noqa: BLE001 - a failed call is an unpriced symbol, counted by run().
        return None


def bars_of(payload) -> list:
    """Schwab's daily candles as ``(date, close, low)``, oldest first. A candle
    without a positive close is dropped. Daily candles are stamped early on
    their own session's UTC day, so the UTC date is the session."""
    out = []
    for c in (payload or {}).get("candles") or []:
        try:
            day = dt.datetime.fromtimestamp(c["datetime"] / 1000, dt.timezone.utc).date()
            close, low = float(c["close"]), float(c["low"])
        except (KeyError, TypeError, ValueError):
            continue
        if close > 0:
            out.append((day, close, low if low > 0 else close))
    return sorted(out)


def fetch(symbols, get, cfg, sleep=time.sleep) -> dict:
    prices = {}
    for sym in symbols:
        prices[sym] = bars_of(get("/pricehistory", {
            "symbol": sym, "periodType": "year", "period": cfg["years"],
            "frequencyType": "daily", "frequency": 1}, cfg["timeout_sec"]))
        sleep(cfg["pause_sec"])
    return prices


# --- the document -----------------------------------------------------------
_CSS = """
:root{--ground:#0c1020;--raised:#0f1428;--inset:#141a30;--hair:#1c2340;--text:#c7cee6;
--title:#eef1f6;--muted:#8891ab;--pos:#4dd6a0;--warn:#e6b45a;--neg:#f08183;--accent:#6b86ff}
*{box-sizing:border-box}
body{margin:0;background:var(--ground);color:var(--text);padding:24px;
font:400 15px/1.55 "IBM Plex Sans",system-ui,"Segoe UI",sans-serif}
main{max-width:1180px;margin:0 auto}
h1{color:var(--title);font-size:26px;margin:0 0 4px}
h2{color:var(--title);font-size:18px;margin:34px 0 8px;padding-top:16px;border-top:1px solid var(--hair)}
p{margin:0 0 12px} a{color:var(--accent)} .muted{color:var(--muted);font-size:13px}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px;margin:18px 0}
.stat{background:var(--raised);border:1px solid var(--hair);border-radius:8px;padding:12px 14px}
.stat b{display:block;color:var(--title);font:600 24px/1.1 ui-monospace,Consolas,monospace}
.stat span{color:var(--muted);font-size:12.5px}
.scroll{overflow-x:auto;border:1px solid var(--hair);border-radius:8px;background:var(--raised)}
table{width:100%;border-collapse:collapse;font-size:14px}
th{text-align:left;font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:var(--muted);
padding:9px 10px;background:var(--inset);border-bottom:1px solid var(--hair);white-space:nowrap}
td{padding:8px 10px;border-bottom:1px solid var(--hair);white-space:nowrap}
tr:last-child td{border-bottom:0}
.r{text-align:right;font-family:ui-monospace,Consolas,monospace}
.group td{background:var(--inset);color:var(--muted);font-size:12px;letter-spacing:.06em;text-transform:uppercase}
.pos{color:var(--pos)} .neg{color:var(--neg)} .warn{color:var(--warn)}
.tk{color:var(--title);font-weight:600}
.bar{display:inline-block;width:70px;height:7px;border-radius:4px;background:var(--inset);
vertical-align:middle;margin-right:8px;overflow:hidden}
.bar i{display:block;height:100%}
.holding i{background:var(--pos)} .mixed i{background:var(--warn)} .failing i{background:var(--neg)}
ul{margin:0 0 12px;padding-left:20px}
"""
_BAND_CLASS = {"holding": "pos", "mixed": "warn", "failing": "neg"}


def _pct(v, signed=True) -> str:
    if v is None:
        return "<span class='muted'>n/a</span>"
    cls = "pos" if v > 0 else "neg" if v < 0 else ""
    return f"<span class='{cls}'>{v:+.2f}%</span>" if signed else f"{v:.2f}%"


def _conf(reading) -> str:
    return "<span class='muted'>n/a</span>" if reading is None else f"{reading['confidence']:.0f}%"


def _delta(now, then) -> str:
    if then is None:
        return ""
    d = now["confidence"] - then["confidence"]
    if abs(d) < 0.5:
        return " <span class='muted'>(same)</span>"
    return f" <span class='{'pos' if d > 0 else 'neg'}'>({d:+.0f})</span>"


def _call_words(row) -> str:
    call, now = row["call"], row["now"]
    words = KIND_WORDS[call["kind"]]
    if call["kind"] == "wait":
        low = f"{call['zone_low']:.2f} to " if call["zone_low"] else "at or under "
        words += f" {low}{call['zone_high']:.2f}"
        words += (f", reached {now['filled']:%b %d}" if now["filled"] else ", not reached")
    return escape(words)


def _row(row) -> str:
    call, now = row["call"], row["now"]
    band = now["band"]
    new = " <span class='warn'>new</span>" if row["new"] else ""
    return (
        f"<tr><td><span class='tk'>{escape(call['symbol'])}</span>{new}</td>"
        f"<td>{_call_words(row)}</td>"
        f"<td class='r'>{now['price']:.2f}</td>"
        f"<td class='r'>{_pct(row['week_pct'])}</td>"
        f"<td class='r'>{_pct(row['month_pct'])}</td>"
        f"<td class='r'>{_pct(now['since_pct'])}</td>"
        f"<td class='r'>{_pct(now['vs_bench_pct'])}</td>"
        f"<td class='r'><span class='bar {band}'><i style='width:{now['confidence']:.0f}%'></i></span>"
        f"{now['confidence']:.0f}%</td>"
        f"<td class='r'>{_conf(row['week'])}{_delta(now, row['week'])}</td>"
        f"<td class='r'>{_conf(row['month'])}{_delta(now, row['month'])}</td>"
        f"<td class='{_BAND_CLASS[band]}'>{BAND_WORDS[band]}</td></tr>")


def _movers(rows) -> str:
    moved = sorted((r for r in rows if r["week"]),
                   key=lambda r: r["now"]["confidence"] - r["week"]["confidence"])
    items = []
    for label, pick in (("Lost the most confidence", moved[:5]),
                        ("Gained the most confidence", moved[::-1][:5])):
        names = ", ".join(
            f"{escape(r['call']['symbol'])} {KIND_WORDS[r['call']['kind']].lower()} ({r['now']['confidence'] - r['week']['confidence']:+.0f})"
            for r in pick
            if abs(r["now"]["confidence"] - r["week"]["confidence"]) >= 0.5)
        items.append(f"<li><b>{label} this week:</b> {names or 'none'}</li>")
    filled = ", ".join(escape(r["call"]["symbol"]) for r in rows if r["filled_this_week"])
    fresh = ", ".join(sorted({escape(r["call"]["symbol"]) for r in rows if r["new"]}))
    items.append(f"<li><b>Buy prices reached this week:</b> {filled or 'none'}</li>")
    items.append(f"<li><b>New calls this week:</b> {fresh or 'none'}</li>")
    return "<ul>" + "".join(items) + "</ul>"


def _mean(v) -> str:
    return "n/a" if v is None else f"{v:.0f}%"


def render(result: dict, cfg: dict, bench: str, written: dt.datetime) -> str:
    rows = result["rows"]
    groups: dict[str, list] = {}
    for r in rows:
        groups.setdefault(r["call"]["post"] or "Other", []).append(r)
    body = []
    for post, members in groups.items():
        slug = members[0]["call"]["slug"]
        title = (f"<a href='{BLOG_URL}{escape(slug)}/' target='_blank' rel='noopener noreferrer'>"
                 f"{escape(post)}</a>" if slug else escape(post))
        avg = sum(m["now"]["confidence"] for m in members) / len(members)
        body.append(f"<tr class='group'><td colspan='11'>{title} &middot; "
                    f"{members[0]['call']['date']:%b %d, %Y} &middot; "
                    f"average confidence {avg:.0f}%</td></tr>")
        body.extend(_row(m) for m in members)
    unpriced = ""
    if result["unpriced"]:
        names = ", ".join(sorted({escape(c["symbol"]) for c in result["unpriced"]}))
        unpriced = f"<p class='muted'>Not scored this week (no price history): {names}.</p>"
    m, b = result["mean"], result["bands"]
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Stock calls review, {stock_review.week_key(result['day'])}</title>
<style>{_CSS}</style></head><body><main>
<h1>Stock calls review</h1>
<p class="muted">Closes of {result['day']:%A, %B %d, %Y}. Compared with {result['week_day']:%b %d}
(a week ago) and {result['month_day']:%b %d} (a month ago). Written {written:%Y-%m-%d %H:%M} CT.</p>
<div class="stats">
<div class="stat"><b>{_mean(m['now'])}</b><span>Average confidence now</span></div>
<div class="stat"><b>{_mean(m['week'])}</b><span>A week ago</span></div>
<div class="stat"><b>{_mean(m['month'])}</b><span>A month ago</span></div>
<div class="stat"><b class="pos">{b['holding']}</b><span>Calls holding up</span></div>
<div class="stat"><b class="warn">{b['mixed']}</b><span>Calls mixed</span></div>
<div class="stat"><b class="neg">{b['failing']}</b><span>Calls not working</span></div>
</div>
<h2>What changed this week</h2>
{_movers(rows)}
<h2>Every call</h2>
<div class="scroll"><table>
<thead><tr><th>Stock</th><th>Call</th><th class="r">Price</th><th class="r">Week</th>
<th class="r">Month</th><th class="r">Since call</th><th class="r">Against {escape(bench)}</th>
<th class="r">Confidence now</th><th class="r">A week ago</th><th class="r">A month ago</th>
<th>Reading</th></tr></thead>
<tbody>{''.join(body)}</tbody></table></div>
{unpriced}
<h2>How to read the confidence figure</h2>
<p>Confidence is a score of how well a call is holding up today. It is not a measured
chance of profit: there are too few calls and too little history to measure one.
50% is neutral. Three things move it, each counted in the call's own direction, so a
stock that falls raises the score of an Avoid call:</p>
<ul>
<li>The return against {escape(bench)} since the call: up to {cfg['since_points']:.0f} points,
all of them at {cfg['since_cap_pct']:.0f}% ahead or behind.</li>
<li>The return against {escape(bench)} over the last {cfg['month_sessions']} sessions:
up to {cfg['month_points']:.0f} points, all of them at {cfg['month_cap_pct']:.0f}%.</li>
<li>The price against its own {cfg['trend_days']}-session average:
up to {cfg['trend_points']:.0f} points, all of them at {cfg['trend_cap_pct']:.0f}%.</li>
</ul>
<p>At {cfg['holding']:.0f}% or more a call reads Holding up; under {cfg['failing']:.0f}%, Not working.
A Wait for price call is read as Avoid until a session's low reaches the buy price,
and as Buy from that price afterwards. "Since call" is measured from the same point.
The earlier readings are this same score on the prices of that day. Price only, no dividends.</p>
<p class="muted">General research on the Blog's own past calls, not personal financial advice.</p>
</main></body></html>
"""


def _write(path: pathlib.Path, text: str) -> None:
    """Replace ``path`` in one step, so the page never frames half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def run(*, get=None, archive_root=None, asof=None, sleep=time.sleep, log=print,
        now=None) -> int:
    """``get``, ``archive_root``, ``sleep`` and ``now`` are for tests."""
    call_rows = stock_review.calls()
    if not call_rows:
        log("Refused: config/stock_calls.toml holds no usable call. Nothing written.")
        return 1
    cfg, fcfg = stock_review.settings(), stock_review.fetch_settings()
    bench = fcfg["benchmark"]
    symbols = list(dict.fromkeys([bench] + [c["symbol"] for c in call_rows]))
    prices = fetch(symbols, get or _proxy_get, fcfg, sleep)
    asof = asof or dt.date.today()
    bench_bars = stock_review.cut(prices.get(bench) or [], asof)
    result = stock_review.review(call_rows, prices, bench_bars, cfg)
    if result is None:
        log(f"Refused: no {bench} bars from the proxy. Nothing written.")
        return 1
    priced = 100.0 * len(result["rows"]) / len(call_rows)
    if priced < fcfg["min_priced_pct"]:
        log(f"Refused: only {priced:.0f}% of the calls could be priced "
            f"(floor {fcfg['min_priced_pct']:.0f}%). Nothing written.")
        return 1
    week = stock_review.week_key(result["day"])
    out = pathlib.Path(archive_root or ARCHIVE_ROOT) / week / "report.html"
    _write(out, render(result, cfg, bench, now or dt.datetime.now()))
    log(f"Wrote {out}: {len(result['rows'])} calls scored, "
        f"{len(result['unpriced'])} not priced.")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--asof", type=dt.date.fromisoformat, default=None,
                    help="Read the calls as of this day (YYYY-MM-DD) instead of today.")
    args = ap.parse_args(argv)
    return run(asof=args.asof)


if __name__ == "__main__":
    sys.exit(main())
