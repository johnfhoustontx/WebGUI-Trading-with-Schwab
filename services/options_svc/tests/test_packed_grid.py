"""The gamma memo keeps each row's grid packed (audit EF-01, the rest of it).

``compute._HIST_MEMO`` held every decoded one-minute grid of the permanent
symbols as a dict of dicts: ~300 bytes a strike, ~564 MB for $SPX + SPY + QQQ
by the close. A packed grid is four doubles a strike. Every reader must get
exactly what it got from the dict, and the published history must be plain
dicts (it is JSON).
"""
import json
import tracemalloc
from datetime import date

from services.options_svc import compute
from services.options_svc import gamma_incremental as gi
from services.options_svc import gamma_window as gw
from services.options_svc import packed_grid as pg


def _grid(spot=100.0, n=60, step=1.0, shift=0.0):
    out = {}
    for i in range(n):
        k = spot - n / 2 * step + i * step
        out[float(k)] = {"call": float(i * 1.5 + shift), "put": float(-i * 0.75 - shift),
                         "net": float(i * 0.75)}
    return out


def _rows(n=40):
    rows = []
    for i in range(n):
        spot = 100.0 + (i % 7) * 0.5
        rows.append((1_700_000_000 + 60 * i, spot, 99.0, 105.0, 95.0, 1.0,
                     _grid(spot=100.0, shift=i * 0.1)))
    return rows


def test_a_packed_grid_reads_as_the_dict_it_came_from():
    g = _grid()
    p = pg.pack(g)
    assert isinstance(p, pg.PackedGrid)
    assert dict(p.items()) == g
    assert list(p) == list(g)            # same order
    assert len(p) == len(g) and bool(p)
    k = next(iter(g))
    assert p[k] == g[k] and p.get(k) == g[k] and k in p
    assert p.get(-1.0) is None and -1.0 not in p
    assert p.to_dict() == g and type(p.to_dict()) is dict


def test_a_packed_grid_is_a_fraction_of_the_dict():
    def size(build):
        tracemalloc.start()
        obj = build()
        cur = tracemalloc.get_traced_memory()[0]
        tracemalloc.stop()
        return obj, cur
    g, full = size(lambda: _grid(n=400))
    _, packed = size(lambda: pg.pack(_grid(n=400)))
    # pack() builds the dict first; what it keeps is the packed form.
    keep, kept = size(lambda: pg.pack(g))
    assert kept * 5 < full, (kept, full)


def test_a_grid_it_cannot_express_is_left_as_it_is():
    for g in ({"100": {"call": 1.0, "put": 1.0, "net": 1.0}},           # text strike
              {100.0: {"call": 1.0, "put": 1.0}},                       # field missing
              {100.0: {"call": True, "put": 1.0, "net": 1.0}},          # bool
              {100.0: {"call": "x", "put": 1.0, "net": 1.0}},           # text value
              {101.0: {"call": 1.0, "put": 1.0, "net": 1.0},
               100.0: {"call": 1.0, "put": 1.0, "net": 1.0}},           # not sorted
              {}, None):
        assert pg.pack(g) is g


def test_crop_matches_the_dict_comprehension():
    g = _grid()
    keep = {k for k in g if 95 <= k <= 104}
    p = pg.pack(g)
    assert p.crop(keep) == {k: v for k, v in g.items() if k in keep}
    assert type(p.crop(keep)) is dict


def test_every_reader_gets_the_same_answer_from_packed_rows():
    rows = _rows()
    packed = [r[:6] + (pg.pack(r[6]),) for r in rows]
    assert all(isinstance(r[6], pg.PackedGrid) for r in packed)
    assert gw.scale_lock(packed, **LOCK) == gw.scale_lock(rows, **LOCK)
    assert gw.scale_lock(rows, **LOCK) is not None
    assert gi.level_track(packed, "GEX") == gi.level_track(rows, "GEX")
    assert gi.prem_ladder(packed) == gi.prem_ladder(rows)


LOCK = {"n_side": 10, "minutes": 5, "quantile": 0.98, "headroom": 1.1}


def _views(rows):
    return {"GEX": {"data": {"gex": dict(rows[-1][6])}, "history": list(rows)}}


def test_the_published_history_is_identical_and_plain():
    rows = _rows()
    packed = [r[:6] + (pg.pack(r[6]),) for r in rows]
    a = compute._crop_gamma_views(_views(rows), 101.0, n_side=8)
    b = compute._crop_gamma_views(_views(packed), 101.0, n_side=8)
    assert a == b
    assert all(type(r[6]) is dict for r in b["GEX"]["history"])
    json.dumps(b["GEX"]["history"])


def test_with_no_spot_the_full_history_is_still_plain_dicts():
    rows = [r[:1] + (None,) + r[2:] for r in _rows()]      # no spot anywhere: no crop
    packed = [r[:6] + (pg.pack(r[6]),) for r in rows]
    b = compute._crop_gamma_views(_views(packed), None, n_side=8)
    assert [r[6] for r in b["GEX"]["history"]] == [r[6] for r in rows]
    assert all(type(r[6]) is dict for r in b["GEX"]["history"])


class _FakeGh:
    def __init__(self, rows):
        self.rows = rows

    def load_date_with_grid(self, conn, symbol, view, date=None, since_ts=None):
        return [r for r in self.rows if since_ts is None or r[0] > since_ts]


def test_the_memo_keeps_packed_grids(monkeypatch):
    compute.reset_gamma_history_memo()
    rows = _rows(5)
    got = compute._history_rows_incremental(_FakeGh(rows), "c", "$SPX", "gex", date(2026, 12, 4))
    assert all(isinstance(r[6], pg.PackedGrid) for r in got)
    assert [dict(r[6].items()) for r in got] == [r[6] for r in rows]
    compute.reset_gamma_history_memo()


def test_packing_can_be_switched_off(monkeypatch):
    from shared import service_limits
    monkeypatch.setattr(service_limits, "gamma_history_pack", lambda: False)
    compute.reset_gamma_history_memo()
    rows = _rows(5)
    got = compute._history_rows_incremental(_FakeGh(rows), "c", "$SPX", "gex", date(2026, 12, 4))
    assert all(type(r[6]) is dict for r in got)
    compute.reset_gamma_history_memo()


def test_the_switch_is_read_from_config(monkeypatch):
    from shared import service_limits
    monkeypatch.setattr(service_limits, "load", lambda: {"gamma_history": {"pack": False}})
    assert service_limits.gamma_history_pack() is False
    monkeypatch.setattr(service_limits, "load", lambda: {"gamma_history": {"pack": "yes"}})
    assert service_limits.gamma_history_pack() is True      # bad value -> shipped
    monkeypatch.setattr(service_limits, "load", lambda: {})
    assert service_limits.gamma_history_pack() is True
