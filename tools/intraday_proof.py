"""The nightly proof of the intraday copy, and the pruning of its sets and of
the takeover's archive.

After the standby's sync has restored a new generation, the set it held for the
base before it is compared with that generation: the day's gamma rows key by key,
and each small store's size. Nothing is written to either side. A difference is
recorded for prod's morning watch; it never fails the night.

Rows the generation has that the set lacks are the loss this exists to catch.
Rows the set has that the generation lacks are only counted: prod's purge or a
later re-derive removes rows that had already been copied.

Run by ``tools/standby_sync.py``, not by hand.
Design: docs/plans/2026-12-29-intraday-copy-design.md, section 5.
"""
from __future__ import annotations

import datetime as dt
import pathlib
import re
import shutil
import sys
import traceback

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from shared import standby_config  # noqa: E402
from shared.market_calendar import CT  # noqa: E402
from tools import file_lock  # noqa: E402
from tools import intraday_apply as ia  # noqa: E402
from tools import intraday_gex as ig  # noqa: E402
from tools import intraday_pull as ip  # noqa: E402
from tools import intraday_set as iset  # noqa: E402
from tools import standby_status  # noqa: E402
from tools import standby_sync as ss  # noqa: E402

KEY = "intraday_proof"           # this tool's key in status.json
PROVED_MODES = ("measure", "on")
DETAIL = 5                       # sentences of a difference kept in status.json
ARCHIVE_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")     # after ``ia.APPLIED``


class ProofError(Exception):
    """The set cannot be compared, with the reason."""


# --- the gamma rows --------------------------------------------------------------

def _primary_key(conn, table: str) -> list[str]:
    info = conn.execute(f'PRAGMA table_info("{table}")').fetchall()
    return [r[1] for r in sorted((r for r in info if r[5]), key=lambda r: r[5])]


def _piece_keys(gex_dir: pathlib.Path) -> dict[str, tuple[list, set]]:
    """``{table: (primary key columns, keys)}`` of the append tables' rows in the
    set's pieces, each row once, as the merge would leave them."""
    found = {}
    if not gex_dir.is_dir():
        return found
    for path in ig.piece_order(gex_dir):
        conn = ig._frozen(path)
        try:
            for name, table in ig._tables(conn).items():
                if table.rule.kind != "append":
                    continue
                columns = _primary_key(conn, name)
                keys = found.setdefault(name, (columns, set()))[1]
                for cursor in table.select(", ".join(columns)):
                    keys.update(cursor)
        finally:
            conn.close()
    return found


def _range_keys(table, columns: list, low, high) -> set:
    """The primary keys of ``table``'s rows with ``low <= key <= high``, read by
    seeking in the primary key."""
    at = columns.index(table.rule.key)
    return {row for cursor in table.select(", ".join(columns), low=low)
            for row in cursor if row[at] <= high}


def _shown(key, fmt: str) -> str:
    if fmt == "epoch":
        return dt.datetime.fromtimestamp(key, CT).strftime("%Y-%m-%d %H:%M:%S")
    return str(key)


def _last_mark(block: dict, name: str, fmt: str):
    """The set's newest key of ``name``, or None; it came from another box."""
    last = (block.get("last") or {}).get(name)
    wanted = (int, float) if fmt == "epoch" else str
    if last is None or (isinstance(last, wanted) and not isinstance(last, bool)):
        return last
    raise ProofError(f"{iset.STATE}'s last key of {name} is unusable: {last!r}")


def _gamma(set_dir: pathlib.Path, store: pathlib.Path, block: dict,
           tolerance: int) -> tuple[list, list]:
    """``(differences, what was compared)`` of the gamma rows."""
    held = _piece_keys(set_dir / iset.GEX_DIR)
    counted = block.get("rows") or {}
    differences, compared = [], []
    if block.get("skipped"):
        compared.append(f"gamma: prod's last run skipped it ({block['skipped']})")
        if not any(keys for _columns, keys in held.values()):
            differences.append("the set holds no gamma rows: prod skipped them "
                               f"({block['skipped']})")
            return differences, compared
    conn = ig._frozen(store) if store.is_file() else None
    try:
        tables = ig._tables(conn) if conn is not None else {}
        for name, rule in ig.GEX_TABLES.items():
            if rule.kind != "append":
                continue
            columns, keys = held.get(name, ([], set()))
            expected = counted.get(name) or 0
            # The range starts at the pieces' own first key, so a loss there
            # shows only against what prod counted when it exported them.
            short = (f"{name}: prod counted {expected} rows for the set and its "
                     f"pieces hold {len(keys)}"
                     if expected - len(keys) > tolerance else None)
            last = _last_mark(block, name, rule.fmt)
            if not keys or last is None:
                compared.append(f"{name}: no rows in the set to compare")
                differences += [short] if short else []
                continue
            at = columns.index(rule.key)
            low = min(key[at] for key in keys)
            mine = {key for key in keys if key[at] <= last}
            theirs = (_range_keys(tables[name], columns, low, last)
                      if name in tables else set())
            missing, extra = len(theirs - mine), len(mine - theirs)
            span = f"from {_shown(low, rule.fmt)} to {_shown(last, rule.fmt)}"
            compared.append(f"{name}: {rule.key} {span}: backup {len(theirs)}, "
                            f"set {len(mine)}, missing {missing}, extra {extra}")
            if conn is None:
                differences.append(f"{name}: the nightly backup has no gamma store "
                                   f"and the set's pieces hold {len(mine)} rows")
            elif missing > tolerance:
                differences.append(
                    f"{name}: the nightly backup holds {len(theirs)} rows {span} and "
                    f"the set's pieces hold {len(mine)}; {missing} of the backup's "
                    "rows are missing from the set")
            elif short:
                differences.append(short)
    finally:
        if conn is not None:
            conn.close()
    return differences, compared


# --- one set against one generation ----------------------------------------------

def check(set_dir: pathlib.Path, generation: pathlib.Path, *, tolerance_rows: int,
          max_shrink_pct: int | None = None) -> dict:
    """``{differences, compared}``: one sentence each. Raises ``ProofError`` or
    the read's own error when the two cannot be compared."""
    set_dir, generation = pathlib.Path(set_dir), pathlib.Path(generation)
    state = iset.read_state(set_dir)
    if state is None:
        raise ProofError(f"the set's {iset.STATE} is missing or unreadable")
    if max_shrink_pct is None:
        max_shrink_pct = standby_config.sync_settings()["max_shrink_pct"]
    block = state.get("gex")
    differences, compared = _gamma(set_dir, generation / iset.GEX_STORE,
                                   block if isinstance(block, dict) else {},
                                   tolerance_rows)
    snapshots = set_dir / iset.DB_DIR
    stores = sorted(p.relative_to(snapshots).as_posix() for p in snapshots.rglob("*.db"))
    differences += ss.shrink_refusals(generation, snapshots, stores, max_shrink_pct)
    compared.append(f"{len(stores)} small stores compared by size")
    return {"differences": differences, "compared": compared}


def compare(set_dir: pathlib.Path, generation: pathlib.Path, *, tolerance_rows: int,
            max_shrink_pct: int | None = None) -> list[str]:
    """One sentence per difference; ``[]`` when the set agrees with the
    generation."""
    return check(set_dir, generation, tolerance_rows=tolerance_rows,
                 max_shrink_pct=max_shrink_pct)["differences"]


# --- pruning ----------------------------------------------------------------------

def _older_sets(sets_root: pathlib.Path, restored: str) -> list[str]:
    """The accepted sets on a base older than ``restored``, oldest first. A
    symlink is never one."""
    since = ip._stamp(restored)
    if since is None:
        return []
    return [name for name in ip._held(sets_root)
            if ip._stamp(name) < since and not (sets_root / name).is_symlink()]


def _old_archives(standby: pathlib.Path, keep: int) -> list[str]:
    """The takeover's dated archive folders beyond the newest ``keep``, oldest
    first. A symlink is never one."""
    dated = sorted(p.name for p in standby.glob(ia.APPLIED + "*")
                   if ARCHIVE_DAY.fullmatch(p.name.removeprefix(ia.APPLIED))
                   and p.is_dir() and not p.is_symlink())
    return dated[:-keep]


def prune_sets(sets_root: pathlib.Path, restored: str) -> list[str]:
    """Delete every set whose base is older than the generation ``restored``, and
    every archive folder beyond the newest ``keep_sets``; returns their names.
    The caller holds the pull's lock."""
    sets_root = pathlib.Path(sets_root)
    if ip._stamp(restored) is None:
        return []
    keep = standby_config.intraday_settings()["keep_sets"]
    doomed = [sets_root / name for name in _older_sets(sets_root, restored)]
    doomed += [sets_root.parent / name
               for name in _old_archives(sets_root.parent, keep)]
    for folder in doomed:
        shutil.rmtree(folder)
    return [folder.name for folder in doomed]


# --- the night --------------------------------------------------------------------

def _entry(now: dt.datetime, result: str, base=None, detail=(), **more) -> dict:
    return {"result": result, "base": base, "detail": list(detail)[:DETAIL],
            "at": now.isoformat(timespec="seconds"), **more}


def failed(home: pathlib.Path, now: dt.datetime, exc: BaseException, base=None) -> dict:
    """The record of a proof that could not run, which prod's watch reports, with
    its trace in the journal and the count of them carried in ``status.json``.
    A proof that had nothing to do is ``none`` instead, and is not reported."""
    traceback.print_exc(file=sys.stdout)
    before = standby_status.read(home).get(KEY)
    errors = before.get("errors", 0) if isinstance(before, dict) else 0
    return _entry(now, "error", base, [f"{type(exc).__name__}: {exc}"],
                  errors=errors + 1)


def _prove(home, sets_root, generation, now) -> dict:
    """The newest set older than ``generation``: the day it replaces."""
    base = None
    try:
        older = _older_sets(sets_root, generation.name)
        if not older:
            return _entry(now, "none", detail=["no set on an earlier base is held"])
        base = older[-1]
        mode = (iset.read_state(sets_root / base) or {}).get("mode")
        if mode is not None and mode not in PROVED_MODES:
            return _entry(now, "none", base, [f"the set's mode is {mode}"])
        found = check(sets_root / base, generation,
                      tolerance_rows=standby_config.intraday_settings()
                      ["proof_tolerance_rows"])
        return _entry(now, "differs" if found["differences"] else "ok", base,
                      found["differences"], compared=found["compared"])
    except Exception as exc:  # noqa: BLE001 - said in status.json, never raised
        return failed(home, now, exc, base)


def nightly(home: pathlib.Path, generation: pathlib.Path,
            now: dt.datetime) -> dict | None:
    """Prove the day's set against ``generation``, just restored, then prune the
    sets it replaces, both under the pull's lock. Returns ``status.json``'s
    ``intraday_proof``, or None on a box that never pulled a set."""
    home, generation = pathlib.Path(home), pathlib.Path(generation)
    sets_root = home / "standby" / ip.KEY
    if not sets_root.is_dir():
        return None
    try:
        with file_lock.locked(home / "standby" / ip.LOCK) as held:
            if not held:
                entry = _entry(now, "none", detail=[
                    "the sets are in use; nothing was proved or pruned tonight"])
            else:
                entry = _prove(home, sets_root, generation, now)
                try:
                    gone = prune_sets(sets_root, generation.name)
                except OSError as exc:       # the verdict stands; tried next night
                    gone = []
                    print(f"intraday proof: a set was not removed ({exc})")
                if gone:
                    print(f"intraday proof: removed {', '.join(gone)}")
    except Exception as exc:  # noqa: BLE001 - the night's result is not the proof's
        entry = failed(home, now, exc)
    said = "could not run" if entry["result"] == "error" else entry["result"]
    print(f"intraday proof: {said} base={entry['base'] or '-'}")
    for line in (*entry["detail"], *entry.get("compared", ())):
        print(f"intraday proof:   {line}")
    return entry
