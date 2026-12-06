# The public website under its own user (audit SE-09) - design

2026-12-06. The owner chose "system unit, own user" from three options (a system
unit with a throwaway user; a named `nslive` account; accept the risk).

## Why

`webgui_live` is the one unauthenticated, internet-facing process. It ran as a
user unit of `administrator`, the account that owns every secret. The secret
files are mode 600, which stops other accounts, not their owner. So code
execution in the public process could read `.env`, and `PROXY_SHARED_SECRET`
there is all the proxy's `/orders/place` asks for once live orders are on. It
could also read `/proc/<pid>/environ` of every other stack process.

Path isolation (`ProtectHome=`, `InaccessiblePaths=`) is silently not applied in
a `--user` unit on this box (measured 2026-10-04), which is why SE-09 was parked
as a root-level change.

## The shape

One **system** unit, `/etc/systemd/system/trading-<env>-webgui_live.service`,
rendered by `deploy/systemd/generate_units.py` like every other unit:

- `DynamicUser=yes`: a user systemd creates for each start, with no files and
  no other processes. No `useradd`.
- `ProtectHome=tmpfs` and `BindReadOnlyPaths=` for exactly what the process
  reads: `repo_paths.py`, `webgui/`, `shared/`, `config/`, `deploy/site/`, the
  venv, and the interpreter the venv points at. Everything else under `/home`
  is not there. `InaccessiblePaths=` also hides `shared/data/` and the private
  archives under `webgui/data/` inside the bound folders.
- `EnvironmentFile=.env.live` stays mode 600: PID 1 reads it before the
  process drops to its user.
- `ProtectSystem=strict`, `PrivateTmp`, `PrivateDevices`, `NoNewPrivileges`, an
  empty capability set, and the usual kernel protections. `HOME` and NiceGUI's
  storage path are the unit's `StateDirectory`, the one writable place.
- The memory caps from `config/services.toml [memory]`.
- **The fence.** A system unit cannot require the user-level fence. It takes
  `ExecCondition=+` with a fixed `grep` on `~administrator/.config/neuralstrike/
  box.toml`: a box whose role is `standby` skips the unit (skipped, not
  failed). Only that fixed command runs as root; no repo code ever does.
- No `OnFailure=` push: the notifier is a user unit. A down website shows on the
  Status page, which probes it over HTTP.

## Restarting it without a password

One sudoers file, `/etc/sudoers.d/trading-<env>-webgui-live`, lets the stack's
user run exactly `systemctl restart|start|stop` on that one unit. Restarting runs
the unit as written in `/etc` (root-owned), so the grant gives no more than
"restart the website". `promote.sh` (after the stack starts, and in a
rollback), the Status page's restart button and Settings → Configuration's web
restart use `sudo -n /usr/bin/systemctl ...`.

## The switch-over

The generator renders both files into `~/.config/neuralstrike/system/` on every
`--install` and says when the copy in `/etc` is missing or different. While
`/etc` has no such unit, everything stays as it was (the user unit is written
and run). Once the owner installs it, the next `--install` stops writing the
user unit and retires the old one. So the order is free: promote, then install
with sudo; nothing is down in between.

## Left to the builder

- The standby box needs the same two files installed by hand, and a takeover
  starts the unit (`tools/standby_failover.py`).
- `live_main` logs a WARNING at start when it can read the stack's `.env`, so a
  box still on the user unit says so in its journal.
