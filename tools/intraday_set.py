"""The intraday copy's set: its layout, what belongs in it, and which paths a
pulled copy may contain.

Shared by prod's run, the standby's pull and the takeover's apply. Membership is
the nightly backup's own sweep (``backup_local``) minus named exceptions, so
there is no second list to keep. Design:
docs/plans/2026-12-29-intraday-copy-design.md.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from shared import standby_config  # noqa: E402
from tools import backup_local as bl  # noqa: E402
from tools import standby_sync  # noqa: E402

DIR = "intraday"                 # the rolling folder, under prod's ~/backups
BASE = "BASE"                    # the nightly generation the set sits on top of
GIT_HEAD = bl.GIT_HEAD           # the commit prod runs now
STATE = "STATE.json"             # written LAST
DELETED = "DELETED.txt"          # plain files BASE holds that prod no longer has
DB_DIR = "db"                    # whole snapshots of the small stores
FILES_DIR = "files"              # plain files that differ from BASE's copy
GEX_DIR = "gex"                  # the gamma rows since BASE, in pieces
NEIGHBOURS_DIR = bl.NEIGHBOURS_DIR
GEX_STORE = "options-scanner/gex_history.db"     # copied as a delta, never whole
PARTIAL = standby_sync.PARTIAL

PIECE_RE = re.compile(r"^(live|closed-\d{8}-\d{2}(\.\d+)?)\.db$")


# --- membership ----------------------------------------------------------------

def small_stores(root: pathlib.Path) -> list[pathlib.Path]:
    """The stores snapshotted whole: the nightly backup's, less the archive
    (``linkable``: the nightly generation carries it) and the gamma store."""
    out = []
    for path in bl.db_paths(root):
        rel = path.relative_to(root).as_posix()
        if not bl.linkable(rel) and rel != GEX_STORE:
            out.append(path)
    return out


def plain_files(root: pathlib.Path) -> list[pathlib.Path]:
    """The loose files that exist and the swept data trees, each once, sorted."""
    loose = {root / rel for rel in bl.EXTRA_FILES if (root / rel).is_file()}
    return sorted(loose.union(bl.swept_files(root)))


def changed_since(src: pathlib.Path, base_copy: pathlib.Path) -> bool:
    """True when ``base_copy`` is missing, or its size or modification time
    differs from ``src``'s. A missing ``src`` raises: the caller listed it."""
    now = src.stat()
    try:
        then = base_copy.stat()
    except FileNotFoundError:
        return True
    return now.st_size != then.st_size or now.st_mtime_ns != then.st_mtime_ns


# --- the allow-list ------------------------------------------------------------

def _allowed_neighbour_path(inner: pathlib.PurePosixPath) -> bool:
    """``<name>/...`` under ``neighbours/``, held to what ``backup_neighbour``
    writes. The apply copies this over the home folder, and the nightly path's
    checks run at restore time, not at fetch, so they are made here: a
    configured name, and under ``files/`` only that neighbour's listed files."""
    if len(inner.parts) < 2:
        return False
    name, kind, rest = inner.parts[0], inner.parts[1], inner.parts[2:]
    spec = next((s for s in standby_config.neighbours() if s["name"] == name), None)
    if spec is None:
        return False
    if kind in ("venv-freeze.txt", standby_sync.PY_VERSION):
        return not rest
    if not rest:
        return False
    if kind == "dir":
        return ".venv" not in rest and ".git" not in rest
    if kind == "units":
        return True
    if kind == "files":
        return "/".join(rest) in spec.get("files", [])
    return False


def allowed_set_path(rel: pathlib.PurePosixPath) -> bool:
    """True for a path an intraday set may hold, relative to the set's folder."""
    rel = pathlib.PurePosixPath(rel)
    parts = rel.parts
    # A journal beside a restored store is hot: SQLite rolls the store back.
    if (not parts or rel.is_absolute() or ".." in parts
            or rel.name.endswith(bl.SQLITE_SIDECARS)):
        return False
    if len(parts) == 1:
        return parts[0] in (BASE, GIT_HEAD, STATE, DELETED)
    top, inner = parts[0], pathlib.PurePosixPath(*parts[1:])
    if top in (DB_DIR, FILES_DIR):
        return standby_sync.allowed_path(inner)
    if top == GEX_DIR:
        return len(inner.parts) == 1 and PIECE_RE.fullmatch(inner.name) is not None
    if top == NEIGHBOURS_DIR:
        return _allowed_neighbour_path(inner)
    return False


# --- STATE.json ----------------------------------------------------------------

def read_state(folder: pathlib.Path) -> dict | None:
    """The set's ``STATE.json``, or None when it is absent or unreadable."""
    try:
        raw = json.loads((pathlib.Path(folder) / STATE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return raw if isinstance(raw, dict) else None


def write_state(folder: pathlib.Path, state: dict) -> None:
    """Replace ``STATE.json`` whole: a reader sees the old one or the new one."""
    folder = pathlib.Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    # *.partial: the pull leaves those out, so a killed writer's leftover does
    # not get the whole set refused.
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=STATE + ".", suffix=PARTIAL)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(state, fh, indent=2)
            fh.write("\n")
        os.replace(tmp, folder / STATE)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
