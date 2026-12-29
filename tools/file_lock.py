"""One exclusive, non-blocking lock on a file, held across processes.

``fcntl.flock`` on POSIX and ``msvcrt.locking`` on Windows, each imported where
it is used: neither exists on the other. The system drops the lock when the
holder dies, so a killed run never leaves one behind.
"""
from __future__ import annotations

import contextlib
import errno
import os
import pathlib

# What msvcrt.locking raises when another handle holds the byte.
_WINDOWS_BUSY = (errno.EACCES, errno.EDEADLOCK)


def _take(fd: int) -> bool:
    if os.name == "nt":
        import msvcrt
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            if exc.errno in _WINDOWS_BUSY:
                return False
            raise
    else:
        import fcntl
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
    return True


def _release(fd: int) -> None:
    if os.name == "nt":
        import msvcrt
        os.lseek(fd, 0, os.SEEK_SET)        # the byte that was locked
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_UN)


@contextlib.contextmanager
def locked(path: pathlib.Path):
    """Yield True while this process holds ``path``'s lock, or False at once when
    someone else does. The file is created when missing and is left in place."""
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        held = _take(fd)
        try:
            yield held
        finally:
            if held:
                _release(fd)
    finally:
        os.close(fd)
