"""The intraday copy's units and timers, rendered by the two generators.

Prod's three (copy, Drive copy, watch) come from ``generate_units``; the
standby's pull from ``standby_units``. Every cadence and time limit is read from
``[intraday]`` in config/standby.toml. Nothing here touches systemd: the text is
rendered and read. Design: docs/plans/2026-12-29-intraday-copy-design.md.
"""
import pathlib

import pytest

from deploy.systemd import generate_units as gu
from deploy.systemd import standby_units as su
from repo_paths import ENV_NAME
from shared import standby_config

ROOT = pathlib.Path(__file__).resolve().parents[1]
POSIX_ROOT = pathlib.PurePosixPath("/home/administrator/dev")

COPY = f"trading-{ENV_NAME}-intraday-copy"
OFFSITE = f"trading-{ENV_NAME}-intraday-offsite"
WATCH = f"trading-{ENV_NAME}-intraday-watch"
PROD = {f"{u}.{kind}" for u in (COPY, OFFSITE, WATCH) for kind in ("service", "timer")}
PULL, PULL_TIMER = "standby-intraday.service", "standby-intraday.timer"


@pytest.fixture(autouse=True)
def _posix_root(monkeypatch):
    monkeypatch.setattr(gu, "REPO_ROOT", POSIX_ROOT)


def _set(monkeypatch, **values):
    real = standby_config.intraday_settings()
    monkeypatch.setattr(standby_config, "intraday_settings",
                        lambda: {**real, **values})


def _values(text, key):
    return [line.split("=", 1)[1] for line in text.splitlines()
            if line.startswith(key + "=")]


def _one(text, key):
    found = _values(text, key)
    assert len(found) == 1, (key, found)
    return found[0]


def _calendar(out, unit):
    return _one(out[f"{unit}.timer"], "OnCalendar")


# --- prod ------------------------------------------------------------------
def test_prod_renders_the_six_units_and_arms_the_three_timers():
    out = gu.render_all()
    assert PROD <= set(out)
    assert {n for n in PROD if n.endswith(".timer")} <= set(gu.timer_units())


@pytest.mark.parametrize("unit, tool", [(COPY, "intraday_copy.py"),
                                        (OFFSITE, "intraday_offsite.py"),
                                        (WATCH, "intraday_watch.py")])
def test_prod_service_is_a_oneshot_outside_the_stack(unit, tool):
    text = gu.render_all()[f"{unit}.service"]
    assert _one(text, "Type") == "oneshot"
    assert _one(text, "ExecStart") == f"{POSIX_ROOT}/.venv/bin/python tools/{tool}"
    assert _one(text, "WorkingDirectory") == str(POSIX_ROOT)
    assert "TZ=America/Chicago" in _values(text, "Environment")
    assert _one(text, "EnvironmentFile") == f"{POSIX_ROOT}/.env"
    assert _values(text, "PartOf") == _values(text, "Restart") == []
    assert "[Install]" not in text.splitlines()
    assert _values(text, "OnFailure") == [
        f"trading-{ENV_NAME}-notify-failure@%n.service"]
    assert gu.unit_name(f"intraday-{unit.rsplit('-', 1)[1]}") not in gu._target_text()


@pytest.mark.parametrize("unit", [COPY, OFFSITE, WATCH])
def test_prod_timer_shape(unit):
    text = gu.render_all()[f"{unit}.timer"]
    assert _one(text, "WantedBy") == "timers.target"
    assert "Persistent=" not in text
    assert len(_values(text, "OnCalendar")) == 1


def test_default_schedules():
    out = gu.render_all()
    assert _calendar(out, COPY) == "*:2/5:40"
    assert _calendar(out, OFFSITE) == "*:09"
    assert _calendar(out, WATCH) == "*:0/15"


def test_copy_starts_after_the_minute_and_nothing_blurs_it():
    text = gu.render_all()[f"{COPY}.timer"]
    assert _one(text, "AccuracySec") == "1s"
    assert _one(text, "RandomizedDelaySec") == "0"


def test_the_watch_and_copy_run_every_day():
    out = gu.render_all()
    for unit in (COPY, OFFSITE, WATCH):
        assert "Mon" not in _calendar(out, unit)


@pytest.mark.parametrize("minutes, second, want", [
    (1, 40, "*:0/1:40"), (2, 40, "*:0/2:40"), (7, 40, "*:2/7:40"), (10, 5, "*:2/10:05"),
    (57, 40, "*:2/57:40"), (58, 40, "*:0/58:40"), (59, 40, "*:0/59:40"),
    (60, 40, "*:02:40")])
def test_copy_schedule_follows_the_settings(monkeypatch, minutes, second, want):
    _set(monkeypatch, interval_min=minutes, copy_start_sec=second)
    assert _calendar(gu.render_all(), COPY) == want


@pytest.mark.parametrize("minutes, want", [
    (15, "*:4/15"), (1, "*:0/1"), (2, "*:0/2"), (55, "*:4/55"), (56, "*:0/56"),
    (59, "*:0/59"), (60, "*:09"),
    (90, "*:09"),          # never less often than asked
    (120, "0/2:09"), (360, "0/6:09"), (1440, "0:09")])
def test_offsite_schedule_follows_the_settings(monkeypatch, minutes, want):
    _set(monkeypatch, offsite_every_min=minutes)
    assert _calendar(gu.render_all(), OFFSITE) == want


def _fires(line):
    """The seconds of the hour an hourly-or-faster line fires at."""
    minute, _, second = line.removeprefix("*:").partition(":")
    start, _, step = minute.partition("/")
    minutes = range(int(start), 60, int(step)) if step else [int(start)]
    return [m * 60 + int(second or 0) for m in minutes]


def test_a_refresh_keeps_off_the_heavy_gamma_minutes_and_the_drive_copy():
    """The heavy gamma poll starts at second 20 of minutes 0, 5, 10. The Drive copy
    holds the set's lock while it packs, and a refresh that meets it is left out."""
    out = gu.render_all()
    refreshes = _fires(_calendar(out, COPY))
    assert len(refreshes) == 12 and not [s for s in refreshes if s // 60 % 5 == 0]
    (drive,) = _fires(_calendar(out, OFFSITE))
    assert max(s - drive for s in refreshes if s < drive) <= -60
    assert min(s - drive for s in refreshes if s > drive) >= 180


def _systemd_takes(line):
    """systemd (calendarspec.c, chain_valid) refuses a field whose start is past
    the field's last value, or whose start plus step is: ``*:2/59`` does not load."""
    fields = line.split(":")
    assert 2 <= len(fields) <= 3, line
    for field, last in zip(fields, (23, 59, 59)):
        if field == "*":
            continue
        start, _, step = field.partition("/")
        assert int(start) <= last, line
        if step:
            assert int(step) > 0 and int(start) + int(step) <= last, line


# Every way _every() is called: the offsets, and the copy's seconds.
@pytest.mark.parametrize("offset, hour_minute", [(0, 0), (4, 9)])
def test_every_accepted_cadence_renders_a_line_systemd_takes(offset, hour_minute):
    for minutes in range(1, 1441):
        _systemd_takes(gu._every(minutes, offset=offset, hour_minute=hour_minute))


def test_every_copy_start_second_renders_a_line_systemd_takes():
    for minutes in range(1, 61):
        for second in range(60):
            line = gu._every(minutes, offset=2, hour_minute=2, second=second)
            _systemd_takes(line)
            assert line.endswith(f":{second:02d}"), line


def test_no_offsite_timer_when_the_drive_copy_is_off(monkeypatch):
    _set(monkeypatch, offsite_every_min=0)
    out = gu.render_all()
    assert f"{OFFSITE}.service" in out
    assert f"{OFFSITE}.timer" not in out
    assert f"{OFFSITE}.timer" not in gu.timer_units()


@pytest.mark.parametrize("minutes, want", [(5, "*:0/5"), (60, "*:00"), (30, "*:0/30")])
def test_watch_schedule_follows_the_settings(monkeypatch, minutes, want):
    _set(monkeypatch, watch_every_min=minutes)
    assert _calendar(gu.render_all(), WATCH) == want


def test_prod_time_limits(monkeypatch):
    out = gu.render_all()
    assert _one(out[f"{COPY}.service"], "TimeoutStartSec") == "1800"
    assert _one(out[f"{OFFSITE}.service"], "TimeoutStartSec") == "1800"
    assert _one(out[f"{WATCH}.service"], "TimeoutStartSec") == str(gu.NOTIFY_TIMEOUT_SEC)
    _set(monkeypatch, copy_timeout_s=600, offsite_timeout_s=900)
    out = gu.render_all()
    assert _one(out[f"{COPY}.service"], "TimeoutStartSec") == "600"
    assert _one(out[f"{OFFSITE}.service"], "TimeoutStartSec") == "900"


def test_the_copy_unit_says_a_long_run_is_not_overlapped():
    text = gu.render_all()[f"{COPY}.service"]
    assert "does not overlap itself" in text


def test_copy_and_offsite_yield_to_the_stack():
    out = gu.render_all()
    for unit in (COPY, OFFSITE):
        text = out[f"{unit}.service"]
        assert _one(text, "Nice") == "10"
        assert _one(text, "IOSchedulingClass") == "idle"
    assert "IOSchedulingClass=" not in out[f"{WATCH}.service"]


def test_no_port_or_foreign_home_path_in_any_intraday_unit():
    texts = [t for n, t in gu.render_all().items() if n in PROD]
    texts += [t for n, t in su.render().items() if n in (PULL, PULL_TIMER)]
    assert len(texts) == 8
    for text in texts:
        assert "--port" not in text
        for word in text.split():
            if "/home/" in word:
                assert word.split("=", 1)[-1].startswith(str(POSIX_ROOT)), word


# --- the standby's pull ----------------------------------------------------
def test_pull_service():
    text = su.render()[PULL]
    assert _one(text, "Type") == "oneshot"
    assert _one(text, "ExecStart") == (
        f"{POSIX_ROOT}/.venv/bin/python tools/intraday_pull.py")
    assert _one(text, "WorkingDirectory") == str(POSIX_ROOT)
    assert "TZ=America/Chicago" in _values(text, "Environment")
    assert _one(text, "EnvironmentFile") == f"{POSIX_ROOT}/.env"
    assert _one(text, "TimeoutStartSec") == "1800"
    # An unreachable prod is recorded, never a failed unit; no fence: it must run
    # on a box that is not prod.
    assert "OnFailure=" not in text
    assert gu.fence_name() not in text
    assert _values(text, "PartOf") == []
    assert "[Install]" not in text.splitlines()


def test_pull_timer():
    text = su.render()[PULL_TIMER]
    assert _one(text, "OnCalendar") == "*:0/2"
    assert _one(text, "AccuracySec") == "10s"
    assert "Persistent=" not in text
    assert _one(text, "WantedBy") == "timers.target"


def test_pull_follows_the_settings(monkeypatch):
    _set(monkeypatch, pull_interval_min=10, pull_timeout_s=2400)
    out = su.render()
    assert _one(out[PULL_TIMER], "OnCalendar") == "*:0/10"
    assert _one(out[PULL], "TimeoutStartSec") == "2400"


def _recorder(fail_on=None):
    calls = []

    def runner(cmd):
        calls.append(cmd[2:])
        return (cmd[-1] != fail_on), ""

    return calls, runner


def test_activate_enables_both_timers():
    calls, runner = _recorder()
    got = su.activate(runner)
    assert calls[0] == ["daemon-reload"]
    assert ["enable", "--now", su.TIMER] in calls
    assert ["enable", "--now", PULL_TIMER] in calls
    assert got == [(su.TIMER, "ENABLED"), (PULL_TIMER, "ENABLED")]


def test_activate_says_which_timer_failed():
    _calls, runner = _recorder(fail_on=PULL_TIMER)
    got = dict(su.activate(runner))
    assert got[su.TIMER] == "ENABLED"
    assert got[PULL_TIMER].startswith("FAILED")


def test_uninstall_stops_disables_and_removes_the_pull(tmp_path):
    su.install(tmp_path)
    calls, runner = _recorder()
    removed = su.uninstall(tmp_path, runner=runner)
    assert ["disable", "--now", PULL_TIMER] in calls
    assert ["stop", PULL] in calls
    assert {p.name for p in removed} == {su.SERVICE, su.TIMER, PULL, PULL_TIMER}
    assert not (tmp_path / PULL).exists() and not (tmp_path / PULL_TIMER).exists()
    assert calls[-1] == ["daemon-reload"]


def test_provision_prints_the_step_that_lets_caddy_reach_the_site():
    text = (ROOT / "deploy" / "standby" / "provision.sh").read_text(encoding="utf-8")
    closing = text[text.rindex("cat <<EOF"):]
    assert "setfacl -m u:caddy:--x ~" in closing and "acl" in text.split("PKGS=")[1][:400]


def test_provision_names_the_pull_timer_and_how_to_add_it():
    text = (ROOT / "deploy" / "standby" / "provision.sh").read_text(encoding="utf-8")
    closing = text[text.index("DONE on this box"):]
    assert PULL_TIMER in closing
    assert ".venv/bin/python -m deploy.systemd.standby_units --install" in closing
