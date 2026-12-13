"""Tests for the portfolio service handlers (Task #20).

The handlers are the Tier-2 → Tier-3 write path: ``rebuild`` orchestrates a full
model build (proxy health → trades → model → baselines) into the shared state and
publishes; ``publish_current`` re-formats the current state and caches+publishes
(used on each throttled stream tick); ``handle_command`` flags a rebuild for the
scheduler. We monkeypatch ``compute`` so nothing touches a live proxy and use a
fakeredis ``Bus``.
"""
import json

from shared.bus import Bus
from shared.contracts.envelope import Command
from shared.contracts.portfolio import PortfolioModel
from services.portfolio_svc import handlers
from services.portfolio_svc.state import PortfolioState


def _model():
    return {
        "holdings": [{"symbol": "AAPL", "asset_type": "EQUITY",
                      "sector": "Technology", "sector_etf": "XLK",
                      "quantity": 10, "avg_price": 100.0, "market_value": 1100.0,
                      "day_pl": 10.0, "total_pl": 100.0, "vs_sector_rs": None,
                      "since_purchase_excess": None}],
        "sectors": [{"sector": "Technology", "weight": 1.0,
                     "benchmark_delta": None}],
    }


def test_publish_current_caches_and_publishes():
    bus = Bus(fake=True)
    state = PortfolioState()
    state.raw_model = _model()
    state.proxy_up = True
    state.streaming = True

    version = handlers.publish_current(bus, state)

    env = bus.cache_get("cache:portfolio:positions")
    assert env is not None and env.version == version == 1
    pm = PortfolioModel.from_json(json.dumps(env.payload))
    assert pm.holdings_rows[0]["symbol"] == "AAPL"
    assert pm.proxy_up is True and pm.streaming is True


def test_rebuild_proxy_down_publishes_empty(monkeypatch):
    bus = Bus(fake=True)
    state = PortfolioState()
    monkeypatch.setattr(handlers.compute, "make_data", lambda: object())
    monkeypatch.setattr(handlers.compute, "proxy_up", lambda: False)

    handlers.rebuild(bus, state)

    env = bus.cache_get("cache:portfolio:positions")
    pm = PortfolioModel.from_json(json.dumps(env.payload))
    assert pm.proxy_up is False
    assert pm.errors  # carries a proxy-down note
    assert state.proxy_up is False


def test_rebuild_happy(monkeypatch):
    bus = Bus(fake=True)
    state = PortfolioState()
    monkeypatch.setattr(handlers.compute, "make_data", lambda: object())
    monkeypatch.setattr(handlers.compute, "proxy_up", lambda: True)
    monkeypatch.setattr(handlers.compute, "load_trades", lambda data: [])
    monkeypatch.setattr(handlers.compute, "build_raw_model",
                        lambda data, trades: (_model(), []))
    monkeypatch.setattr(handlers.compute, "compute_baselines",
                        lambda data, model, trades: {})

    handlers.rebuild(bus, state)

    assert state.proxy_up is True
    assert state.raw_model["holdings"][0]["symbol"] == "AAPL"
    env = bus.cache_get("cache:portfolio:positions")
    pm = PortfolioModel.from_json(json.dumps(env.payload))
    assert pm.holdings_rows[0]["symbol"] == "AAPL"


def _patch_rebuild_compute(monkeypatch, baselines_counter, sig_seq):
    """Wire compute so rebuild runs offline; baselines_counter counts compute
    calls, sig_seq supplies the signature returned on each rebuild."""
    monkeypatch.setattr(handlers.compute, "make_data", lambda: object())
    monkeypatch.setattr(handlers.compute, "proxy_up", lambda: True)
    monkeypatch.setattr(handlers.compute, "load_trades", lambda data: [])
    monkeypatch.setattr(handlers.compute, "build_raw_model",
                        lambda data, trades: (_model(), []))

    def _baselines(data, model, trades):
        baselines_counter["n"] += 1
        return {"AAPL": {"v": baselines_counter["n"]}}

    monkeypatch.setattr(handlers.compute, "compute_baselines", _baselines)
    sigs = iter(sig_seq)
    monkeypatch.setattr(handlers.compute, "baseline_signature",
                        lambda model, trades: next(sigs))


def test_rebuild_reuses_baselines_when_signature_unchanged(monkeypatch):
    bus = Bus(fake=True)
    state = PortfolioState()
    counter = {"n": 0}
    _patch_rebuild_compute(monkeypatch, counter, ["SIG", "SIG"])

    handlers.rebuild(bus, state)
    handlers.rebuild(bus, state)

    assert counter["n"] == 1  # second rebuild reused the cached baselines
    assert state.baselines == {"AAPL": {"v": 1}}


def test_rebuild_recomputes_baselines_when_signature_changes(monkeypatch):
    bus = Bus(fake=True)
    state = PortfolioState()
    counter = {"n": 0}
    _patch_rebuild_compute(monkeypatch, counter, ["SIG-A", "SIG-B"])

    handlers.rebuild(bus, state)
    handlers.rebuild(bus, state)

    assert counter["n"] == 2  # holdings/trades changed -> recomputed
    assert state.baselines == {"AAPL": {"v": 2}}


def test_handle_command_refresh_sets_flag():
    from services.portfolio_svc import state as state_mod

    state_mod.STATE.rebuild_requested = False
    bus = Bus(fake=True)
    handlers.handle_command(bus, Command(type="refresh"))
    assert state_mod.STATE.rebuild_requested is True

    state_mod.STATE.rebuild_requested = False
    handlers.handle_command(bus, Command(type="bogus"))  # unknown -> no-op
    assert state_mod.STATE.rebuild_requested is False


def test_rebuild_records_when_the_positions_were_read(monkeypatch):
    """The stop monitor compares an order's fill with it: a fill after it is
    one the positions do not show yet. Taken BEFORE the read, not after."""
    state, seen = PortfolioState(), []
    monkeypatch.setattr(handlers.compute, "make_data", lambda: object())
    monkeypatch.setattr(handlers.compute, "proxy_up", lambda: True)
    monkeypatch.setattr(handlers.compute, "load_trades", lambda data: [])
    monkeypatch.setattr(handlers.compute, "compute_baselines", lambda *a: {})
    monkeypatch.setattr(handlers.time, "time", lambda: 1000.0 + len(seen))

    def build(data, trades):
        seen.append(1)
        return _model(), []
    monkeypatch.setattr(handlers.compute, "build_raw_model", build)
    handlers.rebuild(Bus(fake=True), state)
    assert state.positions_at == 1000.0


def test_rebuild_pairs_the_fresh_positions_by_the_orders(monkeypatch):
    state = PortfolioState()
    monkeypatch.setattr(handlers.compute, "make_data", lambda: object())
    monkeypatch.setattr(handlers.compute, "proxy_up", lambda: True)
    monkeypatch.setattr(handlers.compute, "load_trades", lambda data: [])
    monkeypatch.setattr(handlers.compute, "compute_baselines", lambda *a: {})
    monkeypatch.setattr(handlers.compute, "build_raw_model", lambda d, t: (_model(), []))
    monkeypatch.setattr(handlers.stop_alerts.MONITOR, "with_pairs",
                        lambda model: {**model, "paired": True})
    handlers.rebuild(Bus(fake=True), state)
    assert state.raw_model["paired"] is True
