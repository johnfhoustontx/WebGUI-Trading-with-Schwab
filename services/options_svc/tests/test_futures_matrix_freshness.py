"""A futures matrix row carries its own newest read, so the Desk judges a
future's walls on the future's collection, not on $SPX's (final review fix 3).
"""
from services.options_svc.tests import test_futures_matrix as tfm
from shared import feeds_config


def test_a_futures_row_carries_its_newest_read_and_threshold(monkeypatch):
    conn = tfm._store()
    tfm._write_futures(conn, tfm.THU_2055, monkeypatch)
    out = tfm._matrix(monkeypatch, conn, tfm.THU_2100, "show")
    es = next(r for r in out["rows"] if r["symbol"] == "/ES")
    assert es["snapshot_ts"] == int(tfm.THU_2055.timestamp())
    assert es["walls_stale_sec"] == feeds_config.section("futures")["stale_walls_min"] * 60
    spy = next((r for r in out["rows"] if r["symbol"] == "SPY"), None)
    assert spy is None or "snapshot_ts" not in spy


def test_the_threshold_comes_from_config(monkeypatch):
    conn = tfm._store()
    tfm._write_futures(conn, tfm.THU_2055, monkeypatch)
    real = feeds_config.section
    monkeypatch.setattr(feeds_config, "section", lambda name: (
        {**real(name), "stale_walls_min": 3} if name == "futures" else real(name)))
    out = tfm._matrix(monkeypatch, conn, tfm.THU_2100, "show")
    es = next(r for r in out["rows"] if r["symbol"] == "/ES")
    assert es["walls_stale_sec"] == 180


def test_a_future_with_no_rows_has_no_read(monkeypatch):
    conn = tfm._store()
    out = tfm._matrix(monkeypatch, conn, tfm.THU_2100, "show")
    es = next(r for r in out["rows"] if r["symbol"] == "/ES")
    assert es["snapshot_ts"] is None
