"""Thin wrapper over redis-py — the storage/communication backbone.

``Bus`` provides three things over a single Redis (or Memurai) connection:

* a **versioned cache** (``cache_set`` / ``cache_get``) — each write bumps a
  version counter (``INCR``) then stores a :class:`CacheEnvelope`. The ``INCR``
  is atomic; the INCR+SET pair is best-effort (not a single transaction) —
  acceptable for the single-user app;
* **pub/sub** (``publish`` / ``subscribe``) for fan-out notifications;
* a **Redis Streams command queue** (``enqueue_command`` / ``consume_commands``
  / ``ack``) with consumer groups.

Under pytest (or with ``fake=True``) it auto-selects an in-memory
``fakeredis`` backend so tests need no live server.
"""
import hashlib
import logging
import json
from typing import cast
import os
import pathlib
import sys
import time
from datetime import datetime, timezone

from pydantic_core import to_json as _to_json

from shared.contracts.envelope import CacheEnvelope, Command

# Repo root on sys.path -> repo_paths is importable (same pattern as webgui/proxy.py).
_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from repo_paths import MEMURAI_URL  # noqa: E402
from shared import service_limits as _service_limits  # noqa: E402


log = logging.getLogger(__name__)


def _signature(payload) -> str | None:
    """A digest of ``payload`` as JSON, or None when it will not serialize.

    Two payloads with the same signature are stored as the same bytes: a tuple
    and a list of the same values sign alike, as they are stored alike. Key
    ORDER counts, so a dict rebuilt in another order reads as changed and is
    written; the builders here are deterministic. pydantic's serializer rather
    than ``json.dumps``: measured on a 1.3 MB history payload, 5 ms against 29."""
    try:
        return hashlib.blake2b(_to_json(payload), digest_size=16).hexdigest()
    except Exception:  # noqa: BLE001 — no signature means compare in full.
        return None


# The most of a dead letter's ``reason`` that is kept, in characters. A reason
# is a short phrase ("handler raised") except on the decode path, where it is
# an exception's repr. Not in config: it bounds a diagnostic string, and there
# is nothing for an operator to tune it against.
_DEAD_REASON_CHARS = 2048


def _head_of_fields(raw_fields, limit_bytes: int):
    """``(fields, cut)``: ``raw_fields`` with every text value longer than
    ``limit_bytes`` (UTF-8) cut to that and marked, and whether any was.

    For the dead-letter list, which a person reads. Returns the ORIGINAL object
    when nothing is over the limit, so a small command is recorded exactly as it
    always was; otherwise a NEW dict. ⚠ Never edits ``raw_fields``:
    ``drain_pending`` hands the same dict to its ``on_entry`` callback after
    dead-lettering it, and the service decodes the command from it to tell the
    page its request was lost. Anything that is not a dict, and any value that
    is not a ``str``, is left as it is. Cannot raise: ``surrogatepass`` encodes
    what strict UTF-8 refuses, and the cut is decoded with ``ignore``, which also
    drops a character the cut landed in the middle of."""
    if not isinstance(raw_fields, dict):
        return raw_fields, False
    out, cut = {}, False
    for key, value in raw_fields.items():
        # A character is at most four bytes, so a short string cannot be over
        # and is never encoded: every ordinary command takes this branch.
        if isinstance(value, str) and len(value) * 4 > limit_bytes:
            data = value.encode("utf-8", "surrogatepass")
            if len(data) > limit_bytes:
                value = (data[:limit_bytes].decode("utf-8", "ignore")
                         + f"...[truncated, {len(data)} bytes total]")
                cut = True
        out[key] = value
    return (out, True) if cut else (raw_fields, False)


class _Subscription:
    """Wraps a redis pubsub so callers get decoded dict payloads back.

    The first messages off a fresh pubsub are the subscribe confirmation, so we
    ignore those and poll within the timeout budget until a real message lands.
    """

    def __init__(self, pubsub):
        self._pubsub = pubsub

    def get_message(self, timeout: float):
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            raw = self._pubsub.get_message(
                ignore_subscribe_messages=True, timeout=remaining
            )
            if raw is None:
                continue
            if raw.get("type") == "message":
                return json.loads(raw["data"])
            # subscribe/unsubscribe confirmation — keep waiting.

    def close(self) -> None:
        """Unsubscribe and release the underlying pubsub connection."""
        self._pubsub.unsubscribe()
        self._pubsub.close()

    def __enter__(self) -> "_Subscription":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


# --- fake-bus backing store (tests only) ------------------------------------
# Prod has ONE Memurai, so every Bus in the process sees the same data. A fake
# that gave each Bus its own store would lie about exactly the thing several
# modules depend on: options_svc.compute._BRIEFING_BUS, trade_svc.compute._BUS,
# webgui/bus_client._bus and _scaffold's ``the_bus or Bus()`` all construct their
# OWN bus rather than receiving one, so a test handing a handler its own fake bus
# would have them reading an empty cache and passing down the degrade path.
#
# One FakeServer per RUNNING TEST gives both halves at once: shared within a
# test, clean between tests - and it needs no conftest wiring in any of the ~15
# suites that use the fake bus, because pytest rewrites PYTEST_CURRENT_TEST for
# every test (and phase). The phase suffix is stripped so a fixture's writes are
# visible in the test body.
_fake_servers: dict = {}


def _fake_server():
    import fakeredis

    key = os.environ.get("PYTEST_CURRENT_TEST", "").split(" ")[0]
    srv = _fake_servers.get(key)
    if srv is None:
        srv = fakeredis.FakeServer()
        _fake_servers.clear()      # only the current test's server is ever live
        _fake_servers[key] = srv
    return srv


def reset_fake_bus() -> None:
    """Drop the fake backing store (test hook; the per-test key usually suffices)."""
    _fake_servers.clear()


def env_password(url: str, environ=None):
    """The stack password to authenticate ``url`` with, or None.

    Only a URL that carries NO credential of its own gets it. A URL naming a
    user or a password is a different identity (the public screens' read-only
    ACL user), and handing it the admin password as well is how a URL with a
    user and no password ended up authenticating as the stack's full read/write
    user (audit SE-04). redis-py already lets a password in the URL win; this
    makes the rule explicit and covers the user-only case."""
    import urllib.parse

    environ = os.environ if environ is None else environ
    parts = urllib.parse.urlsplit(url or "")
    if parts.username or parts.password:
        return None
    return environ.get("MEMURAI_PASSWORD") or None


class Bus:
    def __init__(self, fake: bool = False, url: str | None = None):
        if fake or os.environ.get("PYTEST_CURRENT_TEST"):
            import fakeredis

            # protocol=2 is load-bearing for test SPEED, not behaviour. redis-py 8
            # defaults to RESP3, and on a RESP3 connect it runs the maintenance-
            # notifications handshake, which calls socket.getaddrinfo on fakeredis's
            # random UUID hostname. On Windows that waits for a slow NXDOMAIN:
            # ~1.27 s per client, paid again by every Bus(fake=True). RESP2 skips the
            # handshake (0.003 s). MaintNotificationsConfig(enabled=False) did NOT
            # avoid it. Response shapes are unchanged: legacy_responses=True already
            # maps RESP3 replies to RESP2 shapes (checked for every command the Bus
            # uses). The real client below keeps the default protocol.
            self._r = fakeredis.FakeStrictRedis(server=_fake_server(),
                                                decode_responses=True,
                                                protocol=2)
        else:
            import redis

            # Optional Memurai/Redis auth (backward-compatible): when MEMURAI_PASSWORD is
            # set AND Memurai is configured with `requirepass`, every service authenticates
            # with it. Unset → password=None → no AUTH, exactly as before.
            target = url or MEMURAI_URL
            # Socket timeouts (audit IO-05): without them a Redis stall froze every
            # caller, and the web process calls Redis from its event loop. Above
            # the longest blocking stream read (``poll_block_ms``, 1 s).
            self._r = redis.Redis.from_url(
                target, decode_responses=True, password=env_password(target),
                socket_timeout=_service_limits.redis_socket_timeout_sec(),
                socket_connect_timeout=_service_limits.redis_connect_timeout_sec())
        self._groups: set = set()  # (stream, group) consumer groups already ensured

    # --- versioned cache -------------------------------------------------
    def cache_set(
        self,
        key: str,
        payload: dict,
        event: str | None = None,
        skip_unchanged: bool = False,
        ttl: int | None = None,
    ) -> int:
        """Write ``payload`` under ``key`` and return its version.

        ``skip_unchanged`` — for periodic republishers (e.g. the options
        header / GEX-status ticks). When set, if the currently-stored payload is
        the one being written (decided from a stored digest, ``{key}:sig``, so
        the payload is not read back) the payload write is skipped: no ``INCR``,
        no envelope ``SET``, and no event publish, returning the existing version.
        This stops unchanged data from bumping the version and waking every GUI
        version-poller into a needless repaint. The ``{key}:ts`` freshness stamp
        IS still refreshed — see the comment at the short-circuit for why a
        publisher whose data legitimately stops moving must not look dead.

        ``ttl`` — seconds after which the key expires, applied to the payload AND
        its ``:ver``/``:ts`` side keys (an un-expired counter would outlive its
        payload as an orphan). Refreshed on every write, so a view that is still
        being republished never expires under a reader. For per-entity keys that
        accumulate one-per-thing forever — the per-position rescue boards write
        one key per rescued trade and the bus has no delete API, so 37 had piled
        up in prod including boards for long-closed trades (2026-08-20).

        ``event`` — when given, the change event ``{"version": …}`` is published
        on that channel **as part of the same write** (pipelined with the
        ``SET``, one round trip), and is likewise skipped when ``skip_unchanged``
        short-circuits. (The ``INCR`` stays a separate call because its result is
        embedded in the stored envelope, so the ``SET`` value depends on it.)
        Callers that publish themselves can omit ``event`` — behaviour is then
        identical to the original two-line set+publish.
        """
        sig = _signature(payload) if skip_unchanged else None
        if skip_unchanged:
            unchanged_at = self._unchanged_version(key, payload, sig)
            if unchanged_at is not None:
                # Refresh the freshness side key even though the payload write is
                # skipped. This is the whole difference between the two stamps:
                # ``{key}:ts`` answers "when did the publisher last CONFIRM this is
                # current", which is what a freshness/health probe needs, while the
                # envelope's own ``ts`` still answers "when did it last CHANGE".
                #
                # Without it a healthy publisher looks dead whenever its data
                # legitimately stops moving: market_svc polls round the clock, but
                # over a weekend the quotes are frozen, every poll produces a
                # byte-identical payload, and cache:market:dashboard measured 18h
                # "stale" on the System Status board while the service was fine.
                # The bug is latent in EVERY skip_unchanged view, not just that one.
                #
                # Costs one SET per skipped publish and — deliberately — does NOT
                # touch ``:ver``, so the version-pollers this flag exists to protect
                # still see nothing and still do not repaint.
                self._r.set(f"{key}:ts", datetime.now(timezone.utc).isoformat())
                if ttl is not None:
                    # A skipped publish still means "this is current" — renew the
                    # whole family or a static-but-live view expires mid-session.
                    for k in (key, f"{key}:ver", f"{key}:ts", f"{key}:sig"):
                        self._r.expire(k, ttl)
                return unchanged_at
        version = self._r.incr(f"{key}:ver")
        env = CacheEnvelope(
            version=version,
            ts=datetime.now(timezone.utc).isoformat(),
            payload=payload,
        )
        # ``{key}:ts`` is a tiny side key (like ``:ver``) so freshness probes
        # (cache_metas) never deserialize the payload. Written in the same pipeline
        # as the SET. NOTE it is NOT simply a mirror of the envelope ts: a
        # skip_unchanged short-circuit refreshes it too (see above), so ``:ts`` is
        # "last confirmed current" while the envelope's ts is "last changed".
        pipe = self._r.pipeline()
        pipe.set(key, env.to_json())
        pipe.set(f"{key}:ts", env.ts)
        # The signature is of THIS payload or it is gone: a write that keeps
        # none must not leave an older one behind to match a later write.
        if sig is not None:
            pipe.set(f"{key}:sig", sig)
        else:
            pipe.delete(f"{key}:sig")
        if ttl is not None:
            for k in (key, f"{key}:ver", f"{key}:ts", f"{key}:sig"):
                pipe.expire(k, ttl)
        if event is not None:
            pipe.publish(event, json.dumps({"version": version}))
        pipe.execute()
        return version

    def _unchanged_version(self, key, payload, sig) -> int | None:
        """The stored version when ``payload`` is what ``key`` already holds,
        else None.

        Decided from ``{key}:sig``, a digest of the stored payload, so the
        payload itself is not fetched and parsed just to be compared (the gamma
        history keys are over a megabyte each, checked every minute). A key
        with no signature yet - written by an older build, or by a write that
        did not ask for the check - is compared in full once, and signed."""
        pipe = self._r.pipeline()
        pipe.get(f"{key}:sig")
        pipe.get(f"{key}:ver")
        pipe.exists(key)
        stored_sig, ver, exists = pipe.execute()
        if not exists or ver is None:
            return None
        if sig is not None and stored_sig is not None:
            return int(cast(str, ver)) if stored_sig == sig else None
        current = self.cache_get(key)
        if current is None or current.payload != payload:
            return None
        if sig is not None:
            self._r.set(f"{key}:sig", sig)
        return current.version

    def cache_get(self, key: str) -> CacheEnvelope | None:
        raw = self._r.get(key)
        if raw is None:
            return None
        # Every client here is built with decode_responses=True (both branches of
        # __init__), so redis returns str; the stubs' bytes|str is the general
        # case, not ours. cast rather than ignore, so the invariant is stated.
        return CacheEnvelope.from_json(cast(str, raw))

    def cache_version(self, key: str) -> int | None:
        """Read just the version counter (``{key}:ver``) — NO payload deserialize.

        ``cache_set`` keeps this counter in lockstep with the stored envelope's
        ``version`` (INCR on every write, untouched when ``skip_unchanged`` skips).
        A cheap change-probe for version-poll timers: ``GET`` a tiny int instead
        of fetching + JSON-deserializing the whole payload envelope."""
        v = self._r.get(f"{key}:ver")
        return int(v) if v is not None else None

    def cache_versions(self, keys) -> dict:
        """Pipelined :meth:`cache_version` for many keys → ``{key: int|None}``.

        One round-trip for the whole batch (e.g. the Gamma page's four views)."""
        keys = list(keys)
        if not keys:
            return {}
        pipe = self._r.pipeline()
        for k in keys:
            pipe.get(f"{k}:ver")
        vals = pipe.execute()
        return {k: (int(v) if v is not None else None) for k, v in zip(keys, vals)}

    def cache_metas(self, keys) -> dict:
        """Pipelined ``(version, ts)`` probe for many keys → ``{key: (int|None, str|None)}``.

        Reads only the tiny ``:ver`` + ``:ts`` side keys — NO payload deserialize.
        One round-trip for the whole batch (e.g. the watcher's freshness views).
        ``ts`` may be None for a key written before the ``:ts`` side key existed —
        callers needing back-compat can fall back to ``cache_get`` for those."""
        keys = list(keys)
        if not keys:
            return {}
        pipe = self._r.pipeline()
        for k in keys:
            pipe.get(f"{k}:ver")
            pipe.get(f"{k}:ts")
        vals = pipe.execute()
        out = {}
        for i, k in enumerate(keys):
            ver, ts = vals[2 * i], vals[2 * i + 1]
            out[k] = (int(ver) if ver is not None else None, ts)
        return out

    # --- pub/sub ---------------------------------------------------------
    def publish(self, channel: str, message: dict) -> None:
        self._r.publish(channel, json.dumps(message))

    def subscribe(self, channel: str) -> _Subscription:
        pubsub = self._r.pubsub()
        pubsub.subscribe(channel)
        return _Subscription(pubsub)

    # --- command stream --------------------------------------------------
    @staticmethod
    def dead_letter_key(stream: str) -> str:
        """The dead-letter list name for a command ``stream`` (``cmd:{domain}:dead``)."""
        return f"{stream}:dead"

    def enqueue_command(self, stream: str, command: dict) -> str:
        cmd = Command(**command)
        # maxlen caps the stream so cmd:* can't grow forever. A single-user stack
        # issues at most a few commands a second, so the default of ~1000 is a
        # generous window for inspection/replay while guaranteeing bounded memory.
        #
        # ⚠ The cap is on the STREAM, not on its history. Redis drops the oldest
        # entries past it whether or not a consumer has read them, without a
        # dead letter and without an error: a service that is down or busy
        # while more than N commands arrive comes back to the newest N only.
        # test_a_full_stream_loses_its_oldest_commands_whether_or_not_they_ran
        # shows it. That is why the floor is 10 (shared.service_limits).
        #
        # The cap is PER STREAM (config/services.toml [stream_keep], read here on
        # every enqueue through shared.service_limits). It was one constant, sized
        # for commands of a few hundred bytes. A blog command carries a whole
        # document - up to config/blog.toml [limits] max_html_kb, shipped 512 KB -
        # so at 1000 entries cmd:blog could hold ~500 MB. It ships at 50.
        #
        # approximate=True lets Redis trim in whole macro nodes, which is cheap,
        # and means the stream may run OVER the cap by up to one node's worth:
        # 100 entries or 4096 bytes, whichever closes the node first (the server's
        # stream-node-max-entries / -bytes, at their defaults). Small commands
        # can overshoot by up to about a hundred; a document is far past 4096
        # bytes, so a node holds one or two of them and, exactly where the cap
        # matters, the overshoot is an entry or two.
        return cast(str, self._r.xadd(          # decode_responses=True -> str
            stream, {"data": cmd.to_json()},
            maxlen=_service_limits.stream_keep(stream), approximate=True
        ))

    def dead_letter(self, stream: str, raw_fields: dict, reason: str) -> None:
        """Record an un-processable command on the ``{stream}:dead`` list.

        A command handler that raises, or a stream entry that fails to decode,
        is routed here (rather than silently lost) so a human can inspect/replay
        it. We deliberately do NOT auto-re-execute — a stranded trade-opening
        command (e.g. ``paper_create`` / ``rescue_apply``) re-run could
        double-open a position. Stores the raw XADD fields + why.

        The fields are stored verbatim unless one is larger than
        ``[dead_letters] max_field_kb`` (config/services.toml, shipped 64). A
        command can carry a whole document - a blog draft is up to 512 KB - and
        this list keeps the newest 200 per stream, so stored whole a failing
        blog handler could park about 100 MB here. An oversized text field is
        cut to the limit and ends ``...[truncated, N bytes total]``, and the
        record gains ``"truncated": true``. The limit is on the field's UTF-8
        size; ``json.dumps`` below escapes non-ASCII, so the stored record can
        be larger than the limit, by a bounded factor.

        ⚠ A truncated record's ``data`` is no longer a command anything could
        decode. Nothing reads this list back as commands (``/health`` counts it
        and a person reads it); a replay tool would have to check ``truncated``.

        ``reason`` is bounded too, at ``_DEAD_REASON_CHARS``: on the decode path
        it carries an exception's repr, and an exception can quote the whole of
        what it choked on. A cut reason ends ``...[truncated, N characters
        total]`` and does NOT set ``truncated``, which is about the fields.

        Never raises. EVERYTHING is inside the ``try``, the cutting included:
        this is called from the loop that reads a service's commands with
        nothing around it, so that promise must not rest on the two helpers
        used here happening to be total.
        """
        try:
            fields, cut = _head_of_fields(
                raw_fields, _service_limits.dead_letter_field_kb() * 1024)
            if isinstance(reason, str) and len(reason) > _DEAD_REASON_CHARS:
                reason = (reason[:_DEAD_REASON_CHARS]
                          + f"...[truncated, {len(reason)} characters total]")
            record: dict = {
                "ts": datetime.now(timezone.utc).isoformat(),
                "reason": reason,
                "fields": fields,
            }
            if cut:
                # Added only when something was cut: a record of a small command
                # is byte for byte what it was before this limit existed.
                record["truncated"] = True
            key = self.dead_letter_key(stream)
            self._r.rpush(key, json.dumps(record, default=str))
            # Bounded: nothing read or trimmed this list, so it only ever grew.
            self._r.ltrim(key, -_service_limits.dead_letter_keep(), -1)
        except Exception:  # never let dead-lettering itself take down the loop.
            # Swallowed, not silent: a command that failed AND could not be
            # recorded would otherwise be gone without a word anywhere. Names
            # the stream only - never the fields, which can be a whole document.
            log.warning("could not record a dead letter for %s", stream,
                        exc_info=True)

    def persistence(self) -> str:
        """What Redis is configured to keep across a restart: ``snapshots``,
        ``append-only file``, ``none``, or ``unknown`` when it will not say (a
        credential without CONFIG, an unreachable server). Never raises.

        Some operator and day state lives only in Redis (alert cooldowns, the
        day's X post count), so "is it saved at all" belongs on the Status page
        rather than in somebody's memory of how the box was set up."""
        try:
            aof = cast(dict, self._r.config_get("appendonly")).get("appendonly")
            save = cast(dict, self._r.config_get("save")).get("save")
        except Exception:  # noqa: BLE001
            return "unknown"
        if str(aof).lower() == "yes":
            return "append-only file"
        return "snapshots" if str(save or "").strip() else "none"

    def dead_letter_len(self, stream: str) -> int:
        """How many un-run commands ``stream``'s dead-letter list holds. 0 on
        any fault: a count for a status card must never raise."""
        try:
            return int(cast(int, self._r.llen(self.dead_letter_key(stream))))
        except Exception:  # noqa: BLE001
            return 0

    def _ensure_group(self, stream: str, group: str) -> None:
        # Ensure the consumer group exists ONCE per (stream, group) for this Bus,
        # not on every poll. consume_commands runs in a tight ~50ms loop in each
        # of the 5 services; the old per-poll xgroup_create was an extra round-trip
        # + a swallowed BUSYGROUP exception on every single poll.
        gk = (stream, group)
        if gk in self._groups:
            return
        try:
            self._r.xgroup_create(stream, group, id="0", mkstream=True)
        except Exception as exc:  # BUSYGROUP — group already exists.
            if "BUSYGROUP" not in str(exc):
                raise
        self._groups.add(gk)

    def drain_pending(self, stream: str, group: str, consumer: str,
                      on_entry=None) -> int:
        """Move any entries stranded in the group's PEL to the dead-letter list.

        Called once at consumer startup: a previous consumer that crashed leaves
        its read-but-un-acked entries PENDING forever. We claim them (XAUTOCLAIM,
        min-idle 0) and dead-letter + ack each — surfacing stranded commands for
        human review instead of losing them, and WITHOUT auto-re-executing (a
        re-run trade-opening command could double-open a position). Returns the
        number of entries drained. Defensive — never raises.

        ``on_entry(fields)`` is called for each drained entry, after it is
        dead-lettered and acked, so the owner of the stream can tell whoever is
        waiting on that command. A callback that raises is ignored.
        """
        self._ensure_group(stream, group)
        moved = 0
        start = "0-0"
        try:
            while True:
                res = self._r.xautoclaim(
                    stream, group, consumer, min_idle_time=0, start_id=start, count=100
                )
                # redis-py: (next_cursor, [(id, fields), ...], [deleted_ids])
                next_cursor = res[0]
                claimed = res[1] if len(res) > 1 else []
                for msg_id, fields in claimed:
                    self.dead_letter(stream, fields, f"stranded in PEL ({msg_id})")
                    self._r.xack(stream, group, msg_id)
                    moved += 1
                    if on_entry is not None:
                        try:
                            on_entry(fields)
                        except Exception:  # noqa: BLE001 — never stop the drain
                            pass
                if not claimed or next_cursor in ("0-0", "0", b"0-0", b"0"):
                    break
                start = next_cursor
        except Exception:  # noqa: BLE001 — draining must never crash startup.
            # Said out loud: a drain that fails leaves commands stranded, and
            # the optional hook this used to call was never set by anyone.
            log.exception("drain_pending(%s, %s) failed after %s entries",
                          stream, group, moved)
        return moved

    def consume_commands(
        self,
        stream: str,
        group: str,
        consumer: str,
        block_ms: int = 50,
        count: int = 10,
    ) -> list[tuple[str, Command]]:
        """Read up to ``count`` new commands, decoding each defensively.

        A stream entry that fails to decode (poison / corrupt) is dead-lettered
        and ack'd in place and skipped — it never fails the whole batch nor sticks
        un-acked in the PEL. Only successfully-decoded ``(msg_id, Command)`` pairs
        are returned (the return shape is unchanged for callers).
        """
        self._ensure_group(stream, group)

        def _read():
            return self._r.xreadgroup(
                groupname=group,
                consumername=consumer,
                streams={stream: ">"},
                count=count,
                block=block_ms,
            )

        try:
            resp = _read()
        except Exception as exc:  # noqa: BLE001
            # A flushed Redis has neither the stream nor its group, and this Bus
            # remembers having made the group. Every read then failed with
            # NOGROUP until the service was restarted (audit AR-12). Make it
            # again and read once more; anything else is not ours to swallow.
            if "NOGROUP" not in str(exc).upper():
                raise
            self._groups.discard((stream, group))
            self._ensure_group(stream, group)
            resp = _read()
        if not resp:
            return []
        out: list[tuple[str, Command]] = []
        # xreadgroup's stub covers every response shape (including the int of an
        # async/raw client); ours is always [(stream, [(id, fields), ...])].
        for _stream_name, messages in cast(list, resp):
            for msg_id, fields in messages:
                try:
                    out.append((msg_id, Command.from_json(fields["data"])))
                except Exception as exc:  # noqa: BLE001 — poison entry, don't sink the batch.
                    self.dead_letter(stream, fields, f"decode failed: {exc!r}")
                    self._r.xack(stream, group, msg_id)
        return out

    def ack(self, stream: str, group: str, msg_id: str) -> None:
        self._r.xack(stream, group, msg_id)
