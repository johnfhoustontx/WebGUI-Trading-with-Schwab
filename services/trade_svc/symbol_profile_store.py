"""The Symbol Snapshot's stored figures, one SQLite file.

What a board shows that does not move during the day: a symbol's company
profile, its yearly financials and (for a fund or an index) its price
performance. ``symbol_profile.refresh`` fills it once per trading day, so
opening a board never costs a Schwab call. Kept in the nightly backup.

A figure the source did not give is stored as NULL and read back as ``None``:
never zero. Design: docs/plans/2026-12-27-symbol-snapshot-design.md
"""
import json
import sqlite3
from pathlib import Path

from repo_paths import SYMBOL_PROFILE_DB

DEFAULT_DB_PATH = SYMBOL_PROFILE_DB

FINANCIAL_FIELDS = ("revenue", "net_income", "fcf", "cash", "debt")

SCHEMA = """
CREATE TABLE IF NOT EXISTS profile (
    symbol TEXT PRIMARY KEY,
    day    TEXT NOT NULL,
    fields TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS financials (
    symbol     TEXT NOT NULL,
    seq        INTEGER NOT NULL,
    period     TEXT NOT NULL,
    revenue    REAL,
    net_income REAL,
    fcf        REAL,
    cash       REAL,
    debt       REAL,
    PRIMARY KEY (symbol, period)
);
CREATE TABLE IF NOT EXISTS financials_day (
    symbol TEXT PRIMARY KEY,
    day    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS performance (
    symbol TEXT NOT NULL,
    days   INTEGER NOT NULL,
    pct    REAL,
    PRIMARY KEY (symbol, days)
);
CREATE TABLE IF NOT EXISTS cases (
    symbol TEXT NOT NULL,
    day    TEXT NOT NULL,
    body   TEXT NOT NULL,
    facts  TEXT NOT NULL,
    PRIMARY KEY (symbol, day)
);
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""

_LAST_RUN_KEY = "last_run_day"
_LAST_CASE_KEY = "last_case_day"
CASE_FIELDS = ("bull", "bear", "verdict", "reason")


def init_db(db_path=None):
    """Open the store, creating it if absent. ``db_path=None`` is resolved
    here, at call time, so a test can redirect ``DEFAULT_DB_PATH``."""
    db_path = Path(db_path or DEFAULT_DB_PATH)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    conn.commit()
    return conn


def close_db(conn):
    try:
        conn.close()
    except Exception:
        pass


def put_profile(conn, symbol, fields, day):
    """Replace ``symbol``'s profile with ``fields`` (a flat dict)."""
    with conn:
        conn.execute("INSERT OR REPLACE INTO profile (symbol, day, fields) "
                     "VALUES (?, ?, ?)", (symbol, day, json.dumps(fields)))


def put_financials(conn, symbol, rows, day):
    """Replace ``symbol``'s financial rows, kept in the order given. An empty
    list still records ``day``: a symbol with no filings is not asked daily."""
    with conn:
        conn.execute("DELETE FROM financials WHERE symbol = ?", (symbol,))
        conn.executemany(
            "INSERT INTO financials (symbol, seq, period, revenue, net_income, "
            "fcf, cash, debt) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [(symbol, i, str(r["period"]), *(r.get(f) for f in FINANCIAL_FIELDS))
             for i, r in enumerate(rows)])
        conn.execute("INSERT OR REPLACE INTO financials_day (symbol, day) "
                     "VALUES (?, ?)", (symbol, day))


def put_performance(conn, symbol, rows, day):
    """Replace ``symbol``'s performance rows (``{"days", "pct"}``)."""
    del day  # the profile row carries the day of the pull
    with conn:
        conn.execute("DELETE FROM performance WHERE symbol = ?", (symbol,))
        conn.executemany(
            "INSERT INTO performance (symbol, days, pct) VALUES (?, ?, ?)",
            [(symbol, int(r["days"]), r.get("pct")) for r in rows])


def financials_day(conn, symbol):
    row = conn.execute("SELECT day FROM financials_day WHERE symbol = ?",
                       (symbol,)).fetchone()
    return row["day"] if row else None


def get(conn, symbol):
    """Everything stored for ``symbol``, or ``None`` when nothing is."""
    prof = conn.execute("SELECT day, fields FROM profile WHERE symbol = ?",
                        (symbol,)).fetchone()
    fin = [{"period": r["period"], **{f: r[f] for f in FINANCIAL_FIELDS}}
           for r in conn.execute(
               "SELECT * FROM financials WHERE symbol = ? ORDER BY seq", (symbol,))]
    perf = [{"days": r["days"], "pct": r["pct"]} for r in conn.execute(
        "SELECT days, pct FROM performance WHERE symbol = ? ORDER BY days",
        (symbol,))]
    fin_day = financials_day(conn, symbol)
    latest = case(conn, symbol)
    if (prof is None and not fin and not perf and fin_day is None
            and latest is None):
        return None
    return {"symbol": symbol,
            "profile": json.loads(prof["fields"]) if prof else {},
            "profile_day": prof["day"] if prof else None,
            "financials": fin, "financials_day": fin_day,
            "performance": perf, "case": latest}


# ── the nightly case ────────────────────────────────────────────────────────

def put_case(conn, symbol, day, body, facts):
    """Keep ``symbol``'s case of ``day`` with the fact sentences it was built
    from. A day's case replaces that day's; earlier days stay."""
    kept = {f: body.get(f) for f in CASE_FIELDS}
    with conn:
        conn.execute("INSERT OR REPLACE INTO cases (symbol, day, body, facts) "
                     "VALUES (?, ?, ?, ?)",
                     (symbol, day, json.dumps(kept), json.dumps(list(facts))))


def case(conn, symbol):
    """The newest case: its day, lines, verdict and reason. Never the facts,
    which are kept for a later review and not shown."""
    row = conn.execute("SELECT day, body FROM cases WHERE symbol = ? "
                       "ORDER BY day DESC LIMIT 1", (symbol,)).fetchone()
    return {"day": row["day"], **json.loads(row["body"])} if row else None


def case_day(conn, symbol):
    row = conn.execute("SELECT MAX(day) AS day FROM cases WHERE symbol = ?",
                       (symbol,)).fetchone()
    return row["day"] if row else None


def case_facts(conn, symbol, day):
    row = conn.execute("SELECT facts FROM cases WHERE symbol = ? AND day = ?",
                       (symbol, day)).fetchone()
    return json.loads(row["facts"]) if row else None


def set_case_asked_day(conn, symbol, day):
    """``symbol`` was asked about on ``day``, whatever came back: a refused
    answer is not asked for again the same night."""
    with conn:
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                     (f"case_asked:{symbol}", day))


def case_asked_day(conn, symbol):
    row = conn.execute("SELECT value FROM meta WHERE key = ?",
                       (f"case_asked:{symbol}",)).fetchone()
    return row["value"] if row else None


def set_last_case_day(conn, day):
    with conn:
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                     (_LAST_CASE_KEY, day))


def last_case_day(conn):
    row = conn.execute("SELECT value FROM meta WHERE key = ?",
                       (_LAST_CASE_KEY,)).fetchone()
    return row["value"] if row else None


def set_last_run_day(conn, day):
    with conn:
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                     (_LAST_RUN_KEY, day))


def last_run_day(conn):
    row = conn.execute("SELECT value FROM meta WHERE key = ?",
                       (_LAST_RUN_KEY,)).fetchone()
    return row["value"] if row else None
