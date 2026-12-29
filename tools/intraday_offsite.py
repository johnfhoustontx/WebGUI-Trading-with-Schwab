#!/usr/bin/env python
"""Prod's hourly Drive copy of the intraday set, so the day's data survives the
loss of both servers.

``~/backups/intraday/`` (``tools/intraday_copy.py``) is packed into ONE
encrypted archive with the nightly backup's own helpers and key, and uploaded to
a Drive folder of its own, under one undated name that each upload replaces. The
nightly's rotation therefore neither counts nor deletes it.

Packing holds the set's lock, so a refresh cannot change the set part way
through; the lock is released before the upload. The archive is uploaded beside
the old one as ``NEW_NAME`` and verified, and only then is the old one deleted
and the new one renamed. A reader during the upload gets the old complete file.
Between the delete and the rename (two calls) ``NAME`` is absent and
``NEW_NAME`` holds the complete, verified copy; it also does after a run that
stopped there, until the next one.

What happened is in ``~/backups/intraday.offsite.json``, beside the set and
never inside it (the standby would refuse the set). Only the prod box does
anything, and only ``[intraday] mode = "on"`` uploads. ``measure`` packs and
encrypts the same way, records the size and the seconds, and uploads nothing.
Design: docs/plans/2026-12-29-intraday-copy-design.md, section 6.

    .venv/bin/python tools/intraday_offsite.py

Exit codes (a non-zero exit fires the failure push):
  0  uploaded or measured, or there was nothing to do
  1  it failed: the reason is printed and recorded
"""
from __future__ import annotations

import contextlib
import datetime as dt
import json
import os
import pathlib
import shutil
import subprocess
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from shared import standby_config  # noqa: E402
from tools import backup_local as bl  # noqa: E402
from tools import file_lock  # noqa: E402
from tools import intraday_set as iset  # noqa: E402

REMOTE_DIR = bl.RCLONE_REMOTE + "/intraday"
NAME = "intraday.tar.zst.age"
NEW_NAME = "intraday.new.tar.zst.age"   # the upload, until it replaces NAME
RECORD = "intraday.offsite.json"        # beside the set, never inside it
LOCK = "intraday.offsite.lock"          # one Drive copy at a time
SET_LOCK = "intraday.lock"              # intraday_copy.LOCK, pinned by a test
PACK = "intraday.pack"                  # the linked set and its archive
LOCK_POLL_S = 5
MB = 1024 * 1024


@contextlib.contextmanager
def _set_lock(path: pathlib.Path, wait_s: int, sleep):
    """The set's lock, tried again every ``LOCK_POLL_S`` for ``wait_s``; yields
    False when a refresh still holds it then."""
    waited = 0
    while True:
        with file_lock.locked(path) as held:
            if held or waited >= wait_s:
                yield held
                return
        sleep(LOCK_POLL_S)
        waited += LOCK_POLL_S


def _stage(folder: pathlib.Path, into: pathlib.Path) -> int:
    """Hard-link into ``into`` the set's files that belong in a set; returns how
    many were left out."""
    left_out = 0
    for src in sorted(folder.rglob("*")):
        if not src.is_file():
            continue
        rel = pathlib.PurePosixPath(src.relative_to(folder).as_posix())
        if rel.name.endswith(iset.PARTIAL) or not iset.allowed_set_path(rel):
            left_out += 1
            continue
        dst = into / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.link(src, dst)
        except OSError:
            shutil.copy2(src, dst)
    return left_out


def _replace_remote(run_cmd) -> tuple[bool, str]:
    """Put the verified ``NEW_NAME`` in ``NAME``'s place. Drive keeps two files
    of one name, so nothing is renamed until the old one is seen to be gone."""
    old, new = f"{REMOTE_DIR}/{NAME}", f"{REMOTE_DIR}/{NEW_NAME}"

    def rclone(*args):
        return run_cmd(["rclone", *args], capture_output=True, text=True,
                       timeout=300)

    # Past the trash, which counts against the quota. It fails when there is no
    # old file, so the listing, not its exit code, says whether it went.
    rclone("deletefile", "--drive-use-trash=false", old)
    listing = rclone("lsf", REMOTE_DIR + "/")
    if listing.returncode != 0 or NAME in listing.stdout.splitlines():
        return False, (f"the old {NAME} could not be deleted; the new copy is "
                       f"left as {NEW_NAME}")
    moved = rclone("moveto", new, old)
    if moved.returncode != 0:
        return False, (f"the new copy is left as {NEW_NAME}, not renamed: "
                       f"{(moved.stderr or '').strip()[:200]}")
    return True, "replaced"


def _read_record(path: pathlib.Path) -> dict:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _write_record(path: pathlib.Path, record: dict) -> None:
    partial = path.with_name(path.name + iset.PARTIAL)
    partial.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8",
                       newline="\n")
    os.replace(partial, path)


def run(now: dt.datetime, *, identity, backups: pathlib.Path, settings: dict,
        run_cmd=subprocess.run, out=print,
        age_identity: pathlib.Path | None = None,
        sleep=time.sleep) -> tuple[bool, str]:
    """One Drive copy. Returns ``(ok, what happened)``; a skip is ok."""
    if identity is None or identity.role != "prod":
        return True, "not the prod box"
    mode = settings["mode"]
    if mode not in ("measure", "on"):
        return True, f"mode {mode}: nothing is packed or uploaded"
    if not settings["offsite_every_min"]:
        return True, "the Drive copy is turned off"
    backups = pathlib.Path(backups)

    with file_lock.locked(backups / LOCK) as alone:
        if not alone:
            return True, "another Drive copy is still running"
        started = time.monotonic()
        last = _read_record(backups / RECORD)
        record = {"at": now.isoformat(timespec="seconds"), "bytes": None,
                  "run_at": None,
                  "uploaded_at": last.get("uploaded_at"),
                  "uploaded_run_at": last.get("uploaded_run_at")}

        def done(ok, result, detail):
            record.update(result=result, detail=detail,
                          seconds=round(time.monotonic() - started, 1))
            _write_record(backups / RECORD, record)
            return ok, detail

        pack = backups / PACK
        try:
            with _set_lock(backups / SET_LOCK, settings["offsite_lock_wait_s"],
                           sleep) as held:
                if not held:
                    return done(True, "busy", "a refresh still holds the set; "
                                              "left for the next run")
                folder = backups / iset.DIR
                run_at = (iset.read_state(folder) or {}).get("run_at")
                record["run_at"] = run_at
                if not run_at:
                    return done(True, "no set", "no set to copy yet")
                if run_at == record["uploaded_run_at"]:
                    return done(True, "unchanged",
                                "the set has not changed since the last upload")
                recipient = bl.age_recipient(age_identity or bl.AGE_IDENTITY)
                if not recipient:
                    return done(False, "failed", "no age recipient: nothing is "
                                                 "uploaded unencrypted")
                shutil.rmtree(pack, ignore_errors=True)    # a killed run's
                pack.mkdir(mode=0o700)
                left_out = _stage(folder, pack / iset.DIR)
                if left_out:
                    out(f"intraday offsite: {left_out} file(s) left out")
                archive = pack / NEW_NAME
                ok, detail = bl.encrypt_generation(pack / iset.DIR, archive,
                                                   recipient, run=run_cmd)
            if not ok:
                return done(False, "failed", f"not packed: {detail}")
            size = record["bytes"] = archive.stat().st_size
            limit = settings["offsite_max_mb"]
            if size > limit * MB:
                return done(False, "failed", f"{size / MB:.0f} MB over the limit "
                                             f"of {limit} MB; not uploaded")
            if mode == "measure":
                return done(True, "measured", f"measured {size / MB:.0f} MB, "
                                              f"not uploaded, the set of {run_at}")
            ok, detail = bl.upload(archive, remote=REMOTE_DIR, run=run_cmd)
            if ok:
                # Whatever happens next, NAME may no longer hold that set.
                record["uploaded_run_at"] = None
                ok, detail = _replace_remote(run_cmd)
            if not ok:
                return done(False, "failed", f"not uploaded: {detail}")
            record.update(uploaded_at=record["at"], uploaded_run_at=run_at)
            return done(True, "uploaded", f"uploaded {size / MB:.0f} MB, "
                                          f"the set of {run_at}")
        except Exception as exc:
            done(False, "failed", f"{type(exc).__name__}: {exc}")
            raise
        finally:
            shutil.rmtree(pack, ignore_errors=True)


def main() -> int:
    ok, detail = run(dt.datetime.now(), identity=standby_config.read_identity(),
                     backups=pathlib.Path.home() / "backups",
                     settings=standby_config.intraday_settings())
    print(f"intraday offsite: {'ok' if ok else 'FAILED'}: {detail}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
