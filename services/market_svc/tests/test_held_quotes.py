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


# ── the pre-market and post-market move ─────────────────────────────────────

def _ms(text):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    return int(datetime.fromisoformat(text).replace(
        tzinfo=ZoneInfo("America/Chicago")).timestamp() * 1000)


def _ext(traded, move=-6.08, pct=-1.545, last=387.44):
    return {"assetMainType": "EQUITY",
            "quote": {"lastPrice": last, "netChange": move, "netPercentChange": pct,
                      "postMarketChange": move, "postMarketPercentChange": pct,
                      "tradeTime": _ms(traded)}}


def _one(raw):
    return held_quotes.build({"TSLA": raw}, ["TSLA"])["quotes"]["TSLA"]


def test_a_trade_before_the_open_is_a_pre_market_move():
    assert _one(_ext("2026-12-28 07:24"))["ext"] == {"session": "pre", "pct": -1.545}
    # the overnight session, on a day with no session of its own
    assert _one(_ext("2026-12-27 20:00"))["ext"]["session"] == "pre"


def test_a_trade_after_the_close_is_a_post_market_move():
    assert _one(_ext("2026-12-28 16:10", 1.2, 0.31))["ext"] == {
        "session": "post", "pct": 0.31}
    # a half day closes at noon: 12:30 is already after it
    assert _one(_ext("2026-12-24 12:30"))["ext"]["session"] == "post"


def test_a_trade_in_the_session_carries_no_extended_move():
    assert "ext" not in _one(_ext("2026-12-28 10:00"))
    assert "ext" not in _one(_ext("2026-12-28 15:00"))        # the close itself


def test_no_trade_outside_the_session_is_no_move_never_a_zero():
    """An index and a future carry no such figure; a stock that has not traded
    since the close carries a change of exactly zero."""
    assert "ext" not in _one(_ext("2026-12-28 07:24", move=None, pct=None))
    assert "ext" not in _one(_ext("2026-12-28 07:24", move=0.0, pct=0.0))
    assert "ext" not in _one(_ext("2026-12-28 07:24", pct=float("nan")))
    raw = _ext("2026-12-28 07:24")
    raw["quote"]["tradeTime"] = None
    assert "ext" not in _one(raw)


def _at(text):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    return datetime.fromisoformat(text).replace(tzinfo=ZoneInfo("America/Chicago"))


def test_the_regular_session_shows_no_extended_move_whatever_the_last_trade():
    """A stock that has not traded since the open still carries its
    pre-market trade; in the session that is not shown."""
    raw = {"TSLA": _ext("2026-12-28 07:24")}
    for now, shown in (("2026-12-28 08:29", True), ("2026-12-28 08:30", False),
                       ("2026-12-28 12:00", False), ("2026-12-28 15:00", False),
                       ("2026-12-28 15:01", True), ("2026-12-24 12:30", True)):
        got = held_quotes.build(raw, ["TSLA"], now=_at(now))["quotes"]["TSLA"]
        assert ("ext" in got) == shown, now


def test_publish_reads_the_clock(monkeypatch):
    bus = Bus(fake=True)
    monkeypatch.setattr(held_quotes, "_now", lambda: _at("2026-12-28 10:00"))
    held_quotes.publish(bus, {"TSLA": _ext("2026-12-28 07:24")}, ["TSLA"])
    assert "ext" not in bus.cache_get(held_quotes.CACHE).payload["quotes"]["TSLA"]


def test_a_price_that_falls_back_to_the_close_before_the_open_is_held(monkeypatch):
    """Schwab, 2026-12-30: TSLA 387.0, then 384.24 unchanged, then 387.05."""
    import datetime as dt

    from services.market_svc import held_quotes as hq
    from shared import market_calendar as mc
    from shared.bus import Bus
    clock = {"now": dt.datetime(2026, 12, 30, 6, 37, tzinfo=mc.CT)}
    monkeypatch.setattr(hq, "_now", lambda: clock["now"])
    monkeypatch.setattr(hq, "_extended", {})
    bus = Bus()

    def publish(last):
        move = round(last - 384.24, 2)
        hq.publish(bus, {"TSLA": {"assetMainType": "EQUITY", "quote": {
            "lastPrice": last, "netChange": move, "closePrice": 384.24,
            "netPercentChange": move / 3.8424, "postMarketChange": move,
            "postMarketPercentChange": move / 3.8424,
            "tradeTime": clock["now"].timestamp() * 1000}}}, ["TSLA"])
        return bus.cache_get(hq.CACHE).payload["quotes"]["TSLA"]["last"]

    assert publish(384.24) == 384.24              # nothing seen yet: as it is
    assert publish(387.0) == 387.0
    assert publish(384.24) == 387.0
    assert publish(387.05) == 387.05
    clock["now"] = dt.datetime(2026, 12, 30, 9, 0, tzinfo=mc.CT)
    assert publish(384.24) == 384.24              # in the session a price is a price
    clock["now"] = dt.datetime(2026, 12, 30, 15, 30, tzinfo=mc.CT)
    assert publish(384.24) == 384.24              # the morning's is not the evening's
