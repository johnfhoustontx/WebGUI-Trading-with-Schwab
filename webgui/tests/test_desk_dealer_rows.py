"""The Desk's dealer panel: six rows when the futures are shown, four when not."""
from datetime import datetime

import pytest

from shared import news_config as nc
from shared import market_calendar as mc
from pages import desk as d

SIX = ["$SPX", "SPY", "/ES", "$NDX", "QQQ", "/NQ"]
FOUR = ["$SPX", "SPY", "$NDX", "QQQ"]


def _row(sym, **over):
    row = {"symbol": sym, "spot": 100.0, "day_pct": 0.5, "flip": 99.0,
           "call_wall": 105.0, "put_wall": 95.0, "net_gex": 1.0e9,
           "gex_regime": "above"}
    row.update(over)
    return row


def _futures_row(sym, **over):
    row = _row(sym, net_prem_m=None, pc_ratio=None, n_signals=None,
               n_alerts=None, hotness=None, futures_session="2026-12-18")
    row.update(over)
    return row


def test_default_is_the_six_in_order():
    assert nc.desk_dealer_symbols() == tuple(SIX)
    assert tuple(d.DESK_SYMBOLS) == tuple(SIX)


def test_config_bad_values_fall_back_and_invalid_entries_drop():
    default = tuple(SIX)
    for cfg in ({}, {"desk": None}, {"desk": {"dealer_symbols": "SPY"}},
                {"desk": {"dealer_symbols": []}}, {"desk": {"dealer_symbols": [1, None]}},
                None):
        assert nc.desk_dealer_symbols(cfg) == default, cfg
    got = nc.desk_dealer_symbols({"desk": {"dealer_symbols": ["spy", 5, "bad sym!", "/ES", "/ZZ", "SPY"]}})
    assert got == ("SPY", "/ES")


def test_six_rows_in_order():
    view = {"rows": [_row(s) if not s.startswith("/") else _futures_row(s)
                     for s in reversed(SIX)]}
    assert [r["symbol"] for r in d.dealer_rows(view, False)] == SIX


def test_without_futures_it_is_today_four():
    view = {"rows": [_row(s) for s in FOUR]}
    assert [r["symbol"] for r in d.dealer_rows(view, False)] == FOUR


def test_symbols_come_from_config(monkeypatch):
    monkeypatch.setattr(nc, "desk_dealer_symbols", lambda cfg=None: ("QQQ", "SPY"))
    import importlib
    try:
        importlib.reload(d)
        assert d.DESK_SYMBOLS == ("QQQ", "SPY")
    finally:
        monkeypatch.undo()
        importlib.reload(d)


def test_futures_row_has_no_none_or_zero_text():
    row = d.dealer_rows({"rows": [_futures_row("/ES")]}, False)[0]
    assert row["symbol"] == "/ES"
    for text in (d.fmt_net_prem(row.get("net_prem_m")), d.fmt_ratio(row.get("pc_ratio"))):
        assert "None" not in text and text not in ("0", "0.00")


def test_session_date_shown_only_when_not_current():
    now = datetime(2026, 12, 20, 12, 0)          # a Sunday: current session Mon the 21st
    cur = mc.futures_session_date(now).isoformat()
    fri = _futures_row("/ES", futures_session="2026-12-18")
    cur_row = _futures_row("/NQ", futures_session=cur)
    rows = d.dealer_rows({"rows": [fri, cur_row, _row("SPY")]}, False, now=now)
    by = {r["symbol"]: r for r in rows}
    assert by["/ES"]["session_note"] == "Dec 18"
    assert by["/NQ"]["session_note"] == ""
    assert by["SPY"]["session_note"] == ""


# -- final review fix 3: a future's walls are judged on its own reads -------

_CT = mc.CT
NIGHT = datetime(2026, 12, 17, 22, 0, tzinfo=_CT)   # $SPX stale, /ES trading


def _fut(ts_age_sec, **over):
    return _futures_row("/ES", snapshot_ts=int(NIGHT.timestamp()) - ts_age_sec,
                        walls_stale_sec=600, **over)


def test_overnight_future_keeps_its_walls_while_the_index_is_stale():
    view = {"rows": [_row("$SPX"), _fut(120)]}
    rows = {r["symbol"]: r for r in d.dealer_rows(view, True, now=NIGHT)}
    assert rows["$SPX"]["call_wall"] is None and rows["$SPX"]["stale"] is True
    assert rows["/ES"]["call_wall"] == 105.0 and rows["/ES"]["put_wall"] == 95.0
    assert rows["/ES"]["stale"] is False


def test_a_future_older_than_its_threshold_hides_its_walls():
    view = {"rows": [_row("$SPX"), _fut(601)]}
    rows = {r["symbol"]: r for r in d.dealer_rows(view, False, now=NIGHT)}
    assert rows["$SPX"]["call_wall"] == 105.0
    assert rows["/ES"]["call_wall"] is None and rows["/ES"]["stale"] is True


def test_a_future_with_no_reads_hides_its_walls():
    view = {"rows": [_futures_row("/ES", snapshot_ts=None, walls_stale_sec=600)]}
    (row,) = d.dealer_rows(view, False, now=NIGHT)
    assert row["call_wall"] is None and row["stale"] is True


def test_a_row_from_before_the_fix_follows_the_shared_flag():
    view = {"rows": [_futures_row("/ES")]}
    assert d.dealer_rows(view, False, now=NIGHT)[0]["call_wall"] == 105.0
    assert d.dealer_rows(view, True, now=NIGHT)[0]["call_wall"] is None
