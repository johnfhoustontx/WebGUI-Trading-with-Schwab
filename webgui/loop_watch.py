"""Say where the event loop is stuck when a web process freezes.

Each NiceGUI process runs every page build, timer and click on ONE event-loop
thread. When a callback holds that thread, every tab waits: on 2026-12-07 the app
froze for 0.3 to 2.7 seconds every few seconds and two page loads took ten,
with no memory pressure, no error and nothing in the journal. A profiler could
not attach (the box allows ptrace only under sudo), so nothing said what the
thread was doing.

This module answers that from inside the process. A heartbeat on the loop moves
a timestamp every ``beat_ms``; a watchdog thread looks at it every ``beat_ms``.
When the heartbeat is ``stall_ms`` late, the loop is stuck, and the watchdog logs
the loop thread's stack (where it is stuck) and the innermost frame of every
other busy thread (a thread parsing a large payload holds the interpreter lock
and stalls the loop without appearing on the loop's stack). A long freeze is
sampled again every ``stall_ms``, up to ``samples`` times, and its total length
is logged when it ends.

What a sample can and cannot show: the watchdog needs the interpreter lock to
take a sample, so a single long C call (``json.loads`` of a large string) is
seen only when it returns, by which time the stack shows its caller. The caller
is the function to fix.

Settings: ``config/services.toml [loop_watch]``, read once when the process
starts (restart the web app to apply).
"""
from __future__ import annotations

import asyncio
import logging
import sys
import threading
import time
import traceback

from repo_paths import SERVICES_TOML
from shared.config_toml import toml_loader

log = logging.getLogger("loop_watch")

DEFAULTS = {"loop_watch": {
    "enabled": True,
    "stall_ms": 500,
    "beat_ms": 100,
    "samples": 3,
    "frames": 25,
}}
# (low, high) for each number; a value outside it, a bool or a non-number
# reads as the default.
_BOUNDS = {
    "stall_ms": (100, 60_000),
    "beat_ms": (20, 1_000),
    "samples": (1, 20),
    "frames": (5, 200),
}
_load, reset_cache = toml_loader(SERVICES_TOML, DEFAULTS, label="services.toml")

# A thread whose innermost frame is one of these is waiting, not working, and
# is left out of a sample. Code-coupled (the names are the standard library's
# and the drivers' blocking calls), so not a setting.
_IDLE_FUNCS = frozenset({
    "wait", "_wait_for_tstate_lock", "select", "poll", "epoll", "sleep",
    "get", "_worker", "accept", "recv", "recv_into", "readinto", "readline",
    "_read_from_socket", "read_response", "run_forever", "_run_once",
    "_handle_workitem", "_bootstrap_inner",
})


def settings() -> dict:
    """The ``[loop_watch]`` settings, each number inside its bounds."""
    sec = _load().get("loop_watch")
    sec = sec if isinstance(sec, dict) else {}
    base = DEFAULTS["loop_watch"]
    out = {"enabled": sec.get("enabled") if isinstance(sec.get("enabled"), bool)
           else base["enabled"]}
    for key, (lo, hi) in _BOUNDS.items():
        raw = sec.get(key)
        ok = (not isinstance(raw, bool) and isinstance(raw, (int, float))
              and lo <= raw <= hi)          # a NaN fails the comparison
        out[key] = int(raw) if ok else base[key]
    return out


class Watch:
    """The decision, with no threads and no clock of its own.

    ``beat(now)`` is the loop saying it is alive. ``check(now)`` returns what
    to do: ``("stuck", seconds, n)`` for the n-th sample of a freeze,
    ``("ended", seconds, n)`` once a sampled freeze is over, else ``None``.
    """

    def __init__(self, stall_s: float, samples: int):
        self.stall_s = stall_s
        self.samples = samples
        self.last = None          # the last heartbeat
        self._freeze = None       # the heartbeat a sampled freeze started from
        self._taken = 0           # samples taken of that freeze
        self._worst = 0.0         # how long it had lasted at the last check

    def beat(self, now: float) -> None:
        self.last = now

    def check(self, now: float):
        if self.last is None:
            return None
        if self._freeze is not None and self.last != self._freeze:
            ended = ("ended", self._worst, self._taken)
            self._freeze, self._taken, self._worst = None, 0, 0.0
            return ended
        late = now - self.last
        if late < self.stall_s:
            return None
        if self._freeze is None:
            self._freeze, self._taken = self.last, 0
        self._worst = late
        # The n-th sample is due at n * stall_s; at most ``samples`` of them.
        if self._taken < self.samples and late >= self.stall_s * (self._taken + 1):
            self._taken += 1
            return ("stuck", late, self._taken)
        return None


def _innermost(frame) -> str:
    code = frame.f_code
    return f"{code.co_filename}:{frame.f_lineno} in {code.co_name}"


def describe(loop_tid: int, frames: int) -> str:
    """The loop thread's stack, then each busy thread's innermost frame."""
    current = sys._current_frames()
    names = {t.ident: t.name for t in threading.enumerate()}
    me = threading.get_ident()
    lines = []
    loop_frame = current.get(loop_tid)
    if loop_frame is None:
        lines.append("  (the loop thread has no frame)")
    else:
        stack = traceback.format_stack(loop_frame)[-frames:]
        lines.append("  loop thread:")
        lines.extend("    " + s.rstrip().replace("\n", "\n    ") for s in stack)
    busy = []
    for tid, frame in current.items():
        if tid in (loop_tid, me) or frame.f_code.co_name in _IDLE_FUNCS:
            continue
        busy.append(f"    {names.get(tid, tid)}: {_innermost(frame)}")
    if busy:
        lines.append("  other busy threads:")
        lines.extend(sorted(busy))
    return "\n".join(lines)


_started: dict = {}


def start(process: str = "webgui") -> bool:
    """Start the heartbeat and the watchdog for the RUNNING loop.

    Call it from a startup handler, on the loop thread. Returns False when
    switched off or already started; never raises into the startup."""
    if _started.get(process):
        return False
    try:
        return _start(process)
    except Exception:
        log.warning("loop watch could not start", exc_info=True)
        return False


def _start(process: str) -> bool:
    cfg = settings()
    if not cfg["enabled"]:
        log.info("loop watch off (config/services.toml [loop_watch] enabled)")
        return False
    loop = asyncio.get_running_loop()
    loop_tid = threading.get_ident()
    beat_s = cfg["beat_ms"] / 1000
    watch = Watch(cfg["stall_ms"] / 1000, cfg["samples"])

    def _beat():
        watch.beat(time.monotonic())
        loop.call_later(beat_s, _beat)

    def _run():
        while True:
            time.sleep(beat_s)
            try:
                event = watch.check(time.monotonic())
                if event is None:
                    continue
                kind, seconds, n = event
                if kind == "stuck":
                    log.warning("%s event loop stuck for %.2f s (sample %d):\n%s",
                                process, seconds, n, describe(loop_tid, cfg["frames"]))
                else:
                    log.warning("%s event loop freeze over: about %.2f s, %d sample(s)",
                                process, seconds, n)
            except Exception:
                # The watchdog must outlive whatever it watches.
                log.warning("loop watch sample failed", exc_info=True)

    _beat()
    threading.Thread(target=_run, name="loop-watch", daemon=True).start()
    _started[process] = True
    log.info("loop watch on: a freeze over %d ms logs where the loop is",
             cfg["stall_ms"])
    return True
