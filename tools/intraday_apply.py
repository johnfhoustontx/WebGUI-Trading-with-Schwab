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

Run by ``tools/standby_failover.py`` (``takeover`` and ``drill``), not by hand.
"""
from __future__ import annotations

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
VENV_FILES = ("venv-freeze.txt", "venv-pins.txt", ss.PY_VERSION)


class NotApplied(Exception):
    """One file that was not placed or removed, with the reason."""


class MoveFailed(Exception):
    """The code did not move to the set's commit."""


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
            skipped.append((base, f"its mode is {state.get('mode')}, not on"))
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

    def stores(self) -> None:
        for path, rel in self.files(iset.DB_DIR):
            inner = rel.relative_to(iset.DB_DIR)
            if (inner.suffix != ".db" or str(inner) == iset.GEX_STORE
                    or bl.linkable(inner)):
                self.note(str(rel), "refused: never copied whole")
                continue
            try:
                _place(path, _target(self.repo, inner))
            except (NotApplied, OSError) as exc:
                self.fell_back.append(str(inner))
                self.out(f"  intraday copy: {inner}: {exc}; its nightly copy stays")

    def plain(self) -> None:
        for path, rel in self.files(iset.FILES_DIR):
            inner = rel.relative_to(iset.FILES_DIR)
            if str(inner) in ss.SKIP_RESTORE:
                continue
            try:
                if inner.suffix == ".db":
                    raise NotApplied("refused: a store among the plain files")
                _place(path, _target(self.repo, inner))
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
            self.note(iset.GEX_STORE, f"prod's last run skipped it: {block['skipped']}")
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
    fell_back, merged = result["fell_back"], False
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
        result["applied"].append(folder.name)
        result["current_to"] = state.get("run_at")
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
    ``applied`` (bases), ``skipped`` (``(base, why)``), ``fell_back`` (what kept
    its nightly copy or was refused), ``code`` and ``current_to``. With ``archive``
    (a takeover) the live folder is empty afterwards.

    ``init_schema(conn)`` is called after the code has moved. ``compare_with`` is
    for a drill: the sets' commit is compared with that checkout's and no code
    moves."""
    repo, sets_root, home = map(pathlib.Path, (repo, sets_root, home))
    result = {"applied": [], "skipped": [], "fell_back": [], "code": "unchanged",
              "current_to": None}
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
    result = {"applied": [], "skipped": [], "fell_back": [], "code": "unchanged",
              "current_to": None}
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
    each thing that is not."""
    skipped = [f"{base}: {why}" for base, why in result["skipped"]]
    if result["applied"]:
        when = dt.datetime.fromisoformat(result["current_to"])
        out(f"  intraday copy: data is current to {when:%Y-%m-%d %H:%M} CT "
            f"({(now - when).total_seconds() / 60:.0f} minutes ago)")
        if result["code"] != "unchanged":
            out(f"  intraday copy: code {result['code']}")
        for line in skipped:
            out(f"  intraday copy: skipped {line}")
    else:
        why = (result["code"] if result["code"].startswith("move failed")
               else "; ".join(skipped) or "no set is held here")
        out(f"  intraday copy: none applied ({why})")
    for line in result["fell_back"]:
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
    result = {"applied": [], "skipped": [], "fell_back": [], "code": "unchanged",
              "current_to": None}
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
