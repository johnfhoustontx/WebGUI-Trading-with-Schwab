"""The intraday copy's gamma delta: ``gex_history.db``'s rows since the last
nightly generation, as small SQLite pieces (``export``), and their merge into a
restored copy of the store on the standby (``merge``).

The store is gigabytes and written every minute, so it is never snapshotted
whole during the day. Each run writes ``closed-<YYYYMMDD>-<HH>.db`` once for an
hour that has ended and replaces ``live.db``, which holds the current hour.
Every piece is written beside its name and renamed, so a file the standby can
see is complete. Design: docs/plans/2026-12-29-intraday-copy-design.md,
section 2.
"""
from __future__ import annotations

import datetime as _dt
import os
import pathlib
import sqlite3
import sys
from collections import namedtuple

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from shared.market_calendar import CT  # noqa: E402
from tools.intraday_set import PARTIAL, PIECE_RE  # noqa: E402

Rule = namedtuple("Rule", "kind key fmt fingerprint")

# How each table of gex_history.db is copied. ``append``: by its time key, in
# hourly pieces. ``whole_from``: updated in place, so every row from the base's
# day on goes whole into live.db each run. ``fingerprint`` is the SQL aggregate
# that shows an hour already written was derived again since.
GEX_TABLES: dict[str, Rule] = {
    "snapshots": Rule("append", "ts", "epoch",
                      "count(*), total(net_total), total(length(gex_json))"),
    "gex_term_snapshots": Rule("append", "timestamp_ct", "text_ct",
                               "count(*), total(net_gex_usd)"),
    "hiro_minutes": Rule("append", "ts", "epoch", "count(*), total(impact)"),
    "flow_contract_days": Rule("whole_from", "session_date", "date", None),
}

LIVE = "live.db"
_HOUR = "%Y%m%d-%H"


class GexBusy(Exception):
    """The gamma store stayed locked past the timeout: skip it this run."""


class MergeError(Exception):
    """A piece could not be merged. The destination's rows are as they were."""

    def __init__(self, piece_name: str, reason: str):
        super().__init__(f"{piece_name}: {reason}")
        self.piece_name, self.reason = piece_name, reason


class Merged(dict):
    """``{table: rows written}``, a row two pieces hold counted twice.
    ``skipped`` names what was in the folder and is not a piece."""

    skipped: list[str]


# --- hours ---------------------------------------------------------------------

def _hour_of(key, fmt: str) -> str:
    """The Central clock hour of a time key, as ``YYYYMMDD-HH``."""
    if fmt == "epoch":
        return _dt.datetime.fromtimestamp(key, CT).strftime(_HOUR)
    return f"{key[:4]}{key[5:7]}{key[8:10]}-{key[11:13]}"


def _hour_epochs(hour: str) -> tuple[float, float]:
    """The hour's first second and the next hour's. The hour the clocks repeat
    in November has one name, so it is two hours long here."""
    start = _dt.datetime.strptime(hour, _HOUR)
    after = start + _dt.timedelta(hours=1)
    return (start.replace(tzinfo=CT).timestamp(),
            after.replace(tzinfo=CT).timestamp())


def _hour_keys(hour: str, fmt: str) -> tuple:
    """``(low, high)`` in the table's own key format: low <= key < high."""
    if fmt == "epoch":
        return _hour_epochs(hour)
    low = _dt.datetime.strptime(hour, _HOUR).strftime("%Y-%m-%dT%H")
    return low, low + ";"           # ";" is the character after ":"


# --- reading a store -----------------------------------------------------------

class _Table:
    """One table and the values of the primary-key columns AHEAD of its time key
    (``symbol, view`` for snapshots). A read by time names each of those, so it
    seeks in the primary key: there is no index on the time alone."""

    def __init__(self, conn: sqlite3.Connection, name: str, create_sql: str):
        self.conn, self.name, self.create_sql = conn, name, create_sql
        self.rule = GEX_TABLES[name]
        info = conn.execute(f'PRAGMA table_info("{name}")').fetchall()
        self.columns = [r[1] for r in info]
        pk = [r[1] for r in sorted((r for r in info if r[5]), key=lambda r: r[5])]
        self.prefix = pk[:pk.index(self.rule.key)]
        self.groups = self._groups()

    def _groups(self) -> list[tuple]:
        if not self.prefix:
            return [()]
        cols, marks = ", ".join(self.prefix), ", ".join("?" * len(self.prefix))
        sql = (f"SELECT {cols} FROM {self.name} WHERE ({cols}) {{}} ({marks}) "
               f"ORDER BY {cols} LIMIT 1")
        out = []
        row = self.conn.execute(sql.format(">="), ("",) * len(self.prefix)).fetchone()
        while row is not None:
            out.append(row)
            row = self.conn.execute(sql.format(">"), row).fetchone()
        return out

    def select(self, what: str, low=None, high=None):
        """One cursor per group: ``what`` over low <= key < high. None is no
        bound."""
        where, bounds = [f"{c} = ?" for c in self.prefix], []
        key = self.rule.key
        if low is not None:
            where.append(f"{key} >= ?")
            bounds.append(low)
        if high is not None:
            where.append(f"{key} < ?")
            bounds.append(high)
        sql = f"SELECT {what} FROM {self.name}"
        if where:
            sql += " WHERE " + " AND ".join(where)
        for group in self.groups:
            yield self.conn.execute(sql, (*group, *bounds))

    def scalars(self, what: str, **bounds) -> list:
        """The groups' single values that are not NULL."""
        values = (cur.fetchone()[0] for cur in self.select(what, **bounds))
        return [v for v in values if v is not None]

    def newest(self, **bounds):
        return max(self.scalars(f"max({self.rule.key})", **bounds), default=None)

    def hours(self, start, before) -> set[str]:
        """The hours holding a row from ``start`` to before the key ``before``,
        found by jumping from each hour's first row to the next hour's."""
        found = set()
        low = start
        while True:
            first = min(self.scalars(f"min({self.rule.key})", low=low, high=before),
                        default=None)
            if first is None:
                return found
            hour = _hour_of(first, self.rule.fmt)
            found.add(hour)
            low = _hour_keys(hour, self.rule.fmt)[1]

    def hour_bounds(self, hour: str, start=None) -> dict:
        """The hour's keys, less those before ``start`` (None: all of them)."""
        low, high = _hour_keys(hour, self.rule.fmt)
        return {"low": low if start is None else max(low, start), "high": high}

    def fingerprint(self, hour: str, start=None) -> list:
        """The hour's aggregate, summed group by group in primary-key order, so
        the store and a piece holding the same rows give the same floats."""
        rows = [cur.fetchone() for cur in
                self.select(self.rule.fingerprint, **self.hour_bounds(hour, start))]
        if not rows:
            return [0] * (self.rule.fingerprint.count("total(") + 1)
        return [sum(v or 0 for v in column) for column in zip(*rows)]

    def count(self, hour: str, start=None) -> int:
        """The fingerprint's first figure alone, read from the key without
        opening a row."""
        return sum(self.scalars("count(*)", **self.hour_bounds(hour, start)))


def _user_tables(conn: sqlite3.Connection) -> dict[str, str]:
    return dict(conn.execute(
        "SELECT name, sql FROM sqlite_master WHERE type = 'table' "
        "AND name NOT LIKE 'sqlite\\_%' ESCAPE '\\' ORDER BY name"))


def unnamed_tables(conn: sqlite3.Connection) -> list[str]:
    """The store's tables ``GEX_TABLES`` has no rule for."""
    return [name for name in _user_tables(conn) if name not in GEX_TABLES]


def _columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [r[1] for r in conn.execute(f'PRAGMA table_info("{table}")')]


def _frozen(path: pathlib.Path) -> sqlite3.Connection:
    """A finished file that has no writer: read-only, and it gains no -shm."""
    return sqlite3.connect(
        f"file:{pathlib.Path(path).as_posix()}?mode=ro&immutable=1", uri=True)


def _tables(conn: sqlite3.Connection) -> dict[str, _Table]:
    present = _user_tables(conn)
    return {name: _Table(conn, name, present[name])
            for name in GEX_TABLES if name in present}


def base_marks(gex_copy: pathlib.Path) -> dict:
    """Where the delta starts: each append table's newest key in the
    generation's copy (None when it has none), and ``day``, the Central date of
    its newest snapshot (today when it has none) or its newest flow session,
    whichever is earlier. The next session writes its verdicts into that flow
    session's rows, and futures gamma can date a snapshot on a holiday."""
    conn = _frozen(gex_copy)
    try:
        tables = _tables(conn)
        marks = {name: tables[name].newest() if name in tables else None
                 for name, rule in GEX_TABLES.items() if rule.kind == "append"}
        flow = tables.get("flow_contract_days")
        session = flow.newest() if flow else None
    finally:
        conn.close()
    ts = marks["snapshots"]
    newest = (_dt.datetime.now(CT) if ts is None
              else _dt.datetime.fromtimestamp(ts, CT))
    day = newest.strftime("%Y-%m-%d")
    return {**marks, "day": min(day, session or day)}


def _start(mark, fmt: str, recheck_min: int):
    """The first key exported: the base mark less the recheck window. Not the key
    after the mark, because the base can hold half of that minute, and an older
    one can be derived again after it. The merge replaces rows the base has."""
    if mark is None or not recheck_min:
        return mark
    if fmt == "epoch":
        return mark - recheck_min * 60
    then = _dt.datetime.fromisoformat(mark).timestamp() - recheck_min * 60
    return _dt.datetime.fromtimestamp(then, CT).isoformat()


# --- writing pieces ------------------------------------------------------------

def _write_piece(path: pathlib.Path, tables: dict[str, _Table],
                 bounds: dict[str, dict]) -> None:
    """Write ``path`` whole and rename it into place. It gets every table, as
    the source defines it, and the rows of those named in ``bounds``."""
    partial = path.with_name(path.name + PARTIAL)
    partial.unlink(missing_ok=True)
    piece = sqlite3.connect(partial, isolation_level=None)
    try:
        piece.execute("PRAGMA journal_mode=MEMORY")     # no -journal file beside it
        piece.execute("BEGIN")
        for name, table in tables.items():
            piece.execute(table.create_sql)
            if name not in bounds:
                continue
            cols = ", ".join(f'"{c}"' for c in table.columns)
            insert = (f"INSERT INTO {name} ({cols}) "
                      f"VALUES ({', '.join('?' * len(table.columns))})")
            for rows in table.select(cols, **bounds[name]):
                piece.executemany(insert, rows)
        piece.execute("COMMIT")
    finally:
        piece.close()
    os.replace(partial, path)


def _closed_pieces(gex_dir: pathlib.Path) -> dict[str, dict[int, str]]:
    """``{hour: {n: file name}}`` of the closed pieces on disk; the file with no
    number is n = 0."""
    out: dict[str, dict[int, str]] = {}
    for path in gex_dir.iterdir():
        if path.name == LIVE or not PIECE_RE.fullmatch(path.name):
            continue
        hour, _, n = path.name[len("closed-"):-len(".db")].partition(".")
        out.setdefault(hour, {})[int(n or 0)] = path.name
    return out


def _piece_fingerprint(path: pathlib.Path, hour: str) -> dict[str, list]:
    """A closed piece's own fingerprint, for one a killed run finished and never
    recorded."""
    conn = _frozen(path)
    try:
        return {name: t.fingerprint(hour) for name, t in _tables(conn).items()
                if t.rule.kind == "append"}
    finally:
        conn.close()


def export(src: pathlib.Path, gex_dir: pathlib.Path, *, marks: dict,
           now: _dt.datetime, recheck_min: int, prior: dict | None,
           timeout_s: float = 10.0) -> dict:
    """Write the pieces for the rows from ``recheck_min`` before ``marks`` on and
    return the ``gex`` block of ``STATE.json``, whose ``rows`` count that same
    range. ``missing_tables`` names the ruled tables the store does not have.
    ``now`` is naive Central; ``prior`` is the last run's block.
    Raises ``GexBusy`` when the store stays locked for ``timeout_s``."""
    gex_dir = pathlib.Path(gex_dir)
    gex_dir.mkdir(parents=True, exist_ok=True)
    for stale in gex_dir.glob("*" + PARTIAL):       # a killed run's
        stale.unlink()
    conn = sqlite3.connect(f"file:{pathlib.Path(src).as_posix()}?mode=ro", uri=True,
                           isolation_level=None, timeout=timeout_s)
    try:
        conn.execute("BEGIN")           # one snapshot: a minute is whole or absent
        return _export(_tables(conn), gex_dir, marks, now, recheck_min,
                       (prior or {}).get("pieces", {}))
    except sqlite3.OperationalError as exc:
        if "locked" in str(exc) or "busy" in str(exc):
            raise GexBusy(str(exc)) from exc
        raise
    finally:
        conn.close()


def _export(tables: dict[str, _Table], gex_dir: pathlib.Path, marks: dict,
            now: _dt.datetime, recheck_min: int, recorded: dict) -> dict:
    append = {n: t for n, t in tables.items() if t.rule.kind == "append"}
    whole = {n: t for n, t in tables.items() if t.rule.kind == "whole_from"}
    this_hour = now.strftime(_HOUR)
    live_from = {n: _hour_keys(this_hour, t.rule.fmt)[0] for n, t in append.items()}
    start = {n: _start(marks.get(n), t.rule.fmt, recheck_min)
             for n, t in append.items()}
    recheck_from = now.replace(tzinfo=CT).timestamp() - recheck_min * 60

    def fingerprints(hour):
        return {n: t.fingerprint(hour, start[n]) for n, t in append.items()}

    def rows_differ(hour, fp):
        return any(t.count(hour, start[n]) != fp.get(n, [0])[0]
                   for n, t in append.items())

    # The closed hours go first: a reader between the two writes then sees an
    # hour twice, never not at all.
    on_disk = _closed_pieces(gex_dir)
    pieces = {}
    for hour, names in on_disk.items():
        for name in names.values():
            pieces[name] = recorded.get(name) or {
                "hour": hour, "fp": _piece_fingerprint(gex_dir / name, hour)}
    hours = set().union(*(t.hours(start[n], live_from[n]) for n, t in append.items()))
    for hour in sorted(hours):
        held = on_disk.get(hour)
        name = f"closed-{hour}.db"
        if held:
            latest = max(held)
            written = pieces[held[latest]]["fp"]
            name = f"closed-{hour}.{latest + 1}.db"
            # Past the window only the row counts are compared: a row that came
            # late is still found, however long no run succeeded.
            if _hour_epochs(hour)[1] <= recheck_from and not rows_differ(hour, written):
                continue
        fp = fingerprints(hour)
        if held and written == fp:
            continue
        _write_piece(gex_dir / name, tables,
                     {n: t.hour_bounds(hour, start[n]) for n, t in append.items()})
        pieces[name] = {"hour": hour, "fp": fp}

    # The live piece has no upper bound: a row stamped after ``now`` is in it.
    since = {**start, **{n: marks["day"] for n in whole}}
    live = {n: {"low": t.hour_bounds(this_hour, start[n])["low"]}
            for n, t in append.items()}
    _write_piece(gex_dir / LIVE, tables,
                 {**live, **{n: {"low": since[n]} for n in whole}})
    pieces[LIVE] = {"hour": this_hour, "fp": fingerprints(this_hour)}

    last, rows = {}, {}
    for n, t in tables.items():
        newest = t.newest(low=since[n])
        last[n] = marks.get(n) if newest is None else newest
        rows[n] = sum(t.scalars("count(*)", low=since[n]))
    return {"pieces": pieces, "last": last, "rows": rows,
            "missing_tables": sorted(set(GEX_TABLES) - set(tables))}


# --- merging pieces ------------------------------------------------------------

def piece_order(gex_dir: pathlib.Path) -> list[pathlib.Path]:
    """The folder's pieces in the order they are merged: closed ones by
    ``(date, hour, n)``, the unnumbered file as n = 0, then ``live.db``. A later
    piece's row wins, so name order would be wrong: ``.1.db`` sorts before
    ``.db``."""
    gex_dir = pathlib.Path(gex_dir)
    order = [gex_dir / names[n]
             for _hour, names in sorted(_closed_pieces(gex_dir).items())
             for n in sorted(names)]
    if (gex_dir / LIVE).exists():
        order.append(gex_dir / LIVE)
    return order


def _check_piece(path: pathlib.Path, have: dict[str, set]) -> None:
    """Refuse a piece that is damaged, or holds a table or a column there is no
    place for. It is another box's file. ``have`` is the destination's columns."""
    try:
        conn = _frozen(path)
        try:
            verdict = [r[0] for r in conn.execute("PRAGMA quick_check")]
            if verdict != ["ok"]:
                raise MergeError(path.name, "quick_check: " + "; ".join(verdict[:3]))
            tables = _user_tables(conn)
            if not tables:
                raise MergeError(path.name, "holds no table")
            for name in tables:
                if name not in GEX_TABLES:
                    raise MergeError(path.name, f"unknown table {name}")
                extra = sorted(set(_columns(conn, name)) - have[name])
                if extra:
                    raise MergeError(path.name, f"the destination's {name} has no "
                                                f"column {', '.join(extra)}")
        finally:
            conn.close()
    except sqlite3.Error as exc:
        raise MergeError(path.name, str(exc)) from exc


def _merge_piece(conn: sqlite3.Connection, path: pathlib.Path, rows: dict) -> None:
    """Write one checked piece's rows over ``conn``'s, adding to ``rows``. Read
    through its own connection: ``ATTACH`` is limited to a few databases, and one
    read in a transaction cannot be detached before it ends."""
    try:
        piece = _frozen(path)
        try:
            for name in _user_tables(piece):
                columns = _columns(piece, name)
                cols = ", ".join(f'"{c}"' for c in columns)
                before = conn.total_changes
                conn.executemany(
                    f"INSERT OR REPLACE INTO {name} ({cols}) "
                    f"VALUES ({', '.join('?' * len(columns))})",
                    piece.execute(f"SELECT {cols} FROM {name}"))
                rows[name] += conn.total_changes - before
        finally:
            piece.close()
    except sqlite3.Error as exc:
        raise MergeError(path.name, str(exc)) from exc


def merge(gex_dir: pathlib.Path, dest: pathlib.Path, *, init_schema) -> Merged:
    """Merge every piece in ``gex_dir`` into ``dest``, a restored copy of the
    store, never a live one. ``init_schema(conn)`` is called on it first. Every
    piece is checked before a row is written, and the rows are one transaction:
    on ``MergeError`` none of them is there. A row a re-derive removed is still in
    an earlier piece, so it stays."""
    gex_dir = pathlib.Path(gex_dir)
    pieces = piece_order(gex_dir)
    result = Merged.fromkeys(GEX_TABLES, 0)
    result.skipped = sorted({p.name for p in gex_dir.iterdir()}
                            - {p.name for p in pieces})
    conn = sqlite3.connect(dest, isolation_level=None)
    try:
        init_schema(conn)
        have = {name: set(_columns(conn, name)) for name in GEX_TABLES}
        for path in pieces:
            _check_piece(path, have)
        conn.execute("BEGIN IMMEDIATE")
        try:
            for path in pieces:
                _merge_piece(conn, path, result)
            conn.execute("COMMIT")
        finally:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
    finally:
        conn.close()
    return result
