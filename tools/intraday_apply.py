"""A takeover's one use of the intraday copy: put the pulled sets
(``tools/intraday_pull.py``) on top of the nightly restore, so the box starts
with today's data.

Oldest base first, and only sets on the checkout's generation or a later one. The
code moves first; when it cannot, nothing is applied, because newer stores under
older code is the one mix this refuses. After that no single failure stops it: a
store that fails its check keeps its nightly copy and is named. The set on disk is
not trusted: every path is checked again here.
Design: docs/plans/2026-12-29-intraday-copy-design.md, section 4.

Whatever happens, no set stays in the live folder after a takeover's apply:
applied ones and the others are moved aside, the others with the reason in
``NOT_APPLIED.txt``. A second takeover must not put a morning's set over stores
the stack has written since; applying one of those is a deliberate act by hand.

``tools/standby_failover.py`` runs it (``takeover`` and ``drill``). By hand it is
for one job: a set a takeover moved aside, or one unpacked from the Drive
archive, onto a checkout just restored from a generation
(docs/dev-prod-environments.md, section 11).

    intraday_apply.py --sets FOLDER --into CHECKOUT            # prints, changes nothing
    intraday_apply.py --sets FOLDER --into CHECKOUT --apply    # does it

``FOLDER`` holds sets in folders named by their base generation. The sets stay
where they are. It replaces the checkout's stores with the set's copies, so on a
checkout the stack has written since, it puts older data over newer.

Exit codes: 0 applied (or would be), everything placed; 1 nothing applied,
something fell back, or there is a gap in what the sets hold; 2 refused, nothing
was tried.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import fnmatch
import os
import pathlib
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from shared import standby_config  # noqa: E402
from tools import backup_local as bl  # noqa: E402
from tools import file_lock  # noqa: E402
from tools import intraday_copy as ic  # noqa: E402
from tools import intraday_gex  # noqa: E402
from tools import intraday_pull as ip  # noqa: E402
from tools import intraday_set as iset  # noqa: E402
from tools import restore_backup as rb  # noqa: E402
from tools import standby_sync as ss  # noqa: E402

LOCK_PAUSE_S = 2                 # between two tries; [intraday] apply_lock_wait_s in all
APPLIED = "intraday.applied-"    # + the date: where a takeover moves the sets
NOT_APPLIED = "NOT_APPLIED.txt"  # in a set moved aside unapplied: why
TEMP = ".intraday"               # a file being placed, beside its name
# Refreshes a set's last run may be before the next set's base without a warning.
# The base is named when its backup STARTS, and refreshes on the old base go on
# until it ends, so on a normal evening the last one is after that time. Before it
# by up to one interval when the backup was quick, and one more for each refresh
# the standby did not pull or prod left out.
GAP_INTERVALS = 3
STATE_TEXT_MAX = 160             # characters of a STATE.json value that are printed
LINE_MAX = 1000                  # and of any line of the report
STORE_LINES_MAX = 50             # stores named as skipped
LARGE_SKIP = "skipped: large, "  # how intraday_copy words a skip that is no fault
VENV_FILES = ("venv-freeze.txt", "venv-pins.txt", ss.PY_VERSION)


class NotApplied(Exception):
    """One file that was not placed or removed, with the reason."""


class MoveFailed(Exception):
    """The code did not move to the set's commit."""


def _nothing() -> dict:
    """A result with nothing applied yet; ``apply`` says what each key holds."""
    return {"applied": [], "skipped": [], "gaps": [], "fell_back": [], "expected": [],
            "code": "unchanged", "current_to": None}


def _clean(text, limit: int = STATE_TEXT_MAX) -> str:
    """``text`` for the operator's terminal: prod's words are not trusted."""
    text = "".join(c if c.isprintable() else " " for c in str(text)[:limit + 1])
    return text if len(text) <= limit else text[:limit] + "..."


# --- which sets ------------------------------------------------------------------

def _sort_sets(sets_root: pathlib.Path, checkout_generation: str | None):
    """``([folders to apply, oldest first], [(base, why not)])``."""
    take, skipped = [], []
    since = ip._stamp(checkout_generation) if checkout_generation else None
    for base in ip._held(sets_root):
        folder = sets_root / base
        state = iset.read_state(folder)
        if state is None or state.get("base") != base or ip._run_at(state) is None:
            skipped.append((base, f"its {iset.STATE} is missing or unusable"))
        elif state.get("mode") != "on":
            skipped.append((base, f"its mode is {_clean(state.get('mode'))}, not on"))
        elif since is not None and ip._stamp(base) < since:
            skipped.append((base, "older than the restored generation "
                                  f"{checkout_generation}"))
        else:
            take.append(folder)
    return take, skipped


def sets_to_apply(sets_root: pathlib.Path,
                  checkout_generation: str | None) -> list[pathlib.Path]:
    """The accepted sets on the checkout's generation or a later one, oldest
    first; all of them when no generation is known."""
    return _sort_sets(pathlib.Path(sets_root), checkout_generation)[0]


def _checkout_generation(generations: pathlib.Path) -> str | None:
    """The newest generation the nightly sync finished restoring."""
    done = [n for n in ip._held(generations) if (generations / n / ss.SYNCED).is_file()]
    return done[-1] if done else None


def _gaps(sets: list[pathlib.Path], generation: str | None) -> list[str]:
    """One line for each span no applied set covers. A set holds what changed since
    ITS base, so a missing or early-stopped set before it leaves a hole."""
    allowed = dt.timedelta(
        minutes=GAP_INTERVALS * standby_config.intraday_settings()["interval_min"])
    lines = []
    end, margin = ip._stamp(generation) if generation else None, dt.timedelta(0)
    for folder in sets:
        base = ip._stamp(folder.name)
        if end is not None and base - end > margin:
            lines.append(f"GAP: nothing is held between {end:%Y-%m-%d %H:%M} and "
                         f"{base:%Y-%m-%d %H:%M} CT; gamma rows and files changed "
                         "in that time are missing")
        end, margin = ip._run_at(iset.read_state(folder)), allowed
    return lines


def _skipped_stores(sets: list[tuple[dict, set]]) -> tuple[list[str], list[str]]:
    """The stores prod's newest applied run did not copy, with the age of the copy
    in use: ``(faults, expected ones)``. ``sets`` is ``[(state, stores placed)]``,
    oldest first."""
    used, why = {}, {}
    for state, placed in sets:
        stores = state.get("stores")
        for rel, entry in (stores.items() if isinstance(stores, dict) else ()):
            if not isinstance(entry, dict):
                continue
            if rel in placed:
                used[rel] = ip._run_at({"run_at": entry.get("at")})
            why.pop(rel, None)
            if str(entry.get("result")).startswith("skipped:"):
                why[rel] = str(entry["result"])
    faults, expected = [], []
    for rel in sorted(why)[:STORE_LINES_MAX]:
        if rel not in used:
            copy = "last night's copy was used"
        elif used[rel] is None:
            copy = "the time of the copy used is unknown"
        else:
            copy = f"the copy used is from {used[rel]:%Y-%m-%d %H:%M} CT"
        if rel in used and why[rel].startswith(LARGE_SKIP):
            expected.append(f"{_clean(rel)}: {copy} (expected: a large store is copied "
                            "only every few refreshes)")
        else:
            reason = _clean(why[rel].removeprefix("skipped:").strip())
            faults.append(f"{_clean(rel)} (prod's last run skipped it: {reason}; {copy})")
    if len(why) > STORE_LINES_MAX:
        faults.append(f"{len(why) - STORE_LINES_MAX} more stores prod's last run skipped")
    return faults, expected


# --- one file --------------------------------------------------------------------

def _canonical(line: str) -> bool:
    """True when ``line`` is spelled as prod writes a path. Any other spelling of
    a protected file would get past a comparison with its name."""
    rel = pathlib.PurePosixPath(line)
    return bool(rel.parts) and str(rel) == line and ".." not in rel.parts and (
        "\\" not in line)


def _target(root: pathlib.Path, inner: pathlib.PurePosixPath) -> pathlib.Path:
    """``root/inner``, or ``NotApplied`` when that could be outside ``root``."""
    # ``root`` itself may be a symlink (a neighbour's folder kept elsewhere): it is
    # followed, as ``standby_sync.restore_neighbours`` does.
    if (not inner.parts or inner.is_absolute() or ".." in inner.parts
            or "\\" in str(inner)):
        raise NotApplied("refused: the path leaves its folder")
    parent = root
    for part in inner.parts[:-1]:
        parent = parent / part
        if parent.is_symlink():
            raise NotApplied(f"refused: {part} is a symlink here")
    return root.joinpath(*inner.parts)


def _drop_sidecars(path: pathlib.Path) -> None:
    for suffix in bl.SQLITE_SIDECARS:
        path.with_name(path.name + suffix).unlink(missing_ok=True)


def _place(src: pathlib.Path, dst: pathlib.Path, mode: int = 0o600) -> None:
    """Replace ``dst`` with a copy of ``src``, whole or not at all. A store is
    checked first, and an old journal beside ``dst`` goes before the new store
    arrives: SQLite would roll it back into it."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    temp = dst.with_name(dst.name + TEMP)
    store = dst.suffix == ".db" or bl._is_sqlite(src)
    try:
        with open(src, "rb") as source, open(ic._create_private(temp), "wb") as copy:
            shutil.copyfileobj(source, copy)
        if store:
            # An empty file passes integrity_check, so the header is asked too.
            verdict = rb.integrity(temp) if bl._is_sqlite(temp) else "not a SQLite store"
            if verdict != "ok":
                raise NotApplied(f"failed its check: {verdict}")
        info = src.stat()
        os.chmod(temp, mode)
        os.utime(temp, ns=(info.st_atime_ns, info.st_mtime_ns))
        if store:
            _drop_sidecars(dst)
        os.replace(temp, dst)
    finally:
        temp.unlink(missing_ok=True)
        if store:
            _drop_sidecars(temp)


def _remove(path: pathlib.Path) -> None:
    if path.is_dir() and not path.is_symlink():
        raise NotApplied("refused: a folder here")
    path.unlink(missing_ok=True)


def _neighbour_target(rel: pathlib.PurePosixPath, home: pathlib.Path,
                      repo: pathlib.Path, specs: list[dict]) -> pathlib.Path:
    """Where ``neighbours/<name>/<kind>/...`` belongs on this box, by the layout
    ``standby_sync.restore_neighbours`` uses, or ``NotApplied``."""
    if not iset.allowed_set_path(rel):
        raise NotApplied("refused: not a path an intraday set holds")
    name, kind, rest = rel.parts[1], rel.parts[2], pathlib.PurePosixPath(*rel.parts[3:])
    spec = next((s for s in specs if s["name"] == name), None)
    if spec is None:
        raise NotApplied("refused: not a neighbour of this box")
    try:
        ss._check_spec(spec, home, repo)
    except ss.SyncError as exc:
        raise NotApplied(f"refused: {exc}") from exc
    if kind == "dir":
        return _target(home / spec["dir"], rest)
    if kind == "files" and rest.as_posix() in spec.get("files", []):
        return _target(home, rest)
    # The kept folder also holds the record of the venv the sync built: only
    # what one of the neighbour's unit patterns names may be written there.
    if (kind == "units" and rest.parts[0] not in VENV_FILES
            and any(fnmatch.fnmatch(rest.parts[0], p) for p in spec.get("units", []))):
        return _target(home / "standby" / "units" / name, rest)
    if kind in VENV_FILES:
        raise NotApplied("its venv changed on prod and is not rebuilt here")
    raise NotApplied("refused: not one of this neighbour's files")


# --- one set ---------------------------------------------------------------------

class _Apply:
    """The apply of one set, adding what went wrong to ``fell_back``."""

    def __init__(self, folder, state, repo, home, specs, init_schema, fell_back, out):
        self.folder, self.state, self.init_schema = folder, state, init_schema
        self.merged = False              # gamma rows went in
        self.placed = set()              # the stores that were replaced
        self.repo, self.home, self.specs = repo, home, specs
        self.fell_back, self.out = fell_back, out

    def note(self, name: str, why) -> None:
        self.fell_back.append(f"{name} ({why})")

    def files(self, top: str) -> list:
        """``[(path, path relative to the set)]`` of the regular files under
        ``top`` that a set may hold. Anything else is named and left."""
        base, found = self.folder / top, []
        if base.is_symlink():
            self.note(top, "refused: a symlink")
            return found
        if not base.is_dir():            # a set holds only the folders it needs
            return found
        for here, dirs, names in os.walk(
                base, onerror=lambda exc: self.note(top, f"unreadable: {exc}")):
            dirs.sort()
            for name in sorted(dirs + names):
                path = pathlib.Path(here) / name
                rel = pathlib.PurePosixPath(path.relative_to(self.folder).as_posix())
                kind = path.lstat().st_mode
                if stat.S_ISDIR(kind):
                    continue
                if stat.S_ISREG(kind) and iset.allowed_set_path(rel):
                    found.append((path, rel))
                else:
                    self.note(str(rel), "refused: not a file an intraday set holds")
        return found

    def mode(self, top: str, inner: pathlib.PurePosixPath) -> int:
        return rb.restored_mode(inner, self.folder / top, self.repo)

    def stores(self) -> None:
        for path, rel in self.files(iset.DB_DIR):
            inner = rel.relative_to(iset.DB_DIR)
            if (inner.suffix != ".db" or str(inner) == iset.GEX_STORE
                    or bl.linkable(inner)):
                self.note(str(rel), "refused: never copied whole")
                continue
            try:
                _place(path, _target(self.repo, inner), self.mode(iset.DB_DIR, inner))
                self.placed.add(str(inner))
            except (NotApplied, OSError) as exc:
                self.fell_back.append(str(inner))
                self.out("  intraday copy: "
                         + _clean(f"{inner}: {exc}", LINE_MAX)
                         + "; its nightly copy stays")

    def plain(self) -> None:
        for path, rel in self.files(iset.FILES_DIR):
            inner = rel.relative_to(iset.FILES_DIR)
            if str(inner) in ss.SKIP_RESTORE:
                continue
            try:
                if inner.suffix == ".db":
                    raise NotApplied("refused: a store among the plain files")
                _place(path, _target(self.repo, inner), self.mode(iset.FILES_DIR, inner))
            except (NotApplied, OSError) as exc:
                self.note(str(inner), exc)

    def deletions(self) -> None:
        try:
            lines = (self.folder / iset.DELETED).read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeError) as exc:
            self.note(iset.DELETED, f"unreadable: {exc}")
            return
        for line in filter(None, lines):
            rel = pathlib.PurePosixPath(line)
            try:
                if not _canonical(line):
                    raise NotApplied("refused: not a path as prod writes it")
                if str(rel) in ss.SKIP_RESTORE:
                    continue
                if rel.parts[:1] == (iset.NEIGHBOURS_DIR,):
                    path = _neighbour_target(rel, self.home, self.repo, self.specs)
                elif ss.allowed_path(rel) and rel.suffix != ".db":
                    path = _target(self.repo, rel)
                else:
                    raise NotApplied("refused: not a file the backup carries")
                _remove(path)
            except (NotApplied, OSError, ValueError) as exc:
                self.note(line, f"not deleted: {exc}")

    def neighbours(self) -> None:
        for path, rel in self.files(iset.NEIGHBOURS_DIR):
            try:
                target = _neighbour_target(rel, self.home, self.repo, self.specs)
                mode = 0o600
                if rel.parts[2] != "files":        # its scripts must still run
                    mode |= path.stat().st_mode & 0o700
                _place(path, target, mode)
            except (NotApplied, OSError) as exc:
                self.note(str(rel), exc)

    def gamma(self) -> None:
        """Merge the gamma pieces."""
        store, gex_dir = self.repo / iset.GEX_STORE, self.folder / iset.GEX_DIR
        block = self.state.get("gex")
        block = block if isinstance(block, dict) else {}
        if block.get("skipped"):
            self.note(iset.GEX_STORE, f"prod's last run skipped it: {_clean(block['skipped'])}")
        named = block.get("pieces") or {}
        if not isinstance(named, (dict, list)) or not all(isinstance(n, str) for n in named):
            self.note(iset.GEX_STORE, f"{iset.STATE}'s piece list is unusable")
            return
        held = {p.name: p for p in gex_dir.iterdir()} if gex_dir.is_dir() else {}
        pieces = {n for n in held if iset.PIECE_RE.fullmatch(n)}
        for name in sorted(set(held) - pieces):
            self.note(f"{iset.GEX_DIR}/{name}", "ignored: not a gamma piece")
        if not pieces and not named:
            return
        try:
            missing = sorted(set(named) - pieces)
            if missing:
                raise NotApplied(f"missing gamma pieces: {', '.join(missing[:5])}")
            odd = sorted(n for n in pieces if not stat.S_ISREG(held[n].lstat().st_mode))
            if gex_dir.is_symlink() or odd:
                raise NotApplied(f"not a regular file: {', '.join(odd) or iset.GEX_DIR}")
            if not store.is_file():
                raise NotApplied("no restored store to merge into")
            intraday_gex.merge(gex_dir, store, init_schema=self.init_schema)
            self.merged = True
        except (NotApplied, intraday_gex.MergeError) as exc:
            self.note(iset.GEX_STORE, exc)
        except Exception as exc:  # noqa: BLE001 - locked, disk full, a bad import
            self.note(iset.GEX_STORE, f"not merged: {type(exc).__name__}: {exc}")


# --- the code --------------------------------------------------------------------

def _head(repo: pathlib.Path, run) -> str:
    p = ss._git(run, repo, "rev-parse", "HEAD")
    return (p.stdout or "").strip() if p.returncode == 0 else ""


def _move_code(commit: str, repo: pathlib.Path, run, out) -> str:
    """Move the checkout to ``commit``. A move that fails part-way goes back:
    the nightly stores stay, so the nightly code must."""
    before = ""
    try:
        before = _head(repo, run)
        if commit and commit == before:
            return "unchanged"
        out(f"  intraday copy: moving the code to {commit[:12]} "
            "(a changed requirements.lock is installed, which takes minutes)")
        ss.move_code(commit, repo, run, local_first=True)
        return f"moved to {commit}"
    except Exception as exc:  # noqa: BLE001 - said by the caller, nothing is applied
        why = str(exc) or type(exc).__name__
    try:
        if not before:
            why += ("; the commit it started from is unknown, so the checkout could NOT be "
                    "put back: the code may now be newer than the stores")
        elif _head(repo, run) != before:
            p = ss._git(run, repo, "checkout", "--detach", before)
            why += (f"; the code is back at {before[:12]}, the venv may hold newer packages"
                    if p.returncode == 0 else
                    f"; the checkout could NOT be put back at {before[:12]}")
    except Exception as exc:  # noqa: BLE001
        why += f"; the checkout's commit is unknown ({exc})"
    raise MoveFailed(why)


# --- the apply -------------------------------------------------------------------

def _move_aside(sets_root: pathlib.Path, now: dt.datetime, result: dict) -> None:
    """Empty the live folder into the dated archive, so no later takeover finds a
    set there. One that was not applied is marked with the reason."""
    reasons = dict(result["skipped"])
    for folder in sorted(p for p in sets_root.iterdir() if p.is_dir()):
        kept = sets_root.parent / f"{APPLIED}{now:%Y-%m-%d}"
        dst, n = kept / folder.name, 1
        while dst.exists():
            n += 1
            dst = kept / f"{folder.name}.{n}"
        try:
            kept.mkdir(parents=True, exist_ok=True)
            ic._rename(folder, dst)
            if folder.name not in result["applied"]:
                why = reasons.get(folder.name, "not an accepted set, or the apply stopped")
                (dst / NOT_APPLIED).write_text(why + "\n", encoding="utf-8")
        except OSError as exc:
            result["fell_back"].append(
                f"{folder.name} (could not be moved aside: {exc}; delete {folder} "
                "before running takeover again)")


def _moved_before(sets_root: pathlib.Path, since: str | None) -> list:
    """``[(base, why)]`` of the sets an earlier takeover moved aside that would
    have been on this checkout's generation or a later one."""
    found = []
    for folder in sorted(sets_root.parent.glob(APPLIED + "*/*")):
        base = folder.name.partition(".")[0]
        if ip._stamp(base) is None or (since and ip._stamp(base) < ip._stamp(since)):
            continue
        try:
            why = "not applied: " + (folder / NOT_APPLIED).read_text(encoding="utf-8").strip()
        except OSError:
            why = "applied then"
        found.append((base, f"moved to {folder.parent.name} by an earlier takeover, {why}"))
    return found


def _apply_all(result, repo, sets_root, generations, home, specs, init_schema,
               run, out, archive, compare_with) -> None:
    if archive:
        ip._finish_swaps(sets_root)      # a pull killed between its two renames
    generation = _checkout_generation(generations)
    sets, result["skipped"] = _sort_sets(sets_root, generation)
    if not sets:
        result["skipped"] += _moved_before(sets_root, generation)
        return
    commit = ip._commit(sets[-1])
    if compare_with is not None:
        if commit != _head(compare_with, run):
            result["code"] = f"would move to {commit or 'an unknown commit'}"
    else:
        try:
            result["code"] = _move_code(commit, repo, run, out)
        except MoveFailed as exc:
            result["code"] = f"move failed: {exc}"
            result["skipped"] += [(s.name, "the code did not move") for s in sets]
            return
    result["gaps"] = _gaps(sets, generation)
    fell_back, merged, done = result["fell_back"], False, []
    for folder in sets:
        state = iset.read_state(folder) or {}
        one = _Apply(folder, state, repo, home, specs, init_schema, fell_back, out)
        for step in (one.stores, one.plain, one.deletions, one.neighbours, one.gamma):
            try:
                step()
            except Exception as exc:  # noqa: BLE001 - the next step still runs
                one.note(f"{folder.name} {step.__name__}",
                         f"stopped part-way: {type(exc).__name__}: {exc}")
        merged |= one.merged
        done.append((state, one.placed))
        result["applied"].append(folder.name)
        result["current_to"] = state.get("run_at")
    late, result["expected"] = _skipped_stores(done)
    fell_back += late
    if merged:
        try:
            verdict = ic._quick_check(repo / iset.GEX_STORE)
        except sqlite3.Error as exc:
            verdict = str(exc)
        if verdict != "ok":
            fell_back.append(f"{iset.GEX_STORE} (DAMAGED after the merge: {verdict}; "
                             f"the nightly copy is under {generations})")


@contextlib.contextmanager
def _sets_held(sets_root: pathlib.Path, out):
    """Yield True while holding the pull's lock, or False when it stayed taken."""
    deadline = time.monotonic() + standby_config.intraday_settings()["apply_lock_wait_s"]
    waiting = False
    while True:
        with file_lock.locked(sets_root.parent / ip.LOCK) as held:
            if held:
                yield True
                return
        if time.monotonic() >= deadline:
            break
        if not waiting:
            out("  intraday copy: waiting for a running pull to finish")
        waiting = True
        time.sleep(LOCK_PAUSE_S)
    yield False


def apply(repo: pathlib.Path, sets_root: pathlib.Path, *, generations: pathlib.Path,
          home: pathlib.Path, init_schema, now: dt.datetime, specs: list[dict] | None = None,
          run=subprocess.run, out=print, archive: bool = True,
          compare_with: pathlib.Path | None = None) -> dict:
    """Apply the held sets over ``repo`` and ``home``. Never raises. Returns
    ``applied`` (bases), ``skipped`` (``(base, why)``), ``gaps`` (a line per span
    no set covers), ``fell_back`` (what kept an older copy or was refused),
    ``expected`` (large stores whose copy is a few refreshes old), ``code`` and
    ``current_to``. With ``archive`` (a takeover) the live folder is empty
    afterwards.

    ``init_schema(conn)`` is called after the code has moved. ``compare_with`` is
    for a drill: the sets' commit is compared with that checkout's and no code
    moves."""
    repo, sets_root, home = map(pathlib.Path, (repo, sets_root, home))
    result = _nothing()
    if not sets_root.is_dir():
        return result
    specs = standby_config.neighbours() if specs is None else specs
    try:
        with _sets_held(sets_root, out) as held:
            try:
                if held:
                    _apply_all(result, repo, sets_root, pathlib.Path(generations), home,
                               specs, init_schema, run, out, archive, compare_with)
                else:
                    result["skipped"] = [(base, "a pull still holds the sets' lock")
                                         for base in ip._held(sets_root)]
            except Exception as exc:  # noqa: BLE001 - a takeover goes on
                result["fell_back"].append(
                    f"the apply stopped: {type(exc).__name__}: {exc}")
            if archive:
                _move_aside(sets_root, now, result)
    except Exception as exc:  # noqa: BLE001 - this is its trace
        result["fell_back"].append(f"the sets' folder: {type(exc).__name__}: {exc}")
    return result


def decline(sets_root: pathlib.Path, why: str, *, now: dt.datetime, out=print) -> dict:
    """Apply nothing, because the operator said so, and still move the sets aside.
    Never raises; returns what ``apply`` does."""
    sets_root = pathlib.Path(sets_root)
    result = _nothing()
    if not sets_root.is_dir():
        return result
    try:
        with _sets_held(sets_root, out):       # held or not: they must not stay
            result["skipped"] = [(base, why) for base in ip._held(sets_root)]
            _move_aside(sets_root, now, result)
    except Exception as exc:  # noqa: BLE001 - this is its trace
        result["fell_back"].append(f"the sets' folder: {type(exc).__name__}: {exc}")
    return result


def report(result: dict, now: dt.datetime, out=print) -> None:
    """What the operator reads: how current the data is, then one ``!!`` line for
    each thing that is not. A gap is said in the first line too."""
    write, gaps = out, result.get("gaps", [])

    def out(line):
        write(_clean(line, LINE_MAX))

    skipped = [f"{base}: {why}" for base, why in result["skipped"]]
    if result["applied"]:
        when = dt.datetime.fromisoformat(result["current_to"])
        out(f"  intraday copy: data is current to {when:%Y-%m-%d %H:%M} CT "
            f"({(now - when).total_seconds() / 60:.0f} minutes ago)"
            + (", BUT WITH A GAP before that: read the !! lines" if gaps else ""))
        for line in gaps:
            out(f"  !! {line}")
        if result["code"] != "unchanged":
            out(f"  intraday copy: code {result['code']}")
        for line in skipped:
            out(f"  intraday copy: skipped {line}")
    else:
        why = (result["code"] if result["code"].startswith("move failed")
               else "; ".join(skipped) or "no set is held here")
        out(f"  intraday copy: none applied ({why})")
    for line in (*result["fell_back"], *result.get("expected", [])):
        out(f"  !! {line}")


# --- the drill -------------------------------------------------------------------

def _touched(folder: pathlib.Path) -> set[str]:
    """The checkout's files one set replaces, removes or merges into."""
    rels = {path.relative_to(folder / top).as_posix()
            for top in (iset.DB_DIR, iset.FILES_DIR)
            for path in (folder / top).rglob("*") if path.is_file()}
    try:
        lines = (folder / iset.DELETED).read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):      # the apply itself names it
        lines = []
    rels.update(filter(_canonical, lines))
    if (folder / iset.GEX_DIR).is_dir():
        rels.add(iset.GEX_STORE)
    return {r for r in rels if ss.allowed_path(pathlib.PurePosixPath(r))}


def rehearse(repo: pathlib.Path, sets_root: pathlib.Path, *, generations: pathlib.Path,
             init_schema, now: dt.datetime, specs: list[dict] | None = None,
             run=subprocess.run, out=print) -> dict:
    """``apply`` against a scratch copy of the files the sets touch, beside the
    sets and removed afterwards. The checkout, the home and the sets stay as they
    are. Never raises."""
    repo, sets_root = pathlib.Path(repo), pathlib.Path(sets_root)
    generations = pathlib.Path(generations)
    result = _nothing()
    if not sets_root.is_dir():
        return result
    scratch = None
    try:
        scratch = pathlib.Path(tempfile.mkdtemp(prefix="intraday.drill-",
                                                dir=sets_root.parent))
        copy, home = scratch / "repo", scratch / "home"
        copy.mkdir()
        home.mkdir()
        for folder in sets_to_apply(sets_root, _checkout_generation(generations)):
            for rel in _touched(folder):
                if (repo / rel).is_file() and not (copy / rel).exists():
                    (copy / rel).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(repo / rel, copy / rel)
        return apply(copy, sets_root, generations=generations, home=home,
                     init_schema=init_schema, now=now, specs=specs, run=run, out=out,
                     archive=False, compare_with=repo)
    except Exception as exc:  # noqa: BLE001 - said in the drill's printout
        result["fell_back"].append(f"the rehearsal stopped: {type(exc).__name__}: {exc}")
        return result
    finally:
        if scratch is not None:
            shutil.rmtree(scratch, ignore_errors=True)


# --- by hand ----------------------------------------------------------------------

def _stack_running(run) -> bool:
    """True unless systemd says the prod stack is down. A box that cannot be
    asked counts as running."""
    target = pathlib.PurePosixPath(ss.PROMOTED_TARGET).name
    try:
        p = run(["systemctl", "--user", "is-active", target],
                capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return True
    return (p.stdout or "").strip() not in ("inactive", "failed")


def _neighbours_running(run) -> list:
    """The neighbour units a takeover starts that are not stopped, as
    ``name (state)``. A box that cannot be asked gets one entry saying so."""
    patterns = [p.replace("@.", "@*.") for spec in standby_config.neighbours()
                for p in spec.get("units", []) if not p.endswith(".d")]
    if not patterns:
        return []
    try:
        p = run(["systemctl", "--user", "list-units", "--all", "--no-legend", "--plain",
                 *patterns], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return ["the neighbour units (systemctl could not be asked)"]
    if p.returncode != 0:
        return ["the neighbour units (systemctl could not be asked)"]
    rows = (line.split() for line in (p.stdout or "").splitlines())
    return [f"{r[0]} ({r[2]})" for r in rows
            if len(r) > 2 and r[2] not in ("inactive", "failed")]


def _no_sets(sets_root: pathlib.Path, out) -> None:
    """Why ``--sets`` holds nothing to apply, and what to do."""
    state = iset.read_state(sets_root)
    base = str((state or {}).get("base") or "")
    if ip._stamp(base) is not None:
        out(f"REFUSED: {sets_root} is one set, not a folder of sets. Move it into a "
            f"folder of its own, named {base}, and give --sets the folder above it.")
        return
    other = sorted(p.name for p in sets_root.iterdir() if p.is_dir())
    out(f"REFUSED: no set in {sets_root}. A set's folder is named by its base, like "
        "prod_2026-12-28_2000." + (f" Folders here: {', '.join(other)}" if other else ""))


def main(argv=None, *, run=subprocess.run, out=print) -> int:
    ap = argparse.ArgumentParser(
        description="Put intraday sets on a restored checkout. Prints what it would "
                    "do; --apply does it.")
    ap.add_argument("--sets", required=True, help="the folder holding the sets' folders")
    ap.add_argument("--into", required=True, help="the checkout to apply them to")
    ap.add_argument("--apply", action="store_true", help="do it; without this, a dry run")
    ap.add_argument("--generation",
                    help="the generation restored into --into (default: the newest the "
                         "standby's sync finished here)")
    ap.add_argument("--home", help="where the neighbour apps are (default: your home)")
    ap.add_argument("--even-if-stack-running", action="store_true",
                    help="go on although the prod stack may be running")
    args = ap.parse_args(argv)

    identity = standby_config.read_identity()
    if ((identity is None or identity.role == "prod")
            and not args.even_if_stack_running):
        running = ["trading-prod.target"] if _stack_running(run) else []
        running += _neighbours_running(run)
        if running:
            out("REFUSED: this box may be prod and its stack may be running, which would "
                f"have files replaced under it: {', '.join(running)}. Stop them first "
                "(systemctl --user stop trading-prod.target, and the neighbour units), "
                "or pass --even-if-stack-running.")
            return 2
    sets_root = pathlib.Path(args.sets).expanduser().resolve()
    into = pathlib.Path(args.into).expanduser().resolve()
    for what, folder in (("--sets", sets_root), ("--into", into)):
        if not folder.is_dir():
            out(f"REFUSED: {what} {folder} is not a folder.")
            return 2
    held = ip._held(sets_root)
    if not held:
        _no_sets(sets_root, out)
        return 2
    generations = pathlib.Path(standby_config.sync_settings()["generations"])
    name = args.generation or _checkout_generation(generations)
    if name is None or ip._stamp(name) is None:
        out("REFUSED: which generation was restored into the checkout is not known. "
            "Name it: --generation prod_YYYY-MM-DD_HHMM")
        return 2

    out(f"intraday apply: checkout {into}, taken to be restored from {name}")
    for base in held:
        try:
            why = (sets_root / base / NOT_APPLIED).read_text(encoding="utf-8").strip()
        except OSError:
            continue
        out(f"  note: {base} was moved aside unapplied: {why}")
    if not args.apply:
        out("DRY RUN: nothing in the checkout changes. Add --apply to do it. "
            "What --apply would print:")
    # Imported here: standby_failover imports this module.
    from tools.standby_failover import _init_gamma_schema
    with tempfile.TemporaryDirectory() as tmp:
        if args.generation:                 # apply asks a folder of synced generations
            generations = pathlib.Path(tmp)
            (generations / name).mkdir()
            (generations / name / ss.SYNCED).write_text(name, encoding="utf-8")
        common = {"generations": generations, "init_schema": _init_gamma_schema,
                  "now": dt.datetime.now(), "run": run, "out": out}
        if args.apply:
            home = pathlib.Path(args.home or pathlib.Path.home()).expanduser()
            result = apply(into, sets_root, home=home, archive=False, **common)
        else:
            result = rehearse(into, sets_root, **common)
    # Given an archive folder itself, apply also finds its sets as "moved there by
    # an earlier takeover": each is already listed with its own reason.
    twice = f"moved to {sets_root.name} by an earlier takeover"
    result["skipped"] = [(base, why) for base, why in result["skipped"]
                         if not why.startswith(twice)]
    report(result, common["now"], out)
    if result["code"].startswith("moved to"):
        out("  !! the code moved. Before starting the stack run "
            ".venv/bin/python -m deploy.systemd.generate_units --install")
    clean = not result["fell_back"] and not result.get("gaps")
    return 0 if result["applied"] and clean else 1


if __name__ == "__main__":
    raise SystemExit(main())
