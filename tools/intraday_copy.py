#!/usr/bin/env python
"""Prod's intraday copy: every few minutes, put what changed since the last
nightly generation into one rolling folder, ``~/backups/intraday/``, which the
standby pulls with the read-only key it already has.

The small stores are whole snapshots, the plain files and the neighbours are only
what differs from the base, and the gamma store is its new rows in pieces
(``tools/intraday_gex.py``). ``STATE.json`` is written last. A new nightly
generation starts a new set, built beside the old one and swapped in whole.
Every source is read only, and no application lock is taken.
Design: docs/plans/2026-12-29-intraday-copy-design.md, section 1.

    .venv/bin/python tools/intraday_copy.py

Exit codes (a non-zero exit fires the failure push):
  0  the set was written, or there was nothing to do
  1  the run has failures (they are in STATE.json and printed)
"""
from __future__ import annotations

import contextlib
import datetime as dt
import filecmp
import io
import os
import pathlib
import shutil
import sqlite3
import subprocess
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import repo_paths  # noqa: E402
from shared import standby_config  # noqa: E402
from tools import backup_local as bl  # noqa: E402
from tools import file_lock  # noqa: E402
from tools import intraday_gex  # noqa: E402
from tools import intraday_set as iset  # noqa: E402
from tools import standby_sync  # noqa: E402

LOCK = "intraday.lock"
NEXT = "intraday.next"          # a new base's set, until it is swapped in
PREV = "intraday.prev"          # the set it replaces, for the moment of the swap
SCRATCH = "intraday.scratch"    # neighbours and GIT_HEAD, before they enter a set
PARTIAL = iset.PARTIAL
UNITS = pathlib.Path(".config", "systemd", "user")
MB = 1024 * 1024
GB = 1024 ** 3


class SnapshotError(Exception):
    """A snapshot that is not to be used."""


class StoreTimeout(SnapshotError):
    """A store that could not be copied within its time."""


# --- one store -----------------------------------------------------------------

def _quick_check(path: pathlib.Path) -> str:
    """``ok`` or what SQLite says is wrong. ``immutable``: a finished copy gains
    no -wal or -shm from being read."""
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro&immutable=1", uri=True)
    try:
        return "; ".join(r[0] for r in conn.execute("PRAGMA quick_check").fetchmany(3))
    finally:
        conn.close()


def _create_private(path: pathlib.Path) -> int:
    """A new file only its owner can read, from the first byte; an open handle."""
    path.unlink(missing_ok=True)
    return os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)


def snapshot_store(src: pathlib.Path, dst: pathlib.Path, *, pages: int,
                   sleep_ms: int, timeout_s: int) -> int:
    """Online backup of ``src`` over ``dst``; returns the bytes. ``dst`` is
    replaced only by a complete copy that passed ``quick_check``; on any failure
    the previous one is untouched."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    partial = dst.with_name(dst.name + PARTIAL)
    os.close(_create_private(partial))         # sqlite opens the empty file
    deadline = time.monotonic() + timeout_s
    nap = sleep_ms / 1000

    def progress(_status, remaining, _total):
        if time.monotonic() > deadline:
            raise StoreTimeout(f"not copied within {timeout_s} s")
        # backup()'s own sleep runs only when the source is busy; this is the
        # pause between steps that leaves the disk to the services.
        if remaining and nap:
            time.sleep(nap)

    try:
        source = sqlite3.connect(f"file:{src.as_posix()}?mode=ro", uri=True,
                                 timeout=max(timeout_s, 0))
        try:
            copy = sqlite3.connect(partial)
            try:
                copy.execute("PRAGMA journal_mode=MEMORY")  # no -journal beside it
                source.backup(copy, pages=pages, progress=progress, sleep=nap)
            finally:
                copy.close()
        finally:
            source.close()
        verdict = _quick_check(partial)
        if verdict != "ok":
            raise SnapshotError(f"quick_check: {verdict}")
        size = partial.stat().st_size
        os.replace(partial, dst)
    finally:
        partial.unlink(missing_ok=True)
    return size


def _signature(path: pathlib.Path) -> list[int]:
    """What shows a store was written: its size and time, and its write-ahead
    log's. The log's time counts too: after a checkpoint SQLite writes over the
    log from the start, so both sizes can stay as they were."""
    main = path.stat()
    try:
        wal = path.with_name(path.name + "-wal").stat()
    except FileNotFoundError:
        wal = None
    if wal is None or not wal.st_size:
        return [main.st_size, main.st_mtime_ns, 0, 0]
    return [main.st_size, main.st_mtime_ns, wal.st_size, wal.st_mtime_ns]


# --- the base ------------------------------------------------------------------

def pick_base(backups: pathlib.Path,
              standby_generations: pathlib.Path) -> pathlib.Path | None:
    """The newest generation by its date, of this box's clean ones and the ones
    it synced as a standby; its own when both hold it; None when neither does."""
    found = []
    for folder, marker in ((backups, bl.OK_MARKER),
                           (standby_generations, standby_sync.SYNCED)):
        if folder.is_dir():
            for path in folder.iterdir():
                m = standby_sync.GEN_RE.match(path.name)
                if m and (path / marker).is_file():
                    found.append((m.group(2, 3), path))
    return max(found, key=lambda f: f[0])[1] if found else None


def _rename(src: pathlib.Path, dst: pathlib.Path) -> None:
    """``src.rename(dst)``. Windows refuses it for a moment while a scanner has
    a file in a just-written folder open, so it is tried again."""
    for _ in range(20):
        try:
            src.rename(dst)
            return
        except PermissionError:
            time.sleep(0.1)
    src.rename(dst)


# --- writing into a set --------------------------------------------------------

class _Run:
    """One run's set folder and what it has to report."""

    def __init__(self, folder: pathlib.Path, out):
        self.folder, self.out = folder, out
        self.failures: list[str] = []
        self.refused = 0

    def allowed(self, rel: str) -> bool:
        """A path the standby would refuse is never written: one of them would
        have it refuse the whole set."""
        if iset.allowed_set_path(pathlib.PurePosixPath(rel)):
            return True
        self.refused += 1
        return False

    def place(self, src: pathlib.Path, rel: str, *, mtime_ns: int,
              mode: int = 0o600) -> None:
        """Copy ``src`` to the set's ``rel``, readable by its owner only, whole or
        not at all, carrying the time it had when it was compared."""
        dst = self.folder / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        partial = dst.with_name(dst.name + PARTIAL)
        try:
            with open(src, "rb") as source, open(_create_private(partial), "wb") as copy:
                shutil.copyfileobj(source, copy)
            os.chmod(partial, mode)
            os.utime(partial, ns=(mtime_ns, mtime_ns))
            os.replace(partial, dst)
        finally:
            partial.unlink(missing_ok=True)

    def write_text(self, rel: str, text: str) -> None:
        dst = self.folder / rel
        partial = dst.with_name(dst.name + PARTIAL)
        partial.write_text(text, encoding="utf-8", newline="\n")
        os.replace(partial, dst)

    def sweep(self, top: str, kept: set) -> None:
        """Remove every file under the set's ``top`` that ``kept`` does not name."""
        base = self.folder / top
        if not base.is_dir():
            return
        for path in base.rglob("*"):
            if path.is_file() and path.relative_to(self.folder).as_posix() not in kept:
                path.unlink()


def _copy_stores(run: _Run, repo: pathlib.Path, prior: dict, run_no: int,
                 now: dt.datetime, settings: dict) -> dict:
    entries, kept = {}, set()
    for src in iset.small_stores(repo):
        rel = src.relative_to(repo).as_posix()
        target = f"{iset.DB_DIR}/{rel}"
        if not run.allowed(target):
            continue
        kept.add(target)
        dst = run.folder / target
        entry = dict(prior.get(rel) or {"bytes": 0, "at": None, "src": None, "skips": 0})
        entries[rel] = entry
        try:
            signature = _signature(src)
            have = dst.is_file()
            if have and entry["src"] == signature:
                entry.update(result="unchanged", skips=0)
                continue
            large = signature[0] > settings["large_store_mb"] * MB
            every = settings["large_every_n_runs"]
            if large and have and not entry["skips"] and run_no % every:
                entry["result"] = f"skipped: large, taken every {every} runs"
                continue
            size = snapshot_store(src, dst, pages=settings["backup_pages"],
                                  sleep_ms=settings["backup_sleep_ms"],
                                  timeout_s=settings["store_timeout_s"])
        except (OSError, sqlite3.Error, SnapshotError) as exc:
            entry.update(result=f"skipped: {exc}", skips=entry["skips"] + 1)
            run.out(f"intraday copy: skipped {rel}: {exc}")
            if entry["skips"] >= settings["max_consecutive_skips"]:
                run.failures.append(f"{rel}: not copied {entry['skips']} runs "
                                    f"running: {exc}")
            continue
        entry.update(bytes=size, at=now.isoformat(timespec="seconds"),
                     src=signature, result="ok", skips=0)
    run.sweep(iset.DB_DIR, kept)
    return entries


def _copy_files(run: _Run, repo: pathlib.Path, base: pathlib.Path) -> int:
    """The plain files that differ from the base's copy; returns how many the set
    holds."""
    kept = set()
    for src in iset.plain_files(repo):
        rel = src.relative_to(repo).as_posix()
        target = f"{iset.FILES_DIR}/{rel}"
        if not run.allowed(target):
            continue
        try:
            mtime = src.stat().st_mtime_ns
            if not iset.changed_since(src, base / rel):
                continue
            dst = run.folder / target
            if iset.changed_since(src, dst):
                run.place(src, target, mtime_ns=mtime)
        except FileNotFoundError:
            continue        # gone since it was listed: services write then rename
        except OSError as exc:
            run.failures.append(f"{rel}: {exc}")
            run.out(f"intraday copy: could not copy {rel}: {exc}")
        kept.add(target)
    run.sweep(iset.FILES_DIR, kept)
    return sum(1 for rel in kept if (run.folder / rel).is_file())


def _write_deleted(run: _Run, repo: pathlib.Path, base: pathlib.Path,
                   gone: list[str]) -> int:
    """``DELETED.txt``: the base's plain files the checkout no longer has, after
    the neighbours' ``gone``. A checkout store is never named."""
    gone = list(gone)
    for path in base.rglob("*"):
        rel = pathlib.PurePosixPath(path.relative_to(base).as_posix())
        if (rel.suffix != ".db" and standby_sync.allowed_path(rel)
                and not rel.name.endswith(bl.SQLITE_SIDECARS)
                and path.is_file() and not (repo / rel).is_file()):
            gone.append(rel.as_posix())
    run.write_text(iset.DELETED, "".join(f"{rel}\n" for rel in sorted(gone)))
    return len(gone)


def _unchanged(src: pathlib.Path, copy: pathlib.Path) -> bool:
    """True when ``copy`` already holds ``src``: by size and time, and for a store
    by the write time its copy carries, its log's included."""
    try:
        then = copy.stat().st_mtime_ns
    except FileNotFoundError:
        return False
    stamp = bl.store_stamp(src)
    if stamp == src.stat().st_mtime_ns and not iset.changed_since(src, copy):
        return True
    return then == stamp and bl._is_sqlite(src)


def _same_content(a: pathlib.Path, b: pathlib.Path) -> bool:
    return b.is_file() and filecmp.cmp(a, b, shallow=False)


def _missing_roots(spec: dict, base: pathlib.Path,
                   home: pathlib.Path) -> list[str]:
    """The folders the base copied this neighbour from that are not there now:
    moved or being reinstalled, not emptied."""
    top = base / iset.NEIGHBOURS_DIR / spec["name"]
    return [f"the {what} {root} is missing" for what, held, root in (
        ("folder", top, home / spec["dir"]),
        ("units folder", top / "units", home / UNITS))
        if held.is_dir() and not root.is_dir()]


def _neighbour_gone(spec: dict, base: pathlib.Path,
                    home: pathlib.Path) -> list[str]:
    """The base's files of one neighbour that are no longer where they came from."""
    top = base / iset.NEIGHBOURS_DIR / spec["name"]
    roots = {"dir": home / spec["dir"], "files": home, "units": home / UNITS}
    gone = []
    for kind, root in roots.items():
        for path in (top / kind).rglob("*"):
            rel = path.relative_to(base).as_posix()
            # Asked of the allow-list itself: a file that is merely gone was
            # never refused a copy.
            if (path.is_file() and not (root / path.relative_to(top / kind)).is_file()
                    and iset.allowed_set_path(pathlib.PurePosixPath(rel))):
                gone.append(rel)
    return gone


def _copy_neighbours(run: _Run, base: pathlib.Path, home: pathlib.Path,
                     scratch: pathlib.Path, command) -> list[str]:
    """Each neighbour's files that differ from the base's copy; returns the base's
    files that are gone. A file is compared where it is, so one that did not
    change is never read for copying."""
    kept, gone = set(), []
    scratch.mkdir(mode=0o700, parents=True, exist_ok=True)    # holds secrets
    for spec in standby_config.neighbours():
        name = f"{iset.NEIGHBOURS_DIR}/{spec['name']}"
        work = scratch / spec["name"]
        sources = {}

        def wanted(src, rel):
            try:
                if not run.allowed(rel) or _unchanged(src, base / rel):
                    return False
                kept.add(rel)
                if _unchanged(src, run.folder / rel):
                    return False
            except FileNotFoundError:
                return False
            sources[rel] = src
            return True

        try:
            with contextlib.redirect_stdout(io.StringIO()):     # a line per run
                failures = bl.backup_neighbour(spec, home, work, run=command,
                                               wanted=wanted)
            for src in sorted(p for p in work.rglob("*") if p.is_file()):
                rel = src.relative_to(work).as_posix()
                if rel not in sources:      # written by the tool: the venv's list
                    if not run.allowed(rel) or _same_content(src, base / rel):
                        continue
                    kept.add(rel)
                    if _same_content(src, run.folder / rel):
                        continue
                info = src.stat()
                run.place(src, rel, mtime_ns=info.st_mtime_ns,
                          mode=(info.st_mode & 0o700) | 0o600)
            # Gone between being chosen and being copied: no copy to keep.
            kept.difference_update(r for r, s in sources.items() if not s.exists())
            missing = _missing_roots(spec, base, home)
            if missing:
                failures += [f"{spec['name']}: {why}; its copy is kept and nothing "
                             "is listed as gone" for why in missing]
            else:
                gone.extend(_neighbour_gone(spec, base, home))
        except Exception as exc:  # noqa: BLE001 - one neighbour, not the run
            failures = [f"{spec['name']}: {exc}"]
        if failures:
            run.failures.extend(failures)
            for line in failures:
                run.out(f"intraday copy: neighbour {line}")
            # What could not be read now keeps the copy the set already has.
            kept.update(p.relative_to(run.folder).as_posix()
                        for p in (run.folder / name).rglob("*") if p.is_file())
        shutil.rmtree(work, ignore_errors=True)
    run.sweep(iset.NEIGHBOURS_DIR, kept)
    return gone


def _copy_gamma(run: _Run, repo: pathlib.Path, base: pathlib.Path,
                prior: dict | None, now: dt.datetime, settings: dict) -> dict:
    """``STATE.json``'s ``gex`` block: the export's, or why there is none."""
    store = repo / iset.GEX_STORE
    names = {}

    def skipped(why, *, counts=True):
        # The pieces stay in the folder, so their list stays beside the reason.
        block = {k: v for k, v in (prior or {}).items()
                 if k in ("pieces", "last", "rows")}
        block.update(skipped=why, **names)
        run.out(f"intraday copy: gamma skipped: {why}")
        if counts:
            block["skips"] = (prior or {}).get("skips", 0) + 1
            if block["skips"] >= settings["max_consecutive_skips"]:
                run.failures.append(f"{iset.GEX_STORE}: not copied {block['skips']} "
                                    f"runs running: {why}")
        return block

    if not store.is_file():
        return skipped("no gamma store")
    try:
        conn = sqlite3.connect(f"file:{store.as_posix()}?mode=ro", uri=True)
        try:
            unnamed = intraday_gex.unnamed_tables(conn)
            present = {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'")}
        finally:
            conn.close()
        missing = sorted(set(intraday_gex.GEX_TABLES) - present)
        names = {"unnamed_tables": unnamed, "missing_tables": missing}
        for what, tables in (("no rule copies", unnamed), ("the store lacks", missing)):
            if tables:
                run.out(f"intraday copy: WARNING gamma tables {what}: "
                        f"{', '.join(tables)}")
        if unnamed:
            run.failures.append(f"{iset.GEX_STORE}: no rule copies the table(s) "
                                f"{', '.join(unnamed)}")
            return skipped("unnamed tables", counts=False)
        block = intraday_gex.export(
            store, run.folder / iset.GEX_DIR,
            marks=intraday_gex.base_marks(base / iset.GEX_STORE), now=now,
            recheck_min=settings["rederive_window_min"], prior=prior)
    except (intraday_gex.GexBusy, sqlite3.Error) as exc:
        return skipped(str(exc))
    return {**block, "unnamed_tables": unnamed}


def _build(run: _Run, *, repo, base, previous: dict, now, settings, home,
           scratch, command) -> dict:
    """Write one set into ``run.folder`` and return its state, ``STATE.json``
    last."""
    started = time.monotonic()
    run.folder.mkdir(parents=True, exist_ok=True)
    for stale in run.folder.rglob("*" + PARTIAL + "*"):     # a killed run's
        stale.unlink()
    run_no = previous.get("run_no", 0) + 1

    stores = _copy_stores(run, repo, previous.get("stores", {}), run_no, now, settings)
    files = _copy_files(run, repo, base)
    gone = _copy_neighbours(run, base, home, scratch, command)
    deleted = _write_deleted(run, repo, base, gone)
    gex = _copy_gamma(run, repo, base, previous.get("gex"), now, settings)

    scratch.mkdir(parents=True, exist_ok=True)
    with contextlib.redirect_stdout(io.StringIO()):
        sha = bl.write_git_head(scratch, repo, run=command)
    if sha is None:
        run.failures.append(f"{iset.GIT_HEAD}: git rev-parse HEAD failed")
    else:
        os.replace(scratch / iset.GIT_HEAD, run.folder / iset.GIT_HEAD)
    run.write_text(iset.BASE, base.name + "\n")
    if run.refused:
        run.out(f"intraday copy: {run.refused} path(s) refused, not copied")

    state = {
        "mode": settings["mode"], "base": base.name, "git_head": sha,
        "run_at": now.isoformat(timespec="seconds"),
        "run_seconds": round(time.monotonic() - started, 1), "run_no": run_no,
        "stores": stores, "files": files, "deleted": deleted, "gex": gex,
        "refused": run.refused, "failures": run.failures,
    }
    iset.write_state(run.folder, state)
    return state


# --- the run -------------------------------------------------------------------

def _existing(path: pathlib.Path) -> pathlib.Path:
    """``path``, or its nearest folder that exists (to ask for free space)."""
    return next(p for p in (path, *path.parents) if p.exists())


def run(now: dt.datetime, *, identity, repo: pathlib.Path, backups: pathlib.Path,
        settings: dict, standby_generations: pathlib.Path,
        home: pathlib.Path | None = None, command=subprocess.run,
        free_gb=shutil.disk_usage, out=print) -> dict:
    """One run; returns the state it wrote. A run that writes nothing returns
    ``mode``, ``failures`` and, when that is not a failure, ``skipped``."""
    mode = settings["mode"]

    def nothing(why):
        return {"mode": mode, "skipped": why, "failures": []}

    if identity is None or identity.role != "prod":
        return nothing("not the prod box")
    if mode == "off":
        return nothing("off")
    backups = pathlib.Path(backups)
    free = free_gb(_existing(backups)).free
    if free < settings["min_free_gb"] * GB:
        line = (f"disk: {free / GB:.1f} GiB free, under the "
                f"{settings['min_free_gb']} GiB the copy needs; nothing written")
        return {"mode": mode, "failures": [line]}
    home = pathlib.Path(home) if home is not None else pathlib.Path.home()

    with file_lock.locked(backups / LOCK) as held:
        if not held:
            out("intraday copy: previous run still going")
            return nothing("previous run still going")
        live, fresh, prev, scratch = (backups / n for n in
                                      (iset.DIR, NEXT, PREV, SCRATCH))
        if not live.exists() and prev.exists():     # a run died mid swap
            _rename(prev, live)
        for leftover in (fresh, prev, scratch):
            if leftover.exists():
                shutil.rmtree(leftover)
        base = pick_base(backups, pathlib.Path(standby_generations))
        if base is None:
            out("intraday copy: no generation to sit on")
            return nothing("no generation to sit on")
        try:
            on = (live / iset.BASE).read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            on = None
        same = on == base.name
        this = _Run(live if same else fresh, out)
        state = _build(this, repo=pathlib.Path(repo), base=base,
                       previous=(iset.read_state(live) or {}) if same else {},
                       now=now, settings=settings, home=home, scratch=scratch,
                       command=command)
        if not same:
            if live.exists():
                _rename(live, prev)
            _rename(fresh, live)
        for leftover in (prev, scratch):
            shutil.rmtree(leftover, ignore_errors=True)
    return state


def main() -> int:
    state = run(dt.datetime.now(), identity=standby_config.read_identity(),
                repo=repo_paths.REPO_ROOT, backups=pathlib.Path.home() / "backups",
                settings=standby_config.intraday_settings(),
                standby_generations=standby_config.sync_settings()["generations"])
    if "stores" in state:
        stores = state["stores"].values()
        changed = sum(1 for s in stores if s["result"] == "ok")
        rows = sum(state["gex"].get("rows", {}).values())
        verdict = "FAILED" if state["failures"] else "ok"
        print(f"intraday copy: {verdict} base={state['base']} "
              f"stores={changed}/{len(stores)} gex_rows={rows} "
              f"{state['run_seconds']}s")
    for line in state["failures"]:
        print(f"intraday copy: failure: {line}")
    return 1 if state["failures"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
