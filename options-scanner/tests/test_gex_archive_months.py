"""The Gamma Archive is one file per month (audit DB-05).

One growing file was copied whole into every backup generation: 1.7 GB of a
5.6 GB generation, seven generations kept. A closed month never changes again,
so the backup can hard-link it from the generation before. The file written up
to 2026-12-04 stays as it is and is still read.
"""
import datetime as dt
import sqlite3

import gex_archive as ga
from tests.test_gex_archive import AFTER_CLOSE, DAY, _row, _source, _ts


def _layout(tmp_path):
    return {"root": tmp_path / "months", "legacy": tmp_path / "gex_archive.db"}


def test_a_session_goes_to_its_months_file(tmp_path):
    assert ga.month_path("2026-12-07", root=tmp_path).name == "2026-12.db"
    assert ga.month_path("2027-01-04", root=tmp_path) == tmp_path / "2027-01.db"


def test_the_default_months_folder_is_beside_the_old_file():
    assert ga.MONTHS_DIR.parent == ga.DB_PATH.parent
    assert ga.MONTHS_DIR.name == "gex_archive_months"


def test_new_sessions_are_written_to_month_files(tmp_path):
    src = _source(tmp_path)
    nov = dt.date(2026, 11, 30)
    _row(src)                                   # 2026-10-28
    _row(src, ts=_ts(9, 0, day=nov))
    lay = _layout(tmp_path)
    done = ga.archive_into_months(src, AFTER_CLOSE.replace(month=12, day=1), **lay)
    assert [d[0] for d in done] == [DAY.isoformat(), nov.isoformat()]
    assert sorted(p.name for p in lay["root"].iterdir()) == ["2026-10.db", "2026-11.db"]
    assert ga.archived_dates_in(ga.archive_files(**lay)) == {DAY.isoformat(), nov.isoformat()}


def test_a_session_in_the_old_file_is_not_archived_again(tmp_path):
    src = _source(tmp_path)
    _row(src)
    lay = _layout(tmp_path)
    old = ga.connect_archive(lay["legacy"])
    ga.archive_new_sessions(src, old, AFTER_CLOSE)
    old.close()
    assert ga.archive_into_months(src, AFTER_CLOSE, **lay) == []
    assert not lay["root"].exists() or not any(lay["root"].iterdir())


def test_the_old_file_is_read_first_then_the_months_in_order(tmp_path):
    lay = _layout(tmp_path)
    lay["root"].mkdir()
    for name in ("2027-01.db", "2026-12.db"):
        sqlite3.connect(lay["root"] / name).close()
    (lay["root"] / "notes.txt").write_text("x")
    sqlite3.connect(lay["legacy"]).close()
    assert [p.name for p in ga.archive_files(**lay)] == [
        "gex_archive.db", "2026-12.db", "2027-01.db"]


def test_no_archive_at_all_is_an_empty_list(tmp_path):
    assert ga.archive_files(**_layout(tmp_path)) == []


def test_off_writes_no_month_file(tmp_path, monkeypatch):
    src = _source(tmp_path)
    _row(src)
    monkeypatch.setattr(ga, "load", lambda: {"enabled": False})
    lay = _layout(tmp_path)
    assert ga.archive_into_months(src, AFTER_CLOSE, **lay) == []
    assert not lay["root"].exists()


def test_the_month_files_are_backed_up_and_linked_when_unchanged():
    import sys
    import repo_paths
    sys.path.insert(0, str(repo_paths.REPO_ROOT / "tools"))
    import backup_local
    rel = (ga.MONTHS_DIR / "2026-12.db").relative_to(repo_paths.REPO_ROOT).as_posix()
    assert not any(rel == x or rel.startswith(x + "/") for x in backup_local.DB_EXCLUDE)
    assert backup_local.linkable(rel)
    assert backup_local.linkable(ga.DB_PATH.relative_to(repo_paths.REPO_ROOT).as_posix())
