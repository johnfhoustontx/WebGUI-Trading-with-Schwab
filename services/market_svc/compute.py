"""Market dashboard compute — fetch raw quotes, build the display payload.

I/O seams (``fetch_raw_quotes`` / ``read_sector_pcr``) are thin + defensive;
``build_dashboard`` is PURE over an already-fetched raw dict + pcr so it carries
the coverage. All defensive — a fetch/parse failure degrades to no-data tiles.
"""
import logging
import re
import time
from datetime import datetime

import requests

from repo_paths import PROXY_URL
from services import _degrade
from services import _proxy  # noqa: F401 — also puts schwab-proxy on sys.path
from services.market_svc import classify, futures_ref, held_lines, held_quotes, symbols
from shared import market_charts_config

import proxy_client  # noqa: E402 — importable once services._proxy has loaded

log = logging.getLogger("market_svc.compute")

CACHE_SENTIMENT = "cache:sentiment:composite"
CACHE_MATRIX = "cache:options:matrix"
# Each futures contract's final price from the last halt (futures_ref). In
# Redis so a restart after the 17:00 CT reopen still corrects the tiles.
CACHE_FUTURES_REF = "cache:market:futures_ref"

# Baseline for the cap-weighted put/call tile: pcr>1 = more puts = risk-off.
_PCR_BASELINE = 1.0

# Pooled HTTP session (keep-alive) — matches the house perf pattern
# (schwab_proxy.trader_request reuses a pooled session).
def _new_session() -> requests.Session:
    session = requests.Session()
    # Who is asking, for the proxy's per-caller counts. Built by the shared
    # client's helper so the label is header-safe and a dev checkout, which
    # borrows prod's proxy, is counted apart ("dev.market_svc").
    session.headers["X-Caller"] = proxy_client.caller_label("market_svc")
    # fetch_bars goes through /passthrough, which checks X-Proxy-Secret whenever
    # the proxy has one configured.
    proxy_client._apply_secret(session)
    return session


_SESSION = _new_session()


def fetch_raw_quotes(syms, *, timeout=8.0):
    """GET the proxy's raw /quotes for ``syms``; returns the raw Schwab dict.

    Uses the raw endpoint (not SchwabProxyClient.get_quotes) so assetMainType +
    futurePercentChange survive. Never raises — returns {} on any failure.
    """
    if not syms:
        return {}
    try:
        # maxAge=1: this poll runs every three seconds, so with the proxy's
        # default limit it would re-read its own previous answer. It still
        # reuses a quote some other caller fetched within the last second.
        resp = _SESSION.get(f"{PROXY_URL}/quotes",
                            params={"symbols": ",".join(syms), "maxAge": 1},
                            timeout=timeout)
        if resp.status_code != 200:
            return {}
        return resp.json() or {}
    except Exception:  # noqa: BLE001
        log.warning("market /quotes fetch failed", exc_info=True)
        return {}


def fetch_bars(symbol, *, period_days, frequency, end_ms=None, extended=False,
               timeout=15.0):
    """Schwab's minute candles for ``symbol`` over the last ``period_days``
    trading days up to ``end_ms`` (epoch ms, default now), regular session only
    unless ``extended``, or None when the fetch failed: a failure is not a session with no volume.
    Never raises.

    Sent through the proxy's ``/passthrough`` because it must carry ``endDate``,
    which the proxy's ``/pricehistory`` route does not forward: without one
    Schwab ends the series at the PREVIOUS business day's close, so today's bars
    never came back (measured on prod 2026-11-20)."""
    if end_ms is None:
        end_ms = int(time.time() * 1000)
    query = (f"symbol={symbol},periodType=day,period={int(period_days)},"
             f"frequencyType=minute,frequency={int(frequency)},"
             f"endDate={int(end_ms)},needExtendedHoursData={str(bool(extended)).lower()}")
    try:
        resp = _SESSION.get(f"{PROXY_URL}/passthrough",
                            params={"endpoint": "/pricehistory", "params": query},
                            timeout=timeout)
        if resp.status_code != 200:
            return None
        candles = (resp.json() or {}).get("candles")
        return candles if isinstance(candles, list) else None
    except Exception:  # noqa: BLE001
        log.warning("market /pricehistory fetch failed for %s", symbol, exc_info=True)
        return None


def _ask_schwab(endpoint, query, timeout):
    """One ``/passthrough`` request's JSON object, or None. Never raises."""
    try:
        resp = _SESSION.get(f"{PROXY_URL}/passthrough",
                            params={"endpoint": endpoint, "params": query}, timeout=timeout)
        body = resp.json() if resp.status_code == 200 else None
        return body if isinstance(body, dict) else None
    except Exception:  # noqa: BLE001
        log.warning("market %s fetch failed (%s)", endpoint, query, exc_info=True)
        return None


def fetch_window(symbol, start, end, *, timeout=20.0):
    """Schwab's 5-minute candles for ``symbol`` between two aware instants,
    extended hours included, or None when the fetch failed. Never raises.

    For ``/ES`` this runs all night, with volume; a stock has none between 19:00
    and 06:00 Central (measured 2026-12-13)."""
    body = _ask_schwab("/pricehistory", (
        f"symbol={symbol},frequencyType=minute,frequency=5,"
        f"startDate={int(start.timestamp() * 1000)},endDate={int(end.timestamp() * 1000)},"
        f"needExtendedHoursData=true"), timeout)
    candles = (body or {}).get("candles")
    return candles if isinstance(candles, list) else None


def fetch_full_quote(symbol, *, timeout=8.0):
    """Every block of Schwab's quote for ``symbol``, or None. Never raises.

    The proxy's ``/quotes`` route asks for the ``quote`` block alone; the live
    overnight price is in ``extended``. One symbol, no ``fields``: ``/passthrough``
    splits its parameters on commas."""
    block = (_ask_schwab("/quotes", f"symbols={symbol}", timeout) or {}).get(symbol)
    return block if isinstance(block, dict) else None


def fetch_daily(symbol, *, period_type="year", period=20, timeout=20.0):
    """Schwab's DAILY candles for ``symbol`` through the proxy's ``/pricehistory``,
    or None when the fetch failed. Never raises.

    A daily series with no ``endDate`` ends at the previous session's bar, which
    is what the breadth history wants: it reads today's row from the closing
    quotes and corrects it from this series the next morning."""
    try:
        resp = _SESSION.get(f"{PROXY_URL}/pricehistory",
                            params={"symbol": symbol, "periodType": period_type,
                                    "period": int(period), "frequencyType": "daily",
                                    "frequency": 1},
                            timeout=timeout)
        if resp.status_code != 200:
            return None
        candles = (resp.json() or {}).get("candles")
        return candles if isinstance(candles, list) else None
    except Exception:  # noqa: BLE001
        log.warning("market daily /pricehistory fetch failed for %s", symbol, exc_info=True)
        return None


# Version-gated memo: read_sector_pcr runs every ~2s poll but the composite it
# reads changes only every ~120s. Deserialize the full payload only when the
# composite's version moves; otherwise serve the cached float off a cheap :ver
# probe (avoids a full JSON deserialize of the composite ~every poll).
_PCR_CACHE = {"ver": None, "pcr": None}


def reset_pcr_cache():
    """Drop the version-gated sector-pcr memo (test helper)."""
    _PCR_CACHE.update(ver=None, pcr=None)


def read_sector_pcr(bus):
    """Cap-weighted sector put/call ratio from cache:sentiment:composite, or None."""
    try:
        ver = bus.cache_version(CACHE_SENTIMENT)
        if ver is not None and ver == _PCR_CACHE["ver"]:
            return _PCR_CACHE["pcr"]
        env = bus.cache_get(CACHE_SENTIMENT)
        if not env:
            _PCR_CACHE.update(ver=ver, pcr=None)
            return None
        live = (env.payload or {}).get("live") or {}
        pcr = live.get("sector_pcr")
        val = float(pcr) if pcr not in (None, "") else None
        _PCR_CACHE.update(ver=ver, pcr=val)
        return val
    except Exception:  # noqa: BLE001
        return None


# Version-gated memo for the net-premium aggregate (mirrors _PCR_CACHE): the
# matrix bumps ~every minute but we only need to re-read the `premium` block when
# its version moves. Off a cheap :ver probe otherwise.
_NETPREM_CACHE = {"ver": None, "prem": None}


def reset_net_prem_cache():
    """Drop the version-gated net-premium memo (test helper)."""
    _NETPREM_CACHE.update(ver=None, prem=None)


def read_net_prem(bus):
    """Dollar-weighted call/put premium skew aggregate from cache:options:matrix
    (``premium`` block, built by options_svc.matrix.market_premium_aggregate), or
    None. Defensive — a missing/cold options service degrades to None."""
    try:
        ver = bus.cache_version(CACHE_MATRIX)
        if ver is not None and ver == _NETPREM_CACHE["ver"]:
            return _NETPREM_CACHE["prem"]
        env = bus.cache_get(CACHE_MATRIX)
        if not env:
            _NETPREM_CACHE.update(ver=ver, prem=None)
            return None
        prem = (env.payload or {}).get("premium")
        val = prem if isinstance(prem, dict) else None
        _NETPREM_CACHE.update(ver=ver, prem=val)
        return val
    except Exception:  # noqa: BLE001
        return None


def symbol_premium_skew(call, put):
    """Signed call/put PREMIUM skew (%) = (call−put)/(call+put)·100, or None when
    no premium has accrued (both ~0). Positive = more money through calls."""
    try:
        c = float(call or 0.0)
        p = float(put or 0.0)
    except (TypeError, ValueError):
        return None
    total = c + p
    if total <= 0:
        return None
    return round((c - p) / total * 100.0, 1)


# Version-gated memo for the per-symbol raw premium map (mirrors _NETPREM_CACHE).
_SYMPREM_CACHE = {"ver": None, "map": None}


def reset_symbol_premiums_cache():
    """Drop the version-gated per-symbol premium memo (test helper)."""
    _SYMPREM_CACHE.update(ver=None, map=None)


def read_symbol_premiums(bus):
    """{symbol: (call_prem, put_prem)} from cache:options:matrix rows, or {}.

    Feeds the per-symbol premium sublines + the BIG10 basket aggregate. Defensive —
    a missing/cold options service degrades to {}."""
    try:
        ver = bus.cache_version(CACHE_MATRIX)
        if ver is not None and ver == _SYMPREM_CACHE["ver"]:
            return _SYMPREM_CACHE["map"] or {}
        env = bus.cache_get(CACHE_MATRIX)
        if not env:
            _SYMPREM_CACHE.update(ver=ver, map={})
            return {}
        out = {}
        for r in (env.payload or {}).get("rows") or []:
            sym = r.get("symbol")
            if sym is not None:
                out[sym] = (r.get("call_prem"), r.get("put_prem"))
        _SYMPREM_CACHE.update(ver=ver, map=out)
        return out
    except Exception:  # noqa: BLE001
        return {}


def _leg(raw, sym):
    q = raw.get(sym)
    if not q:
        return None
    return classify.normalize_quote(q)


def _tile_base(entry):
    t = {"display": entry["display"], "description": entry["description"],
         "category": entry["category"], "polarity": entry["polarity"],
         "value_only": entry["value_only"]}
    if entry.get("label"):      # the name the page prints in place of the symbol
        t["label"] = entry["label"]
    return t


_PLAIN_TICKER = re.compile(r"^[A-Z][A-Z.]{0,5}$")


def chart_symbol(entry, cfg):
    """The TradingView name a tile's hover chart shows, or None for no chart.

    A tile is keyed by its futures root (stable across a roll) or its display.
    The operator's ``[symbols]`` map wins (``""`` = no chart); otherwise only a
    plain quoted ticker passes through, so a ``$``-index or a derived tile
    never charts a wrong instrument."""
    if not cfg.get("enabled"):
        return None
    key = entry.get("future_root") or entry["display"]
    mapped = (cfg.get("symbols") or {}).get(key)
    if mapped is not None:
        return mapped or None
    sym = entry.get("quote_symbol")
    if entry.get("kind") == "quote" and isinstance(sym, str) and _PLAIN_TICKER.match(sym):
        return sym
    return None


def _attach_prem(t, e, symbol_prem):
    """Attach a per-symbol call/put premium skew (``prem_skew_pct``) to a tile
    flagged ``prem`` in the symbol map. A quote tile looks itself up by
    ``quote_symbol``; a basket (BIG10) dollar-weight-aggregates its members
    (Σcall/Σput over whichever are present). ``None`` when no premium is
    available (e.g. a name not in the collected universe)."""
    symbol_prem = symbol_prem or {}
    if e["kind"] == "basket":
        c_sum = p_sum = 0.0
        for m in e.get("basket", ()):
            c, p = symbol_prem.get(m, (None, None))
            c_sum += float(c or 0.0)
            p_sum += float(p or 0.0)
        t["prem_skew_pct"] = symbol_premium_skew(c_sum, p_sum)
    else:
        c, p = symbol_prem.get(e.get("quote_symbol"), (None, None))
        t["prem_skew_pct"] = symbol_premium_skew(c, p)


def rank_tiles(tiles):
    """PURE: order one frame's tiles as a leaderboard — best day %-move first.

    Three bands, in order: composite BASKET tiles (BIG10) pinned leftmost, then
    quoted tiles descending by ``change_pct``, then tiles with no percentage to
    rank on (no-data, or a value-only internal). ``sorted`` is stable, so within
    a band the curated symbol-map order survives — equal movers don't jitter
    between polls.

    The basket is PINNED rather than sorted because it carries a ``change_pct``
    of its own (its members' average), which would otherwise drop it into the
    middle of the very constituents it summarizes.
    """
    def key(t):
        if t.get("basket"):
            return (0, 0.0)
        pct = t.get("change_pct")
        try:
            return (1, -float(pct))
        except (TypeError, ValueError):
            return (2, 0.0)

    return sorted(tiles, key=key)


def build_dashboard(raw, *, sector_pcr, proxy_up, net_prem=None, symbol_prem=None,
                    entries=None, charts_cfg=None):
    """Assemble the ordered categories→tiles payload (pure).

    ``net_prem`` = the dollar-weighted call/put premium skew aggregate
    (``matrix.market_premium_aggregate`` output, or None) feeding the Net Prem
    external tile. ``symbol_prem`` = ``{symbol: (call, put)}`` (from the matrix
    rows) feeding the per-symbol premium sublines on ``prem``-flagged tiles.
    ``entries`` = the ``symbols.symbol_map()`` result ``raw`` was fetched for
    (default: today's), so the futures tiles are labelled with the contract
    that was actually quoted."""
    if entries is None:
        entries = symbols.symbol_map()
    if charts_cfg is None:
        charts_cfg = market_charts_config.load()
    tiles_by_cat = {c: [] for c in symbols.CATEGORY_ORDER}
    for e in entries:
        t = _tile_base(e)
        tile_key = e.get("future_root") or e["display"]
        t["chart_symbol"] = chart_symbol(e, charts_cfg)
        t["chart_embed"] = (t["chart_symbol"] is not None and
                            tile_key not in (charts_cfg.get("link_only") or ()))
        if e["kind"] == "quote":
            n = _leg(raw, e["quote_symbol"])
            if n is None:
                t.update(last=None, change=None, change_pct=None, color_state="no_data")
            else:
                last, chg, pct = n
                drive = last if e["value_only"] else pct
                t.update(last=last, change=None if e["value_only"] else chg,
                         change_pct=None if e["value_only"] else pct,
                         color_state=classify.color_state(
                             drive, polarity=e["polarity"], value_only=e["value_only"]))
        elif e["kind"] == "spread":
            a, b, mode = e["spread"]
            la, lb = _leg(raw, a), _leg(raw, b)
            if la is None or lb is None:
                t.update(last=None, change=None, change_pct=None, color_state="no_data")
            else:
                last, chg, pct = classify.spread_value(mode, la, lb)
                if mode == "diff_last":
                    # A signed COUNT spread ($ADVN-$DECN): the count isn't a %, so
                    # color by SIGN (single intensity, value_only path) and display
                    # the level only — NOT the pct thresholds (else it's always
                    # "strong"). Mark value_only so tile_text shows the level, no %.
                    t["value_only"] = True
                    t.update(last=last, change=None, change_pct=None,
                             color_state=classify.color_state(
                                 chg, polarity=e["polarity"], value_only=True))
                else:  # diff_pct (HYG-LQD): a real percentage-point spread
                    t.update(last=last, change=None, change_pct=pct,
                             color_state=classify.color_state(pct, polarity=e["polarity"]))
        elif e["kind"] == "external":
            if e["source"] == "options_net_prem":  # dollar-weighted premium skew
                skew_pct = (net_prem or {}).get("skew_pct") if isinstance(net_prem, dict) else None
                if skew_pct is None:
                    t.update(last=None, change=None, change_pct=None, color_state="no_data")
                else:
                    # Carry the raw aggregate on the tile; the page's tile_text
                    # renders "Call 49%"/"Put 22%" + the net-$ subline (Tier-1
                    # formatting). Color by sign (single mild intensity), like
                    # the sibling Put/Call tile.
                    t.update(net_prem=True, skew_pct=skew_pct,
                             net_m=(net_prem or {}).get("net_m"),
                             symbols=(net_prem or {}).get("symbols"),
                             last=None, change=None, change_pct=None,
                             color_state=classify.color_state(
                                 skew_pct, polarity=e["polarity"], value_only=True))
            else:  # sentiment put/call
                if sector_pcr is None:
                    t.update(last=None, change=None, change_pct=None, color_state="no_data")
                else:
                    dev = sector_pcr - _PCR_BASELINE
                    t.update(last=sector_pcr, change=None, change_pct=None,
                             color_state=classify.color_state(
                                 dev, polarity=e["polarity"], value_only=True))
        elif e["kind"] == "basket":  # equal-weighted composite (BIG10): avg %chg + breadth
            pcts = [n[2] for n in (_leg(raw, m) for m in e.get("basket", ())) if n is not None]
            if not pcts:
                t.update(last=None, change=None, change_pct=None, color_state="no_data")
            else:
                avg = sum(pcts) / len(pcts)
                up = sum(1 for p in pcts if p > 0)
                t.update(last=None, change=None, change_pct=avg,
                         basket=True, avg_pct=avg, breadth_text=f"{up}/{len(pcts)} up",
                         color_state=classify.color_state(avg, polarity=e["polarity"]))
        if e.get("prem"):
            _attach_prem(t, e, symbol_prem)
        tiles_by_cat[e["category"]].append(t)

    for c in symbols.SORTED_CATEGORIES:
        if tiles_by_cat.get(c):
            tiles_by_cat[c] = rank_tiles(tiles_by_cat[c])
    categories = [{"category": c, "tiles": tiles_by_cat[c]}
                  for c in symbols.CATEGORY_ORDER if tiles_by_cat[c]]
    chart = {k: charts_cfg.get(k, market_charts_config.DEFAULTS[k]) for k in
             ("enabled", "interval", "theme", "hover_delay_ms", "timezone")}
    return {"categories": categories, "proxy_up": proxy_up, "errors": [],
            "chart": chart}


# The futures_ref store, loaded from Redis on first use, and the
# (symbol, session) pairs already reported as uncorrected - once each, not
# every three seconds.
_FUT_REF = {"store": None}
_FUT_REF_REPORTED = set()


def reset_futures_ref():
    """Drop the in-memory futures reference store (test helper)."""
    _FUT_REF["store"] = None
    _FUT_REF_REPORTED.clear()


def _futures_store(bus):
    if _FUT_REF["store"] is None:
        store = {}
        try:
            env = bus.cache_get(CACHE_FUTURES_REF)
            payload = (env.payload or {}) if env else {}
            store = {k: dict(v) for k, v in (payload.get("contracts") or {}).items()
                     if isinstance(v, dict)}
        except Exception:  # noqa: BLE001
            _degrade.degraded("market.futures_ref", detail="load")
        _FUT_REF["store"] = store
    return _FUT_REF["store"]


def correct_futures(bus, raw, entries, now=None):
    """Correct the futures quotes in ``raw`` for Schwab's stale reference
    after the 17:00 CT reopen (see ``futures_ref``). Never raises: on any
    failure the quotes go through as Schwab sent them."""
    syms = [e["quote_symbol"] for e in entries
            if e.get("future_root") and e.get("quote_symbol")]
    if not syms or not raw:
        return raw
    if now is None:
        now = datetime.now(futures_ref.CT)
    try:
        store = _futures_store(bus)
        before = {k: dict(v) for k, v in store.items()}
        out, missing = futures_ref.apply(raw, syms, store, now)
        if store != before:
            bus.cache_set(CACHE_FUTURES_REF, {"contracts": store}, skip_unchanged=True)
        session = futures_ref.last_ended_session(now).isoformat()
        for sym in missing:
            if (sym, session) not in _FUT_REF_REPORTED:
                _FUT_REF_REPORTED.add((sym, session))
                _degrade.degraded("market.futures_prior_close", exc_info=False,
                                  detail=f"{sym}: no close captured for {session}; "
                                         "showing Schwab's change")
        return out
    except Exception:  # noqa: BLE001
        _degrade.degraded("market.futures_prior_close")
        return raw


def _held_symbols(bus) -> list:
    try:
        return held_quotes.symbols(bus)
    except Exception:  # noqa: BLE001
        _degrade.degraded("market.held_quotes")
        return []


def _publish_held(bus, raw, held) -> None:
    try:
        held_quotes.publish(bus, raw, held)
    except Exception:  # noqa: BLE001
        _degrade.degraded("market.held_quotes")
    try:
        held_lines.observe(raw, held)
    except Exception:  # noqa: BLE001
        _degrade.degraded("market.held_lines")


def collect(bus):
    """Fetch + build the full dashboard payload (the scheduler's per-tick call)."""
    # Resolved ONCE per poll: the futures tiles follow the front-month contract,
    # and the fetch and the build must agree on which one that is.
    entries = symbols.symbol_map()
    wanted = symbols.quote_symbols(entries)
    # The Symbol Snapshot's held symbols ride this ONE request (held_quotes):
    # never a second request, and never able to break the dashboard.
    held = _held_symbols(bus)
    asked = set(wanted)
    raw = fetch_raw_quotes(wanted + [s for s in held if s not in asked])
    _publish_held(bus, raw, held)
    raw = correct_futures(bus, raw, entries)
    pcr = read_sector_pcr(bus)
    net_prem = read_net_prem(bus)
    symbol_prem = read_symbol_premiums(bus)
    proxy_up = bool(raw) or bool(_proxy.health().get("up"))
    return build_dashboard(raw, sector_pcr=pcr, proxy_up=proxy_up,
                           net_prem=net_prem, symbol_prem=symbol_prem,
                           entries=entries)
