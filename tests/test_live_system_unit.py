"""The public website as a system unit under its own user (audit SE-09).

docs/plans/2026-12-06-public-site-own-user-design.md. These pin the unit's
isolation, the fixed fence command, the one-unit sudoers grant, and the
switch-over: nothing changes on a box until the system unit is installed.
"""
import configparser
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from deploy.systemd import generate_units as units  # noqa: E402
from repo_paths import ENV_NAME  # noqa: E402

LIVE = units.unit_name("webgui_live")
POSIX_ROOT = pathlib.PurePosixPath("/home/operator/dev")


@pytest.fixture(autouse=True)
def _posix_root(monkeypatch):
    """The unit is a Linux file: render it for a Linux checkout from any host."""
    monkeypatch.setattr(units, "REPO_ROOT", POSIX_ROOT)


def _parse(text):
    cp = configparser.ConfigParser(strict=False, interpolation=None, delimiters=("=",))
    cp.optionxform = str
    cp.read_string(text)
    return cp


def _multi(text, key):
    """Every value of ``key`` (systemd allows a key more than once)."""
    return [line.split("=", 1)[1] for line in text.splitlines() if line.startswith(key + "=")]


@pytest.fixture
def system(monkeypatch):
    monkeypatch.setattr(units, "live_is_system_unit", lambda: True)


@pytest.fixture
def user(monkeypatch):
    monkeypatch.setattr(units, "live_is_system_unit", lambda: False)


def test_the_unit_runs_under_a_throwaway_user_with_nothing_but_its_files():
    text = units.live_system_unit_text()
    svc = _parse(text)["Service"]
    assert svc["DynamicUser"] == "yes"
    assert svc["ProtectHome"] == "tmpfs"
    assert svc["ProtectSystem"] == "strict"
    assert svc["NoNewPrivileges"] == "yes"
    assert svc["CapabilityBoundingSet"] == ""
    assert svc["PrivateTmp"] == "yes" and svc["PrivateDevices"] == "yes"
    assert svc["ProtectProc"] == "invisible", "other processes' environments hold the secrets"
    assert svc["UMask"] == "0077"
    binds = " ".join(_multi(text, "BindReadOnlyPaths")).split()
    root = units._workdir()
    for part in ("repo_paths.py", "webgui", "shared", "config", "deploy/site", ".venv"):
        assert str(root / part) in binds, part
    # Never the checkout itself, the services, the stores or the secrets.
    assert str(root) not in binds
    for forbidden in ("services", "options-scanner", ".env", "logs", "schwab-proxy"):
        assert not [b for b in binds if b == str(root / forbidden)], forbidden
    hidden = " ".join(_multi(text, "InaccessiblePaths"))
    assert str(root / "shared" / "data") in hidden
    assert "BindPaths=" not in text, "nothing of the checkout may be writable"


def test_the_stack_secrets_stay_unreadable():
    """``.env.live`` is read by PID 1 before the drop; the stack's ``.env`` is
    named nowhere in the unit."""
    text = units.live_system_unit_text()
    svc = _parse(text)["Service"]
    assert svc["EnvironmentFile"] == str(units._live_env_file())
    tokens = text.replace("=", " ").split()
    assert str(units._env_file()) not in tokens


def test_a_path_with_a_space_is_refused(monkeypatch):
    """BindReadOnlyPaths= splits on spaces: a checkout path holding one would
    bind the wrong folders, so the generator refuses rather than writes it."""
    monkeypatch.setattr(units, "REPO_ROOT", pathlib.PurePosixPath("/home/op/my dev"))
    with pytest.raises(ValueError):
        units.live_system_unit_text()


def test_the_one_writable_place_is_its_state_directory():
    text = units.live_system_unit_text()
    svc = _parse(text)["Service"]
    state = svc["StateDirectory"]
    assert state == f"trading-{ENV_NAME}-webgui_live"
    envs = _multi(text, "Environment")
    assert f"HOME=/var/lib/{state}" in envs
    assert f"NICEGUI_STORAGE_PATH=/var/lib/{state}" in envs
    assert "PYTHONDONTWRITEBYTECODE=1" in envs
    assert "TZ=America/Chicago" in envs


def test_the_standby_skips_it_with_a_fixed_command_and_no_repo_code_as_root():
    """A system unit cannot require the user-level fence. The only command run
    with ``+`` (as root) is a fixed grep on the box identity file; a role of
    ``standby`` makes ExecCondition fail, which SKIPS the unit."""
    text = units.live_system_unit_text()
    privileged = [line for line in text.splitlines()
                  if line.split("=", 1)[0].startswith("Exec") and "=+" in line]
    assert len(privileged) == 1, privileged
    cond = privileged[0]
    assert cond.startswith("ExecCondition=+/bin/sh -c ")
    assert 'role' in cond and "standby" in cond and "box.toml" in cond
    assert str(units._python()) not in cond and ".py" not in cond


def test_it_runs_the_public_entrypoint_and_restarts_on_failure():
    svc = _parse(units.live_system_unit_text())["Service"]
    assert svc["ExecStart"] == f"{units._python()} webgui/live_main.py"
    assert svc["Restart"] == "on-failure"
    assert (svc["MemoryHigh"], svc["MemoryMax"]) == (units.LIVE_MEMORY_HIGH, units.LIVE_MEMORY_MAX)


def test_it_is_a_system_unit_not_part_of_the_user_target():
    cp = _parse(units.live_system_unit_text())
    assert cp["Install"]["WantedBy"] == "multi-user.target"
    assert "PartOf" not in cp["Unit"]
    assert "OnFailure" not in cp["Unit"]


def test_the_sudoers_grant_is_one_unit_three_verbs():
    text = units.sudoers_text("someone")
    rules = [line for line in text.splitlines() if line and not line.startswith("#")]
    assert len(rules) == 1
    rule = rules[0]
    assert rule.startswith("someone ALL=(root) NOPASSWD: ")
    commands = [c.strip() for c in rule.split("NOPASSWD:", 1)[1].split(",")]
    assert commands == [f"/usr/bin/systemctl {verb} {LIVE}"
                        for verb in ("restart", "start", "stop")]
    assert "*" not in rule and "ALL" not in rule.split("NOPASSWD:", 1)[1]


def test_the_sudoers_file_name_has_no_dot():
    """sudo skips a file in sudoers.d whose name contains a dot."""
    assert "." not in units.SUDOERS_NAME


# ── the switch-over ──────────────────────────────────────────────────────────

def test_until_installed_nothing_changes(user):
    out = units.render_all()
    assert LIVE in out
    assert LIVE in out[units.target_name()]
    assert LIVE not in units.retired_units()


def test_once_installed_the_user_unit_is_retired(system):
    out = units.render_all()
    assert LIVE not in out
    assert LIVE not in out[units.target_name()]
    assert LIVE in units.retired_units()


def test_both_files_are_staged_for_the_owner_to_install(tmp_path):
    written = units.stage_system_files(tmp_path)
    names = sorted(p.name for p in written)
    assert names == sorted([LIVE, units.SUDOERS_NAME])
    assert (tmp_path / LIVE).read_text(encoding="utf-8") == units.live_system_unit_text()


def test_the_install_commands_check_the_sudoers_file_first(tmp_path):
    cmds = units.system_install_commands(tmp_path)
    joined = "\n".join(cmds)
    assert joined.index("visudo -cf") < joined.index("/etc/sudoers.d/")
    assert f"systemctl enable --now {LIVE}" in joined
    assert f"systemctl --user disable --now {LIVE}" in joined
