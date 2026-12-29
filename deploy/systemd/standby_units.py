"""The standby box's two unit pairs: the nightly pull (`tools/standby_sync.py`)
and the intraday pull (`tools/intraday_pull.py`).

    .venv/bin/python -m deploy.systemd.standby_units --install     # write + arm
    .venv/bin/python -m deploy.systemd.standby_units --uninstall

The standby installs NO stack unit (`trading-<env>-*`) and no target: with none
present nothing on it can be started by mistake, and the sync's promoted-box lock
reads `trading-prod.target`, which a takeover installs and a standby never has.
The one `trading-*` file it does carry is the failure notifier TEMPLATE, so a
failed night sends the same push every other unit's failure does.

Neither service has the start fence (`generate_units._with_fence`): the fence
refuses every stack unit on a box that is not prod, and these exist to run on one.
The intraday pull has no failure alert: an unreachable prod or a refused set is
recorded in status.json and pushed by the tools, not a failed unit.
Its cadence and time limit are read when the units are written: after changing
``[intraday] pull_interval_min`` or ``pull_timeout_s`` on this box, run
``--install`` again.
Design: docs/plans/2026-11-22-warm-standby-design.md, section 2, and
docs/plans/2026-12-29-intraday-copy-design.md, section 3.
"""
import argparse
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))

from deploy.systemd import generate_units as gu  # noqa: E402
from shared import standby_config  # noqa: E402

SERVICE = "standby-sync.service"
TIMER = "standby-sync.timer"
# The intraday pull (tools/intraday_pull.py); a takeover stops both by name.
INTRADAY_SERVICE = "standby-intraday.service"
INTRADAY_TIMER = "standby-intraday.timer"
SYNC_TIMEOUT_SEC = 7200


def _at():
    """``(hour, minute)`` of ``[sync] at``, which may arrive unpadded ("7:5")."""
    hh, mm = str(standby_config.sync_settings()["at"]).split(":")
    return int(hh), int(mm)


def render() -> dict:
    """``{unit filename: text}`` for the standby."""
    hh, mm = _at()
    svc = f"""[Unit]
Description=NeuralStrike standby - nightly pull from prod
# No PartOf, no [Install] and no start fence: the timer owns this, and the fence
# would refuse it on exactly the box it is for.

[Service]
Type=oneshot
WorkingDirectory={gu._workdir()}
Environment=PYTHONUNBUFFERED=1
Environment=TZ=America/Chicago
TimeoutStartSec={SYNC_TIMEOUT_SEC}
ExecStart={gu._python()} tools/standby_sync.py
"""
    tmr = f"""[Unit]
Description=NeuralStrike standby - nightly pull timer

[Timer]
# Derived from [sync] at in config/standby.toml.
OnCalendar=*-*-* {hh:02d}:{mm:02d}:00
Persistent=true
RandomizedDelaySec=60

[Install]
WantedBy=timers.target
"""
    out = {SERVICE: gu._with_failure_alert(SERVICE, svc), TIMER: tmr}
    out.update(_intraday_units())
    out.update(gu._notifier_unit())
    return out


def _intraday_units() -> dict:
    """The intraday pull and its timer. The time limit covers a first fetch of a
    whole set; a fetch that is cut off resumes from what rsync kept."""
    s = standby_config.intraday_settings()
    svc = f"""[Unit]
Description=NeuralStrike standby - intraday pull from prod
# No PartOf, no [Install], no start fence and no OnFailure: the timer owns this.

[Service]
Type=oneshot
WorkingDirectory={gu._workdir()}
Environment=PYTHONUNBUFFERED=1
Environment=TZ=America/Chicago
# The push for a silent prod takes its credentials from here (the first nightly
# sync restores the file).
EnvironmentFile={gu._env_file()}
# From config/standby.toml [intraday] pull_timeout_s.
TimeoutStartSec={s["pull_timeout_s"]}
ExecStart={gu._python()} tools/intraday_pull.py
"""
    tmr = f"""[Unit]
Description=NeuralStrike standby - intraday pull timer

[Timer]
# From config/standby.toml [intraday] pull_interval_min; after changing it, run
# standby_units --install again.
OnCalendar={gu._every(s["pull_interval_min"])}
AccuracySec=10s

[Install]
WantedBy=timers.target
"""
    return {INTRADAY_SERVICE: svc, INTRADAY_TIMER: tmr}


def _dest(dest):
    return pathlib.Path(dest or (pathlib.Path.home() / ".config" / "systemd" / "user"))


def install(dest=None) -> list:
    """Write the units into the systemd user directory. Returns written paths."""
    dest = _dest(dest)
    dest.mkdir(parents=True, exist_ok=True)
    written = []
    for name, text in render().items():
        p = dest / name
        p.write_text(text, encoding="utf-8")
        written.append(p)
    return written


def activate(runner=None) -> list:
    """``daemon-reload``, then ``enable --now`` both timers. ``[(unit, status)]``."""
    timers = (TIMER, INTRADAY_TIMER)
    ok, out = gu._run_systemctl(["daemon-reload"], runner)
    if not ok:
        return [(t, f"FAILED daemon-reload: {out}") for t in timers]
    results = []
    for t in timers:
        ok, out = gu._run_systemctl(["enable", "--now", t], runner)
        results.append((t, "ENABLED" if ok else f"FAILED: {out}"))
    return results


def uninstall(dest=None, runner=None) -> list:
    """Disable both timers, stop a running intraday pull and delete the files.
    Returns the paths removed."""
    gu._run_systemctl(["disable", "--now", TIMER], runner)
    gu._run_systemctl(["disable", "--now", INTRADAY_TIMER], runner)
    gu._run_systemctl(["stop", INTRADAY_SERVICE], runner)
    dest = _dest(dest)
    removed = []
    for name in (SERVICE, TIMER, INTRADAY_SERVICE, INTRADAY_TIMER):
        p = dest / name
        if p.exists():
            p.unlink()
            removed.append(p)
    gu._run_systemctl(["daemon-reload"], runner)
    return removed


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--install", action="store_true",
                    help="write the units and arm the timers")
    ap.add_argument("--uninstall", action="store_true",
                    help="disable the timers and delete the units")
    args = ap.parse_args(argv)
    if args.install and args.uninstall:
        ap.error("--install and --uninstall are exclusive")
    if args.install:
        for p in install():
            print(f"wrote {p}")
        failed = False
        for unit, status in activate():
            print(f"{status:>16}  {unit}")
            failed |= status.startswith("FAILED")
        return 1 if failed else 0
    if args.uninstall:
        for p in uninstall():
            print(f"removed {p}")
        return 0
    for name, text in render().items():
        print(f"# ===== {name} " + "=" * (60 - len(name)))
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
