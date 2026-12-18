"""/ES and /NQ in the matrix, the Gamma dropdown and the Gamma snapshot (the
futures gamma build).

Everything here is inert unless ``[futures] gamma`` (``config/feeds.toml``) is
``show``: then ``compute.build_matrix`` adds a row per future, read over the
future's own Globex session (17:00 CT the evening before to 16:00 CT), and
``compute.gamma_symbol_options`` lists each future beside its index. In ``off``
and ``collect`` the outputs are exactly what they were before the build.

A futures row carries the dealer fields only. The futures collection writes no
premium (Ruling F of the build), and the scan and the flow alerts never see a
future, so every flow and premium field of its row is None, read as "not
measured": never 0.0, which would read as "measured, and flat".

The public Gamma list never carries a future in this build
(``without_futures``). Imports nothing from ``compute``.
"""
from __future__ import annotations

from datetime import datetime

from shared import feeds_config
from shared import market_calendar as mc
from shared import symbols as _symbols

#: A matrix row's fields that come from flow, premium, the scan or the flow
#: alerts. A future has none of them.
FLOW_FIELDS = ("call_accel", "put_accel", "pc_ratio", "net_prem_m",
               "call_prem", "put_prem", "n_signals", "n_alerts")

#: Where each future sits in the Gamma dropdown: right after the first of
#: these that is listed; a future with none of its anchors listed goes last.
#: Display order, not a tunable.
_ANCHORS = {"/ES": ("$SPX",), "/NQ": ("$NDX", "QQQ")}


def shown() -> bool:
    """True when the pages show the futures (``[futures] gamma = "show"``)."""
    return feeds_config.futures_gamma() == "show"


def symbols() -> list:
    """The futures the matrix carries: none unless they are shown."""
    return list(_symbols.futures_gamma_symbols()) if shown() else []


def is_future(symbol) -> bool:
    return str(symbol).strip().upper() in _symbols.futures_gamma_symbols()


def session_date(now_ts):
    """The futures session in force at unix second ``now_ts``."""
    return mc.futures_session_date(datetime.fromtimestamp(int(now_ts), mc.CT))


def session_and_bounds(now, d=None):
    """``(session date, (first, last) unix seconds)`` of futures session ``d``
    (default: the one in force at ``now``): what a future's Gamma heatmap reads
    and shows, where an equity reads its RTH day. ``last`` is inclusive, the
    second before 16:00."""
    d = d or mc.futures_session_date(now)
    start, end = mc.futures_session_bounds(d)
    return d, (int(start.timestamp()), int(end.timestamp()) - 1)


def newest_reads(gh, futures) -> dict:
    """``{symbol: unix seconds}`` of each future's newest ``gex`` row (None when
    it has none), on a read-only connection of its own. Never raises: an
    unreadable store is no read, which the Desk shows as stale."""
    out = dict.fromkeys(futures)
    if not futures:
        return out
    try:
        conn = gh.connect(read_only=True)
    except Exception:
        return out
    try:
        for sym in futures:
            row = conn.execute("SELECT MAX(ts) FROM snapshots WHERE symbol = ? "
                               "AND view = 'gex'", (sym,)).fetchone()
            out[sym] = int(row[0]) if row and row[0] is not None else None
    except Exception:
        pass
    finally:
        conn.close()
    return out


def walls_stale_sec() -> int:
    """``[futures] stale_walls_min`` in seconds: past it the Desk hides a
    future's walls. Read per matrix build (no restart)."""
    try:
        return max(1, int(feeds_config.section("futures")["stale_walls_min"])) * 60
    except (KeyError, TypeError, ValueError):
        return 600


def blank_flow(rows, futures, sessions=None, reads=None) -> list:
    """``rows`` with each futures row's flow and premium fields set to None,
    ``futures_session``: the session the row was read over (``sessions``,
    ``{symbol: date}``), which over a weekend is the last one with rows, and
    the row's own freshness: ``snapshot_ts`` (its newest read, ``reads``) and
    ``walls_stale_sec``. The Desk judges a future's walls on those, because
    overnight the shared $SPX-keyed flag is stale while the future trades."""
    names, sessions, reads = set(futures), sessions or {}, reads or {}
    limit = walls_stale_sec() if names else None
    for row in rows:
        sym = row.get("symbol")
        if sym in names:
            row.update(dict.fromkeys(FLOW_FIELDS))
            d = sessions.get(sym)
            row["futures_session"] = d.isoformat() if d is not None else None
            row["snapshot_ts"] = reads.get(sym)
            row["walls_stale_sec"] = limit
    return rows


def with_futures(listed) -> list:
    """The Gamma dropdown ``listed`` with each future after its index, when the
    futures are shown; else ``listed`` unchanged."""
    out = list(listed)
    for fut in symbols():
        if fut in out:
            continue
        anchor = next((a for a in _ANCHORS.get(fut, ()) if a in out), None)
        if anchor is None:
            out.append(fut)
        else:
            out.insert(out.index(anchor) + 1, fut)
    return out


def without_futures(listed) -> list:
    """``listed`` with every future taken out (the public Gamma list)."""
    return [s for s in listed if not is_future(s)]
