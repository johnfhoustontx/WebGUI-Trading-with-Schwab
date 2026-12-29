"""A backup nobody has restored is a hypothesis.

Audit AR-04 (2026-10-03): the backup had no restore procedure and had never
been restored. This file is the drill, run on every test run: build a checkout,
back it up with the REAL ``backup_local.main``, restore it with the REAL
``restore_backup.restore`` into an empty directory, and compare the two.
"""
import pathlib
import sqlite3
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools import backup_local as bl  # noqa: E402
from tools import restore_backup as rb  # noqa: E402


def _db(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE t (x)")
    con.executemany("INSERT INTO t VALUES (?)", [(r,) for r in rows])
    con.commit()
    con.close()


def _rows(path):
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return [r[0] for r in con.execute("SELECT x FROM t ORDER BY x")]
    finally:
        con.close()


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    """A checkout holding one of everything the backup carries."""
    repo = tmp_path / "repo"
    _db(repo / "options-scanner" / "data" / "signals.db", [1, 2, 3])
    _db(repo / "options-scanner" / "gex_history.db", [10])
    files = {
        "shared/webgui_auth.json": '{"password_hash": "x"}',
        "shared/tokens.json": '{"token": 1}',
        ".env": "MEMURAI_PASSWORD=p\n",
        "webgui/data/settings.json": '{"voice_enabled": true}',
        "webgui/data/eod/2026-10-02/summary.html": "<html>report</html>",
        "config/local/scanner.toml": "[iv_rank]\nSWING = 45\n",
        "deploy/site/ideas.json": '{"days": []}',
        "deploy/site/ideas/2026-10-02/SPY-0935.webp": "card",
    }
    for rel, text in files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    monkeypatch.setattr(bl, "REPO_ROOT", repo)

    def fake_redis(dst):
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(b"REDIS0011")
        return True, "stubbed"

    monkeypatch.setattr(bl, "backup_redis", fake_redis)
    return repo, files


def _backup(tmp_path):
    dest = tmp_path / "backups"
    assert bl.main(["--dest", str(dest), "--no-offsite"]) == 0
    (gen,) = [d for d in dest.iterdir() if d.is_dir()]
    return gen


def test_a_backup_restores_to_an_identical_checkout(tmp_path, checkout):
    repo, files = checkout
    gen = _backup(tmp_path)
    scratch = tmp_path / "scratch"
    summary = rb.restore(gen, scratch, out=lambda line: None)

    assert summary["bad"] == [] and summary["kept"] == []
    assert summary["marked_ok"] is True
    for rel, text in files.items():
        assert (scratch / rel).read_text(encoding="utf-8") == text, rel
    assert _rows(scratch / "options-scanner/data/signals.db") == [1, 2, 3]
    assert _rows(scratch / "options-scanner/gex_history.db") == [10]


def test_the_login_store_comes_back(tmp_path, checkout):
    """The file whose absence locks the owner out of a restored app."""
    gen = _backup(tmp_path)
    scratch = tmp_path / "scratch"
    rb.restore(gen, scratch, out=lambda line: None)
    assert (scratch / "shared/webgui_auth.json").is_file()


def test_the_redis_dump_and_the_marker_are_not_copied_into_the_checkout(tmp_path, checkout):
    gen = _backup(tmp_path)
    assert (gen / "redis").is_dir() and (gen / rb.OK_MARKER).is_file()
    scratch = tmp_path / "scratch"
    rb.restore(gen, scratch, out=lambda line: None)
    assert not (scratch / "redis").exists()
    assert not (scratch / rb.OK_MARKER).exists()


def test_a_file_that_already_exists_is_left_alone(tmp_path, checkout):
    """A restore must never silently replace newer data."""
    gen = _backup(tmp_path)
    scratch = tmp_path / "scratch"
    (scratch / "webgui/data").mkdir(parents=True)
    (scratch / "webgui/data/settings.json").write_text("NEWER", encoding="utf-8")
    summary = rb.restore(gen, scratch, out=lambda line: None)
    assert (scratch / "webgui/data/settings.json").read_text(encoding="utf-8") == "NEWER"
    assert summary["kept"] == [str(pathlib.Path("webgui/data/settings.json"))]


def test_force_replaces_an_existing_file(tmp_path, checkout):
    gen = _backup(tmp_path)
    scratch = tmp_path / "scratch"
    (scratch / "webgui/data").mkdir(parents=True)
    (scratch / "webgui/data/settings.json").write_text("NEWER", encoding="utf-8")
    rb.restore(gen, scratch, force=True, out=lambda line: None)
    assert "voice_enabled" in (scratch / "webgui/data/settings.json").read_text(encoding="utf-8")


def test_a_dry_run_writes_nothing(tmp_path, checkout):
    gen = _backup(tmp_path)
    scratch = tmp_path / "scratch"
    summary = rb.restore(gen, scratch, dry_run=True, out=lambda line: None)
    assert len(summary["restored"]) >= 8
    assert not scratch.exists()


def test_a_damaged_database_is_reported_and_fails_the_restore(tmp_path, checkout):
    gen = _backup(tmp_path)
    (gen / "options-scanner/data/signals.db").write_bytes(b"this is not a database")
    scratch = tmp_path / "scratch"
    assert rb.main([str(gen), "--into", str(scratch)]) == 1


def test_a_generation_from_a_failed_run_is_restored_with_a_warning(tmp_path, checkout):
    gen = _backup(tmp_path)
    (gen / rb.OK_MARKER).unlink()
    said = []
    summary = rb.restore(gen, tmp_path / "scratch", out=said.append)
    assert summary["marked_ok"] is False
    assert any("no BACKUP_OK marker" in line for line in said)


def test_something_that_is_not_a_generation_is_refused(tmp_path):
    assert rb.main([str(tmp_path / "nope"), "--into", str(tmp_path / "x")]) == 2


def test_the_restore_tool_imports_nothing_from_the_repository():
    """It has to run on a box whose checkout is the thing being rebuilt."""
    import ast
    tree = ast.parse((ROOT / "tools" / "restore_backup.py").read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add((node.module or "").split(".")[0])
    assert imported <= set(sys.stdlib_module_names) | {"__future__"}, imported


def test_both_tools_agree_on_the_marker_name():
    assert rb.OK_MARKER == bl.OK_MARKER


# --- Task 3 of the warm standby: an allow-list, and the two new entry kinds ---

def _gen(tmp_path, files):
    g = tmp_path / "gen"
    for rel, text in files.items():
        p = g / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return g


def test_git_head_and_neighbours_never_restored(tmp_path):
    g = _gen(tmp_path, {"GIT_HEAD": "abc\n", "neighbours/cos/app.py": "x",
                        "webgui/a.py": "y"})
    into = tmp_path / "into"
    s = rb.restore(g, into, out=lambda *_: None)
    assert [pathlib.PurePath(r).as_posix() for r in s["restored"]] == ["webgui/a.py"]
    assert not (into / "GIT_HEAD").exists()
    assert not (into / "neighbours").exists()


def test_allow_refuses_unlisted_path(tmp_path):
    g = _gen(tmp_path, {"webgui/a.py": "y", "tools/evil.py": "boom"})
    into = tmp_path / "into"
    lines = []
    s = rb.restore(g, into, out=lines.append,
                   allow=lambda p: p.parts[0] == "webgui")
    assert len(s["refused"]) == 1 and s["refused"][0].endswith("evil.py")
    assert not (into / "tools" / "evil.py").exists()
    assert (into / "webgui" / "a.py").is_file()
    assert any("(refused: not a known backup path)" in ln for ln in lines)


def test_allow_refuses_under_dry_run_too(tmp_path):
    g = _gen(tmp_path, {"tools/evil.py": "boom"})
    s = rb.restore(g, tmp_path / "into", dry_run=True, out=lambda *_: None,
                   allow=lambda p: False)
    assert len(s["refused"]) == 1 and s["restored"] == []


def test_refused_makes_main_exit_1(tmp_path, monkeypatch):
    g = _gen(tmp_path, {"tools/evil.py": "boom"})
    real = rb.restore
    monkeypatch.setattr(rb, "restore",
                        lambda *a, **k: real(*a, allow=lambda p: False, **k))
    assert rb.main([str(g), "--into", str(tmp_path / "into")]) == 1


def test_no_allow_keeps_old_behaviour(tmp_path):
    g = _gen(tmp_path, {"tools/evil.py": "boom"})
    into = tmp_path / "into"
    s = rb.restore(g, into, out=lambda *_: None)
    assert s["refused"] == [] and (into / "tools" / "evil.py").is_file()


# --- a store's side files --------------------------------------------------------
# SQLite applies a -wal left by the OLD store to whatever now has its name.

SIDES = ("-wal", "-shm", "-journal")


def _side(path, suffix):
    return path.with_name(path.name + suffix)


def _stale_wal_store(path, scratch):
    """A store at ``path`` whose newest rows are only in its -wal, as a stack
    stopped without a checkpoint leaves it."""
    live = scratch / "live.db"
    scratch.mkdir(parents=True, exist_ok=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(live)
    try:
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA wal_autocheckpoint=0")
        con.execute("CREATE TABLE t (x)")
        con.execute("INSERT INTO t VALUES (100)")
        con.commit()
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        con.execute("INSERT INTO t VALUES (200)")
        con.commit()
        path.write_bytes(live.read_bytes())
        _side(path, "-wal").write_bytes(_side(live, "-wal").read_bytes())
    finally:
        con.close()
    assert _side(path, "-wal").stat().st_size > 0


@pytest.fixture
def stale(tmp_path):
    """A generation holding one store, and a target whose store has a live WAL."""
    gen, into = tmp_path / "gen", tmp_path / "into"
    _db(gen / "data" / "s.db", [1, 2])
    (gen / rb.OK_MARKER).write_text("ok", encoding="utf-8")
    _stale_wal_store(into / "data" / "s.db", tmp_path / "scratch")
    return gen, into, into / "data" / "s.db"


def _read(path):
    con = sqlite3.connect(path)          # read-write: a reader that applies a WAL
    try:
        return [r[0] for r in con.execute("SELECT x FROM t ORDER BY x")]
    finally:
        con.close()


def test_a_forced_restore_is_not_overlaid_by_the_old_stores_wal(stale):
    gen, into, store = stale
    for suffix in ("-shm", "-journal"):
        _side(store, suffix).write_bytes(b"left over")
    summary = rb.restore(gen, into, force=True, out=lambda _l: None)
    assert summary["bad"] == []
    assert not any(_side(store, s).exists() for s in SIDES)
    assert _read(store) == [1, 2]


def test_a_store_that_is_not_replaced_keeps_its_side_files(stale):
    gen, into, store = stale
    before = _side(store, "-wal").read_bytes()
    for kwargs in ({}, {"force": True, "dry_run": True},
                   {"force": True, "allow": lambda _rel: False}):
        rb.restore(gen, into, out=lambda _l: None, **kwargs)
        assert _side(store, "-wal").read_bytes() == before, kwargs


def test_a_store_that_was_missing_loses_the_wal_left_in_its_place(stale):
    gen, into, store = stale
    store.unlink()
    rb.restore(gen, into, out=lambda _l: None)
    assert not _side(store, "-wal").exists()
    assert _read(store) == [1, 2]


def test_a_side_file_that_cannot_be_removed_leaves_the_old_store(stale, capsys):
    gen, into, store = stale
    old = store.read_bytes()
    _side(store, "-journal").mkdir()          # unlink refuses a folder
    assert rb.main([str(gen), "--into", str(into), "--force"]) == 1
    assert store.read_bytes() == old
    assert "data" in capsys.readouterr().out
    assert [p.name for p in store.parent.iterdir() if "restore" in p.name] == []
    summary = rb.restore(gen, into, force=True, out=lambda _l: None)
    assert summary["restored"] == [] and "not replaced" in summary["bad"][0]


def test_side_files_in_a_generation_are_never_restored(tmp_path):
    gen, into = tmp_path / "gen", tmp_path / "into"
    _db(gen / "data" / "s.db", [1])
    for suffix in SIDES:
        _side(gen / "data" / "s.db", suffix).write_bytes(b"old")
    (gen / "data" / "my-journal").write_text("a diary, not a side file", encoding="utf-8")
    rb.restore(gen, into, force=True, out=lambda _l: None)
    assert sorted(p.name for p in (into / "data").iterdir()) == ["my-journal", "s.db"]


def test_a_file_that_is_not_a_store_leaves_its_neighbours_alone(tmp_path):
    gen, into = tmp_path / "gen", tmp_path / "into"
    for root, text in ((gen, "new"), (into, "old")):
        root.mkdir()
        (root / "notes.txt").write_text(text, encoding="utf-8")
    (into / "notes.txt-wal").write_text("keep", encoding="utf-8")
    rb.restore(gen, into, force=True, out=lambda _l: None)
    assert (into / "notes.txt-wal").read_text(encoding="utf-8") == "keep"


def test_the_side_file_names_are_the_backups():
    assert rb.SQLITE_SIDECARS == bl.SQLITE_SIDECARS


def _leftover(store):
    return store.with_name(store.name + rb.TEMP)


def test_the_temp_copy_is_a_name_git_ignores():
    """A killed restore leaves it in the checkout; untracked, it blocks a promote."""
    assert rb.TEMP.endswith(".db")
    ignored = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "*.db" in ignored


def test_a_leftover_temp_copy_goes_before_the_next_copy(stale, monkeypatch):
    gen, into, store = stale
    _leftover(store).write_bytes(b"half a store from a killed run")
    seen, real = [], rb.shutil.copy2
    monkeypatch.setattr(rb.shutil, "copy2", lambda src, dst: (
        seen.append(pathlib.Path(dst).exists()), real(src, dst))[1])
    rb.restore(gen, into, force=True, out=lambda _l: None)
    assert seen == [False]
    assert not _leftover(store).exists()
    assert _read(store) == [1, 2]


@pytest.mark.parametrize("failure", [OSError(28, "No space left on device"),
                                     KeyboardInterrupt()])
def test_a_copy_that_fails_leaves_the_store_and_its_wal(stale, monkeypatch, failure):
    gen, into, store = stale
    old, wal = store.read_bytes(), _side(store, "-wal").read_bytes()

    def partial(src, dst):
        pathlib.Path(dst).write_bytes(b"part of it")
        raise failure

    monkeypatch.setattr(rb.shutil, "copy2", partial)
    if isinstance(failure, OSError):
        summary = rb.restore(gen, into, force=True, out=lambda _l: None)
        assert "not replaced" in summary["bad"][0] and summary["restored"] == []
    else:
        with pytest.raises(KeyboardInterrupt):
            rb.restore(gen, into, force=True, out=lambda _l: None)
    assert store.read_bytes() == old
    assert _side(store, "-wal").read_bytes() == wal
    assert not _leftover(store).exists()


def test_the_side_files_left_out_are_counted_in_one_line(tmp_path):
    gen, into = tmp_path / "gen", tmp_path / "into"
    _db(gen / "data" / "s.db", [1])
    for suffix in SIDES:
        _side(gen / "data" / "s.db", suffix).write_bytes(b"old")
    (gen / rb.OK_MARKER).write_text("ok", encoding="utf-8")
    lines = []
    rb.restore(gen, into, out=lines.append)
    assert [x for x in lines if "side file" in x] == [
        "  --  3 database side file(s) in the generation not restored"]
    lines.clear()
    _db(tmp_path / "clean" / "data" / "s.db", [1])
    rb.restore(tmp_path / "clean", tmp_path / "into2", out=lines.append)
    assert not [x for x in lines if "side file" in x]


# --- the public site's files -----------------------------------------------------
# Caddy runs as another user, so what it serves must be readable by others.

@pytest.mark.parametrize("rel,mode", [
    ("deploy/site/ideas/2026-10-02/SPY-0935.webp", 0o644),
    ("deploy/site/ideas.json", 0o644),
    ("deploy/site/reports/latest.html", 0o644),
    ("shared/tokens.json", 0o600),
    ("webgui/data/settings.json", 0o600),
    ("deploy/site", 0o600),
    ("deploy/sites/a.html", 0o600),
    ("deploy/caddy/a.html", 0o600),
    ("x/deploy/site/a.html", 0o600),
    ("deploy/site/../../shared/tokens.json", 0o600),
    ("deploy/site/ideas/../../../shared/tokens.json", 0o600),
    ("/deploy/site/a.html", 0o600),
])
def test_only_the_public_sites_files_are_readable_by_others(rel, mode):
    assert rb.restored_mode(pathlib.PurePosixPath(rel)) == mode


@pytest.mark.parametrize("link", ["deploy/site/ideas/a.html", "deploy/site/ideas",
                                  "deploy/site", "deploy"])
def test_nothing_reached_through_a_symlink_is_readable_by_others(tmp_path, monkeypatch,
                                                                 link):
    real = pathlib.Path.is_symlink
    monkeypatch.setattr(pathlib.Path, "is_symlink",
                        lambda p: p == tmp_path / "b" / link or real(p))
    rel = pathlib.PurePosixPath("deploy/site/ideas/a.html")
    assert rb.restored_mode(rel, tmp_path / "a") == 0o644
    assert rb.restored_mode(rel, tmp_path / "a", tmp_path / "b") == 0o600


def test_a_restore_sets_each_files_mode(tmp_path, checkout, monkeypatch):
    """The modes asked for are recorded, so this runs on Windows too."""
    gen, into, modes = _backup(tmp_path), tmp_path / "scratch", {}
    real = rb.os.chmod

    def chmod(path, mode, **kwargs):
        if pathlib.Path(path).is_relative_to(into):
            modes[pathlib.Path(path).relative_to(into).as_posix()] = mode
        real(path, mode, **kwargs)

    monkeypatch.setattr(rb.os, "chmod", chmod)
    rb.restore(gen, into, out=lambda line: None)
    modes = {rel: mode for rel, mode in modes.items() if (into / rel).is_file()}
    public = {rel for rel, mode in modes.items() if mode == 0o644}
    assert public == {"deploy/site/ideas.json",
                      "deploy/site/ideas/2026-10-02/SPY-0935.webp"}
    assert {mode for rel, mode in modes.items() if rel not in public} == {0o600}
    assert "shared/tokens.json" in modes and "options-scanner/data/signals.db" in modes
    if rb.os.name != "nt":
        for rel, mode in modes.items():
            assert (into / rel).stat().st_mode & 0o777 == mode
