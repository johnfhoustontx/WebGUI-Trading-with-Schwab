"""Keeping the gamma snapshot's session-history memo bounded (audit EF-01).

``compute._history_rows_incremental`` keeps each (symbol, view)'s decoded
one-minute grids for the session, so a rebuild reads only the newest minute.
It was cleared only when the session date changed, so every symbol a visitor
picked stayed in memory until the next session: 58 to 155 MB a symbol by the
close, and 922 MB for the whole service on prod on a Saturday (2026-12-05).

An entry not asked for in ``config/services.toml [gamma_history] idle_min``
minutes is dropped. The permanent symbols are rebuilt every minute in the
session and keep theirs. A dropped symbol is read back in full the next time.

Imports nothing from ``compute`` (its line ceiling; see collection_tiers.py).
"""
import time

from shared import service_limits


def touch_and_evict(data: dict, key, now=None) -> None:
    """Mark ``key`` as used now and drop every OTHER entry of ``data`` idle
    longer than the configured limit. ``data`` maps a key to a dict entry; call
    it under the memo's own lock. An entry with no use recorded counts as used
    now, so nothing is dropped the first time this runs over an old memo."""
    now = time.monotonic() if now is None else now
    idle_sec = service_limits.gamma_history_idle_min() * 60
    if idle_sec > 0:
        for k in [k for k, e in data.items()
                  if k != key and now - e.setdefault("used", now) > idle_sec]:
            del data[k]
    data.setdefault(key, {"last_ts": None, "rows": []})["used"] = now
