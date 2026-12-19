"""The vetted shadow's seams: ``handlers.run_idea_vetted`` runs after the hourly slot
decides, books a differing pick as an ``idea_vetted`` row, posts nothing, and a fault
in it never costs, delays or changes the hourly post.

The pure decision is ``test_idea_vetted.py``; the gathering is ``test_idea_context_inputs.py``.
"""
import copy

import pytest

from services.options_svc import (handlers, idea_context_db, idea_context_inputs,
                                  idea_ledger, push_notify)
from services.options_svc.tests.test_trade_idea import NOW, _Bus, _scan
from shared import paper_limits

# Blocks a put credit spread on NVDA only: the hourly's pick (the long call) is
# bullish, so it is vetoed and the vetted pick falls to the SPY spread.
VETO_NVDA = {"regime_verdict": {"active": True, "allow_ccs": True, "allow_pcs": True,
                                "per_symbol": {"NVDA": {"allow_ccs": True,
                                                        "allow_pcs": False}}}}


@pytest.fixture
def seams(monkeypatch, tmp_path):
    """Every send refused-or-faked, the Ledger and the slot store recorded."""
    seen = {"books": [], "slots": [], "refresh": [], "sent": []}
    cfg = copy.deepcopy(paper_limits.idea_context())
    cfg["mode"] = "shadow"
    monkeypatch.setattr(paper_limits, "idea_context", lambda: copy.deepcopy(cfg))
    monkeypatch.setattr(push_notify, "trade_idea_config",
                        lambda config=None: {"enabled": True})
    monkeypatch.setattr(push_notify, "send_trade_idea",
                        lambda idea, now, config=None, archive_dir=None, png=None:
                        seen["sent"].append(idea["id"]) or True)
    monkeypatch.setattr(push_notify, "trade_idea_png", lambda idea, **kw: b"PNG")
    monkeypatch.setattr(handlers.x_post, "post", lambda *a, **k: {"ok": True})

    def _book(idea, now, source=idea_ledger.SOURCE, **kw):
        seen["books"].append((idea["id"], source))
        return {"status": "booked", "trade_id": len(seen["books"])}
    monkeypatch.setattr(idea_ledger, "book", _book)
    monkeypatch.setattr(idea_context_db, "record_slot",
                        lambda row, db_path=None: seen["slots"].append(row))
    monkeypatch.setattr(handlers, "refresh_paper_trades",
                        lambda bus, **kw: seen["refresh"].append(kw))
    monkeypatch.setattr(idea_context_inputs, "gather", lambda *a, **k: {})
    seen["cfg"] = cfg
    return seen


def _gather(ctx):
    return lambda bus, now, cfg, scan, symbols: ctx


def _vetted_books(seen):
    return [b for b in seen["books"] if b[1] == idea_ledger.VETTED_SOURCE]


def test_vetted_is_self_managed():
    import trades_db
    assert idea_ledger.VETTED_SOURCE == "idea_vetted"
    assert "idea_vetted" in idea_ledger.SELF_MANAGED_SOURCES
    assert "idea_vetted" in trades_db.SELF_MANAGED_SOURCES
    assert idea_ledger.is_self_managed({"source": "idea_vetted"})
    assert not idea_ledger.is_idea({"source": "idea_vetted"})


def test_scan_contract_keeps_sentiment_regime():
    from shared.contracts.options import ScanResult
    assert "sentiment_regime" in handlers._SCAN_DEFAULTS
    regime = {"active": True, "allow_ccs": False}
    kept = ScanResult(**{**{k: v for k, v in handlers._SCAN_DEFAULTS.items()},
                         "sentiment_regime": regime}).model_dump()
    assert kept["sentiment_regime"] == regime
    assert ScanResult(**handlers._SCAN_DEFAULTS).model_dump()["sentiment_regime"] is None


def test_vetted_runs_after_post_with_pre_post_list(seams, monkeypatch):
    """The hourly's own pick is still in the vetted pool: the list it is given is the
    one from before the post."""
    got = {}
    monkeypatch.setattr(idea_context_inputs, "gather", _gather({}))
    real = handlers.run_idea_vetted

    def spy(bus, slot, ideas, hourly_pick, posted_before, now, **kw):
        got.update(ids=[i["id"] for i in ideas], hourly=hourly_pick["id"],
                   posted=list((posted_before or {}).get("ids") or []),
                   cached=handlers.CACHE_TRADE_IDEA in bus.caches)
        return real(bus, slot, ideas, hourly_pick, posted_before, now, **kw)
    monkeypatch.setattr(handlers, "run_idea_vetted", spy)
    bus = _Bus({"cache:options:scan": _scan()})
    out = handlers.run_trade_idea(bus, "h1035", now=NOW)
    assert out["status"] == "posted"
    assert got["hourly"] in got["ids"] and got["posted"] == []
    assert got["cached"] is True                       # after the post is recorded


def test_differs_books_vetted_row(seams, monkeypatch):
    monkeypatch.setattr(idea_context_inputs, "gather", _gather(VETO_NVDA))
    bus = _Bus({"cache:options:scan": _scan()})
    out = handlers.run_trade_idea(bus, "h1035", now=NOW)
    assert out["status"] == "posted" and seams["sent"] == ["NVDA_LONG_CALL"]
    vetted = _vetted_books(seams)
    assert len(vetted) == 1 and vetted[0][0].startswith("SPY_PCS")
    cached = bus.caches[handlers.CACHE_IDEA_VETTED]
    assert cached["reason"] == "differs" and cached["ledger"]["status"] == "booked"
    assert len(cached["state"]["keys"]) == 1
    assert seams["refresh"] == [{"reprice": False, "keep_live_pnl": True}]
    row = seams["slots"][0]
    assert row["reason"] == "differs" and row["hourly_symbol"] == "NVDA"
    assert row["vetted_symbol"] == "SPY" and row["booked_trade_id"] is not None


def test_same_as_hourly_books_nothing(seams, monkeypatch):
    monkeypatch.setattr(idea_context_inputs, "gather", _gather({}))
    bus = _Bus({"cache:options:scan": _scan()})
    handlers.run_trade_idea(bus, "h1035", now=NOW)
    assert _vetted_books(seams) == []
    assert bus.caches[handlers.CACHE_IDEA_VETTED]["reason"] == "same as hourly"
    assert seams["slots"][0]["reason"] == "same as hourly"
    assert seams["slots"][0]["booked_trade_id"] is None


def test_a_second_slot_does_not_rebook_the_same_trade(seams, monkeypatch):
    monkeypatch.setattr(idea_context_inputs, "gather", _gather(VETO_NVDA))
    bus = _Bus({"cache:options:scan": _scan()})
    handlers.run_trade_idea(bus, "h1035", now=NOW)
    assert len(_vetted_books(seams)) == 1
    again = _scan(timestamp="2026-09-17T11:31:00-05:00")
    bus.caches["cache:options:scan"] = again
    import datetime as dt
    handlers.run_trade_idea(bus, "h1135", now=NOW + dt.timedelta(hours=1))
    assert len(_vetted_books(seams)) == 1


def test_vetted_fault_never_costs_the_post(seams, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("gather blew up")
    monkeypatch.setattr(idea_context_inputs, "gather", boom)
    bus = _Bus({"cache:options:scan": _scan()})
    out = handlers.run_trade_idea(bus, "h1035", now=NOW)
    assert out["status"] == "posted" and seams["sent"] == ["NVDA_LONG_CALL"]
    assert bus.caches[handlers.CACHE_TRADE_IDEA]["status"] == "posted"
    assert _vetted_books(seams) == []


def test_a_fault_in_run_idea_vetted_itself_is_swallowed(seams, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("vetted blew up")
    monkeypatch.setattr(handlers, "run_idea_vetted", boom)
    bus = _Bus({"cache:options:scan": _scan()})
    out = handlers.run_trade_idea(bus, "h1035", now=NOW)
    assert out["status"] == "posted"
    assert bus.caches[handlers.CACHE_TRADE_IDEA]["status"] == "posted"


def test_booking_failure_still_records_the_slot(seams, monkeypatch):
    monkeypatch.setattr(idea_context_inputs, "gather", _gather(VETO_NVDA))

    def _book(idea, now, source=idea_ledger.SOURCE, **kw):
        if source == idea_ledger.VETTED_SOURCE:
            raise RuntimeError("ledger down")
        return {"status": "booked", "trade_id": 1}
    monkeypatch.setattr(idea_ledger, "book", _book)
    bus = _Bus({"cache:options:scan": _scan()})
    out = handlers.run_trade_idea(bus, "h1035", now=NOW)
    assert out["status"] == "posted"
    assert bus.caches[handlers.CACHE_IDEA_VETTED]["ledger"]["status"] == "failed"
    assert bus.caches[handlers.CACHE_IDEA_VETTED]["state"]["keys"] == []
    assert len(seams["slots"]) == 1


def test_mode_off_books_nothing(seams, monkeypatch):
    seams["cfg"]["mode"] = "off"
    monkeypatch.setattr(idea_context_inputs, "gather", _gather(VETO_NVDA))
    bus = _Bus({"cache:options:scan": _scan()})
    out = handlers.run_trade_idea(bus, "h1035", now=NOW)
    assert out["status"] == "posted"
    assert _vetted_books(seams) == [] and seams["slots"] == []
    assert bus.caches[handlers.CACHE_IDEA_VETTED] == {"reason": "off"}


def test_stale_scan_slot_runs_no_vetted(seams, monkeypatch):
    calls = []
    monkeypatch.setattr(handlers, "run_idea_vetted", lambda *a, **k: calls.append(1))
    bus = _Bus({"cache:options:scan": _scan(timestamp="2026-09-17T09:00:00-05:00")})
    out = handlers.run_trade_idea(bus, "h1035", now=NOW)
    assert out["status"] == "skipped" and calls == []


def test_disabled_slot_runs_no_vetted(seams, monkeypatch):
    calls = []
    monkeypatch.setattr(handlers, "run_idea_vetted", lambda *a, **k: calls.append(1))
    monkeypatch.setattr(push_notify, "trade_idea_config", lambda config=None: None)
    bus = _Bus({"cache:options:scan": _scan()})
    handlers.run_trade_idea(bus, "h1035", now=NOW)
    assert calls == []


def test_failed_send_still_compares_the_hourlys_pick(seams, monkeypatch):
    monkeypatch.setattr(idea_context_inputs, "gather", _gather(VETO_NVDA))
    monkeypatch.setattr(push_notify, "send_trade_idea", lambda *a, **k: False)
    bus = _Bus({"cache:options:scan": _scan()})
    out = handlers.run_trade_idea(bus, "h1035", now=NOW)
    assert out["status"] == "skipped" and out["reason"] == "send failed"
    assert bus.caches[handlers.CACHE_IDEA_VETTED]["reason"] == "differs"
