"""Prod's intraday copy run: what it writes into the rolling set, and what it
leaves alone. Everything is on tmp_path; git and Redis are faked and the nightly
generation it sits on is made by the real backup tool.
Design: docs/plans/2026-12-29-intraday-copy-design.md, section 1.
"""
import datetime as dt
import os
import pathlib
import sqlite3
import subprocess
import sys
from collections import namedtuple

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from repo_paths import OPTIONS_SCANNER  # noqa: E402

if str(OPTIONS_SCANNER) not in sys.path:
    sys.path.insert(0, str(OPTIONS_SCANNER))

import gex_history_db as gh  # noqa: E402
from shared import standby_config  # noqa: E402
from shared.market_calendar import CT  # noqa: E402
from tools import backup_local as bl  # noqa: E402
from tools import file_lock  # noqa: E402
from tools import intraday_copy as ic  # noqa: E402
from tools import intraday_gex as ig  # noqa: E402
from tools import intraday_set as iset  # noqa: E402

Usage = namedtuple("Usage", "free")

NOW = dt.datetime(2026, 12, 29, 10, 0)
LATER = dt.datetime(2026, 12, 29, 20, 30)
GEN = f"{bl.ENV_NAME}_2026-12-28_2000"
GEN2 = f"{bl.ENV_NAME}_2026-12-29_2000"
SIGNALS = "options-scanner/data/signals.db"
GEX = "options-scanner/gex_history.db"
SHA = "a" * 40

NEIGHBOUR = {"name": "cos-hub", "dir": "cos-hub", "exclude": [".venv"],
             "units": [], "files": []}


def epoch(day, hour, minute):
    return int(dt.datetime(2026, 12, day, hour, minute, tzinfo=CT).timestamp())


def put(root, rel, text="x"):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def sql(path, statement, *args):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    with conn:
        rows = conn.execute(statement, args).fetchall()
    conn.close()
    return rows


def add_rows(path, table_value):
    sql(path, "CREATE TABLE IF NOT EXISTS t (v TEXT)")
    sql(path, "INSERT INTO t VALUES (?)", table_value)


def add_snapshot(repo, stamp):
    conn = sqlite3.connect(repo / GEX)
    gh.init_schema(conn)
    conn.execute("INSERT INTO snapshots (symbol, view, ts, net_total, gex_json) "
                 "VALUES ('SPY', 'gex', ?, 1.0, ?)", (stamp, b"G1"))
    conn.commit()
    conn.close()


def make_generation(env, name=GEN, ok=True):
    """A real nightly generation of the scratch checkout, under a fixed name."""
    before = set(env["backups"].iterdir()) if env["backups"].is_dir() else set()
    assert bl.main(["--dest", str(env["backups"]), "--no-offsite", "--keep", "30"]) == 0
    (made,) = set(env["backups"].iterdir()) - before
    ic._rename(made, env["backups"] / name)
    if not ok:
        (env["backups"] / name / bl.OK_MARKER).unlink()


def fake_command(sha):
    def command(cmd, **kwargs):
        assert cmd[0] == "git", cmd
        return subprocess.CompletedProcess(cmd, 0, stdout=sha[0] + "\n", stderr="")
    return command


@pytest.fixture
def env(tmp_path, monkeypatch):
    repo, home = tmp_path / "checkout", tmp_path / "home"
    add_rows(repo / SIGNALS, "one")
    add_snapshot(repo, epoch(28, 14, 0))
    put(repo, "shared/tokens.json", "{}")
    put(repo, "webgui/data/settings.json", "{}")
    put(repo, "webgui/data/old.json", "old")
    put(home, "cos-hub/notes.txt", "notes")
    add_rows(home / "cos-hub" / "hub.db", "one")

    monkeypatch.setattr(bl, "REPO_ROOT", repo)
    monkeypatch.setattr(bl, "backup_redis", lambda dst: (True, "faked"))
    monkeypatch.setattr(standby_config, "neighbours", lambda: [dict(NEIGHBOUR)])
    monkeypatch.setattr(pathlib.Path, "home", classmethod(lambda cls: home))

    lines, sha = [], [SHA]
    settings = dict(standby_config.DEFAULTS["intraday"], mode="measure",
                    min_free_gb=1, backup_sleep_ms=0)
    out = {"identity": standby_config.Identity("vps2", "prod", False),
           "repo": repo, "backups": tmp_path / "backups", "settings": settings,
           "standby_generations": tmp_path / "generations", "home": home,
           "command": fake_command(sha), "out": lines.append}
    make_generation(out)
    env = Env(out)
    env.lines, env.sha = lines, sha
    return env


class Env(dict):
    """The keywords of ``run``, plus what the tests read beside them."""


def intraday(env):
    return env["backups"] / "intraday"


def set_files(env):
    root = intraday(env)
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


# --- when it does nothing ----------------------------------------------------

def test_off_does_nothing(env):
    env["settings"]["mode"] = "off"
    state = ic.run(NOW, **env)
    assert state["failures"] == [] and state["skipped"]
    assert not intraday(env).exists()
    assert not (env["backups"] / "intraday.lock").exists()


@pytest.mark.parametrize("identity", [
    None, standby_config.Identity("vps3", "standby", False)])
def test_not_prod_does_nothing(env, identity):
    env["identity"] = identity
    ic.run(NOW, **env)
    assert not intraday(env).exists()


def test_generation_without_backup_ok_is_not_a_base(env):
    (env["backups"] / GEN / bl.OK_MARKER).unlink()
    state = ic.run(NOW, **env)
    assert state["failures"] == [] and not intraday(env).exists()
    assert any("no generation to sit on" in line for line in env.lines)


def test_low_disk_writes_nothing_and_fails(env):
    state = ic.run(NOW, **env, free_gb=lambda p: Usage(free=0))
    assert state["failures"][0].startswith("disk:")
    assert not intraday(env).exists()
    assert not (env["backups"] / "intraday.lock").exists()


def test_second_run_while_locked_exits_clean(env):
    with file_lock.locked(env["backups"] / "intraday.lock") as held:
        assert held
        state = ic.run(NOW, **env)
    assert state["failures"] == [] and not intraday(env).exists()
    assert "intraday copy: previous run still going" in env.lines


# --- the set -------------------------------------------------------------------

def test_first_run_builds_a_complete_set(env):
    add_snapshot(env["repo"], epoch(29, 9, 58))
    state = ic.run(NOW, **env)
    d = intraday(env)
    assert (d / "BASE").read_text(encoding="utf-8").strip() == GEN
    assert iset.read_state(d) == state
    assert state["failures"] == [] and (d / "gex" / "live.db").is_file()
    assert state["base"] == GEN and state["run_no"] == 1
    assert state["mode"] == "measure" and state["run_at"] == "2026-12-29T10:00:00"
    assert state["git_head"] == SHA and state["run_seconds"] >= 0
    entry = state["stores"][SIGNALS]
    assert entry["result"] == "ok" and entry["skips"] == 0 and entry["bytes"] > 0
    assert sql(d / "db" / SIGNALS, "SELECT v FROM t") == [("one",)]
    assert GEX not in state["stores"]
    assert state["gex"]["unnamed_tables"] == [] == state["gex"]["missing_tables"]
    assert state["gex"]["rows"]["snapshots"] >= 1
    assert state["refused"] == 0
    assert not list(d.rglob("*.partial*"))
    assert not list(d.rglob("*-wal")) and not list(d.rglob("*-shm"))
    assert all(iset.allowed_set_path(pathlib.PurePosixPath(rel))
               for rel in set_files(env))
    assert not (env["backups"] / "intraday.next").exists()
    assert not (env["backups"] / "intraday.scratch").exists()


def test_unchanged_store_is_not_copied_again(env):
    ic.run(NOW, **env)
    copy = intraday(env) / "db" / SIGNALS
    before = copy.stat().st_mtime_ns
    state = ic.run(NOW, **env)
    assert state["stores"][SIGNALS]["result"] == "unchanged"
    assert state["run_no"] == 2 and copy.stat().st_mtime_ns == before


def test_changed_store_is_replaced_whole(env):
    ic.run(NOW, **env)
    add_rows(env["repo"] / SIGNALS, "two")
    state = ic.run(NOW, **env)
    assert state["stores"][SIGNALS]["result"] == "ok"
    assert sql(intraday(env) / "db" / SIGNALS, "SELECT v FROM t") == [
        ("one",), ("two",)]


def test_a_write_still_in_the_wal_is_a_change(env):
    writer = sqlite3.connect(env["repo"] / SIGNALS)
    try:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("INSERT INTO t VALUES ('two')")
        writer.commit()
        ic.run(NOW, **env)
        writer.execute("INSERT INTO t VALUES ('three')")
        writer.commit()
        state = ic.run(NOW, **env)
    finally:
        writer.close()
    assert state["stores"][SIGNALS]["result"] == "ok"
    assert len(sql(intraday(env) / "db" / SIGNALS, "SELECT v FROM t")) == 3


def test_a_wal_rewritten_at_the_same_size_is_a_change(tmp_path):
    store = tmp_path / "s.db"
    store.write_bytes(b"main")
    wal = tmp_path / "s.db-wal"
    wal.write_bytes(b"frames")
    before = ic._signature(store)
    os.utime(wal, ns=(1, wal.stat().st_mtime_ns + 1_000_000))
    assert ic._signature(store) != before


def test_large_store_waits_for_its_turn(env):
    env["settings"]["large_store_mb"] = 0
    first = ic.run(NOW, **env)                          # no copy yet: taken
    assert first["stores"][SIGNALS]["result"] == "ok"
    add_rows(env["repo"] / SIGNALS, "two")
    second = ic.run(NOW, **env)
    assert second["stores"][SIGNALS]["result"].startswith("skipped:")
    assert second["stores"][SIGNALS]["skips"] == 0
    third = ic.run(NOW, **env)                          # run 3 of every 3
    assert third["stores"][SIGNALS]["result"] == "ok"


def test_a_large_store_that_failed_is_tried_on_the_next_run(env, monkeypatch):
    env["settings"]["large_store_mb"] = 0
    ic.run(NOW, **env)
    ic.run(NOW, **env)
    add_rows(env["repo"] / SIGNALS, "two")
    real = ic.snapshot_store
    monkeypatch.setattr(ic, "snapshot_store", raise_(ic.StoreTimeout("slow")))
    assert ic.run(NOW, **env)["stores"][SIGNALS]["skips"] == 1     # run 3
    monkeypatch.setattr(ic, "snapshot_store", real)
    assert ic.run(NOW, **env)["stores"][SIGNALS]["result"] == "ok"  # run 4


def raise_(exc):
    def raiser(*args, **kwargs):
        raise exc
    return raiser


def test_three_skips_of_one_store_is_a_failure(env, monkeypatch):
    ic.run(NOW, **env)
    add_rows(env["repo"] / SIGNALS, "two")
    real = ic.snapshot_store
    monkeypatch.setattr(ic, "snapshot_store", raise_(ic.StoreTimeout("too slow")))
    for n in (1, 2):
        state = ic.run(NOW, **env)
        assert state["stores"][SIGNALS]["skips"] == n and state["failures"] == []
        assert "too slow" in state["stores"][SIGNALS]["result"]
    state = ic.run(NOW, **env)
    assert any(SIGNALS in line for line in state["failures"])
    # the previous copy is still there, and a success resets the count
    assert sql(intraday(env) / "db" / SIGNALS, "SELECT v FROM t") == [("one",)]
    monkeypatch.setattr(ic, "snapshot_store", real)
    state = ic.run(NOW, **env)
    assert state["stores"][SIGNALS]["skips"] == 0 and state["failures"] == []


def test_a_store_removed_from_the_checkout_leaves_the_set(env):
    ic.run(NOW, **env)
    (env["repo"] / SIGNALS).unlink()
    ic.run(NOW, **env)
    assert not (intraday(env) / "db" / SIGNALS).exists()


# --- plain files -----------------------------------------------------------------

def test_file_changed_since_base_is_in_files(env):
    ic.run(NOW, **env)
    put(env["repo"], "webgui/data/settings.json", '{"a": 1}')
    put(env["repo"], "webgui/data/new.json", "new")
    state = ic.run(NOW, **env)
    files = intraday(env) / "files"
    assert (files / "webgui/data/settings.json").read_text() == '{"a": 1}'
    assert (files / "webgui/data/new.json").read_text() == "new"
    assert state["files"] == 2


def test_file_equal_to_base_is_not(env):
    state = ic.run(NOW, **env)
    assert state["files"] == 0
    assert not (intraday(env) / "files" / "shared/tokens.json").exists()


def test_file_back_to_the_base_copy_leaves_the_set(env):
    settings = env["repo"] / "webgui/data/settings.json"
    before = settings.stat().st_mtime_ns
    put(env["repo"], "webgui/data/settings.json", "changed")
    ic.run(NOW, **env)
    settings.write_text("{}", encoding="utf-8")
    os.utime(settings, ns=(before, before))
    ic.run(NOW, **env)
    assert not (intraday(env) / "files" / "webgui/data/settings.json").exists()


def test_file_deleted_since_base_is_listed(env):
    put(env["repo"], "webgui/data/new.json", "new")
    ic.run(NOW, **env)
    (env["repo"] / "webgui/data/old.json").unlink()
    (env["repo"] / "webgui/data/new.json").unlink()
    (env["repo"] / SIGNALS).unlink()                     # a store is never listed
    state = ic.run(NOW, **env)
    listed = (intraday(env) / "DELETED.txt").read_text(encoding="utf-8").split("\n")
    assert [line for line in listed if line] == ["webgui/data/old.json"]
    assert state["deleted"] == 1
    assert not (intraday(env) / "files" / "webgui/data/new.json").exists()


def test_a_file_that_vanishes_after_the_listing_is_skipped(env, monkeypatch):
    real = iset.plain_files
    monkeypatch.setattr(iset, "plain_files", lambda root: real(root) + [
        root / "webgui/data/gone.json.tmp"])
    state = ic.run(NOW, **env)
    assert state["failures"] == [] and state["files"] == 0


def test_a_path_the_standby_would_refuse_is_never_written(env):
    put(env["home"], "cos-hub/.git/config", "secret")
    state = ic.run(NOW, **env)
    assert state["refused"] == 1 and state["failures"] == []
    assert not list(intraday(env).rglob("config"))
    assert any("refused" in line for line in env.lines)


# --- neighbours ------------------------------------------------------------------

@pytest.fixture
def copies(monkeypatch):
    """Every neighbour file the tools read in order to copy it."""
    seen = []
    for name in ("_copy_private", "backup_db"):
        def spy(src, dst, _real=getattr(bl, name)):
            seen.append(pathlib.Path(src).name)
            return _real(src, dst)
        monkeypatch.setattr(bl, name, spy)
    return seen


def test_unchanged_neighbour_files_are_never_copied(env, copies, monkeypatch):
    placed, real = [], ic._Run.place

    def place(self, src, rel, **kwargs):
        placed.append(rel)
        return real(self, src, rel, **kwargs)

    monkeypatch.setattr(ic._Run, "place", place)
    ic.run(NOW, **env)
    assert copies == [] and placed == []
    put(env["home"], "cos-hub/notes.txt", "more notes")
    ic.run(NOW, **env)
    assert copies == ["notes.txt"]
    assert placed == ["neighbours/cos-hub/dir/notes.txt"]
    ic.run(NOW, **env)                       # the set has it already
    assert copies == ["notes.txt"] and len(placed) == 1


def test_only_neighbour_files_that_differ_from_base_are_kept(env):
    ic.run(NOW, **env)
    assert not [r for r in set_files(env) if r.startswith("neighbours/")]
    put(env["home"], "cos-hub/notes.txt", "more notes")
    add_rows(env["home"] / "cos-hub" / "hub.db", "two")
    ic.run(NOW, **env)
    base = intraday(env) / "neighbours" / "cos-hub" / "dir"
    assert (base / "notes.txt").read_text() == "more notes"
    assert len(sql(base / "hub.db", "SELECT v FROM t")) == 2


def test_a_store_with_a_live_log_is_copied_only_once_written(env, copies):
    writer = sqlite3.connect(env["home"] / "cos-hub" / "hub.db")
    try:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("INSERT INTO t VALUES ('two')")
        writer.commit()
        make_generation(env, GEN2)
        copies.clear()
        ic.run(LATER, **env)
        assert copies == []                  # the base holds the log's rows
        writer.execute("INSERT INTO t VALUES ('three')")
        writer.commit()
        ic.run(LATER, **env)
        ic.run(LATER, **env)
    finally:
        writer.close()
    assert copies == ["hub.db"]
    copy = intraday(env) / "neighbours/cos-hub/dir/hub.db"
    assert len(sql(copy, "SELECT v FROM t")) == 3


def test_a_neighbour_file_gone_since_base_is_listed(env):
    (env["home"] / "cos-hub" / "notes.txt").unlink()
    state = ic.run(NOW, **env)
    listed = (intraday(env) / "DELETED.txt").read_text(encoding="utf-8")
    assert listed == "neighbours/cos-hub/dir/notes.txt\n"
    assert state["deleted"] == 1


def test_a_neighbour_file_now_excluded_is_not_listed_as_gone(env, monkeypatch):
    spec = dict(NEIGHBOUR, exclude=[".venv", "notes.txt"])
    monkeypatch.setattr(standby_config, "neighbours", lambda: [spec])
    assert ic.run(NOW, **env)["deleted"] == 0


def test_a_neighbour_store_that_fails_to_copy_is_not_placed(env, monkeypatch):
    add_rows(env["home"] / "cos-hub" / "hub.db", "two")
    ic.run(NOW, **env)
    add_rows(env["home"] / "cos-hub" / "hub.db", "three")
    monkeypatch.setattr(bl, "verify", lambda path: "row 1 missing")
    state = ic.run(NOW, **env)
    assert any("hub.db" in line for line in state["failures"])
    copy = intraday(env) / "neighbours/cos-hub/dir/hub.db"
    assert len(sql(copy, "SELECT v FROM t")) == 2


def test_a_neighbour_failure_keeps_the_copy_it_had(env, monkeypatch):
    put(env["home"], "cos-hub/notes.txt", "more notes")
    ic.run(NOW, **env)
    monkeypatch.setattr(bl, "backup_neighbour",
                        lambda *a, **k: ["cos-hub/notes.txt: unreadable"])
    state = ic.run(NOW, **env)
    assert state["failures"] == ["cos-hub/notes.txt: unreadable"]
    assert (intraday(env) / "neighbours/cos-hub/dir/notes.txt").is_file()


def test_the_venv_list_is_in_the_set_only_when_it_differs(env):
    put(env["home"], "cos-hub/.venv/bin/python")
    put(env["backups"] / GEN, "neighbours/cos-hub/venv-freeze.txt", "a==1\n")
    freeze, git = ["a==1\n"], env["command"]

    def command(cmd, **kwargs):
        if "freeze" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout=freeze[0], stderr="")
        return git(cmd, **kwargs)

    env["command"] = command
    listed = intraday(env) / "neighbours/cos-hub/venv-freeze.txt"
    ic.run(NOW, **env)
    assert not listed.exists()
    freeze[0] = "a==2\n"
    ic.run(NOW, **env)
    assert listed.read_text(encoding="utf-8") == "a==2\n"


# --- journals, vanished files and missing folders --------------------------------

def test_an_open_transactions_journal_never_reaches_the_set(env):
    store = env["repo"] / "services/options_svc/data/alert_log.db"
    add_rows(store, "one")                          # rollback journal, not WAL
    journals = [store, env["home"] / "cos-hub" / "hub.db"]
    writers = [sqlite3.connect(p, isolation_level=None) for p in journals]
    try:
        for writer in writers:
            writer.execute("BEGIN")
            writer.execute("INSERT INTO t VALUES ('uncommitted')")
        assert all(p.with_name(p.name + "-journal").is_file() for p in journals)
        state = ic.run(NOW, **env)
    finally:
        for writer in writers:
            writer.close()
    assert state["failures"] == [] and state["refused"] == 0
    assert not [r for r in set_files(env) if r.endswith("-journal")]


def vanishing(monkeypatch, name):
    """The file goes away between being chosen and being copied."""
    real = bl._copy_private

    def copy(src, dst):
        if pathlib.Path(src).name == name:
            pathlib.Path(src).unlink()
        return real(src, dst)

    monkeypatch.setattr(bl, "_copy_private", copy)


@pytest.mark.parametrize("rel", [
    "cos-hub/notes.txt",
    ".config/systemd/user/cos-hub.service",
    ".config/neuralstrike/claude.env",
])
def test_a_neighbour_file_that_vanishes_is_skipped(env, monkeypatch, rel):
    spec = dict(NEIGHBOUR, units=["cos-hub.service"],
                files=[".config/neuralstrike/claude.env"])
    monkeypatch.setattr(standby_config, "neighbours", lambda: [spec])
    put(env["home"], rel, "changed since base")
    vanishing(monkeypatch, pathlib.Path(rel).name)
    state = ic.run(NOW, **env)
    assert state["failures"] == []
    assert not [r for r in set_files(env) if r.startswith("neighbours/")]


def test_a_missing_neighbour_folder_is_not_delete_everything(env):
    put(env["home"], "cos-hub/notes.txt", "more notes")
    ic.run(NOW, **env)
    (env["home"] / "cos-hub").rename(env["home"] / "cos-hub.moved")
    state = ic.run(NOW, **env)
    assert any("cos-hub" in line and "missing" in line for line in state["failures"])
    assert state["deleted"] == 0
    assert (intraday(env) / "neighbours/cos-hub/dir/notes.txt").is_file()


def test_a_missing_units_folder_is_not_delete_everything(env, monkeypatch):
    spec = dict(NEIGHBOUR, units=["cos-hub.service"])
    monkeypatch.setattr(standby_config, "neighbours", lambda: [spec])
    put(env["backups"] / GEN, "neighbours/cos-hub/units/cos-hub.service", "[Unit]")
    put(env["home"], ".config/systemd/user/cos-hub.service", "[Unit] changed")
    ic.run(NOW, **env)
    (env["home"] / ".config").rename(env["home"] / "config.moved")
    state = ic.run(NOW, **env)
    assert any("units" in line and "missing" in line for line in state["failures"])
    assert state["deleted"] == 0
    assert (intraday(env) / "neighbours/cos-hub/units/cos-hub.service").is_file()


def test_a_gone_neighbour_file_is_not_counted_as_refused(env):
    put(env["backups"] / GEN, "neighbours/cos-hub/dir/.git/config", "x")
    state = ic.run(NOW, **env)
    assert state["refused"] == 0 and state["deleted"] == 0


# --- modes -----------------------------------------------------------------------

def test_what_the_set_holds_is_created_owner_only(env, monkeypatch):
    put(env["repo"], "shared/tokens.json", '{"changed": 1}')
    created, real = {}, os.open

    def spy(path, flags, mode=0o777, **kwargs):
        if str(path).endswith(".partial") and flags & os.O_CREAT:
            created[pathlib.Path(path).name] = mode
        return real(path, flags, mode, **kwargs)

    monkeypatch.setattr(ic.os, "open", spy)
    ic.run(NOW, **env)
    assert created["signals.db.partial"] == 0o600
    assert created["tokens.json.partial"] == 0o600


@pytest.mark.skipif(os.name == "nt", reason="Windows has no owner-only mode")
def test_the_copies_are_readable_by_their_owner_only(env):
    put(env["repo"], "shared/tokens.json", '{"changed": 1}')
    old = os.umask(0)
    try:
        ic.run(NOW, **env)
    finally:
        os.umask(old)
    for rel in ("db/" + SIGNALS, "files/shared/tokens.json"):
        assert (intraday(env) / rel).stat().st_mode & 0o777 == 0o600


# --- gamma -----------------------------------------------------------------------

def test_busy_gex_skips_gamma_and_keeps_the_rest(env, monkeypatch):
    monkeypatch.setattr(ig, "export", raise_(ig.GexBusy("locked")))
    state = ic.run(NOW, **env)
    assert "locked" in state["gex"]["skipped"] and state["stores"]
    assert state["failures"] == []


def test_gamma_skipped_too_often_is_a_failure(env, monkeypatch):
    monkeypatch.setattr(ig, "export", raise_(sqlite3.DatabaseError("malformed")))
    states = [ic.run(NOW, **env) for _ in range(3)]
    assert [s["gex"]["skips"] for s in states] == [1, 2, 3]
    assert states[1]["failures"] == []
    assert any(GEX in line for line in states[2]["failures"])


def test_a_missing_gex_store_is_skipped(env):
    (env["repo"] / GEX).unlink()
    state = ic.run(NOW, **env)
    assert state["gex"]["skipped"] and state["stores"]


def test_unnamed_gex_table_is_a_failure(env):
    sql(env["repo"] / GEX, "CREATE TABLE surprise (x)")
    state = ic.run(NOW, **env)
    assert any("surprise" in line for line in state["failures"])
    assert state["gex"]["unnamed_tables"] == ["surprise"]
    assert state["gex"]["skipped"]
    assert not (intraday(env) / "gex").exists()
    assert any("surprise" in line for line in env.lines)


def test_a_missing_gex_table_is_named(env):
    sql(env["repo"] / GEX, "DROP TABLE hiro_minutes")
    state = ic.run(NOW, **env)
    assert state["gex"]["missing_tables"] == ["hiro_minutes"]
    assert state["failures"] == []
    assert any("hiro_minutes" in line for line in env.lines)


def test_the_export_is_given_the_last_runs_block(env, monkeypatch):
    seen, real = [], ig.export

    def spy(src, gex_dir, **kwargs):
        seen.append(kwargs)
        return real(src, gex_dir, **kwargs)

    monkeypatch.setattr(ig, "export", spy)
    first = ic.run(NOW, **env)
    ic.run(NOW, **env)
    assert seen[0]["prior"] is None and seen[1]["prior"] == first["gex"]
    assert seen[0]["recheck_min"] == env["settings"]["rederive_window_min"]
    assert seen[0]["now"] == NOW


@pytest.mark.parametrize("why", [
    ig.GexBusy("locked"), sqlite3.DatabaseError("malformed")])
def test_a_skipped_gamma_run_keeps_the_piece_list(env, monkeypatch, why):
    first = ic.run(NOW, **env)["gex"]
    monkeypatch.setattr(ig, "export", raise_(why))
    for _ in range(2):
        block = ic.run(NOW, **env)["gex"]
        assert block["skipped"]
        for key in ("pieces", "last", "rows"):
            assert block[key] == first[key]


# --- a new base ------------------------------------------------------------------

def test_new_generation_starts_a_new_set_swapped_whole(env):
    ic.run(NOW, **env)
    ic.run(NOW, **env)
    put(intraday(env), "gex/closed-20261228-09.db", "for the old base")
    add_snapshot(env["repo"], epoch(29, 14, 0))
    make_generation(env, GEN2)
    state = ic.run(LATER, **env)
    assert (intraday(env) / "BASE").read_text().strip() == GEN2
    assert state["run_no"] == 1 and state["base"] == GEN2
    assert not (intraday(env) / "gex" / "closed-20261228-09.db").exists()
    assert not (env["backups"] / "intraday.next").exists()
    assert not (env["backups"] / "intraday.prev").exists()


def test_a_build_killed_on_a_new_base_leaves_the_old_set(env, monkeypatch):
    first = ic.run(NOW, **env)
    before = set_files(env)
    put(env["repo"], "webgui/data/settings.json", "later")
    make_generation(env, GEN2)
    monkeypatch.setattr(ic, "_copy_gamma", raise_(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        ic.run(LATER, **env)
    assert iset.read_state(intraday(env)) == first
    assert (intraday(env) / "BASE").read_text().strip() == GEN
    assert set_files(env) == before


def test_a_killed_swap_leaves_a_set_in_place(env, monkeypatch):
    ic.run(NOW, **env)
    ic._rename(intraday(env), env["backups"] / "intraday.prev")   # died mid swap
    monkeypatch.setattr(iset, "plain_files", raise_(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        ic.run(NOW, **env)
    assert iset.read_state(intraday(env))["base"] == GEN


def test_promoted_box_uses_the_last_synced_generation(env):
    gens = env["standby_generations"]
    gens.mkdir()
    ic._rename(env["backups"] / GEN, gens / GEN)
    (gens / GEN / "SYNCED").write_text("ok", encoding="utf-8")
    (gens / GEN2).mkdir()                                    # a night not finished
    state = ic.run(NOW, **env)
    assert state["base"] == GEN and state["failures"] == []


@pytest.mark.parametrize("own_name, synced_name, winner", [
    (GEN, GEN2, "synced"),      # an old generation of its own never wins
    (GEN2, GEN, "own"),
    (GEN, GEN, "own"),
])
def test_pick_base_takes_the_newest_of_both(tmp_path, own_name, synced_name, winner):
    own, synced = tmp_path / "backups", tmp_path / "generations"
    assert ic.pick_base(own, synced) is None
    put(synced, f"{synced_name}/SYNCED")
    put(own, f"{own_name}/{bl.OK_MARKER}")
    expected = own / own_name if winner == "own" else synced / synced_name
    assert ic.pick_base(own, synced) == expected


# --- STATE and GIT_HEAD ----------------------------------------------------------

def test_killed_between_snapshot_and_state_keeps_the_old_state(env, monkeypatch):
    first = ic.run(NOW, **env)
    add_rows(env["repo"] / SIGNALS, "two")
    real = iset.write_state
    monkeypatch.setattr(iset, "write_state", raise_(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        ic.run(NOW, **env)
    assert iset.read_state(intraday(env)) == first
    monkeypatch.setattr(iset, "write_state", real)
    assert ic.run(NOW, **env)["stores"][SIGNALS]["result"] == "ok"


def test_git_head_follows_a_promote(env):
    ic.run(NOW, **env)
    env.sha[0] = "b" * 40
    state = ic.run(NOW, **env)
    assert (intraday(env) / "GIT_HEAD").read_text().strip() == "b" * 40
    assert state["git_head"] == "b" * 40


def test_a_failed_git_is_a_failure(env):
    env["command"] = lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", "no")
    state = ic.run(NOW, **env)
    assert state["git_head"] is None
    assert any("GIT_HEAD" in line for line in state["failures"])


# --- one store's snapshot ----------------------------------------------------------

def snapshot(src, dst, timeout_s=30, pages=1, sleep_ms=0):
    return ic.snapshot_store(src, dst, pages=pages, sleep_ms=sleep_ms,
                             timeout_s=timeout_s)


@pytest.fixture
def store(tmp_path):
    path = tmp_path / "s.db"
    sql(path, "CREATE TABLE t (v BLOB)")
    for _ in range(20):
        sql(path, "INSERT INTO t VALUES (zeroblob(5000))")
    return path


def test_snapshot_returns_the_size_and_sleeps_between_steps(store, tmp_path,
                                                            monkeypatch):
    naps, beside = [], set()

    def nap(seconds):
        naps.append(seconds)
        beside.update(p.name for p in (tmp_path / "out").iterdir())

    monkeypatch.setattr(ic.time, "sleep", nap)
    dst = tmp_path / "out" / "s.db"
    assert snapshot(store, dst, sleep_ms=20) == dst.stat().st_size
    assert len(naps) > 1 and set(naps) == {0.02}
    assert beside == {"s.db.partial"}          # no journal beside it mid-copy
    assert sql(dst, "SELECT count(*) FROM t") == [(20,)]


def test_a_snapshot_past_its_time_leaves_the_previous_copy(store, tmp_path):
    dst = put(tmp_path, "out/s.db", "previous")
    with pytest.raises(ic.StoreTimeout):
        snapshot(store, dst, timeout_s=-1)
    assert dst.read_text() == "previous"
    assert [p.name for p in dst.parent.iterdir()] == ["s.db"]


def test_a_snapshot_that_fails_its_check_is_not_kept(store, tmp_path, monkeypatch):
    dst = put(tmp_path, "out/s.db", "previous")
    monkeypatch.setattr(ic, "_quick_check", lambda path: "row 1 missing")
    with pytest.raises(ic.SnapshotError, match="row 1 missing"):
        snapshot(store, dst)
    assert dst.read_text() == "previous"
    assert [p.name for p in dst.parent.iterdir()] == ["s.db"]


# --- main --------------------------------------------------------------------------

@pytest.mark.parametrize("state, code, expected", [
    ({"failures": [], "skipped": "off"}, 0, None),
    ({"failures": ["disk: 1 GiB free"]}, 1, "disk: 1 GiB free"),
    ({"failures": [], "base": GEN, "run_seconds": 2.5,
      "stores": {"a": {"result": "ok"}, "b": {"result": "unchanged"}},
      "gex": {"rows": {"snapshots": 3, "hiro_minutes": 4}}}, 0,
     f"intraday copy: ok base={GEN} stores=1/2 gex_rows=7 2.5s"),
])
def test_main_prints_one_line_and_exits_by_failures(monkeypatch, capsys, state,
                                                    code, expected):
    monkeypatch.setattr(ic, "run", lambda now, **kwargs: state)
    assert ic.main() == code
    printed = capsys.readouterr().out
    assert (expected in printed) if expected else printed == ""
