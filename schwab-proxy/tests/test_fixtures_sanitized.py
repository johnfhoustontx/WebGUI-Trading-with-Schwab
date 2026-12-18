"""The tastytrade fixtures hold no secret, and the step-0 tool's pure helpers work."""
import datetime as dt
import importlib.util
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
FIXTURES = HERE / "fixtures" / "tasty"
_spec = importlib.util.spec_from_file_location(
    "tasty_check", HERE.parents[1] / "tools" / "tasty_check.py")
tc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tc)

BAD_KEYS = {"token", "dxlink-url", "account-number", "customer-id",
            "access_token", "refresh_token", "client_secret"}
JWT = re.compile(r"[\w-]{10,}\.[\w-]{10,}\.[\w-]{10,}")


def _walk(o):
    if isinstance(o, dict):
        for k, v in o.items():
            yield k
            yield from _walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from _walk(v)
    elif isinstance(o, str):
        yield o


def test_every_fixture_parses_and_is_clean():
    files = sorted(FIXTURES.glob("*.json"))
    assert len(files) >= 5
    for f in files:
        data = json.loads(f.read_text())
        for item in _walk(data):
            assert item not in BAD_KEYS, f.name
            assert not (isinstance(item, str) and JWT.search(item)), f.name


def test_sanitize_removes_keys_and_jwts():
    jwt = "aaa.bbb.ccc"
    src = {"data": {"token": "x", "dxlink-url": "wss://h", "ok": 1,
                    "n": [{"account-number": "5", "customer-id": "c", "v": jwt,
                           "access_token": "a", "refresh_token": "r",
                           "client_secret": "s", "p": "SPY"}]}}
    out = tc.sanitize(src)
    assert out == {"data": {"ok": 1, "n": [{"v": "<redacted>", "p": "SPY"}]}}
    assert "token" in src["data"]          # input untouched


def test_window_count_counts_calls_and_puts_in_window():
    nested = json.loads((FIXTURES / "nested_SPY.json").read_text())
    assert tc.window_count(nested, dt.date(2026, 12, 18), 7) == 10   # one expiry
    assert tc.window_count(nested, dt.date(2026, 12, 18), 30) == 20
    assert tc.window_count(nested, dt.date(2027, 1, 5), 7) == 0
    spx = json.loads((FIXTURES / "nested_SPX.json").read_text())
    assert tc.window_count(spx, dt.date(2026, 12, 18), 30) == 20
    es = json.loads((FIXTURES / "nested_futures_ES.json").read_text())
    assert tc.window_count(es, dt.date(2026, 12, 18), 30) == 54


def test_room_split_mirrors_the_runtime():
    import feeds_runtime
    for sessions in range(1, 6):
        for standby in (True, False):
            assert tc.room_split(sessions, standby) == min(
                feeds_runtime.normal_sessions(sessions, ["$SPX"] if standby else []), 5)


def test_feed_sample_decodes_with_the_proxy_decoder():
    import dxlink_feed as dx
    s = json.loads((FIXTURES / "feed_data_sample.json").read_text())
    rows = dx.decode_feed_data(s["feed_data"]["data"])
    kinds = {t for t, _ in rows}
    assert kinds == {"Quote", "Trade", "Summary", "Greeks"}
    greeks = [f for t, f in rows if t == "Greeks"][0]
    assert greeks["eventSymbol"] == ".SPY261231C600" and greeks["delta"] == 0.52


def test_schwab_chain_has_the_contract_keys():
    c = json.loads((FIXTURES / "schwab_chain_SPY.json").read_text())
    want = {"putCall", "symbol", "description", "bid", "ask", "last", "mark",
            "bidSize", "askSize", "totalVolume", "openInterest", "volatility",
            "delta", "gamma", "theta", "vega", "rho", "timeValue",
            "theoreticalOptionValue", "strikePrice", "expirationDate",
            "daysToExpiration", "expirationType", "multiplier", "inTheMoney",
            "closePrice", "netChange"}
    for m in (c["callExpDateMap"], c["putExpDateMap"]):
        assert len(m) == 2
        for strikes in m.values():
            assert len(strikes) == 3
            for lst in strikes.values():
                assert set(lst[0]) == want


def test_band_count_keeps_strikes_inside_the_band():
    es = json.loads((FIXTURES / "nested_futures_ES.json").read_text())
    n_all = tc.band_count(es, 7370.0, 100, dt.date(2026, 12, 18), 30, "/ESH7")
    n_band = tc.band_count(es, 7370.0, 0.5, dt.date(2026, 12, 18), 30, "/ESH7")
    assert n_all > n_band > 0


def test_band_count_skips_other_underlyings():
    es = json.loads((FIXTURES / "nested_futures_ES.json").read_text())
    assert tc.band_count(es, 7370.0, 100, dt.date(2026, 12, 18), 30, "/ESU7") == 0


def test_band_count_reads_the_underlying_on_the_expiration():
    nested = {"data": {"option-chains": [{"root-symbol": "/ES", "expirations": [
        {"expiration-date": "2026-12-21", "underlying-symbol": "/ESH7",
         "strikes": [{"strike-price": "6000.0", "call-streamer-symbol": "a",
                      "put-streamer-symbol": "b"}]},
        {"expiration-date": "2026-12-21", "underlying-symbol": "/ESM7",
         "strikes": [{"strike-price": "6000.0", "call-streamer-symbol": "c",
                      "put-streamer-symbol": "d"}]}]}]}}
    today = dt.date(2026, 12, 18)
    assert tc.band_count(nested, 6000.0, 5, today, 30, "/ESH7") == 2


def test_chain_underlyings_lists_distinct_symbols_capped():
    nested = {"data": {"option-chains": [{"underlying-symbol": "/ESH7", "expirations": [
        {"expiration-date": "2026-12-21", "underlying-symbol": "/ESM7", "strikes": []},
        {"expiration-date": "2026-12-22", "strikes": []},
        {"expiration-date": "2026-12-23", "underlying-symbol": "/ESM7", "strikes": []}]}]}}
    assert tc.chain_underlyings(nested) == ["/ESH7", "/ESM7"]
    many = {"expirations": [{"underlying-symbol": f"/X{i}"} for i in range(30)]}
    assert len(tc.chain_underlyings(many)) == 10


def test_diagnose_separates_no_match_from_empty_band():
    es = json.loads((FIXTURES / "nested_futures_ES.json").read_text())
    today = dt.date(2026, 12, 18)
    no_match = tc.diagnose_zero(es, 7370.0, 5, today, 30, "/ESU7")
    assert "WARNING" in no_match and "/ESH7" in no_match and "/ESU7" in no_match
    empty_band = tc.diagnose_zero(es, 9000.0, 0.5, today, 30, "/ESH7")
    assert "WARNING" not in empty_band and "band" in empty_band


def test_verdict_never_says_fits_with_uncounted_futures():
    assert tc.verdict(100, 1000, []) == "fits"
    assert tc.verdict(2000, 1000, []) == "** DOES NOT FIT **"
    v = tc.verdict(100, 1000, ["/NQ (no price)"])
    assert v != "fits" and "NOT fully counted" in v and "/NQ (no price)" in v


def _book(*events):
    import dxlink_feed as dx
    b = dx.LiveBook()
    for et, f in events:
        b.apply(et, f, 1.0)
    return b.get("/ESH27:XCME")


def test_live_price_reads_the_livebook_row_shape():
    s = "/ESH27:XCME"
    row = _book(("Trade", {"eventSymbol": s, "price": 6010.5}),
                ("Quote", {"eventSymbol": s, "bidPrice": 1.0, "askPrice": 3.0}))
    assert tc._live_price(row) == 6010.5
    row = _book(("Quote", {"eventSymbol": s, "bidPrice": 6000.0, "askPrice": 6001.0}))
    assert tc._live_price(row) == 6000.5
    assert tc._live_price(_book(("Summary", {"eventSymbol": s, "openInterest": 5}))) is None
    assert tc._live_price(None) is None
