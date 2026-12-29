"""One non-blocking exclusive file lock, on Windows and on POSIX."""
import pathlib
import subprocess
import sys
import time

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools import file_lock  # noqa: E402

CHILD = """
import os, sys
sys.path.insert(0, sys.argv[1])
from tools import file_lock
with file_lock.locked(sys.argv[2]) as held:
    print(held, flush=True)
    sys.stdin.readline()
    os._exit(1)             # dies holding it: nothing releases it by hand
"""


def test_a_free_lock_is_held(tmp_path):
    with file_lock.locked(tmp_path / "sub" / "x.lock") as held:
        assert held is True


def test_a_second_holder_is_told_it_is_busy(tmp_path):
    path = tmp_path / "x.lock"
    with file_lock.locked(path) as first:
        with file_lock.locked(path) as second:
            assert (first, second) == (True, False)
        # the refused attempt did not release the holder's lock
        with file_lock.locked(path) as third:
            assert third is False


def test_the_lock_is_free_again_afterwards(tmp_path):
    path = tmp_path / "x.lock"
    with pytest.raises(RuntimeError):
        with file_lock.locked(path):
            raise RuntimeError("the holder failed")
    with file_lock.locked(path) as held:
        assert held is True


def test_another_process_holds_it_until_it_dies(tmp_path):
    path = tmp_path / "x.lock"
    child = subprocess.Popen([sys.executable, "-c", CHILD, str(ROOT), str(path)],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert child.stdout.readline().strip() == "True"
        with file_lock.locked(path) as held:
            assert held is False
    finally:
        # Not kill(): a Windows venv's python.exe starts the real one as its own
        # child, so only the process that runs the script can end itself.
        child.communicate("\n", timeout=30)
    deadline = time.monotonic() + 10    # Windows frees a dead holder's lock late
    while True:
        with file_lock.locked(path) as held:
            if held or time.monotonic() > deadline:
                break
        time.sleep(0.05)
    assert held is True


def test_no_platform_module_is_imported_at_module_scope():
    source = (ROOT / "tools" / "file_lock.py").read_text(encoding="utf-8")
    assert "\nimport fcntl" not in source and "\nimport msvcrt" not in source
