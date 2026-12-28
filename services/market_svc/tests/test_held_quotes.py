"""The held symbols' quotes ride the Macro Board's one quote request."""
from datetime import date

from services.market_svc import compute, held_quotes
from shared import futures
from shared.bus import Bus


def _bus(symbols):
    bus = Bus(fake=True)
    bus.cache_set("cache:options:matrix", {"rows": [{"symbol": s} for s in symbols]})
    return bus


def _q(last, change=1.0, pct=0.5):
    return {"assetMainType": "EQUITY",
            "quote": {"lastPrice": last, "netChange": change,
                      "netPercentChange": pct}}


def test_build_keeps_only_held_symbols_with_a_usable_price():
    raw = {"TSLA": _q(393.52, 4.18, 1.07), "NVDA": {"quote": {}},
           "AMD": _q(float("nan")), "SPY": _q(600.0)}
    assert held_quotes.build(raw, ["TSLA", "NVDA", "AMD", "PLTR"]) == {
        "quotes": {"TSLA": {"last": 393.52, "change": 4.18, "change_pct": 1.07}}}


def test_symbols_are_the_matrix_rows_less_the_excluded(monkeypatch):
    monkeypatch.setattr(held_quotes.cfg, "config",
                        lambda: {"scope": {"exclude": ["$VIX"]}})
    assert held_quotes.symbols(Bus(fake=True)) == []     # no matrix published yet
    assert held_quotes.symbols(_bus(["TSLA", "$VIX", "PLTR"])) == ["TSLA", "PLTR"]


def test_one_poll_makes_one_request_that_carries_the_held_symbols(monkeypatch):
    asked = []

    def fake_fetch(syms):
        asked.append(list(syms))
        return {s: _q(100.0) for s in syms}

    monkeypatch.setattr(compute, "fetch_raw_quotes", fake_fetch)
    monkeypatch.setattr(futures, "today_ct", lambda: date(2026, 10, 4))
    bus = _bus(["PLTR", "SPY"])
    compute.collect(bus)
    assert len(asked) == 1
    assert "PLTR" in asked[0]
    assert asked[0].count("SPY") == 1          # already a Macro Board tile
    view = bus.cache_get("cache:market:held_quotes").payload
    assert view["quotes"]["PLTR"] == {"last": 100.0, "change": 1.0, "change_pct": 0.5}
    assert set(view["quotes"]) == {"PLTR", "SPY"}


def test_no_matrix_publishes_an_empty_set_and_asks_for_nothing_more(monkeypatch):
    asked = []
    monkeypatch.setattr(compute, "fetch_raw_quotes",
                        lambda syms: asked.append(list(syms)) or {})
    monkeypatch.setattr(compute._proxy, "health", lambda: {"up": True})
    bus = Bus(fake=True)
    compute.collect(bus)
    from services.market_svc import symbols
    assert asked[0] == symbols.quote_symbols(symbols.symbol_map())
    assert bus.cache_get("cache:market:held_quotes").payload == {"quotes": {}}


def test_a_failing_publish_never_breaks_the_dashboard(monkeypatch):
    monkeypatch.setattr(compute, "fetch_raw_quotes", lambda syms: {})
    monkeypatch.setattr(compute._proxy, "health", lambda: {"up": True})

    def boom(bus):
        raise RuntimeError("redis")
    monkeypatch.setattr(held_quotes, "symbols", boom)
    assert "categories" in compute.collect(Bus(fake=True))


def test_the_matrix_is_parsed_once_per_version_not_once_per_poll(monkeypatch):
    """The poll runs every 3 seconds; the matrix is hundreds of KB."""
    monkeypatch.setattr(held_quotes.cfg, "config",
                        lambda: {"scope": {"exclude": ["$VIX"]}})
    bus = _bus(["TSLA", "$VIX"])
    gets = []
    real = bus.cache_get
    monkeypatch.setattr(bus, "cache_get", lambda key: gets.append(key) or real(key))
    assert held_quotes.symbols(bus) == ["TSLA"]
    assert held_quotes.symbols(bus) == ["TSLA"] and len(gets) == 1
    bus.cache_set("cache:options:matrix", {"rows": [{"symbol": "TSLA"}, {"symbol": "PLTR"}]})
    assert held_quotes.symbols(bus) == ["TSLA", "PLTR"] and len(gets) == 2
    held_quotes.symbols(bus).append("JUNK")     # a caller's list is its own
    assert held_quotes.symbols(bus) == ["TSLA", "PLTR"]
