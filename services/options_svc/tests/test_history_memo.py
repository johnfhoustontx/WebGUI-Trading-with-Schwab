"""The gamma snapshot's session-history memo is bounded (audit EF-01)."""
import datetime as _dtm

import pytest

from services.options_svc import compute, history_memo
from shared import service_limits


@pytest.fixture
def idle(monkeypatch):
    def _set(minutes):
        monkeypatch.setattr(service_limits, "gamma_history_idle_min", lambda: minutes)
    _set(20)
    return _set


def _entry(used, rows=("r",)):
    return {"last_ts": 1, "rows": list(rows), "used": used}


def test_an_idle_symbol_is_dropped_and_a_busy_one_kept(idle):
    data = {("MU", "gex"): _entry(0.0), ("SPY", "gex"): _entry(1190.0)}
    history_memo.touch_and_evict(data, ("$SPX", "gex"), now=1201.0)   # 20 min = 1200 s
    assert set(data) == {("SPY", "gex"), ("$SPX", "gex")}
    assert data[("$SPX", "gex")]["used"] == 1201.0


def test_the_symbol_asked_for_is_never_dropped(idle):
    data = {("MU", "gex"): _entry(0.0)}
    history_memo.touch_and_evict(data, ("MU", "gex"), now=99_999.0)
    assert data[("MU", "gex")]["rows"] == ["r"] and data[("MU", "gex")]["used"] == 99_999.0


def test_zero_keeps_every_symbol_all_day(idle):
    idle(0)
    data = {("MU", "gex"): _entry(0.0)}
    history_memo.touch_and_evict(data, ("SPY", "gex"), now=86_000.0)
    assert ("MU", "gex") in data


def test_an_entry_with_no_use_recorded_is_not_dropped_on_first_sight(idle):
    data = {("MU", "gex"): {"last_ts": 1, "rows": ["r"]}}
    history_memo.touch_and_evict(data, ("SPY", "gex"), now=5_000.0)
    assert ("MU", "gex") in data and data[("MU", "gex")]["used"] == 5_000.0


def test_the_setting_reads_its_range(monkeypatch):
    for raw, want in ((20, 20), (0, 0), (1440, 1440), (1441, 20), (-1, 20),
                      ("20", 20), (True, 20), (None, 20)):
        monkeypatch.setattr(service_limits, "load", lambda r=raw: {"gamma_history": {"idle_min": r}})
        assert service_limits.gamma_history_idle_min() == want, raw


def test_compute_drops_an_idle_symbol_and_reloads_it_in_full(idle, monkeypatch):
    """Through compute's own memo: an idle symbol's rows are gone, and the next
    ask is a cold load (no ``since``), not an append onto nothing."""
    clock = {"t": 1000.0}
    monkeypatch.setattr(history_memo.time, "monotonic", lambda: clock["t"])
    asked = []

    class FakeGh:
        def load_date_with_grid(self, conn, symbol, vstr, date, since_ts=None):
            asked.append((symbol, since_ts))
            return [(100, 1.0, {}), (160, 1.0, {})] if since_ts is None else []

    d = _dtm.date(2026, 12, 4)
    compute.reset_gamma_history_memo()
    try:
        compute._history_rows_incremental(FakeGh(), "c", "MU", "gex", d)
        clock["t"] += 21 * 60
        compute._history_rows_incremental(FakeGh(), "c", "$SPX", "gex", d)
        assert ("MU", "gex") not in compute._HIST_MEMO["data"]
        rows = compute._history_rows_incremental(FakeGh(), "c", "MU", "gex", d)
        assert len(rows) == 2 and asked[-1] == ("MU", None)
    finally:
        compute.reset_gamma_history_memo()
