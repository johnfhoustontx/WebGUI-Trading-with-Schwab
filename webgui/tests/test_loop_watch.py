"""The freeze watchdog: when the event loop is stuck, the log says where.

The decision (``Watch``) is driven with a hand-moved clock; one test runs a
real loop that blocks, and checks the log names the function that blocked it.
"""
import asyncio
import logging
import threading
import time

import pytest

import loop_watch
from loop_watch import Watch


@pytest.fixture(autouse=True)
def _fresh():
    loop_watch.reset_cache()
    loop_watch._started.clear()
    yield
    loop_watch.reset_cache()
    loop_watch._started.clear()


# --- the decision ------------------------------------------------------------

def test_a_loop_that_keeps_beating_is_never_reported():
    w = Watch(stall_s=0.5, samples=3)
    for i in range(100):
        w.beat(i * 0.1)
        assert w.check(i * 0.1 + 0.1) is None


def test_nothing_is_reported_before_the_first_beat():
    assert Watch(0.5, 3).check(99.0) is None


def test_a_freeze_is_sampled_once_per_stall_length_up_to_the_limit():
    w = Watch(stall_s=0.5, samples=2)
    w.beat(10.0)
    assert w.check(10.4) is None
    assert w.check(10.5) == ("stuck", 0.5, 1)
    assert w.check(10.7) is None                 # the next is due at 1.0 s
    assert w.check(11.0) == ("stuck", 1.0, 2)
    assert w.check(12.5) is None                 # the limit is two


def test_the_end_of_a_freeze_is_reported_once_with_its_length():
    w = Watch(stall_s=0.5, samples=3)
    w.beat(10.0)
    assert w.check(10.6)[0] == "stuck"
    assert w.check(11.2) == ("stuck", pytest.approx(1.2), 2)
    w.beat(11.3)                                 # the loop runs again
    assert w.check(11.35) == ("ended", pytest.approx(1.2), 2)
    assert w.check(11.4) is None


def test_a_second_freeze_is_sampled_from_its_own_start():
    w = Watch(stall_s=0.5, samples=1)
    w.beat(0.0)
    assert w.check(0.6) == ("stuck", 0.6, 1)
    w.beat(0.7)
    assert w.check(0.75)[0] == "ended"
    assert w.check(1.3) == ("stuck", pytest.approx(0.6), 1)


# --- settings ----------------------------------------------------------------

def _cfg(monkeypatch, section):
    monkeypatch.setattr(loop_watch, "_load", lambda: {"loop_watch": section})


def test_the_shipped_settings():
    assert loop_watch.settings() == {"enabled": True, "stall_ms": 500, "beat_ms": 100,
                                     "samples": 3, "frames": 25}


def test_each_setting_is_read(monkeypatch):
    _cfg(monkeypatch, {"enabled": False, "stall_ms": 800, "beat_ms": 50,
                       "samples": 5, "frames": 40})
    assert loop_watch.settings() == {"enabled": False, "stall_ms": 800, "beat_ms": 50,
                                     "samples": 5, "frames": 40}


@pytest.mark.parametrize("bad", [True, "500", float("nan"), 5, 10**9, None])
def test_an_unusable_number_reads_as_the_default(monkeypatch, bad):
    _cfg(monkeypatch, {"stall_ms": bad, "enabled": "yes"})
    got = loop_watch.settings()
    assert got["stall_ms"] == 500
    assert got["enabled"] is True


def test_switched_off_it_starts_nothing(monkeypatch):
    _cfg(monkeypatch, {"enabled": False})

    async def go():
        return loop_watch.start("t")
    assert asyncio.run(go()) is False


# --- a real loop -------------------------------------------------------------

def _blocking_callback_for_the_test():
    time.sleep(0.5)


def test_a_blocked_loop_logs_the_function_that_blocked_it(monkeypatch, caplog):
    _cfg(monkeypatch, {"stall_ms": 150, "beat_ms": 20, "samples": 1})
    caplog.set_level(logging.WARNING, logger="loop_watch")

    async def go():
        assert loop_watch.start("t") is True
        assert loop_watch.start("t") is False        # once per process
        await asyncio.sleep(0.1)
        _blocking_callback_for_the_test()
        await asyncio.sleep(0.2)                     # let the end be seen

    asyncio.run(go())
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "t event loop stuck for" in text
    assert "_blocking_callback_for_the_test" in text
    assert "t event loop freeze over" in text


def test_a_busy_worker_thread_is_named_and_an_idle_one_is_not():
    stop = threading.Event()

    def spin_for_the_test():
        while not stop.is_set():
            sum(range(1000))

    idle = threading.Thread(target=stop.wait, name="idle-for-the-test", daemon=True)
    busy = threading.Thread(target=spin_for_the_test, name="busy-for-the-test", daemon=True)
    idle.start()
    busy.start()
    try:
        time.sleep(0.05)
        text = loop_watch.describe(threading.get_ident(), frames=10)
    finally:
        stop.set()
    assert "busy-for-the-test" in text
    assert "idle-for-the-test" not in text
