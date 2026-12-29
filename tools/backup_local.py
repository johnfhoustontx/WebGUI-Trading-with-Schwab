#!/usr/bin/env python
"""Nightly backup of everything this checkout cannot re-create.

WHY THIS EXISTS. The E:-drive robocopy routine died with the Windows box. After
the 2026-08-29 cutover the VPS is the ONLY live copy of the trading record:
``paper_account.db`` is the book (and ``paper_account_driver.db`` the removed
autonomous driver's history),
``signals.db`` is what the model said and when, and ``gex_history.db`` is ~1.5 GB
of intraday dealer positioning that cannot be re-fetched at any price -- Schwab
serves no history for it. Losing them is not a restore-from-upstream situation;
it is data that stops existing.

WHAT IT COPIES
  * every ``*.db`` in the checkout, via SQLite's ONLINE BACKUP API so the stack
    keeps running throughout. ⚠ Never ``cp`` a live SQLite file: a copy taken
    mid-write is a torn database that passes a file-size check and fails
    ``PRAGMA integrity_check``, usually months later.
  * Redis, via ``--rdb`` (a real point-in-time RDB, not a key scan).
  * the gitignored DATA TREES, swept whole -- EOD report archives, the portfolio
    ledger, app settings, generated reports, the watchlist workbook, the swing
    model artifact -- plus the loose secret files.

    ⚠ A SWEEP, not a list. The first version copied *.db plus a named list, and
    that shape silently lost the EOD archives, entries.json and settings.json
    during the migration. A list must be remembered whenever a feature starts
    writing somewhere new; a sweep must not.

WHAT IT DELIBERATELY DOES NOT DO
  * It does not run ``VACUUM``. A backup job is the wrong place to mutate the
    source.
  * It does not stop the stack. The whole point of the online API is that it
    does not have to, and a backup that requires downtime is a backup that gets
    skipped.
  * It keeps only ``KEEP`` dated generations locally. Local copies protect
    against corruption and mistakes; they do NOT protect against losing the
    instance. That is what the offsite pull is for -- see tools/pull_backups.ps1.

OFFSITE. Once the local generation is complete it is tarred, compressed with
zstd (``config/backup.toml``), age-encrypted to the public key in
``~/.config/age/backup-key.txt``, uploaded to Google Drive as
``<generation>.tar.zst.age`` and verified with ``rclone check`` (hashes, not just
size). Drive never sees plaintext: the archive carries live Schwab OAuth tokens,
the Schwab API keys, the Anthropic key and the notification credentials.

⚠ THE PRIVATE KEY IS THE BACKUP. Lose every copy of
``~/.config/age/backup-key.txt`` and the Drive archive is permanently
unreadable -- 1.5 GB of noise. It is escrowed on the Windows workstation and
belongs in a password manager too, and it must NEVER be uploaded to Drive: a key
stored beside its ciphertext is not encryption.

Usage:
    .venv/bin/python tools/backup_local.py               # local + offsite
    .venv/bin/python tools/backup_local.py --no-offsite  # local only
    .venv/bin/python tools/backup_local.py --dest /mnt/x --keep 7
"""
import argparse
import datetime as dt
import fnmatch
import glob
import os
import pathlib
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from repo_paths import BACKUP_TOML, ENV_NAME, MEMURAI_PORT, REDIS_DB, REPO_ROOT  # noqa: E402
from shared import standby_config  # noqa: E402
from shared.config_toml import toml_loader  # noqa: E402
from tools.restore_backup import TEMP as RESTORE_TEMP  # noqa: E402

# config/backup.toml: the offsite archive's zstd level and threads. Read on each
# run, so a change applies to the next night with no restart.
CONFIG_DEFAULTS = {"offsite": {"zstd_level": 3, "zstd_threads": 2}}
_load_config, _reset_config = toml_loader(BACKUP_TOML, CONFIG_DEFAULTS, label="backup.toml")


def _offsite_int(key, lo, hi):
    """A whole number in [lo, hi] from ``[offsite]``, else the built-in default."""
    cfg = _load_config()
    sec = cfg.get("offsite") if isinstance(cfg, dict) else None
    raw = sec.get(key) if isinstance(sec, dict) else None
    if isinstance(raw, bool) or not isinstance(raw, int) or not lo <= raw <= hi:
        return CONFIG_DEFAULTS["offsite"][key]
    return raw


def zstd_level():
    """1 (fastest) .. 19 (smallest)."""
    return _offsite_int("zstd_level", 1, 19)


def zstd_threads():
    return _offsite_int("zstd_threads", 1, 16)

KEEP = 3
# One generation from each of this many EARLIER weeks is kept as well. Three
# dailies on weeknights only meant the oldest copy was three trading days old:
# a problem noticed on a Monday had nothing from before the previous Wednesday.
# ~1.6 GB each; the box had 119 GB free when this was set (2026-10-03).
KEEP_WEEKLY = 4
# Written into a generation whose LOCAL part finished with no failure. prune()
# never removes the newest generation carrying it, however many damaged nights
# follow.
OK_MARKER = "BACKUP_OK"
# The commit the generation was taken at, and the two neighbouring projects
# (config/standby.toml [[neighbours]]): a standby box rebuilds from ONE
# generation, so the code's commit and the neighbours travel inside it.
GIT_HEAD = "GIT_HEAD"
NEIGHBOURS_DIR = "neighbours"
SQLITE_MAGIC = b"SQLite format 3\x00"

# Offsite: encrypt, then upload the CIPHERTEXT. Drive never sees plaintext.
#
# The archive carries live Schwab OAuth tokens, the Schwab API keys, the
# Anthropic key and the notification credentials. Those must not sit in a
# third-party service in the clear, where they can be cached, indexed, synced to
# other devices and remain recoverable after deletion.
AGE_IDENTITY = pathlib.Path.home() / ".config" / "age" / "backup-key.txt"
RCLONE_REMOTE = "gdrive:TradingBackups"
KEEP_REMOTE = 3
# Offsite: ONE earlier week on top of the three dailies. Each archive is ~1.6 GB
# of a shared Drive quota (23 GiB free, 2026-10-03), so the weekly depth lives
# on the server's disk and only one week of it is shipped.
KEEP_REMOTE_WEEKLY = 1

# What an offsite archive is called. Compressed since 2026-11-11; the older
# uncompressed ``.tar.age`` name is still recognised so those archives age out of
# the same rotation. Longest first: ``archive_stem`` strips the first that fits.
ARCHIVE_SUFFIX = ".tar.zst.age"
ARCHIVE_SUFFIXES = (ARCHIVE_SUFFIX, ".tar.age")

# Loose gitignored files that live OUTSIDE the data trees below.
EXTRA_FILES = (
    "shared/appsettings.json",
    "shared/tokens.json",
    "shared/notifications.json",
    "shared/anthropic_key.txt",
    "shared/sentiment_bridge.json",
    "schwab-proxy/proxy_tokens.json",
    "config/env.local.toml",
    # THE LOGIN STORE: the password hash, the second-factor secret, the session
    # secret and the last accepted code counter. Omitted until 2026-10-03, so a
    # restore produced an app its owner could not sign in to (audit AR-04).
    "shared/webgui_auth.json",
    # Vendor and integration credentials, each gitignored and each absent from
    # this list until the same date. tests/test_backup_local.py now derives the
    # expected set from .gitignore, so the next one cannot be forgotten.
    "shared/google_calendar_sa.json",
    "shared/alphavantage_key.txt",
    "shared/massive_key.txt",
    "shared/proxy_secret.txt",
    # The public site's manifest of published trade ideas (the cards themselves
    # are swept from deploy/site/ideas below).
    "deploy/site/ideas.json",
    # The two operator switches options_svc keeps on disk (auto-close, the
    # manual book's lifecycle), so they outlive a Redis flush.
    "options-scanner/data/operator_toggles.json",
    # The units' EnvironmentFile -- MEMURAI_PASSWORD, ALPHAVANTAGE_API_KEY,
    # EDGAR_USER_AGENT, anything else read from the process environment. It is
    # loaded with NO leading dash, so a missing one does not degrade: the unit
    # fails to start. It was omitted here while its sibling config/env.local.toml
    # was carried, which meant a restore produced a stack that would not come up
    # and nothing to fix it with.
    ".env",
    # The PUBLIC live unit's own EnvironmentFile -- REDIS_LIVE_URL and
    # MEMURAI_PASSWORD, and deliberately NOT the rest of .env. Same argument as
    # its sibling above: it is loaded with no leading dash, so a restore missing
    # it produces a live unit that will not start, from an archive that looks
    # complete.
    ".env.live",
)

# Gitignored ``shared/`` files deliberately NOT carried, each with its reason.
# The guard test fails on a gitignored shared/ file that is in neither list.
NOT_BACKED_UP = {
    "shared/driver_model.txt": "belonged to the autonomous driver, removed "
                               "2026-09-22; nothing reads it",
    "shared/feed_basic_auth.txt": "the X News Feed login for cos.'s /feed/ "
                                  "route, removed 2026-11-22; nothing reads it",
}

# Gitignored data trees, swept WHOLE.
#
# ⚠ This is a SWEEP and not a list on purpose. The first version of this script
# backed up *.db plus a named list, which is exactly the shape that lost the EOD
# archives, portfolio-analyzer/data/entries.json (86 real trades -- the ledger)
# and webgui/data/settings.json during the 2026-08-29 migration: anything living
# one directory down fell straight through, silently, and the gap only surfaced
# because someone went looking for a report.
#
# A named list has to be remembered every time a feature starts writing
# somewhere new. A sweep does not.
DATA_TREES = (
    "webgui/data",
    "options-scanner/data",
    "sentiment-dashboard/data",
    "trade-analyzer/data",
    "portfolio-analyzer/data",
    "shared/data",
    "services/trade_svc/data",
    # The Opening Scalp, alert record and live-order stores (taken by the online
    # backup, like every *.db) and Model Health's daily reports as plain files.
    "services/options_svc/data",
    "services/news_svc/data",
    # The site Blog's source of truth: blog.db (taken by the online backup
    # below, like every *.db) AND, as plain files, every published entry's
    # document, every draft waiting, and the typefaces they name. The site's
    # own blog/ folder is rebuilt from these and is not carried.
    "services/blog_svc/data",
    "schwab-proxy/data",
    # The public site's generated state: every posted trade idea's card, and the
    # market reports the site frames. Both are gitignored, so a rebuilt box
    # serves an empty site until they are put back.
    "deploy/site/ideas",
    "deploy/site/reports",
    # The operator's Settings -> Configuration overrides (gitignored). Losing
    # them silently reverts every tuned threshold to the shipped value.
    "config/local",
    "config/patterns/local",
)

# Excluded from the sweep, each for a stated reason -- never "it looked big".
SWEEP_EXCLUDE = (
    # Regenerated on demand by edge-tts from the phrase text. Restoring these
    # buys nothing a first playback would not rebuild.
    "webgui/data/voice",
)


# SQLite stores that are never backed up, each for a stated reason.
DB_EXCLUDE = (
    # The raw chain store (shared/raw_store.py, repo_paths.RAW_DIR): ~1 GB of
    # raw option chains a session, kept five sessions. It is re-collected, never
    # restored -- what is derived from it lives in gex_history.db, which IS
    # backed up. Design: docs/plans/2026-10-14-raw-feed-and-catch-up-design.md.
    "services/feed_svc/data/raw",
)


# SQLite's working files beside a store: never a copy of anything. A journal put
# beside a restored store is rolled back into it.
SQLITE_SIDECARS = ("-wal", "-shm", "-journal")


def _nonempty(path):
    """True for a file with something in it; False when it is gone, also when it
    went between the two looks."""
    try:
        return path.is_file() and path.stat().st_size > 0
    except FileNotFoundError:
        return False


def db_paths(root):
    """Every non-empty SQLite store in the checkout, but those in ``DB_EXCLUDE``
    and a restore's leftover temp copy, which may be half a store."""
    def _excluded(p):
        rel = p.relative_to(root).as_posix()
        return any(rel == x or rel.startswith(x + "/") for x in DB_EXCLUDE)

    return sorted(p for p in root.rglob("*.db")
                  if ".git" not in p.parts and not p.name.endswith(RESTORE_TEMP)
                  and _nonempty(p) and not _excluded(p))


# Stores that, once unchanged, are HARD-LINKED from the last clean generation
# instead of copied again (audit DB-05). The Gamma Archive is written one file
# per month and a closed month never changes, so seven generations hold one
# copy of it, not seven (it was 1.7 GB of a 5.6 GB generation). Every
# generation is still complete: a link is the same file, and pruning one
# generation leaves the others' copy in place.
LINK_UNCHANGED = (
    "options-scanner/gex_archive.db",
    "options-scanner/gex_archive_months/",
)


def linkable(rel) -> bool:
    """True for a store ``LINK_UNCHANGED`` names (a file, or a folder ending /)."""
    rel = pathlib.PurePosixPath(rel).as_posix()
    return any(rel == x or (x.endswith("/") and rel.startswith(x)) for x in LINK_UNCHANGED)


def unchanged_since(src, prev_copy) -> bool:
    """True when ``src`` is exactly what ``prev_copy`` was taken from: the copy
    carries the source's modification time (``copy_db`` stamps it), and no
    change waits in the source's write-ahead log."""
    try:
        if prev_copy.stat().st_mtime_ns != src.stat().st_mtime_ns:
            return False
        wal = src.with_name(src.name + "-wal")
        return not (wal.exists() and wal.stat().st_size > 0)
    except OSError:
        return False


def last_clean_generation(dest_root, current):
    """The newest generation other than ``current`` that finished clean, or None."""
    gens = sorted((d for d in dest_root.iterdir()
                   if d.is_dir() and d != current and (d / OK_MARKER).is_file()),
                  reverse=True)
    return gens[0] if gens else None


def copy_db(src, dst, rel, prev_gen):
    """Back up one store. Returns ``(size, linked)``. A ``linkable`` store that
    has not changed since ``prev_gen`` took it is hard-linked from there; any
    other, or a link that fails, goes through ``backup_db`` and, if linkable,
    carries the source's modification time for the next night's comparison."""
    if linkable(rel) and prev_gen is not None:
        prev = prev_gen / rel
        if prev.is_file() and unchanged_since(src, prev):
            dst.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(prev, dst)
                return dst.stat().st_size, True
            except OSError:
                pass
    mtime = src.stat().st_mtime_ns
    size = backup_db(src, dst)
    if linkable(rel):
        os.utime(dst, ns=(mtime, mtime))
    return size, False


def backup_db(src, dst):
    """Online-backup `src` to `dst`. Returns the destination size in bytes.

    Uses sqlite3's backup API, which takes a consistent snapshot of a database
    that is actively being written. The alternative -- copying the file -- can
    capture a write in progress and produce something that only fails later.
    """
    dst.parent.mkdir(parents=True, exist_ok=True)
    s = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
    d = sqlite3.connect(dst)
    try:
        s.backup(d)
    finally:
        d.close()
        s.close()
    return dst.stat().st_size


def verify(path):
    """PRAGMA integrity_check on a finished copy. 'ok' or the failure text.

    A backup nobody has verified is a hypothesis. Checking at write time is what
    makes the difference between finding corruption now and finding it during a
    restore, which is the worst possible moment.

    ``immutable=1`` because the copy is finished and nothing else has it open:
    without it SQLite creates a ``-wal`` and ``-shm`` beside a WAL-mode copy
    even on a read-only open, and those are files the backup does not mean to
    produce (the standby's sync refuses a generation that holds them).
    """
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True)
        try:
            return con.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            con.close()
    except Exception as exc:  # noqa: BLE001
        return f"unreadable: {exc}"


def backup_redis(dst):
    """Point-in-time RDB of the bus. Returns (ok, detail)."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["redis-cli", "-p", str(MEMURAI_PORT), "-n", str(REDIS_DB),
           "--rdb", str(dst)]
    env = dict(os.environ)
    pw = env.get("MEMURAI_PASSWORD")
    if pw:
        env["REDISCLI_AUTH"] = pw          # never on the command line
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=300, env=env)
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)
    if dst.exists() and dst.stat().st_size > 0:
        return True, f"{dst.stat().st_size:,} bytes"
    return False, (p.stderr or p.stdout or "no output").strip()[:200]


def age_recipient(identity=AGE_IDENTITY):
    """The PUBLIC key from the age identity file, or None.

    Read from the identity rather than hardcoded, so there is one source. A
    second copy of the public key could drift from the private one, and the
    failure would be an archive nobody can decrypt -- discovered during a
    restore, which is the worst possible moment.
    """
    try:
        for line in identity.read_text(encoding="utf-8").splitlines():
            if line.startswith("# public key:"):
                return line.split(":", 1)[1].strip()
    except OSError:
        return None
    return None


def archive_command(gen_dir, out_path, recipient, *, level, threads):
    """The shell pipeline that writes one offsite archive (PURE).

    tar, then zstd, then age: compression must come BEFORE encryption, because
    ciphertext does not compress. Uncompressed until 2026-11-11 on the belief
    that the gamma stores were already compressed; measured that night, zstd -3
    took the generation from 3.8 GB to about 2.7 GB in about 20 seconds.
    """
    return (f"tar cf - -C {shlex.quote(str(gen_dir.parent))} "
            f"{shlex.quote(gen_dir.name)} | zstd -q -T{int(threads)} -{int(level)} "
            f"| age -r {shlex.quote(recipient)} > {shlex.quote(str(out_path))}")


def archive_stem(name):
    """The generation an archive name belongs to, or None if it is not one."""
    for suffix in ARCHIVE_SUFFIXES:
        if name.endswith(suffix):
            return name[:-len(suffix)]
    return None


def encrypt_generation(gen_dir, out_path, recipient, *, run=None):
    """tar the generation, compress it, age-encrypt it. Returns (ok, detail)."""
    run = run or subprocess.run
    cmd = archive_command(gen_dir, out_path, recipient,
                          level=zstd_level(), threads=zstd_threads())
    try:
        p = run(["bash", "-o", "pipefail", "-c", cmd],
                capture_output=True, text=True, timeout=3600)
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)
    if p.returncode != 0:
        return False, (p.stderr or "tar|age failed").strip()[:300]
    if not out_path.exists() or out_path.stat().st_size == 0:
        return False, "produced no output"
    return True, f"{out_path.stat().st_size:,} bytes"


def upload(path, remote=RCLONE_REMOTE, keep=KEEP_REMOTE, *, run=None):
    """rclone copy `path` to `remote`, verify by checksum, prune old. (ok, detail).

    ⚠ Verified with `rclone check`, not by exit code alone. A transfer can
    report success and leave a short object; the check compares hashes.

    ⚠ Old archives are deleted PAST the Drive trash (`--drive-use-trash=false`).
    A plain deletefile moves the file to the trash, which still counts against
    the quota: by 2026-11-11 the trash held 53.4 GiB of pruned archives and the
    upload failed with storageQuotaExceeded.
    """
    run = run or subprocess.run
    try:
        p = run(["rclone", "copy", str(path), remote + "/", "--transfers", "1"],
                capture_output=True, text=True, timeout=7200)
        if p.returncode != 0:
            return False, (p.stderr or "rclone copy failed").strip()[:300]
        c = run(["rclone", "check", str(path.parent), remote + "/",
                 "--include", path.name, "--one-way"],
                capture_output=True, text=True, timeout=3600)
        if c.returncode != 0:
            return False, "uploaded but CHECKSUM MISMATCH: " + (c.stderr or "").strip()[:200]
        listing = run(["rclone", "lsf", remote + "/"],
                      capture_output=True, text=True, timeout=300)
        names = sorted(n for n in listing.stdout.split() if archive_stem(n))
        drop = remote_to_delete(names, keep=keep, keep_weekly=KEEP_REMOTE_WEEKLY)
        for old in drop:
            run(["rclone", "deletefile", "--drive-use-trash=false",
                 f"{remote}/{old}"],
                capture_output=True, text=True, timeout=300)
        return True, f"verified; {len(names) - len(drop)} generation(s) offsite"
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)


def _generation_date(name):
    """The date in a generation name (``<env>_YYYY-MM-DD_HHMM``), or None."""
    try:
        return dt.date.fromisoformat(name.rsplit("_", 2)[-2])
    except (ValueError, IndexError):
        return None


def select_keep(names, keep, keep_weekly=0):
    """The generation names to KEEP (PURE).

    * the newest ``keep`` dated generations;
    * then, working back through the older ones, the newest generation of each
      of the next ``keep_weekly`` ISO weeks that has none kept already;
    * every name with no readable date: not this tool's to delete, and it uses
      no slot.
    """
    dated = sorted((n for n in names if _generation_date(n)), reverse=True)
    kept = set(n for n in names if not _generation_date(n))
    kept.update(dated[:max(keep, 0)])
    weeks = {_generation_date(n).isocalendar()[:2] for n in dated[:max(keep, 0)]}
    taken = 0
    for n in dated[max(keep, 0):]:
        if taken >= keep_weekly:
            break
        week = _generation_date(n).isocalendar()[:2]
        if week not in weeks:
            kept.add(n)
            weeks.add(week)
            taken += 1
    return kept


def remote_to_delete(archives, keep, keep_weekly=0):
    """Which offsite archive names to delete, oldest first (PURE).

    Both archive kinds (``ARCHIVE_SUFFIXES``) share one rotation, keyed on the
    generation they hold."""
    stems = {}
    for a in archives:
        stem = archive_stem(a)
        if stem:
            stems.setdefault(stem, []).append(a)
    kept = select_keep(list(stems), keep, keep_weekly)
    return sorted(a for stem, names in stems.items() if stem not in kept for a in names)


def prune(root, keep, keep_weekly=0):
    """Drop the generations ``select_keep`` does not keep. Returns names removed.

    Kept: the newest ``keep``, one per earlier week for ``keep_weekly`` weeks,
    and - whatever else is true - the newest generation carrying ``OK_MARKER``.
    A run of damaged nights must not push out the last copy that finished clean.

    Takes each dropped generation's ``.tar.age`` with it. That archive is the
    retry cache for ITS generation, kept when an upload fails so a retry need
    not re-encrypt 1.5 GB -- but once the generation is gone no retry can reach
    it, and it is pure disk cost.

    ⚠ This mattered more than it sounds. Only directories were considered here,
    so a RUN of failed uploads left ~1.6 GB behind every night and nothing ever
    collected it -- on the box that runs the trading stack, where a full disk is
    an outage. The trigger is exactly the state this is normally in while the
    offsite remote is being set up, which is when nobody is watching disk.
    """
    gens = sorted((d for d in root.iterdir() if d.is_dir()), reverse=True)
    kept = select_keep([d.name for d in gens], keep, keep_weekly)
    last_good = next((d.name for d in gens if (d / OK_MARKER).is_file()), None)
    if last_good:
        kept.add(last_good)
    dropped = []
    for d in gens:
        if d.name in kept:
            continue
        shutil.rmtree(d, ignore_errors=True)
        for suffix in ARCHIVE_SUFFIXES:
            (root / f"{d.name}{suffix}").unlink(missing_ok=True)
        dropped.append(d.name)
    return sorted(dropped)


def write_git_head(out, root, run=subprocess.run):
    """Record ``git rev-parse HEAD`` of ``root`` into ``out/GIT_HEAD``.

    Returns the sha, or None when git fails (the caller records the failure: a
    generation without its commit cannot be rebuilt into the same code)."""
    try:
        p = run(["git", "-C", str(root), "rev-parse", "HEAD"],
                capture_output=True, text=True, timeout=60)
    except Exception as exc:  # noqa: BLE001
        print(f"  FAIL  {GIT_HEAD}: {exc}")
        return None
    sha = (p.stdout or "").strip()
    if p.returncode != 0 or not sha:
        print(f"  FAIL  {GIT_HEAD}: {(p.stderr or 'no output').strip()[:200]}")
        return None
    (out / GIT_HEAD).write_text(sha + "\n", encoding="utf-8")
    print(f"  ok  {GIT_HEAD}  {sha[:12]}")
    return sha


def _excluded(name, patterns):
    """True when ``name`` equals or fnmatches an exclude entry. Applied to every
    directory and file name on the walk, so it matches any path component."""
    return any(name == pat or fnmatch.fnmatch(name, pat) for pat in patterns)


def _is_sqlite(path):
    try:
        with open(path, "rb") as fh:
            return fh.read(16) == SQLITE_MAGIC
    except OSError:
        return False


def _copy_private(src, dst):
    """Copy ``src`` readable by its owner only, keeping the owner's exec bit
    (a neighbour's scripts must still run on the standby); never group/other."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    os.chmod(dst, (os.stat(src).st_mode & 0o700) | 0o600)


PYVENV_VERSION_RE = re.compile(r"^\s*(?:version_info|version)\s*=\s*(3)\.(\d{1,2})\b", re.M)


def venv_python_version(venv):
    """``"3.12"`` from ``<venv>/pyvenv.cfg`` (uv writes ``version_info``, the
    stdlib ``version``), or None when it cannot be read."""
    try:
        text = (pathlib.Path(venv) / "pyvenv.cfg").read_text(encoding="utf-8")
    except OSError:
        return None
    m = PYVENV_VERSION_RE.search(text)
    return f"{m.group(1)}.{m.group(2)}" if m else None


def store_stamp(path):
    """When a store was last written: its file's time, or its write-ahead log's
    when that holds something newer. A neighbour store's copy carries it."""
    stamp = path.stat().st_mtime_ns
    try:
        wal = path.with_name(path.name + "-wal").stat()
    except FileNotFoundError:
        return stamp
    return max(stamp, wal.st_mtime_ns) if wal.st_size else stamp


def backup_neighbour(spec, home, out, run=subprocess.run, wanted=None):
    """Carry one neighbouring project into ``out/neighbours/<name>/``. Returns failures.

    Layout: ``dir/`` (its tree, less ``exclude``), ``units/`` (systemd user
    units and drop-in dirs), ``files/`` (loose files, path relative to home) and
    ``venv-freeze.txt`` with ``python-version`` (the venv's ``3.N``, so the
    standby rebuilds it on the same Python). A SQLite file goes through the online backup API; its
    -wal, -shm and -journal companions are skipped. An absent ``dir`` is not a failure (a dev
    box has no neighbours); a venv that exists but cannot be frozen IS, because
    the standby cannot rebuild it without the list.

    A SQLite copy carries the source's ``store_stamp``. With ``wanted``, a file
    is copied only when ``wanted(source, path relative to out)`` says so, and a
    store that fails leaves no copy, and a file that is gone by the time it is
    read is skipped (the intraday copy)."""
    name = spec["name"]
    src_dir = home / spec["dir"]
    if not src_dir.is_dir():
        print(f"  --  {name} (absent)")
        return []
    failures = []
    base = out / NEIGHBOURS_DIR / name
    patterns = list(spec.get("exclude", []))
    count = 0

    def carry(src, dst, label, copy):
        """Copy one file, if it is wanted. Returns how many were copied."""
        try:
            if wanted is None or wanted(src, dst.relative_to(out).as_posix()):
                copy(src, dst)
                return 1
        except Exception as exc:  # noqa: BLE001
            if wanted is not None:
                dst.unlink(missing_ok=True)
                if not src.exists():
                    return 0      # gone since it was listed: services rename
            failures.append(f"{label}: {exc}")
        return 0

    def tree_file(src, dst):
        if not _is_sqlite(src):
            _copy_private(src, dst)
            return
        stamp = store_stamp(src)    # before: a later write is newer
        backup_db(src, dst)
        os.chmod(dst, 0o600)
        os.utime(dst, ns=(stamp, stamp))
        state = verify(dst)
        if state != "ok":
            if wanted is not None:
                dst.unlink()
            raise ValueError(f"integrity_check={state}")

    for root, dirs, files in os.walk(src_dir):
        rootp = pathlib.Path(root)
        dirs[:] = sorted(d for d in dirs if not _excluded(d, patterns))
        for fname in sorted(files):
            if _excluded(fname, patterns) or fname.endswith(SQLITE_SIDECARS):
                continue
            src = rootp / fname
            if not src.is_file():
                continue
            rel = src.relative_to(src_dir)
            count += carry(src, base / "dir" / rel, f"{name}/{rel.as_posix()}",
                           tree_file)
    unit_root = home / ".config" / "systemd" / "user"
    for pattern in spec.get("units", []):
        hits = sorted(glob.glob(str(unit_root / pattern)))
        if not hits:
            print(f"  --  {name}: unit {pattern} matched nothing")
        for hit in hits:
            src = pathlib.Path(hit)
            label = f"{name}/units/{src.name}"
            try:                      # listing a folder can fail too
                if src.is_dir():
                    for f in sorted(src.rglob("*")):
                        if f.is_file():
                            carry(f, base / "units" / src.name / f.relative_to(src),
                                  label, _copy_private)
                else:
                    carry(src, base / "units" / src.name, label, _copy_private)
            except Exception as exc:  # noqa: BLE001
                failures.append(f"{label}: {exc}")
    for rel in spec.get("files", []):
        src = home / rel
        if not src.is_file():
            print(f"  --  {name}: {rel} (absent)")
            continue
        carry(src, base / "files" / rel, f"{name}/{rel}", _copy_private)
    py = src_dir / ".venv" / "bin" / "python"
    if py.exists():
        uv = home / ".local" / "bin" / "uv"
        try:
            p = run([str(uv), "pip", "freeze", "--python", str(py)],
                    capture_output=True, text=True, timeout=300)
            if p.returncode != 0:
                failures.append(f"{name}: uv pip freeze failed: "
                                f"{(p.stderr or '').strip()[:200]}")
            else:
                (base).mkdir(parents=True, exist_ok=True)
                (base / "venv-freeze.txt").write_text(p.stdout, encoding="utf-8")
                os.chmod(base / "venv-freeze.txt", 0o600)
        except Exception as exc:  # noqa: BLE001
            failures.append(f"{name}: uv pip freeze failed: {exc}")
        version = venv_python_version(src_dir / ".venv")
        if version is None:
            print(f"  --  {name}: venv python version not recorded "
                  "(no readable pyvenv.cfg); the standby uses uv's choice")
        else:
            base.mkdir(parents=True, exist_ok=True)
            (base / "python-version").write_text(version + "\n", encoding="utf-8")
            os.chmod(base / "python-version", 0o600)
    print(f"  {'FAIL' if failures else 'ok  '}{name}  {count} files")
    return failures


def swept_files(root):
    """The plain files of ``DATA_TREES`` under ``root``, sorted: everything but
    the databases and their working files, less ``SWEEP_EXCLUDE``."""
    out = []
    for tree in DATA_TREES:
        base = root / tree
        if not base.is_dir():
            continue
        for src in base.rglob("*"):
            if (not src.is_file() or src.suffix == ".db"
                    or src.name.endswith(SQLITE_SIDECARS)):
                continue          # databases go through the online backup API
            rel = src.relative_to(root).as_posix()
            if any(rel.startswith(x) for x in SWEEP_EXCLUDE):
                continue
            out.append(src)
    return sorted(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dest", default=str(pathlib.Path.home() / "backups"))
    ap.add_argument("--keep", type=int, default=KEEP)
    ap.add_argument("--no-offsite", action="store_true",
                    help="skip encrypt + upload (local generation only)")
    args = ap.parse_args(argv)

    stamp = dt.datetime.now().strftime("%Y-%m-%d_%H%M")
    dest_root = pathlib.Path(args.dest)
    out = dest_root / f"{ENV_NAME}_{stamp}"
    out.mkdir(parents=True, exist_ok=True)
    print(f"backup -> {out}")

    failures = []
    total = 0

    prev_gen = last_clean_generation(dest_root, out)
    for src in db_paths(REPO_ROOT):
        rel = src.relative_to(REPO_ROOT)
        dst = out / rel
        try:
            size, linked = copy_db(src, dst, rel.as_posix(), prev_gen)
        except Exception as exc:  # noqa: BLE001
            failures.append(f"{rel}: {exc}")
            print(f"  FAIL  {rel}: {exc}")
            continue
        state = verify(dst)
        total += size
        flag = "ok  " if state == "ok" else "BAD "
        if state != "ok":
            failures.append(f"{rel}: integrity_check={state}")
        print(f"  {flag}{rel}  {size:,} bytes{'  (linked, unchanged)' if linked else ''}")

    ok, detail = backup_redis(out / "redis" / f"db{REDIS_DB}.rdb")
    print(f"  {'ok  ' if ok else 'FAIL'}redis db{REDIS_DB}  {detail}")
    if not ok:
        failures.append(f"redis: {detail}")

    for rel in EXTRA_FILES:
        src = REPO_ROOT / rel
        if not src.is_file():
            print(f"  --  {rel} (absent)")
            continue
        dst = out / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        os.chmod(dst, 0o600)
        print(f"  ok  {rel}")

    swept = swept_bytes = 0
    for src in swept_files(REPO_ROOT):
        dst = out / src.relative_to(REPO_ROOT)
        dst.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copy2(src, dst)
        except FileNotFoundError:
            if src.exists():
                raise
            continue          # removed by its service since it was listed
        swept += 1
        swept_bytes += dst.stat().st_size
    print(f"  ok  swept {swept} files from the data trees "
          f"({swept_bytes / 1e6:.1f} MB)")

    # A tree with no .git is not a checkout (a test fixture); a real one always has it.
    if not (REPO_ROOT / ".git").exists():
        print(f"  --  {GIT_HEAD} (not a git checkout)")
    elif write_git_head(out, REPO_ROOT) is None:
        failures.append("GIT_HEAD: git rev-parse HEAD failed")
    for spec in standby_config.neighbours():
        failures.extend(backup_neighbour(spec, pathlib.Path.home(), out))

    # Mark, THEN prune. The marker is what prune protects, so a generation with
    # a failure is never the one that survives as "the last good copy" - and the
    # last good copy is never dropped to make room for a damaged one. This used
    # to prune before the failure check.
    if not failures:
        (out / OK_MARKER).write_text(
            dt.datetime.now().isoformat(timespec="seconds"), encoding="utf-8")
    dropped = prune(dest_root, args.keep, KEEP_WEEKLY)
    if dropped:
        print(f"pruned {len(dropped)} old generation(s): {', '.join(dropped)}")

    print(f"\n{total / 1e9:.2f} GB of databases, {len(failures)} failure(s)")
    # ── offsite: encrypt, upload, verify ────────────────────────────────────
    #
    # Deliberately AFTER the local generation is complete and pruned. A Drive
    # outage must not cost you the local backup, which is the copy you reach for
    # first. It is still reported as a FAILURE (non-zero exit, so systemd marks
    # the unit failed), because an offsite backup that quietly stopped happening
    # is indistinguishable from one that is working until you need it.
    if not args.no_offsite and not failures:
        recipient = age_recipient()
        if not recipient:
            failures.append(f"offsite: no age identity at {AGE_IDENTITY}")
            print(f"  FAIL offsite: no age identity at {AGE_IDENTITY}")
        else:
            enc = out.parent / (out.name + ARCHIVE_SUFFIX)
            ok, detail = encrypt_generation(out, enc, recipient)
            print(f"  {'ok  ' if ok else 'FAIL'}encrypted  {detail}")
            if not ok:
                failures.append(f"encrypt: {detail}")
            else:
                ok, detail = upload(enc)
                print(f"  {'ok  ' if ok else 'FAIL'}uploaded   {detail}")
                if not ok:
                    failures.append(f"upload: {detail}")
                else:
                    # Redundant once Drive holds a checksum-verified copy, and it
                    # doubles the disk cost of every generation. Kept on failure
                    # so a retry need not re-encrypt 1.5 GB.
                    enc.unlink(missing_ok=True)
    elif failures:
        print("  --  offsite SKIPPED: the local backup had failures, so there is "
              "nothing worth shipping")

    if failures:
        for f in failures:
            print(f"  ! {f}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
