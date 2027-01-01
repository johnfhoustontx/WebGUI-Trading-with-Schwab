"""Emit the systemd **user** units that run this checkout's stack.

These are GENERATED, not hand-written, and there are no ``.service`` files in
git. Every value comes from ``repo_paths`` -- ports, the checkout root, the
environment name, whether this environment owns a proxy -- for exactly the
reason ports live in one config file: a committed unit file would be a second
copy of all of that, free to drift from the first, and the drift would only
show up as a Restart button that errors in prod.

Run it in the checkout you want units for::

    .venv/bin/python -m deploy.systemd.generate_units --install
    systemctl --user enable --now trading-<env>.target

``--install`` does the ``daemon-reload`` itself and ARMS every timer it wrote
(``activate()``); only the target is left to you, because enabling that is the
deliberate act of making this checkout the one that starts at boot. Until
2026-09-09 the recipe here was ``daemon-reload`` plus the target and nothing
else, so a generated ``.timer`` was a FILE and not a schedule -- see
``activate()`` for what that cost.

**Why user units and not system units.** The System Status page restarts its own
siblings with ``systemctl --user``. That needs no polkit rule and no sudoers
entry; a system-unit equivalent would mean handing root to a network-facing app.
``loginctl enable-linger <user>`` is what makes them start at boot and survive
logout.

**What these replace.** ``wait_and_run.bat``'s port waiting (``After=`` +
``ExecStartPre``), ``start_all_wt.bat``'s ordering (``Requires=``/``After=``),
``tools/watchdog.py``'s storm-capped restarts (``Restart=`` +
``StartLimitBurst``), ``stop_all.py``'s WMI hunt for this checkout's PIDs
(``PartOf=`` -- systemd owns the PIDs), and the ``logs\\*.out.log`` redirection
(the journal).
"""
import argparse
import pathlib
import shutil
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))

from repo_paths import (ENV_NAME, IS_DEV, NICEGUI_LIVE_PORT,  # noqa: E402
                        NICEGUI_PORT, OWNS_PROXY, PROXY_PORT, REPO_ROOT,
                        SERVICE_PORTS)
from shared.market_calendar import slot_times  # noqa: E402
import repo_paths  # noqa: E402
from shared import service_limits  # noqa: E402 - the memory caps, config/services.toml [memory]
from shared import standby_config  # noqa: E402 - the intraday copy's cadences and limits



def _python():
    """The venv interpreter, as a POSIX path.

    Computed per call, not frozen at import, so a test can point REPO_ROOT at a
    POSIX root and exercise the real Linux shape from any host. `as_posix` because
    a unit file is a Linux artifact unconditionally -- there is no case where a
    backslash in one is correct.
    """
    return pathlib.PurePosixPath(REPO_ROOT.as_posix()) / ".venv" / "bin" / "python"


def _env_file():
    """The checkout's own ``.env`` -- where every STACK secret lives.

    ``ANTHROPIC_API_KEY``, ``TELEGRAM_BOT_TOKEN``, ``PROXY_SHARED_SECRET``,
    ``SMS_SMTP_APP_PASSWORD``, ``DISCORD_WEBHOOK_URL``, ``MEMURAI_PASSWORD``,
    ``GAMMA_BRIEFING_WEBHOOK_URL``. A secret belongs here when it belongs to the
    CHECKOUT; one owned by the operator rather than by this tree would live
    outside it, in its own 0600 file named by its own constant.

    ⚠ **The public live unit does NOT load this file** -- see
    :func:`_live_env_file`. That is the one exception, and it is about BLAST
    RADIUS rather than ownership.
    """
    return pathlib.PurePosixPath(REPO_ROOT.as_posix()) / ".env"


def _live_env_file():
    """``.env.live`` -- the PUBLIC process's own, minimal environment.

    ``webgui_live`` is the one internet-facing, unauthenticated process in the
    fleet, and until 2026-09-07 it loaded the same ``.env`` as everything else:
    the strongest credential set in the fleet held by the weakest-protected
    process. It needs exactly two values -- ``REDIS_LIVE_URL`` (the read-only
    Redis ACL user) and ``MEMURAI_PASSWORD`` (which redis-py uses only when
    ``REDIS_LIVE_URL`` names a user without a password; a password IN the URL
    wins over the explicit kwarg ``shared/bus`` passes -- verified, not assumed).

    ⚠ No current code path in this process reads any of the others; the module
    closure was swept for ``os.environ`` sinks and found none. The split is not
    a bug fix, it is the difference between "an RCE in NiceGUI costs the public
    screens" and "an RCE in NiceGUI costs the Anthropic key and the Telegram
    bot". Blast radius is worth bounding before there is a reason to.

    **No leading '-', deliberately, and the reasoning is now stronger than the
    house rule.** A ``-`` would start the unit with the file missing -- which
    means with no ``REDIS_LIVE_URL``, which ``live_main.require_acl_url``
    refuses to serve prod in anyway. So the dash cannot buy a running process;
    it can only replace a systemd error naming the exact missing path with a
    Python one naming the variable. Fail at the more specific message.
    """
    return pathlib.PurePosixPath(REPO_ROOT.as_posix()) / ".env.live"


def _workdir():
    return pathlib.PurePosixPath(REPO_ROOT.as_posix())

# A crash-looping component is retried a few times and then LEFT DOWN and
# logged, rather than thrashed forever -- the same contract tools/watchdog.py
# had via MAX_RESTARTS / STORM_WINDOW_SEC.
RESTART_SEC = 5
START_LIMIT_BURST = 5
START_LIMIT_INTERVAL_SEC = 300

# How long a service waits for the proxy to ANSWER HTTP before giving up.
PROXY_WAIT_TIMEOUT_SEC = 120

# The nightly backup encrypts ~1.5 GB and uploads it (6m18s measured). A oneshot
# would otherwise inherit the 90s default and be killed mid-upload.
BACKUP_TIMEOUT_SEC = 7200

# The failure notifier and the token watch: two short HTTP posts with an
# 8-second timeout each, plus one proxy /health read.
NOTIFY_TIMEOUT_SEC = 120

# The flow-delta instrumentation fans 91 symbols out through the proxy and took
# ~5 minutes measured on 09-01 and 09-09. The ceiling is deliberately generous
# rather than tight: the run is once a day, off the hot path, and the failure it
# must not have is being SIGTERMed partway -- which would leave a truncated
# report that still looks like a report.
FLOW_DELTA_TIMEOUT_SEC = 1800

# The HIRO report replays four symbols' sessions from SQLite: ~0.3 s measured on
# synthetic full days. The ceiling only has to clear the 90s default by a margin
# that a slow disk or a long keep_sessions history cannot reach.
HIRO_REPORT_TIMEOUT_SEC = 600

# The Gamma Archive reads a session's rows one at a time from a store of about
# 2 GB. A first run may hold several sessions. A run killed here loses nothing:
# each session is one transaction, and the next run redoes it.
GEX_ARCHIVE_TIMEOUT_SEC = 3600

# The journal labeler fetches two years of daily bars per distinct symbol that
# has a matured reading, through the proxy's 5 req/s. Usually a handful of
# symbols; the ceiling covers a catch-up night over the whole rank-board universe.
LABEL_JOURNAL_TIMEOUT_SEC = 900

# The swing refit pulls five years of daily bars for ~90 symbols (8 at a time)
# and runs a walk-forward fit. MEASURED 2026-09-27 on vps2 at Nice 10: 2240 s
# (37 min), almost all of it single-core CPU. Two hours is ~3x that, for a busier
# box or a longer history. Generous for the same reason as flow-delta: a SIGTERM
# partway must never be what decides whether a model ships.
SWING_REFIT_TIMEOUT_SEC = 7200

# The listed-stocks re-rank makes about 100 proxy calls two seconds apart:
# ~5 minutes MEASURED 2026-10-13 on vps2 for 5,920 symbols. Half an hour covers
# a file several times that size or a slow Schwab. A SIGTERM partway cannot
# corrupt the file (it is replaced in one step at the end) but skips the week.
STOCK_RANK_TIMEOUT_SEC = 1800

# ── The public process's memory cap ──────────────────────────────────────────
# ⚠ ONLY the public unit carries these, and that is deliberate. The other eight
# are not internet-facing and a wrong value there kills the trading stack.
#
# WHY AT ALL. `webgui_live` is unauthenticated and unthrottled: Caddy's
# rate_limit needs an xcaddy build (see deploy/caddy/generate_caddyfile.py's
# docstring) and none is in place. Measured: 20 plain unauthenticated
# `GET /desk` requests created 20 NiceGUI `Client` objects retaining ~619 KB
# EACH against an empty cache -- no websocket, no cookie. NiceGUI prunes
# socketless clients after 60 s on a 10 s timer, so the window is ~70 s, but
# nothing bounds the arrival rate; at 100 req/s that is thousands of live
# clients holding 4 GB+. Websocket connections have no cap and no prune at all.
# This does NOT stop that. It decides WHO DIES when it happens: the public
# screens, alone, restarted by Restart=on-failure -- rather than the box's OOM
# killer choosing among the six services, the private trading UI and Redis.
#
# WHY THESE NUMBERS. The host is 8 GB (16 preferred), and the whole nine-unit
# stack is budgeted at ~1.2 GB of process memory -- roughly 150 MB per process,
# the rest being page cache for the 1.52 GB gex_history.db. 1 GiB is ~7x that
# average for a process that mounts fourteen page modules, so normal use never
# approaches it; and against the measured 619 KB per client it is several
# hundred concurrent anonymous clients above baseline, far past any legitimate
# concurrency for a personal site. Against the box, it is one eighth of the
# smallest supported host: the trading stack and the page cache are untouched.
#
# MemoryHigh THROTTLES before MemoryMax KILLS. Above 768M the kernel applies
# reclaim pressure and the process slows, which surfaces as slow public screens
# -- a signal, and a recoverable one -- instead of a kill with nothing before
# it. The gap is deliberately wide enough (256 MiB) that a genuine burst has
# room to drain rather than oscillating on the edge of the cap.
#
# ⚠ CONFIRM THE IDLE BASELINE ON THE BOX, once, after deploying:
#   systemctl --user show trading-<env>-webgui_live -p MemoryCurrent
# If it idles above ~500 MB these two numbers are the ones to raise -- and they
# are the only two. (MemoryAccounting is implied by both directives, so it is
# not restated. On a cgroup v1 host they would be silently ignored, the same
# family of trap as StartLimit* in the wrong section; this host is v2 unified.)
# The numbers are config/services.toml [memory] (shared.service_limits.memory_caps).
LIVE_MEMORY_HIGH, LIVE_MEMORY_MAX = service_limits.memory_caps("webgui_live")

# The PRIVATE web app is internet-facing too: its sign-in form is reachable by
# anyone, and until 2026-10-04 it had no ceiling at all (audit SE-03). Measured
# on the box: 90 MB resident. 2 GiB is a quarter of the smallest supported host
# and more than twenty times that reading, so normal use never meets it; what
# it bounds is a request flood or a leak, which now takes this one process back
# through Restart=on-failure rather than letting the kernel choose among the
# services, the proxy and Redis.
APP_MEMORY_HIGH, APP_MEMORY_MAX = service_limits.memory_caps("webgui")

# options_svc, the owner's decision (2026-12-06, audit EF-01). Its gamma memo
# reached 922 MB on a Saturday before the grids were packed (75 MB for the three
# permanent symbols after). The box has 8 GB and no swap, so an unbounded leak
# here would leave the kernel choosing among the services, the proxy and Redis.
# At the cap the service is killed and Restart=on-failure brings it back: a
# paper write in flight rolls back, and a live order in flight comes back as
# "unknown" and is reconciled by reading the account's orders, never re-sent.
OPTIONS_MEMORY_HIGH, OPTIONS_MEMORY_MAX = service_limits.memory_caps("options_svc")

# Units this generator used to write and no longer does. ``install`` writes
# only what ``render_all`` returns, so a unit dropped from it stayed on the box:
# a retired timer kept firing a script that is gone, and every firing failed.
# ``retire`` stops each one and then deletes its file. Kept listed after the
# retirement, so a box restored from an old backup loses them too.
RETIRED_UNITS = (
    # The Live Desk's thumbnails (tools/capture_live_shots.py), 2026-12-05.
    f"trading-{ENV_NAME}-live-capture.timer",
    f"trading-{ENV_NAME}-live-capture.service",
    # The Gallery's daily recapture, 2026-10-24 (removed by hand then, if at all).
    f"trading-{ENV_NAME}-gallery-capture.timer",
    f"trading-{ENV_NAME}-gallery-capture.service",
    # The Trade Analyzer's outcome labeler and its model's monthly refit,
    # removed with the Trade Analyzer on 2026-12-28.
    f"trading-{ENV_NAME}-label-journal.timer",
    f"trading-{ENV_NAME}-label-journal.service",
    f"trading-{ENV_NAME}-swing-refit.timer",
    f"trading-{ENV_NAME}-swing-refit.service",
)


def target_name():
    return f"trading-{ENV_NAME}.target"


def unit_name(component):
    return f"trading-{ENV_NAME}-{component}.service"


def components():
    """``(component, port, script)`` for every unit this environment runs.

    ⚠ ``component`` is consumed VERBATIM as the unit suffix and must equal what
    ``webgui.pages.status.restart_spec`` puts in ``spec["name"]``. That equality
    is pinned by ``tests/test_systemd_units.py`` and is the one seam where a
    rename would otherwise surface only as a Restart button that errors.

    The proxy appears **only when this environment owns it**. Dev borrows prod's
    (the Schwab OAuth refresh token is a single rotating credential, so there can
    be only one holder), so ownership is encoded in which units exist rather than
    in a filter someone has to remember to apply.

    ⚠ **The live screens DO get a unit in dev**, and the asymmetry with the proxy
    is deliberate. Withholding a unit has only ever been about a **single
    exclusive resource** two environments would fight over -- there is exactly
    one Schwab refresh token, and a second holder invalidates the first. Nothing
    like that exists here: the live process binds dev's own offset port, reads
    Redis and nothing else, spends no Schwab call, no Claude call and sends no
    notification, so there is nothing for the four dev suppressions to suppress.
    And the standing development rule is that work is *verified running in dev*
    before it is promoted; a dev checkout with no live unit would make that
    verification a hand-started process outside systemd, which is exactly the
    shape that ships unit config nobody has run.
    """
    out = []
    if OWNS_PROXY:
        out.append(("proxy", PROXY_PORT, "schwab-proxy/schwab_proxy.py"))
    for key, port in SERVICE_PORTS.items():
        out.append((f"{key}_svc", port, f"services/{key}_svc/app.py"))
    out.append(("webgui", NICEGUI_PORT, "webgui/main.py"))
    # The PUBLIC read-only screens, a separate process on a separate origin.
    # Separate so a public traffic spike or a crash cannot reach the trading UI.
    out.append(("webgui_live", NICEGUI_LIVE_PORT, "webgui/live_main.py"))
    return out


def _service_text(component, port, script):
    is_proxy = component == "proxy"
    is_webgui = component == "webgui"
    # The public read-only screens read Redis -- a SYSTEM unit, outside this
    # target entirely -- and nothing else: no proxy call, no Schwab call, no
    # service call. So they order themselves against nothing here. An After= on
    # a component this process never speaks to would read as a real dependency
    # and be none, and the next person to touch this file would have to prove
    # it was fake before deleting it.
    is_live = component == "webgui_live"

    unit = [f"Description=NeuralStrike {ENV_NAME} - {component} (:{port})",
            f"PartOf={target_name()}"]

    if not is_proxy and not is_live and OWNS_PROXY:
        # The web GUI is ordered after the proxy but does NOT require it: it
        # renders a proxy-down banner and is fully usable without one, which
        # restart_spec already encodes as wait_port 0. A dead proxy must not
        # keep the UI down.
        unit.append(f"After={unit_name('proxy')}")
        if not is_webgui:
            unit.append(f"Requires={unit_name('proxy')}")

    unit += [
        "# A crash-looping unit is retried this many times in this window, then",
        "# left down and logged. Replaces tools/watchdog.py's storm cap.",
        "# NOTE: these belong in [Unit]; systemd moved them there in v229",
        "# and silently ignores them in [Service].",
        f"StartLimitIntervalSec={START_LIMIT_INTERVAL_SEC}",
        f"StartLimitBurst={START_LIMIT_BURST}",
    ]

    service = ["Type=simple",
               f"WorkingDirectory={_workdir()}",
               "Environment=PYTHONUNBUFFERED=1",
               "# Belt-and-braces beside repo_paths' boot assertion: a tz-naive",
               "# datetime in this codebase MEANS Central.",
               "Environment=TZ=America/Chicago",
               "# Secrets ONLY here. `systemctl show` prints Environment= to any",
               "# local user; it shows only the PATH of an EnvironmentFile.",
               "# No leading '-': a missing file must fail the unit loudly, not",
               "# start a stack that is silently mute.",
               # The PUBLIC process gets its OWN minimal file. It is the one
               # internet-facing, unauthenticated process in the fleet and must
               # not hold the fleet's strongest credentials -- see
               # _live_env_file for the whole argument.
               f"EnvironmentFile={_live_env_file() if is_live else _env_file()}"]

    if not is_proxy and not is_webgui and not is_live and OWNS_PROXY:
        # After= orders process START and says nothing about readiness. A dead
        # accept loop stays bound and passes a TCP connect -- which is how a
        # promote once left prod serving no UI at all. wait_http.py does a GET.
        service.append(
            f"ExecStartPre={_python()} tools/wait_http.py "
            f"--port {PROXY_PORT} --timeout {PROXY_WAIT_TIMEOUT_SEC} --label 'the proxy'")

    if is_live:
        # ⚠ [Service], where cgroup resource control belongs -- unlike
        # StartLimit* above, which systemd moved to [Unit] in v229 and silently
        # ignores here. See LIVE_MEMORY_HIGH for the numbers and the reasoning;
        # this is on the PUBLIC unit alone.
        service += [
            "# The one internet-facing, unauthenticated, unthrottled process.",
            "# Caps WHO DIES under a request flood: these screens, alone.",
            f"MemoryHigh={LIVE_MEMORY_HIGH}",
            f"MemoryMax={LIVE_MEMORY_MAX}",
            # The process cannot gain privileges through a setuid binary. It is
            # the ONE hardening setting that takes effect in a user unit on this
            # host: measured 2026-10-04, InaccessiblePaths= and ProtectHome= are
            # silently not applied here (unprivileged user namespaces are
            # restricted), so they are deliberately NOT set - a line that reads
            # as isolation and gives none is worse than no line. Keeping this
            # process away from the stack's secrets needs a separate OS user,
            # which is a root-level change (audit SE-09).
            "NoNewPrivileges=yes",
        ]

    if is_webgui:
        service += [
            "# Reachable from the internet (its sign-in form). See APP_MEMORY_HIGH.",
            f"MemoryHigh={APP_MEMORY_HIGH}",
            f"MemoryMax={APP_MEMORY_MAX}",
        ]

    if component == "options_svc":
        service += [
            "# The owner's cap (2026-12-06). See OPTIONS_MEMORY_HIGH.",
            f"MemoryHigh={OPTIONS_MEMORY_HIGH}",
            f"MemoryMax={OPTIONS_MEMORY_MAX}",
        ]

    service += [f"ExecStart={_python()} {script}",
                "Restart=on-failure",
                f"RestartSec={RESTART_SEC}"]

    return ("[Unit]\n" + "\n".join(unit)
            + "\n\n[Service]\n" + "\n".join(service)
            + f"\n\n[Install]\nWantedBy={target_name()}\n")


def _target_text():
    wants = " ".join(unit_name(c) for c, _, _ in components()
                     if not (c == "webgui_live" and live_is_system_unit()))
    return ("[Unit]\n"
            f"Description=NeuralStrike {ENV_NAME} stack\n"
            f"Wants={wants}\n"
            "\n[Install]\n"
            "WantedBy=default.target\n")


def _backup_units():
    """The nightly backup service + timer.

    Deliberately NOT ``PartOf`` the stack target. Backups must not stop when the
    stack does -- the moment you most want yesterday's copy is the moment the
    stack is down. It is a oneshot on a timer, not a member of the fleet.

    20:00 Central, comfortably after everything that writes: collection stops
    15:20, the momentum cascade runs 16:20 and the calibration rebuild 16:30.
    Backing up mid-cascade would capture a half-written night that looks
    complete. The host runs America/Chicago, so OnCalendar is already CT.

    ``Persistent=true`` is KEPT even though the VPS is always on. It costs
    nothing when the timer fires normally, and the box does reboot -- it was
    rebooted during the migration itself. A missed night that silently never
    happens is the failure this whole job exists to prevent.
    """
    svc = f"""[Unit]
Description=NeuralStrike {ENV_NAME} - nightly backup
# No PartOf: this must survive the stack being stopped.

[Service]
Type=oneshot
WorkingDirectory={_workdir()}
Environment=TZ=America/Chicago
EnvironmentFile={_env_file()}
# WITHOUT THIS systemd kills the job. A oneshot inherits
# DefaultTimeoutStartSec (90s on this host); the backup encrypts ~1.5 GB and
# then uploads it, which took 6m18s measured. It would be SIGTERMed mid-upload
# every night, leaving a partial object in Drive and a failed unit.
TimeoutStartSec={BACKUP_TIMEOUT_SEC}
ExecStart={_python()} tools/backup_local.py
"""
    tmr = f"""[Unit]
Description=NeuralStrike {ENV_NAME} - nightly backup timer

[Timer]
# 20:00 CENTRAL on TRADING DAYS (the host TZ is America/Chicago, so this is
# already CT). After collection (15:20), the momentum cascade (16:20) and the
# calibration rebuild (16:30) -- so the copy is of a settled night, not a
# half-written one.
#
# Mon..Fri, because nothing writes at the weekend: a Sat/Sun run ships ~1.5 GB
# byte-identical to Friday's, and counts against KEEP_REMOTE. Three weekend
# runs would push the last three WEEKDAY archives off Drive and leave only
# copies of a closed market -- the cost is not the bandwidth, it is the
# retention.
#
# Market holidays are NOT filtered. systemd has no calendar for them, and the
# failure modes are asymmetric: a redundant holiday copy wastes one slot, a
# missed real session loses a day of the trading record.
OnCalendar=Mon..Fri *-*-* 20:00:00
# Run a MISSED occurrence at boot rather than skipping the day.
Persistent=true
RandomizedDelaySec=300

[Install]
WantedBy=timers.target
"""
    return {f"trading-{ENV_NAME}-backup.service": svc,
            f"trading-{ENV_NAME}-backup.timer": tmr}


def _eod_report_units():
    """The end-of-day report archive: a oneshot plus its timer.

    **15:15 CT, from [slots.eod_report]** -- a named clock mark firing once per
    trading day, which is what that table models. It runs
    ``tools/generate_eod_report.py``, which is the ``/eod`` Generate button with
    nobody clicking it: the SAME builders in ``webgui/pages/eod.py`` write the
    same ``webgui/data/eod/<date>/summary.html`` + ``detail.html``.

    **A timer rather than a service scheduler slot, because of the tier rule.**
    The builders are Tier-1 webgui code and Tier 2 may not import them, so an
    ``options_svc`` slot would mean a second copy of the report free to drift
    from the one the page renders. Nor could the webgui itself hold the
    schedule: its only timers are per-client ``ui.timer``s, so the report would
    be generated at 15:15 only when a browser tab happened to be open -- which
    looks like a schedule right up until the day nobody is looking, which is
    every day this exists for.

    **No CPUQuota, no TimeoutStartSec.** Unlike the capture units it was
    written beside (both since retired), this one drives no browser and fetches
    no chain: it reads Redis
    and writes two local HTML files in well under a second. The inherited
    ``DefaultTimeoutStartSec`` is already three orders of magnitude of headroom,
    and a quota here would be a knob with nothing to contain. That is also why
    sharing 15:15 with the autoscan's last slot and [slots.analyze]'s close
    briefing is free -- NO Schwab call and NO Claude call.

    **EnvironmentFile is load-bearing, and the tool refuses rather than trusts
    it.** This host runs ``requirepass``, so without ``MEMURAI_PASSWORD`` the
    bus cannot authenticate. Every builder in ``pages/eod.py`` is defensive, so
    a run that read nothing would otherwise write a complete report of "No data"
    notes over the date's real one -- the exact shape of the flow-delta failure
    below, where a degraded run still exited 0. ``generate_eod_report.py``
    writes nothing and exits non-zero on an all-empty snapshot, so a broken
    environment shows up in ``systemctl --user --failed`` instead of as a blank
    report that looks fine.

    **No Restart=.** The tool gates on ``is_trading_day`` and exits 0 on a
    holiday, so a firing is not a run. A real failure is a Redis that a retry
    minutes later will not fix, and the button is always there.

    NOTE ``Mon..Fri`` filters weekends and NOT holidays -- the script's own
    ``is_trading_day`` gate does that, the division of labour every timer here
    uses.

    **Two firings, one report.** The timer fires at ``at`` (15:15) and at
    ``half_day_at`` (12:15) every weekday, and the service runs the tool with
    ``--scheduled``, which writes only at TODAY's time: ``half_day_at`` on a half
    day ([early_close]), ``at`` otherwise. Holidays and half days are both the
    tool's to see, through the market calendar; systemd sees only weekdays.
    """
    times = slot_times("eod_report")
    at = times["at"]
    marks = [at] + ([times["half_day_at"]] if "half_day_at" in times else [])
    oncal = "\n".join(f"OnCalendar=Mon..Fri *-*-* {t.hour:02d}:{t.minute:02d}:00"
                      for t in marks)

    svc = f"""[Unit]
Description=NeuralStrike {ENV_NAME} - end-of-day report archive
# No PartOf and no [Install]: the timer owns this. It is a sub-second oneshot
# that runs once a trading day, not a member of the fleet.
# NOTE: these belong in [Unit]; systemd moved them there in v229
# and silently ignores them in [Service].
StartLimitIntervalSec={START_LIMIT_INTERVAL_SEC}
StartLimitBurst={START_LIMIT_BURST}

[Service]
Type=oneshot
WorkingDirectory={_workdir()}
Environment=PYTHONUNBUFFERED=1
Environment=TZ=America/Chicago
# LOAD-BEARING: MEMURAI_PASSWORD lives here. Without it the bus cannot
# authenticate and the run would have nothing to report on -- which the tool
# refuses rather than writes. See _eod_report_units.
EnvironmentFile={_env_file()}
ExecStart={_python()} -X utf8 tools/generate_eod_report.py --scheduled
"""

    tmr = f"""[Unit]
Description=NeuralStrike {ENV_NAME} - end-of-day report timer

[Timer]
# Derived from [slots.eod_report] in config/sessions.toml -- the unit and the
# config cannot disagree about when the day's report is archived.
# Mon..Fri excludes weekends only. Holidays are NOT filtered here and do not need
# to be: generate_eod_report.main() gates on
# shared.market_calendar.is_trading_day and exits 0, so a firing is not a run.
# One line for `at` and one for `half_day_at`: --scheduled writes only at today's.
{oncal}
# Deliberately NOT Persistent=true. The report is named for the day it is
# generated ON, from caches that are live rather than historical, so a catch-up
# run after downtime would not produce the missed day's report -- it would
# produce the NEXT day's, off pre-open caches, and overwrite that date's real
# one when the real firing came. A missed day is a day with no archived report,
# which the button recovers in one click while the caches still hold the day.
Persistent=false

[Install]
WantedBy=timers.target
"""
    return {f"trading-{ENV_NAME}-eod-report.service": svc,
            f"trading-{ENV_NAME}-eod-report.timer": tmr}


def _idea_review_units():
    """The weekly trade-idea review: a oneshot plus its timer.

    **15:30 CT, from [slots.idea_review], Mon..Fri.** The timer fires every
    weekday and ``tools/weekly_idea_review.py`` decides: it writes only on the
    last trading day of the ISO week and exits 0 on the others, so a holiday
    Friday moves the review to Thursday with no calendar in systemd. Same
    division of labour as the EOD report: ``Mon..Fri`` filters weekends, the
    tool's own gate filters the rest. The slot sits fifteen minutes after
    [slots.eod_report], so the day's last trades are already on the Ledger.

    **Same reasoning as ``_eod_report_units`` for a timer outside the services**
    (the report is rendered from webgui builders, which Tier 2 may not import).

    **TimeoutStartSec=900.** The judgment is one call to the Claude Code CLI,
    whose own timeout is 360 s, plus the bus reads and the write. The default
    start timeout is 90 s on this host, which would kill a slow but healthy run.

    **EnvironmentFile is load-bearing.** The host runs ``requirepass``, so the
    bus cannot authenticate without ``MEMURAI_PASSWORD``; the tool refuses
    (exit 2, nothing written) when the Ledger view reads empty rather than
    replacing a real review with empty tables. Exit 3 means Claude failed and a
    numbers-only report was written; it fails the unit on purpose so the
    failure alert fires. ``HOME`` is the user manager's own, which is what the
    CLI token file and the CLI binary resolve against, as for ``options_svc``.

    **No Restart=:** a retry minutes later would not fix a down bus, and a
    Claude outage must show as a failed unit.
    """
    at = slot_times("idea_review")["at"]

    svc = f"""[Unit]
Description=NeuralStrike {ENV_NAME} - weekly trade-idea review
# No PartOf and no [Install]: the timer owns this. It runs once a week.
# NOTE: these belong in [Unit]; systemd moved them there in v229
# and silently ignores them in [Service].
StartLimitIntervalSec={START_LIMIT_INTERVAL_SEC}
StartLimitBurst={START_LIMIT_BURST}

[Service]
Type=oneshot
WorkingDirectory={_workdir()}
Environment=PYTHONUNBUFFERED=1
Environment=TZ=America/Chicago
# LOAD-BEARING: MEMURAI_PASSWORD lives here. Without it the bus cannot
# authenticate and the tool refuses to write. See _idea_review_units.
EnvironmentFile={_env_file()}
# The Claude Code CLI call alone may take 360 s; the default start timeout is 90.
TimeoutStartSec=900
ExecStart={_python()} -X utf8 tools/weekly_idea_review.py
"""

    tmr = f"""[Unit]
Description=NeuralStrike {ENV_NAME} - weekly trade-idea review timer

[Timer]
# Derived from [slots.idea_review] in config/sessions.toml -- the unit and the
# config cannot disagree about when the review is written.
# Mon..Fri excludes weekends only. Which weekday is the LAST TRADING day of the
# week is the tool's call (shared.idea_review.is_review_day); on the other days
# it exits 0 without writing, so a firing is not a run.
OnCalendar=Mon..Fri *-*-* {at.hour:02d}:{at.minute:02d}:00
# Deliberately NOT Persistent=true. The review is built from the Ledger's LIVE
# cache for the week it runs in, so a catch-up run after downtime would write
# the wrong week's report (or this week's, early) and could replace the real
# one when the real firing came.
Persistent=false

[Install]
WantedBy=timers.target
"""
    return {f"trading-{ENV_NAME}-idea-review.service": svc,
            f"trading-{ENV_NAME}-idea-review.timer": tmr}


def _stock_review_units():
    """The weekly review of the Blog's stock calls: a oneshot plus its timer.

    tools/weekly_stock_review.py prices every call in config/stock_calls.toml
    and writes webgui/data/stock_review/<week>/report.html for More -> Stock
    Calls Review. Built 2027-01-01.

    **Saturday, from [slots.stock_review]**, after [slots.stock_rank]: it reads
    the week's closes, and the proxy's shared budget is idle then.

    **ExecStartPre waits for the proxy**, and **Persistent=true**: the review is
    computed from price history alone, so a run a day or two late writes the
    same week's document. **No Restart=**: a refused run (too few calls priced)
    exits 1, writes nothing and shows as a failed unit.
    """
    at = slot_times("stock_review")["at"]

    svc = f"""[Unit]
Description=NeuralStrike {ENV_NAME} - weekly stock-call review
# No PartOf and no [Install]: the timer owns this.
# NOTE: these belong in [Unit]; systemd moved them there in v229
# and silently ignores them in [Service].
StartLimitIntervalSec={START_LIMIT_INTERVAL_SEC}
StartLimitBurst={START_LIMIT_BURST}

[Service]
Type=oneshot
WorkingDirectory={_workdir()}
Environment=PYTHONUNBUFFERED=1
Environment=TZ=America/Chicago
EnvironmentFile={_env_file()}
ExecStartPre={_python()} tools/wait_http.py --port {PROXY_PORT} --timeout {PROXY_WAIT_TIMEOUT_SEC} --label 'the proxy'
TimeoutStartSec={STOCK_RANK_TIMEOUT_SEC}
ExecStart={_python()} -X utf8 tools/weekly_stock_review.py
"""

    tmr = f"""[Unit]
Description=NeuralStrike {ENV_NAME} - weekly stock-call review timer

[Timer]
# Saturday at [slots.stock_review] in config/sessions.toml. A holiday does not
# matter: it reads daily closes, not a live session.
OnCalendar=Sat *-*-* {at.hour:02d}:{at.minute:02d}:00
# Persistent=true: the review is built from price history, so a late run is
# the same document.
Persistent=true
RandomizedDelaySec=60

[Install]
WantedBy=timers.target
"""
    return {f"trading-{ENV_NAME}-stock-review.service": svc,
            f"trading-{ENV_NAME}-stock-review.timer": tmr}


def _flow_delta_units():
    """The delta-notional flow-alert instrumentation: a oneshot plus its timer.

    **This unit exists because its absence was invisible for eleven days.** The
    job ran daily on the Windows box under Task Scheduler; the 2026-08-29 systemd
    migration converted its wrapper from .bat to .sh and replaced the schtasks
    registration with a COMMENT saying how to schedule it. Nothing installed a
    timer, and the tool exits 0 whether it measured anything or not, so the only
    symptom was a directory that stopped gaining dates: 08-31, 09-02, 09-03,
    09-04 and 09-08 have no report and never will. The closing chain is gone and
    `cache:options:flow_alerts` resets overnight, so a missed day is not a
    late day.

    **It is the only measurement of the [big_delta] and UOA thresholds**, which
    is what makes a silent gap expensive rather than untidy: the 08-17 raise of
    rel_threshold was set from a projection, ran 3x over it for ten days, and
    nothing said so.

    **16:00 CT, from [slots.flow_delta]** -- a named clock mark firing once per
    trading day, which is what that table models. The time is chosen against the
    other post-close work: after the 15:25-15:50 window the live capture held
    until it was retired (2026-12-05), because it drove a headless Chrome over
    fourteen screens while this one fans 91 chain fetches through the proxy --
    the 09-08 incident is precisely what those two together looked like. Before the 16:20 momentum cascade and the 16:30
    calibration rebuild. Moving it needs `generate_units --install` plus a
    `daemon-reload`, not a service restart.

    **EnvironmentFile is load-bearing here, not boilerplate.** The tool reads the
    live channel out of Redis to reconcile its model against real fires, and this
    host runs `requirepass`. Without MEMURAI_PASSWORD in the environment it still
    runs, still writes a report and still exits 0 -- with both reconciliation
    sections degraded to a note. That is the failure this whole unit exists to
    stop being invisible, so it must not be reintroduced by the unit that
    schedules it.

    **Calls the Python directly, not tools/run_flow_delta_instrumentation.sh.**
    The wrapper exists for a MANUAL run, where sourcing .env and appending to
    logs/ are its whole job; under systemd the EnvironmentFile and the journal do
    both. A unit that ran the shell script would be pointing systemd at a second
    copy of what it already does -- every other unit here runs the venv Python
    directly, and this one has no reason to be the exception.

    **No Restart=.** The tool gates on `is_trading_day` and exits 0 on a holiday,
    so a firing is not a run. A genuine failure is a proxy or Redis that a retry
    minutes later will not fix, and it surfaces in `systemctl --user --failed`
    with tomorrow's run as the recovery.
    """
    at = slot_times("flow_delta")["at"]

    svc = f"""[Unit]
Description=NeuralStrike {ENV_NAME} - flow-delta instrumentation
# No PartOf and no [Install]: the timer owns this. It is a oneshot that runs for
# about five minutes once a trading day, not a member of the fleet.
# NOTE: these belong in [Unit]; systemd moved them there in v229
# and silently ignores them in [Service].
StartLimitIntervalSec={START_LIMIT_INTERVAL_SEC}
StartLimitBurst={START_LIMIT_BURST}

[Service]
Type=oneshot
WorkingDirectory={_workdir()}
Environment=PYTHONUNBUFFERED=1
Environment=TZ=America/Chicago
# LOAD-BEARING: MEMURAI_PASSWORD lives here, and without it the reconciliation
# silently degrades to a note while the run still exits 0. See _flow_delta_units.
EnvironmentFile={_env_file()}
# WITHOUT THIS the oneshot inherits DefaultTimeoutStartSec (90s here) and is
# killed partway through a ~5 minute fan-out, leaving a truncated report that
# still looks like a report.
TimeoutStartSec={FLOW_DELTA_TIMEOUT_SEC}
ExecStart={_python()} -X utf8 tools/flow_delta_instrumentation.py
"""

    tmr = f"""[Unit]
Description=NeuralStrike {ENV_NAME} - flow-delta instrumentation timer

[Timer]
# Derived from [slots.flow_delta] in config/sessions.toml -- the unit and the
# config cannot disagree about when the thresholds are measured.
# Mon..Fri excludes weekends only. Holidays are NOT filtered here and do not need
# to be: flow_delta_instrumentation.main() gates on
# shared.market_calendar.is_trading_day and exits 0, so a firing is not a run.
OnCalendar=Mon..Fri *-*-* {at.hour:02d}:{at.minute:02d}:00
# Persistent=true: a missed day CANNOT be recovered later -- the closing chain is
# gone and the alert channel resets overnight -- so a catch-up run at boot is the
# difference between a partial reading and none. Unlike the reports there
# is no public surface to publish a bad render to; the worst a late run does is
# read a thinner chain, which the report timestamps.
Persistent=true
RandomizedDelaySec=60

[Install]
WantedBy=timers.target
"""
    return {f"trading-{ENV_NAME}-flow-delta.service": svc,
            f"trading-{ENV_NAME}-flow-delta.timer": tmr}


def _hiro_report_units():
    """The daily HIRO-model validation report: a oneshot plus its timer.

    **It decides whether the hiro_surge / hiro_flip alerts ever earn a phone
    push.** Both ship quiet (docs/plans/2026-10-01-hiro-alert-design.md) until
    several sessions show hedging flow leading price; a report nobody schedules
    is the flow-delta failure again -- a directory that silently stops gaining
    dates.

    **16:10 CT, from [slots.hiro_report].** After the 15:00 close it scores, and
    clear of everything that loads the proxy: it reads gex_history.db alone, so
    sitting beside flow_delta's 16:00 fan-out costs nothing. Before the 16:20 /
    16:30 cascades. Moving it needs `generate_units --install` plus a
    `daemon-reload`, not a service restart.

    **Persistent=true -- and, unlike flow-delta, a missed day is not lost.** The
    minutes stay in hiro_minutes for [hiro].keep_sessions sessions, and with no
    `--date` the tool reports the newest CLOSED session (today after the close,
    else the previous trading day -- on a weekend or holiday too), so a catch-up
    run at boot the next morning, or after a weekend, still reports the day it
    missed. Any day can be re-run by hand with `--date`.

    **EnvironmentFile only by convention.** The tool reads no secret, no Redis
    and no proxy, so it needs nothing from .env; it carries the line because
    every service unit here does, and `test_secrets_come_from_an_EnvironmentFile`
    holds them all to it. No ExecStartPre wait either: nothing to wait for.

    **No Restart=.** A failure is a database problem a retry minutes later will
    not fix; it lands in `systemctl --user --failed`, and `--date` re-runs it.
    """
    at = slot_times("hiro_report")["at"]

    svc = f"""[Unit]
Description=NeuralStrike {ENV_NAME} - HIRO-model validation report
# No PartOf and no [Install]: the timer owns this.
# NOTE: these belong in [Unit]; systemd moved them there in v229
# and silently ignores them in [Service].
StartLimitIntervalSec={START_LIMIT_INTERVAL_SEC}
StartLimitBurst={START_LIMIT_BURST}

[Service]
Type=oneshot
WorkingDirectory={_workdir()}
Environment=PYTHONUNBUFFERED=1
Environment=TZ=America/Chicago
# Convention only: the report reads gex_history.db and no secret.
EnvironmentFile={_env_file()}
TimeoutStartSec={HIRO_REPORT_TIMEOUT_SEC}
ExecStart={_python()} -X utf8 tools/hiro_report.py
"""

    tmr = f"""[Unit]
Description=NeuralStrike {ENV_NAME} - HIRO-model validation report timer

[Timer]
# Derived from [slots.hiro_report] in config/sessions.toml.
# Mon..Fri excludes weekends only. A holiday firing is harmless: with no --date
# the tool reports the newest closed session, so it rewrites the previous
# trading day's report from the same stored minutes.
OnCalendar=Mon..Fri *-*-* {at.hour:02d}:{at.minute:02d}:00
# Persistent=true: the minutes are stored, so a catch-up run still has its day
# to read (and any other day can be re-run with --date).
Persistent=true
RandomizedDelaySec=60

[Install]
WantedBy=timers.target
"""
    return {f"trading-{ENV_NAME}-hiro-report.service": svc,
            f"trading-{ENV_NAME}-hiro-report.timer": tmr}


def _gex_archive_units():
    """The Gamma Archive: a oneshot plus its timer.

    **17:00 CT, from [slots.gex_archive].** After collection stops, before the
    20:00 backup. It reads gex_history.db alone.

    **Persistent=true.** It takes every closed session it does not hold, so a
    catch-up run after downtime archives what it missed, while the live store
    still has it (5 sessions).

    **No Restart=.** A failure lands in `systemctl --user --failed` and sends the
    push; the next night's run retries it. Docs:
    docs/plans/2026-10-31-gamma-archive-design.md
    """
    at = slot_times("gex_archive")["at"]

    svc = f"""[Unit]
Description=NeuralStrike {ENV_NAME} - Gamma Archive
# No PartOf and no [Install]: the timer owns this.
# NOTE: these belong in [Unit]; systemd moved them there in v229
# and silently ignores them in [Service].
StartLimitIntervalSec={START_LIMIT_INTERVAL_SEC}
StartLimitBurst={START_LIMIT_BURST}

[Service]
Type=oneshot
WorkingDirectory={_workdir()}
Environment=PYTHONUNBUFFERED=1
Environment=TZ=America/Chicago
# Convention only: the tool reads gex_history.db and no secret.
EnvironmentFile={_env_file()}
TimeoutStartSec={GEX_ARCHIVE_TIMEOUT_SEC}
ExecStart={_python()} -X utf8 tools/archive_gex.py
"""

    tmr = f"""[Unit]
Description=NeuralStrike {ENV_NAME} - Gamma Archive timer

[Timer]
# Derived from [slots.gex_archive] in config/sessions.toml.
# Mon..Fri excludes weekends only. A holiday firing finds nothing new and exits.
OnCalendar=Mon..Fri *-*-* {at.hour:02d}:{at.minute:02d}:00
# Persistent=true: a catch-up run archives whatever it missed.
Persistent=true
RandomizedDelaySec=60

[Install]
WantedBy=timers.target
"""
    return {f"trading-{ENV_NAME}-gex-archive.service": svc,
            f"trading-{ENV_NAME}-gex-archive.timer": tmr}


def _stock_rank_units():
    """The weekly re-rank of the listed-stocks classification file: a oneshot
    plus its timer.

    tools/rank_listed_stocks.py gives every row of
    options-scanner/data/us_listed_stocks_classification.csv a popularity score
    (average dollar volume blended with market cap) and its rank inside its
    industry and its sub-industry. Built 2026-10-13.

    **Saturday, from [slots.stock_rank].** Nothing it reads moves while the
    market is shut, and the proxy's shared 5 requests a second are idle then.

    **The tool gates its own output** (`config/listed_stocks.toml` [safety]): a
    run that Schwab answered too little of exits 1, lands in
    `systemctl --user --failed`, and leaves the file as it was.

    **ExecStartPre waits for the proxy.** Persistent=true means a boot after a
    missed Saturday fires at once, before the proxy answers; every call would
    then fail, the tool would refuse (correctly), and the week would be lost.

    **No Restart=**: a refused run is a verdict. A retry loop would spend the
    budget every other service shares on a Schwab that is not answering.
    """
    at = slot_times("stock_rank")["at"]

    svc = f"""[Unit]
Description=NeuralStrike {ENV_NAME} - weekly listed-stocks popularity re-rank
# No PartOf and no [Install]: the timer owns this.
# NOTE: these belong in [Unit]; systemd moved them there in v229
# and silently ignores them in [Service].
StartLimitIntervalSec={START_LIMIT_INTERVAL_SEC}
StartLimitBurst={START_LIMIT_BURST}

[Service]
Type=oneshot
WorkingDirectory={_workdir()}
Environment=PYTHONUNBUFFERED=1
Environment=TZ=America/Chicago
# The stack .env, like every unit here: nothing inline, and a proxy that later
# requires its shared secret on market data needs no second edit.
EnvironmentFile={_env_file()}
ExecStartPre={_python()} tools/wait_http.py --port {PROXY_PORT} --timeout {PROXY_WAIT_TIMEOUT_SEC} --label 'the proxy'
TimeoutStartSec={STOCK_RANK_TIMEOUT_SEC}
ExecStart={_python()} -X utf8 tools/rank_listed_stocks.py
"""

    tmr = f"""[Unit]
Description=NeuralStrike {ENV_NAME} - weekly listed-stocks popularity re-rank timer

[Timer]
# Saturday at [slots.stock_rank] in config/sessions.toml. A holiday does not
# matter: it reads averages and the last close, not a live session.
OnCalendar=Sat *-*-* {at.hour:02d}:{at.minute:02d}:00
# Persistent=true: a re-rank a day or two late is as good as one on time.
Persistent=true
RandomizedDelaySec=60

[Install]
WantedBy=timers.target
"""
    return {f"trading-{ENV_NAME}-stock-rank.service": svc,
            f"trading-{ENV_NAME}-stock-rank.timer": tmr}


def notifier_name():
    """The failure notifier's TEMPLATE unit (instantiated per failed unit)."""
    return f"trading-{ENV_NAME}-notify-failure@.service"


def _notifier_unit():
    """The unit systemd starts when another unit ends up FAILED.

    A template: ``OnFailure=...notify-failure@%n.service`` on the failing unit
    instantiates it with that unit's own name, which arrives here as ``%i``.

    **When it fires.** On the failed STATE, not on every crash: a service with
    ``Restart=on-failure`` only reaches it once its restart budget
    (StartLimitBurst) is spent - "down and staying down" - while a timer job
    (the nightly backup, a report) reaches it on any run that exits non-zero.
    That asymmetry is what makes one alert mean one thing.

    **It loads the stack's EnvironmentFile**, and has to: the Telegram token and
    the Discord webhook can be set there (``TELEGRAM_BOT_TOKEN``,
    ``DISCORD_WEBHOOK_URL`` - ``channels.load_config`` reads both), and on a box
    configured that way a notifier without the file would send nothing while
    looking correct. The cost is that this short-lived process sees the other
    credentials in that file too, exactly as every service already does.

    **No OnFailure of its own** (render_all skips it): an alert about the
    alerter is a loop. tools/notify_failure.py also refuses its own unit name
    and always exits 0.
    """
    return {notifier_name(): f"""[Unit]
Description=NeuralStrike {ENV_NAME} - failure alert for %i
# No PartOf and no [Install]: started only by another unit's OnFailure=.

[Service]
Type=oneshot
WorkingDirectory={_workdir()}
Environment=PYTHONUNBUFFERED=1
Environment=TZ=America/Chicago
# The notification credentials may live here (TELEGRAM_BOT_TOKEN, ...).
EnvironmentFile={_env_file()}
TimeoutStartSec={NOTIFY_TIMEOUT_SEC}
ExecStart={_python()} tools/notify_failure.py %i
"""}


def _token_watch_units():
    """The daily check on the Schwab sign-in: a oneshot plus its timer.

    The refresh token lasts 7 days and is renewed only by a person signing in
    again; when it lapses all market data stops. Nothing warned beforehand.
    tools/token_watch.py asks the proxy's /health and sends a system alert when
    the token is inside ``[system] token_warn_hours`` (config/notify.toml), has
    expired or been rejected, or cannot be read.

    **Every day, weekends included.** The 7-day clock does not stop for the
    weekend, and a sign-in that lapses on a Monday morning costs a session.

    **Persistent=true.** A check missed while the box was down should run when
    it comes back, not wait a day.
    """
    at = slot_times("token_watch")["at"]

    svc = f"""[Unit]
Description=NeuralStrike {ENV_NAME} - Schwab sign-in expiry check
# No PartOf and no [Install]: the timer owns this.

[Service]
Type=oneshot
WorkingDirectory={_workdir()}
Environment=PYTHONUNBUFFERED=1
Environment=TZ=America/Chicago
# The notification credentials may live here (TELEGRAM_BOT_TOKEN, ...).
EnvironmentFile={_env_file()}
TimeoutStartSec={NOTIFY_TIMEOUT_SEC}
ExecStart={_python()} tools/token_watch.py
"""

    tmr = f"""[Unit]
Description=NeuralStrike {ENV_NAME} - Schwab sign-in expiry check timer

[Timer]
# Derived from [slots.token_watch] in config/sessions.toml. Every day: the
# sign-in's 7-day clock runs through the weekend.
OnCalendar=*-*-* {at.hour:02d}:{at.minute:02d}:00
Persistent=true
RandomizedDelaySec=60

[Install]
WantedBy=timers.target
"""
    return {f"trading-{ENV_NAME}-token-watch.service": svc,
            f"trading-{ENV_NAME}-token-watch.timer": tmr}


def _standby_watch_units():
    """Prod's morning check that the standby synced: a oneshot plus its timer.

    tools/standby_watch.py reads the standby's status.json over ssh and sends a
    system alert when it is behind or silent. A switched-off standby sends
    nothing itself. The script does nothing on a box that is not prod.

    **Every day, weekends included**, after the standby's nightly sync.
    **Persistent=true** so a check missed while the box was down runs on return.
    """
    at = slot_times("standby_watch")["at"]

    svc = f"""[Unit]
Description=NeuralStrike {ENV_NAME} - standby sync check
# No PartOf and no [Install]: the timer owns this.

[Service]
Type=oneshot
WorkingDirectory={_workdir()}
Environment=PYTHONUNBUFFERED=1
Environment=TZ=America/Chicago
# The notification credentials may live here (TELEGRAM_BOT_TOKEN, ...).
EnvironmentFile={_env_file()}
TimeoutStartSec={NOTIFY_TIMEOUT_SEC}
ExecStart={_python()} tools/standby_watch.py
"""

    tmr = f"""[Unit]
Description=NeuralStrike {ENV_NAME} - standby sync check timer

[Timer]
# Derived from [slots.standby_watch] in config/sessions.toml. Every day.
OnCalendar=*-*-* {at.hour:02d}:{at.minute:02d}:00
Persistent=true
RandomizedDelaySec=60

[Install]
WantedBy=timers.target
"""
    return {f"trading-{ENV_NAME}-standby-watch.service": svc,
            f"trading-{ENV_NAME}-standby-watch.timer": tmr}


def _every(minutes, *, offset=0, hour_minute=0, second=None):
    """``OnCalendar=`` for "every ``minutes``". Under an hour: from minute
    ``offset``, or from 0 when start plus step would pass 59, which systemd
    refuses to load (``*:2/58``). The count starts again each hour, so a value
    that does not divide 60 also fires sooner at the turn of the hour (7 fires at
    minute 58, then at 2). An hour or more: at ``hour_minute`` past every
    whole number of hours, rounded DOWN, so it never fires less often than
    asked."""
    sec = "" if second is None else f":{second:02d}"
    if minutes < 60:
        start = offset % minutes
        if start + minutes > 59:
            start = 0
        return f"*:{start}/{minutes}{sec}"
    hours = minutes // 60
    hour = "*" if hours == 1 else ("0" if hours >= 24 else f"0/{hours}")
    return f"{hour}:{hour_minute:02d}{sec}"


def _intraday_units():
    """Prod's three units of the intraday copy, each a oneshot plus its timer:
    the copy, the hourly Drive copy and the in-session watch.

    Design: docs/plans/2026-12-29-intraday-copy-design.md. Cadences and time
    limits are config/standby.toml [intraday], read when the units are RENDERED:
    after changing one, run ``generate_units --install`` again (a promote does).

    **Not PartOf the stack target**: a promote must not stop them, and they read
    the stores whether the stack is up or not. They carry the start fence like
    every prod service (``_with_fence``), and each tool also exits at once unless
    this box's role is prod. Every day: collection includes Sunday evening, and
    a run with nothing to do ends at once. With ``[intraday] mode = "off"`` the
    units stay armed and do nothing.

    **The copy starts some seconds past the minute** (``copy_start_sec``): the
    gamma export closes an hourly piece, and a run that reads before the hour's
    last minute is written makes that piece a second time. AccuracySec is 1s and
    there is no random delay, so systemd does not move the start. It also starts
    two minutes past the 5-minute marks, where the gamma poll is heaviest. The
    Drive copy packs under the set's lock, so it starts between two refreshes.

    The copy and the Drive copy run at low CPU and idle disk priority, to yield
    to the collector. ``offsite_every_min = 0`` renders no Drive timer.
    """
    s = standby_config.intraday_settings()
    note = ("# From config/standby.toml [intraday]; after changing it, run\n"
            "# generate_units --install again.\n")
    low = ("# Yield the processor and the disk to the services.\n"
           "Nice=10\nIOSchedulingClass=idle\n")

    def service(what, tool, timeout, extra=""):
        return f"""[Unit]
Description=NeuralStrike {ENV_NAME} - {what}
# No PartOf and no [Install]: the timer owns this.

[Service]
Type=oneshot
WorkingDirectory={_workdir()}
Environment=PYTHONUNBUFFERED=1
Environment=TZ=America/Chicago
# The notification credentials and MEMURAI_PASSWORD live here.
EnvironmentFile={_env_file()}
{extra}{note}TimeoutStartSec={timeout}
ExecStart={_python()} tools/{tool}
"""

    def timer(what, calendar, accuracy="AccuracySec=10s\n"):
        return f"""[Unit]
Description=NeuralStrike {ENV_NAME} - {what} timer

[Timer]
{note}OnCalendar={calendar}
{accuracy}
[Install]
WantedBy=timers.target
"""

    stem = f"trading-{ENV_NAME}-intraday"
    out = {
        f"{stem}-copy.service": service(
            "intraday copy", "intraday_copy.py", s["copy_timeout_s"],
            # Long enough for the first set on a new base: a run stopped part
            # way starts that set again from nothing.
            low + "# A oneshot does not overlap itself: a run still going when the timer\n"
                  "# fires again only delays the next run.\n"),
        f"{stem}-copy.timer": timer(
            "intraday copy",
            _every(s["interval_min"], offset=2, hour_minute=2, second=s["copy_start_sec"]),
            "AccuracySec=1s\nRandomizedDelaySec=0\n"),
        f"{stem}-offsite.service": service(
            "intraday Drive copy", "intraday_offsite.py", s["offsite_timeout_s"], low),
        f"{stem}-watch.service": service(
            "intraday copy check", "intraday_watch.py", NOTIFY_TIMEOUT_SEC),
        # Every day: the Status page calls a reading older than two intervals
        # stopped.
        f"{stem}-watch.timer": timer(
            "intraday copy check", _every(s["watch_every_min"])),
    }
    every = s["offsite_every_min"]
    if every:
        out[f"{stem}-offsite.timer"] = timer(
            "intraday Drive copy", _every(every, offset=4, hour_minute=9))
    return out


def fence_name():
    """The start fence: a oneshot every stack service requires."""
    return f"trading-{ENV_NAME}-fence.service"


def _fence_unit():
    """The oneshot that refuses to start the stack on a box that is not prod.

    ``RemainAfterExit=yes`` so it counts as started once it passes, and every
    service that ``Requires=`` it waits for that. A refusal fails the fence, so
    the stack stays down; ``OnFailure=`` (added to every service) pushes the
    alert. tools/standby_fence.py allows on any doubt and on a box with no
    identity file, so a deploy to a box that has none changes nothing.
    """
    return {fence_name(): f"""[Unit]
Description=NeuralStrike {ENV_NAME} - start fence (this box must be prod)

[Service]
Type=oneshot
RemainAfterExit=yes
WorkingDirectory={_workdir()}
Environment=PYTHONUNBUFFERED=1
Environment=TZ=America/Chicago
TimeoutStartSec=30
ExecStart={_python()} tools/standby_fence.py
"""}


def _with_failure_alert(name, text):
    """``text`` with ``OnFailure=`` naming the notifier, in its [Unit] section.

    Applied to every ``.service`` in ONE place rather than typed into each
    template, so a unit added tomorrow alerts without anyone remembering to make
    it. ``%n`` is the failing unit's full name.
    """
    if not name.endswith(".service") or name == notifier_name():
        return text
    head = "[Unit]\n"
    if not text.startswith(head):
        raise ValueError(f"{name} does not start with a [Unit] section")
    line = f"OnFailure=trading-{ENV_NAME}-notify-failure@%n.service\n"
    return head + "# Tell a person when this ends up failed (tools/notify_failure.py).\n" \
        + line + text[len(head):]


def _with_fence(name, text):
    """``text`` with ``Requires=`` and ``After=`` the start fence, in [Unit].

    One place, like ``_with_failure_alert``: every ``.service`` except the fence
    itself and the notifier template, so a unit added tomorrow is fenced too.
    """
    if not name.endswith(".service") or name in (fence_name(), notifier_name()):
        return text
    head = "[Unit]\n"
    if not text.startswith(head):
        raise ValueError(f"{name} does not start with a [Unit] section")
    return (head + "# Start only on the box that is prod (tools/standby_fence.py).\n"
            + f"Requires={fence_name()}\nAfter={fence_name()}\n" + text[len(head):])


# ── the public website as a system unit under its own user (audit SE-09) ─────
# docs/plans/2026-12-06-public-site-own-user-design.md. A user unit cannot hide
# a path on this host, and runs as the account that owns every secret, so the
# public process moves to ONE system unit with a throwaway user that sees only
# what it reads. Rendered here like every other unit, staged for the owner to
# install with sudo, and switched on by its presence in /etc.
SUDOERS_NAME = f"trading-{ENV_NAME}-webgui-live"     # no dot: sudo skips such a file
SYSTEMCTL = "/usr/bin/systemctl"                      # the path the sudoers rule names
# What the public process reads, relative to the checkout. Nothing else of the
# checkout exists inside its namespace.
LIVE_READS = ("repo_paths.py", "webgui", "shared", "config", "deploy/site", ".venv")
# Inside the folders above, what it never reads and must not see.
LIVE_HIDDEN = ("shared/data", "webgui/data/eod", "webgui/data/idea_review",
               "webgui/data/stock_review",
               "webgui/data/voice")
# The redis server's unit: ordered after, never required (a missing name is
# harmless to After=).
REDIS_UNIT = "redis-server.service"


def live_is_system_unit():
    """True when the owner has installed the system unit (``repo_paths``)."""
    return repo_paths.live_is_system_unit()


def _interpreter_root():
    """The folder holding the interpreter the venv points at, when it lives
    under /home (a uv-managed Python): the sandbox must see it too. None for a
    system Python or a checkout with no venv (a test host)."""
    cfg = pathlib.Path(REPO_ROOT) / ".venv" / "pyvenv.cfg"
    try:
        for line in cfg.read_text(encoding="utf-8").splitlines():
            key, _, value = line.partition("=")
            if key.strip() == "home":
                home = pathlib.PurePosixPath(value.strip())
                if str(home).startswith("/home/") and len(home.parts) > 3:
                    return home.parent.parent       # .../uv/python
    except OSError:
        return None
    return None


def live_system_unit_text():
    """The public website's system unit (``/etc/systemd/system``)."""
    root = _workdir()
    state = f"trading-{ENV_NAME}-webgui_live"
    reads = [str(root / p) for p in LIVE_READS]
    interp = _interpreter_root()
    if interp is not None:
        reads.append(str(interp))
    hidden = " ".join(f"-{root / p}" for p in LIVE_HIDDEN)
    if any(" " in path for path in reads + [hidden.replace(" -", "")]) or " " in str(root):
        raise ValueError(f"a path with a space cannot be bound: {root}")
    identity = pathlib.PurePosixPath(repo_paths.BOX_IDENTITY.as_posix())
    return f"""[Unit]
Description=NeuralStrike {ENV_NAME} - webgui_live (:{NICEGUI_LIVE_PORT}), the public website under its own user
# Written by deploy/systemd/generate_units.py (audit SE-09); install with sudo,
# never edit in place. Not part of {target_name()}: a promote restarts it.
After=network-online.target {REDIS_UNIT}
Wants=network-online.target
StartLimitIntervalSec={START_LIMIT_INTERVAL_SEC}
StartLimitBurst={START_LIMIT_BURST}

[Service]
Type=simple
# A user created for each start: no files, no other processes, no secrets.
DynamicUser=yes
StateDirectory={state}
WorkingDirectory={root}
Environment=PYTHONUNBUFFERED=1
Environment=PYTHONDONTWRITEBYTECODE=1
Environment=TZ=America/Chicago
Environment=HOME=/var/lib/{state}
Environment=NICEGUI_STORAGE_PATH=/var/lib/{state}
# Read by PID 1 before the drop, so the file stays mode 600.
EnvironmentFile={_live_env_file()}
# Everything under /home is gone except what the process reads.
ProtectHome=tmpfs
BindReadOnlyPaths={" ".join(reads)}
InaccessiblePaths={hidden}
ProtectSystem=strict
# Other processes' /proc entries (their environments hold the stack's secrets)
# are not visible, and what the process writes is its own.
ProtectProc=invisible
UMask=0077
PrivateTmp=yes
PrivateDevices=yes
NoNewPrivileges=yes
CapabilityBoundingSet=
RestrictSUIDSGID=yes
LockPersonality=yes
RestrictNamespaces=yes
RestrictRealtime=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectKernelLogs=yes
ProtectControlGroups=yes
ProtectClock=yes
ProtectHostname=yes
SystemCallArchitectures=native
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX
MemoryHigh={LIVE_MEMORY_HIGH}
MemoryMax={LIVE_MEMORY_MAX}
# The fence: a box whose role is standby SKIPS this unit. The one command run as
# root (+) is this fixed grep; no repo code ever runs privileged.
ExecCondition=+/bin/sh -c "! grep -Eqs '^role *= *.standby' {identity}"
ExecStart={_python()} webgui/live_main.py
Restart=on-failure
RestartSec={RESTART_SEC}

[Install]
WantedBy=multi-user.target
"""


def sudoers_text(user=None):
    """The one sudoers grant: restart, start and stop of this one unit."""
    if user is None:
        import getpass
        user = getpass.getuser()
    unit = unit_name("webgui_live")
    commands = ", ".join(f"{SYSTEMCTL} {verb} {unit}" for verb in ("restart", "start", "stop"))
    return (f"# Written by deploy/systemd/generate_units.py (audit SE-09). Lets {user}\n"
            f"# restart the public website's system unit, and nothing else.\n"
            f"{user} ALL=(root) NOPASSWD: {commands}\n")


def system_files():
    """``{filename: text}`` for the two root-owned files."""
    return {unit_name("webgui_live"): live_system_unit_text(), SUDOERS_NAME: sudoers_text()}


def _staging(dest=None):
    return pathlib.Path(dest or (pathlib.Path.home() / ".config" / "neuralstrike" / "system"))


def stage_system_files(dest=None):
    """Write both files where the owner installs them from. Returns the paths."""
    dest = _staging(dest)
    dest.mkdir(parents=True, exist_ok=True)
    written = []
    for name, text in system_files().items():
        p = dest / name
        p.write_text(text, encoding="utf-8")
        written.append(p)
    return written


def system_install_commands(dest=None):
    """The commands the owner runs (with sudo) to install or update both files."""
    src = _staging(dest)
    unit = unit_name("webgui_live")
    return [
        f"sudo visudo -cf {src / SUDOERS_NAME}",
        f"sudo install -m 0440 -o root -g root {src / SUDOERS_NAME} /etc/sudoers.d/{SUDOERS_NAME}",
        f"sudo install -m 0644 -o root -g root {src / unit} {repo_paths.LIVE_SYSTEM_UNIT.as_posix()}",
        "sudo systemctl daemon-reload",
        f"systemctl --user disable --now {unit}",
        f"sudo systemctl enable --now {unit}",
    ]


def system_unit_status():
    """``"installed"``, ``"missing"`` or ``"differs"``: the unit in /etc against
    what this checkout renders."""
    if not live_is_system_unit():
        return "missing"
    try:
        now = repo_paths.LIVE_SYSTEM_UNIT.read_text(encoding="utf-8")
    except OSError:
        return "differs"
    return "installed" if now == live_system_unit_text() else "differs"


def retired_units():
    """``RETIRED_UNITS``, plus the user unit of the public website once its
    system unit is installed."""
    out = list(RETIRED_UNITS)
    if live_is_system_unit():
        out.append(unit_name("webgui_live"))
    return out


def render_all():
    """``{unit filename: text}`` for this environment."""
    out = {unit_name(c): _service_text(c, p, s) for c, p, s in components()
           if not (c == "webgui_live" and live_is_system_unit())}
    out[target_name()] = _target_text()
    out.update(_backup_units())
    out.update(_eod_report_units())
    out.update(_idea_review_units())
    out.update(_flow_delta_units())
    out.update(_hiro_report_units())
    out.update(_gex_archive_units())
    out.update(_token_watch_units())
    out.update(_standby_watch_units())
    out.update(_intraday_units())
    out.update(_stock_rank_units())
    out.update(_stock_review_units())
    out.update(_notifier_unit())
    out.update(_fence_unit())
    return {name: _with_failure_alert(name, _with_fence(name, text))
            for name, text in out.items()}


def install(dest=None):
    """Write the units into the systemd user directory. Returns written paths."""
    dest = pathlib.Path(dest or (pathlib.Path.home() / ".config" / "systemd" / "user"))
    dest.mkdir(parents=True, exist_ok=True)
    written = []
    for name, text in render_all().items():
        p = dest / name
        p.write_text(text, encoding="utf-8")
        written.append(p)
    return written


def retire(dest=None, runner=None, use_systemctl=True):
    """Remove every ``RETIRED_UNITS`` file still in ``dest``. Returns
    ``[(unit, status)]`` for those it found; never raises.

    A timer is disabled and stopped (``disable --now``) and a service stopped
    BEFORE its file goes: a file deleted under a running timer leaves the timer
    loaded with nothing behind it. A unit that will not stop keeps its file and
    reports FAILED, and the next run tries again. Timers are listed before
    their services, so a timer cannot start its service between the two.
    ``use_systemctl=False`` (a ``--dest`` run, ``--no-activate``, dev) only
    deletes the files."""
    dest = pathlib.Path(dest or (pathlib.Path.home() / ".config" / "systemd" / "user"))
    results = []
    for name in retired_units():
        path = dest / name
        if not path.exists():
            continue
        if use_systemctl:
            verb = ["disable", "--now"] if name.endswith(".timer") else ["stop"]
            ok, out = _run_systemctl(verb + [name], runner)
            if not ok:
                results.append((name, "FAILED: " + (out or "unknown error")))
                continue
        try:
            path.unlink()
        except OSError as e:
            results.append((name, f"FAILED: {type(e).__name__}: {e}"))
            continue
        results.append((name, "RETIRED"))
    return results


def timer_units():
    """The `.timer` filenames this environment generates, sorted.

    Derived from `render_all()` rather than listed, for the reason nothing here
    is listed: a timer added to the generator and forgotten here would be
    written and never armed, which is the exact failure this module now exists
    to prevent.
    """
    return sorted(n for n in render_all() if n.endswith(".timer"))


def _run_systemctl(args, runner=None):
    """`systemctl --user <args>` -> (ok, output). Never raises."""
    cmd = ["systemctl", "--user"] + list(args)
    if runner is not None:
        return runner(cmd)
    if shutil.which("systemctl") is None:
        return False, "systemctl not found on PATH"
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except Exception as e:                                  # noqa: BLE001
        return False, f"{type(e).__name__}: {e}"
    out = (r.stdout + r.stderr).strip()
    return r.returncode == 0, out


def activate(runner=None):
    """`daemon-reload`, then `enable --now` every timer this environment writes.

    **WRITING A TIMER IS NOT ARMING IT, and that gap cost eleven days of
    reports.** `--install` wrote `trading-prod-flow-delta.timer`; the file was
    present, correct, and `disabled`, so it never fired and nothing failed. Every
    other timer on that host was armed because a human ran `enable` once, by
    hand, at some point nobody recorded -- which is the same standing invitation
    the pre-systemd era's schtasks registration was. A rebuilt box would have got
    the full set, all disabled, and the first symptom would have been a directory
    that stopped gaining dates.

    So arming is now DERIVED from what was generated, exactly as the units
    themselves are. `enable --now` is idempotent: on an already-armed timer both
    halves are no-ops, so this runs on every promote and changes nothing until
    something is missing.

    **ORDER IS LOAD-BEARING.** `daemon-reload` first: `enable` reads the unit
    file off disk and would work without it, but the `--now` half asks the
    RUNNING manager to start a unit it has not read yet, and that fails with
    "Unit not found" for a newly generated timer -- the precise case this
    function exists for.

    **`--now` cannot mis-fire a catch-up.** Starting an already-active timer is a
    no-op, so a normal promote re-evaluates nothing. On a fresh box or after
    downtime the only timers that catch up are those that asked to
    (`Persistent=true`: backup, flow-delta), which is what that setting is for,
    and this does not override them.

    **PROD ONLY.** Dev generates the same timers and must not arm them: its
    stores are a disposable copy of prod's, so `trading-dev-backup.timer` is
    deliberately left disabled, and the report timers publish to PUBLIC
    surfaces that a second checkout must never publish to. Dev still gets
    the files, so arming one by hand stays a one-liner.

    Returns ``[(unit, status)]``. Never raises -- a promote must not fail because
    a timer could not be armed -- but it never stays quiet either: `main` prints
    every line, and a failure says so.
    """
    if IS_DEV:
        return [(t, "skipped (dev must not arm prod's schedules)")
                for t in timer_units()]

    results = []
    ok, out = _run_systemctl(["daemon-reload"], runner)
    if not ok:
        # Without the reload the --now half cannot work, so say so once and
        # stop rather than emit one identical failure per timer.
        why = out or "unknown error"
        return ([("daemon-reload", "FAILED: " + why)]
                + [(t, "not attempted (daemon-reload failed)") for t in timer_units()])
    results.append(("daemon-reload", "ok"))

    for t in timer_units():
        was, _ = _run_systemctl(["is-enabled", "--quiet", t], runner)
        ok, out = _run_systemctl(["enable", "--now", t], runner)
        if not ok:
            results.append((t, "FAILED: " + (out or "unknown error")))
        else:
            results.append((t, "already enabled" if was else "ENABLED"))
    return results


def _report_system_files(dest=None):
    """Stage the public website's system unit and sudoers grant, and say when
    the copy in /etc is missing or out of date (audit SE-09). Never raises: the
    rest of the stack does not wait on it."""
    try:
        staged = stage_system_files(None if dest is None else pathlib.Path(dest) / "system")
        for p in staged:
            print(f"staged {p}")
        status = system_unit_status()
        if status != "installed":
            why = ("is not installed: the public website still runs as a user unit"
                   if status == "missing" else "differs from what this checkout renders")
            print()
            print(f"!! The public website's system unit {why}. Install it with:")
            for cmd in system_install_commands(None if dest is None
                                               else pathlib.Path(dest) / "system"):
                print(f"   {cmd}")
    except Exception as exc:  # noqa: BLE001 - reported, never fatal
        print(f"!! could not stage the public website's system unit: {exc}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--install", action="store_true",
                    help="write the units into ~/.config/systemd/user")
    ap.add_argument("--dest", help="write them somewhere else instead")
    ap.add_argument("--no-activate", action="store_true",
                    help="write the units but do not daemon-reload or arm the "
                         "timers (a --dest run never arms them either)")
    args = ap.parse_args(argv)

    if args.install or args.dest:
        for p in install(args.dest):
            print(f"wrote {p}")
        _report_system_files(args.dest)
        dry = bool(args.dest or args.no_activate or IS_DEV)
        retired = retire(args.dest, use_systemctl=not dry)
        for unit, status in retired:
            print(f"{status:>16}  {unit}")
        retire_failed = any(st.startswith("FAILED") for _u, st in retired)

        # --dest is a dry run into another directory; arming would enable units
        # systemd is not loading from there.
        if args.dest or args.no_activate:
            print("\nNot armed (--dest or --no-activate). The timers above "
                  "are FILES, not schedules, until something enables them.")
            print(f"\nNow:  systemctl --user daemon-reload"
                  f"\n      systemctl --user enable --now {target_name()}")
            return 1 if retire_failed else 0

        print()
        failed = retire_failed
        for unit, status in activate():
            print(f"{status:>16}  {unit}")
            failed |= status.startswith("FAILED") or status.startswith("not attempted")

        print(f"\nNow:  systemctl --user enable --now {target_name()}")
        if failed:
            # Non-zero so a promote's `set -e` cannot sail past a stack whose
            # schedules are files rather than timers.
            print("\n!! Some timers are NOT armed and will not fire. Fix the "
                  "error above and re-run, or arm them by hand.")
            return 1
        return 0

    for name, text in render_all().items():
        print(f"# ===== {name} " + "=" * (60 - len(name)))
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
