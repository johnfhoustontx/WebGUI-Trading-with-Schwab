import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import dxlink_feed as dx  # noqa: E402


class FakeSocket:
    """Answers the handshake like the real server; tests push FEED_DATA etc."""

    def __init__(self, auto=True):
        self.sent = []
        self.inbox = asyncio.Queue()
        self.closed = False
        self.auto = auto

    async def send(self, text):
        msg = json.loads(text)
        self.sent.append(msg)
        if not self.auto:
            return
        kind = msg["type"]
        if kind == "SETUP":
            self.push({"type": "SETUP", "channel": 0})
            self.push({"type": "AUTH_STATE", "channel": 0, "state": "UNAUTHORIZED"})
        elif kind == "AUTH":
            self.push({"type": "AUTH_STATE", "channel": 0, "state": "AUTHORIZED"})
        elif kind == "CHANNEL_REQUEST":
            self.push({"type": "CHANNEL_OPENED", "channel": 1})
        elif kind == "FEED_SETUP":
            self.push({"type": "FEED_CONFIG", "channel": 1})

    def push(self, msg):
        self.inbox.put_nowait(json.dumps(msg))

    def drop(self):
        self.inbox.put_nowait(ConnectionError("gone"))

    async def recv(self):
        item = await self.inbox.get()
        if isinstance(item, Exception):
            raise item
        return item

    async def close(self):
        self.closed = True

    def types(self):
        return [m["type"] for m in self.sent]


class FakeAuth:
    def __init__(self, tokens=None):
        self.calls = []
        self.tokens = tokens

    def quote_token(self, force=False):
        self.calls.append(force)
        if self.tokens is not None:
            if not self.tokens:
                return None
            return self.tokens.pop(0)
        return ("tok", "wss://example.invalid/realtime")


def make_connect(sockets):
    made = []

    async def connect(url):
        s = sockets.pop(0) if sockets else FakeSocket()
        made.append(s)
        return s

    connect.made = made
    return connect


async def until(pred, timeout=1.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        await asyncio.sleep(0.005)
    return pred()


def build(connect, auth=None, cap=100, **kw):
    book = dx.LiveBook()
    ledger = dx.SubscriptionLedger(cap)
    kw.setdefault("backoff_start", 0.01)
    kw.setdefault("keepalive_sec", 30)
    s = dx.DxlinkSession(0, auth or FakeAuth(), book, ledger, connect=connect, **kw)
    return s, book, ledger


def test_handshake_order():
    async def go():
        sock = FakeSocket()
        s, _, ledger = build(make_connect([sock]))
        ledger.add(0, [("Quote", ".SPXW261218C6000")])
        t = asyncio.ensure_future(s.run())
        assert await until(lambda: "FEED_SUBSCRIPTION" in sock.types())
        t.cancel()
        types = sock.types()
        assert types == ["SETUP", "AUTH", "CHANNEL_REQUEST", "FEED_SETUP",
                         "FEED_SUBSCRIPTION"]
        assert sock.sent[0]["version"] == "0.1-DXF-JS/0.3.0"
        assert sock.sent[1]["token"] == "tok"
        assert sock.sent[2]["parameters"] == {"contract": "AUTO"}
        assert sock.sent[3]["acceptDataFormat"] == "COMPACT"
        assert sock.sent[3]["acceptEventFields"]["Greeks"][0] == "eventType"
        assert sock.sent[4]["add"] == [{"type": "Quote", "symbol": ".SPXW261218C6000"}]
    asyncio.run(go())


def test_compact_feed_data_decodes_two_events():
    async def go():
        sock = FakeSocket()
        s, book, _ = build(make_connect([sock]), clock=lambda: 42.0)
        t = asyncio.ensure_future(s.run())
        assert await until(lambda: s.connected)
        sock.push({"type": "FEED_DATA", "channel": 1, "data": [
            "Quote", ["Quote", "A", 1.5, 1.7, 10, 12, "Quote", "B", 2.0, 2.2, 3, 4]]})
        sock.push({"type": "FEED_DATA", "channel": 1, "data": [
            "Trade", ["Trade", "A", 1.6, 100, 2],
            "Summary", ["Summary", "A", 55, 1, 2, 0.5, 1.1]]})
        assert await until(lambda: book.get("A") and "Summary" in book.get("A"))
        t.cancel()
        a = book.get("A")
        assert a["Quote"]["bidPrice"] == 1.5 and a["Quote"]["askSize"] == 12
        assert a["Trade"]["dayVolume"] == 100
        assert a["Summary"]["openInterest"] == 55
        assert a["at"]["Quote"] == 42.0
        assert book.get("B")["Quote"]["askPrice"] == 2.2
        assert book.newest(["A", "B", "Z"]) == 42.0
        assert book.newest(["Z"]) is None
        assert s.last_event_at == 42.0
    asyncio.run(go())


def test_nan_fields_stored_as_none():
    ev = dx.decode_feed_data(["Greeks", ["Greeks", "X", "NaN", 0.2, -0.4, "Infinity",
                                          float("nan"), 0.1, 0.2]])
    f = ev[0][1]
    assert f["price"] is None and f["volatility"] == 0.2 and f["delta"] == -0.4
    assert f["gamma"] is None and f["theta"] is None and f["vega"] == 0.2


def test_ledger_refuses_past_cap():
    led = dx.SubscriptionLedger(2)
    got = led.add(0, [("Quote", "a"), ("Quote", "b"), ("Quote", "c")])
    assert got == [("Quote", "a"), ("Quote", "b")]
    assert led.used(0) == 2
    assert led.add(0, [("Quote", "a")]) == [("Quote", "a")]
    led.remove(0, [("Quote", "a")])
    assert led.used(0) == 1
    assert led.used(3) == 0


def test_keepalive_sent():
    async def go():
        sock = FakeSocket()
        s, _, _ = build(make_connect([sock]), keepalive_sec=0.01)
        t = asyncio.ensure_future(s.run())
        assert await until(lambda: sock.types().count("KEEPALIVE") >= 2)
        t.cancel()
        assert {"type": "KEEPALIVE", "channel": 0} in sock.sent
    asyncio.run(go())


def test_unauthorized_reauths_and_resubscribes():
    async def go():
        first, second = FakeSocket(), FakeSocket()
        auth = FakeAuth()
        s, book, ledger = build(make_connect([first, second]), auth=auth)
        ledger.add(0, [("Greeks", "A")])
        t = asyncio.ensure_future(s.run())
        assert await until(lambda: s.connected)
        first.push({"type": "FEED_DATA", "channel": 1, "data": [
            "Quote", ["Quote", "A", 1, 2, 3, 4]]})
        assert await until(lambda: book.get("A") is not None)
        first.push({"type": "AUTH_STATE", "channel": 0, "state": "UNAUTHORIZED"})
        assert await until(lambda: "FEED_SUBSCRIPTION" in second.types())
        t.cancel()
        assert auth.calls == [False, True]
        assert second.sent[-1]["add"] == [{"type": "Greeks", "symbol": "A"}]
        assert book.get("A")["Quote"]["bidPrice"] == 1
    asyncio.run(go())


def test_disconnect_reconnects_with_backoff():
    async def go():
        first, second = FakeSocket(), FakeSocket()
        sleeps = []

        async def fake_sleep(d):
            sleeps.append(d)
            await asyncio.sleep(0)

        # keepalive uses the same sleep: make it block so only backoff is recorded
        s, _, ledger = build(make_connect([first, second]), sleep=fake_sleep,
                             keepalive_sec=0, backoff_start=1.0)
        ledger.add(0, [("Quote", "A")])
        t = asyncio.ensure_future(s.run())
        assert await until(lambda: s.connected)
        first.drop()
        assert await until(lambda: "FEED_SUBSCRIPTION" in second.types())
        t.cancel()
        assert 1.0 in sleeps
        assert first.closed
    asyncio.run(go())


def test_no_token_waits_backoff_without_spinning():
    async def go():
        auth = FakeAuth(tokens=[])
        sleeps = []

        async def fake_sleep(d):
            sleeps.append(d)
            await asyncio.sleep(0.01)

        s, _, _ = build(make_connect([]), auth=auth, sleep=fake_sleep,
                        backoff_start=1.0, backoff_max=4.0)
        t = asyncio.ensure_future(s.run())
        await asyncio.sleep(0.15)
        t.cancel()
        assert sleeps[:4] == [1.0, 2.0, 4.0, 4.0]
        assert len(auth.calls) <= len(sleeps) + 1
    asyncio.run(go())


def test_feed_splits_normal_and_reserve_and_caps():
    sockets = [FakeSocket() for _ in range(5)]
    feed = dx.DxlinkFeed(FakeAuth(), 2, 3, connect=make_connect(sockets),
                         backoff_start=0.01)
    feed.start()
    try:
        items = [("Quote", f"S{i}") for i in range(8)]
        got = feed.subscribe(items)
        assert len(got) == 6  # 2 sessions x cap 3
        assert feed.subscribe(items[:1]) == items[:1]  # already held
        res = feed.subscribe([("Quote", "R1")], reserve=True)
        assert res == [("Quote", "R1")]
        st = feed.state()
        used = {r["id"]: r["used"] for r in st["sessions"]}
        assert used[0] == 3 and used[1] == 3 and sum(used[i] for i in (2, 3, 4)) == 1
        end = time.monotonic() + 1
        while time.monotonic() < end and not feed.state()["connected"]:
            time.sleep(0.01)
        assert feed.state()["connected"]
        feed.unsubscribe([("Quote", "S0")])
        assert feed.state()["sessions"][0]["used"] + feed.state()["sessions"][1]["used"] == 5
    finally:
        feed.stop()
    assert feed.subscribe([("Quote", "x")]) == []


class FlakyAuthSocket(FakeSocket):
    """Sends UNAUTHORIZED right after every AUTHORIZED."""

    async def send(self, text):
        await super().send(text)
        if json.loads(text)["type"] == "AUTH":
            self.push({"type": "AUTH_STATE", "channel": 0, "state": "UNAUTHORIZED"})


def test_repeated_mid_stream_unauthorized_backs_off():
    async def go():
        auth = FakeAuth()
        sleeps = []

        async def fake_sleep(d):
            sleeps.append(d)
            await asyncio.sleep(0.01)

        s, _, _ = build(make_connect([FlakyAuthSocket() for _ in range(200)]),
                        auth=auth, sleep=fake_sleep, keepalive_sec=1000,
                        backoff_start=1.0, backoff_max=4.0)
        t = asyncio.ensure_future(s.run())
        await asyncio.sleep(0.3)
        t.cancel()
        backoffs = [d for d in sleeps if d != 1000]
        assert backoffs and backoffs[0] == 1.0
        assert len(auth.calls) <= 2 * len(backoffs) + 2
    asyncio.run(go())


def test_feed_refusal_logged_once_and_never_sent(caplog):
    import logging
    connect = make_connect([FakeSocket() for _ in range(5)])
    feed = dx.DxlinkFeed(FakeAuth(), 1, 2, connect=connect,
                         backoff_start=0.01)
    feed.start()
    try:
        with caplog.at_level(logging.WARNING, logger="dxlink_feed"):
            got = feed.subscribe([("Quote", f"S{i}") for i in range(5)])
        refusals = [r for r in caplog.records if "refused" in r.getMessage()]
        assert len(refusals) == 1
        assert len(got) == 2
        time.sleep(0.2)
        sent = {a["symbol"] for sk in connect.made for m in sk.sent
                if m["type"] == "FEED_SUBSCRIPTION" for a in m.get("add", [])}
        assert connect.made and sent == {s for _, s in got}
    finally:
        feed.stop()


def test_feed_config_reordered_fields_decode_by_name(caplog):
    import logging

    async def go():
        sock = FakeSocket()
        s, book, _ = build(make_connect([sock]))
        orig = sock.push

        def push(msg):
            if msg["type"] == "FEED_CONFIG":
                msg = dict(msg, eventFields={
                    "Quote": ["eventType", "eventSymbol", "askPrice", "bidPrice",
                              "bidSize", "askSize"],
                    "Trade": ["eventType", "price", "dayVolume", "size"]})
            orig(msg)

        sock.push = push
        t = asyncio.ensure_future(s.run())
        assert await until(lambda: s.connected)
        sock.inbox.put_nowait(json.dumps({"type": "FEED_DATA", "channel": 1, "data": [
            "Quote", ["Quote", "A", 2.2, 1.5, 10, 12],
            "Trade", ["Trade", 1.6, 100, 2]]}))
        await asyncio.sleep(0.05)
        t.cancel()
        q = book.get("A")["Quote"]
        assert q["askPrice"] == 2.2 and q["bidPrice"] == 1.5
        assert book.get("A").get("Trade") is None  # no eventSymbol: refused
    with caplog.at_level(logging.WARNING, logger="dxlink_feed"):
        asyncio.run(go())
    assert any("differ" in r.getMessage() for r in caplog.records)


def _subscriptions(sock):
    return [m for m in sock.sent if m["type"] == "FEED_SUBSCRIPTION"]


def test_a_later_feed_config_does_not_resend_what_is_held(caplog):
    """The real server sends FEED_CONFIG again the first time each event type is
    subscribed (probed on the box 2026-12-20: one per Quote, Trade, Summary,
    Greeks), carrying only that type's fields. It is not a new connection. Each
    one used to re-send the WHOLE ledger - 12,896 items a session, four times in
    a second, on a login capped at 10,000 changes a minute - and the server
    answered with bursts of BAD_ACTION."""
    import logging

    async def go():
        sock = FakeSocket()
        s, _, ledger = build(make_connect([sock]))
        ledger.add(0, [("Quote", "A"), ("Greeks", "B")])
        t = asyncio.ensure_future(s.run())
        assert await until(lambda: len(_subscriptions(sock)) == 1)
        for etype in ("Quote", "Greeks"):
            sock.push({"type": "FEED_CONFIG", "channel": 1, "eventFields": {
                etype: dx.requested_layout()[etype]}})
        await asyncio.sleep(0.05)
        t.cancel()
        assert len(_subscriptions(sock)) == 1
    with caplog.at_level(logging.INFO, logger="dxlink_feed"):
        asyncio.run(go())
    assert sum("feed ready" in r.getMessage() for r in caplog.records) == 1


def test_a_per_type_feed_config_keeps_the_layout_already_given():
    """A later FEED_CONFIG names one type. The order the server gave earlier for
    the others must survive it, or their FEED_DATA decodes into the wrong
    fields (here Quote's bid and ask would swap)."""
    async def go():
        sock = FakeSocket()
        s, book, _ = build(make_connect([sock]))
        orig = sock.push

        def push(msg):
            if msg["type"] == "FEED_CONFIG" and "eventFields" not in msg:
                msg = dict(msg, eventFields={
                    "Quote": ["eventType", "eventSymbol", "askPrice", "bidPrice",
                              "bidSize", "askSize"]})
            orig(msg)

        sock.push = push
        t = asyncio.ensure_future(s.run())
        assert await until(lambda: s.connected)
        sock.push({"type": "FEED_CONFIG", "channel": 1, "eventFields": {
            "Trade": dx.requested_layout()["Trade"]}})
        sock.push({"type": "FEED_DATA", "channel": 1, "data": [
            "Quote", ["Quote", "A", 2.2, 1.5, 10, 12]]})
        assert await until(lambda: book.get("A") is not None)
        t.cancel()
        q = book.get("A")["Quote"]
        assert q["askPrice"] == 2.2 and q["bidPrice"] == 1.5
    asyncio.run(go())


def test_a_server_error_is_logged_with_its_reason(caplog):
    """ERROR carries ``message``, the server's reason (the DXLink spec makes it
    required). Logging only the code left BAD_ACTION unexplained for days."""
    import logging

    async def go():
        sock = FakeSocket()
        s, _, _ = build(make_connect([sock]))
        t = asyncio.ensure_future(s.run())
        assert await until(lambda: s.connected)
        sock.push({"type": "ERROR", "channel": 1, "error": "BAD_ACTION",
                   "message": "subscription rate limit exceeded"})
        await asyncio.sleep(0.05)
        t.cancel()
    with caplog.at_level(logging.WARNING, logger="dxlink_feed"):
        asyncio.run(go())
    errs = [r.getMessage() for r in caplog.records if "server error" in r.getMessage()]
    assert errs and "BAD_ACTION" in errs[0]
    assert "subscription rate limit exceeded" in errs[0]


class ExpiringSocket(FakeSocket):
    """Reaches FEED_CONFIG, then the token expires."""

    async def send(self, text):
        await super().send(text)
        if json.loads(text)["type"] == "FEED_SETUP":
            self.push({"type": "AUTH_STATE", "channel": 0, "state": "UNAUTHORIZED"})


def test_second_expiry_after_long_cycle_reauths_immediately():
    async def go():
        auth = FakeAuth()
        socks = [ExpiringSocket(), ExpiringSocket(), FakeSocket()]
        sleeps = []

        async def fake_sleep(d):
            sleeps.append(d)
            await asyncio.sleep(0.01)

        tick = {"t": 0.0}

        def clock():
            tick["t"] += 400.0  # each reading is 400 s later: cycles are long
            return tick["t"]

        s, _, _ = build(make_connect(socks), auth=auth, sleep=fake_sleep,
                        keepalive_sec=1000, backoff_start=1.0, clock=clock)
        t = asyncio.ensure_future(s.run())
        assert await until(lambda: len(auth.calls) >= 3 and s.connected)
        t.cancel()
        assert [d for d in sleeps if d != 1000] == []
        assert auth.calls == [False, True, True]
    asyncio.run(go())


def test_feed_config_then_unauthorized_every_time_backs_off():
    async def go():
        auth = FakeAuth()
        sleeps = []

        async def fake_sleep(d):
            sleeps.append(d)
            await asyncio.sleep(0.01)

        s, _, _ = build(make_connect([ExpiringSocket() for _ in range(300)]),
                        auth=auth, sleep=fake_sleep, keepalive_sec=1000,
                        backoff_start=1.0, backoff_max=8.0)
        t = asyncio.ensure_future(s.run())
        await asyncio.sleep(0.4)
        t.cancel()
        b = [d for d in sleeps if d != 1000]
        assert len(b) >= 4 and b[:4] == [1.0, 2.0, 4.0, 8.0]
        assert len(auth.calls) <= 2 * len(b) + 2
    asyncio.run(go())


# -- pacing: 46,000 items at once on a login capped at 10,000 changes a minute --
def _adds(sock):
    return [(a["type"], a["symbol"]) for m in _subscriptions(sock)
            for a in m.get("add", [])]


def test_pacer_spreads_changes_over_the_minute():
    now = [100.0]
    p = dx.SubscriptionPacer(6000, clock=lambda: now[0])  # 100 a second
    assert p.reserve(500) == 0.0        # an idle pacer sends at once
    assert p.reserve(500) == 5.0        # the next waits its share
    assert p.reserve(100) == 10.0
    now[0] = 200.0
    assert p.reserve(500) == 0.0
    p.hold(60.0)
    assert p.reserve(1) == 60.0


def test_reconnect_paces_the_whole_ledger_across_sessions(monkeypatch):
    """2026-12-21 18:39: the daily token expiry reconnected three sessions, each
    re-sent ~15,500 items at once and over half were refused for good."""
    monkeypatch.setattr(dx, "SUBSCRIBE_CHUNK", 10)

    async def go():
        now, sent_at = [0.0], []

        async def sleep(d):
            if d >= 1000:               # the keepalive
                await asyncio.Event().wait()
            now[0] = max(now[0], now[0] + d)
            await asyncio.sleep(0)

        pacer = dx.SubscriptionPacer(600, clock=lambda: now[0])  # 10 a second
        socks, tasks = [], []
        for _ in range(2):
            sock = FakeSocket()
            s, _, ledger = build(make_connect([sock]), sleep=sleep, pacer=pacer,
                                 keepalive_sec=1000, clock=lambda: now[0])
            ledger.add(0, [("Quote", f".S{i:02d}") for i in range(40)])
            orig = sock.send

            async def send(text, orig=orig):
                m = json.loads(text)
                if m["type"] == "FEED_SUBSCRIPTION":
                    sent_at.append((now[0], len(m["add"])))
                await orig(text)

            sock.send = send
            socks.append(sock)
            tasks.append(asyncio.ensure_future(s.run()))
        assert await until(lambda: all(len(_adds(k)) == 40 for k in socks))
        for t in tasks:
            t.cancel()
        assert all(len(set(_adds(k))) == 40 for k in socks)
        # 80 items at 10 a second, the first ten at once
        assert sent_at[-1][0] >= 7.0
        assert all(n <= 10 for _, n in sent_at)
    asyncio.run(go())


def test_a_refused_subscription_is_sent_again(monkeypatch):
    """BAD_ACTION names no item, and the ledger called the refused ones held, so
    /ES and /NQ got no Trade for 20 hours."""
    async def go():
        sock, waits = FakeSocket(), []

        async def sleep(d):
            if d >= 1000:
                await asyncio.Event().wait()
            waits.append(d)
            await asyncio.sleep(0)

        s, _, ledger = build(make_connect([sock]), sleep=sleep, keepalive_sec=1000)
        ledger.add(0, [("Trade", "/ESH27:XCME")])
        t = asyncio.ensure_future(s.run())
        assert await until(lambda: len(_adds(sock)) == 1)
        sock.push({"type": "ERROR", "channel": 1, "error": "BAD_ACTION",
                   "message": "Your subscription rate is too high"})
        assert await until(lambda: len(_adds(sock)) == 2)
        t.cancel()
        assert _adds(sock) == [("Trade", "/ESH27:XCME")] * 2
        assert waits and waits[-1] > 50     # a whole rate window later
        assert await until(lambda: s.waiting == 0)
    asyncio.run(go())


def test_a_refused_removal_is_sent_again():
    async def go():
        sock = FakeSocket()

        async def sleep(d):
            if d >= 1000:
                await asyncio.Event().wait()
            await asyncio.sleep(0)

        s, _, ledger = build(make_connect([sock]), sleep=sleep, keepalive_sec=1000)
        ledger.add(0, [("Quote", "A")])
        t = asyncio.ensure_future(s.run())
        assert await until(lambda: len(_adds(sock)) == 1)
        s._recent.clear()
        await s.unsubscribe([("Quote", "A")])

        def removes():
            return [m for m in _subscriptions(sock) if "remove" in m]
        assert await until(lambda: len(removes()) == 1)
        sock.push({"type": "ERROR", "channel": 1, "error": "BAD_ACTION"})
        assert await until(lambda: len(removes()) == 2)
        t.cancel()
        assert len(_adds(sock)) == 1
    asyncio.run(go())


def test_underlyings_then_futures_options_are_sent_first():
    items = [("Greeks", ".SPY261222C700"), ("Trade", "/ESH27:XCME"),
             ("Quote", "SPY"), ("Trade", "./E4BZ6C7415:XCME"),
             ("Trade", ".SPY261222C700"), ("Quote", ".SPY261222C700")]
    assert sorted(items, key=dx._send_order) == [
        ("Quote", "SPY"), ("Trade", "/ESH27:XCME"),
        ("Trade", "./E4BZ6C7415:XCME"),
        ("Quote", ".SPY261222C700"), ("Greeks", ".SPY261222C700"),
        ("Trade", ".SPY261222C700")]


def test_state_counts_what_is_still_to_send(monkeypatch):
    monkeypatch.setattr(dx, "SUBSCRIBE_CHUNK", 2)

    async def go():
        sock = FakeSocket()

        async def sleep(d):
            await asyncio.Event().wait()    # the second message never gets its turn

        s, _, ledger = build(make_connect([sock]), sleep=sleep)
        ledger.add(0, [("Quote", f"S{i}") for i in range(5)])
        t = asyncio.ensure_future(s.run())
        assert await until(lambda: len(_adds(sock)) == 2 and s.waiting == 3)
        t.cancel()
    asyncio.run(go())
