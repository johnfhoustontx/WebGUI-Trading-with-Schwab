"""Step-0 check for the tastytrade feed (run once by the operator on the box).

    set -a; . ./.env; set +a; .venv/bin/python tools/tasty_check.py [--record DIR]

Proves option Greeks, Summary (open interest) and futures data arrive on the
operator's tastytrade token, counts the subscriptions a 7-day every-strike
window would need, and with --record saves sanitized responses as fixtures.
It prints no secret: on a failure only the step and the exception class.
"""
import argparse
import asyncio
import datetime as dt
import json
import re
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[1]
for _p in (_REPO, _REPO / "schwab-proxy"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

DROP_KEYS = {"token", "dxlink-url", "account-number", "customer-id",
             "access_token", "refresh_token", "client_secret"}
JWT_RE = re.compile(r"^[\w-]+\.[\w-]+\.[\w-]+$")
LISTEN_SEC = 60
EVENT_TYPES = ("Quote", "Trade", "Summary", "Greeks")


def sanitize(obj):
    """A copy without secret-bearing keys (any depth); JWT-shaped strings
    become "<redacted>"."""
    if isinstance(obj, dict):
        return {k: sanitize(v) for k, v in obj.items() if k not in DROP_KEYS}
    if isinstance(obj, list):
        return [sanitize(v) for v in obj]
    if isinstance(obj, str) and JWT_RE.match(obj):
        return "<redacted>"
    return obj


def _expirations(nested):
    """Every expirations list in a nested-chain response, equity or futures."""
    out = []

    def walk(o):
        if isinstance(o, dict):
            exp = o.get("expirations")
            if isinstance(exp, list):
                out.extend(e for e in exp if isinstance(e, dict))
            for k, v in o.items():
                if k != "expirations":
                    walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    walk(nested)
    return out


def window_count(nested, today, days) -> int:
    """Contracts (calls plus puts) expiring from today through today + days."""
    last = today + dt.timedelta(days=days)
    total = 0
    for exp in _expirations(nested):
        try:
            when = dt.date.fromisoformat(str(exp.get("expiration-date")))
        except ValueError:
            continue
        if not today <= when <= last:
            continue
        for strike in exp.get("strikes") or []:
            total += bool(strike.get("call-streamer-symbol")) \
                + bool(strike.get("put-streamer-symbol"))
    return total


def _bare(symbol) -> str:
    """A futures symbol without its exchange suffix: "/ESH27:XCME" -> "/ESH27"."""
    return str(symbol or "").split(":")[0]


def band_count(nested, price, band_pct, today, days, underlying) -> int:
    """Contracts (calls plus puts) on ``underlying`` expiring from today through
    today + days whose strike is within +-``band_pct`` % of ``price``. The
    underlying is read off the expiration when it names one, else off its
    chain."""
    last = today + dt.timedelta(days=days)
    want = _bare(underlying)
    lo = price * (1 - band_pct / 100.0)
    hi = price * (1 + band_pct / 100.0)
    total = 0

    def walk(o, chain_under):
        nonlocal total
        if isinstance(o, dict):
            under = o.get("underlying-symbol") or chain_under
            exps = o.get("expirations")
            if isinstance(exps, list):
                for exp in exps:
                    if not isinstance(exp, dict):
                        continue
                    if _bare(exp.get("underlying-symbol") or under) != want:
                        continue
                    try:
                        when = dt.date.fromisoformat(str(exp.get("expiration-date")))
                    except ValueError:
                        continue
                    if not today <= when <= last:
                        continue
                    for st in exp.get("strikes") or []:
                        try:
                            k = float(st.get("strike-price"))
                        except (TypeError, ValueError):
                            continue
                        if lo <= k <= hi:
                            total += bool(st.get("call-streamer-symbol")) \
                                + bool(st.get("put-streamer-symbol"))
            for key, v in o.items():
                if key != "expirations":
                    walk(v, under)
        elif isinstance(o, list):
            for v in o:
                walk(v, chain_under)

    walk(nested, None)
    return total


def room_split(sessions, has_standby) -> int:
    """Connections that carry [assign]; the rest of the five are the
    standby's. Mirrors feeds_runtime.normal_sessions."""
    n = max(1, int(sessions))
    if has_standby and n >= 5:
        return 4
    return min(n, 5)


def _streamers(nested, today, days):
    last = today + dt.timedelta(days=days)
    out = []
    for exp in _expirations(nested):
        try:
            when = dt.date.fromisoformat(str(exp.get("expiration-date")))
        except ValueError:
            continue
        if today <= when <= last:
            for s in exp.get("strikes") or []:
                for k in ("call-streamer-symbol", "put-streamer-symbol"):
                    if s.get(k):
                        out.append(s[k])
    return out


def _cut_schwab(chain):
    """At most 2 expiries x 10 strikes per side."""
    out = dict(chain)
    for key in ("callExpDateMap", "putExpDateMap"):
        m = chain.get(key) or {}
        out[key] = {d: dict(list(strikes.items())[:10])
                    for d, strikes in list(m.items())[:2]}
    return out


class Step(Exception):
    pass


def _live_price(row):
    """The future's price from what the listen saw: its Trade price, else the
    Quote's mid. None when neither arrived."""
    from shared.numeric import positive_finite
    from shared.quotes import mid
    if not row:
        return None
    px = positive_finite(row.get("price"))
    if px is not None:
        return px
    return mid(row.get("bidPrice"), row.get("askPrice"))


def _get(requests, path, token):
    from tasty_auth import BASE_URL, USER_AGENT
    r = requests.get(BASE_URL + path, timeout=30, headers={
        "Authorization": token, "User-Agent": USER_AGENT,
        "Accept": "application/json"})
    r.raise_for_status()
    return r.json()


def _save(rec, name, obj):
    if rec:
        (rec / name).write_text(json.dumps(sanitize(obj), indent=1))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--record", metavar="DIR")
    args = ap.parse_args(argv)
    rec = Path(args.record) if args.record else None
    if rec:
        rec.mkdir(parents=True, exist_ok=True)
    step = "start"
    try:
        import requests
        import repo_paths
        from shared import feeds_config as fc
        from tasty_auth import TastyAuth
        import dxlink_feed as dx

        step = "auth"
        auth = TastyAuth.from_env()
        if auth is None:
            print("TASTY_CLIENT_ID / _SECRET / _REFRESH_TOKEN not set")
            return 2
        access = auth.access_token()
        quote = auth.quote_token()
        print("access token:", "ok" if access else "FAILED",
              "| quote token:", "ok" if quote else "FAILED")
        if not (access and quote):
            return 1
        token = access if access.lower().startswith("bearer ") else "Bearer " + access
        today = dt.date.today()
        days = int(fc.section("window")["days"])

        step = "chains"
        chains = {}
        for sym in ("SPY", "SPX"):
            chains[sym] = _get(requests, f"/option-chains/{sym}/nested", token)
            _save(rec, f"nested_{sym}.json", chains[sym])
        fut = _get(requests, "/futures-option-chains/ES/nested", token)
        _save(rec, "nested_futures_ES.json", fut)
        futs = {"ES": fut}
        try:
            futs["NQ"] = _get(requests, "/futures-option-chains/NQ/nested", token)
            _save(rec, "nested_futures_NQ.json", futs["NQ"])
        except Exception as exc:
            print("NQ futures option chain failed:", type(exc).__name__)
        roots = {it.get("root-symbol")
                 for it in chains["SPX"].get("data", {}).get("items", [])}
        print("SPX chain roots found:", sorted(r for r in roots if r))

        def first(nested, pat=None):
            for s in _streamers(nested, today, days):
                if pat is None or pat in s:
                    return s
            return None

        spy_opt = first(chains["SPY"])
        spxw_opt = first(chains["SPX"], "SPXW")
        es_opt = first(fut)
        if spxw_opt is None:
            print("NOTE: no SPXW option streamer symbol found in the SPX chain "
                  "within the window; SPXW is not subscribed")
        es_future, es_src = None, None
        fut_syms = {}      # code -> (streamer symbol, instrument "symbol")
        for code in ("ES", "NQ"):
            try:
                fi = _get(requests, f"/instruments/futures?product-code={code}", token)
                _save(rec, f"instruments_futures_{code}.json", fi)
                for f in fi.get("data", {}).get("items", []):
                    if f.get("active-month") and f.get("streamer-symbol"):
                        fut_syms[code] = (f["streamer-symbol"], f.get("symbol"))
                        mult = {k: v for k, v in f.items() if "multiplier" in k}
                        print(f"/{code} multiplier fields:", mult or "none found")
                        break
            except Exception as exc:
                print(f"/{code} futures instrument lookup failed:", type(exc).__name__)
        if "ES" in fut_syms:
            es_future, es_src = fut_syms["ES"][0], "/instruments/futures (active-month)"
        if es_future is None:
            for it in fut.get("data", {}).get("option-chains", []) or []:
                if it.get("underlying-symbol"):
                    es_future, es_src = it["underlying-symbol"], "nested futures chain (underlying-symbol, may not be a streamer symbol)"
                    break
        if es_future is None:
            print("could not resolve the /ES front-month future symbol "
                  "(no futures subscribed; an empty /ES result is NOT proof of no futures data)")
        else:
            print(f"/ES future: {es_future}  [source: {es_src}]")
        if "NQ" in fut_syms:
            print(f"/NQ future: {fut_syms['NQ'][0]}  [source: /instruments/futures (active-month)]")
        else:
            print("could not resolve the /NQ front-month future symbol")
        nq_future = fut_syms["NQ"][0] if "NQ" in fut_syms else None
        wanted = [s for s in ("SPY", spy_opt, spxw_opt, es_future, nq_future, es_opt) if s]
        print("subscribing to:", wanted)

        step = "dxlink"
        book = dx.LiveBook()
        ledger = dx.SubscriptionLedger(fc.SUBSCRIPTIONS_MAX)
        sess = dx.DxlinkSession("check", auth, book, ledger)

        async def listen():
            task = asyncio.ensure_future(sess.run())
            await asyncio.sleep(5)
            await sess.subscribe([(t, s) for s in wanted for t in EVENT_TYPES])
            await asyncio.sleep(LISTEN_SEC)
            sess.stopped = True
            task.cancel()
            try:
                await task
            except BaseException:
                pass

        asyncio.run(listen())
        print("\nwhat arrived (bid/ask, price, openInterest, delta):")
        for s in wanted:
            row = book.get(s)
            print(f"  {s}: {sorted(row) if row else 'NOTHING'}")

        step = "counts"
        print(f"\nsubscriptions for a {days}-day every-strike window "
              f"(contracts x {len(EVENT_TYPES)} event types):")
        import tasty_chain
        tasty = fc.section("tasty")
        cap = int(tasty["max_subscriptions_per_session"])
        standby = fc.failover_to_tasty()
        normal = room_split(int(tasty["sessions"]), bool(standby))
        end = today + dt.timedelta(days=days)
        groups = (("[assign] tastytrade", fc.assigned_to_tasty(), normal),
                  ("[failover] to_tasty standby", standby, dx.MAX_SESSIONS - normal))
        # The futures' band, counted at the price the listen saw.
        band_pct = float(fc.section("futures")["band_pct"])
        fut_total = 0
        print(f"  futures inside +-{band_pct:g}% of the price:")
        for code, nested in futs.items():
            if code not in fut_syms:
                print(f"    /{code}: no active-month future found; band not counted")
                continue
            streamer, inst_symbol = fut_syms[code]
            price = _live_price(book.get(streamer))
            if price is None:
                print(f"    /{code}: no price arrived in the listen; band could not be counted")
                continue
            n = band_count(nested, price, band_pct, today, days, inst_symbol or streamer)
            fut_total += n * len(EVENT_TYPES)
            print(f"    /{code}: {n} contracts at {price:g}, {n * len(EVENT_TYPES)} subscriptions")
        for label, symbols, conns in groups:
            total = fut_total if label.startswith("[assign]") else 0
            print(f"  {label}:")
            for sym in symbols:
                tn = fc.tasty_name(sym)
                try:
                    nested = chains.get(tn) or _get(
                        requests, f"/option-chains/{tn}/nested", token)
                    n = sum(1 for c in tasty_chain.parse_nested(
                        nested, roots=fc.option_roots(sym))
                        if today <= c.expiration <= end)
                except Exception as exc:
                    print(f"    {sym}: unavailable ({type(exc).__name__})")
                    continue
                total += n * len(EVENT_TYPES)
                print(f"    {sym}: {n} contracts, {n * len(EVENT_TYPES)} subscriptions")
            room = conns * cap
            print(f"    total: {total} of {room} ({conns} x {cap})",
                  "fits" if total <= room else "** DOES NOT FIT **")

        if rec:
            step = "schwab chain"
            url = (f"http://127.0.0.1:{repo_paths.PROXY_PORT}/chains?symbol=SPY"
                   f"&contractType=ALL&fromDate={today}"
                   f"&toDate={today + dt.timedelta(days=7)}")
            r = requests.get(url, timeout=60)
            r.raise_for_status()
            _save(rec, "schwab_chain_SPY.json", _cut_schwab(r.json()))
            print("recorded to", rec)
        return 0
    except Exception as exc:
        print(f"FAILED at step '{step}': {type(exc).__name__}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
