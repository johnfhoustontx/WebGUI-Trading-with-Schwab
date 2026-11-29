"""``tools/overnight_probe.py`` -- the six overnight probes.

A fake ``get`` stands in for the proxy; nothing here reaches it.
"""
import datetime as dt
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))

from tools import overnight_probe as tool  # noqa: E402

CT = tool.CT
NIGHT = (dt.time(20, 0), dt.time(3, 0))


def _ms(when):
    return int(when.timestamp() * 1000)


class Schwab:
    """Answers the four requests a sample makes, and remembers them."""

    def __init__(self, price=500.0, under=499.0, oi=10, fail=(), ext=None):
        self.price, self.under, self.oi, self.fail, self.ext = price, under, oi, set(fail), ext
        self.calls = []

    def __call__(self, endpoint, query):
        self.calls.append((endpoint, query))
        params = dict(pair.split("=", 1) for pair in query.split(",") if "=" in pair)
        if endpoint in self.fail:
            return 502, None
        if endpoint == "/quotes":
            sym = params["symbols"]
            return 200, {sym: {"quote": {"lastPrice": self.price, "closePrice": 498.0,
                                         "totalVolume": 1000, "tradeTime": int(self.price * 1000)},
                               "regular": {"regularMarketLastPrice": 498.5},
                               "extended": {"lastPrice": self.ext or self.price,
                                            "tradeTime": int((self.ext or self.price) * 1000)}}}
        if endpoint == "/chains":
            row = {"openInterest": self.oi, "delta": 0.4, "bid": 1.0, "ask": 1.1, "totalVolume": 3}
            return 200, {"underlyingPrice": self.under, "underlying": {"last": self.price},
                         "callExpDateMap": {"2026-12-07:1": {"500.0": [row]}},
                         "putExpDateMap": {"2026-12-07:1": {"500.0": [{**row, "delta": -999.0}]}}}
        day = dt.datetime(2026, 12, 4, 0, 0, tzinfo=CT)
        return 200, {"candles": [{"datetime": _ms(day), "open": 1, "high": 2, "low": 0.5,
                                  "close": 498.0, "volume": 7}]}


def _sample(hour, minute=0, day=6, **kw):
    now = dt.datetime(2026, 12, day, hour, minute, tzinfo=CT)
    return tool.take_sample(Schwab(**kw), now)


def test_a_sample_asks_for_one_symbol_per_quote_call():
    schwab = Schwab()
    tool.take_sample(schwab, dt.datetime(2026, 12, 6, 21, 0, tzinfo=CT))
    quotes = [q for e, q in schwab.calls if e == "/quotes"]
    assert quotes == ["symbols=SPY", "symbols=QQQ", "symbols=NVDA", "symbols=$SPX", "symbols=$NDX"]
    # /passthrough splits on commas: a value holding one would be cut short.
    for _endpoint, query in schwab.calls:
        assert all("=" in pair for pair in query.split(","))


def test_a_sample_holds_the_fields_each_probe_reads():
    s = _sample(21)
    assert s["ct"].startswith("2026-12-06T21:00:00")
    assert s["quotes"]["SPY"]["lastPrice"] == 500.0
    assert s["quotes"]["SPY"]["regularMarketLastPrice"] == 498.5
    chain = s["chains"]["$SPX"]
    assert chain["underlyingPrice"] == 499.0 and chain["underlying_last"] == 500.0
    assert (chain["contracts"], chain["open_interest"], chain["with_open_interest"]) == (2, 20, 2)
    assert chain["bad_greeks"] == 1 and chain["quoted"] == 2
    assert s["daily"]["SPY"]["plain"][-1]["date"] == "2026-12-04"
    assert s["minute"]["SPY"]["bars"] == 1 and "$SPX" not in s["minute"]


def test_a_failed_call_is_recorded_and_the_sample_still_completes():
    s = _sample(21, fail={"/chains"})
    assert s["chains"]["SPY"] == {"error": "HTTP 502"}
    assert s["quotes"]["SPY"]["lastPrice"] == 500.0

    def boom(endpoint, query):
        raise RuntimeError("proxy down")
    s = tool.take_sample(boom, dt.datetime(2026, 12, 6, 21, 0, tzinfo=CT))
    assert s["quotes"]["SPY"]["error"].startswith("RuntimeError")


def test_the_phase_of_a_sample():
    def phase(hour, minute=0):
        when = dt.datetime(2026, 12, 6, hour, minute, tzinfo=CT).isoformat()
        return tool.phase_of(when, *NIGHT)
    assert [phase(15), phase(19, 59), phase(20), phase(2, 59), phase(3), phase(8, 29),
            phase(8, 30), phase(14, 59)] == ["evening", "evening", "overnight", "overnight",
                                             "early", "early", "regular", "regular"]


def test_a_price_that_moves_and_one_that_does_not():
    moving = [_sample(21, price=500.0), _sample(22, price=503.0)]
    assert tool.price_verdict(moving, "SPY")[0] == "MOVES"
    still = [_sample(21), _sample(22)]
    assert tool.price_verdict(still, "SPY")[0] == "FROZEN"
    assert tool.price_verdict([], "SPY")[0] == "NO SAMPLES"
    assert tool.price_verdict([_sample(21, fail={"/quotes"})], "SPY")[0] == "NO SAMPLES"


def test_the_extended_block_is_judged_apart_from_the_last_price():
    night = [_sample(21, ext=501.0), _sample(22, ext=507.0)]
    assert tool.price_verdict(night, "SPY")[0] == "FROZEN"
    assert tool.price_verdict(night, "SPY", "extended")[0] == "MOVES"
    assert "SPY   extended block MOVES" in tool.build_report(night, *NIGHT)
    # An index quote carries no such block.
    assert tool.price_verdict(night, "$SPX", "missing")[0] == "NO SAMPLES"


def test_a_pinned_underlying_reports_its_gap_to_the_quote():
    night = [_sample(21, price=500.0, under=490.0), _sample(22, price=510.0, under=490.0)]
    verdict, detail = tool.underlying_verdict(night, "SPY")
    assert verdict == "PINNED" and "3.92%" in detail
    moved = [_sample(21, under=490.0), _sample(22, under=495.0)]
    assert tool.underlying_verdict(moved, "SPY")[0] == "FOLLOWS THE QUOTE"


def test_open_interest_that_reads_zero():
    assert tool.open_interest_verdict([_sample(21, oi=0)], "$SPX")[0] == "ZERO ALL NIGHT"
    assert tool.open_interest_verdict([_sample(21, oi=0), _sample(22, oi=5)],
                                      "$SPX")[0] == "ZERO IN SOME SAMPLES"
    assert tool.open_interest_verdict([_sample(21)], "$SPX")[0] == "PRESENT"


def test_the_report_answers_all_six_from_a_night(tmp_path):
    path = tmp_path / "probe.jsonl"
    for sample in (_sample(19), _sample(21, price=500.0), _sample(23, price=504.0),
                   _sample(4, day=7, price=505.0)):
        tool.append_sample(path, sample)
    with path.open("a", encoding="utf-8") as fh:
        fh.write('{"ts": 1, "ct": "2026-12-0')        # a line cut short by a stop
    samples = tool.read_samples(path)
    assert len(samples) == 4
    report = tool.build_report(samples, *NIGHT)
    assert "early 1, evening 1, overnight 2" in report
    for n in range(1, 7):
        assert f"\n{n}. " in report
    assert "SPY   MOVES" in report and "$SPX  PRESENT" in report
    assert "evening: first 1,000, last 1,000; overnight: first 1,000" in report
    assert "bar 2026-12-04 close 498.0" in report


def test_watch_samples_until_the_stop_time_and_never_past_it(tmp_path):
    clock = {"now": dt.datetime(2026, 12, 6, 19, 50, tzinfo=CT)}
    slept = []

    def sleep(seconds):
        slept.append(seconds)
        clock["now"] += dt.timedelta(seconds=seconds)

    path = tmp_path / "probe.jsonl"
    taken = tool.watch(Schwab(), path, 5.0, dt.time(20, 12), tool.STOCKS, tool.INDICES,
                       clock=lambda: clock["now"], sleep=sleep)
    assert taken == 5 and len(tool.read_samples(path)) == 5      # 19:50 .. 20:10
    assert slept == [300.0, 300.0, 300.0, 300.0, 120.0]


def test_the_stop_time_is_the_next_one():
    evening = dt.datetime(2026, 12, 6, 19, 0, tzinfo=CT)
    assert tool.stop_time(evening, dt.time(8, 45)) == dt.datetime(2026, 12, 7, 8, 45, tzinfo=CT)
    morning = dt.datetime(2026, 12, 7, 6, 0, tzinfo=CT)
    assert tool.stop_time(morning, dt.time(8, 45)) == dt.datetime(2026, 12, 7, 8, 45, tzinfo=CT)
