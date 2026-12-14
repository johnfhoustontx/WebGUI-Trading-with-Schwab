from datetime import date

from shared.bus import Bus
from shared import futures

from services.market_svc import compute, symbols

# ``_raw()`` below quotes the September 2026 future, so the test that reads the
# futures tile resolves the symbol map on a date that contract was the front month.
_SEP_2026 = date(2026, 9, 1)


def _raw():
    return {
        "$VIX": {"assetMainType": "INDEX",
                 "quote": {"lastPrice": 16.13, "netChange": 0.56, "netPercentChange": 3.6}},
        "$SPX": {"assetMainType": "INDEX",
                 "quote": {"lastPrice": 7503.85, "netChange": -33.6, "netPercentChange": -0.44}},
        "/ESU26": {"assetMainType": "FUTURE",
                   "quote": {"lastPrice": 7560.75, "netChange": 9.5,
                             "futurePercentChange": 0.126, "closePrice": 7551.25}},
        "$ADVN": {"assetMainType": "EQUITY",
                  "quote": {"lastPrice": 1160.0, "netPercentChange": 0.0, "closePrice": 0.0}},
        "$DECN": {"assetMainType": "EQUITY",
                  "quote": {"lastPrice": 1625.0, "netPercentChange": 0.0, "closePrice": 0.0}},
        "HYG": {"assetMainType": "EQUITY", "quote": {"lastPrice": 81.0, "netPercentChange": 0.5}},
        "LQD": {"assetMainType": "EQUITY", "quote": {"lastPrice": 110.0, "netPercentChange": 0.2}},
        "UUP": {"assetMainType": "EQUITY", "quote": {"lastPrice": 28.4, "netPercentChange": 0.26}},
        "errors": {"invalidSymbols": ["NOPE"]},
    }


def _mag_raw():
    px = {"NVDA": -1.0, "MSFT": 0.6, "GOOGL": -0.4, "AMZN": 0.0,
          "META": 3.0, "AAPL": -0.6, "TSLA": 0.4}
    return {s: {"assetMainType": "EQUITY", "quote": {"lastPrice": 100.0, "netPercentChange": p}}
            for s, p in px.items()}


def test_mag7_basket_avg_and_breadth():
    d = compute.build_dashboard(_mag_raw(), sector_pcr=None, proxy_up=True)
    tiles = {t["display"]: t for c in d["categories"] for t in c["tiles"]}
    mag = tiles["BIG10"]
    expected_avg = (-1.0 + 0.6 - 0.4 + 0.0 + 3.0 - 0.6 + 0.4) / 7   # +0.2857
    assert round(mag["change_pct"], 4) == round(expected_avg, 4)
    assert mag["avg_pct"] == mag["change_pct"]
    assert mag["breadth_text"] == "3/7 up"          # MSFT, META, TSLA > 0
    assert mag["basket"] is True
    assert mag["color_state"] == "risk_on_mild"     # +0.29% avg
    # each constituent is also its own tile in the frame
    assert tiles["NVDA"]["change_pct"] == -1.0


def test_mag7_basket_aggregates_all_ten_members():
    # All 10 present -> avg + breadth span 10 (the 7 + AVGO/PLTR/AMD).
    px = {"NVDA": 1.0, "MSFT": 1.0, "GOOGL": 1.0, "AMZN": 1.0, "META": 1.0,
          "AAPL": 1.0, "TSLA": 1.0, "AVGO": 1.0, "PLTR": -3.0, "AMD": -1.0}
    raw = {s: {"assetMainType": "EQUITY", "quote": {"lastPrice": 100.0, "netPercentChange": p}}
           for s, p in px.items()}
    d = compute.build_dashboard(raw, sector_pcr=None, proxy_up=True)
    mag = {t["display"]: t for c in d["categories"] for t in c["tiles"]}["BIG10"]
    assert mag["breadth_text"] == "8/10 up"          # 8 of the 10 are green
    assert round(mag["avg_pct"], 4) == round(sum(px.values()) / 10, 4)


def test_mag7_no_data_when_members_absent():
    d = compute.build_dashboard({}, sector_pcr=None, proxy_up=True)
    tiles = {t["display"]: t for c in d["categories"] for t in c["tiles"]}
    assert tiles["BIG10"]["color_state"] == "no_data"


def test_build_dashboard_shapes_categories_in_order():
    d = compute.build_dashboard(_raw(), sector_pcr=0.99, proxy_up=True)
    cats = [c["category"] for c in d["categories"]]
    assert cats[0] == "Sectors"             # frame order preserved
    assert d["proxy_up"] is True
    assert "errors" not in {c["category"] for c in d["categories"]}


def test_vix_tile_is_risk_off_and_spx_risk_off_down():
    d = compute.build_dashboard(_raw(), sector_pcr=0.99, proxy_up=True,
                                entries=symbols.symbol_map(_SEP_2026))
    tiles = {t["display"]: t for c in d["categories"] for t in c["tiles"]}
    assert tiles["VIX"]["color_state"] == "risk_off_strong"   # +3.6% inverted
    assert tiles["SPX"]["color_state"] == "risk_off_mild"     # -0.44% normal
    assert tiles["/ES[U26]"]["color_state"] == "risk_on_mild" # +0.126% future


def test_spread_tile_computed():
    d = compute.build_dashboard(_raw(), sector_pcr=0.99, proxy_up=True)
    tiles = {t["display"]: t for c in d["categories"] for t in c["tiles"]}
    # $ADVN-$DECN net-breadth spread is colored by SIGN (a count, not a %).
    assert tiles["$ADVN-$DECN"]["last"] == -465.0            # 1160 - 1625
    assert tiles["$ADVN-$DECN"]["color_state"] == "risk_off_mild"
    # HYG-LQD was intentionally removed (redundant with the individual HYG/LQD tiles).
    assert "HYG-LQD" not in tiles


def test_putcall_tile_from_sentiment_pcr_inverted():
    d = compute.build_dashboard(_raw(), sector_pcr=1.10, proxy_up=True)
    tiles = {t["display"]: t for c in d["categories"] for t in c["tiles"]}
    pc = tiles["Put/Call"]
    assert round(pc["last"], 2) == 1.10
    assert pc["color_state"] == "risk_off_mild"   # pcr>1 = more puts = risk-off


def test_net_prem_tile_call_heavy_is_risk_on():
    agg = {"skew_pct": 49.0, "net_m": 2983.3, "symbols": 44}
    d = compute.build_dashboard(_raw(), sector_pcr=0.99, proxy_up=True, net_prem=agg)
    tiles = {t["display"]: t for c in d["categories"] for t in c["tiles"]}
    np_ = tiles["Net Prem"]
    assert np_["net_prem"] is True
    assert np_["skew_pct"] == 49.0 and np_["net_m"] == 2983.3 and np_["symbols"] == 44
    assert np_["color_state"] == "risk_on_mild"     # call-money dominant = green


def test_net_prem_tile_put_heavy_is_risk_off():
    d = compute.build_dashboard(_raw(), sector_pcr=0.99, proxy_up=True,
                                net_prem={"skew_pct": -22.0, "net_m": -540.0, "symbols": 40})
    tiles = {t["display"]: t for c in d["categories"] for t in c["tiles"]}
    assert tiles["Net Prem"]["color_state"] == "risk_off_mild"


def test_net_prem_tile_no_data_when_missing():
    # None aggregate, or skew_pct None (no premium yet) -> no_data tile.
    for agg in (None, {"skew_pct": None, "net_m": 0.0, "symbols": 0}):
        d = compute.build_dashboard(_raw(), sector_pcr=0.99, proxy_up=True, net_prem=agg)
        tiles = {t["display"]: t for c in d["categories"] for t in c["tiles"]}
        assert tiles["Net Prem"]["color_state"] == "no_data"


def test_net_prem_tile_shares_options_sentiment_category():
    d = compute.build_dashboard(_raw(), sector_pcr=0.99, proxy_up=True,
                                net_prem={"skew_pct": 10.0, "net_m": 100.0, "symbols": 44})
    cat = next(c for c in d["categories"] if c["category"] == "Options Sentiment")
    displays = [t["display"] for t in cat["tiles"]]
    assert "Put/Call" in displays and "Net Prem" in displays


def test_read_net_prem():
    bus = Bus()
    compute.reset_net_prem_cache()
    bus.cache_set("cache:options:matrix",
                  {"rows": [], "premium": {"skew_pct": 49.3, "net_m": 2983.3, "symbols": 44}})
    assert compute.read_net_prem(bus) == {"skew_pct": 49.3, "net_m": 2983.3, "symbols": 44}


def test_read_net_prem_missing_is_none():
    bus = Bus()
    compute.reset_net_prem_cache()
    assert compute.read_net_prem(bus) is None                 # no matrix key
    bus.cache_set("cache:options:matrix", {"rows": []})       # no premium block
    compute.reset_net_prem_cache()
    assert compute.read_net_prem(bus) is None


def test_symbol_premium_skew():
    assert compute.symbol_premium_skew(600_000.0, 240_000.0) == 42.9   # (6-2.4)/8.4
    assert compute.symbol_premium_skew(1.0, 3.0) == -50.0              # put-heavy
    assert compute.symbol_premium_skew(0.0, 0.0) is None               # no premium
    assert compute.symbol_premium_skew(None, None) is None


def test_per_symbol_prem_subline_on_flagged_tiles():
    sp = {"$SPX": (600_000_000.0, 240_000_000.0), "SPY": (2.0e8, 2.0e8),
          "DIA": (None, None)}
    d = compute.build_dashboard(_raw(), sector_pcr=0.99, proxy_up=True, symbol_prem=sp)
    tiles = {t["display"]: t for c in d["categories"] for t in c["tiles"]}
    assert tiles["SPX"]["prem_skew_pct"] == 42.9         # call-heavy
    assert tiles["SPY"]["prem_skew_pct"] == 0.0          # even (both 200M)
    assert tiles["DIA"]["prem_skew_pct"] is None         # no premium collected
    # a NON-flagged tile carries no prem key at all
    assert "prem_skew_pct" not in tiles["RSP"]


def test_mag7_basket_prem_is_dollar_weighted_net_of_members():
    # Members: big call-heavy NVDA + small put-heavy MSFT -> net still call-heavy.
    sp = {"NVDA": (900_000_000.0, 100_000_000.0), "MSFT": (1_000.0, 9_000.0)}
    d = compute.build_dashboard(_mag_raw(), sector_pcr=None, proxy_up=True, symbol_prem=sp)
    mag7 = next(t for c in d["categories"] for t in c["tiles"] if t["display"] == "BIG10")
    # Σcall=900,001,000 Σput=100,009,000 -> skew ~ +80%
    assert mag7["prem_skew_pct"] is not None and mag7["prem_skew_pct"] > 70


def test_read_symbol_premiums():
    bus = Bus()
    compute.reset_symbol_premiums_cache()
    bus.cache_set("cache:options:matrix", {"rows": [
        {"symbol": "$SPX", "call_prem": 600.0, "put_prem": 240.0},
        {"symbol": "SPY", "call_prem": 200.0, "put_prem": 100.0}]})
    m = compute.read_symbol_premiums(bus)
    assert m["$SPX"] == (600.0, 240.0) and m["SPY"] == (200.0, 100.0)


def test_read_symbol_premiums_missing_is_empty():
    bus = Bus()
    compute.reset_symbol_premiums_cache()
    assert compute.read_symbol_premiums(bus) == {}


def test_read_sector_pcr():
    bus = Bus()  # fakeredis under pytest
    bus.cache_set("cache:sentiment:composite", {"live": {"sector_pcr": 0.97}})
    assert compute.read_sector_pcr(bus) == 0.97


def test_read_sector_pcr_version_gated(monkeypatch):
    """read_sector_pcr runs every ~2s poll but the composite changes every ~120s.
    It deserializes the full composite payload ONLY when the version changes;
    otherwise it serves the memoized float off a cheap :ver probe."""
    compute.reset_pcr_cache()
    bus = Bus()
    bus.cache_set("cache:sentiment:composite", {"live": {"sector_pcr": 0.97}})
    deserializes = {"n": 0}
    real_get = bus.cache_get

    def counting_get(key):
        if key == compute.CACHE_SENTIMENT:
            deserializes["n"] += 1
        return real_get(key)

    monkeypatch.setattr(bus, "cache_get", counting_get)
    assert compute.read_sector_pcr(bus) == 0.97
    assert compute.read_sector_pcr(bus) == 0.97   # unchanged version -> memoized
    assert deserializes["n"] == 1                  # payload deserialized once
    bus.cache_set("cache:sentiment:composite", {"live": {"sector_pcr": 0.80}})
    assert compute.read_sector_pcr(bus) == 0.80    # version bumped -> re-read
    assert deserializes["n"] == 2


def test_read_sector_pcr_missing_key_is_none():
    compute.reset_pcr_cache()
    bus = Bus()  # no cache:sentiment:composite seeded
    assert compute.read_sector_pcr(bus) is None


def test_read_sector_pcr_missing_or_empty_value_is_none():
    for val in (None, ""):
        bus = Bus()
        bus.cache_set("cache:sentiment:composite", {"live": {"sector_pcr": val}})
        assert compute.read_sector_pcr(bus) is None
    # live present but sector_pcr key absent entirely
    bus = Bus()
    bus.cache_set("cache:sentiment:composite", {"live": {}})
    assert compute.read_sector_pcr(bus) is None


def test_missing_symbol_is_no_data_not_a_crash():
    raw = _raw()
    del raw["$SPX"]
    d = compute.build_dashboard(raw, sector_pcr=None, proxy_up=True)
    tiles = {t["display"]: t for c in d["categories"] for t in c["tiles"]}
    assert tiles["SPX"]["color_state"] == "no_data"
    assert tiles["Put/Call"]["color_state"] == "no_data"  # pcr None


# ---------------------------------------------------------------------------
# Leaderboard frames — the four categories in symbols.SORTED_CATEGORIES are
# emitted ranked by day %-change (descending), so the strongest name sits
# top-left. Everything else keeps its curated symbol-map order.
# ---------------------------------------------------------------------------

def _pct_raw(px):
    return {s: {"assetMainType": "EQUITY", "quote": {"lastPrice": 100.0, "netPercentChange": p}}
            for s, p in px.items()}


def _frame(d, category):
    return [t["display"] for c in d["categories"] if c["category"] == category
            for t in c["tiles"]]


def test_sector_frame_ranked_desc_by_day_pct():
    d = compute.build_dashboard(_pct_raw({"XLB": -0.5, "XLE": 2.0, "XLK": 0.3}),
                                sector_pcr=None, proxy_up=True)
    assert _frame(d, "Sectors")[:3] == ["XLE", "XLK", "XLB"]


def test_thematic_frame_ranked_desc_by_day_pct():
    d = compute.build_dashboard(_pct_raw({"SMH": 1.1, "XBI": -2.0, "IGV": 3.4}),
                                sector_pcr=None, proxy_up=True)
    assert _frame(d, "Industries")[:3] == ["IGV", "SMH", "XBI"]


def test_countries_frame_ranked_desc_by_day_pct():
    d = compute.build_dashboard(_pct_raw({"EWJ": 0.2, "EWZ": 1.9, "MCHI": -1.4}),
                                sector_pcr=None, proxy_up=True)
    assert _frame(d, "Countries")[:3] == ["EWZ", "EWJ", "MCHI"]


def test_top10_frame_ranked_with_big10_pinned_leftmost():
    # BIG10 carries its own change_pct (the members' average), which here lands
    # BETWEEN two constituents — so it can only stay leftmost if it is PINNED,
    # not merely sorted.
    d = compute.build_dashboard(_pct_raw({"NVDA": 1.0, "MSFT": 3.0, "AAPL": -2.0}),
                                sector_pcr=None, proxy_up=True)
    frame = _frame(d, "Top 10")
    big10 = {t["display"]: t for c in d["categories"] for t in c["tiles"]}["BIG10"]
    assert 1.0 > big10["change_pct"] > -2.0        # would sort 2nd on value alone
    assert frame[:4] == ["BIG10", "MSFT", "NVDA", "AAPL"]


def test_ranked_frames_put_no_data_tiles_last():
    d = compute.build_dashboard(_pct_raw({"XLU": -3.0}), sector_pcr=None, proxy_up=True)
    frame = _frame(d, "Sectors")
    assert frame[0] == "XLU"                       # the only quoted tile leads
    assert len(frame) == 11                        # every sector tile still present
    # the 10 unquoted ones trail, in their curated symbol-map order
    assert frame[1:] == ["XLB", "XLC", "XLE", "XLF", "XLI",
                         "XLK", "XLP", "XLRE", "XLV", "XLY"]


def test_broad_market_frame_ranked_desc_by_day_pct():
    # Broad Market became a leaderboard on 2026-08-19: the frame reads
    # strongest-first, so a big QQQ move DOES move it to the head.
    d = compute.build_dashboard(_pct_raw({"SPY": -1.0, "QQQ": 2.0, "IWM": 0.5}),
                                sector_pcr=None, proxy_up=True)
    frame = _frame(d, "Broad Market")
    assert frame[:3] == ["QQQ", "IWM", "SPY"]
    assert sorted(frame) == sorted(["SPY", "DIA", "QQQ", "IWM", "RSP", "QQEW"])


def test_unranked_frames_keep_symbol_map_order():
    # Cash Index ETF pairs with Index Futures and Volatility reads VIX then
    # its tenors — those orders ARE the information, so they never rank.
    d = compute.build_dashboard(_pct_raw({"$SPX": -1.0, "$NDX": 2.0}),
                                sector_pcr=None, proxy_up=True)
    assert _frame(d, "Cash Index ETF") == ["SPX", "NDX"]


def test_ranked_frames_are_exactly_the_five_requested():
    from services.market_svc import symbols
    assert symbols.SORTED_CATEGORIES == ("Broad Market", "Top 10", "Sectors",
                                         "Industries", "Countries")
    # every ranked category is a real frame (a typo would silently rank nothing)
    assert set(symbols.SORTED_CATEGORIES) <= set(symbols.CATEGORY_ORDER)


# ── fetch_raw_quotes: what the 3-second poll sends the proxy ────────────────

class _QuoteResp:
    status_code = 200

    def json(self):
        return {"SPY": {"quote": {"lastPrice": 500.0}}}


def _record_get(monkeypatch):
    sent = []

    def fake_get(url, **kwargs):
        sent.append((url, kwargs))
        return _QuoteResp()
    monkeypatch.setattr(compute._SESSION, "get", fake_get)
    return sent


def test_fetch_raw_quotes_asks_for_a_quote_at_most_one_second_old(monkeypatch):
    # The poll runs every three seconds; with the proxy's default age limit it
    # would be handed its own previous answer once the local store is on.
    sent = _record_get(monkeypatch)
    assert compute.fetch_raw_quotes(["SPY", "$VIX"]) == {"SPY": {"quote": {"lastPrice": 500.0}}}
    url, kwargs = sent[0]
    assert url == f"{compute.PROXY_URL}/quotes"
    assert kwargs["params"] == {"symbols": "SPY,$VIX", "maxAge": 1}


def test_fetch_raw_quotes_names_itself_to_the_proxy(monkeypatch):
    # The header that reaches the proxy: the session's own, overlaid by any
    # passed on the call.
    sent = _record_get(monkeypatch)
    compute.fetch_raw_quotes(["SPY"])
    headers = {**compute._SESSION.headers, **(sent[0][1].get("headers") or {})}
    assert headers["X-Caller"] == "market_svc"


def test_a_dev_checkout_names_itself_apart_from_prod(monkeypatch):
    # Dev borrows prod's proxy. With a bare "market_svc" its requests would be
    # counted in the same row as prod's.
    import proxy_client
    monkeypatch.setattr(proxy_client, "IS_DEV", True)
    assert compute._new_session().headers["X-Caller"] == "dev.market_svc"


def test_the_caller_label_is_the_shared_clients_own(monkeypatch):
    import proxy_client
    monkeypatch.setattr(proxy_client, "caller_label", lambda name: f"<{name}>")
    assert compute._new_session().headers["X-Caller"] == "<market_svc>"


# ── the futures tiles across a contract roll ────────────────────────────────

def _future_quote(last=7001.25, pct=0.31):
    return {"assetMainType": "FUTURE",
            "quote": {"lastPrice": last, "netChange": 21.5,
                      "futurePercentChange": pct, "closePrice": last - 21.5}}


def _tiles(d):
    return {t["display"]: t for c in d["categories"] for t in c["tiles"]}


def test_after_the_roll_the_tile_reads_the_december_contract():
    raw = {"/ESZ26": _future_quote(), "/NQZ26": _future_quote(25800.0, -0.2)}
    d = compute.build_dashboard(raw, sector_pcr=None, proxy_up=True,
                                entries=symbols.symbol_map(date(2026, 10, 4)))
    es, nq = _tiles(d)["/ES[Z26]"], _tiles(d)["/NQ[Z26]"]
    assert es["last"] == 7001.25
    assert es["change_pct"] == 0.31                 # futurePercentChange, as-is
    assert es["color_state"] == "risk_on_mild"
    assert es["description"] == "E-mini S&P 500 future, Dec 2026"
    assert nq["color_state"] == "risk_off_mild"
    assert "/ES[U26]" not in _tiles(d)


def test_a_quote_for_the_expired_contract_does_not_fill_the_tile():
    """Nothing may fall back to the old symbol: a stale September quote sitting
    in the response must not be drawn under the December label."""
    d = compute.build_dashboard({"/ESU26": _future_quote()}, sector_pcr=None,
                                proxy_up=True,
                                entries=symbols.symbol_map(date(2026, 10, 4)))
    assert _tiles(d)["/ES[Z26]"]["color_state"] == "no_data"
    assert _tiles(d)["/ES[Z26]"]["last"] is None


def test_collect_asks_for_and_draws_the_same_contract(monkeypatch):
    """The whole path on the evening the tiles were seen blank: what the poll
    asks Schwab for and what it labels the answer with are one contract."""
    asked = []

    def fake_fetch(syms):
        asked.append(list(syms))
        return {s: _future_quote() for s in syms if s.startswith("/")}

    monkeypatch.setattr(compute, "fetch_raw_quotes", fake_fetch)
    monkeypatch.setattr(futures, "today_ct", lambda: date(2026, 10, 4))
    d = compute.collect(Bus(fake=True))
    assert "/ESZ26" in asked[0] and "/NQZ26" in asked[0]
    assert not [s for s in asked[0] if s.endswith("U26")]
    assert _tiles(d)["/ES[Z26]"]["last"] == 7001.25
    assert _tiles(d)["/NQ[Z26]"]["last"] == 7001.25


def test_collect_resolves_the_symbol_map_once_per_poll(monkeypatch):
    """The fetch and the build must not each read the calendar, or the poll that
    straddles a roll fetches one contract and labels the other."""
    calls = []
    real = symbols.symbol_map

    def counting(today=None):
        calls.append(today)
        return real(today)

    monkeypatch.setattr(symbols, "symbol_map", counting)
    monkeypatch.setattr(compute, "fetch_raw_quotes", lambda syms: {})
    monkeypatch.setattr(compute._proxy, "health", lambda: {"up": True})
    compute.collect(Bus(fake=True))
    assert len(calls) == 1


# ── frame order and sector names (2026-11-14) ───────────────────────────────
def test_frames_are_published_in_the_operators_order():
    d = compute.build_dashboard({}, sector_pcr=None, proxy_up=True)
    assert [c["category"] for c in d["categories"]] == [
        "Sectors", "Broad Market", "Top 10", "Industries", "Countries",
        "Index Futures", "Cash Index ETF", "Commodities",
        "Market Internals / Breadth", "Volatility", "Options Sentiment", "Currency",
        "Fixed Income / Credit", "Crypto / Alternatives"]


def test_a_sector_tile_is_published_with_its_name_and_other_tiles_without():
    d = compute.build_dashboard({}, sector_pcr=None, proxy_up=True)
    tiles = {t["display"]: t for c in d["categories"] for t in c["tiles"]}
    assert tiles["XLE"]["label"] == "Energy"
    assert "label" not in tiles["SPY"]


def test_the_volatility_frame_ends_with_the_dispersion_index():
    d = compute.build_dashboard({}, sector_pcr=None, proxy_up=True)
    assert _frame(d, "Volatility") == ["VIX", "VIX1D", "VIX3M", "SKEW", "DSPX"]


def test_fetch_daily_asks_the_proxy_for_daily_candles(monkeypatch):
    seen = {}

    class _Resp:
        status_code = 200
        def json(self): return {"candles": [{"datetime": 1, "close": 2.0}]}

    def fake_get(url, params=None, timeout=None):
        seen.update(url=url, params=params, timeout=timeout)
        return _Resp()

    monkeypatch.setattr(compute._SESSION, "get", fake_get)
    assert compute.fetch_daily("$ADVN", period_type="month", period=1) == [
        {"datetime": 1, "close": 2.0}]
    assert seen["url"].endswith("/pricehistory")
    assert seen["params"] == {"symbol": "$ADVN", "periodType": "month", "period": 1,
                              "frequencyType": "daily", "frequency": 1}


def test_fetch_daily_returns_none_on_failure(monkeypatch):
    def down(*a, **k): raise OSError("down")
    monkeypatch.setattr(compute._SESSION, "get", down)
    assert compute.fetch_daily("$ADVN") is None


def test_fetch_daily_returns_none_on_an_error_status(monkeypatch):
    class _Resp:
        status_code = 502
        def json(self): return {}
    monkeypatch.setattr(compute._SESSION, "get", lambda *a, **k: _Resp())
    assert compute.fetch_daily("$ADVN") is None


# ---- TradingView chart symbol on each tile --------------------------------

_CHART_CFG = {"enabled": True, "interval": "5", "theme": "dark",
              "hover_delay_ms": 500, "timezone": "America/Chicago", "symbols": {}}


def _entry(display=None, kind=None, root=None, entries=None):
    for e in entries if entries is not None else symbols.symbol_map():
        if display is not None and e["display"] == display:
            return e
        if kind is not None and e["kind"] == kind:
            return e
        if root is not None and e.get("future_root") == root:
            return e
    raise AssertionError("no such entry")


def test_plain_ticker_passes_through():
    assert compute.chart_symbol(_entry("SPY"), _CHART_CFG) == "SPY"
    assert compute.chart_symbol(_entry("XLE"), _CHART_CFG) == "XLE"


def test_mapped_index():
    cfg = dict(_CHART_CFG, symbols={"VIX": "CBOE:VIX"})
    assert compute.chart_symbol(_entry("VIX"), cfg) == "CBOE:VIX"


def test_futures_map_by_root_across_a_roll():
    cfg = dict(_CHART_CFG, symbols={"/ES": "CME_MINI:ES1!"})
    for day in (date(2026, 12, 20), date(2027, 3, 1)):
        e = _entry(root="/ES", entries=symbols.symbol_map(day))
        assert compute.chart_symbol(e, cfg) == "CME_MINI:ES1!"


def test_blank_mapping_and_unmapped_dollar_symbol_mean_no_chart():
    cfg = dict(_CHART_CFG, symbols={"Put/Call": ""})
    assert compute.chart_symbol(_entry("Put/Call"), cfg) is None
    foo = {"display": "FOO", "kind": "quote", "quote_symbol": "$FOO"}
    assert compute.chart_symbol(foo, _CHART_CFG) is None
    assert compute.chart_symbol(_entry(kind="spread"), _CHART_CFG) is None
    assert compute.chart_symbol(_entry(kind="basket"), _CHART_CFG) is None


def test_disabled_means_no_symbols():
    cfg = dict(_CHART_CFG, enabled=False)
    d = compute.build_dashboard(_raw(), sector_pcr=0.99, proxy_up=True, charts_cfg=cfg)
    tiles = [t for c in d["categories"] for t in c["tiles"]]
    assert tiles and all(t["chart_symbol"] is None for t in tiles)


def test_payload_carries_chart_settings():
    from shared.contracts.market import MarketDashboard
    d = compute.build_dashboard(_raw(), sector_pcr=0.99, proxy_up=True)
    assert d["chart"] == {"enabled": True, "interval": "5", "theme": "dark",
                          "hover_delay_ms": 500, "timezone": "America/Chicago"}
    assert MarketDashboard.model_validate(d).chart == d["chart"]


def test_chart_embed_false_for_link_only_and_unchartable():
    cfg = dict(_CHART_CFG, symbols={"VIX": "CBOE:VIX", "/ES": "CME_MINI:ES1!",
                                    "Put/Call": ""},
               link_only=["VIX", "/ES"])
    d = compute.build_dashboard(_raw(), sector_pcr=0.99, proxy_up=True, charts_cfg=cfg)
    tiles = {t["display"]: t for c in d["categories"] for t in c["tiles"]}
    assert tiles["VIX"]["chart_symbol"] == "CBOE:VIX"
    assert tiles["VIX"]["chart_embed"] is False
    assert tiles["SPY"]["chart_embed"] is True
    assert tiles["Put/Call"]["chart_embed"] is False
    es = [t for t in tiles.values() if t["display"].startswith("/ES")]
    assert es and es[0]["chart_symbol"] == "CME_MINI:ES1!" and es[0]["chart_embed"] is False


# ── one window of bars, one full quote (the overnight reading) ───────────────
class _Answer:
    def __init__(self, body, status=200):
        self._body, self.status_code = body, status

    def json(self):
        return self._body


def _asking(monkeypatch, answer):
    asked = []

    def get(url, params=None, timeout=None):
        asked.append(params)
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(compute._SESSION, "get", get)
    return asked


def test_fetch_window_asks_for_extended_hours_between_two_instants(monkeypatch):
    import datetime as dt
    asked = _asking(monkeypatch, _Answer({"candles": [{"close": 1}]}))
    a = dt.datetime(2026, 12, 9, 21, 0, tzinfo=dt.timezone.utc)
    got = compute.fetch_window("/ES", a, a + dt.timedelta(hours=1))
    assert got == [{"close": 1}]
    assert asked[0]["endpoint"] == "/pricehistory"
    ms = int(a.timestamp() * 1000)
    assert asked[0]["params"] == (
        f"symbol=/ES,frequencyType=minute,frequency=5,startDate={ms},"
        f"endDate={ms + 3600_000},needExtendedHoursData=true")


def test_fetch_full_quote_keeps_the_extended_block(monkeypatch):
    block = {"quote": {"lastPrice": 1}, "extended": {"lastPrice": 2}}
    asked = _asking(monkeypatch, _Answer({"SPY": block}))
    assert compute.fetch_full_quote("SPY") == block
    # No ``fields`` and one symbol: /passthrough splits its parameters on commas.
    assert asked == [{"endpoint": "/quotes", "params": "symbols=SPY"}]


def test_both_answer_none_when_the_proxy_does_not(monkeypatch):
    import datetime as dt
    a = dt.datetime(2026, 12, 9, 21, 0, tzinfo=dt.timezone.utc)
    for answer in (_Answer(None, 502), OSError("down"), _Answer({})):
        _asking(monkeypatch, answer)
        assert compute.fetch_window("/ES", a, a) is None
        assert compute.fetch_full_quote("SPY") is None
