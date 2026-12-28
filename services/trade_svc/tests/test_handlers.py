"""Tests for the trade service's command dispatch.

``cmd:trade`` carries ``deepdive``, ``deepdive_query`` and
``dividends_refresh``. The reports' own tests are in ``test_deepdive.py`` and
the dividend command's in ``test_scheduler.py``; this file pins the table.
"""
import pytest

from shared.bus import Bus
from shared.contracts.envelope import Command
from services.trade_svc import handlers


def _payload(bus, key):
    env = bus.cache_get(key)
    return env.payload if env is not None else None


def test_a_deepdive_command_caches_the_report(monkeypatch):
    bus = Bus(fake=True)
    monkeypatch.setattr(handlers.compute, "run_deep_dive",
                        lambda symbol: {"symbol": symbol, "html": "<p>r</p>"})
    handlers.handle_command(bus, Command(type="deepdive", args={"symbol": "AAPL"}))
    assert _payload(bus, handlers.CACHE_DEEPDIVE) == {
        "symbol": "AAPL", "html": "<p>r</p>"}


def test_a_deepdive_query_command_caches_the_prompt(monkeypatch):
    bus = Bus(fake=True)
    monkeypatch.setattr(handlers.compute, "build_deep_dive_query",
                        lambda symbol: {"symbol": symbol, "markdown": "PROMPT"})
    handlers.handle_command(
        bus, Command(type="deepdive_query", args={"symbol": "AAPL"}))
    assert _payload(bus, handlers.CACHE_DEEPDIVE_QUERY)["markdown"] == "PROMPT"


@pytest.mark.parametrize("old", ["analyze", "rank_board", "model_book", "bogus"])
def test_a_removed_or_unknown_command_does_nothing(monkeypatch, old):
    """The Trade Analyzer's commands went on 2026-12-28. One still sitting in
    the stream (a replay on a fresh consumer group) must be ignored, not
    raise, and must write no view."""
    bus = Bus(fake=True)

    def boom(symbol):
        raise AssertionError("a removed command ran a report")

    monkeypatch.setattr(handlers.compute, "run_deep_dive", boom)
    monkeypatch.setattr(handlers.compute, "build_deep_dive_query", boom)
    handlers.handle_command(bus, Command(type=old, args={"symbol": "AAPL"}))
    for key in (handlers.CACHE_DEEPDIVE, handlers.CACHE_DEEPDIVE_QUERY,
                "cache:trade:analysis", "cache:trade:rank_board",
                "cache:trade:model_book"):
        assert bus.cache_get(key) is None


def test_the_service_keeps_no_model_views():
    for name in ("CACHE_ANALYSIS", "CACHE_RANK_BOARD", "CACHE_MODEL_BOOK"):
        assert not hasattr(handlers, name)
