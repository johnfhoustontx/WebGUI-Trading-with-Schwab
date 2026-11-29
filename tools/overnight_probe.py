"""What does Schwab serve while stocks trade overnight? Six probes, measured.

Stocks start trading overnight (20:00 to 03:00 Central) on Sunday 2026-12-06;
listed options do not. This tool samples Schwab through the proxy's
``/passthrough`` (which bypasses the proxy's local store) and answers:

  1. Does a stock's ``lastPrice`` move overnight?
  2. Do the indices print overnight at all?
  3. What does an option chain's ``underlyingPrice`` read while the stock moves?
  4. Does the day's ``totalVolume`` include overnight volume?
  5. Does the daily price bar change (a new bar before the open, or a changed one)?
  6. Is index option open interest still zero overnight?

Run on the box where the proxy is up, with the stack's ``.env`` loaded (without
``PROXY_SHARED_SECRET`` every request is a 401). Start it BEFORE 20:00 Central so
the evening gives a baseline, and leave it running until after the open:

    set -a; . ./.env; set +a
    nohup .venv/bin/python tools/overnight_probe.py --watch > /tmp/overnight_probe.log 2>&1 &

In the morning:

    .venv/bin/python tools/overnight_probe.py --report

``--once`` takes a single sample and prints it, to check the tool works before
the night. Each sample is one line of JSON appended to
``schwab-proxy/data/overnight_probe/probe-<start date>.jsonl``, so a stopped run
loses nothing and ``--report`` can be asked at any time. A sample is about 20
small Schwab calls; at the default 5 minutes that is under 4 calls a minute.

It reads market data only and writes only its own file.
"""
import argparse
import datetime as dt
import json
import pathlib
import sys
import time
from zoneinfo import ZoneInfo

_ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

CT = ZoneInfo("America/Chicago")
OUT_DIR = _ROOT / "schwab-proxy" / "data" / "overnight_probe"

STOCKS = ("SPY", "QQQ", "NVDA")
INDICES = ("$SPX", "$NDX")

_QUOTE_FIELDS = ("lastPrice", "closePrice", "netChange", "netPercentChange", "totalVolume",
                 "tradeTime", "quoteTime", "bidPrice", "askPrice", "mark")
_REGULAR_FIELDS = ("regularMarketLastPrice", "regularMarketTradeTime",
                   "regularMarketNetChange", "regularMarketPercentChange")


#############################################
# ONE SAMPLE
#############################################

def proxy_get():
    """``get(endpoint, query) -> (status, body)`` over the proxy's /passthrough.

    Lazy on purpose: ``services._proxy`` builds the proxy client at import."""
    from services import _proxy
    client = _proxy.schwab_py_client

    def get(endpoint, query):
        resp = client._get("/passthrough", params={"endpoint": endpoint, "params": query})
        status = getattr(resp, "status_code", None)
        return status, (resp.json() if status == 200 else None)
    return get


def _ask(get, endpoint, query):
    """``(body, None)`` or ``(None, reason)``. Never raises: one failed call must
    not cost the night's other samples."""
    try:
        status, body = get(endpoint, query)
    except Exception as exc:  # noqa: BLE001 - recorded in the sample itself
        return None, f"{type(exc).__name__}: {exc}"[:200]
    if status != 200 or not isinstance(body, dict):
        return None, f"HTTP {status}"
    return body, None


def quote_sample(get, symbol):
    # ONE symbol per call: /passthrough splits its parameters on commas, so
    # "symbols=SPY,QQQ" would reach Schwab as SPY alone. No "fields" either, for
    # the same reason: without it Schwab sends every block.
    body, err = _ask(get, "/quotes", f"symbols={symbol}")
    if err:
        return {"error": err}
    block = body.get(symbol)
    if not isinstance(block, dict):
        return {"error": "symbol not in answer"}
    quote = block.get("quote") or {}
    regular = block.get("regular") or {}
    out = {k: quote.get(k) for k in _QUOTE_FIELDS}
    out.update({k: regular.get(k) for k in _REGULAR_FIELDS})
    if isinstance(block.get("extended"), dict):
        out["extended"] = block["extended"]
    return out


def chain_sample(get, symbol, today, days=7, strikes=10):
    query = (f"symbol={symbol},contractType=ALL,strikeCount={int(strikes)},"
             f"includeUnderlyingQuote=true,fromDate={today.isoformat()},"
             f"toDate={(today + dt.timedelta(days=days)).isoformat()}")
    body, err = _ask(get, "/chains", query)
    if err:
        return {"error": err}
    contracts = oi = with_oi = bad_greeks = quoted = volume = 0
    for side in ("callExpDateMap", "putExpDateMap"):
        for by_strike in (body.get(side) or {}).values():
            for rows in (by_strike or {}).values():
                for c in rows or []:
                    contracts += 1
                    n = c.get("openInterest") or 0
                    oi += n
                    with_oi += 1 if n else 0
                    bad_greeks += 1 if c.get("delta") in (None, -999, -999.0) else 0
                    quoted += 1 if (c.get("bid") or 0) > 0 or (c.get("ask") or 0) > 0 else 0
                    volume += c.get("totalVolume") or 0
    underlying = body.get("underlying") or {}
    return {"underlyingPrice": body.get("underlyingPrice"),
            "underlying_last": underlying.get("last"),
            "underlying_quote_time": underlying.get("quoteTime"),
            "contracts": contracts, "open_interest": oi, "with_open_interest": with_oi,
            "bad_greeks": bad_greeks, "quoted": quoted, "volume": volume}


def _candles(body, keep):
    rows = [c for c in (body.get("candles") or []) if isinstance(c, dict)]
    out = []
    for c in rows[-keep:]:
        when = dt.datetime.fromtimestamp(c.get("datetime", 0) / 1000, CT)
        out.append({"date": when.date().isoformat(), "start": when.isoformat(timespec="minutes"),
                    "open": c.get("open"), "high": c.get("high"), "low": c.get("low"),
                    "close": c.get("close"), "volume": c.get("volume")})
    return out


def daily_sample(get, symbol, now):
    """The last three daily bars, asked two ways: as the app asks (no end date)
    and with the end date set to now."""
    base = f"symbol={symbol},periodType=month,period=1,frequencyType=daily,frequency=1"
    out = {}
    for name, query in (("plain", base + ",needExtendedHoursData=false"),
                        ("to_now", base + f",endDate={int(now.timestamp() * 1000)},"
                                          "needExtendedHoursData=true")):
        body, err = _ask(get, "/pricehistory", query)
        out[name] = {"error": err} if err else _candles(body, 3)
    return out


def minute_sample(get, symbol, now, hours=3):
    """The 5-minute bars of the last ``hours``, extended hours asked for."""
    end = int(now.timestamp() * 1000)
    start = end - int(hours * 3600 * 1000)
    body, err = _ask(get, "/pricehistory",
                     f"symbol={symbol},frequencyType=minute,frequency=5,"
                     f"startDate={start},endDate={end},needExtendedHoursData=true")
    if err:
        return {"error": err}
    rows = _candles(body, 10_000)
    return {"bars": len(rows), "volume": sum(r["volume"] or 0 for r in rows),
            "first": rows[0]["start"] if rows else None,
            "last": rows[-1]["start"] if rows else None,
            "last_close": rows[-1]["close"] if rows else None}


def take_sample(get, now, stocks=STOCKS, indices=INDICES):
    symbols = tuple(stocks) + tuple(indices)
    return {
        "ts": int(now.timestamp()),
        "ct": now.astimezone(CT).isoformat(timespec="seconds"),
        "quotes": {s: quote_sample(get, s) for s in symbols},
        "chains": {s: chain_sample(get, s, now.astimezone(CT).date()) for s in symbols},
        "daily": {s: daily_sample(get, s, now) for s in symbols},
        "minute": {s: minute_sample(get, s, now) for s in stocks},
    }


#############################################
# THE REPORT
#############################################

def _clock(text):
    hour, minute = text.split(":")
    return dt.time(int(hour), int(minute))


def phase_of(ct_iso, night_start, night_end, open_at=dt.time(8, 30), close_at=dt.time(15, 0)):
    """``evening`` (close to the overnight start: the baseline), ``overnight``,
    ``early`` (the overnight end to the open) or ``regular``."""
    t = dt.datetime.fromisoformat(ct_iso).time()
    if t >= night_start or t < night_end:
        return "overnight"
    if t < open_at:
        return "early"
    if t >= close_at:
        return "evening"
    return "regular"


def _usable(samples, group, symbol):
    return [(s, s[group][symbol]) for s in samples
            if isinstance(s.get(group, {}).get(symbol), dict)
            and "error" not in s[group][symbol]]


def _spread_pct(values):
    values = [v for v in values if isinstance(v, (int, float)) and v > 0]
    if not values:
        return None
    return (max(values) - min(values)) / min(values) * 100.0


def price_verdict(samples, symbol, block=None):
    """``(verdict, detail)`` for a symbol's overnight quote samples.

    ``block="extended"`` judges the quote's ``extended`` block instead of its
    main fields: on 2026-11-29 that block's last trade was stamped 03:00 Central,
    the end of Schwab's own overnight session, so the overnight price may arrive
    there and not in ``lastPrice``."""
    rows = [q for _s, q in _usable(samples, "quotes", symbol)]
    if block:
        rows = [q[block] for q in rows if isinstance(q.get(block), dict)]
    if not rows:
        return "NO SAMPLES", "no usable overnight quote"
    prices = [q.get("lastPrice") for q in rows]
    times = {q.get("tradeTime") for q in rows if q.get("tradeTime")}
    distinct = len({p for p in prices if p is not None})
    detail = (f"{len(rows)} samples, {distinct} distinct prices, "
              f"range {_spread_pct(prices) or 0.0:.2f}%, {len(times)} distinct trade times")
    if distinct > 1 and len(times) > 1:
        return "MOVES", detail
    if distinct > 1:
        return "PRICE CHANGED, TRADE TIME DID NOT", detail
    return "FROZEN", detail


def underlying_verdict(samples, symbol):
    rows = _usable(samples, "chains", symbol)
    if not rows:
        return "NO SAMPLES", "no usable overnight chain"
    gaps, seen = [], set()
    for s, chain in rows:
        under = chain.get("underlyingPrice")
        seen.add(under)
        last = (s["quotes"].get(symbol) or {}).get("lastPrice")
        if isinstance(under, (int, float)) and isinstance(last, (int, float)) and last > 0:
            gaps.append(abs(under - last) / last * 100.0)
    worst = max(gaps) if gaps else None
    detail = (f"{len(rows)} samples, {len(seen)} distinct underlyingPrice, worst gap to the "
              f"quote's lastPrice {'n/a' if worst is None else f'{worst:.2f}%'}")
    return ("FOLLOWS THE QUOTE" if len(seen) > 1 else "PINNED"), detail


def volume_lines(by_phase, symbol):
    out = []
    for name in ("evening", "overnight", "early", "regular"):
        rows = [q.get("totalVolume") for _s, q in _usable(by_phase.get(name, []), "quotes", symbol)]
        rows = [v for v in rows if isinstance(v, (int, float))]
        if rows:
            out.append(f"{name}: first {rows[0]:,.0f}, last {rows[-1]:,.0f}")
    return out


def daily_lines(samples, symbol, phase):
    """Each distinct newest daily bar, with the first time it was seen."""
    out = []
    for ask in ("plain", "to_now"):
        seen = {}
        for s in samples:
            bars = (s.get("daily", {}).get(symbol) or {}).get(ask)
            if not isinstance(bars, list) or not bars:
                continue
            bar = bars[-1]
            key = (bar["date"], bar["open"], bar["high"], bar["low"], bar["close"], bar["volume"])
            seen.setdefault(key, s["ct"])
        for key, first in seen.items():
            out.append(f"{ask:<7} bar {key[0]} close {key[4]} volume {key[5]} "
                       f"first seen {first} ({phase(first)})")
    return out


def open_interest_verdict(samples, symbol):
    rows = [c for _s, c in _usable(samples, "chains", symbol)]
    if not rows:
        return "NO SAMPLES", "no usable overnight chain"
    totals = [c.get("open_interest") or 0 for c in rows]
    greeks = max(c.get("bad_greeks") or 0 for c in rows)
    quoted = min(c.get("quoted") or 0 for c in rows)
    detail = (f"{len(rows)} samples, open interest {min(totals):,.0f} to {max(totals):,.0f} over "
              f"{rows[0].get('contracts')} contracts; at worst {greeks} without a delta, "
              f"at least {quoted} with a bid or an offer")
    if max(totals) == 0:
        return "ZERO ALL NIGHT", detail
    return ("ZERO IN SOME SAMPLES" if min(totals) == 0 else "PRESENT"), detail


def build_report(samples, night_start, night_end, stocks=STOCKS, indices=INDICES):
    def phase(ct_iso):
        return phase_of(ct_iso, night_start, night_end)

    by_phase = {}
    for s in samples:
        by_phase.setdefault(phase(s["ct"]), []).append(s)
    night = by_phase.get("overnight", [])
    lines = [f"{len(samples)} samples"
             + (f", {samples[0]['ct']} to {samples[-1]['ct']}" if samples else ""),
             "  " + ", ".join(f"{name} {len(rows)}" for name, rows in sorted(by_phase.items()))]
    errors = sum(1 for s in samples for group in ("quotes", "chains")
                 for block in s.get(group, {}).values() if "error" in block)
    if errors:
        lines.append(f"  {errors} quote or chain calls failed (see the file)")

    def section(title, rows):
        lines.append("")
        lines.append(title)
        lines.extend("  " + r for r in rows)

    section("1. Does a stock's lastPrice move overnight?",
            [f"{s:<5} {v}: {d}" for s in stocks for v, d in [price_verdict(night, s)]]
            + [f"{s:<5} extended block {v}: {d}" for s in stocks
               for v, d in [price_verdict(night, s, "extended")]])
    section("2. Do the indices print overnight?",
            [f"{s:<5} {v}: {d}" for s in indices for v, d in [price_verdict(night, s)]])
    section("3. A chain's underlyingPrice overnight",
            [f"{s:<5} {v}: {d}" for s in tuple(stocks) + tuple(indices)
             for v, d in [underlying_verdict(night, s)]])
    section("4. totalVolume through the night (a reset or a jump at the overnight "
            "start means overnight volume is counted)",
            [f"{s:<5} " + "; ".join(volume_lines(by_phase, s) or ["no samples"]) for s in stocks]
            + [f"{s:<5} 5-minute bars seen overnight: "
               + ("none" if not rows else
                  f"up to {max(m['bars'] for m in rows)} in 3 hours, newest {rows[-1]['last']}")
               for s in stocks
               for rows in [[m for _s, m in _usable(night, "minute", s)]]])
    section("5. The daily bar (more than one line per request means it changed)",
            [f"{s:<5} {line}" for s in tuple(stocks) + tuple(indices)
             for line in (daily_lines(samples, s, phase) or ["no samples"])])
    section("6. Index option open interest overnight",
            [f"{s:<5} {v}: {d}" for s in tuple(indices) + tuple(stocks)
             for v, d in [open_interest_verdict(night, s)]])
    return "\n".join(lines)


#############################################
# FILES AND THE LOOP
#############################################

def read_samples(path):
    out = []
    for line in pathlib.Path(path).read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except ValueError:      # a line cut short by a stop mid-write
            continue
        if isinstance(row, dict) and "ct" in row:
            out.append(row)
    return out


def append_sample(path, sample):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(sample, separators=(",", ":")) + "\n")


def latest_file(out_dir=OUT_DIR):
    files = sorted(pathlib.Path(out_dir).glob("probe-*.jsonl"))
    return files[-1] if files else None


def stop_time(now, until):
    """The next ``until`` (a Central clock time) strictly after ``now``."""
    stop = now.replace(hour=until.hour, minute=until.minute, second=0, microsecond=0)
    return stop if stop > now else stop + dt.timedelta(days=1)


def watch(get, path, interval_min, until, stocks, indices,
          clock=lambda: dt.datetime.now(CT), sleep=time.sleep):
    stop = stop_time(clock(), until)
    print(f"sampling every {interval_min:g} min until {stop.isoformat(timespec='minutes')}"
          f" -> {path}", flush=True)
    taken = 0
    while True:
        now = clock()
        if now >= stop:
            break
        sample = take_sample(get, now, stocks, indices)
        append_sample(path, sample)
        taken += 1
        spy = sample["quotes"].get(stocks[0], {}) if stocks else {}
        print(f"{sample['ct']}  {stocks[0] if stocks else ''} "
              f"{spy.get('lastPrice', spy.get('error'))}", flush=True)
        wait = interval_min * 60.0 - (clock() - now).total_seconds()
        if wait > 0:
            sleep(min(wait, max(0.0, (stop - clock()).total_seconds())))
    return taken


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--once", action="store_true", help="take one sample and print it")
    mode.add_argument("--watch", action="store_true", help="sample until --until")
    mode.add_argument("--report", action="store_true", help="read a file and answer the probes")
    ap.add_argument("--file", help="the samples file (default: a new one per start date for "
                                   "--watch and --once, the newest for --report)")
    ap.add_argument("--interval-min", type=float, default=5.0)
    ap.add_argument("--until", default="08:45", help="Central time --watch stops at")
    ap.add_argument("--night-start", default="20:00", help="Central; the overnight session's start")
    ap.add_argument("--night-end", default="03:00", help="Central; the overnight session's end")
    ap.add_argument("--stocks", default=",".join(STOCKS))
    ap.add_argument("--indices", default=",".join(INDICES))
    args = ap.parse_args(argv)
    stocks = tuple(s for s in args.stocks.split(",") if s)
    indices = tuple(s for s in args.indices.split(",") if s)

    if args.report:
        path = args.file or latest_file()
        if not path or not pathlib.Path(path).exists():
            print(f"no samples file (looked in {OUT_DIR})")
            return 1
        print(f"file: {path}")
        print(build_report(read_samples(path), _clock(args.night_start), _clock(args.night_end),
                           stocks, indices))
        return 0

    now = dt.datetime.now(CT)
    path = args.file or OUT_DIR / f"probe-{now.date().isoformat()}.jsonl"
    get = proxy_get()
    if args.once:
        sample = take_sample(get, now, stocks, indices)
        append_sample(path, sample)
        print(json.dumps(sample, indent=2))
        failed = [f"{g}/{s}" for g in ("quotes", "chains") for s, b in sample[g].items()
                  if "error" in b]
        if failed:
            print(f"FAILED: {', '.join(failed)}  (is the proxy up and .env loaded?)")
        return 1 if failed else 0
    try:
        taken = watch(get, path, args.interval_min, _clock(args.until), stocks, indices)
    except KeyboardInterrupt:
        print("stopped")
        return 0
    print(f"{taken} samples -> {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
