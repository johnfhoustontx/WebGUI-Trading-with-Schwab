"""The hand-run use of the apply (``tools/intraday_apply.py``): putting an archived
set, or one unpacked from the Drive archive, on a restored checkout. ``apply`` and
the rehearsal are faked here (they have their own tests); systemctl too.
Design: docs/plans/2026-12-29-intraday-copy-design.md, sections 4 and 6.
"""
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import test_intraday_apply as ta  # noqa: E402
from shared import standby_config  # noqa: E402
from shared.standby_config import Identity  # noqa: E402
from tools import intraday_apply as ia  # noqa: E402

BASE = "prod_2026-12-28_2000"


class Box:
    """A sets folder, a checkout and what the CLI was asked to do."""

    def __init__(self, tmp_path, monkeypatch):
        self.sets = tmp_path / "sets"
        self.into = tmp_path / "checkout"
        self.home = tmp_path / "home"
        self.generations = tmp_path / "generations"
        for folder in (self.sets / BASE, self.into, self.home):
            folder.mkdir(parents=True)
        self.lines, self.applied, self.rehearsed, self.asked = [], [], [], []
        self.state = "inactive"
        self.units, self.listing = "", 0      # list-units: its rows and exit status
        self.role = "standby"
        self.result = {"applied": [BASE], "skipped": [], "fell_back": [],
                       "code": "unchanged", "current_to": "2026-12-29T14:52:00"}
        monkeypatch.setattr(standby_config, "read_identity", lambda: (
            None if self.role is None else Identity("vps3", self.role, False)))
        monkeypatch.setattr(standby_config, "sync_settings",
                            lambda: {"generations": self.generations})
        monkeypatch.setattr(ia, "apply", self._record(self.applied))
        monkeypatch.setattr(ia, "rehearse", self._record(self.rehearsed))

    def _record(self, into):
        def fake(repo, sets_root, **kwargs):
            generations = pathlib.Path(kwargs["generations"])
            marked = [p.parent.name for p in generations.glob("*/SYNCED")]
            into.append({"repo": repo, "sets_root": sets_root, "marked": marked, **kwargs})
            return dict(self.result)
        return fake

    def systemctl(self, argv, **kwargs):
        self.asked.append(argv)
        if isinstance(self.state, Exception):
            raise self.state
        if "list-units" in argv:
            return subprocess.CompletedProcess(argv, self.listing, stdout=self.units,
                                               stderr="")
        return subprocess.CompletedProcess(argv, 0, stdout=self.state + "\n", stderr="")

    def synced(self, name):
        (self.generations / name).mkdir(parents=True)
        (self.generations / name / "SYNCED").write_text("x", encoding="utf-8")

    def main(self, *extra):
        argv = ["--sets", str(self.sets), "--into", str(self.into),
                "--home", str(self.home), *extra]
        return ia.main(argv, run=self.systemctl, out=self.lines.append)

    def said(self):
        return "\n".join(self.lines)


@pytest.fixture
def box(tmp_path, monkeypatch):
    b = Box(tmp_path, monkeypatch)
    b.synced(BASE)
    return b


def test_a_dry_run_is_the_default_and_applies_nothing(box):
    assert box.main() == 0
    assert box.applied == []
    assert len(box.rehearsed) == 1
    assert box.rehearsed[0]["repo"] == box.into
    assert "DRY RUN" in box.said()
    assert "--apply" in box.said()


def test_apply_calls_apply_and_leaves_the_sets_where_they_are(box):
    assert box.main("--apply") == 0
    assert box.rehearsed == []
    call = box.applied[0]
    assert call["archive"] is False
    assert call["repo"] == box.into
    assert call["sets_root"] == box.sets
    assert call["home"] == box.home
    assert call["marked"] == [BASE]


def test_a_named_generation_is_the_one_the_sets_are_judged_against(box, tmp_path):
    box.generations = tmp_path / "nothing_here"
    assert box.main("--apply", "--generation", "prod_2026-12-23_2000") == 0
    assert box.applied[0]["marked"] == ["prod_2026-12-23_2000"]


def test_with_no_known_generation_nothing_is_applied(box, tmp_path):
    box.generations = tmp_path / "nothing_here"
    assert box.main("--apply") == 2
    assert box.applied == []
    assert "--generation" in box.said()


def test_a_generation_that_is_not_a_name_is_refused(box):
    assert box.main("--apply", "--generation", "yesterday") == 2
    assert box.applied == []


@pytest.mark.parametrize("role", ["prod", None])
@pytest.mark.parametrize("state", ["active", "activating", "",
                                   FileNotFoundError("no systemctl")])
def test_a_box_that_may_be_prod_with_its_stack_up_is_refused(box, role, state):
    box.role, box.state = role, state
    for flags in ((), ("--apply",)):
        assert box.main(*flags) == 2
    assert box.applied == [] and box.rehearsed == []
    assert "--even-if-stack-running" in box.said()
    assert "systemctl --user stop trading-prod.target" in box.said()


def test_a_running_stack_can_be_overridden_by_name(box):
    box.role, box.state = "prod", "active"
    assert box.main("--apply", "--even-if-stack-running") == 0
    assert len(box.applied) == 1


def test_a_stopped_prod_box_is_allowed(box):
    box.role, box.state = "prod", "inactive"
    assert box.main("--apply") == 0
    assert box.asked[0][-1] == "trading-prod.target"


def test_a_single_unpacked_set_is_named_with_the_folder_it_needs(box, tmp_path):
    single = tmp_path / "intraday"
    single.mkdir()
    (single / "STATE.json").write_text(f'{{"base": "{BASE}"}}', encoding="utf-8")
    box.sets = single
    assert box.main("--apply") == 2
    assert box.applied == []
    assert BASE in box.said()


def test_a_folder_holding_no_set_is_refused_and_its_oddments_are_named(box, tmp_path):
    empty = tmp_path / "archive"
    (empty / f"{BASE}.failed-proof").mkdir(parents=True)
    box.sets = empty
    assert box.main("--apply") == 2
    assert f"{BASE}.failed-proof" in box.said()


def test_a_set_moved_aside_unapplied_says_why_before_it_is_used(box):
    (box.sets / BASE / ia.NOT_APPLIED).write_text("--no-intraday\n", encoding="utf-8")
    assert box.main() == 0
    assert "--no-intraday" in box.said()


def test_nothing_applied_or_a_fall_back_exits_one(box):
    box.result = {**box.result, "applied": [], "current_to": None,
                  "skipped": [(BASE, "its mode is measure, not on")]}
    assert box.main("--apply") == 1
    assert "none applied" in box.said()
    box.result = {"applied": [BASE], "skipped": [], "fell_back": ["x.db (bad)"],
                  "code": "unchanged", "current_to": "2026-12-29T14:52:00"}
    assert box.main("--apply") == 1
    assert "!! x.db (bad)" in box.said()


def test_a_code_move_prints_the_units_step(box):
    box.result = {**box.result, "code": "moved to " + "b" * 40}
    assert box.main("--apply") == 0
    assert "deploy.systemd.generate_units --install" in box.said()


def test_a_missing_checkout_is_refused(box, tmp_path):
    box.into = tmp_path / "no_such_checkout"
    assert box.main("--apply") == 2
    assert box.applied == []


prod_env, env = ta.prod_env, ta.env      # prod's day, held on a restored standby


def test_the_real_dry_run_and_apply_take_these_arguments(env, monkeypatch):
    """The faked calls above accept any keyword: this one runs the real two."""
    ta.publish(env)
    monkeypatch.setattr(standby_config, "read_identity",
                        lambda: Identity("vps3", "standby", False))
    monkeypatch.setattr(standby_config, "sync_settings",
                        lambda: {"generations": env["generations"]})
    argv = ["--sets", str(env["sets_root"]), "--into", str(env["repo"]),
            "--home", str(env["home"])]
    before, lines = ta.tree(env["repo"]), []
    assert ia.main(argv, run=env.git, out=lines.append) == 0, lines
    assert ta.tree(env["repo"]) == before
    assert ia.main([*argv, "--apply"], run=env.git, out=lines.append) == 0, lines
    assert ta.values(env["repo"]) == ta.values(env.prod["repo"])
    assert (env["sets_root"] / ta.GEN / "STATE.json").is_file()


def test_the_real_run_prints_a_gap_and_a_skipped_store_and_exits_one(env, monkeypatch):
    ta.evening(env, ta.NOW)
    ta.shutil.rmtree(env["sets_root"] / ta.GEN)
    ta.skip(env["sets_root"] / ta.GEN2, result="skipped: large, taken every 3 runs",
            at="2026-12-29T20:10:40")
    monkeypatch.setattr(standby_config, "read_identity",
                        lambda: Identity("vps3", "standby", False))
    argv = ["--sets", str(env["sets_root"]), "--into", str(env["repo"]),
            "--home", str(env["home"]), "--generation", ta.GEN]
    for flags in ((), ("--apply",)):
        lines = []
        assert ia.main([*argv, *flags], run=env.git, out=lines.append) == 1
        (first,) = [x for x in lines if "data is current to" in x]
        assert "GAP" in first
        assert any(x.startswith("  !! GAP: nothing is held") for x in lines)
        assert any(ta.SIGNALS in x and "expected" in x for x in lines)


def test_a_large_store_between_its_turns_alone_exits_zero(box):
    box.result = {**box.result, "expected": ["scalp.db: the copy used is from 09:50"]}
    assert box.main("--apply") == 0
    assert "!! scalp.db" in box.said()


def _unit(name, active):
    return f"{name} loaded {active} running x\n"


@pytest.mark.parametrize("unit", ["cos-hub.service", "neuralstrike-report-open.timer",
                                  "neuralstrike-report@open.service"])
@pytest.mark.parametrize("active", ["active", "activating", "deactivating", "reloading"])
def test_a_running_neighbour_counts_as_the_stack_running(box, unit, active):
    box.role, box.units = "prod", _unit(unit, active)
    for flags in ((), ("--apply",)):
        assert box.main(*flags) == 2
    assert box.applied == [] and box.rehearsed == []
    assert unit in box.said()
    assert box.main("--apply", "--even-if-stack-running") == 0


def test_neighbours_that_cannot_be_read_count_as_running(box):
    box.role, box.listing = "prod", 1
    assert box.main("--apply") == 2
    assert box.applied == []


def test_stopped_neighbours_are_no_bar_and_every_pattern_is_asked_for(box):
    box.role = "prod"
    box.units = _unit("cos-hub.service", "inactive") + _unit("x.service", "failed")
    assert box.main("--apply") == 0
    asked = next(a for a in box.asked if "list-units" in a)
    for spec in standby_config.neighbours():
        for pattern in spec["units"]:
            if not pattern.endswith(".d"):
                assert pattern.replace("@.", "@*.") in asked
    assert not any(a.endswith(".d") for a in asked)


@pytest.mark.parametrize("flags", [(), ("--apply",)])
def test_an_archived_folder_that_applies_nothing_lists_each_set_once(env, monkeypatch, flags):
    ta.publish(env)
    archived = env["sets_root"].parent / f"{ia.APPLIED}2026-09-30"
    env["sets_root"].rename(archived)
    state = archived / ta.GEN / "STATE.json"
    state.write_text(state.read_text(encoding="utf-8").replace('"on"', '"measure"'),
                     encoding="utf-8")
    monkeypatch.setattr(standby_config, "read_identity",
                        lambda: Identity("vps3", "standby", False))
    lines = []
    assert ia.main(["--sets", str(archived), "--into", str(env["repo"]),
                    "--home", str(env["home"]), "--generation", ta.GEN,
                    *flags], run=env.git, out=lines.append) == 1
    line = next(x for x in lines if "none applied" in x)
    assert line.count(f"{ta.GEN}:") == 1, line
    assert "its mode is measure" in line
