"""tastytrade DXLink client: a live in-memory book of option quotes and Greeks.

``DxlinkSession`` is one websocket (SETUP, AUTH, FEED channel, COMPACT feed).
``DxlinkFeed`` runs several of them on one asyncio loop in a background thread
and is the only thing other threads touch. Nothing here logs the quote token
or the (token-bearing) URL.
"""
import asyncio
import json
import logging
import math
import threading
import time

log = logging.getLogger("dxlink_feed")

EVENT_FIELDS = {
    "Quote": ["eventSymbol", "bidPrice", "askPrice", "bidSize", "askSize"],
    "Trade": ["eventSymbol", "price", "dayVolume", "size"],
    "Summary": ["eventSymbol", "openInterest", "dayOpenPrice", "dayHighPrice",
                "dayLowPrice", "prevDayClosePrice"],
    "Greeks": ["eventSymbol", "price", "volatility", "delta", "gamma", "theta",
               "rho", "vega"],
}
MAX_SESSIONS = 5
SUBSCRIBE_CHUNK = 500
_NAN_STRINGS = {"NaN", "Infinity", "-Infinity", "+Infinity"}


def _clean(value):
    if isinstance(value, str) and value in _NAN_STRINGS:
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def requested_layout():
    """Per type, the full COMPACT field list as requested (eventType first)."""
    return {t: ["eventType", *f] for t, f in EVENT_FIELDS.items()}


def decode_feed_data(data, layout=None):
    """COMPACT ``data`` -> [(event_type, fields dict)]. Accepts ``[type, vals]``,
    several pairs flattened (``[t1, v1, t2, v2]``) and a list of pairs."""
    out = []
    if not isinstance(data, list):
        return out
    pairs = []
    i = 0
    while i < len(data):
        item = data[i]
        if isinstance(item, str) and i + 1 < len(data) and isinstance(data[i + 1], list):
            pairs.append((item, data[i + 1]))
            i += 2
        elif isinstance(item, list) and len(item) == 2 and isinstance(item[0], str) \
                and isinstance(item[1], list):
            pairs.append((item[0], item[1]))
            i += 1
        else:
            i += 1
    layout = layout if layout is not None else requested_layout()
    for etype, values in pairs:
        names = layout.get(etype)
        if not names:
            continue
        stride = len(names)
        for start in range(0, len(values) - stride + 1, stride):
            row = values[start:start + stride]
            out.append((etype, {n: _clean(v) for n, v in zip(names, row)
                                if n != "eventType"}))
    return out


class LiveBook:
    """Latest event per (symbol, type), with arrival time. Thread-safe."""

    def __init__(self):
        self._lock = threading.Lock()
        self._rows = {}

    def apply(self, event_type, fields, now):
        symbol = fields.get("eventSymbol")
        if not symbol:
            return
        with self._lock:
            row = self._rows.setdefault(symbol, {"at": {}})
            row[event_type] = dict(fields)
            row["at"][event_type] = now

    def get(self, symbol):
        with self._lock:
            row = self._rows.get(symbol)
            if row is None:
                return None
            return {k: (dict(v) if isinstance(v, dict) else v) for k, v in row.items()}

    def newest(self, symbols):
        best = None
        with self._lock:
            for s in symbols:
                row = self._rows.get(s)
                if row and row["at"]:
                    t = max(row["at"].values())
                    if best is None or t > best:
                        best = t
        return best


class SubscriptionLedger:
    """What each session should be subscribed to, capped per session."""

    def __init__(self, cap):
        self._cap = int(cap)
        self._lock = threading.Lock()
        self._items = {}
        self._warned = set()

    def add(self, session_id, items):
        """Returns the items held after the call (new or already there)."""
        accepted = []
        with self._lock:
            held = self._items.setdefault(session_id, set())
            for item in items:
                item = tuple(item)
                if item in held:
                    accepted.append(item)
                elif len(held) < self._cap:
                    held.add(item)
                    accepted.append(item)
                elif session_id not in self._warned:
                    self._warned.add(session_id)
                    log.warning("session %s at its subscription cap (%d); refusing more",
                                session_id, self._cap)
        return accepted

    def remove(self, session_id, items):
        with self._lock:
            held = self._items.get(session_id, set())
            for item in items:
                held.discard(tuple(item))
            if len(held) < self._cap:
                self._warned.discard(session_id)

    def has(self, session_id, item):
        with self._lock:
            return tuple(item) in self._items.get(session_id, ())

    def holder(self, item):
        item = tuple(item)
        with self._lock:
            for sid, held in self._items.items():
                if item in held:
                    return sid
        return None

    def items(self, session_id):
        with self._lock:
            return sorted(self._items.get(session_id, ()))

    def used(self, session_id):
        with self._lock:
            return len(self._items.get(session_id, ()))

    def room(self, session_id):
        return self._cap - self.used(session_id)


async def _default_connect(url):
    from websockets.asyncio.client import connect
    return await connect(url, open_timeout=15, max_size=None)


class DxlinkSession:
    def __init__(self, session_id, auth, book, ledger, *, connect=None,
                 clock=time.monotonic, sleep=asyncio.sleep, keepalive_sec=30.0,
                 backoff_start=1.0, backoff_max=60.0, idle_timeout_sec=150.0,
                 healthy_cycle_sec=300.0):
        self.session_id = session_id
        self._auth = auth
        self._book = book
        self._ledger = ledger
        self._connect = connect or _default_connect
        self._clock = clock
        self._sleep = sleep
        self._keepalive_sec = keepalive_sec
        self._backoff_start = backoff_start
        self._backoff_max = backoff_max
        self._idle_timeout = idle_timeout_sec
        self._healthy_sec = healthy_cycle_sec
        self._ready_at = None
        self.connected = False
        self.last_event_at = None
        self._ws = None
        self._ready = False
        self._force_token = False
        self._layout = None
        self.stopped = False

    # -- public (loop thread) -------------------------------------------
    async def run(self):
        backoff = self._backoff_start
        prev_immediate = False
        while not self.stopped:
            immediate = False
            try:
                immediate = await self._cycle()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning("session %s dxlink error: %s", self.session_id,
                            type(exc).__name__)
            healthy = (self.connected_once and self._ready_at is not None
                       and self._clock() - self._ready_at >= self._healthy_sec)
            if healthy:
                backoff = self._backoff_start
            self.connected = False
            self._ready = False
            # A cycle that stayed up healthy_cycle_sec after FEED_CONFIG was a
            # success: its expiry may re-auth at once. Anything shorter counts
            # as a failure, so back-to-back failures wait the backoff.
            allow = immediate and (not prev_immediate or healthy)
            prev_immediate = immediate and not healthy
            if allow:
                continue
            log.info("session %s reconnecting in %.1fs", self.session_id, backoff)
            await self._sleep(backoff)
            backoff = min(backoff * 2, self._backoff_max)

    async def subscribe(self, items):
        new = [tuple(i) for i in items if not self._ledger.has(self.session_id, i)]
        accepted = self._ledger.add(self.session_id, items)
        fresh = [i for i in new if i in set(accepted)]
        if fresh and self._ready:
            await self._send_items("add", fresh)
        return accepted

    async def unsubscribe(self, items):
        gone = [tuple(i) for i in items if self._ledger.has(self.session_id, i)]
        self._ledger.remove(self.session_id, items)
        if gone and self._ready:
            await self._send_items("remove", gone)

    async def close(self):
        ws, self._ws = self._ws, None
        if ws is not None:
            try:
                await ws.close()
            except Exception:  # noqa: BLE001 - closing a dead socket
                pass

    # -- internals ---------------------------------------------------------
    connected_once = False

    async def _send(self, msg):
        ws = self._ws
        if ws is None:
            raise ConnectionError("no socket")
        await ws.send(json.dumps(msg))

    async def _send_items(self, key, items):
        for i in range(0, len(items), SUBSCRIBE_CHUNK):
            chunk = items[i:i + SUBSCRIBE_CHUNK]
            await self._send({"type": "FEED_SUBSCRIPTION", "channel": 1,
                              key: [{"type": t, "symbol": s} for t, s in chunk]})

    async def _token(self, force):
        got = await asyncio.to_thread(self._auth.quote_token, force=force)
        return got

    async def _cycle(self):
        """One connection. Returns True when the next cycle should start at once."""
        self.connected_once = False
        self._ready_at = None
        self._layout = None
        force, self._force_token = self._force_token, False
        got = await self._token(force)
        if not got:
            log.warning("session %s has no quote token yet", self.session_id)
            return False
        token, url = got
        self._ws = await self._connect(url)
        del url
        keep = None
        try:
            await self._send({"type": "SETUP", "channel": 0, "version": "0.1-DXF-JS/0.3.0",
                              "keepaliveTimeout": 60, "acceptKeepaliveTimeout": 60})
            keep = asyncio.ensure_future(self._keepalive())
            return await self._read_loop(token)
        finally:
            if keep is not None:
                keep.cancel()
            if self.connected:
                log.warning("session %s disconnected", self.session_id)
            self.connected = False
            self._ready = False
            await self.close()

    def _read_layout(self, msg, current=None):
        """The field order the server will actually send, by name, merged into
        ``current``. A type whose list lacks eventSymbol is refused; a
        difference is logged.

        The server sends FEED_CONFIG again the first time each event type is
        subscribed, naming only that type, so a type it does not name keeps
        the order already given (or the requested one, before any)."""
        asked = requested_layout()
        layout = dict(current) if current is not None else dict(asked)
        given = msg.get("eventFields")
        if not isinstance(given, dict):
            return layout
        differ = []
        for etype, want in asked.items():
            got = given.get(etype)
            if got is None:
                continue
            got = list(got)
            if "eventType" not in got:
                got = ["eventType", *got]
            if got != want:
                differ.append(etype)
            if "eventSymbol" not in got:
                log.warning("session %s: %s has no eventSymbol; not decoded",
                            self.session_id, etype)
                layout.pop(etype, None)
                continue
            layout[etype] = got
        if differ:
            log.warning("session %s: server field lists differ from the request for %s",
                        self.session_id, ", ".join(differ))
        return layout

    async def _keepalive(self):
        while True:
            await self._sleep(self._keepalive_sec)
            await self._send({"type": "KEEPALIVE", "channel": 0})

    async def _read_loop(self, token):
        auth_sent = False
        authorized = False
        while not self.stopped:
            raw = await asyncio.wait_for(self._ws.recv(), self._idle_timeout)
            try:
                msg = json.loads(raw)
            except (TypeError, ValueError):
                continue
            if not isinstance(msg, dict):
                continue
            kind = msg.get("type")
            if kind == "AUTH_STATE":
                state = msg.get("state")
                if state == "AUTHORIZED":
                    authorized = True
                    await self._send({"type": "CHANNEL_REQUEST", "channel": 1,
                                      "service": "FEED", "parameters": {"contract": "AUTO"}})
                elif state == "UNAUTHORIZED":
                    if authorized:
                        log.warning("session %s unauthorized mid-stream; new token",
                                    self.session_id)
                        self._force_token = True
                        return True
                    if auth_sent:
                        log.warning("session %s token rejected", self.session_id)
                        self._force_token = True
                        return False
                    auth_sent = True
                    await self._send({"type": "AUTH", "channel": 0, "token": token})
            elif kind == "CHANNEL_OPENED":
                await self._send({
                    "type": "FEED_SETUP", "channel": 1, "acceptAggregationPeriod": 0.1,
                    "acceptDataFormat": "COMPACT",
                    "acceptEventFields": {t: ["eventType", *f]
                                          for t, f in EVENT_FIELDS.items()}})
            elif kind == "FEED_CONFIG":
                first = self._layout is None
                self._layout = self._read_layout(msg, self._layout)
                if not first:
                    # The same connection naming a newly subscribed type's
                    # fields: nothing was lost, so nothing is re-sent. Re-sending
                    # the whole ledger here (once per type) breached the
                    # login's subscription-change rate: BAD_ACTION bursts.
                    continue
                self._ready = True
                self._ready_at = self._clock()
                self.connected = True
                self.connected_once = True
                log.info("session %s feed ready", self.session_id)
                held = [tuple(i) for i in self._ledger.items(self.session_id)]
                if held:
                    await self._send_items("add", held)
            elif kind == "FEED_DATA":
                now = self._clock()
                for etype, fields in decode_feed_data(msg.get("data"), self._layout):
                    self._book.apply(etype, fields, now)
                    self.last_event_at = now
            elif kind == "ERROR":
                log.warning("session %s server error: %s (%s)", self.session_id,
                            msg.get("error"), msg.get("message") or "no reason given")


class DxlinkFeed:
    def __init__(self, auth, sessions, cap, *, connect=None, clock=time.monotonic,
                 sleep=asyncio.sleep, keepalive_sec=30.0, backoff_start=1.0,
                 backoff_max=60.0, call_timeout=30.0, healthy_cycle_sec=300.0):
        self.normal = max(1, min(int(sessions), MAX_SESSIONS))
        self.book = LiveBook()
        self._ledger = SubscriptionLedger(cap)
        self._sessions = [
            DxlinkSession(i, auth, self.book, self._ledger, connect=connect, clock=clock,
                          sleep=sleep, keepalive_sec=keepalive_sec,
                          backoff_start=backoff_start, backoff_max=backoff_max,
                          healthy_cycle_sec=healthy_cycle_sec)
            for i in range(MAX_SESSIONS)]
        self._tasks = {}
        self._loop = None
        self._thread = None
        self._call_timeout = call_timeout

    def start(self):
        if self._thread is not None:
            return
        ready = threading.Event()

        def _main():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self._loop = loop
            ready.set()
            loop.run_forever()
            loop.close()

        self._thread = threading.Thread(target=_main, name="dxlink-feed", daemon=True)
        self._thread.start()
        ready.wait(5)
        for i in range(self.normal):
            self._loop.call_soon_threadsafe(self._ensure_task, i)

    def stop(self):
        loop, thread = self._loop, self._thread
        if loop is None or thread is None:
            return

        async def _shutdown():
            for s in self._sessions:
                s.stopped = True  # python 3.11 wait_for can swallow a cancel
            tasks = list(self._tasks.values())
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            for s in self._sessions:
                await s.close()

        try:
            asyncio.run_coroutine_threadsafe(_shutdown(), loop).result(10)
        except Exception as exc:  # noqa: BLE001 - shutting down anyway
            log.warning("dxlink shutdown: %s", type(exc).__name__)
        loop.call_soon_threadsafe(loop.stop)
        thread.join(5)
        self._thread = None
        self._loop = None
        self._tasks = {}

    def _ensure_task(self, sid):
        if sid not in self._tasks:
            self._tasks[sid] = asyncio.ensure_future(self._sessions[sid].run())

    async def _subscribe(self, items, reserve):
        ids = range(self.normal, MAX_SESSIONS) if reserve else range(self.normal)
        if not ids:
            log.warning("no reserve session left (all %d are normal): refused "
                        "%d standby subscriptions", self.normal, len(items))
            return []
        accepted = []
        groups = {}
        refused = 0
        for item in items:
            item = tuple(item)
            holder = self._ledger.holder(item)
            if holder is not None and holder in ids:
                accepted.append(item)
                continue
            sid = max(ids, key=lambda i: (self._ledger.room(i) - len(groups.get(i, ())), -i))
            if self._ledger.room(sid) - len(groups.get(sid, ())) <= 0:
                refused += 1
                continue
            groups.setdefault(sid, []).append(item)
        if refused:
            log.warning("refused %d subscriptions: no session has room", refused)
        for sid, group in groups.items():
            self._ensure_task(sid)
            accepted.extend(await self._sessions[sid].subscribe(group))
        return accepted

    async def _unsubscribe(self, items):
        for s in self._sessions:
            mine = [i for i in items if self._ledger.has(s.session_id, i)]
            if mine:
                await s.unsubscribe(mine)

    def _call(self, coro, default):
        if self._loop is None:
            coro.close()
            return default
        try:
            return asyncio.run_coroutine_threadsafe(coro, self._loop).result(self._call_timeout)
        except Exception as exc:  # noqa: BLE001 - caller gets the default, loudly
            log.warning("dxlink call failed: %s", type(exc).__name__)
            return default

    def subscribe(self, items, reserve=False):
        return self._call(self._subscribe(list(items), reserve), [])

    def unsubscribe(self, items):
        self._call(self._unsubscribe(list(items)), None)

    def state(self):
        rows = [{"id": s.session_id, "connected": s.connected,
                 "used": self._ledger.used(s.session_id),
                 "last_event_at": s.last_event_at} for s in self._sessions]
        times = [r["last_event_at"] for r in rows if r["last_event_at"] is not None]
        return {"connected": any(r["connected"] for r in rows),
                "sessions": rows,
                "last_event_at": max(times) if times else None}
