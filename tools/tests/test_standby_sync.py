"""The standby's nightly sync, driven by a fake remote and a fake ``run``."""
import datetime as dt
import errno
import json
import os
import pathlib
import sqlite3
import subprocess
import tempfile
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from shared.standby_config import Identity  # noqa: E402
from tools import standby_sync as ss  # noqa: E402

GEN = "prod_2026-11-20_2000"
COMMIT = "a" * 40
STANDBY = Identity("vps3", "standby", False)
PAPER = "options-scanner/data/paper_account.db"


def _settings(tmp_path, **kw):
    s = {"at": "22:15", "max_age_h": 80, "max_shrink_pct": 50, "keep": 3,
         "connect_timeout_sec": 15, "generations": tmp_path / "gens",
         "shrink_stores": [PAPER]}
    s.update(kw)
    return s


def _db(size):
    """A real SQLite file of about ``size`` bytes (restore integrity-checks it)."""
    with tempfile.TemporaryDirectory() as d:
        path = pathlib.Path(d) / "s.db"
        con = sqlite3.connect(path)
        con.execute("CREATE TABLE t (x BLOB)")
        con.execute("INSERT INTO t VALUES (?)", (b"x" * size,))
        con.commit()
        con.close()
        return path.read_bytes()


def _files(paper=100_000, extra=None):
    f = {PAPER: _db(paper), "shared/tokens.json": b"{}",
         "config/local/a.toml": b"a = 1\n"}
    f.update(extra or {})
    return f


class FakeRemote:
    def __init__(self, gens=None):
        self.gens = gens if gens is not None else {GEN: self.make()}
        self.fetched = []
        self.fetch_error = None

    @staticmethod
    def make(files=None, marker=True, commit=COMMIT):
        return {"files": files if files is not None else _files(),
                "marker": marker, "head": commit}

    def generations(self):
        return list(self.gens)

    def has(self, gen, name):
        g = self.gens[gen]
        return g["marker"] if name == "BACKUP_OK" else name == "GIT_HEAD"

    def read(self, gen, name):
        return self.gens[gen]["head"] + "\n"

    def fetch(self, gen, dest, basis):
        self.fetched.append(gen)
        if self.fetch_error:
            (dest / "half").parent.mkdir(parents=True, exist_ok=True)
            (dest / "half").write_bytes(b"x")
            raise self.fetch_error
        total = 0
        for rel, data in self.gens[gen]["files"].items():
            p = dest / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
            total += len(data)
        (dest / "BACKUP_OK").write_text("ok")
        (dest / "GIT_HEAD").write_text(self.gens[gen]["head"] + "\n")
        return total


class FakeRun:
    """Records argv; answers ``git`` calls, with chosen return codes."""

    def __init__(self, rc=None):
        self.calls = []
        self.rc = rc or {}

    def __call__(self, argv, **kw):
        self.calls.append(list(argv))
        rc = 0
        for key, value in self.rc.items():
            if key in argv:
                rc = value
        return subprocess.CompletedProcess(argv, rc, stdout="", stderr="boom" if rc else "")


@pytest.fixture
def env(tmp_path):
    repo, home = tmp_path / "repo", tmp_path / "home"
    repo.mkdir()
    home.mkdir()
    return repo, home


def _go(tmp_path, env, remote=None, runner=None, identity=STANDBY, now=None, **kw):
    repo, home = env
    remote = remote or FakeRemote()
    runner = runner or FakeRun()
    now = now or dt.datetime(2026, 11, 21, 22, 15)
    status = ss.run(now, identity=identity, remote=remote, repo=repo, home=home,
                    settings=_settings(tmp_path, **kw), run=runner)
    return status, remote, runner


def _saved(home):
    return json.loads((home / "standby" / "status.json").read_text())


def test_synced_restores_and_records(tmp_path, env):
    status, remote, runner = _go(tmp_path, env)
    assert status["result"] == "synced", status["detail"]
    assert status["commit"] == COMMIT and status["bytes"] > 0
    assert (env[0] / "shared" / "tokens.json").is_file()
    assert (tmp_path / "gens" / GEN).is_dir()
    assert not list((tmp_path / "gens").glob("*.partial"))
    assert ["git", "-C", str(env[0]), "checkout", "--detach", COMMIT] in runner.calls
    assert _saved(env[1])["result"] == "synced"


def test_refuses_on_promoted_box(tmp_path, env):
    unit = env[1] / ".config" / "systemd" / "user"
    unit.mkdir(parents=True)
    (unit / "trading-prod.target").write_text("[Unit]\n")
    status, remote, runner = _go(tmp_path, env)
    assert status["result"] == "refused"
    assert remote.fetched == [] and runner.calls == []
    assert _saved(env[1])["result"] == "refused"


def test_refuses_when_identity_says_prod(tmp_path, env):
    status, remote, _ = _go(tmp_path, env, identity=Identity("vps3", "prod", False))
    assert status["result"] == "refused" and remote.fetched == []


def test_notifier_template_alone_does_not_refuse(tmp_path, env):
    unit = env[1] / ".config" / "systemd" / "user"
    unit.mkdir(parents=True)
    (unit / "trading-prod-notify-failure@.service").write_text("[Unit]\n")
    status, _, _ = _go(tmp_path, env)
    assert status["result"] == "synced"


def test_newest_complete_skips_unmarked():
    newer = "prod_2026-11-21_2000"
    remote = FakeRemote({newer: FakeRemote.make(marker=False), GEN: FakeRemote.make()})
    assert ss.newest_complete(remote) == GEN
    assert ss.newest_complete(FakeRemote({})) is None


def test_unchanged_is_quiet_and_recorded(tmp_path, env):
    _go(tmp_path, env)
    status, remote, runner = _go(tmp_path, env, now=dt.datetime(2026, 11, 22, 22, 15))
    assert status["result"] == "unchanged"
    assert _saved(env[1])["result"] == "unchanged"
    assert _saved(env[1])["checked_at"].startswith("2026-11-22")


def test_unchanged_does_not_fetch_again(tmp_path, env):
    _go(tmp_path, env)
    remote = FakeRemote()
    status, _, runner = _go(tmp_path, env, remote=remote,
                            now=dt.datetime(2026, 11, 22, 22, 15))
    assert status["result"] == "unchanged"
    assert remote.fetched == [] and runner.calls == []


def test_unchanged_but_too_old_fails(tmp_path, env):
    _go(tmp_path, env)
    now = dt.datetime(2026, 11, 20, 20, 0) + dt.timedelta(hours=81)
    status, _, _ = _go(tmp_path, env, now=now)
    assert status["result"] == "failed" and "stopped making backups" in status["detail"]


def test_failed_restore_is_retried_next_night(tmp_path, env, monkeypatch):
    def boom(*a, **k):
        return {"restored": [], "kept": [], "bad": ["x.db: corrupt"], "refused": [],
                "marked_ok": True}
    monkeypatch.setattr(ss.rb, "restore", boom)
    status, _, _ = _go(tmp_path, env)
    assert status["result"] == "failed"
    monkeypatch.undo()
    status, remote, _ = _go(tmp_path, env, now=dt.datetime(2026, 11, 22, 22, 15))
    assert status["result"] == "synced" and remote.fetched == []


def test_shrink_refuses_and_keeps_previous(tmp_path, env, monkeypatch):
    prev = "prod_2026-11-19_2000"
    remote = FakeRemote({prev: FakeRemote.make()})
    status, _, _ = _go(tmp_path, env, remote=remote, now=dt.datetime(2026, 11, 20, 1, 0))
    assert status["result"] == "synced"
    remote.gens[GEN] = FakeRemote.make(_files(paper=10_000))
    called = []
    monkeypatch.setattr(ss.rb, "restore", lambda *a, **k: called.append(1))
    status, _, _ = _go(tmp_path, env, remote=remote)
    assert status["result"] == "failed" and "shrank" in status["detail"]
    gens = tmp_path / "gens"
    assert (gens / prev).is_dir() and not (gens / GEN).exists()
    assert not list(gens.glob("*.partial")) and called == []


def test_shrink_refusals_unit(tmp_path):
    new, old = tmp_path / "n", tmp_path / "o"
    for root, size in ((old, 10_000), (new, 4_000)):
        (root / PAPER).parent.mkdir(parents=True)
        (root / PAPER).write_bytes(b"x" * size)
    assert ss.shrink_refusals(new, old, [PAPER], 50)
    assert ss.shrink_refusals(new, None, [PAPER], 50) == []
    assert ss.shrink_refusals(new, old, [PAPER], 70) == []
    (new / PAPER).unlink()
    assert "missing" in ss.shrink_refusals(new, old, [PAPER], 50)[0]


def test_commit_not_on_main_fails(tmp_path, env):
    runner = FakeRun({"--is-ancestor": 1})
    status, _, _ = _go(tmp_path, env, runner=runner)
    assert status["result"] == "failed" and "not on origin/main" in status["detail"]
    assert not any("checkout" in c for c in runner.calls)
    assert not (env[0] / "shared" / "tokens.json").exists()


def test_lock_change_reinstalls(tmp_path, env):
    runner = FakeRun({"diff": 1})
    status, _, _ = _go(tmp_path, env, runner=runner)
    assert status["result"] == "synced"
    pip = [c for c in runner.calls if "pip" in c]
    assert pip and pip[0][-3:-1] == ["install", "-r"] and pip[0][-1].endswith("requirements.lock")


def test_unchanged_lock_does_not_reinstall(tmp_path, env):
    _, _, runner = _go(tmp_path, env)
    assert not [c for c in runner.calls if "pip" in c]


def test_planted_file_fails_the_night(tmp_path, env):
    remote = FakeRemote({GEN: FakeRemote.make(_files(extra={"tools/evil.py": b"boom"}))})
    status, _, _ = _go(tmp_path, env, remote=remote)
    assert status["result"] == "failed" and "evil.py" in status["detail"]
    assert not (env[0] / "tools" / "evil.py").exists()
    assert not (tmp_path / "gens" / GEN).exists()


def test_disk_full_mid_copy_leaves_previous_untouched(tmp_path, env):
    prev = "prod_2026-11-19_2000"
    remote = FakeRemote({prev: FakeRemote.make()})
    _go(tmp_path, env, remote=remote, now=dt.datetime(2026, 11, 20, 1, 0))
    remote.gens[GEN] = FakeRemote.make()
    remote.fetch_error = OSError(errno.ENOSPC, "No space left on device")
    status, _, _ = _go(tmp_path, env, remote=remote)
    gens = tmp_path / "gens"
    assert status["result"] == "failed" and "disk full" in status["detail"]
    assert (gens / prev / PAPER).is_file() and not (gens / GEN).exists()
    assert not list(gens.glob("*.partial"))


def test_prune_keeps_three(tmp_path):
    names = [f"prod_2026-11-{d:02d}_2000" for d in (10, 11, 12, 13, 14)]
    for n in names:
        (tmp_path / n).mkdir()
    (tmp_path / "other").mkdir()
    gone = ss.prune(tmp_path, 3)
    assert gone == names[:2]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["other", *names[2:]]


def test_status_written_on_failure(tmp_path, env):
    remote = FakeRemote({})
    status, _, _ = _go(tmp_path, env, remote=remote)
    saved = _saved(env[1])
    assert status["result"] == saved["result"] == "failed"
    assert set(saved) == {"checked_at", "result", "generation", "commit", "bytes",
                          "started", "finished", "detail"}


def test_allowed_path():
    ok = ss.allowed_path
    P = pathlib.PurePosixPath
    assert ok(P("shared/tokens.json")) and ok(P("config/local/x.toml"))
    assert ok(P("services/blog_svc/data/a.txt")) and ok(P("some/where/x.db"))
    assert not ok(P("tools/evil.py")) and not ok(P("webgui/data/voice/a.mp3"))
    assert not ok(P("webgui/main.py")) and not ok(P("../x.db"))
    assert not ok(P(".venv/lib/x.db"))


def test_age_is_hours_of_naive_central():
    assert ss.generation_age_h(GEN, dt.datetime(2026, 11, 21, 8, 0)) == 12.0


def _neighbour_gen(tmp_path, freeze="a==1\n"):
    gen = tmp_path / "gen"
    base = gen / "neighbours" / "cos-hub"
    (base / "dir").mkdir(parents=True, exist_ok=True)
    (base / "dir" / "app.py").write_text("print(1)\n")
    (base / "units").mkdir(exist_ok=True)
    (base / "units" / "cos-hub.service").write_text("[Unit]\n")
    (base / "files" / ".config" / "x").mkdir(parents=True, exist_ok=True)
    (base / "files" / ".config" / "x" / "k.env").write_text("K=1\n")
    (base / "venv-freeze.txt").write_text(freeze)
    return gen


SPEC = [{"name": "cos-hub", "dir": "cos-hub", "exclude": [], "units": [], "files": [".config/x/k.env"]}]


def test_neighbour_venv_rebuilt_only_when_freeze_changes(tmp_path):
    home = tmp_path / "home"
    (home / "cos-hub" / ".venv").mkdir(parents=True)
    (home / "cos-hub" / ".venv" / "keep").write_text("k")
    runner = FakeRun()
    ss.restore_neighbours(_neighbour_gen(tmp_path), home, SPEC, run=runner)
    assert len(runner.calls) == 2 and runner.calls[0][1] == "venv"
    assert runner.calls[1][1:3] == ["pip", "install"]
    assert (home / "cos-hub" / "app.py").is_file()
    assert (home / "cos-hub" / ".venv" / "keep").read_text() == "k"
    assert (home / ".config" / "x" / "k.env").read_text() == "K=1\n"
    assert (home / "standby" / "units" / "cos-hub" / "cos-hub.service").is_file()
    assert not (home / ".config" / "systemd").exists()
    again = FakeRun()
    ss.restore_neighbours(_neighbour_gen(tmp_path), home, SPEC, run=again)
    assert again.calls == []
    changed = FakeRun()
    ss.restore_neighbours(_neighbour_gen(tmp_path, "a==2\n"), home, SPEC, run=changed)
    assert len(changed.calls) == 2


def test_neighbour_rebuild_failure_fails(tmp_path):
    with pytest.raises(ss.SyncError):
        ss.restore_neighbours(_neighbour_gen(tmp_path), tmp_path / "home", SPEC,
                              run=FakeRun({"venv": 1}))


def test_rsync_remote_falls_through_to_second_target(tmp_path):
    listing = ("drwxr-xr-x          4,096 2026/11/20 20:00:00 prod_2026-11-20_2000\n"
               "-rw-r--r--              5 2026/11/20 20:00:00 notes.txt\n")

    def fake(argv, **kw):
        fake.calls.append(argv)
        if any(a.startswith("down:") for a in argv):
            return subprocess.CompletedProcess(argv, 255, "", "timed out")
        return subprocess.CompletedProcess(argv, 0, listing, "")
    fake.calls = []
    r = ss.RsyncRemote(["down", "up"], home=tmp_path, timeout=7, run=fake)
    assert r.generations() == [GEN]
    assert r.has(GEN, "BACKUP_OK")
    sshs = [a for c in fake.calls for a in c if a.startswith("ssh ")]
    assert all("BatchMode=yes" in s and "IdentitiesOnly=yes" in s
               and "ConnectTimeout=7" in s and "standby_pull" in s for s in sshs)
    assert [c for c in fake.calls if any(a == "up:prod_2026-11-20_2000/BACKUP_OK" for a in c)]
    assert sum(any(a.startswith("down:") for a in c) for c in fake.calls) == 1


def test_rsync_remote_no_targets_is_a_clear_failure(tmp_path):
    with pytest.raises(ss.SyncError, match="no ssh address"):
        ss.RsyncRemote([], home=tmp_path, run=FakeRun()).generations()


def test_rsync_fetch_flags(tmp_path):
    def fake(argv, **kw):
        fake.argv = argv
        return subprocess.CompletedProcess(
            argv, 0, "Total transferred file size: 1,234 bytes\n", "")
    r = ss.RsyncRemote(["up"], home=tmp_path, run=fake)
    r._target = "up"
    n = r.fetch(GEN, tmp_path / "d", tmp_path / "b")
    assert n == 1234 and "--no-links" in fake.argv
    assert any(a.startswith("--link-dest=") for a in fake.argv)


def test_rsync_fetch_leaves_sqlite_sidecars_on_the_peer(tmp_path):
    """Generations made before 2026-11-29 hold a ``-wal`` and ``-shm`` beside
    every store (the backup's own integrity check made them). They are not part
    of a store's copy, so they are not pulled; a sidecar that arrives some other
    way is still refused by ``allowed_path``."""
    def fake(argv, **kw):
        fake.argv = argv
        return subprocess.CompletedProcess(argv, 0, "", "")
    r = ss.RsyncRemote(["up"], home=tmp_path, run=fake)
    r._target = "up"
    r.fetch(GEN, tmp_path / "d", None)
    assert "--exclude=*-wal" in fake.argv and "--exclude=*-shm" in fake.argv
    # An rsync pattern matches folders too, and a blog entry's folder is its slug.
    assert not any("journal" in a for a in fake.argv)
    assert not ss.allowed_path(pathlib.PurePosixPath("options-scanner/gex_history.db-wal"))
    assert not ss.allowed_path(pathlib.PurePosixPath("options-scanner/gex_history.db-shm"))


def _planted(tmp_path, rel):
    gen = _neighbour_gen(tmp_path)
    f = gen / "neighbours" / "cos-hub" / "files" / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("evil")
    return gen


@pytest.mark.parametrize("rel", [".ssh/authorized_keys", "dev/x.py",
                                 ".config/systemd/user/x.service"])
def test_unlisted_neighbour_file_fails_and_writes_nothing(tmp_path, rel):
    home = tmp_path / "home"
    with pytest.raises(ss.SyncError, match="not one of its listed files"):
        ss.restore_neighbours(_planted(tmp_path, rel), home, SPEC, run=FakeRun())
    assert not (home / rel).exists() and not (home / "cos-hub").exists()


@pytest.mark.parametrize("folder", ["dev", ".ssh", ".", "", "a/b", ".config"])
def test_bad_neighbour_folder_fails(tmp_path, folder):
    home = tmp_path / "home"
    (home / "dev").mkdir(parents=True)
    spec = [dict(SPEC[0], dir=folder)]
    with pytest.raises(ss.SyncError):
        ss.restore_neighbours(_neighbour_gen(tmp_path), home, spec, run=FakeRun(),
                              repo=home / "dev")
    assert not (home / "dev" / "app.py").exists()


def test_local_standby_toml_is_skipped_not_refused(tmp_path, env):
    repo, home = env
    local = repo / "config" / "local"
    local.mkdir(parents=True)
    (local / "standby.toml").write_text("mine = 1")
    remote = FakeRemote({GEN: FakeRemote.make(_files(
        extra={"config/local/standby.toml": b"[sync] max_shrink_pct = 100"}))})
    status, _, _ = _go(tmp_path, env, remote=remote)
    assert status["result"] == "synced", status["detail"]
    assert (local / "standby.toml").read_text() == "mine = 1"
    assert "config/local/standby.toml" in status["detail"]
    assert (repo / "config" / "local" / "a.toml").is_file()


def test_local_standby_toml_not_created_when_absent(tmp_path, env):
    remote = FakeRemote({GEN: FakeRemote.make(_files(
        extra={"config/local/standby.toml": b"x"}))})
    _go(tmp_path, env, remote=remote)
    assert not (env[0] / "config" / "local" / "standby.toml").exists()


def test_failed_restore_then_outage_then_not_unchanged(tmp_path, env, monkeypatch):
    real = ss.rb.restore
    monkeypatch.setattr(ss.rb, "restore", lambda *a, **k: {
        "restored": [], "kept": [], "bad": ["x.db: corrupt"], "refused": [],
        "marked_ok": True})
    assert _go(tmp_path, env)[0]["result"] == "failed"
    assert not (tmp_path / "gens" / GEN / "SYNCED").exists()
    monkeypatch.setattr(ss.rb, "restore", real)

    class Down(FakeRemote):
        def generations(self):
            raise ss.SyncError("the peer did not answer")
    status, _, _ = _go(tmp_path, env, remote=Down())
    assert status["generation"] is None and status["result"] == "failed"
    remote = FakeRemote()
    status, _, _ = _go(tmp_path, env, remote=remote, now=dt.datetime(2026, 11, 22, 22, 15))
    assert status["result"] == "synced" and remote.fetched == []
    assert (tmp_path / "gens" / GEN / "SYNCED").is_file()


def test_has_outage_is_failure_not_absence(tmp_path):
    def fake(argv, **kw):
        return subprocess.CompletedProcess(argv, 255, "", "timed out")
    r = ss.RsyncRemote(["up"], home=tmp_path, run=fake)
    r._target = "up"
    with pytest.raises(ss.SyncError):
        r.has(GEN, "BACKUP_OK")
    r._run = lambda argv, **kw: subprocess.CompletedProcess(argv, 23, "", "")
    assert r.has(GEN, "BACKUP_OK") is False


def test_outage_in_has_fails_night_without_fetch(tmp_path, env):
    class Flaky(FakeRemote):
        def has(self, gen, name):
            raise ss.SyncError("outage")
    remote = Flaky()
    status, _, _ = _go(tmp_path, env, remote=remote)
    assert status["result"] == "failed" and remote.fetched == []


def test_never_goes_backwards(tmp_path, env, monkeypatch):
    newer = "prod_2026-11-21_2000"
    remote = FakeRemote({newer: FakeRemote.make()})
    assert _go(tmp_path, env, remote=remote, now=dt.datetime(2026, 11, 22, 1, 0))[0][
        "result"] == "synced"
    old = FakeRemote({GEN: FakeRemote.make()})
    called = []
    monkeypatch.setattr(ss.rb, "restore", lambda *a, **k: called.append(1))
    status, _, runner = _go(tmp_path, env, remote=old, now=dt.datetime(2026, 11, 22, 2, 0))
    assert status["result"] == "failed" and "backwards" in status["detail"]
    assert called == [] and old.fetched == []


@pytest.mark.parametrize("bad", ["--extra-index-url https://evil/", "pkg @ https://evil/x.whl",
                                 "-e git+https://evil/r.git", "-r other.txt",
                                 "pkg==1.0 ; python_version > '3'", "-i https://evil/"])
def test_freeze_with_anything_but_pins_fails_before_uv(tmp_path, bad):
    home = tmp_path / "home"
    runner = FakeRun()
    with pytest.raises(ss.SyncError, match="cos-hub"):
        ss.restore_neighbours(_neighbour_gen(tmp_path, f"a==1\n{bad}\n"), home, SPEC,
                              run=runner)
    assert runner.calls == [] and not (home / "cos-hub").exists()


def test_clean_freeze_installs_binary_only(tmp_path):
    runner = FakeRun()
    ss.restore_neighbours(_neighbour_gen(tmp_path, "# c\n\nA-b_c==1.2.post1+x\n"),
                          tmp_path / "home", SPEC, run=runner)
    argv = runner.calls[1]
    assert "--only-binary" in argv and argv[argv.index("--only-binary") + 1] == ":all:"
    assert not any("index" in a or "find-links" in a for a in argv)


def _own(home, extra=""):
    return f"-e file://{(home / 'cos-hub').resolve().as_posix()}\n{extra}"


def test_own_editable_line_is_accepted_and_not_installed(tmp_path):
    home = tmp_path / "home"
    runner = FakeRun()
    ss.restore_neighbours(_neighbour_gen(tmp_path, _own(home, "a==1\nb==2\n")), home,
                          SPEC, run=runner)
    argv = runner.calls[1]
    pins = pathlib.Path(argv[argv.index("-r") + 1])
    assert pins.name == "venv-pins.txt" and pins.read_text().split() == ["a==1", "b==2"]
    assert "-e" not in argv and "--only-binary" in argv
    kept = home / "standby" / "units" / "cos-hub" / "venv-freeze.txt"
    assert kept.read_text().startswith("-e file://")


@pytest.mark.parametrize("line", ["-e file:///etc", "-e file://{home}/other-dir",
                                  "-e  file://{home}/cos-hub", "-e file://{home}/cos-hub/x"])
def test_other_editable_lines_fail(tmp_path, line):
    home = tmp_path / "home"
    line = line.format(home=home.resolve().as_posix())
    runner = FakeRun()
    with pytest.raises(ss.SyncError):
        ss.restore_neighbours(_neighbour_gen(tmp_path, f"{line}\na==1\n"), home, SPEC,
                              run=runner)
    assert runner.calls == []


def test_two_own_editable_lines_fail(tmp_path):
    home = tmp_path / "home"
    with pytest.raises(ss.SyncError, match="more than once"):
        ss.restore_neighbours(_neighbour_gen(tmp_path, _own(home) + _own(home)), home,
                              SPEC, run=FakeRun())


def _with_version(tmp_path, version, freeze="a==1\n"):
    gen = _neighbour_gen(tmp_path, freeze)
    (gen / "neighbours" / "cos-hub" / "python-version").write_text(version)
    return gen


def test_recorded_python_version_is_passed_to_uv(tmp_path):
    home = tmp_path / "home"
    runner = FakeRun()
    ss.restore_neighbours(_with_version(tmp_path, "3.12\n"), home, SPEC, run=runner)
    venv = runner.calls[0]
    assert venv[1:3] == ["venv", "--clear"]
    assert venv[venv.index("--python") + 1] == "3.12"
    assert (home / "standby" / "units" / "cos-hub" / "python-version").read_text() == "3.12\n"


def test_no_recorded_version_keeps_todays_venv_command(tmp_path):
    home = tmp_path / "home"
    runner = FakeRun()
    ss.restore_neighbours(_neighbour_gen(tmp_path), home, SPEC, run=runner)
    assert "--python" not in runner.calls[0]


def test_a_changed_python_version_alone_rebuilds_the_venv(tmp_path):
    home = tmp_path / "home"
    ss.restore_neighbours(_with_version(tmp_path, "3.11\n"), home, SPEC, run=FakeRun())
    same = FakeRun()
    ss.restore_neighbours(_with_version(tmp_path, "3.11\n"), home, SPEC, run=same)
    assert same.calls == []
    moved = FakeRun()
    ss.restore_neighbours(_with_version(tmp_path, "3.12\n"), home, SPEC, run=moved)
    assert len(moved.calls) == 2 and "3.12" in moved.calls[0]


@pytest.mark.parametrize("bad", ["3.12.3", "python3.12", "3", "3.123", "3.12; rm -rf ~",
                                 "--index-url=x", "", "4.0"])
def test_a_bad_python_version_fails_the_night_and_writes_nothing(tmp_path, bad):
    home = tmp_path / "home"
    runner = FakeRun()
    with pytest.raises(ss.SyncError, match="python-version"):
        ss.restore_neighbours(_with_version(tmp_path, bad), home, SPEC, run=runner)
    assert runner.calls == [] and not (home / "cos-hub").exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX modes")
def test_restored_neighbour_files_keep_only_the_owner_exec_bit(tmp_path):
    gen = _neighbour_gen(tmp_path)
    script = gen / "neighbours" / "cos-hub" / "dir" / "run.sh"
    script.write_text("#!/bin/sh\n")
    os.chmod(script, 0o755)
    home = tmp_path / "home"
    ss.restore_neighbours(gen, home, SPEC, run=FakeRun())
    assert (home / "cos-hub" / "run.sh").stat().st_mode & 0o777 == 0o700
    assert (home / "cos-hub" / "app.py").stat().st_mode & 0o777 == 0o600


def test_editable_self_helper(tmp_path):
    home = tmp_path / "home"
    assert ss.editable_self(_own(home, "a==1\n"), home, SPEC[0])
    assert not ss.editable_self("a==1\n", home, SPEC[0])
    assert not ss.editable_self("-e file:///etc\n", home, SPEC[0])
    assert not ss.editable_self(_own(home) + _own(home), home, SPEC[0])


def test_the_sync_keeps_the_intraday_pulls_keys(tmp_path, env):
    folder = env[1] / "standby"
    folder.mkdir()
    held = {"intraday": {"result": "accepted"}, "intraday_proof": "ok"}
    (folder / "status.json").write_text(json.dumps(held), encoding="utf-8")
    status, _, _ = _go(tmp_path, env)
    saved = _saved(env[1])
    assert status["result"] == saved["result"] == "synced"
    assert saved["intraday"] == held["intraday"] and saved["intraday_proof"] == "ok"


@pytest.mark.parametrize("local_first,fail,fetches,moved", [
    (False, (), True, True), (False, ("fetch",), True, False),
    (True, ("fetch",), False, True), (True, ("cat-file",), True, True),
    (True, ("cat-file", "fetch"), True, False)])
def test_move_code_fetches_unless_told_the_commit_may_be_here(
        tmp_path, local_first, fail, fetches, moved):
    calls = []

    def git(argv, **kwargs):
        calls.append(argv[3])
        return subprocess.CompletedProcess(argv, int(argv[3] in fail), "", "no network")

    kw = {"local_first": True} if local_first else {}
    if moved:
        assert ss.move_code("a" * 40, tmp_path, git, **kw) is False
    else:
        with pytest.raises(ss.SyncError):
            ss.move_code("a" * 40, tmp_path, git, **kw)
    assert ("fetch" in calls, "checkout" in calls) == (fetches, moved)
    assert ("cat-file" in calls) is local_first


# --- the nightly proof of the intraday copy -----------------------------------

PREV_BASE = "prod_2026-11-19_2000"


def _held_set(home, store_bytes):
    """A pulled set on the previous base holding ``store_bytes`` as its one
    small store."""
    folder = home / "standby" / "intraday" / PREV_BASE
    (folder / "db" / PAPER).parent.mkdir(parents=True)
    (folder / "db" / PAPER).write_bytes(store_bytes)
    (folder / "STATE.json").write_text(
        json.dumps({"base": PREV_BASE, "mode": "on",
                    "run_at": "2026-11-20T19:55:00"}), encoding="utf-8")
    return folder


def _with_previous(*between):
    """A peer that also lists the set's base, and any later one before GEN."""
    return FakeRemote({name: FakeRemote.make() for name in (PREV_BASE, *between, GEN)})


def test_a_night_proves_the_days_set_and_prunes_it(tmp_path, env):
    folder = _held_set(env[1], _db(100_000))
    status, _, _ = _go(tmp_path, env, remote=_with_previous())
    saved = _saved(env[1])
    assert status["result"] == "synced"
    assert saved["intraday_proof"]["result"] == "ok"
    assert saved["intraday_proof"]["base"] == PREV_BASE
    assert not folder.exists()


def test_a_proof_that_differs_does_not_fail_the_night(tmp_path, env):
    _held_set(env[1], _db(900_000))          # the new copy is far smaller
    status, _, _ = _go(tmp_path, env, remote=_with_previous())
    assert status["result"] == "synced" and status["detail"] == ""
    proof = _saved(env[1])["intraday_proof"]
    assert proof["result"] == "differs" and "shrank" in proof["detail"][0]
    assert (tmp_path / "gens" / GEN / ss.SYNCED).is_file()


def test_a_proof_that_raises_does_not_fail_the_night(tmp_path, env, monkeypatch, capsys):
    from tools import intraday_proof

    def boom(*a, **k):
        raise RuntimeError("no proof today")
    monkeypatch.setattr(intraday_proof, "nightly", boom)
    status, _, _ = _go(tmp_path, env)
    assert status["result"] == "synced" and status["detail"] == ""
    proof = _saved(env[1])["intraday_proof"]
    assert proof["result"] == "error" and "no proof today" in proof["detail"][0]
    assert "no proof today" in capsys.readouterr().out


def test_a_night_the_standby_missed_is_not_proved_by_an_older_set(tmp_path, env):
    # The standby never fetched the generation between, so only prod knows it.
    _held_set(env[1], _db(900_000))
    between = "prod_2026-11-19_2300"
    status, _, _ = _go(tmp_path, env, remote=_with_previous(between))
    proof = _saved(env[1])["intraday_proof"]
    assert status["result"] == "synced"
    assert (proof["result"], proof["base"]) == ("none", PREV_BASE)
    assert between in proof["detail"][0]


def test_a_box_without_sets_records_no_proof(tmp_path, env):
    _go(tmp_path, env)
    assert "intraday_proof" not in _saved(env[1])
