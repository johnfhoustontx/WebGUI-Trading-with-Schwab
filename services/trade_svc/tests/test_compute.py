"""Tests for what is left of the trade service's compute module: the price
history fetch and the FINRA short-interest join the Symbol Snapshot uses.

Nothing touches a live proxy or a store in the repo: the proxy client is a
fake, and the short-interest store is a file under ``tmp_path``.
"""
import pytest

from services.trade_svc import compute
from src.analysis.fundamentals import Fundamentals


def _candles(n, start_ms=1_600_000_000_000, step_ms=86_400_000):
    return [{"datetime": start_ms + i * step_ms, "open": 100.0 + i,
             "high": 101.0 + i, "low": 99.0 + i, "close": 100.5 + i,
             "volume": 1_000} for i in range(n)]


class FakeClient:
    def __init__(self, candles=None, fail=False):
        self.candles, self.fail, self.calls = candles, fail, []

    def _request(self, path, params):
        self.calls.append((path, params))
        if self.fail:
            raise RuntimeError("proxy down")
        return {"candles": self.candles} if self.candles is not None else {}


def _patch(monkeypatch, client):
    monkeypatch.setattr(compute._proxy, "schwab_client", client, raising=False)


# ── price history ────────────────────────────────────────────────────────────

def test_candles_become_a_frame_sorted_by_time():
    rows = list(reversed(_candles(3)))
    df = compute._candles_to_df({"candles": rows})
    assert list(df["close"]) == [100.5, 101.5, 102.5]
    assert df["datetime"].is_monotonic_increasing


@pytest.mark.parametrize("data", [None, {}, {"candles": []},
                                  {"candles": [{"close": 1.0}]}])
def test_an_answer_with_no_usable_candles_is_none(data):
    assert compute._candles_to_df(data) is None


def test_price_history_asks_the_proxy_for_the_series(monkeypatch):
    client = FakeClient(_candles(5))
    _patch(monkeypatch, client)
    df = compute._price_history("AAPL", "year", 2, "daily", 1)
    assert len(df) == 5
    assert client.calls == [("/pricehistory", {
        "symbol": "AAPL", "periodType": "year", "period": 2,
        "frequencyType": "daily", "frequency": 1})]


def test_price_history_is_none_when_the_proxy_fails(monkeypatch):
    _patch(monkeypatch, FakeClient(fail=True))
    assert compute._price_history("AAPL", "year", 2, "daily", 1) is None


# ── short interest: FINRA numerator, Schwab float ────────────────────────────

def test_short_interest_comes_from_finra_not_schwab(monkeypatch, tmp_path):
    """Schwab ships both short-interest fields as a 0.0 sentinel for EVERY
    symbol. FINRA supplies the real numerator and a days-to-cover; Schwab
    still supplies the float (``marketCapFloat`` is float in SHARES)."""
    from services.trade_svc import short_interest as si

    db = tmp_path / "si.db"
    conn = si.init_db(db)
    si.store_cycle(conn, [{"symbol": "GME", "short_qty": 53736062,
                           "days_to_cover": 17.06, "avg_daily_volume": 3150012,
                           "settlement_date": "2026-07-31"}])
    si.close_db(conn)
    monkeypatch.setattr(compute, "_short_interest_db_path", lambda: db)
    monkeypatch.setattr(compute, "_refresh_short_interest", lambda conn: None)

    f = compute._enrich_short_interest(Fundamentals(), "GME", 408810860.0)
    assert f.short_int_to_float == pytest.approx(13.14, abs=0.01)
    assert f.short_int_day_to_cover == pytest.approx(17.06)


def test_a_symbol_finra_lacks_stays_none_not_schwabs_zero(monkeypatch, tmp_path):
    """A symbol FINRA does not carry (a rename, most often) must leave the
    fields None. Schwab's 0.0 would read as "nobody is short"."""
    from services.trade_svc import short_interest as si

    db = tmp_path / "si.db"
    si.close_db(si.init_db(db))          # empty store
    monkeypatch.setattr(compute, "_short_interest_db_path", lambda: db)
    monkeypatch.setattr(compute, "_refresh_short_interest", lambda conn: None)

    f = compute._enrich_short_interest(Fundamentals(), "SQ", 1_000_000.0)
    assert f.short_int_to_float is None
    assert f.short_int_day_to_cover is None


def test_an_unreachable_store_costs_only_the_short_interest_fields(monkeypatch):
    def boom():
        raise RuntimeError("no store")

    monkeypatch.setattr(compute, "_short_interest_db_path", boom)
    f = compute._enrich_short_interest(Fundamentals(pe_ratio=20.0), "AAPL", 1e6)
    assert f.pe_ratio == 20.0
    assert f.short_int_to_float is None


def test_the_real_store_is_never_opened_under_pytest(monkeypatch):
    """With no explicit store path the join must not run under pytest.

    Unguarded it opens a SQLite file inside the repo AND pulls a live FINRA
    cycle: measured, one suite run downloaded 22,341 rows. A test that wants
    the join patches the path, which opts back in."""
    from services.trade_svc import short_interest as si

    opened = []

    def spy(path):
        opened.append(path)
        raise RuntimeError("must not be reached under pytest")

    monkeypatch.setattr(si, "init_db", spy)
    f = compute._enrich_short_interest(Fundamentals(), "AAPL", 1e6)
    assert opened == []
    assert f.short_int_to_float is None


def test_the_cycle_check_runs_at_most_once_a_day(monkeypatch):
    from services.trade_svc import short_interest as si

    runs = []
    monkeypatch.setattr(si, "refresh", lambda conn: runs.append(conn))
    monkeypatch.setattr(compute, "_SI_REFRESH_DAY", [None])
    monkeypatch.setattr(compute, "_today_ct_str", lambda: "2026-12-28")
    compute._refresh_short_interest("conn")
    compute._refresh_short_interest("conn")
    assert runs == ["conn"]
