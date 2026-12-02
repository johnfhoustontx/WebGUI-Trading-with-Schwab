"""The ``trade_review`` command: gathers the rescue menu, the gain moves, the
dossier and headlines, asks Claude once, and caches the answer with the
page's request id."""
from types import SimpleNamespace

import pytest

from shared.bus import Bus
from services.options_svc import handlers, trade_review

SPEC = {"symbol": "nvda", "strategy": "PCS", "short_strike": 170.0,
        "long_strike": 165.0, "expiration": "2026-12-18", "quantity": 2,
        "entry_credit": 1.00, "title": "NVDA Put Credit Spread 170.00 / 165.00",
        "verdict": "On track", "verdict_detail": "Now 0.30."}
ADV = {"symbol": "NVDA", "strategy": "PCS", "state": "ok",
       "mark": {"underlying": 186.0, "current_value": 0.30,
                "unrealized_pnl": 140.0, "dte": 16},
       "candidates": [{"action": "close", "label": "Close now (systematic stop)",
                       "net_cash": -62.6, "rationale": ["Locks the current loss."]}]}
PRICES = {("PUT", 170.0): 0.40, ("PUT", 165.0): 0.10, ("PUT", 175.0): 1.10}


class _Client:
    bills_api_per_call = True

    def __init__(self):
        self.messages = SimpleNamespace(create=self._create)
        self.prompt = None

    def _create(self, **kwargs):
        self.prompt = kwargs["messages"][0]["content"]
        return SimpleNamespace(stop_reason="tool_use", content=[SimpleNamespace(
            type="tool_use", name=trade_review.TOOL_NAME,
            input={"read": "Working; the gain is 140.00.", "watch": "The put wall.",
                   "picks": [{"move": "M1", "why": "More credit above the wall."}]})])


def _wire(monkeypatch, client, settings=None):
    asked = []
    monkeypatch.setattr(handlers.portfolio_config, "review", lambda: settings or {
        "enabled": True, "model": "claude-sonnet-5", "engine": "api",
        "max_picks": 3, "news_days": 3, "news_max": 5, "roll_steps": 1})
    monkeypatch.setattr(handlers.compute, "compute_rescue_adhoc",
                        lambda spec: asked.append(spec) or dict(ADV))
    monkeypatch.setattr(handlers.compute, "_make_leg_pricer",
                        lambda sym: lambda _s, _e, right, k: PRICES.get((right, float(k))))
    monkeypatch.setattr(handlers.compute, "_rescue_outcomes",
                        lambda pos, cands, spot, pl: (cands, None, None))
    monkeypatch.setattr(handlers.dossier, "build_dossier",
                        lambda sym: {"spot": 186.0, "put_wall": 175.0})
    monkeypatch.setattr(handlers.compute, "_make_analyze_client", lambda: client)
    monkeypatch.setattr(handlers.compute, "_count_anthropic_call", lambda c=None: None)
    return asked


def test_a_review_is_cached_with_the_pages_request_id(monkeypatch):
    bus = Bus(fake=True)
    client = _Client()
    asked = _wire(monkeypatch, client)
    handlers.handle_command(bus, SimpleNamespace(
        type="trade_review", args={"spec": SPEC, "request_id": "abc"}, ts=None))
    got = bus.cache_get(handlers.CACHE_TRADE_REVIEW).payload
    assert got["request_id"] == "abc" and got["ok"] is True
    assert asked[0]["symbol"] == "NVDA"                     # cleaned before use
    assert [m["action"] for m in got["moves"]] == ["roll_in", "close"]
    assert got["moves"][1]["label"] == "Close now and keep the gain"
    assert got["picks"] == [{"move": "M1", "why": "More credit above the wall."}]
    assert "Dealer positioning: put wall 175.00." in client.prompt


@pytest.mark.parametrize("is_open", [True, False])
def test_the_review_knows_whether_the_market_is_open(monkeypatch, is_open):
    bus = Bus(fake=True)
    client = _Client()
    _wire(monkeypatch, client)
    monkeypatch.setattr(handlers.mc, "is_session_open", lambda now: is_open)
    handlers.run_trade_review(bus, SPEC, "r9")
    got = bus.cache_get(handlers.CACHE_TRADE_REVIEW).payload
    assert (got["session_note"] is None) is is_open
    assert (trade_review.FACT_CLOSED in client.prompt) is not is_open


def test_review_switched_off_answers_without_asking_anything(monkeypatch):
    bus = Bus(fake=True)
    asked = _wire(monkeypatch, _Client(), settings={"enabled": False})
    handlers.run_trade_review(bus, SPEC, "r2")
    got = bus.cache_get(handlers.CACHE_TRADE_REVIEW).payload
    assert (got["request_id"], got["ok"], got["note"]) == ("r2", False, "Review is switched off.")
    assert asked == []


def test_a_symbol_the_app_cannot_read_is_refused(monkeypatch):
    bus = Bus(fake=True)
    asked = _wire(monkeypatch, _Client())
    handlers.run_trade_review(bus, dict(SPEC, symbol="NV DA;"), "r3")
    got = bus.cache_get(handlers.CACHE_TRADE_REVIEW).payload
    assert got["ok"] is False and asked == []


def test_the_review_is_replay_guarded_and_on_the_slow_lane():
    assert "trade_review" in handlers._REPLAY_GUARDED
    assert "trade_review" in handlers.SLOW_LANE
    assert "trade_review" in handlers._STALE_WHY
