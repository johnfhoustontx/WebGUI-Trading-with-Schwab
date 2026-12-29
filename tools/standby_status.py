"""The standby's ``~/standby/status.json``, the one file prod's key can read.

The nightly sync and the intraday pull both write it, so each reads, sets its
own keys and writes under one lock: neither loses the other's.
Design: docs/plans/2026-12-29-intraday-copy-design.md, section 3.
"""
from __future__ import annotations

import json
import os
import pathlib
import sys
import tempfile
import time
from collections.abc import Callable

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from tools import file_lock  # noqa: E402

NAME = "status.json"
LOCK = "status.lock"
WAIT_S = 30          # a writer holds the lock for one small read and write


def read(home: pathlib.Path) -> dict:
    """The file's content, or ``{}`` when it is absent or unreadable."""
    try:
        raw = json.loads((pathlib.Path(home) / "standby" / NAME)
                         .read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _write(folder: pathlib.Path, status: dict) -> None:
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=NAME + ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(status, fh, indent=2)
            fh.write("\n")
        os.replace(tmp, folder / NAME)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def update(home: pathlib.Path, mutate: Callable[[dict], None]) -> dict:
    """Read, ``mutate`` and replace the file under its lock; returns what was
    written. Raises ``TimeoutError`` when the lock stays held for ``WAIT_S``."""
    folder = pathlib.Path(home) / "standby"
    folder.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + WAIT_S
    while True:
        with file_lock.locked(folder / LOCK) as held:
            if held:
                status = read(home)
                mutate(status)
                _write(folder, status)
                return status
        if time.monotonic() > deadline:
            raise TimeoutError(f"{LOCK} was held for {WAIT_S} s")
        time.sleep(0.05)
