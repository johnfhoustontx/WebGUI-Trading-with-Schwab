#!/usr/bin/env python
"""Restore one backup generation into a checkout (or a scratch directory).

The other half of ``tools/backup_local.py``. Until 2026-10-03 there was a
backup and no restore: nothing documented how to put a generation back and
nobody had ever tried, so the first restore would also have been the first test
(audit AR-04).

    # 1. If the generation is only offsite, fetch and decrypt it first:
    # (an archive from before 2026-11-11 is .tar.age: drop the zstd step)
    rclone copy gdrive:TradingBackups/prod_2026-11-12_2000.tar.zst.age /tmp/restore/
    age -d -i ~/.config/age/backup-key.txt /tmp/restore/prod_2026-11-12_2000.tar.zst.age \\
        | zstd -dc | tar xf - -C /tmp/restore

    # 2. Look before writing anything:
    .venv/bin/python tools/restore_backup.py /tmp/restore/prod_2026-10-02_2004 \\
        --into /home/administrator/dev --dry-run

    # 3. Restore (the stack must be STOPPED when --into is a live checkout):
    .venv/bin/python tools/restore_backup.py /tmp/restore/prod_2026-10-02_2004 \\
        --into /home/administrator/dev

    # A drill, any time, touching nothing live:
    .venv/bin/python tools/restore_backup.py ~/backups/prod_2026-10-02_2004 \\
        --into /tmp/restore-drill

WHAT IT DOES. Copies every file of the generation to the same relative path
under ``--into``, then runs ``PRAGMA integrity_check`` on every restored
database. A file that already exists is LEFT ALONE and reported unless
``--force`` is given: a restore must never silently replace newer data.

Before a SQLite store is replaced, its ``-wal``, ``-shm`` and ``-journal`` files
are removed: SQLite would apply them to the restored store. So everything that
opens the stores must be stopped, and rows only in a WAL go with it. A store
that cannot be replaced is reported and the run exits 1. When the copy fails (a
full disk) nothing of it has been touched; when a side file cannot be removed,
those removed before it are gone, so the old store may have lost rows held only
in its WAL.

WHAT IT DOES NOT DO. It does not restore Redis. The generation holds an RDB
dump (``redis/db<N>.rdb``), and putting it back means stopping the system
``redis-server`` and replacing its dump file as root - see the runbook. The
stack runs without it: every cache view is rebuilt by its service.

No imports from this repository, on purpose: it has to run on a box whose
checkout is the thing being rebuilt.
"""
from __future__ import annotations

import argparse
import os
import pathlib
import shutil
import sqlite3
import sys

OK_MARKER = "BACKUP_OK"
REDIS_DIR = "redis"
GIT_HEAD = "GIT_HEAD"          # restated from backup_local: no repo imports here
NEIGHBOURS_DIR = "neighbours"
# Restated too: SQLite's working files beside a store.
SQLITE_SIDECARS = ("-wal", "-shm", "-journal")
TEMP = ".restore-tmp.db"    # ignored by git (*.db): a killed run leaves one behind
SITE_DIR = ("deploy", "site")    # the public site: Caddy serves it as another user


def restored_mode(rel: pathlib.PurePosixPath, *roots: pathlib.Path) -> int:
    """The mode of a restored file, by its path relative to the checkout: 0644 in
    the public site's folder, which the web server must read, and owner-only
    everywhere else (credentials and the trading record). A path that could lead
    out of the site, by ``..`` or by a symlink under any of ``roots``, is
    owner-only. ``tools/intraday_apply.py`` uses it too."""
    parts = rel.parts
    if parts[:2] != SITE_DIR or len(parts) < 3 or ".." in parts:
        return 0o600
    for root in roots:
        path = pathlib.Path(root)
        for part in parts:
            path = path / part
            if path.is_symlink():
                return 0o600
    return 0o644


def _is_store(path: pathlib.Path) -> bool:
    """A SQLite store, by its name or its header."""
    if path.suffix == ".db":
        return True
    try:
        with open(path, "rb") as fh:
            return fh.read(16) == b"SQLite format 3\x00"
    except OSError:
        return False


def _is_side_file(path: pathlib.Path) -> bool:
    """A store's working file: never restored."""
    for suffix in SQLITE_SIDECARS:
        if path.name.endswith(suffix):
            return _is_store(path.with_name(path.name[:-len(suffix)]))
    return False


def _replace_store(src: pathlib.Path, dst: pathlib.Path) -> None:
    """Put ``src`` at ``dst``. The new copy is made first, then the old side files
    go, so no interruption leaves the new store beside the old WAL. ``OSError``
    leaves the old store file in place."""
    temp = dst.with_name(dst.name + TEMP)
    try:
        temp.unlink(missing_ok=True)          # a killed run's
        shutil.copy2(src, temp)
        for suffix in SQLITE_SIDECARS:
            dst.with_name(dst.name + suffix).unlink(missing_ok=True)
        os.replace(temp, dst)
    finally:
        temp.unlink(missing_ok=True)


def files_in(generation: pathlib.Path) -> list:
    """Every restorable file of a generation, as paths relative to it. The Redis
    dump, the marker, the commit record and the neighbours' copies are not files
    of the checkout."""
    out = []
    for p in sorted(generation.rglob("*")):
        if not p.is_file() or _is_side_file(p):
            continue
        rel = p.relative_to(generation)
        if rel.parts[0] in (REDIS_DIR, NEIGHBOURS_DIR):
            continue
        if len(rel.parts) == 1 and rel.name in (OK_MARKER, GIT_HEAD):
            continue
        out.append(rel)
    return out


def integrity(path: pathlib.Path) -> str:
    """``ok``, or what is wrong with the database at ``path``."""
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            return con.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            con.close()
    except Exception as exc:  # noqa: BLE001
        return f"unreadable: {exc}"


def restore(generation, into, *, dry_run=False, force=False, out=print,
            allow=None) -> dict:
    """Restore ``generation`` under ``into``. Returns a summary dict:
    ``{"restored": [...], "kept": [...], "bad": [...], "refused": [...],
    "marked_ok": bool}``. ``allow`` (optional) takes the path relative to the
    generation as a ``PurePosixPath``; a file it rejects is listed in
    ``refused`` and never written, dry run or not."""
    generation, into = pathlib.Path(generation), pathlib.Path(into)
    summary = {"restored": [], "kept": [], "bad": [], "refused": [],
               "marked_ok": (generation / OK_MARKER).is_file()}
    if not summary["marked_ok"]:
        out(f"  !  {generation.name} has no {OK_MARKER} marker: the backup run "
            "that made it reported a failure (or predates the marker)")
    sides = sum(1 for p in generation.rglob("*")
                if p.is_file() and _is_side_file(p)
                and p.relative_to(generation).parts[0] not in (REDIS_DIR, NEIGHBOURS_DIR))
    if sides:
        out(f"  --  {sides} database side file(s) in the generation not restored")
    for rel in files_in(generation):
        src, dst = generation / rel, into / rel
        if allow is not None and not allow(pathlib.PurePosixPath(*rel.parts)):
            summary["refused"].append(str(rel))
            out(f"  !!  {rel} (refused: not a known backup path)")
            continue
        if dst.exists() and not force:
            summary["kept"].append(str(rel))
            out(f"  --  {rel} (already there; left alone)")
            continue
        if dry_run:
            summary["restored"].append(str(rel))
            out(f"  would restore  {rel}")
            continue
        # Asked before the copy, which would write through a symlink at ``dst``.
        mode = restored_mode(pathlib.PurePosixPath(*rel.parts), generation, into)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if _is_store(dst) or _is_store(src):
            try:
                _replace_store(src, dst)
            except OSError as exc:
                summary["bad"].append(f"{rel}: not replaced: {exc}")
                out(f"  BAD {rel} (not replaced: {exc})")
                continue
        else:
            shutil.copy2(src, dst)
        try:
            os.chmod(dst, mode)
        except OSError:
            pass
        summary["restored"].append(str(rel))
        if dst.suffix == ".db":
            state = integrity(dst)
            if state != "ok":
                summary["bad"].append(f"{rel}: {state}")
            out(f"  {'ok  ' if state == 'ok' else 'BAD '}{rel}")
        else:
            out(f"  ok  {rel}")
    return summary


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("generation", help="a generation directory, e.g. ~/backups/prod_2026-10-02_2004")
    ap.add_argument("--into", required=True, help="the checkout (or scratch directory) to restore under")
    ap.add_argument("--dry-run", action="store_true", help="list what would be restored; write nothing")
    ap.add_argument("--force", action="store_true", help="replace files that already exist")
    args = ap.parse_args(argv)

    generation = pathlib.Path(args.generation).expanduser()
    if not generation.is_dir():
        print(f"not a generation directory: {generation}", file=sys.stderr)
        return 2
    print(f"restore {generation} -> {args.into}{'  (dry run)' if args.dry_run else ''}")
    s = restore(generation, pathlib.Path(args.into).expanduser(),
                dry_run=args.dry_run, force=args.force)
    verb = "would restore" if args.dry_run else "restored"
    print(f"\n{verb} {len(s['restored'])} file(s); left {len(s['kept'])} existing "
          f"file(s) alone; {len(s['bad'])} database(s) failed: not replaced, or a "
          "bad integrity check")
    for line in s["bad"]:
        print(f"  ! {line}")
    if s["refused"]:
        print(f"{len(s['refused'])} file(s) refused: not a known backup path")
    if (generation / REDIS_DIR).is_dir():
        print(f"Redis was NOT restored. Its dump is {generation / REDIS_DIR}; see "
              "docs/dev-prod-environments.md, \"Restoring from a backup\".")
    return 1 if s["bad"] or s["refused"] else 0


if __name__ == "__main__":
    sys.exit(main())
