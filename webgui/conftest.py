"""Pytest path glue for the webgui app.

Mirrors the runtime sys.path setup used by every entrypoint: the repo root
(for ``repo_paths`` and the hyphenated app folders) and the ``webgui`` package
dir (so ``import proxy`` / ``import pages.*`` resolve when tests run from inside
this folder).
"""
import pathlib
import sys

import pytest

_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
for _p in (str(_REPO_ROOT), str(_REPO_ROOT / "webgui")):
    if _p not in sys.path:
        sys.path.insert(0, _p)


@pytest.fixture(autouse=True)
def _restore_shell_handoff():
    """Put back ``shell``'s per-build handoff (the subtab slot, the breadcrumb
    leaf) after EVERY test. ``frame.build`` rewrites it, and since 2026-12-04
    both origins build the frame (``test_frame``, ``test_live_main``, the
    harness tests): left pointing at an element a test built, a LATER test's
    page mounts its view tabs into that test's slot -- measured, six gamma and
    simulator tab tests failed after ``test_live_main`` ran.

    ``shell`` is read from ``sys.modules`` rather than imported, so a test that
    never loads it is not made to."""
    shell = sys.modules.get("shell")
    slot = dict(shell._SUBTAB_SLOT) if shell is not None else {}
    leaf = dict(shell._breadcrumb_leaf) if shell is not None else {}
    yield
    shell = sys.modules.get("shell")
    if shell is not None:
        shell._SUBTAB_SLOT.clear()
        shell._SUBTAB_SLOT.update(slot)
        shell._breadcrumb_leaf.clear()
        shell._breadcrumb_leaf.update(leaf)
