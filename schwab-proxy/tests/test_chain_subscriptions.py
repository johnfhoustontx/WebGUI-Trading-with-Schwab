import json
import sys
import threading
import time
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import chain_subscriptions as cs  # noqa: E402
import dxlink_feed as dx  # noqa: E402
import tasty_chain as tc  # noqa: E402

FIX = Path(__file__).parent / "fixtures" / "tasty"
TODAY = date(2026, 12, 18)


def _load(name):
    return json.loads((FIX / name).read_text())


class FakeFeed:
    def __init__(self, limit=None):
        self.book = dx.LiveBook()
        self.limit = limit
        self.subs = []
        self.unsubs = []
        self.held = set()

    def subscribe(self, items, reserve=False):
        items = list(items)
        self.subs.append(items)
        ok = items if self.limit is None else items[: self.limit]
        self.held.update(ok)
        return ok

    def unsubscribe(self, items):
        items = list(items)
        self.unsubs.append(items)
        self.held.difference_update(items)


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def _make(name="nested_SPY.json", feed=None, days=7, clock=None, getter=None):
    feed = feed or FakeFeed()
    calls = []
    payload = _load(name)

    def get_nested(sym):
        calls.append(sym)
        return payload

    return cs.ChainSubscriptions(feed, getter or get_nested, days=days,
                                 clock=clock or Clock()), feed, calls


def _in_window(name, days=7, today=TODAY):
    return [c for c in tc.parse_nested(_load(name))
            if today <= c.expiration <= today + timedelta(days=days)]


def test_subscribes_every_strike_seven_days():
    subs, feed, _ = _make()
    assert subs.ensure("SPY", TODAY) is True
    want = _in_window("nested_SPY.json")
    assert want and len(subs.contracts("SPY")) == len(want)
    for c in want:
        for t in ("Quote", "Trade", "Summary", "Greeks"):
            assert (t, c.streamer_symbol) in feed.held
    assert ("Quote", "SPY") in feed.held and ("Trade", "SPY") in feed.held
    assert not any(c.expiration > TODAY + timedelta(days=7) for c in subs.contracts("SPY"))
    assert subs.symbols() == ["SPY"]
    assert subs.underlying_streamer("SPY") == "SPY"


def test_nested_fetched_once_a_day():
    subs, feed, calls = _make()
    subs.ensure("SPY", TODAY)
    n = len(feed.subs)
    assert subs.ensure("SPY", TODAY) is True
    assert calls == ["SPY"] and len(feed.subs) == n
    subs.ensure("SPY", TODAY + timedelta(days=1))
    assert calls == ["SPY", "SPY"]


def test_expired_contracts_unsubscribed():
    subs, feed, _ = _make(days=14)
    subs.ensure("SPY", TODAY)
    first = {c.streamer_symbol for c in subs.contracts("SPY")}
    feed.subs.clear()
    assert subs.ensure("SPY", date(2026, 12, 22)) is True
    now = {c.streamer_symbol for c in subs.contracts("SPY")}
    gone = first - now
    assert gone and first & now  # 12-21 expired, 12-31 kept
    for s in gone:
        assert ("Greeks", s) not in feed.held
    sent = {i[1] for batch in feed.subs for i in batch}
    assert not (sent & (first & now))  # unchanged contracts not re-sent
    assert ("Quote", "SPY") in feed.held


def test_refusal_reports_false():
    feed = FakeFeed(limit=5)
    subs, _, _ = _make(feed=feed)
    assert subs.ensure("SPY", TODAY) is False
    assert feed.held == set()  # partial items unsubscribed
    assert subs.contracts("SPY") == [] and subs.symbols() == []


def test_refusal_on_new_day_keeps_previous_state():
    subs, feed, _ = _make()
    subs.ensure("SPY", TODAY)
    before = set(feed.held)
    contracts = subs.contracts("SPY")
    feed.limit = 1
    feed.unsubs.clear()
    assert subs.ensure("SPY", date(2026, 12, 25)) is False
    assert feed.held == before
    assert subs.contracts("SPY") == contracts
    assert subs._state["SPY"].day == TODAY
    assert not any(set(b) & before for b in feed.unsubs)  # no drop sent


def test_symbol_warm_needs_greeks_and_summary():
    subs, feed, _ = _make()
    subs.ensure("SPY", TODAY)
    assert subs.warm("SPY") is False
    for c in subs.contracts("SPY"):
        feed.book.apply("Greeks", {"eventSymbol": c.streamer_symbol}, 1.0)
    assert subs.warm("SPY") is False
    for c in subs.contracts("SPY"):
        feed.book.apply("Summary", {"eventSymbol": c.streamer_symbol}, 1.0)
    assert subs.warm("SPY") is True
    assert subs.warm("NOPE") is False


def test_index_symbol_mapped(monkeypatch):
    from shared import feeds_config
    monkeypatch.setattr(feeds_config, "load", lambda: {"symbols": {"$SPX": "SPX"}})
    subs, feed, calls = _make("nested_SPX.json")
    assert subs.ensure("$SPX", TODAY) is True
    assert calls == ["SPX"]
    assert subs.underlying_streamer("$SPX") == "SPX"
    assert ("Quote", "SPX") in feed.held


def test_fresh_needs_every_contract_recent():
    subs, feed, _ = _make()
    subs.ensure("SPY", TODAY)
    syms = [c.streamer_symbol for c in subs.contracts("SPY")] + ["SPY"]
    for s in syms:
        feed.book.apply("Quote", {"eventSymbol": s}, 100.0)
    assert subs.fresh("SPY", 105.0, 10.0) is True
    feed.book.apply("Quote", {"eventSymbol": "SPY"}, 50.0)  # replaced by older stamp
    assert subs.fresh("SPY", 105.0, 10.0) is False
    feed.book.apply("Quote", {"eventSymbol": "SPY"}, 104.0)
    assert subs.fresh("SPY", 105.0, 10.0) is True
    feed.book.apply("Quote", {"eventSymbol": syms[0]}, 10.0)
    assert subs.fresh("SPY", 105.0, 10.0) is False
    assert subs.fresh("NOPE", 105.0, 10.0) is False


def test_nested_failure_backs_off(caplog):
    clock = Clock()
    calls = []

    def boom(sym):
        calls.append(sym)
        raise RuntimeError("secret detail")

    subs, _, _ = _make(clock=clock, getter=boom)
    with caplog.at_level("WARNING"):
        assert subs.ensure("SPY", TODAY) is False
    assert "RuntimeError" in caplog.text and "secret detail" not in caplog.text
    assert subs.ensure("SPY", TODAY) is False
    assert len(calls) == 1
    clock.t += 61
    subs.ensure("SPY", TODAY)
    assert len(calls) == 2


def test_empty_contract_list_false():
    clock = Clock()
    subs, _, calls = _make(getter=lambda s: {"data": {"items": []}}, clock=clock)
    assert subs.ensure("SPY", TODAY) is False
    assert subs._retry_at["SPY"] == clock.t + 60.0


def test_release_unsubscribes():
    subs, feed, _ = _make()
    subs.ensure("SPY", TODAY)
    subs.release("SPY")
    assert feed.held == set() and subs.symbols() == []
    subs.release("SPY")  # harmless


def test_concurrent_ensure_fetches_once():
    payload = _load("nested_SPY.json")
    calls = []

    def slow(sym):
        calls.append(sym)
        time.sleep(0.2)
        return payload

    subs, _, _ = _make(getter=slow)
    out = []
    ts = [threading.Thread(target=lambda: out.append(subs.ensure("SPY", TODAY)))
          for _ in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert calls == ["SPY"] and out == [True, True]


def test_refusal_backs_off():
    clock = Clock()
    feed = FakeFeed(limit=5)
    subs, _, calls = _make(feed=feed, clock=clock)
    for _ in range(4):
        assert subs.ensure("SPY", TODAY) is False
    assert len(calls) == 1 and len(feed.subs) == 1
    clock.t += 899
    assert subs.ensure("SPY", TODAY) is False and len(calls) == 1
    clock.t += 2
    subs.ensure("SPY", TODAY)
    assert len(calls) == 2 and len(feed.subs) == 2


def test_subscribe_exception_returns_false(caplog):
    class Boom(FakeFeed):
        def subscribe(self, items, reserve=False):
            raise OSError("secret")

    feed = Boom()
    clock = Clock()
    subs, _, calls = _make(feed=feed, clock=clock)
    with caplog.at_level("WARNING"):
        assert subs.ensure("SPY", TODAY) is False
    assert "OSError" in caplog.text and "secret" not in caplog.text
    assert feed.held == set() and subs.symbols() == []
    assert subs.ensure("SPY", TODAY) is False and len(calls) == 1
    assert subs._retry_at["SPY"] == clock.t + 60.0


def test_spx_chain_leaves_out_a_root_schwab_does_not_carry(monkeypatch):
    from shared import feeds_config
    monkeypatch.setattr(feeds_config, "load", lambda: {
        "symbols": {"$SPX": "SPX"}, "roots": {"$SPX": ["SPX", "SPXW"]}})
    payload = _load("nested_SPX.json")
    extra = json.loads(json.dumps(payload["data"]["items"][0]))
    extra["root-symbol"] = "SPXO"
    for exp in extra["expirations"]:
        for s in exp["strikes"]:
            for k in ("call-streamer-symbol", "put-streamer-symbol"):
                if s.get(k):
                    s[k] = s[k].replace(".SPX", ".SPXO", 1)
    payload["data"]["items"].append(extra)
    subs, feed, _ = _make(getter=lambda sym: payload)
    assert subs.ensure("$SPX", TODAY) is True
    held = {name for _, name in feed.held}
    assert not any(n.startswith(".SPXO") for n in held)
    assert any(n.startswith(".SPX") for n in held)
