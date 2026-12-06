"""The gamma snapshot's per-row work is done once per row (audit EF-02)."""
import datetime as _dtm
import random

import pytest

from services.options_svc import gamma_incremental as gi
from services.options_svc import gamma_window as gw
from shared import service_limits

D = _dtm.date(2026, 12, 4)
D2 = _dtm.date(2026, 12, 7)


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setattr(service_limits, "gamma_history_idle_min", lambda: 20)
    gi.reset()
    yield
    gi.reset()


def _session(n, seed=1, strikes=60):
    rnd = random.Random(seed)
    ks = [500.0 + i for i in range(strikes)]
    rows = []
    for t in range(n):
        spot = 520 + 10 * t / max(n, 1) + rnd.uniform(-1, 1)
        grid = {k: {"call": rnd.uniform(0, 1e6), "put": rnd.uniform(0, 1e6),
                    "net": rnd.uniform(-1e6, 1e6)} for k in ks}
        rows.append((1_765_000_000 + 60 * t, spot, 525.0 + t % 3, None, None, None, grid))
    return rows


def _counting(fn):
    calls = []

    def wrapped(r):
        calls.append(r[0])
        return fn(r)
    return wrapped, calls


def test_extend_computes_only_rows_it_has_not_seen():
    rows = _session(30)
    f, calls = _counting(lambda r: r[0] * 2)
    assert gi.extend(("S", "v"), D, rows[:20], f) == [r[0] * 2 for r in rows[:20]]
    assert len(calls) == 20
    assert gi.extend(("S", "v"), D, rows, f) == [r[0] * 2 for r in rows]
    assert len(calls) == 30                         # ten new rows, not thirty


def test_extend_starts_over_when_the_rows_are_not_an_extension():
    rows = _session(20)
    f, calls = _counting(lambda r: r[0])
    gi.extend(("S", "v"), D, rows, f)
    other = _session(20, seed=2)
    shifted = [(r[0] + 7, *r[1:]) for r in other]   # a different session's rows
    assert gi.extend(("S", "v"), D, shifted, f) == [r[0] for r in shifted]
    assert len(calls) == 40
    assert gi.extend(("S", "v"), D, rows[:5], f) == [r[0] for r in rows[:5]]   # fewer rows
    assert len(calls) == 45


def test_a_new_session_date_drops_what_was_kept():
    rows = _session(10)
    f, calls = _counting(lambda r: r[0])
    gi.extend(("S", "v"), D, rows, f)
    gi.extend(("S", "v"), D2, rows, f)
    assert len(calls) == 20


def test_an_idle_series_is_dropped(monkeypatch):
    clock = {"t": 100.0}
    monkeypatch.setattr(gi.time, "monotonic", lambda: clock["t"])
    rows = _session(10)
    f, calls = _counting(lambda r: r[0])
    gi.extend(("MU", "v"), D, rows, f)
    clock["t"] += 21 * 60
    gi.extend(("SPY", "v"), D, rows, f)
    assert ("MU", "v") not in gi._MEMO


def test_no_key_keeps_nothing():
    rows = _session(5)
    f, calls = _counting(lambda r: r[0])
    gi.extend(None, D, rows, f)
    gi.extend(None, D, rows, f)
    assert len(calls) == 10 and not gi._MEMO


def test_the_kept_list_is_never_handed_out():
    rows = _session(5)
    out = gi.extend(("S", "v"), D, rows, lambda r: r[0])
    out.append("junk")
    assert gi.extend(("S", "v"), D, rows, lambda r: r[0]) == [r[0] for r in rows]


@pytest.mark.parametrize("view", ["GEX", "DEX", "Charm"])
def test_the_level_track_grown_a_minute_at_a_time_equals_a_full_build(view):
    rows = _session(40)
    for n in range(1, 41, 7):
        kept = gi.level_track(rows[:n], view, key=("S", view, "levels"), date=D)
        assert kept == gi.level_track(rows[:n], view)
    assert gi.level_track(rows, view, key=("S", view, "levels"), date=D) == \
        gi.level_track(rows, view)


def test_the_ladder_grown_a_minute_at_a_time_equals_a_full_build():
    rows = _session(40)
    for n in (1, 9, 25, 40):
        assert gi.prem_ladder(rows[:n], key=("S", "prem"), date=D) == gi.prem_ladder(rows[:n])


def test_the_ladder_key_carries_its_width():
    rows = _session(10)
    wide = gi.prem_ladder(rows, n_side=8, key=("S", "prem"), date=D)
    narrow = gi.prem_ladder(rows, n_side=2, key=("S", "prem"), date=D)
    assert wide == gi.prem_ladder(rows, n_side=8)
    assert narrow == gi.prem_ladder(rows, n_side=2)


LOCK = {"minutes": 5, "quantile": 0.9, "headroom": 1.2}


def test_the_colour_lock_is_computed_once_it_exists():
    rows = _session(40)
    calls = []

    def lock(rs):
        calls.append(len(rs))
        return gw.scale_lock(rs, n_side=10, **LOCK)

    assert gi.once(("S", "GEX", "lock"), D, rows[:3], lock) is None      # not yet
    assert gi.once(("S", "GEX", "lock"), D, rows[:4], lock) is None
    first = gi.once(("S", "GEX", "lock"), D, rows[:10], lock)
    assert first is not None and first == gw.scale_lock(rows, n_side=10, **LOCK)
    assert gi.once(("S", "GEX", "lock"), D, rows, lock) == first
    assert calls == [3, 4, 10]                       # nothing after it existed


def test_the_colour_lock_is_recomputed_for_rows_that_start_elsewhere():
    rows = _session(20)
    gi.once(("S", "GEX", "lock"), D, rows, lambda rs: gw.scale_lock(rs, n_side=10, **LOCK))
    later = rows[3:]
    assert gi.once(("S", "GEX", "lock"), D, later,
                   lambda rs: gw.scale_lock(rs, n_side=10, **LOCK)) == \
        gw.scale_lock(later, n_side=10, **LOCK)
