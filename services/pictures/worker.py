"""One background thread that makes pictures, one at a time.

A picture takes minutes, so it never runs on a command lane or a scheduler
branch: a caller hands over a job and gets on. The same ``key`` is never queued
twice at once. Jobs live in memory only; each caller finds unfinished work again
at its own start.
"""
import logging
import queue
import threading

from services import _degrade

log = logging.getLogger("pictures.worker")

_jobs = queue.Queue()
_keys = set()
_lock = threading.Lock()
_thread = None


def _run():
    while True:
        key, fn = _jobs.get()
        try:
            fn()
        except Exception:  # noqa: BLE001 -- one bad job must not end the thread
            _degrade.degraded("pictures.job")
        finally:
            with _lock:
                _keys.discard(key)
            _jobs.task_done()


def submit(key, fn):
    """Queue ``fn``. False when a job with this ``key`` is already waiting or running."""
    global _thread
    with _lock:
        if key in _keys:
            return False
        _keys.add(key)
        _jobs.put((key, fn))
        if _thread is None or not _thread.is_alive():
            _thread = threading.Thread(target=_run, name="pictures", daemon=True)
            _thread.start()
    return True


def busy(key):
    with _lock:
        return key in _keys
