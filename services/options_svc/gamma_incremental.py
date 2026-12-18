"""The gamma snapshot's per-row work, done once per row (audit EF-02).

``gamma_snapshot`` runs every minute for each published symbol, and three of
its passes went over the WHOLE session's history rows every time: the wall and
flip track, the premium ladder, and the heatmap's colour lock. By the close that
was ~400 ms per symbol per minute (500 strikes, 390 rows) for rows that never
change, and the one-minute branch skipped 14 slots on Friday 2026-12-04.

Within a session the rows are append-only (``compute._history_rows_incremental``
loads only ``ts > last``), so:

* a PER-ROW result (a track point, a ladder entry) is computed once and kept;
  each call computes only the rows it has not seen (``extend``);
* the colour lock is fixed once its opening minutes have passed
  (``gamma_window.scale_lock`` says so), so it is computed once and kept.

A kept result is reused only when the rows begin with exactly the rows it was
computed from (same count at least, same first and same last-seen timestamp);
anything else computes everything again, which is the old behaviour. Entries are
dropped when their session date is not the one being asked for, or when unused
for ``config/services.toml [gamma_history] idle_min`` (the history memo's own
rule).

The functions themselves moved here from ``compute`` (its line ceiling); it
imports them back. Imports nothing from ``compute``.
"""
import logging
import math
import threading
import time
from collections.abc import Mapping

from services.options_svc import gamma_window as _gw
from services.options_svc.futures_matrix import is_future as _is_future_symbol
from shared import service_limits
from shared.numeric import finite as _finite

log = logging.getLogger(__name__)

# The views whose walls are drawn (and so tracked). Charm and Vanna have none.
WALL_VIEWS = frozenset({"GEX", "DEX"})

# Half-width of the Premium Divergence ladder: 5 below + spot + 5 above.
PREM_LADDER_N_SIDE = 5

_MEMO: dict = {}
_LOCK = threading.Lock()


def reset():
    """Drop everything kept (test helper / manual reset)."""
    with _LOCK:
        _MEMO.clear()


def _is_future(key) -> bool:
    """A key whose symbol is a future (``/ES``): its session date is the Globex
    one, which differs from the equity day every evening. The one definition
    (``futures_matrix.is_future``) decides."""
    return isinstance(key, tuple) and bool(key) and _is_future_symbol(key[0])


def _evict(now, date, key=None):
    """Drop the entries of another session date -- of the asking key's own kind
    only, so a future and an equity never evict each other's -- and the idle."""
    idle = service_limits.gamma_history_idle_min() * 60
    fut = _is_future(key)
    for k in [k for k, e in _MEMO.items()
              if (e["date"] != date and _is_future(k) == fut)
              or (idle > 0 and now - e["used"] > idle)]:
        del _MEMO[k]


def _prefix(ent, rows):
    """How many leading rows ``ent`` already covers (0 = none usable)."""
    try:
        n = ent["n"]
        if 0 < n <= len(rows) and rows[0][0] == ent["first"] and rows[n - 1][0] == ent["last"]:
            return n
    except Exception:  # noqa: BLE001 - an unreadable row means "compute it all"
        pass
    return 0


def extend(key, date, rows, per_row):
    """``[per_row(r) for r in rows]``, reusing what was computed for a prefix.

    ``key`` names the series (symbol, view, kind, and anything the result
    depends on); ``date`` is the session date. ``key=None`` caches nothing.
    Returns a new list; the kept list is never handed out."""
    rows = list(rows or ())
    if key is None:
        return [per_row(r) for r in rows]
    now = time.monotonic()
    with _LOCK:
        _evict(now, date, key)
        ent = _MEMO.get(key)
    start = _prefix(ent, rows) if ent else 0
    out = (ent["out"][:start] if start else []) + [per_row(r) for r in rows[start:]]
    if rows:
        try:
            first, last = rows[0][0], rows[-1][0]
        except Exception:  # noqa: BLE001 - not a row we can key on: keep nothing
            return out
        with _LOCK:
            _MEMO[key] = {"n": len(rows), "first": first, "last": last,
                          "out": out, "date": date, "used": now}
    return list(out)


def once(key, date, rows, compute):
    """``compute(rows)``, kept once it is not None for this session.

    For a result that is fixed after the session's first minutes (the colour
    lock). Kept against the first row's timestamp, so a different session or a
    reloaded history that starts elsewhere computes it again."""
    rows = rows or []
    if key is None or not rows:
        return compute(rows)
    now = time.monotonic()
    try:
        first = rows[0][0]
    except Exception:  # noqa: BLE001
        return compute(rows)
    with _LOCK:
        _evict(now, date, key)
        ent = _MEMO.get(key)
        if ent is not None and ent["first"] == first:
            ent["used"] = now
            return ent["out"]
    out = compute(rows)
    if out is not None:
        with _LOCK:
            _MEMO[key] = {"n": 0, "first": first, "last": None, "out": out,
                          "date": date, "used": now}
    return out


# ── the wall / flip track ───────────────────────────────────────────────────

def _level_row(r, walled):
    import gamma_tool as gt
    flip = call_w = put_w = None
    try:
        flip = r[2] if isinstance(r[2], (int, float)) else None
        spot, grid = r[1], r[6]
        if walled and grid and isinstance(spot, (int, float)) and spot > 0:
            w = gt.get_directional_walls({"gex": grid}, spot) or {}
            call_w, put_w = w.get("call_wall"), w.get("put_wall")
    except Exception:
        log.debug("_level_track row failed", exc_info=True)
    return flip, call_w, put_w


def level_track(rows, vname, key=None, date=None):
    """Per-snapshot flip / call-wall / put-wall levels, parallel 1:1 with ``rows``.

    Powers the heatmap's optional "level movement" overlay: where the walls and the
    gamma flip sat at every point in the session, not just now. Positional
    alignment matters — the page indexes these by the heatmap's time-category
    index, which is the row index.

    Flip is the STORED column (already the value the summary shows). The walls are
    RECOMPUTED per row from that row's own per-strike grid via the engine's
    directional picker, because the stored ``top_pos_strike``/``top_neg_strike``
    are a DIFFERENT metric — the max/min NET strike anywhere in the chain, vs the
    largest call ABOVE spot / most-negative put BELOW spot that the chart draws.
    Measured on a live session, the two disagreed on 383 of 383 rows, so reusing
    the stored columns would draw tracks that contradict the wall lines beside
    them. With ``key``, each row is computed once a session (``extend``).

    MUST run BEFORE ``_crop_gamma_views``: a wall can sit outside the ±N-strike
    display window, and the crop would silently truncate the grid it's found in.

    Missing/garbage rows yield ``None`` placeholders rather than dropping out, so
    the arrays stay aligned with the time axis. Never raises."""
    walled = vname in WALL_VIEWS
    points = extend(key, date, rows, lambda r: _level_row(r, walled))
    return {"flip": [p[0] for p in points],
            "call_wall": [p[1] for p in points],
            "put_wall": [p[2] for p in points]}


# ── the Premium Divergence strike ladder ────────────────────────────────────

def _ladder_cells(grid):
    """``{strike: cell}`` → ``{float strike: (call, put)}``, unusable entries dropped.

    Strike keys are coerced because grids stored in the LEGACY JSON format
    round-trip their float keys as STRINGS — the same trap ``_refloat_keys``
    exists for on the Greek grids. A cell missing either side is skipped rather
    than zero-filled: zero is a real reading here ("nothing traded this side"),
    so a filled row would be indistinguishable from a genuine one.
    """
    out = {}
    if not isinstance(grid, Mapping):   # a dict or a packed memo grid (EF-01)
        return out
    for raw_strike, cell in grid.items():
        try:
            strike = float(raw_strike)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(strike) or not isinstance(cell, dict):
            continue
        call, put = _finite(cell.get("call")), _finite(cell.get("put"))
        if call is None or put is None:
            continue
        out[strike] = (call, put)
    return out


def _ladder_row(row, n_side):
    try:
        ts, spot, grid = row[0], row[1], row[6]
    except (TypeError, IndexError, KeyError):
        return None
    ts = _finite(ts)
    spot = _finite(spot)
    if ts is None or spot is None:
        return None
    cells = _ladder_cells(grid)
    if not cells:
        return None
    keep = _gw.window_around(cells.keys(), spot, n_side)
    picked = [[k, cells[k][0], cells[k][1]] for k in sorted(cells) if k in keep]
    return {"ts": int(ts), "spot": spot, "rows": picked} if picked else None


def prem_ladder(rows, n_side=PREM_LADDER_N_SIDE, key=None, date=None):
    """``load_date_with_grid(…, "prem")`` rows → the panel's scrubbable ladder.

    ``[{"ts", "spot", "rows": [[strike, call_$, put_$], …]}, …]``, ts-ascending,
    each entry cropped to the ±``n_side`` strikes around **that row's own spot**.

    Centring per row rather than on the latest spot is the point: the ladder
    answers "premium by strike where spot was THEN", so a session-wide centre
    would slide every earlier ladder off the money on a trending day — the day
    the panel is most worth reading. It also keeps the payload flat at
    ~(2·n_side+1) rows per timestamp instead of the whole chain.

    ``net`` is deliberately NOT transmitted: it is one subtraction in the
    browser, and shipping it would grow the payload by a third for a value the
    scrub recomputes anyway.

    PURE and TOTAL — a malformed row, an unreadable grid or a row with no usable
    spot is skipped, never raised on. A row with no centre is dropped outright:
    an uncentred ladder would put arbitrary wing strikes under a header that
    says "premium by strike @ <time>". With ``key``, each row is computed once
    a session (``extend``); the entries are shared, so a caller must not edit them.
    """
    if key is not None:
        key = (*key, n_side)
    out = [e for e in extend(key, date, rows, lambda r: _ladder_row(r, n_side))
           if e is not None]
    out.sort(key=lambda e: e["ts"])
    return out
