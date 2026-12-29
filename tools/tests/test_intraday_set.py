"""WHAT the intraday copy holds, and which paths a pulled set may contain.

Membership is the nightly backup's sweep minus named exceptions, never a second
list: a store or a file added tomorrow is in the intraday copy without anyone
remembering it. Design: docs/plans/2026-12-29-intraday-copy-design.md.
"""
import json
import os
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools import backup_local as bl  # noqa: E402
from tools import intraday_set as iset  # noqa: E402


def _put(root, rel, data=b"x"):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


@pytest.fixture
def checkout(tmp_path):
    root = tmp_path / "checkout"
    for rel in ("options-scanner/data/signals.db",
                "options-scanner/gex_history.db",
                "options-scanner/gex_archive.db",
                "options-scanner/gex_archive_months/2026-12.db",
                "shared/tokens.json",
                "webgui/data/settings.json",
                "webgui/data/voice/x.mp3"):
        _put(root, rel)
    return root


@pytest.fixture(autouse=True)
def _one_neighbour(monkeypatch):
    monkeypatch.setattr(iset.standby_config, "neighbours",
                        lambda: [
                            {"name": "cos-hub", "dir": "cos-hub", "files": []},
                            {"name": "reports", "dir": "reports",
                             "files": [".config/neuralstrike/claude.env"]}])


def _rels(root, paths):
    return {p.relative_to(root).as_posix() for p in paths}


def test_membership_is_the_nightly_sweep_minus_named_exceptions(checkout):
    stores = _rels(checkout, iset.small_stores(checkout))
    nightly = _rels(checkout, bl.db_paths(checkout))
    assert stores == nightly - {"options-scanner/gex_history.db",
                                "options-scanner/gex_archive.db",
                                "options-scanner/gex_archive_months/2026-12.db"}
    assert stores == {"options-scanner/data/signals.db"}
    files = _rels(checkout, iset.plain_files(checkout))
    assert files == {"shared/tokens.json", "webgui/data/settings.json"}


def test_a_loose_file_inside_a_data_tree_is_listed_once(checkout):
    # operator_toggles.json is both an EXTRA_FILES entry and under a swept tree.
    rel = "options-scanner/data/operator_toggles.json"
    assert rel in bl.EXTRA_FILES
    _put(checkout, rel)
    files = [p.relative_to(checkout).as_posix() for p in iset.plain_files(checkout)]
    assert files.count(rel) == 1
    assert files == sorted(files)


def test_changed_since(tmp_path):
    src = _put(tmp_path, "src", b"abc")
    copy = tmp_path / "copy"
    assert iset.changed_since(src, copy) is True

    stamp = src.stat().st_mtime_ns
    _put(tmp_path, "copy", b"abc")
    os.utime(copy, ns=(stamp, stamp))
    assert iset.changed_since(src, copy) is False

    os.utime(copy, ns=(stamp, stamp - 2_000_000_000))
    assert iset.changed_since(src, copy) is True

    copy.write_bytes(b"abcd")
    os.utime(copy, ns=(stamp, stamp))
    assert iset.changed_since(src, copy) is True


@pytest.mark.parametrize("rel,ok", [
    ("BASE", True), ("GIT_HEAD", True), ("STATE.json", True), ("DELETED.txt", True),
    ("db/options-scanner/data/signals.db", True),
    ("gex/live.db", True), ("gex/closed-20261229-14.db", True),
    ("gex/closed-20261229-14.2.db", True),
    ("files/shared/tokens.json", True), ("files/tools/evil.py", False),
    ("gex/closed-14.db", False), ("gex/live.db.partial", False),
    ("gex/sub/live.db", False),
    ("db/x.db-wal", False), ("db/x.db-shm", False),
    ("files/webgui/data/x.db-wal", False),
    ("neighbours/cos-hub/dir/store.db", True),
    ("neighbours/cos-hub/units/cos-hub.service", True),
    ("neighbours/cos-hub/venv-freeze.txt", True),
    ("neighbours/cos-hub/python-version", True),
    ("neighbours/reports/files/.config/neuralstrike/claude.env", True),
    ("neighbours/cos-hub/files/.config/neuralstrike/claude.env", False),
    ("neighbours/reports/files/.ssh/authorized_keys", False),
    ("neighbours/reports/files/.bashrc", False), ("neighbours/reports/files", False),
    ("neighbours/cos-hub/dir/.venv/bin/python", False),
    ("neighbours/cos-hub/dir/a/.venv/x", False),
    ("neighbours/cos-hub/dir/.git/hooks/post-checkout", False),
    ("neighbours/cos-hub/dir", False), ("neighbours/cos-hub/units", False),
    ("neighbours/cos-hub/.bashrc", False), ("neighbours/cos-hub/other/x", False),
    ("neighbours/cos-hub/venv-freeze.txt/x", False),
    ("files/webgui/data/.venv/x", False), ("db/options-scanner/.git/x.db", False),
    ("files/webgui/data/voice/x.mp3", False),
    ("db/services/feed_svc/data/raw/x.db", False),
    ("neighbours/cos-hub/dir/store.db-wal", False),
    ("neighbours/stranger/dir/a", False), ("neighbours/units/a", False),
    ("neighbours/cos-hub", False), ("neighbours/cos-hub/../x", False),
    ("../x", False), ("tools/x.py", False), ("/STATE.json", False),
    ("db", False), ("files", False), ("files/../tools/x.py", False),
    ("elsewhere/STATE.json", False)])
def test_allowed_set_path(rel, ok):
    assert iset.allowed_set_path(pathlib.PurePosixPath(rel)) is ok


def test_state_round_trips_and_an_unreadable_one_is_none(tmp_path):
    folder = tmp_path / "intraday"
    assert iset.read_state(folder) is None
    iset.write_state(folder, {"mode": "on"})
    iset.write_state(folder, {"mode": "shadow"})
    assert iset.read_state(folder) == {"mode": "shadow"}
    assert [p.name for p in folder.iterdir()] == [iset.STATE]
    (folder / iset.STATE).write_text("{half", encoding="utf-8")
    assert iset.read_state(folder) is None
    (folder / iset.STATE).write_text(json.dumps([1]), encoding="utf-8")
    assert iset.read_state(folder) is None


def test_a_failed_state_write_keeps_the_old_one_and_leaves_nothing(tmp_path,
                                                                  monkeypatch):
    iset.write_state(tmp_path, {"mode": "on"})
    # A killed writer leaves its temp file behind: it must be a *.partial, which
    # the standby's pull excludes instead of refusing the whole set.
    seen = []

    def replace(src, dst):
        seen.append(pathlib.Path(src).name)
        raise OSError("killed")

    with monkeypatch.context() as m:
        m.setattr(iset.os, "replace", replace)
        with pytest.raises(OSError):
            iset.write_state(tmp_path, {"mode": "shadow"})
    assert seen[0].startswith(iset.STATE + ".") and seen[0].endswith(iset.PARTIAL)
    with pytest.raises(TypeError):
        iset.write_state(tmp_path, {"bad": object()})
    assert iset.read_state(tmp_path) == {"mode": "on"}
    assert [p.name for p in tmp_path.iterdir()] == [iset.STATE]


@pytest.mark.parametrize("rel", [
    "files/services/options_svc/data/alert_log.db-journal",
    "db/services/options_svc/data/alert_log.db-journal",
    "neighbours/cos-hub/dir/hub.db-journal",
])
def test_a_journal_is_refused(rel):
    """Beside a restored store it is hot: SQLite would roll the store back."""
    assert not iset.allowed_set_path(pathlib.PurePosixPath(rel))


# A side-file rule is about a FILE's name. A blog entry's folder is its slug, and
# "weekly-trading-journal" is one.
JOURNAL = "services/blog_svc/data/entries/weekly-trading-journal/page.html"


def test_a_folder_named_like_a_journal_survives_every_filter(tmp_path):
    from tools import intraday_pull as ip
    from tools import restore_backup as rb
    checkout, held = tmp_path / "checkout", tmp_path / "set"
    for path in (checkout / JOURNAL, held / iset.FILES_DIR / JOURNAL):
        path.parent.mkdir(parents=True)
        path.write_text("an entry", encoding="utf-8")
    assert checkout / JOURNAL in bl.swept_files(checkout)
    assert checkout / JOURNAL in iset.plain_files(checkout)
    assert iset.allowed_set_path(pathlib.PurePosixPath(iset.FILES_DIR) / JOURNAL)
    ip._check_paths(held)                     # raises Refused on a path it drops
    assert pathlib.Path(JOURNAL) in rb.files_in(checkout)


def test_a_restores_leftover_temp_copy_is_not_a_store(tmp_path):
    from tools import restore_backup as rb
    for name in ("a.db", "a.db" + rb.TEMP):
        path = tmp_path / "webgui" / "data" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"half a store")
    assert [p.name for p in bl.db_paths(tmp_path)] == ["a.db"]
    assert [p.name for p in iset.small_stores(tmp_path)] == ["a.db"]
