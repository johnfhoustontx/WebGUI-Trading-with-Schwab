"""The standby's pull of prod's intraday set. The set it pulls is made by the real
prod run (``tools/intraday_copy.py``) on tmp_path; rsync, git and the push are
faked. Design: docs/plans/2026-12-29-intraday-copy-design.md, section 3.
"""
import datetime as dt
import json
import os
import pathlib
import shutil
import sqlite3
import stat
import subprocess
import sys
import time

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import test_intraday_copy as tc  # noqa: E402
from shared import standby_config  # noqa: E402
from shared.standby_config import Identity  # noqa: E402
from tools import file_lock  # noqa: E402
from tools import intraday_pull as ip  # noqa: E402
from tools import standby_status  # noqa: E402
from tools import standby_sync as ss  # noqa: E402

prod_env = tc.env          # prod's scratch checkout, with one nightly generation

GEN, GEN2 = tc.GEN, tc.GEN2
OLDER = GEN.replace("12-28", "12-20")
NOW = tc.NOW                                     # a trading day, 10:00
PROD_AGAIN = NOW + dt.timedelta(minutes=5)
LATER = NOW + dt.timedelta(minutes=6)
NIGHT = dt.datetime(2026, 12, 29, 22, 0)
SIGNALS_IN_SET = f"db/{tc.SIGNALS}"
MINUTE = dt.timedelta(minutes=1)


class FakeRemote:
    """Prod's ``~/backups/intraday`` as the read-only key shows it."""

    def __init__(self, src):
        self.src = src
        self.down = False
        self.fetch_error = None
        self.before_copy = self.after_copy = None     # prod writing mid-fetch
        self.calls = []

    def intraday_state(self):
        self.calls.append("state")
        if self.down:
            raise ss.SyncError("the peer did not answer")
        path = self.src / "STATE.json"
        return path.read_text(encoding="utf-8") if path.is_file() else None

    def fetch_intraday(self, dest, basis):
        self.calls.append(("fetch", dest.name, basis.name if basis else None))
        if self.fetch_error:
            dest.mkdir(parents=True, exist_ok=True)
            (dest / "BASE").write_text("half", encoding="utf-8")
            raise self.fetch_error
        if dest.exists():
            shutil.rmtree(dest)
        if self.before_copy:
            self.before_copy()
        shutil.copytree(self.src, dest,
                        ignore=shutil.ignore_patterns("*.partial", "*-wal", "*-shm"))
        if self.after_copy:
            self.after_copy()
        return 1


class Git:
    """Records argv; fails the git subcommands named in ``fail``."""

    def __init__(self):
        self.calls = []
        self.fail = set()

    def __call__(self, argv, **kwargs):
        assert argv[0] == "git", argv
        self.calls.append(argv[3])
        rc = 1 if argv[3] in self.fail else 0
        return subprocess.CompletedProcess(argv, rc, stdout="", stderr="boom" if rc else "")


class Env(dict):
    """The keywords of ``run``, plus what the tests read beside them."""


def add_blob(path, size):
    tc.sql(path, "CREATE TABLE IF NOT EXISTS big (v BLOB)")
    tc.sql(path, "INSERT INTO big VALUES (?)", b"x" * size)


@pytest.fixture
def env(prod_env, tmp_path):
    add_blob(prod_env["repo"] / tc.SIGNALS, 100_000)
    tc.ic.run(NOW, **prod_env)
    home, repo = tmp_path / "standby_home", tmp_path / "standby_repo"
    home.mkdir()
    repo.mkdir()
    sent, git = [], Git()
    out = Env(identity=Identity("vps3", "standby", False),
              remote=FakeRemote(tc.intraday(prod_env)), home=home, repo=repo,
              settings=dict(standby_config.DEFAULTS["intraday"], mode="measure"),
              sync={"shrink_stores": [tc.SIGNALS], "max_shrink_pct": 50},
              run_cmd=git, send=lambda title, lines: sent.append((title, lines)))
    out.prod, out.sent, out.git = prod_env, sent, git
    return out


def pulled(env):
    return env["home"] / "standby" / "intraday"


def accepted(env, base=GEN):
    return pulled(env) / base


def folders(env):
    return sorted(p.name for p in pulled(env).iterdir()) if pulled(env).is_dir() else []


def snapshot(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes()
            for p in folder.rglob("*") if p.is_file()}


def saved(env):
    return standby_status.read(env["home"])["intraday"]


def prod_runs(env, when=PROD_AGAIN):
    tc.ic.run(when, **env.prod)


def edit_state(env, **changes):
    path = env["remote"].src / "STATE.json"
    state = json.loads(path.read_text(encoding="utf-8"))
    state.update(changes)
    path.write_text(json.dumps(state), encoding="utf-8")


# --- the ordinary pull ---------------------------------------------------------

def test_idle_without_a_prod_set(env):
    env["remote"].src = env["home"] / "nothing"
    b = ip.run(NOW, **env)
    assert b["result"] == "idle" and b["reason"] == "prod publishes no intraday set"
    assert env["remote"].calls == ["state"] and folders(env) == []
    assert saved(env) == b


def test_first_pull_is_accepted(env):
    b = ip.run(NOW, **env)
    assert b["result"] == "accepted", b["reason"]
    assert (accepted(env) / "STATE.json").is_file()
    assert folders(env) == [GEN] and b["sets"] == [GEN]
    assert b["base"] == GEN and b["mode"] == "measure"
    assert b["accepted_state_at"] == NOW.isoformat(timespec="seconds")
    assert b["attempt_at"] == NOW.isoformat(timespec="seconds")
    assert b["unreachable_since"] is None and b["silent_alerted"] is False
    assert env.git.calls == ["fetch", "merge-base"]
    assert env["remote"].calls[1] == ("fetch", GEN + ".incoming", None)


def test_the_accepted_copy_is_the_basis_and_a_seen_commit_is_not_fetched(env):
    ip.run(NOW, **env)
    env.git.calls.clear()
    prod_runs(env)
    b = ip.run(LATER, **env)
    assert b["result"] == "accepted", b["reason"]
    assert env["remote"].calls[-2:] == [("fetch", GEN + ".incoming", GEN), "state"]
    assert env.git.calls == [] and folders(env) == [GEN]
    assert b["accepted_state_at"] == PROD_AGAIN.isoformat(timespec="seconds")


def test_same_state_is_unchanged(env):
    ip.run(NOW, **env)
    before = snapshot(accepted(env))
    (pulled(env) / (GEN + ".incoming")).mkdir()
    env["remote"].calls.clear()
    b = ip.run(LATER, **env)
    assert b["result"] == "unchanged" and folders(env) == [GEN]
    assert env["remote"].calls == ["state"] and snapshot(accepted(env)) == before


def test_pull_keeps_the_syncs_keys(env):
    standby_status.update(env["home"],
                          lambda s: s.update(result="synced", generation=GEN))
    ip.run(NOW, **env)
    status = standby_status.read(env["home"])
    assert status["result"] == "synced" and status["generation"] == GEN
    assert status["intraday"]["result"] == "accepted"


def test_promoted_box_refuses(env):
    env["identity"] = Identity("vps3", "prod", False)
    b = ip.run(NOW, **env)
    assert b["result"] == "refused" and b["reason"] == "this box has been promoted"
    assert env["remote"].calls == [] and folders(env) == []


# --- refusals ------------------------------------------------------------------

def plant(rel):
    def damage(env):
        tc.put(env["remote"].src, rel, "boo")
    return damage


def corrupt(rel):
    def damage(env):
        (env["remote"].src / rel).write_bytes(tc.bl.SQLITE_MAGIC + bytes([7]) * 4000)
    return damage


def shrink(rel):
    def damage(env):
        path = env["remote"].src / rel
        path.unlink()
        tc.add_rows(path, "small")
    return damage


def older_base(env):
    edit_state(env, base=OLDER)
    (env["remote"].src / "BASE").write_text(OLDER + "\n", encoding="utf-8")


def bad_commit(env):
    (env["remote"].src / "GIT_HEAD").write_text("nope\n", encoding="utf-8")


def commit_off_main(env):
    (env["remote"].src / "GIT_HEAD").write_text("b" * 40 + "\n", encoding="utf-8")
    env.git.fail.add("merge-base")


def git_fetch_fails(env):
    (env["remote"].src / "GIT_HEAD").write_text("b" * 40 + "\n", encoding="utf-8")
    env.git.fail.add("fetch")


def no_git_head(env):
    (env["remote"].src / "GIT_HEAD").unlink()


def mixed(env):
    (env["remote"].src / "BASE").write_text(GEN2 + "\n", encoding="utf-8")


def bad_piece(env):
    (env["remote"].src / "gex" / "live.db").write_bytes(b"not a database at all" * 99)


@pytest.mark.parametrize("damage,word", [
    (plant("files/tools/evil.py"), "path files/tools/evil.py"),
    (plant("evil.sh"), "path evil.sh"),
    (plant("neighbours/stranger/dir/a.txt"), "path neighbours/stranger/dir/a.txt"),
    (corrupt(SIGNALS_IN_SET), "quick_check"),
    (bad_piece, "quick_check"),
    (shrink(SIGNALS_IN_SET), "shrank"),
    (older_base, "older"),
    (bad_commit, "GIT_HEAD"),
    (no_git_head, "GIT_HEAD"),
    (commit_off_main, "origin/main"),
    (git_fetch_fails, "git fetch failed"),
    (mixed, "mixed"),
])
def test_refusals_keep_the_accepted_set(env, damage, word):
    ip.run(NOW, **env)
    before = snapshot(accepted(env))
    prod_runs(env)
    damage(env)
    b = ip.run(LATER, **env)
    assert b["result"] == "refused" and word in b["reason"], b["reason"]
    assert snapshot(accepted(env)) == before and b["sets"] == [GEN]
    assert b["accepted_state_at"] == NOW.isoformat(timespec="seconds")
    # Refused for what it holds, so nothing of it is left for a later pull to reuse.
    assert folders(env) == [GEN]


def test_a_mixed_set_is_thrown_away(env):
    mixed(env)
    b = ip.run(NOW, **env)
    assert b["result"] == "refused" and folders(env) == []


def fake_mode(monkeypatch, name, kind):
    """The entry called ``name`` looks like a ``kind`` to ``lstat``."""
    real = pathlib.Path.lstat

    def lstat(self):
        found = real(self)
        if self.name != name:
            return found
        return os.stat_result((kind | 0o600, *tuple(found)[1:]))
    monkeypatch.setattr(pathlib.Path, "lstat", lstat)


@pytest.mark.parametrize("kind,word", [(stat.S_IFLNK, "symlink"),
                                       (stat.S_IFIFO, "not a regular file"),
                                       (stat.S_IFSOCK, "not a regular file"),
                                       (stat.S_IFCHR, "not a regular file")])
@pytest.mark.parametrize("name", ["DELETED.txt", "STATE.json", "signals.db"])
def test_anything_but_a_file_or_a_folder_refuses_the_set(env, monkeypatch, kind,
                                                         word, name):
    fake_mode(monkeypatch, name, kind)
    read = []
    real = ip.iset.read_state
    monkeypatch.setattr(ip.iset, "read_state", lambda f: read.append(f.name) or real(f))
    b = ip.run(NOW, **env)
    assert b["result"] == "refused" and word in b["reason"] and name in b["reason"]
    assert b["sets"] == [] and read == []      # nothing was read from the fetch


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no FIFOs on this platform")
@pytest.mark.parametrize("rel", ["STATE.json", "files/webgui/data/pipe.json",
                                 f"db/{tc.SIGNALS}"])
def test_a_fifo_refuses_the_set_without_blocking(env, rel):
    fetch = env["remote"].fetch_intraday

    def fetch_then_pipe(dest, basis):
        moved = fetch(dest, basis)
        (dest / rel).parent.mkdir(parents=True, exist_ok=True)
        (dest / rel).unlink(missing_ok=True)
        os.mkfifo(dest / rel)
        return moved
    env["remote"].fetch_intraday = fetch_then_pipe
    b = ip.run(NOW, **env)
    assert b["result"] == "refused" and "not a regular file" in b["reason"]


def test_an_older_state_is_refused(env):
    ip.run(NOW, **env)
    edit_state(env, run_at="2026-12-29T09:00:00")
    env["remote"].calls.clear()
    b = ip.run(LATER, **env)
    assert b["result"] == "refused" and "older" in b["reason"]
    assert env["remote"].calls == ["state"]


@pytest.mark.parametrize("text", [
    "{", "[]", '{"base": "../../evil", "run_at": "2026-12-29T11:00:00"}',
    f'{{"base": "{GEN}", "run_at": "soon"}}'])
def test_an_unreadable_state_is_refused(env, text):
    (env["remote"].src / "STATE.json").write_text(text, encoding="utf-8")
    b = ip.run(NOW, **env)
    assert b["result"] == "refused" and "STATE.json" in b["reason"]
    assert env["remote"].calls == ["state"]


# --- a STATE.json that cannot be right ------------------------------------------

BAD_DATE = "prod_2026-99-99_9999"          # matches the name pattern, is no date


def impossible_base(env):
    edit_state(env, base=BAD_DATE)
    (env["remote"].src / "BASE").write_text(BAD_DATE + "\n", encoding="utf-8")


def state_with(**changes):
    return lambda env: edit_state(env, **changes)


BAD_STATES = [
    (impossible_base, "base"),
    (state_with(run_at="2026-12-29T10:05:00+00:00"), "run_at"),
    (state_with(run_at="2099-01-01T00:00:00"), "clock"),
    (state_with(run_at=20261229), "run_at"),
    (state_with(gex={"pieces": 5}), "piece list"),
    (state_with(gex={"pieces": [5]}), "piece list"),
    (state_with(gex={"pieces": "live.db"}), "piece list"),
]


@pytest.mark.parametrize("held", [False, True])
@pytest.mark.parametrize("damage,word", BAD_STATES)
def test_a_bad_state_value_is_refused_and_the_next_set_accepted(env, damage, word,
                                                                held):
    if held:
        ip.run(NOW - MINUTE, **env)
        prod_runs(env)
    good = (env["remote"].src / "STATE.json").read_bytes()
    base = (env["remote"].src / "BASE").read_bytes()
    damage(env)
    b = ip.run(LATER, **env)
    assert b["result"] == "refused" and word in b["reason"], b["reason"]
    assert saved(env) == b and b["sets"] == ([GEN] if held else [])
    (env["remote"].src / "STATE.json").write_bytes(good)
    (env["remote"].src / "BASE").write_bytes(base)
    b = ip.run(LATER + 2 * MINUTE, **env)
    assert b["result"] == "accepted", b["reason"]


@pytest.mark.parametrize("ahead,result", [(10, "accepted"), (11, "refused")])
def test_prods_clock_may_be_ahead_by_the_margin_only(env, ahead, result):
    edit_state(env, run_at=(NOW + ahead * MINUTE).isoformat())
    assert ip.run(NOW, **env)["result"] == result


def test_an_unexpected_error_is_recorded_and_the_next_run_starts_clean(
        env, monkeypatch, capsys):
    ip.run(NOW, **env)
    before = snapshot(accepted(env))
    prod_runs(env)

    def broken(*args):
        raise RuntimeError("something odd")
    with monkeypatch.context() as patch:
        patch.setattr(ip, "_check_stores", broken)
        b = ip.run(LATER, **env)
    assert b["result"] == "refused" and "RuntimeError: something odd" in b["reason"]
    assert saved(env) == b and b["errors"] == 1
    assert folders(env) == [GEN] and snapshot(accepted(env)) == before
    assert "Traceback" in capsys.readouterr().out
    b = ip.run(LATER + 2 * MINUTE, **env)
    assert b["result"] == "accepted" and b["errors"] == 1


def test_a_folder_that_is_no_date_does_not_stop_the_pull(env, capsys):
    (pulled(env) / BAD_DATE).mkdir(parents=True)
    b = ip.run(NOW, **env)
    assert b["result"] == "accepted" and b["sets"] == [GEN]
    assert BAD_DATE in capsys.readouterr().out


def test_a_swap_whose_second_rename_fails_puts_the_old_set_back(env, monkeypatch):
    ip.run(NOW, **env)
    before = snapshot(accepted(env))
    prod_runs(env)
    real = ip.ic._rename

    def rename(src, dst):
        if src.name.endswith(".incoming"):
            raise OSError("cannot rename")
        real(src, dst)
    monkeypatch.setattr(ip.ic, "_rename", rename)
    b = ip.run(LATER, **env)
    assert b["result"] == "refused" and "cannot rename" in b["reason"]
    assert b["sets"] == [GEN] and snapshot(accepted(env)) == before
    assert not (pulled(env) / (GEN + ".old")).exists()


# --- more than one base --------------------------------------------------------

def new_base(env):
    tc.make_generation(env.prod, GEN2)
    prod_runs(env)


def test_a_new_base_is_held_beside_the_old_one(env):
    ip.run(NOW, **env)
    new_base(env)
    b = ip.run(LATER, **env)
    assert b["result"] == "accepted", b["reason"]
    assert b["sets"] == [GEN, GEN2] and b["base"] == GEN2
    # Nothing is held on the new base yet: the newest set there is stands in.
    assert env["remote"].calls[-2] == ("fetch", GEN2 + ".incoming", GEN)


def test_a_new_base_is_held_to_the_shrink_rule_too(env):
    ip.run(NOW, **env)
    new_base(env)
    shrink(SIGNALS_IN_SET)(env)
    b = ip.run(LATER, **env)
    assert b["result"] == "refused" and "shrank" in b["reason"] and b["sets"] == [GEN]


def test_another_bases_incoming_is_removed_and_the_same_bases_is_reused(env):
    (pulled(env) / (OLDER + ".incoming")).mkdir(parents=True)
    env["remote"].fetch_error = ss.SyncError("cut")
    ip.run(NOW, **env)
    assert folders(env) == [GEN + ".incoming"]


def test_a_swap_cut_short_is_put_back(env):
    ip.run(NOW, **env)
    accepted(env).rename(pulled(env) / (GEN + ".old"))
    b = ip.run(LATER, **env)
    assert b["result"] == "unchanged" and folders(env) == [GEN]


def test_too_many_sets_alerts_once_and_deletes_nothing(env):
    env["settings"]["keep_sets"] = 1
    ip.run(NOW, **env)
    new_base(env)
    b = ip.run(LATER, **env)
    again = ip.run(LATER + 2 * MINUTE, **env)
    for block in (b, again):
        assert block["result"] == "refused" and "2 sets" in block["reason"]
    assert folders(env) == [GEN, GEN2] and len(env.sent) == 1
    shutil.rmtree(accepted(env))           # the nightly sync restored its successor
    assert ip.run(LATER + 4 * MINUTE, **env)["result"] == "unchanged"
    assert saved(env)["sets_alerted"] is False


# --- a pull that did not finish ------------------------------------------------

def test_a_killed_pull_is_not_a_set(env):
    env["remote"].fetch_error = KeyboardInterrupt()
    with pytest.raises(KeyboardInterrupt):
        ip.run(NOW, **env)
    assert folders(env) == [GEN + ".incoming"]
    env["remote"].fetch_error = ss.SyncError("cut")
    b = ip.run(LATER, **env)
    assert b["result"] == "unreachable" and b["sets"] == []
    assert folders(env) == [GEN + ".incoming"]


def test_a_fetch_prod_answered_is_refused_not_unreachable(env):
    env["remote"].fetch_error = ss.FetchError("rsync of intraday failed (11): disk full")
    b = ip.run(NOW, **env)
    assert b["result"] == "refused" and "disk full" in b["reason"]
    assert b["unreachable_since"] is None and b["sets"] == []


# --- a set missing a piece its STATE names --------------------------------------

CLOSED = "closed-20261229-08.db"


def with_a_closed_hour(env):
    """Prod runs again with a finished hour of gamma rows since the base."""
    tc.add_snapshot(env.prod["repo"], tc.epoch(29, 8, 30))
    prod_runs(env)
    assert (env["remote"].src / "gex" / CLOSED).is_file()


def test_a_missing_named_piece_keeps_the_previous_set(env):
    ip.run(NOW, **env)
    before = snapshot(accepted(env))
    with_a_closed_hour(env)
    piece = env["remote"].src / "gex" / CLOSED
    held_back = piece.read_bytes()
    piece.unlink()
    b = ip.run(LATER, **env)
    assert b["result"] == "refused" and CLOSED in b["reason"], b["reason"]
    assert snapshot(accepted(env)) == before and folders(env) == [GEN]
    assert b["accepted_state_at"] == NOW.isoformat(timespec="seconds")
    piece.write_bytes(held_back)
    b = ip.run(LATER + 2 * MINUTE, **env)
    assert b["result"] == "accepted", b["reason"]
    assert (accepted(env) / "gex" / CLOSED).is_file()


def test_a_piece_state_does_not_name_is_tolerated(env):
    live = env["remote"].src / "gex" / "live.db"
    shutil.copy2(live, live.with_name("closed-20261229-07.db"))
    assert ip.run(NOW, **env)["result"] == "accepted"


def test_a_state_without_a_piece_list_has_nothing_to_compare(env):
    edit_state(env, gex={"skipped": "no gamma store"})
    (env["remote"].src / "gex" / "live.db").unlink()
    assert ip.run(NOW, **env)["result"] == "accepted"


# --- prod writing during the pull -----------------------------------------------

@pytest.mark.parametrize("when", ["before_copy", "after_copy"])
def test_prod_writing_during_the_pull_keeps_the_previous_set(env, when):
    ip.run(NOW, **env)
    before = snapshot(accepted(env))
    prod_runs(env)
    setattr(env["remote"], when,
            lambda: prod_runs(env, PROD_AGAIN + 5 * MINUTE))
    b = ip.run(LATER, **env)
    assert b["result"] == "refused" and "prod wrote during the pull" in b["reason"]
    # The fetched folder stays, so that the next pull has less to fetch.
    assert snapshot(accepted(env)) == before and folders(env) == [GEN, GEN + ".incoming"]
    assert env.sent == [] and b["sets"] == [GEN]
    setattr(env["remote"], when, None)
    b = ip.run(LATER + 2 * MINUTE, **env)
    assert b["result"] == "accepted", b["reason"]
    assert folders(env) == [GEN]
    assert b["accepted_state_at"] == (PROD_AGAIN + 5 * MINUTE).isoformat(timespec="seconds")


def test_repeated_races_leave_the_copy_to_go_stale(env):
    ip.run(NOW, **env)
    env["remote"].after_copy = lambda: edit_state(
        env, run_at=(PROD_AGAIN + dt.timedelta(seconds=len(env["remote"].calls))).isoformat())
    prod_runs(env)
    stale = env["settings"]["stale_min"]
    for minutes in range(6, stale + 8, 2):
        b = ip.run(NOW + minutes * MINUTE, **env)
        assert b["result"] == "refused", b
    assert b["accepted_state_at"] == NOW.isoformat(timespec="seconds")
    assert dt.datetime.fromisoformat(b["attempt_at"]) - NOW > stale * MINUTE
    assert env.sent == []


def test_prod_vanishing_after_the_fetch_is_an_outage(env):
    def lose():
        env["remote"].down = True
    env["remote"].after_copy = lose
    b = ip.run(NOW, **env)
    assert b["result"] == "unreachable" and b["sets"] == []
    assert b["accepted_state_at"] is None


class SlowRemote(FakeRemote):
    """rsync over a slow link: it sends only what neither the folder nor the basis
    holds at the same size and second, leaves the names it was told to exclude
    alone, and prod refreshes during any fetch of more than ``budget`` bytes."""

    EXCLUDED = (".partial", "-wal", "-shm")

    def __init__(self, src, refresh, budget):
        super().__init__(src)
        self.refresh, self.budget, self.sent = refresh, budget, []

    @staticmethod
    def same(a, b):
        return (b.is_file() and a.stat().st_size == b.stat().st_size
                and int(a.stat().st_mtime) == int(b.stat().st_mtime))

    def fetch_intraday(self, dest, basis):
        self.calls.append(("fetch", dest.name, basis.name if basis else None))
        dest.mkdir(parents=True, exist_ok=True)
        for path in [p for p in dest.rglob("*") if p.is_file()]:
            if (not path.name.endswith(self.EXCLUDED)
                    and not (self.src / path.relative_to(dest)).is_file()):
                path.unlink()
        moved = 0
        for path in [p for p in self.src.rglob("*") if p.is_file()]:
            rel = path.relative_to(self.src)
            if path.name.endswith(self.EXCLUDED) or self.same(path, dest / rel):
                continue
            (dest / rel).parent.mkdir(parents=True, exist_ok=True)
            (dest / rel).unlink(missing_ok=True)
            if basis is not None and self.same(path, basis / rel):
                shutil.copy2(basis / rel, dest / rel)
                continue
            shutil.copy2(path, dest / rel)
            moved += path.stat().st_size
        self.sent.append(moved)
        if moved > self.budget:
            self.refresh()
        return moved


def prod_runs_at(env, when):
    """A refresh whose files carry its own time. rsync compares whole seconds, and
    two refreshes of a test share one; prod's are minutes apart."""
    before = {p: p.stat().st_mtime_ns for p in env["remote"].src.rglob("*") if p.is_file()}
    start = time.time_ns()
    prod_runs(env, when)
    for path in [p for p in env["remote"].src.rglob("*") if p.is_file()]:
        stamp = path.stat().st_mtime_ns
        if before.get(path) != stamp and stamp > start - 10**9:
            os.utime(path, (when.timestamp(), when.timestamp()))


@pytest.fixture
def slow(env):
    """``env`` over a link that takes longer than a refresh to send a whole set."""
    env.clock = [PROD_AGAIN]

    def refresh():
        env.clock[0] += 5 * MINUTE
        prod_runs_at(env, env.clock[0])
    env["remote"] = SlowRemote(env["remote"].src, refresh, budget=100_000)
    return env


def pulls(env, count):
    """``count`` pulls two minutes apart; returns their results."""
    out = []
    for _ in range(count):
        env.clock[0] += 2 * MINUTE
        out.append(ip.run(env.clock[0], **env)["result"])
    return out


def test_pulls_slower_than_prods_refresh_still_end_accepted(slow):
    assert pulls(slow, 2) == ["refused", "accepted"], saved(slow)["reason"]
    first, second = slow["remote"].sent
    assert first > 100_000 > second
    assert folders(slow) == [GEN]
    held = accepted(slow)
    assert snapshot(held) == snapshot(slow["remote"].src)


def test_a_new_base_over_a_slow_link_ends_accepted_too(slow):
    pulls(slow, 2)
    tc.make_generation(slow.prod, GEN2)
    prod_runs_at(slow, slow.clock[0])
    slow["remote"].calls.clear()
    assert pulls(slow, 2) == ["refused", "accepted"], saved(slow)["reason"]
    fetches = [c for c in slow["remote"].calls if c != "state"]
    assert fetches == [("fetch", GEN2 + ".incoming", GEN)] * 2
    assert folders(slow) == [GEN, GEN2]


def test_the_folder_kept_from_a_race_goes_when_prod_moves_to_a_new_base(slow):
    assert pulls(slow, 1) == ["refused"] and folders(slow) == [GEN + ".incoming"]
    tc.make_generation(slow.prod, GEN2)
    prod_runs_at(slow, slow.clock[0])
    assert pulls(slow, 1) == ["refused"] and folders(slow) == [GEN2 + ".incoming"]


def test_a_kept_folder_is_checked_whole_before_it_is_accepted(slow):
    pulls(slow, 1)
    kept = pulled(slow) / (GEN + ".incoming") / SIGNALS_IN_SET
    times = kept.stat()
    data = bytearray(kept.read_bytes())
    data[100:] = bytes([255]) * (len(data) - 100)
    kept.write_bytes(bytes(data))          # damaged, and rsync sees no difference
    os.utime(kept, ns=(times.st_atime_ns, times.st_mtime_ns))
    assert pulls(slow, 1) == ["refused"] and "quick_check" in saved(slow)["reason"]
    assert folders(slow) == []
    assert pulls(slow, 2) == ["refused", "accepted"], saved(slow)["reason"]


def test_a_leftover_rsync_never_deletes_does_not_refuse_every_pull(slow):
    pulls(slow, 1)
    (pulled(slow) / (GEN + ".incoming") / (SIGNALS_IN_SET + "-wal")).write_bytes(b"x")
    assert pulls(slow, 1) == ["refused"] and "refused path" in saved(slow)["reason"]
    assert folders(slow) == []
    assert pulls(slow, 2) == ["refused", "accepted"], saved(slow)["reason"]


# --- prod silent ---------------------------------------------------------------

def pulled_once(env):
    """A standby that has seen a set, and then loses prod."""
    assert ip.run(NOW - 5 * MINUTE, **env)["result"] == "accepted"
    env["remote"].down = True


def test_silent_prod_pushes_once_in_the_window_and_once_on_return(env):
    pulled_once(env)
    first = ip.run(NOW, **env)
    assert first["result"] == "unreachable" and env.sent == []
    assert first["unreachable_since"] == NOW.isoformat(timespec="seconds")
    ip.run(NOW + 11 * MINUTE, **env)
    b = ip.run(NOW + 13 * MINUTE, **env)
    assert [t for t, _ in env.sent] == ["Prod has not answered"]
    assert "11 minutes" in env.sent[0][1][0]
    assert b["silent_alerted"] is True
    assert b["unreachable_since"] == first["unreachable_since"]
    env["remote"].down = False
    b = ip.run(NOW + 15 * MINUTE, **env)
    assert [t for t, _ in env.sent] == ["Prod has not answered", "Prod answers again"]
    assert b["unreachable_since"] is None and b["silent_alerted"] is False


def test_a_standby_that_never_saw_a_set_stays_quiet(env):
    env["remote"].down = True
    ip.run(NOW, **env)
    b = ip.run(NOW + 11 * MINUTE, **env)
    env["remote"].down = False
    env["remote"].src = env["home"] / "nothing"
    ip.run(NOW + 13 * MINUTE, **env)
    assert env.sent == [] and b["silent_alerted"] is False
    assert b["unreachable_since"] == NOW.isoformat(timespec="seconds")


def test_silent_prod_outside_the_window_does_not_push(env):
    pulled_once(env)
    ip.run(NIGHT, **env)
    ip.run(NIGHT + 30 * MINUTE, **env)
    env["remote"].down = False
    b = ip.run(NIGHT + 32 * MINUTE, **env)
    assert env.sent == [] and b["unreachable_since"] is None


def test_a_send_that_raises_is_not_fatal_and_is_tried_again(env, capsys):
    def boom(title, lines):
        raise RuntimeError("no network")
    pulled_once(env)
    env["send"] = boom
    ip.run(NOW, **env)
    b = ip.run(NOW + 11 * MINUTE, **env)
    assert b["result"] == "unreachable" and b["silent_alerted"] is False
    assert "push not sent" in capsys.readouterr().out


def test_no_identity_does_nothing(monkeypatch):
    monkeypatch.setattr(standby_config, "read_identity", lambda *a, **k: None)
    assert ip.main() == 0


# --- the rsync calls -----------------------------------------------------------

class Rsync:
    def __init__(self, rc=0, text=None):
        self.calls, self.rc, self.text = [], rc, text

    def __call__(self, argv, **kwargs):
        self.calls.append(argv)
        if "--list-only" in argv:
            return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")
        if self.text is not None and self.rc == 0:
            pathlib.Path(argv[-1]).write_text(self.text, encoding="utf-8")
        return subprocess.CompletedProcess(
            argv, self.rc, stdout="Total transferred file size: 1,234 bytes", stderr="boom")


def test_intraday_state_reads_the_file(tmp_path):
    run = Rsync(text="{}")
    assert ss.RsyncRemote(["peer"], tmp_path, run=run).intraday_state() == "{}"
    assert run.calls[-1][-2] == "peer:intraday/STATE.json"
    assert {"--no-devices", "--no-specials"} <= set(run.calls[-1])


def test_intraday_state_is_none_when_prod_has_no_set(tmp_path):
    assert ss.RsyncRemote(["peer"], tmp_path, run=Rsync(rc=23)).intraday_state() is None
    with pytest.raises(ss.SyncError):
        ss.RsyncRemote(["peer"], tmp_path, run=Rsync(rc=255)).intraday_state()


def test_fetch_intraday_asks_for_exactly_this(tmp_path):
    run = Rsync()
    remote = ss.RsyncRemote(["peer"], tmp_path, run=run)
    assert remote.fetch_intraday(tmp_path / "in", tmp_path / "basis") == 1234
    args = run.calls[-1][3:]
    assert args == ["-a", "--no-links", "--no-devices", "--no-specials", "--delete", "--partial", "--stats",
                    "--exclude=*.partial", "--exclude=*-wal", "--exclude=*-shm",
                    f"--link-dest={(tmp_path / 'basis').resolve()}",
                    "peer:intraday/", f"{tmp_path / 'in'}/"]
    remote.fetch_intraday(tmp_path / "in", None)
    assert not any(a.startswith("--link-dest") for a in run.calls[-1])


@pytest.mark.parametrize("rc,answered", [(11, True), (23, True), (24, True),
                                         (30, False), (255, False)])
def test_fetch_intraday_tells_an_outage_from_a_failed_copy(tmp_path, rc, answered):
    remote = ss.RsyncRemote(["peer"], tmp_path, run=Rsync(rc=rc))
    with pytest.raises(ss.SyncError) as caught:
        remote.fetch_intraday(tmp_path / "in", None)
    assert isinstance(caught.value, ss.FetchError) is answered


def test_a_timeout_is_an_outage(tmp_path):
    def run(argv, **kwargs):
        if "--list-only" in argv:
            return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")
        raise subprocess.TimeoutExpired(argv, 1)
    remote = ss.RsyncRemote(["peer"], tmp_path, run=run)
    with pytest.raises(ss.SyncError):
        remote.intraday_state()
    with pytest.raises(ss.SyncError):
        remote.fetch_intraday(tmp_path / "in", None)


def test_quick_check_opens_without_side_files(env):
    ip.run(NOW, **env)
    assert not list(accepted(env).rglob("*-wal"))
    conn = sqlite3.connect(f"file:{(accepted(env) / SIGNALS_IN_SET).as_posix()}"
                           "?mode=ro&immutable=1", uri=True)
    assert conn.execute("SELECT count(*) FROM big").fetchone() == (1,)
    conn.close()


# --- the lock a takeover's apply holds -------------------------------------------

def test_a_held_lock_makes_the_pull_a_no_op(env):
    ip.run(NOW, **env)
    before, status = snapshot(accepted(env)), standby_status.read(env["home"])
    prod_runs(env)
    env["remote"].calls.clear()
    with file_lock.locked(env["home"] / "standby" / ip.LOCK) as held:
        assert held
        b = ip.run(LATER, **env)
    assert b["result"] == "busy" and env["remote"].calls == [] and env.sent == []
    assert snapshot(accepted(env)) == before and folders(env) == [GEN]
    assert standby_status.read(env["home"]) == status
    assert ip.run(LATER, **env)["result"] == "accepted"


def test_the_lock_is_held_through_the_fetch(env):
    seen = []

    def look():
        with file_lock.locked(env["home"] / "standby" / ip.LOCK) as held:
            seen.append(held)

    env["remote"].before_copy = look
    assert ip.run(NOW, **env)["result"] == "accepted" and seen == [False]


def test_main_exits_clean_while_the_lock_is_held(env, monkeypatch, capsys):
    monkeypatch.setattr(standby_config, "read_identity", lambda: env["identity"])
    monkeypatch.setattr(standby_config, "peer", lambda identity: ("vps2", {"ssh": ["peer"]}))
    monkeypatch.setattr(pathlib.Path, "home", classmethod(lambda cls: env["home"]))
    with file_lock.locked(env["home"] / "standby" / ip.LOCK):
        assert ip.main() == 0
    assert "busy" in capsys.readouterr().out
