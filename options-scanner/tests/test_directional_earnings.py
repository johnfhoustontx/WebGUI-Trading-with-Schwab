"""The Directional list's single options carry the earnings flag.

The credit lists drop an expiration that spans a report (``screen_spreads``) and
the structures lists flag or drop one (``structure_scan.select``), but the
single-leg pass built its rows with no earnings read at all. The trade idea
refuses a row that spans a report by reading ``spans_earnings`` /
``earnings_date`` off it (``services/options_svc/trade_idea._spans_earnings``),
so a long call held through a report could be posted: the row gave it nothing
to read.

The pass FLAGS and keeps, exactly as the structures pass does for long premium:
the Directional tab is a tracked list, never traded, and ``record_tracked``
stores the flag as ``entry_spans_earnings``. Dropping is the reader's decision.
"""
from datetime import date, timedelta

import pytest

import scanner_engine

from tests.test_scanner_engine import fake_client  # noqa: F401  (fixture)

SYMBOLS = ["SPY", "QQQ"]


@pytest.fixture
def uncut(monkeypatch):
    """Lift the single-leg score cut: off the fake chain most candidates grade
    Weak, and with the cut in force every assertion below would be vacuous."""
    monkeypatch.setattr(scanner_engine, "SINGLE_LEG_MIN_SCORE", 0.0)
    monkeypatch.setattr(scanner_engine, "SINGLE_LEG_EXCLUDED_GRADES", ())
    monkeypatch.setattr(scanner_engine, "SINGLE_LEG_LONG_EXCLUDED_GRADES", ())


def _report(monkeypatch, when, symbol="SPY"):
    monkeypatch.setattr(scanner_engine, "scan_earnings_dates",
                        lambda symbols, db_path=None: {
                            s: (when if s == symbol else None) for s in symbols})


def _directional(client):
    return scanner_engine.run_full_scan(client, symbols=SYMBOLS)["signals_directional"]


def test_a_report_before_expiry_flags_every_row_of_that_symbol(
        fake_client, monkeypatch, uncut):  # noqa: F811
    today = date.today().isoformat()
    _report(monkeypatch, today)
    rows = _directional(fake_client)
    spy = [r for r in rows if r["symbol"] == "SPY"]
    assert spy, "the fixture should build SPY single options"
    for r in spy:
        assert r["dte"] >= 1, "the fixture lists no same-day expiry"
        assert r["spans_earnings"] is True and r["earnings_date"] == today, r["type"]


def test_the_symbol_with_no_report_is_not_flagged(fake_client, monkeypatch,  # noqa: F811
                                                  uncut):
    _report(monkeypatch, date.today().isoformat())
    qqq = [r for r in _directional(fake_client) if r["symbol"] == "QQQ"]
    assert qqq
    assert not any(r.get("spans_earnings") for r in qqq)
    assert not any(r.get("earnings_date") for r in qqq)


def test_a_report_after_every_expiry_flags_nothing(fake_client, monkeypatch,  # noqa: F811
                                                   uncut):
    _report(monkeypatch, (date.today() + timedelta(days=90)).isoformat())
    spy = [r for r in _directional(fake_client) if r["symbol"] == "SPY"]
    assert spy
    assert not any(r.get("spans_earnings") for r in spy)
    assert not any(r.get("earnings_date") for r in spy)


def test_flagged_rows_are_kept_not_dropped(fake_client, monkeypatch, uncut):  # noqa: F811
    _report(monkeypatch, None)
    before = sorted(r["id"] for r in _directional(fake_client))
    _report(monkeypatch, date.today().isoformat())
    after = sorted(r["id"] for r in _directional(fake_client))
    assert before and after == before
