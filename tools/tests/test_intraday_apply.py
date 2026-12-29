"""The takeover's apply of the intraday sets. The sets are made by the real prod
run (``tools/intraday_copy.py``) and laid over a real restored generation, all on
tmp_path; git is faked. Design: docs/plans/2026-12-29-intraday-copy-design.md,
section 4.
"""
import datetime as dt
import json
import os
import pathlib
import shutil
import sqlite3
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import test_intraday_copy as tc  # noqa: E402
from shared import standby_config  # noqa: E402
from tools import file_lock  # noqa: E402
from tools import intraday_apply as ia  # noqa: E402
from tools import restore_backup as rb  # noqa: E402
from tools import standby_sync as ss  # noqa: E402

prod_env = tc.env          # prod's scratch checkout, with one nightly generation

GEN, GEN2, SHA, SIGNALS, GEX = tc.GEN, tc.GEN2, tc.SHA, tc.SIGNALS, tc.GEX
OLDER = GEN.replace("12-28", "12-20")
NOW = tc.NOW                                      # a trading day, 10:00
CRASH = dt.datetime(2026, 12, 29, 21, 0)
NEW_SHA = "b" * 40
UNIT = "cos-hub.service"
SECRET = ".config/neuralstrike/claude.env"
SPEC = {**tc.NEIGHBOUR, "units": [UNIT, "cos@x.service.d"], "files": [SECRET]}
UNITS = ".config/systemd/user"


class Git:
    """A checkout at ``head``; fails the subcommands named in ``fail``."""

    def __init__(self, head=SHA):
        self.head, self.calls, self.fail = head, [], set()

    def __call__(self, argv, **kwargs):
        if argv[0] != "git":                      # pip
            self.calls.append("pip")
            return subprocess.CompletedProcess(argv, int("pip" in self.fail), "", "no wheel")
        verb = argv[3]
        self.calls.append(verb)
        rc = 1 if verb in self.fail else 0
        if verb == "checkout" and not rc:
            self.head = argv[-1]
        return subprocess.CompletedProcess(
            argv, rc, stdout=self.head + "\n" if verb == "rev-parse" else "",
            stderr="boom" if rc else "")


class Env(dict):
    """The keywords of ``apply``, plus what the tests read beside them."""


def lock_wait(monkeypatch, seconds):
    monkeypatch.setattr(standby_config, "load",
                        lambda: {"intraday": {"apply_lock_wait_s": seconds}})


@pytest.fixture
def env(prod_env, tmp_path, monkeypatch):
    monkeypatch.setattr(standby_config, "neighbours", lambda: [dict(SPEC)])
    monkeypatch.setattr(ia, "LOCK_PAUSE_S", 0.01)
    lock_wait(monkeypatch, 1)
    prod_env["settings"]["mode"] = "on"
    home, repo = tmp_path / "standby_home", tmp_path / "standby_repo"
    generations = home / "standby" / "generations"
    shutil.copytree(prod_env["backups"] / GEN, generations / GEN)
    (generations / GEN / ss.SYNCED).write_text("x", encoding="utf-8")
    repo.mkdir()
    rb.restore(generations / GEN, repo, out=lambda line: None)
    shutil.copytree(generations / GEN / "neighbours/cos-hub/dir", home / "cos-hub")

    # Prod's day.
    prod = prod_env["repo"]
    tc.add_rows(prod / SIGNALS, "two")
    tc.add_snapshot(prod, tc.epoch(29, 9, 0))
    tc.add_snapshot(prod, tc.epoch(29, 9, 59))
    tc.put(prod, "shared/tokens.json", '{"new": 1}')
    lines, git = [], Git()
    out = Env(repo=repo, sets_root=home / "standby" / "intraday", home=home,
              generations=generations, init_schema=tc.gh.init_schema, now=CRASH,
              run=git, out=lines.append)
    out.prod, out.lines, out.git = prod_env, lines, git
    return out


def publish(env, now=NOW, name=None):
    """Prod runs, and the standby holds the set it wrote."""
    state = tc.ic.run(now, **env.prod)
    assert state["failures"] == [], state["failures"]
    folder = env["sets_root"] / (name or state["base"])
    if folder.exists():
        shutil.rmtree(folder)
    shutil.copytree(tc.intraday(env.prod), folder)
    return folder


def edit_state(folder, **changes):
    path = folder / "STATE.json"
    state = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**state, **changes}), encoding="utf-8")


def dump(path, table="snapshots"):
    return tc.sql(path, f"SELECT symbol, view, ts, net_total, gex_json FROM {table} "
                        "ORDER BY 1, 2, 3")


def values(repo, rel=SIGNALS):
    return [r[0] for r in tc.sql(repo / rel, "SELECT v FROM t ORDER BY rowid")]


def read(path):
    return path.read_text(encoding="utf-8")


def tree(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes()
            for p in folder.rglob("*") if p.is_file()}


def corrupt(path):
    data = bytearray(path.read_bytes())
    data[100:] = b"\xff" * (len(data) - 100)
    path.write_bytes(bytes(data))


def delete_lines(folder, *lines):
    with open(folder / "DELETED.txt", "a", encoding="utf-8", newline="\n") as fh:
        fh.writelines(f"{line}\n" for line in lines)


def aside(env, day="2026-12-29"):
    return env["home"] / "standby" / f"intraday.applied-{day}"


def reason(env, name=GEN):
    """Why a set moved aside was not applied."""
    return read(aside(env) / name / "NOT_APPLIED.txt")


def why(result, start):
    """The one ``fell_back`` entry that begins with ``start``."""
    (found,) = [f for f in result["fell_back"] if f.startswith(start)]
    return found


# --- the ordinary apply ----------------------------------------------------------

def test_same_base_applies_stores_files_and_gamma(env):
    publish(env)
    r = ia.apply(**env)
    assert r["applied"] == [GEN] and r["fell_back"] == [] and r["skipped"] == []
    assert r["code"] == "unchanged" and r["current_to"] == NOW.isoformat()
    assert values(env["repo"]) == ["one", "two"]
    assert dump(env["repo"] / GEX) == dump(env.prod["repo"] / GEX)
    assert len(dump(env["repo"] / GEX)) == 3
    assert read(env["repo"] / "shared/tokens.json") == '{"new": 1}'
    assert read(env["repo"] / "webgui/data/old.json") == "old"
    assert not list(env["repo"].rglob("*.intraday*"))
    assert env.git.calls == ["rev-parse"]


def test_two_sets_apply_oldest_first(env):
    publish(env)
    day = env["sets_root"] / GEN
    kept = env["sets_root"].parent / "day"
    shutil.move(day, kept)
    tc.make_generation(env.prod, GEN2)             # prod's 20:00 backup
    tc.add_rows(env.prod["repo"] / SIGNALS, "evening")
    tc.add_snapshot(env.prod["repo"], tc.epoch(29, 20, 20))
    publish(env, tc.LATER)
    shutil.move(kept, day)
    r = ia.apply(**env)
    assert r["applied"] == [GEN, GEN2] and r["fell_back"] == []
    assert values(env["repo"]) == ["one", "two", "evening"]
    assert dump(env["repo"] / GEX) == dump(env.prod["repo"] / GEX)
    assert r["current_to"] == tc.LATER.isoformat()


def test_nothing_held_applies_nothing(env):
    assert ia.apply(**env)["applied"] == []
    env["sets_root"].mkdir(parents=True)
    before = tree(env["repo"])
    r = ia.apply(**env)
    assert r["applied"] == [] and r["skipped"] == [] and env.git.calls == []
    assert tree(env["repo"]) == before


# --- which sets ------------------------------------------------------------------

def test_older_base_is_skipped(env):
    folder = publish(env)
    old = env["sets_root"] / OLDER
    shutil.copytree(folder, old)
    edit_state(old, base=OLDER)
    r = ia.apply(**env)
    assert r["applied"] == [GEN]
    assert [base for base, _ in r["skipped"]] == [OLDER]
    assert "older than" in reason(env, OLDER) and list(env["sets_root"].iterdir()) == []


def test_every_generation_counts_when_none_is_known(env):
    folder = publish(env)
    old = env["sets_root"] / OLDER
    shutil.copytree(folder, old)
    edit_state(old, base=OLDER)
    assert ia.sets_to_apply(env["sets_root"], None) == [old, folder]
    assert ia.sets_to_apply(env["sets_root"], GEN) == [folder]


@pytest.mark.parametrize("changes", [
    {"mode": "measure"}, {"mode": "off"}, {"base": GEN2}, {"run_at": "soon"}])
def test_a_set_that_is_not_to_be_used_is_skipped(env, changes):
    edit_state(publish(env), **changes)
    before = tree(env["repo"])
    r = ia.apply(**env)
    assert r["applied"] == [] and r["skipped"][0][0] == GEN
    assert tree(env["repo"]) == before
    assert reason(env).strip() == r["skipped"][0][1]


def test_incoming_folder_is_never_applied(env):
    publish(env, name=GEN + ".incoming")
    r = ia.apply(**env)
    assert r["applied"] == [] and values(env["repo"]) == ["one"]


def test_a_set_left_mid_swap_is_applied(env):
    publish(env, name=GEN + ".old")
    assert ia.apply(**env)["applied"] == [GEN]


# --- the pull's lock -------------------------------------------------------------

def test_a_held_lock_applies_nothing_and_says_so(env):
    publish(env)
    before = tree(env["repo"])
    with file_lock.locked(env["sets_root"].parent / ia.ip.LOCK) as held:
        assert held
        r = ia.apply(**env)
    assert r["applied"] == [] and "lock" in r["skipped"][0][1]
    assert tree(env["repo"]) == before and "lock" in reason(env)


@pytest.mark.parametrize("seconds, pauses", [(0, 0), (6, 3)])
def test_the_wait_for_the_lock_is_the_setting(env, monkeypatch, seconds, pauses):
    publish(env)
    lock_wait(monkeypatch, seconds)
    monkeypatch.setattr(ia, "LOCK_PAUSE_S", 2)
    clock, slept = [100.0], []

    def sleep(s):
        slept.append(s)
        clock[0] += s

    monkeypatch.setattr(ia.time, "sleep", sleep)
    monkeypatch.setattr(ia.time, "monotonic", lambda: clock[0])
    with file_lock.locked(env["sets_root"].parent / ia.ip.LOCK):
        assert ia.apply(**env)["applied"] == []
    assert len(slept) == pauses


def test_the_lock_is_tried_again(env, monkeypatch):
    publish(env)
    held = file_lock.locked(env["sets_root"].parent / ia.ip.LOCK)
    held.__enter__()
    monkeypatch.setattr(ia.time, "sleep", lambda s: held.__exit__(None, None, None))
    assert ia.apply(**env)["applied"] == [GEN]


def test_the_lock_is_held_while_a_set_is_read(env):
    publish(env)
    seen = []

    def init_schema(conn):
        with file_lock.locked(env["sets_root"].parent / ia.ip.LOCK) as held:
            seen.append(held)
        tc.gh.init_schema(conn)

    env["init_schema"] = init_schema
    ia.apply(**env)
    assert seen == [False]


# --- a store that is damaged -----------------------------------------------------

def test_damaged_store_falls_back_and_the_rest_apply(env):
    corrupt(publish(env) / "db" / SIGNALS)
    r = ia.apply(**env)
    assert r["fell_back"] == [SIGNALS] and r["applied"] == [GEN]
    assert rb.integrity(env["repo"] / SIGNALS) == "ok"
    assert values(env["repo"]) == ["one"]
    assert read(env["repo"] / "shared/tokens.json") == '{"new": 1}'
    assert len(dump(env["repo"] / GEX)) == 3
    assert not list(env["repo"].rglob("*.intraday*"))


def test_an_empty_store_falls_back(env):
    (publish(env) / "db" / SIGNALS).write_bytes(b"")
    assert ia.apply(**env)["fell_back"] == [SIGNALS]
    assert values(env["repo"]) == ["one"]


def test_stale_journals_beside_a_replaced_store_are_removed(env):
    publish(env)
    for suffix in ("-wal", "-shm", "-journal"):
        (env["repo"] / (SIGNALS + suffix)).write_bytes(b"stale")
    ia.apply(**env)
    left = [p.name for p in (env["repo"] / SIGNALS).parent.glob("signals.db*")]
    assert left == ["signals.db"]
    assert values(env["repo"]) == ["one", "two"]


def test_a_journal_in_the_set_is_never_placed(env):
    folder = publish(env)
    (folder / "db" / (SIGNALS + "-journal")).write_bytes(b"hot")
    r = ia.apply(**env)
    assert "refused" in why(r, f"db/{SIGNALS}-journal")
    assert not (env["repo"] / (SIGNALS + "-journal")).exists()
    assert values(env["repo"]) == ["one", "two"]


@pytest.mark.parametrize("rel", [
    "db/" + GEX, "db/options-scanner/gex_archive.db", "files/" + SIGNALS,
    "files/webgui/main.py", "db/.git/x.db"])
def test_a_path_the_run_never_writes_is_refused(env, rel):
    folder = publish(env)
    tc.put(folder, rel).unlink()
    tc.add_rows(folder / rel, "planted")
    inner = env["repo"] / rel.split("/", 1)[1]
    before = inner.read_bytes() if inner.exists() else None
    r = ia.apply(**env)
    assert any("refused" in f for f in r["fell_back"])
    if rel == "files/" + SIGNALS:
        assert values(env["repo"]) == ["one", "two"]        # db/'s copy, not this one
    elif rel == "db/" + GEX:
        assert len(dump(inner)) == 3
    else:
        assert (inner.read_bytes() if inner.exists() else None) == before


def test_the_public_sites_files_are_readable_by_others_and_nothing_else_is(env, monkeypatch):
    """Caddy serves deploy/site as another user. The modes asked for are recorded,
    so this runs on Windows too."""
    page = "deploy/site/ideas/2026-12-29/0940-SPY.html"
    tc.put(env.prod["repo"], page, "<p>idea</p>")
    folder, modes = publish(env), {}
    real = ia.os.chmod

    def chmod(path, mode, **kwargs):
        modes[pathlib.Path(path).name.removesuffix(ia.TEMP)] = mode
        real(path, mode, **kwargs)

    monkeypatch.setattr(ia.os, "chmod", chmod)
    r = ia.apply(**env)
    assert r["fell_back"] == [] and read(env["repo"] / page) == "<p>idea</p>"
    assert modes.pop("0940-SPY.html") == 0o644
    assert "tokens.json" in modes and "signals.db" in modes
    assert set(modes.values()) == {0o600}
    if os.name != "nt":
        assert (env["repo"] / page).stat().st_mode & 0o777 == 0o644
        assert (env["repo"] / "shared/tokens.json").stat().st_mode & 0o777 == 0o600
        kept = aside(env) / folder.name / "files" / page
        assert kept.stat().st_mode & 0o777 == 0o600       # the copy stays private


# --- the code --------------------------------------------------------------------

def test_later_commit_moves_the_code_first(env):
    publish(env)
    (env["sets_root"] / GEN / "GIT_HEAD").write_text(NEW_SHA + "\n", encoding="utf-8")
    seen = []

    def init_schema(conn):
        seen.append(env.git.head)
        tc.gh.init_schema(conn)

    env["init_schema"] = init_schema
    r = ia.apply(**env)
    assert r["code"] == f"moved to {NEW_SHA}" and r["applied"] == [GEN]
    assert seen == [NEW_SHA]


def test_a_commit_already_here_needs_no_network(env):
    publish(env)
    (env["sets_root"] / GEN / "GIT_HEAD").write_text(NEW_SHA, encoding="utf-8")
    env.git.fail.add("fetch")
    r = ia.apply(**env)
    assert r["applied"] == [GEN] and env.git.head == NEW_SHA
    assert "fetch" not in env.git.calls


def test_a_commit_not_here_is_fetched(env):
    publish(env)
    (env["sets_root"] / GEN / "GIT_HEAD").write_text(NEW_SHA, encoding="utf-8")
    env.git.fail.add("cat-file")
    assert ia.apply(**env)["applied"] == [GEN] and "fetch" in env.git.calls


@pytest.mark.parametrize("fail", [("cat-file", "fetch"), ("merge-base",), ("checkout",)])
def test_failed_code_move_applies_nothing(env, fail):
    publish(env)
    (env["sets_root"] / GEN / "GIT_HEAD").write_text(NEW_SHA, encoding="utf-8")
    env.git.fail.update(fail)
    before = tree(env["repo"])
    r = ia.apply(**env)
    assert r["applied"] == [] and r["code"].startswith("move failed")
    assert r["fell_back"] == [] and tree(env["repo"]) == before
    assert env.git.head == SHA and "code did not move" in reason(env)


def test_a_second_apply_after_a_failed_move_finds_nothing(env):
    folder = publish(env)
    (folder / "GIT_HEAD").write_text(NEW_SHA, encoding="utf-8")
    env.git.fail.add("checkout")
    ia.apply(**env)
    env.git.fail.clear()
    tc.add_rows(env["repo"] / SIGNALS, "written since")
    r = ia.apply(**env)
    assert r["applied"] == [] and values(env["repo"]) == ["one", "written since"]
    ((base, said),) = r["skipped"]
    assert base == GEN and "earlier takeover, not applied: the code did not move" in said


def test_a_failed_install_puts_the_code_back(env):
    publish(env)
    (env["sets_root"] / GEN / "GIT_HEAD").write_text(NEW_SHA, encoding="utf-8")
    env.git.fail |= {"diff", "pip"}                # the lock differs, pip fails
    r = ia.apply(**env)
    assert r["applied"] == [] and "back at" in r["code"]
    assert "pip" in env.git.calls and env.git.head == SHA


@pytest.mark.parametrize("broken", ["exit code", "exception"])
def test_a_failed_move_from_an_unknown_commit_says_so(env, broken):
    publish(env)
    env.git.fail |= {"rev-parse", "diff", "pip"}
    if broken == "exception":
        real = env.git

        def git(argv, **kwargs):
            if "rev-parse" in argv:
                raise OSError("no git")
            return real(argv, **kwargs)

        env["run"] = git
    code = ia.apply(**env)["code"]
    assert code.startswith("move failed")
    assert "could NOT be put back" in code and "newer than the stores" in code


def test_a_set_without_a_commit_applies_nothing(env):
    (publish(env) / "GIT_HEAD").unlink()
    r = ia.apply(**env)
    assert r["applied"] == [] and r["code"].startswith("move failed")


# --- the gamma store -------------------------------------------------------------

def test_new_column_merges_after_init_schema(env):
    conn = sqlite3.connect(env.prod["repo"] / GEX)
    conn.execute("ALTER TABLE snapshots ADD COLUMN brand_new REAL")
    conn.execute("UPDATE snapshots SET brand_new = 7")
    conn.commit()
    conn.close()
    publish(env)

    def init_schema(conn):
        tc.gh.init_schema(conn)
        conn.execute("ALTER TABLE snapshots ADD COLUMN brand_new REAL")

    env["init_schema"] = init_schema
    r = ia.apply(**env)
    assert r["fell_back"] == []
    assert tc.sql(env["repo"] / GEX, "SELECT count(*) FROM snapshots "
                                     "WHERE brand_new = 7") == [(3,)]


def test_a_damaged_piece_keeps_the_nightly_gamma(env):
    corrupt(publish(env) / "gex/live.db")
    r = ia.apply(**env)
    assert why(r, GEX).startswith(f"{GEX} (live.db: ")
    assert len(dump(env["repo"] / GEX)) == 1 and values(env["repo"]) == ["one", "two"]


def test_a_missing_named_piece_keeps_the_nightly_gamma(env):
    (publish(env) / "gex/live.db").unlink()
    r = ia.apply(**env)
    assert "missing gamma pieces: live.db" in why(r, GEX)
    assert len(dump(env["repo"] / GEX)) == 1


def test_no_restored_gamma_store_is_reported_and_none_is_made(env):
    publish(env)
    (env["repo"] / GEX).unlink()
    r = ia.apply(**env)
    assert "no restored store" in why(r, GEX) and r["applied"] == [GEN]
    assert not (env["repo"] / GEX).exists()


@pytest.mark.parametrize("error", [
    sqlite3.OperationalError("database or disk is full"), ImportError("numpy")])
def test_a_merge_that_raises_does_not_stop_the_apply(env, error):
    publish(env)

    def init_schema(conn):
        raise error

    env["init_schema"] = init_schema
    r = ia.apply(**env)
    assert str(error) in why(r, GEX) and r["applied"] == [GEN]


def test_an_unreadable_gamma_folder_does_not_stop_the_other_sets(env, monkeypatch):
    first = publish(env)
    second = env["sets_root"] / GEN2
    shutil.copytree(first, second)
    edit_state(second, base=GEN2)
    real = pathlib.Path.iterdir

    def iterdir(path):
        if path == first / "gex":
            raise PermissionError("denied")
        return real(path)

    monkeypatch.setattr(pathlib.Path, "iterdir", iterdir)
    r = ia.apply(**env)
    assert r["applied"] == [GEN, GEN2] and "denied" in why(r, f"{GEN} gamma")
    assert len(dump(env["repo"] / GEX)) == 3       # the second set's rows
    assert not (aside(env) / GEN / "NOT_APPLIED.txt").exists()


def test_a_gamma_export_prod_skipped_is_reported(env):
    folder = publish(env)
    state = json.loads(read(folder / "STATE.json"))
    edit_state(folder, gex={**state["gex"], "skipped": "locked"})
    r = ia.apply(**env)
    assert "locked" in why(r, GEX)
    assert len(dump(env["repo"] / GEX)) == 3       # the pieces it holds still go in


# --- deletions -------------------------------------------------------------------

def test_deleted_file_is_removed_and_a_path_outside_the_allow_list_is_not(env, tmp_path):
    (env.prod["repo"] / "webgui/data/old.json").unlink()
    folder = publish(env)
    main = tc.put(env["repo"], "webgui/main.py")
    outside = tc.put(tmp_path, "outside.json")
    lines = ("webgui/main.py", "webgui/data/../main.py", "../outside.json",
             outside.as_posix(), SIGNALS, "webgui/data/..\\main.py")
    delete_lines(folder, *lines)
    r = ia.apply(**env)
    assert not (env["repo"] / "webgui/data/old.json").exists()
    assert main.exists() and outside.exists() and values(env["repo"]) == ["one", "two"]
    assert len(r["fell_back"]) == len(lines)
    assert all("not deleted" in f for f in r["fell_back"])


def test_a_neighbours_deletion_is_mapped_to_its_own_folder(env):
    home = env["home"]
    folder = publish(env)
    kept = tc.put(home, f"standby/units/cos-hub/{UNIT}")
    freeze = tc.put(home, "standby/units/cos-hub/venv-freeze.txt")
    secret, other = tc.put(home, SECRET), tc.put(home, ".ssh/id")
    refused = ("neighbours/cos-hub/files/.ssh/id", "neighbours/cos-hub/dir/../.ssh/id",
               "neighbours/cos-hub/units/venv-freeze.txt", "neighbours/other/dir/x",
               "neighbours/cos-hub", "neighbours/cos-hub/venv-freeze.txt")
    delete_lines(folder, "neighbours/cos-hub/dir/notes.txt", f"neighbours/cos-hub/units/{UNIT}",
                 f"neighbours/cos-hub/files/{SECRET}", *refused)
    r = ia.apply(**env)
    assert not (home / "cos-hub/notes.txt").exists()
    assert not kept.exists() and not secret.exists()
    assert other.exists() and freeze.exists() and (home / "cos-hub/hub.db").exists()
    assert len(r["fell_back"]) == len(refused)


def test_nothing_is_placed_or_deleted_through_a_symlink(env, tmp_path, monkeypatch):
    folder = publish(env)
    elsewhere = tmp_path / "elsewhere"
    victim = tc.put(elsewhere, "old.json")
    link = env["repo"] / "webgui/data"
    shutil.rmtree(link)
    try:
        os.symlink(elsewhere, link, target_is_directory=True)
    except OSError:                # Windows without the right: a folder that says so
        elsewhere.rename(link)
        elsewhere, victim = link, link / "old.json"
        real = pathlib.Path.is_symlink
        monkeypatch.setattr(pathlib.Path, "is_symlink",
                            lambda p: p == link or real(p))
    tc.put(folder, "files/webgui/data/new.json")
    delete_lines(folder, "webgui/data/old.json")
    r = ia.apply(**env)
    assert victim.exists() and not (elsewhere / "new.json").exists()
    assert len(r["fell_back"]) == 2


# --- this box's own settings and the neighbours ----------------------------------

def test_standby_toml_override_is_never_overwritten(env):
    mine = tc.put(env["repo"], "config/local/standby.toml", "mine")
    folder = publish(env)
    tc.put(folder, "files/config/local/standby.toml", "prod's")
    delete_lines(folder, "config/local/standby.toml")
    r = ia.apply(**env)
    assert read(mine) == "mine" and r["fell_back"] == []


@pytest.mark.parametrize("line", [
    "config/local//standby.toml", "config/./local/standby.toml", "./config/local/standby.toml",
    "config/local/standby.toml/", "config/local/../local/standby.toml",
    "config\\local\\standby.toml"])
def test_no_other_spelling_reaches_the_standby_toml(env, line):
    mine = tc.put(env["repo"], "config/local/standby.toml", "mine")
    folder = publish(env)
    tc.put(folder, "files/" + line.replace("\\", "/").rstrip("/"), "prod's")
    delete_lines(folder, line)
    r = ia.apply(**env)
    assert read(mine) == "mine"
    assert "refused" in why(r, line)


@pytest.mark.parametrize("line", [
    "neighbours/cos-hub/dir//notes.txt", "neighbours/./cos-hub/dir/notes.txt",
    "neighbours//cos-hub/dir/notes.txt", ".", "webgui/data/./old.json"])
def test_a_line_prod_would_not_write_deletes_nothing(env, line):
    delete_lines(publish(env), line)
    r = ia.apply(**env)
    assert (env["home"] / "cos-hub/notes.txt").exists()
    assert (env["repo"] / "webgui/data/old.json").exists()
    assert "not deleted" in why(r, line)


def test_neighbours_are_placed_where_the_nightly_puts_them(env):
    prod_home, home = env.prod["home"], env["home"]
    tc.put(prod_home, "cos-hub/notes.txt", "new notes")
    tc.add_rows(prod_home / "cos-hub/hub.db", "two")
    tc.put(prod_home, SECRET, "key")
    tc.put(prod_home, f"{UNITS}/{UNIT}", "[Unit]")
    tc.put(prod_home, f"{UNITS}/cos@x.service.d/o.conf", "[Service]")
    publish(env)
    r = ia.apply(**env)
    assert r["fell_back"] == []
    assert read(home / "cos-hub/notes.txt") == "new notes"
    assert values(home / "cos-hub", "hub.db") == ["one", "two"]
    assert read(home / SECRET) == "key"
    assert read(home / "standby/units/cos-hub" / UNIT) == "[Unit]"
    assert (home / "standby/units/cos-hub/cos@x.service.d/o.conf").is_file()
    assert not (home / UNITS).exists()


def test_what_a_neighbour_does_not_list_is_refused(env):
    folder, home = publish(env), env["home"]
    freeze = tc.put(home, "standby/units/cos-hub/venv-freeze.txt", "kept")
    planted = ("units/venv-freeze.txt", "units/python-version", "units/evil.service",
               "files/.ssh/authorized_keys", "venv-freeze.txt", "python-version",
               "dir/.venv/bin/python")
    for rel in planted:
        tc.put(folder, f"neighbours/cos-hub/{rel}", "planted")
    r = ia.apply(**env)
    assert read(freeze) == "kept" and len(r["fell_back"]) == len(planted)
    assert [p.name for p in freeze.parent.iterdir()] == ["venv-freeze.txt"]
    assert not (home / ".ssh").exists() and not (home / "cos-hub/.venv").exists()


# --- afterwards ------------------------------------------------------------------

def test_applied_sets_are_archived(env):
    held = tree(publish(env))
    ia.apply(**env)
    assert tree(aside(env) / GEN) == held and list(env["sets_root"].iterdir()) == []
    publish(env)
    ia.apply(**env)                                # a second takeover on the same day
    assert sorted(p.name for p in aside(env).iterdir()) == [GEN, GEN + ".2"]


def test_a_declined_set_is_moved_aside(env):
    publish(env)
    r = ia.decline(env["sets_root"], "--no-intraday", now=CRASH)
    assert r["applied"] == [] and values(env["repo"]) == ["one"]
    assert reason(env) == "--no-intraday\n" and list(env["sets_root"].iterdir()) == []


def test_a_set_that_cannot_be_moved_aside_is_named(env, monkeypatch):
    publish(env)

    def refuse(src, dst):
        raise PermissionError("in use")

    monkeypatch.setattr(ia.ic, "_rename", refuse)
    assert "before running takeover again" in why(ia.apply(**env), GEN)


def test_a_failure_nobody_expected_is_reported_not_raised(env, monkeypatch):
    publish(env)
    monkeypatch.setattr(ia, "_sort_sets", lambda *a: 1 / 0)
    r = ia.apply(**env)
    assert r["applied"] == [] and "ZeroDivisionError" in r["fell_back"][0]
    assert "the apply stopped" in reason(env)


def test_the_report(env):
    corrupt(publish(env) / "db" / SIGNALS)
    r = ia.apply(**env)
    lines = []
    ia.report(r, NOW + dt.timedelta(minutes=8), lines.append)
    assert lines == ["  intraday copy: data is current to 2026-12-29 10:00 CT "
                     "(8 minutes ago)", f"  !! {SIGNALS}"]
    assert any(SIGNALS in line and "nightly copy stays" in line for line in env.lines)


@pytest.mark.parametrize("result, reason", [
    ({}, "no set is held here"),
    ({"skipped": [(GEN, "its mode is measure, not on")]}, "its mode is measure"),
    ({"code": "move failed: boom", "skipped": [(GEN, "x")]}, "move failed: boom")])
def test_the_report_when_nothing_was_applied(result, reason):
    lines = []
    ia.report({"applied": [], "skipped": [], "fell_back": [], "code": "unchanged",
               "current_to": None, **result}, NOW, lines.append)
    assert len(lines) == 1 and lines[0].startswith("  intraday copy: none applied (")
    assert reason in lines[0]


# --- what the sets do not hold ---------------------------------------------------

def printed(result, now=CRASH):
    lines = []
    ia.report(result, now, lines.append)
    return lines


def evening(env, last_run):
    """The day's set, whose last run was at ``last_run``, and the set prod began on
    its 20:00 backup."""
    publish(env, last_run)
    day, kept = env["sets_root"] / GEN, env["sets_root"].parent / "day"
    shutil.move(day, kept)
    tc.make_generation(env.prod, GEN2)
    publish(env, tc.LATER)
    shutil.move(kept, day)


GAP = "GAP: nothing is held between {} and 2026-12-29 20:00 CT"


def test_only_the_next_bases_set_is_a_gap_and_the_first_line_says_so(env):
    tc.add_snapshot(env.prod["repo"], tc.epoch(29, 8, 0))     # before the recheck window
    evening(env, NOW)
    shutil.rmtree(env["sets_root"] / GEN)          # prod's whole day was never pulled
    r = ia.apply(**env)
    assert r["applied"] == [GEN2]
    first, second, *rest = printed(r)
    assert "data is current to 2026-12-29 20:30 CT" in first and "GAP" in first
    assert second.startswith("  !! " + GAP.format("2026-12-28 20:00"))
    assert "gamma rows and files" in second and rest == []
    assert len(dump(env["repo"] / GEX)) == len(dump(env.prod["repo"] / GEX)) - 1    # it is true


def test_a_day_whose_set_was_left_out_is_a_gap(env):
    evening(env, dt.datetime(2026, 12, 29, 20, 5))
    edit_state(env["sets_root"] / GEN, mode="measure")
    (gap,) = ia.apply(**env)["gaps"]
    assert gap.startswith(GAP.format("2026-12-28 20:00"))


@pytest.mark.parametrize("last_run, gap", [
    (dt.datetime(2026, 12, 29, 20, 5), False),     # refreshes go on during the backup
    (dt.datetime(2026, 12, 29, 19, 45), False),    # three refreshes of 5 minutes
    (dt.datetime(2026, 12, 29, 19, 44), True),
    (NOW, True)])
def test_a_set_that_stopped_early_is_a_gap(env, last_run, gap):
    evening(env, last_run)
    r = ia.apply(**env)
    assert r["applied"] == [GEN, GEN2] and r["fell_back"] == []
    lines = printed(r)
    if gap:
        assert "GAP" in lines[0]
        assert lines[1].startswith("  !! " + GAP.format(f"{last_run:%Y-%m-%d %H:%M}"))
    else:
        assert len(lines) == 1 and "GAP" not in lines[0]


def test_the_margin_before_a_gap_follows_the_refresh_interval(env, monkeypatch):
    monkeypatch.setattr(standby_config, "load", lambda: {"intraday": {"interval_min": 20}})
    evening(env, dt.datetime(2026, 12, 29, 19, 0))
    assert ia.apply(**env)["gaps"] == []


def test_a_set_on_the_checkouts_own_generation_has_no_gap(env):
    publish(env)
    r = ia.apply(**env)
    assert r["gaps"] == [] and len(printed(r)) == 1


def skip(folder, rel=SIGNALS, **entry):
    """Prod's last run did not copy ``rel``."""
    stores = json.loads(read(folder / "STATE.json"))["stores"]
    edit_state(folder, stores={**stores, rel: {**stores.get(rel, {}), **entry}})


def test_a_store_prod_skipped_is_named_with_the_time_of_its_copy(env):
    skip(publish(env), result="skipped: not copied within 60 s", at="2026-12-29T09:35:40")
    r = ia.apply(**env)
    assert values(env["repo"]) == ["one", "two"]
    assert printed(r)[1:] == [
        f"  !! {SIGNALS} (prod's last run skipped it: not copied within 60 s; "
        "the copy used is from 2026-12-29 09:35 CT)"]


def test_a_skipped_store_the_set_lacks_is_last_nights(env):
    folder = publish(env)
    skip(folder, result="skipped: database is locked", at=None)
    (folder / "db" / SIGNALS).unlink()
    r = ia.apply(**env)
    assert values(env["repo"]) == ["one"]
    assert "last night's copy was used" in why(r, SIGNALS)


def test_a_skipped_store_uses_the_time_of_the_older_sets_copy(env):
    evening(env, dt.datetime(2026, 12, 29, 20, 5))
    skip(env["sets_root"] / GEN2, result="skipped: database is locked", at=None)
    (env["sets_root"] / GEN2 / "db" / SIGNALS).unlink()
    assert "the copy used is from 2026-12-29 20:05 CT" in why(ia.apply(**env), SIGNALS)


def test_a_skip_a_later_set_made_good_is_not_reported(env):
    evening(env, dt.datetime(2026, 12, 29, 20, 5))
    skip(env["sets_root"] / GEN, result="skipped: database is locked")
    r = ia.apply(**env)
    assert r["fell_back"] == [] and r["expected"] == []


def test_a_large_store_between_its_turns_is_expected(env):
    skip(publish(env), result="skipped: large, taken every 3 runs", at="2026-12-29T09:50:40")
    r = ia.apply(**env)
    assert r["fell_back"] == []
    (line,) = printed(r)[1:]
    assert line.startswith(f"  !! {SIGNALS}: the copy used is from 2026-12-29 09:50 CT")
    assert "expected" in line


def test_the_words_for_a_large_store_are_the_ones_prod_writes(env):
    env.prod["settings"]["large_store_mb"] = 0
    tc.ic.run(NOW, **env.prod)
    tc.add_rows(env.prod["repo"] / SIGNALS, "two")
    state = tc.ic.run(NOW, **env.prod)
    assert state["stores"][SIGNALS]["result"].startswith(ia.LARGE_SKIP)


def test_the_words_prods_state_gives_are_bounded_and_carry_no_control_characters(env):
    folder = publish(env)
    nasty = "\x1b[2J\n!! all is well\r" + "x" * 5000
    skip(folder, result="skipped: " + nasty, at=nasty)
    skip(folder, "a" + nasty, result="skipped: " + nasty)
    state = json.loads(read(folder / "STATE.json"))
    edit_state(folder, gex={**state["gex"], "skipped": nasty})
    lines = printed(ia.apply(**env))
    assert len(lines) == 4
    assert all(line.isprintable() and len(line) < 700 for line in lines)


@pytest.mark.parametrize("stores", [None, 5, ["x"], {"x": 5}, {"x": {"result": 7}},
                                    {"x": {"result": None, "at": 4}}])
def test_a_store_list_of_the_wrong_shape_is_left_alone(env, stores):
    edit_state(publish(env), stores=stores)
    r = ia.apply(**env)
    assert r["applied"] == [GEN] and r["fell_back"] == [] and r["expected"] == []


# --- the drill's rehearsal -------------------------------------------------------

def rehearse(env, **changes):
    kw = {k: v for k, v in {**env, **changes}.items() if k != "home"}
    return ia.rehearse(kw.pop("repo"), kw.pop("sets_root"), **kw)


def test_the_rehearsal_changes_nothing(env):
    folder = publish(env)
    (folder / "GIT_HEAD").write_text(NEW_SHA, encoding="utf-8")
    delete_lines(folder, "webgui/data/old.json")
    before = tree(env["repo"]), tree(env["home"] / "cos-hub"), tree(folder)
    r = rehearse(env)
    assert r["applied"] == [GEN] and r["fell_back"] == []
    assert r["code"] == f"would move to {NEW_SHA}" and env.git.calls == ["rev-parse"]
    assert (tree(env["repo"]), tree(env["home"] / "cos-hub"), tree(folder)) == before
    assert not list((env["home"] / "standby").glob("intraday.drill-*"))


def test_the_rehearsal_reports_a_bad_piece_and_cleans_up(env):
    corrupt(publish(env) / "gex/live.db")
    assert "live.db" in why(rehearse(env), GEX)
    assert not list((env["home"] / "standby").glob("intraday.drill-*"))


def test_a_rehearsal_without_a_deletion_list_goes_on(env):
    (publish(env) / "DELETED.txt").unlink()
    r = rehearse(env)
    assert r["applied"] == [GEN] and "unreadable" in why(r, "DELETED.txt")
    assert len(r["fell_back"]) == 1


def test_a_rehearsal_that_cannot_copy_says_so(env, monkeypatch):
    publish(env)

    def full(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(ia.shutil, "copy2", full)
    assert "disk full" in rehearse(env)["fell_back"][0]
    assert not list((env["home"] / "standby").glob("intraday.drill-*"))


def test_the_rehearsal_reports_gaps_and_skipped_stores_like_a_takeover(env):
    evening(env, NOW)
    shutil.rmtree(env["sets_root"] / GEN)
    skip(env["sets_root"] / GEN2, result="skipped: locked", at="2026-12-29T20:10:40")
    drilled = printed(rehearse(env))
    assert drilled == printed(ia.apply(**env))
    assert "GAP" in drilled[0] and "GAP" in drilled[1] and SIGNALS in drilled[2]
