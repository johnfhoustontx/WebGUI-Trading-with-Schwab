"""The idea-context slot record: one row per hourly slot, kept forever.

``services/options_svc/data/idea_context.db``, beside ``scalp.db``. Gitignored like
every ``*.db``; the nightly backup sweeps it, so never add it to ``DB_EXCLUDE``.
Each row sets the hourly's pick beside the vetted shadow pick and the rule counts.
``db_path=None`` resolves the live path when called, so a test redirects it.
Design: docs/plans/2026-12-19-trade-idea-market-context-design.md
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import repo_paths

DB_PATH = Path(repo_paths.SCALP_DB).parent / "idea_context.db"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS slots (
    slot_at              TEXT PRIMARY KEY,
    session_date         TEXT,
    slot                 TEXT,
    reason               TEXT,
    hourly_id            TEXT,
    hourly_key           TEXT,
    hourly_symbol        TEXT,
    vetted_id            TEXT,
    vetted_key           TEXT,
    vetted_symbol        TEXT,
    booked_trade_id      TEXT,
    hourly_verdict_json  TEXT,
    vetted_verdict_json  TEXT,
    veto_counts_json     TEXT,
    fired_counts_json    TEXT
);
"""

_PLAIN = ("slot_at", "session_date", "slot", "reason", "hourly_id", "hourly_key",
          "hourly_symbol", "vetted_id", "vetted_key", "vetted_symbol",
          "booked_trade_id")
_JSON = ("hourly_verdict", "vetted_verdict", "veto_counts", "fired_counts")
_COLS = _PLAIN + tuple(f"{j}_json" for j in _JSON)


def _path(db_path):
    return DB_PATH if db_path is None else db_path


def connect(db_path=None) -> sqlite3.Connection:
    path = Path(_path(db_path))
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.executescript(_SCHEMA)
    return conn


def _dump(value):
    return None if value is None else json.dumps(value, default=str)


def record_slot(row: dict, db_path=None) -> None:
    """Write one slot; a repeat ``slot_at`` replaces it."""
    vals = [row.get(c) for c in _PLAIN] + [_dump(row.get(j)) for j in _JSON]
    i = _PLAIN.index("booked_trade_id")      # an id is text: "01234567" is not 1234567
    if vals[i] is not None:
        vals[i] = str(vals[i])
    conn = connect(db_path)
    try:
        with conn:
            conn.execute(f"INSERT OR REPLACE INTO slots ({', '.join(_COLS)}) "
                         f"VALUES ({', '.join('?' * len(_COLS))})", vals)
    finally:
        conn.close()


def load(db_path=None) -> list[dict]:
    """Every slot, oldest first. Opens read-only: a reader never creates the folder,
    the file or the schema, and a missing file is no slots."""
    path = Path(_path(db_path))
    if not path.exists():
        return []
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        conn.row_factory = sqlite3.Row
        return [dict(r) for r in conn.execute("SELECT * FROM slots ORDER BY slot_at")]
    finally:
        conn.close()
