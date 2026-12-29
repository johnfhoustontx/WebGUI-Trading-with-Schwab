"""The hourly Drive copy of the intraday set (tools/intraday_offsite.py).

rclone, age, tar and zstd are a fake ``run``: nothing is executed and nothing
reaches the network.
"""
import datetime as dt
import json
import pathlib
import shlex
import sys
import types

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))

from shared import standby_config  # noqa: E402
from tools import file_lock  # noqa: E402
from tools import intraday_copy  # noqa: E402
from tools import intraday_offsite as off  # noqa: E402

NOW = dt.datetime(2026, 12, 29, 11, 0)
RUN_AT = "2026-12-29T10:55:00"
PROD = types.SimpleNamespace(role="prod")
REMOTE_NAME = f"{off.REMOTE_DIR}/{off.NAME}"
REMOTE_NEW = f"{off.REMOTE_DIR}/{off.NEW_NAME}"


def _settings(**kw):
    out = {"mode": "on", "offsite_every_min": 60, "offsite_max_mb": 1500,
           "offsite_lock_wait_s": 10}
    out.update(kw)
    return out


class Fake:
    """The pipeline and rclone. ``fail`` names the step that fails."""

    def __init__(self, backups, *, fail=None, size=1000):
        self.backups, self.fail, self.size = backups, fail, size
        self.calls, self.packed, self.lock_free_at = [], None, {}
        self.remote = {off.NAME}

    def __call__(self, cmd, **kw):
        self.calls.append(cmd)
        step = "pack" if cmd[0] == "bash" else cmd[1]
        with file_lock.locked(self.backups / "intraday.lock") as free:
            self.lock_free_at[step] = free
        rc, stdout = 0, ""
        if step == "pack":
            top = self.backups / off.PACK / "intraday"
            self.packed = sorted(p.relative_to(top).as_posix()
                                 for p in top.rglob("*") if p.is_file())
            out = self.backups / off.PACK / off.NEW_NAME
            with open(out, "wb") as fh:
                fh.truncate(self.size)
        if self.fail == step:
            return types.SimpleNamespace(returncode=1, stdout="", stderr="boom")
        if step == "copy":
            self.remote.add(off.NEW_NAME)
        elif step == "deletefile":
            self.remote.discard(cmd[-1].rsplit("/", 1)[1])
        elif step == "moveto":
            self.remote.discard(off.NEW_NAME)
            self.remote.add(off.NAME)
        elif step == "lsf":
            stdout = "".join(f"{n}\n" for n in sorted(self.remote))
        return types.SimpleNamespace(returncode=rc, stdout=stdout, stderr="")

    def rclone(self, verb):
        return [c for c in self.calls if c[:2] == ["rclone", verb]]


@pytest.fixture
def box(tmp_path):
    backups = tmp_path / "backups"
    folder = backups / "intraday"
    for rel, text in {
        "STATE.json": json.dumps({"run_at": RUN_AT}),
        "BASE": "prod_2026-12-28_2000\n",
        "db/options-scanner/data/signals.db": "store",
        "gex/live.db": "rows",
        "gex/live.db.partial": "half",
        "STATE.json.abc.partial": "half",
        "db/options-scanner/data/signals.db-journal": "hot",
        "stray.txt": "not part of a set",
    }.items():
        path = folder / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    key = tmp_path / "backup-key.txt"
    key.write_text("# public key: age1example\n", encoding="utf-8")
    return types.SimpleNamespace(backups=backups, folder=folder, key=key)


def _run(box, fake, *, identity=PROD, settings=None, now=NOW, **kw):
    kw.setdefault("age_identity", box.key)
    kw.setdefault("sleep", lambda s: None)
    return off.run(now, identity=identity, backups=box.backups,
                   settings=settings or _settings(), run_cmd=fake,
                   out=lambda line: None, **kw)


def _record(box):
    return json.loads((box.backups / off.RECORD).read_text(encoding="utf-8"))


def _tree(folder):
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*"))


def test_an_upload_publishes_under_the_one_name(box):
    fake = Fake(box.backups)
    before = _tree(box.folder)
    ok, detail = _run(box, fake)
    assert ok, detail
    steps = [c[1] for c in fake.calls if c[0] == "rclone"]
    assert [s for s in steps if s != "lsf"] == ["copy", "check", "deletefile", "moveto"]
    delete = fake.rclone("deletefile")[0]
    assert "--drive-use-trash=false" in delete and delete[-1] == REMOTE_NAME
    assert fake.rclone("moveto")[0][2:4] == [REMOTE_NEW, REMOTE_NAME]
    assert fake.rclone("copy")[0][3] == off.REMOTE_DIR + "/"
    assert fake.remote == {off.NAME}
    assert off.REMOTE_DIR == "gdrive:TradingBackups/intraday"
    assert off.NAME == "intraday.tar.zst.age"
    assert _tree(box.folder) == before          # nothing written inside the set
    assert not (box.backups / off.PACK).exists()


def test_only_the_encrypted_archive_leaves_the_box(box):
    fake = Fake(box.backups)
    ok, detail = _run(box, fake)
    assert ok, detail
    (pack,) = [c for c in fake.calls if c[0] == "bash"]
    assert pack[:3] == ["bash", "-o", "pipefail"]
    stages = [s.strip() for s in pack[-1].split("|")]
    encrypt, written = stages[-1].split(">")
    assert shlex.split(encrypt) == ["age", "-r", "age1example"]
    assert not [s for s in stages[:-1] if ">" in s]      # nothing written in the clear
    (sent,) = fake.rclone("copy")
    assert shlex.split(written) == [sent[2]]
    assert pathlib.Path(sent[2]) == box.backups / off.PACK / off.NEW_NAME


def test_only_what_belongs_in_a_set_is_packed(box):
    fake = Fake(box.backups)
    _run(box, fake)
    assert fake.packed == ["BASE", "STATE.json",
                           "db/options-scanner/data/signals.db", "gex/live.db"]


def test_the_set_lock_is_held_while_packing_and_free_for_the_upload(box):
    fake = Fake(box.backups)
    _run(box, fake)
    assert fake.lock_free_at["pack"] is False
    assert fake.lock_free_at["copy"] is True
    assert fake.lock_free_at["moveto"] is True


def test_the_record_says_what_happened(box):
    _run(box, Fake(box.backups, size=2048))
    rec = _record(box)
    assert rec["result"] == "uploaded"
    assert rec["at"] == NOW.isoformat(timespec="seconds")
    assert rec["bytes"] == 2048
    assert rec["run_at"] == rec["uploaded_run_at"] == RUN_AT
    assert rec["uploaded_at"] == NOW.isoformat(timespec="seconds")
    assert isinstance(rec["seconds"], float)
    assert not list(box.backups.glob(off.RECORD + ".*"))


def test_an_unchanged_set_is_skipped(box):
    _run(box, Fake(box.backups))
    fake = Fake(box.backups)
    ok, detail = _run(box, fake, now=NOW + dt.timedelta(hours=1))
    assert ok and fake.calls == [], detail
    rec = _record(box)
    assert rec["result"] == "unchanged"
    assert rec["uploaded_at"] == NOW.isoformat(timespec="seconds")


def test_a_newer_set_is_uploaded(box):
    _run(box, Fake(box.backups))
    (box.folder / "STATE.json").write_text(json.dumps({"run_at": "2026-12-29T11:55:00"}))
    fake = Fake(box.backups)
    ok, _ = _run(box, fake)
    assert ok and fake.rclone("moveto")


def test_no_set_is_not_a_failure(box):
    (box.folder / "STATE.json").unlink()
    fake = Fake(box.backups)
    ok, detail = _run(box, fake)
    assert ok and fake.calls == []
    assert "no set" in detail


@pytest.mark.parametrize("identity,settings", [
    (None, _settings()),
    (types.SimpleNamespace(role="standby"), _settings()),
    (PROD, _settings(mode="off")),
    (PROD, _settings(offsite_every_min=0)),
])
def test_nothing_happens_off_prod_or_switched_off(box, identity, settings):
    fake = Fake(box.backups)
    ok, _ = _run(box, fake, identity=identity, settings=settings)
    assert ok and fake.calls == []
    assert not (box.backups / off.RECORD).exists()


def test_measure_packs_and_records_but_calls_no_rclone(box):
    fake = Fake(box.backups, size=2048)
    before = _tree(box.folder)
    ok, detail = _run(box, fake, settings=_settings(mode="measure"))
    assert ok, detail
    assert [c[0] for c in fake.calls] == ["bash"]
    assert fake.packed == ["BASE", "STATE.json",
                           "db/options-scanner/data/signals.db", "gex/live.db"]
    assert fake.lock_free_at["pack"] is False
    rec = _record(box)
    assert rec["result"] == "measured" and "not uploaded" in rec["detail"]
    assert rec["bytes"] == 2048 and isinstance(rec["seconds"], float)
    assert rec["run_at"] == RUN_AT
    assert rec["uploaded_at"] is None and rec["uploaded_run_at"] is None
    assert not (box.backups / off.PACK).exists() and _tree(box.folder) == before


def test_a_measured_set_is_still_uploaded_once_on(box):
    _run(box, Fake(box.backups), settings=_settings(mode="measure"))
    fake = Fake(box.backups)
    ok, detail = _run(box, fake)
    assert ok and fake.rclone("moveto"), detail


@pytest.mark.parametrize("why,key,size", [
    ("MB over the limit", "# public key: age1example\n", 51 * 1024 * 1024),
    ("recipient", "no key line\n", 1000),
])
def test_measure_fails_as_on_does(box, why, key, size):
    box.key.write_text(key, encoding="utf-8")
    fake = Fake(box.backups, size=size)
    ok, detail = _run(box, fake,
                      settings=_settings(mode="measure", offsite_max_mb=50))
    assert not ok and why in detail
    assert not [c for c in fake.calls if c[0] == "rclone"]
    assert _record(box)["result"] == "failed"
    assert not (box.backups / off.PACK).exists()


def test_no_recipient_uploads_nothing(box):
    box.key.write_text("AGE-SECRET-KEY-EXAMPLE\n", encoding="utf-8")
    fake = Fake(box.backups)
    ok, detail = _run(box, fake)
    assert not ok and fake.calls == []
    assert "recipient" in detail
    assert _record(box)["result"] == "failed"


def test_a_set_over_the_limit_is_not_uploaded(box):
    fake = Fake(box.backups, size=51 * 1024 * 1024)
    ok, detail = _run(box, fake, settings=_settings(offsite_max_mb=50))
    assert not ok
    assert "MB over the limit" in detail
    assert not [c for c in fake.calls if c[0] == "rclone"]
    assert not (box.backups / off.PACK).exists()
    assert _record(box)["bytes"] == 51 * 1024 * 1024


@pytest.mark.parametrize("step", ["pack", "copy", "check"])
def test_a_failed_step_leaves_the_old_drive_file(box, step):
    fake = Fake(box.backups, fail=step)
    ok, _ = _run(box, fake)
    assert not ok
    assert not fake.rclone("deletefile") and not fake.rclone("moveto")
    assert off.NAME in fake.remote
    assert not (box.backups / off.PACK).exists()
    rec = _record(box)
    assert rec["result"] == "failed" and rec.get("uploaded_run_at") is None


def test_an_old_file_that_would_not_go_is_not_doubled(box):
    # Drive keeps two files of one name: never move onto one still there.
    fake = Fake(box.backups, fail="deletefile")
    ok, detail = _run(box, fake)
    assert not ok and not fake.rclone("moveto"), detail


def test_a_first_upload_has_no_old_file_to_delete(box):
    class NoOld(Fake):
        def __call__(self, cmd, **kw):
            done = super().__call__(cmd, **kw)
            if cmd[:2] == ["rclone", "deletefile"]:
                done.returncode = 4
            return done

    fake = NoOld(box.backups)
    fake.remote.clear()
    ok, detail = _run(box, fake)
    assert ok, detail


def test_a_failed_move_is_tried_again(box):
    ok, _ = _run(box, Fake(box.backups, fail="moveto"))
    assert not ok
    fake = Fake(box.backups)
    ok, detail = _run(box, fake)
    assert ok and fake.rclone("moveto"), detail


def test_a_busy_set_lock_skips_the_run(box):
    fake = Fake(box.backups)
    naps = []
    with file_lock.locked(box.backups / "intraday.lock") as held:
        assert held
        ok, detail = _run(box, fake, sleep=naps.append)
    assert ok and fake.calls == [], detail
    assert sum(naps) == 10
    assert _record(box)["result"] == "busy"


def test_a_lock_freed_within_the_wait_is_taken(box):
    holder = file_lock.locked(box.backups / "intraday.lock")
    assert holder.__enter__()
    released = []

    def sleep(_s):
        if not released:
            released.append(holder.__exit__(None, None, None))

    fake = Fake(box.backups)
    ok, detail = _run(box, fake, sleep=sleep)
    assert ok and fake.rclone("moveto"), detail


def test_a_second_upload_at_once_does_nothing(box):
    fake = Fake(box.backups)
    with file_lock.locked(box.backups / off.LOCK) as held:
        assert held
        ok, _ = _run(box, fake)
    assert ok and fake.calls == []


def test_the_set_lock_is_the_copys_own():
    assert off.SET_LOCK == intraday_copy.LOCK


def test_a_run_that_blows_up_leaves_no_archive(box):
    def boom(cmd, **kw):
        if cmd[0] == "bash":
            (box.backups / off.PACK / off.NEW_NAME).write_bytes(b"x")
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        _run(box, boom)
    assert not (box.backups / off.PACK).exists()


def test_the_lock_wait_is_a_setting():
    assert standby_config.intraday_settings()["offsite_lock_wait_s"] == 60
    assert standby_config.INTRADAY_BOUNDS["offsite_lock_wait_s"] == (0, 600)


def test_main_exits_by_the_result(monkeypatch, capsys):
    monkeypatch.setattr(off, "run", lambda now, **kw: (False, "3 MB over the limit"))
    monkeypatch.setattr(off.standby_config, "read_identity", lambda: PROD)
    assert off.main() == 1
    assert "3 MB over the limit" in capsys.readouterr().out
    monkeypatch.setattr(off, "run", lambda now, **kw: (True, "uploaded"))
    assert off.main() == 0
