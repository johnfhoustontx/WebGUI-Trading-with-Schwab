"""The front-month futures contract and its option chain, from tastytrade's own
recorded payloads (trimmed): the multiplier and streamer symbol come from the
instruments payload only."""
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import dxlink_feed as dx  # noqa: E402
import tasty_chain as tc  # noqa: E402
import tasty_futures as tf  # noqa: E402

FIX = Path(__file__).parent / "fixtures" / "tasty"
TODAY = date(2026, 12, 18)


def _load(name):
    return json.loads((FIX / name).read_text())


def _front(sym="/ES"):
    return tf.front(sym, _load("instruments_futures_%s.json" % sym[1:]), TODAY)


def test_front_picks_the_roll_rule_month():
    f = _front()
    assert (f.symbol, f.code, f.streamer) == ("/ES", "/ESH7", "/ESH27:XCME")
    nq = _front("/NQ")
    assert (nq.code, nq.streamer) == ("/NQH7", "/NQH27:XCME")


def test_front_reads_multiplier_from_instruments():
    assert _front().multiplier == 50.0
    assert _front("/NQ").multiplier == 20.0


def test_front_none_without_multiplier():
    p = _load("instruments_futures_ES.json")
    for i in p["data"]["items"]:
        i.pop("notional-multiplier", None)
    assert tf.front("/ES", p, TODAY) is None
    p2 = _load("instruments_futures_ES.json")
    for i in p2["data"]["items"]:
        i["notional-multiplier"] = "0"
    assert tf.front("/ES", p2, TODAY) is None


def test_front_none_when_the_month_is_absent():
    p = _load("instruments_futures_ES.json")
    p["data"]["items"] = [i for i in p["data"]["items"] if i["symbol"] != "/ESH7"]
    assert tf.front("/ES", p, TODAY) is None
    assert tf.front("/ES", None, TODAY) is None
    assert tf.front("/ES", {}, TODAY) is None


def test_chain_holds_only_front_month_options():
    f = _front()
    cs = tc.parse_nested(_load("nested_futures_ES.json"), underlying=f.code)
    assert cs and all(c.underlying == f.code for c in cs)
    assert {c.expiration for c in cs} == {date(2026, 12, 21), date(2026, 12, 28)}
    everything = tc.parse_nested(_load("nested_futures_ES.json"))
    assert {c.underlying for c in everything} == {"/ESZ6", "/ESH7", "/ESM7"}


def test_underlying_falls_back_to_the_chain_level_symbol():
    nested = {"data": {"option-chains": [{"underlying-symbol": "/ESH7", "expirations": [
        {"expiration-date": "2026-12-21", "strikes": [
            {"strike-price": "7000.0", "call": "c", "call-streamer-symbol": "a",
             "put": "p", "put-streamer-symbol": "b"}]}]}]}}
    cs = tc.parse_nested(nested, underlying="/ESH7")
    assert len(cs) == 2 and cs[0].underlying == "/ESH7"
    assert tc.parse_nested(nested, underlying="/ESM7") == []


def _book(f, cs):
    book = dx.LiveBook()
    book.apply("Trade", {"eventSymbol": f.streamer, "price": 7370.0}, 1.0)
    for c in cs:
        s = c.streamer_symbol
        book.apply("Quote", {"eventSymbol": s, "bidPrice": 10.0, "askPrice": 10.5}, 1.0)
        book.apply("Greeks", {"eventSymbol": s, "price": 10.2, "volatility": 0.18,
                              "delta": 0.5, "gamma": 0.002, "theta": -1.0,
                              "rho": 0.1, "vega": 3.0}, 1.0)
    return book


def test_build_chain_writes_the_multiplier():
    f = _front()
    cs = tc.parse_nested(_load("nested_futures_ES.json"), underlying=f.code)
    chain = tc.build_chain("/ES", {}, cs, _book(f, cs), underlying_streamer=f.streamer,
                           today=TODAY, multiplier=f.multiplier)
    assert chain["symbol"] == "/ES" and chain["underlyingPrice"] == 7370.0
    rows = [r for m in ("callExpDateMap", "putExpDateMap")
            for s in chain[m].values() for strikes in s.values() for r in strikes]
    assert rows and {r["multiplier"] for r in rows} == {50.0}


def test_equity_build_chain_unchanged():
    nested = _load("nested_SPY.json")
    cs = tc.parse_nested(nested)
    book = dx.LiveBook()
    book.apply("Trade", {"eventSymbol": "SPY", "price": 600.0}, 1.0)
    for c in cs:
        s = c.streamer_symbol
        book.apply("Quote", {"eventSymbol": s, "bidPrice": 1.0, "askPrice": 1.2}, 1.0)
        book.apply("Greeks", {"eventSymbol": s, "price": 1.1, "volatility": 0.2,
                              "delta": 0.5, "gamma": 0.03, "theta": -0.1,
                              "rho": 0.0, "vega": 0.4}, 1.0)
    default = tc.build_chain("SPY", {}, cs, book, underlying_streamer="SPY", today=TODAY)
    explicit = tc.build_chain("SPY", {}, cs, book, underlying_streamer="SPY",
                              today=TODAY, multiplier=100.0)
    assert default == explicit
    assert {r["multiplier"] for m in ("callExpDateMap", "putExpDateMap")
            for s in default[m].values() for strikes in s.values()
            for r in strikes} == {100.0}


def _priced(trade_at, quote_at, price=7415.75):
    book = dx.LiveBook()
    book.apply("Trade", {"eventSymbol": "F", "price": price}, trade_at)
    book.apply("Quote", {"eventSymbol": "F", "bidPrice": 7377.75,
                         "askPrice": 7378.0}, quote_at)
    return book.get("F")


def test_a_trade_the_quotes_left_behind_is_not_the_price():
    assert tf.live_price(_priced(0.0, 72000.0), 60.0) == 7377.875
    assert tf.live_price(_priced(0.0, 59.0), 60.0) == 7415.75
    assert tf.live_price(_priced(100.0, 0.0), 60.0) == 7415.75
    assert tf.live_price(_priced(0.0, 72000.0)) == 7415.75    # no limit asked
    row = _priced(0.0, 72000.0)
    row["Quote"]["bidPrice"] = None     # no usable quote: the trade is all there is
    assert tf.live_price(row, 60.0) == 7415.75
