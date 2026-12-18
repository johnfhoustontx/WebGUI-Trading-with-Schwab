import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import dxlink_feed as dx  # noqa: E402
import tasty_chain as tc  # noqa: E402
from shared import quotes  # noqa: E402

FIX = Path(__file__).parent / "fixtures" / "tasty"
TODAY = date(2026, 12, 18)


def _load(name):
    return json.loads((FIX / name).read_text())


def _contracts():
    return tc.parse_nested(_load("nested_SPY.json"))


def _feed(book, sym, *, bid=1.0, ask=1.2, vol=0.21, greeks=True, summary=True,
          nan_delta=False):
    book.apply("Quote", {"eventSymbol": sym, "bidPrice": bid, "askPrice": ask,
                         "bidSize": 5, "askSize": 7}, 1.0)
    book.apply("Trade", {"eventSymbol": sym, "price": 1.1, "dayVolume": 40,
                         "size": 1}, 1.0)
    if summary:
        book.apply("Summary", {"eventSymbol": sym, "openInterest": 900,
                               "dayOpenPrice": 1, "dayHighPrice": 2,
                               "dayLowPrice": 0.5, "prevDayClosePrice": 1.0}, 1.0)
    if greeks:
        book.apply("Greeks", {"eventSymbol": sym, "price": 1.15, "volatility": vol,
                              "delta": None if nan_delta else 0.5, "gamma": 0.03,
                              "theta": -0.1, "rho": None, "vega": 0.4}, 1.0)


def _book(contracts, **kw):
    book = dx.LiveBook()
    book.apply("Trade", {"eventSymbol": "SPY", "price": 600.0}, 1.0)
    book.apply("Quote", {"eventSymbol": "SPY", "bidPrice": 599.9, "askPrice": 600.1}, 1.0)
    for c in contracts:
        _feed(book, c.streamer_symbol, **kw)
    return book


def _build(contracts=None, params=None, book=None, **kw):
    contracts = contracts if contracts is not None else _contracts()
    book = book if book is not None else _book(contracts, **kw)
    return tc.build_chain("SPY", params or {}, contracts, book,
                          underlying_streamer="SPY", today=TODAY)


def _all(chain):
    for side in ("callExpDateMap", "putExpDateMap"):
        for strikes in chain[side].values():
            for rows in strikes.values():
                yield from rows


def test_parse_nested_equity_and_multiroot():
    cs = _contracts()
    assert cs and all(isinstance(c, tc.Contract) for c in cs)
    assert {c.put_call for c in cs} == {"CALL", "PUT"}
    spx = tc.parse_nested(_load("nested_SPX.json"))
    assert len({c.occ_symbol.split()[0] for c in spx}) >= 2


def test_parse_nested_futures_shape():
    assert tc.parse_nested(_load("nested_futures_ES.json"))


def test_contract_fields_match_schwab():
    chain = _build()
    ref = _load("schwab_chain_SPY.json")
    ref_keys = set.intersection(*[set(r) for m in ("callExpDateMap", "putExpDateMap")
                                  for s in ref[m].values() for rows in s.values()
                                  for r in rows])
    want = ref_keys & set(tc.CONTRACT_FIELDS)
    got = list(_all(chain))
    assert got
    for row in got:
        assert want <= set(row)


def test_expiry_keys_match_schwab():
    chain = _build()
    for key in chain["callExpDateMap"]:
        exp, dte = key.split(":")
        y, m, d = map(int, exp.split("-"))
        assert int(dte) == (date(y, m, d) - TODAY).days
    assert any(k.startswith("2026-12-21:3") for k in chain["callExpDateMap"])


def test_strike_keys_and_order():
    chain = _build()
    for strikes in chain["callExpDateMap"].values():
        keys = list(strikes)
        assert keys == sorted(keys, key=float)
        assert all(k == str(float(k)) for k in keys)


def test_volatility_is_percent():
    assert all(abs(r["volatility"] - 21.0) < 1e-9 for r in _all(_build(vol=0.21)))


def test_mark_is_shared_mid():
    for r in _all(_build()):
        assert r["mark"] == quotes.mid(r["bid"], r["ask"])


def test_mark_falls_back_to_greeks_price_on_crossed_quote():
    rows = list(_all(_build(bid=2.0, ask=1.0)))
    assert rows and all(r["mark"] == 1.15 for r in rows)


def test_contract_without_greeks_is_left_out():
    cs = _contracts()
    book = _book(cs)
    victim = cs[0]
    fresh = dx.LiveBook()
    fresh.apply("Trade", {"eventSymbol": "SPY", "price": 600.0}, 1.0)
    for c in cs:
        if c is not victim:
            _feed(fresh, c.streamer_symbol)
    _feed(fresh, victim.streamer_symbol, greeks=False)
    chain = _build(cs, book=fresh)
    assert chain["numberOfContracts"] == len(cs) - 1
    assert victim.occ_symbol not in {r["symbol"] for r in _all(chain)}
    assert book  # keep the full book referenced


def test_negative_999_never_emitted():
    chain = _build(nan_delta=True)
    assert chain["numberOfContracts"] == 0
    assert not list(_all(chain))


def test_missing_summary_gives_zero_open_interest():
    rows = list(_all(_build(summary=False)))
    assert rows and all(r["openInterest"] == 0 and r["closePrice"] == 0.0 for r in rows)


def test_rho_none_emitted_as_zero():
    assert all(r["rho"] == 0.0 for r in _all(_build()))


def test_interest_rate_omitted():
    assert "interestRate" not in _build()


def test_date_window_honoured():
    chain = _build(params={"fromDate": "2026-12-25", "toDate": "2026-12-31"})
    keys = list(chain["callExpDateMap"])
    assert keys and all("2026-12-25" <= k.split(":")[0] <= "2026-12-31" for k in keys)
    assert "2026-12-21:3" not in keys


def test_contract_type_call_only():
    chain = _build(params={"contractType": "CALL"})
    assert chain["callExpDateMap"] and chain["putExpDateMap"] == {}


def test_contract_type_put_only():
    chain = _build(params={"contractType": "PUT"})
    assert chain["putExpDateMap"] and chain["callExpDateMap"] == {}


def test_no_underlying_price_returns_none():
    cs = _contracts()
    book = dx.LiveBook()
    for c in cs:
        _feed(book, c.streamer_symbol)
    assert _build(cs, book=book) is None


def test_underlying_falls_back_to_quote_mid():
    cs = _contracts()
    book = dx.LiveBook()
    book.apply("Quote", {"eventSymbol": "SPY", "bidPrice": 599.0, "askPrice": 601.0}, 1.0)
    for c in cs:
        _feed(book, c.streamer_symbol)
    assert _build(cs, book=book)["underlyingPrice"] == 600.0


def test_feed_key_present_and_shape():
    chain = _build()
    assert chain["feed"] == "tastytrade"
    assert chain["status"] == "SUCCESS" and chain["symbol"] == "SPY"
    assert chain["underlyingPrice"] == 600.0
    assert chain["numberOfContracts"] == len(list(_all(chain)))
    assert {"last", "mark", "bid", "ask", "totalVolume"} <= set(chain["underlying"])


def test_in_the_money_and_description():
    for r in _all(_build()):
        if r["putCall"] == "CALL":
            assert r["inTheMoney"] == (r["strikePrice"] < 600.0)
        else:
            assert r["inTheMoney"] == (r["strikePrice"] > 600.0)
        assert r["description"].startswith("SPY ") and r["description"][-1] in "CP"


def _with_extra_root():
    data = _load("nested_SPX.json")
    extra = json.loads(json.dumps(data["data"]["items"][0]))
    extra["root-symbol"] = "SPXO"
    data["data"]["items"].append(extra)
    return data


def test_parse_nested_keeps_only_named_roots():
    data = _with_extra_root()
    every = tc.parse_nested(data)
    kept = tc.parse_nested(data, roots={"SPX", "SPXW"})
    assert len(every) > len(kept) > 0
    assert len(kept) == len(tc.parse_nested(_load("nested_SPX.json")))


def test_parse_nested_without_roots_takes_every_root():
    data = _with_extra_root()
    assert len(tc.parse_nested(data, roots=None)) == len(tc.parse_nested(data))
