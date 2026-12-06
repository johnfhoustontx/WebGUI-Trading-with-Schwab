"""The real Redis client has socket timeouts (audit IO-05).

Without them a Redis stall froze every caller for as long as it lasted, and
the web process calls Redis from ~35 timers on its event loop. The timeout must
stay above the longest blocking stream read (``poll_block_ms``, 1 s), or every
idle read would time out.
"""
from shared import service_limits
from shared.bus import client as bus_client


def _real_bus(monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    return bus_client.Bus(url="redis://127.0.0.1:1/0")      # lazy: never connects


def test_the_real_client_carries_both_timeouts(monkeypatch):
    kw = _real_bus(monkeypatch)._r.connection_pool.connection_kwargs
    assert kw["socket_timeout"] == service_limits.redis_socket_timeout_sec() == 3.0
    assert kw["socket_connect_timeout"] == service_limits.redis_connect_timeout_sec() == 2.0


def test_the_timeouts_are_read_from_config(monkeypatch):
    monkeypatch.setattr(service_limits, "load",
                        lambda: {"redis": {"socket_timeout_sec": 4.5,
                                           "connect_timeout_sec": 1}})
    kw = _real_bus(monkeypatch)._r.connection_pool.connection_kwargs
    assert kw["socket_timeout"] == 4.5 and kw["socket_connect_timeout"] == 1.0


def test_a_timeout_under_the_blocking_read_is_refused(monkeypatch):
    monkeypatch.setattr(service_limits, "load",
                        lambda: {"redis": {"socket_timeout_sec": 1}})
    assert service_limits.redis_socket_timeout_sec() == 3.0     # under the 1 s read
    for bad in (0, -3, "5", True, None, float("nan"), 120):
        monkeypatch.setattr(service_limits, "load",
                            lambda b=bad: {"redis": {"socket_timeout_sec": b,
                                                     "connect_timeout_sec": b}})
        assert service_limits.redis_socket_timeout_sec() == 3.0, bad
        assert service_limits.redis_connect_timeout_sec() == 2.0, bad
