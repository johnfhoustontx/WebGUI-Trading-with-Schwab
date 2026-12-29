#!/usr/bin/env python
"""The standby's intraday pull: every couple of minutes, fetch prod's rolling
set (``tools/intraday_copy.py``), check it and keep it for a takeover. It applies
nothing and moves no code.

A set is fetched into ``~/standby/intraday/<BASE>.incoming`` and renamed to
``<BASE>`` only after every check passes, so a set that fails one never replaces
a good one. One folder per nightly base; this tool deletes no accepted set.
Design: docs/plans/2026-12-29-intraday-copy-design.md, section 3.

    .venv/bin/python tools/intraday_pull.py

Exit code 0 whatever the pull found (it is in ``~/standby/status.json`` under
``intraday``); non-zero only when the tool itself crashes.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import pathlib
import shutil
import sqlite3
import stat
import subprocess
import sys
import traceback

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import repo_paths  # noqa: E402
from shared import market_calendar as mc  # noqa: E402
from shared import standby_config  # noqa: E402
from tools import file_lock  # noqa: E402
from tools import intraday_copy as ic  # noqa: E402
from tools import intraday_set as iset  # noqa: E402
from tools import standby_status  # noqa: E402
from tools import standby_sync as ss  # noqa: E402

KEY = "intraday"                 # this tool's key in status.json
LOCK = "intraday.lock"           # in ~/standby: held by a pull, and by a takeover's apply
INCOMING = ".incoming"           # a fetch that has not passed its checks
OLD = ".old"                     # the set being replaced, for the moment of the swap


class Refused(Exception):
    """A set that is not accepted, with the sentence for ``status.json``."""


class ProdWrote(Refused):
    """Prod refreshed its set while it was fetched. The one refusal whose folder is
    kept: nothing in it was found bad, and the next pull fetches only the rest."""


class Unchanged(Exception):
    """Prod's newest set is the one already accepted."""


# --- what is held ---------------------------------------------------------------

def _stamp(name: str) -> dt.datetime | None:
    """When the generation ``name`` was made, or None when it is not one: the
    name pattern also matches a date that does not exist."""
    try:
        return ss._stamp(name) if ss.GEN_RE.fullmatch(name) else None
    except ValueError:
        return None


def _set_folders(root: pathlib.Path) -> list[str]:
    """The folders named like an accepted set, whether or not the name is a date."""
    if not root.is_dir():
        return []
    return [p.name for p in root.iterdir() if p.is_dir() and ss.GEN_RE.fullmatch(p.name)]


def _held(root: pathlib.Path) -> list[str]:
    """The accepted sets' bases, oldest first."""
    names = [n for n in _set_folders(root) if _stamp(n) is not None]
    return sorted(names, key=lambda n: (_stamp(n), n))


def _run_at(state: dict | None) -> dt.datetime | None:
    """The state's ``run_at``: naive Central time written as text, else None."""
    raw = (state or {}).get("run_at")
    try:
        when = dt.datetime.fromisoformat(raw) if isinstance(raw, str) else None
    except ValueError:
        return None
    return None if when is None or when.tzinfo else when


def _finish_swaps(root: pathlib.Path) -> None:
    """A run killed between the two renames of an accept left ``<BASE>.old``."""
    for old in root.glob("*" + OLD):
        base = root / old.name.removesuffix(OLD)
        if base.exists():
            shutil.rmtree(old, ignore_errors=True)
        else:
            ic._rename(old, base)


# --- the checks ------------------------------------------------------------------

def _parse_state(text: str, latest: dt.datetime) -> dict:
    """``STATE.json``'s content, from a box this one does not trust. Its base
    names a folder here, so it must be a generation's name and nothing else; a
    ``run_at`` after ``latest`` would have every later set refused as older."""
    try:
        state = json.loads(text)
    except ValueError:
        state = None
    base = state.get("base") if isinstance(state, dict) else None
    if not isinstance(base, str) or _stamp(base) is None or _run_at(state) is None:
        raise Refused(f"{iset.STATE} has no usable base and run_at")
    if _run_at(state) > latest:
        raise Refused(f"{iset.STATE} says it ran at {state['run_at']}, ahead of "
                      "this box's clock by more than clock_skew_min")
    return state


def _check_newer(state: dict, root: pathlib.Path) -> None:
    """A set worth having: its base no older than the oldest held, and its run
    later than any accepted."""
    base, held = state["base"], _held(root)
    if held and _stamp(base) < _stamp(held[0]):
        raise Refused(f"the set's base {base} is older than the oldest held, {held[0]}")
    newest = max((t for n in held if (t := _run_at(iset.read_state(root / n)))),
                 default=None)
    if newest is not None:
        if _run_at(state) == newest:
            raise Unchanged
        if _run_at(state) < newest:
            raise Refused(f"the set's run_at {state['run_at']} is older than the "
                          f"accepted {newest.isoformat()}")


def _unreadable(exc: OSError) -> None:
    raise Refused(f"a folder of the set cannot be read: {exc}")


def _check_paths(folder: pathlib.Path) -> None:
    """Only folders and regular files, each at a path a set holds. Run before
    anything is opened: opening a pipe would block for good."""
    for top, dirs, files in os.walk(folder, onerror=_unreadable):
        for name in dirs + files:
            path = pathlib.Path(top) / name
            rel = path.relative_to(folder).as_posix()
            mode = path.lstat().st_mode
            if stat.S_ISLNK(mode):
                raise Refused(f"symlink in the set: {rel}")
            if stat.S_ISDIR(mode):
                continue
            if not stat.S_ISREG(mode):
                raise Refused(f"not a regular file in the set: {rel}")
            if not iset.allowed_set_path(pathlib.PurePosixPath(rel)):
                raise Refused(f"refused path {rel}: not one an intraday set holds")


def _check_stores(incoming: pathlib.Path, accepted: pathlib.Path) -> None:
    """``quick_check`` on each store and gamma piece that differs from the
    accepted copy's."""
    for top in (iset.DB_DIR, iset.GEX_DIR):
        for path in sorted((incoming / top).rglob("*.db")):
            rel = path.relative_to(incoming)
            if not iset.changed_since(path, accepted / rel):
                continue
            try:
                verdict = ic._quick_check(path)
            except sqlite3.Error as exc:
                verdict = str(exc)
            if verdict != "ok":
                raise Refused(f"quick_check of {rel.as_posix()}: {verdict}")


def _check_same_run(first: dict, fetched: dict | None, again: str | None) -> None:
    """Prod did not write while the set was copied. rsync sends ``STATE.json``
    early, so a set can hold newer files under an older one: prod's is asked for
    again. An unreadable fetched one is left to ``_check``."""
    try:
        second = json.loads(again or "")
    except ValueError:
        second = None
    runs = {_run_at(first), _run_at(second if isinstance(second, dict) else None)}
    if fetched is not None:
        runs.add(_run_at(fetched))
    if len(runs) > 1:
        raise ProdWrote("prod wrote during the pull")


def _check_pieces(incoming: pathlib.Path, state: dict) -> None:
    """Every gamma piece ``STATE.json`` names is there. A piece it does not name
    is fine, and a state with no list (gamma skipped) has nothing to compare."""
    gex = state.get("gex")
    named = gex.get("pieces") if isinstance(gex, dict) else None
    # The export writes a table keyed by piece name; a list of names reads the same.
    if named is not None and not (isinstance(named, (dict, list))
                                  and all(isinstance(n, str) for n in named)):
        raise Refused(f"{iset.STATE}'s gamma piece list is not a list of names")
    gone = sorted(n for n in named or () if not (incoming / iset.GEX_DIR / n).is_file())
    if gone:
        raise Refused(f"mixed set: {iset.STATE} names gamma pieces the set lacks: "
                      + ", ".join(gone[:5]))


def _commit(folder: pathlib.Path) -> str:
    try:
        return (folder / iset.GIT_HEAD).read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return ""


def _check_commit(incoming, seen: str, repo, run_cmd) -> None:
    """``GIT_HEAD`` is a commit on ``origin/main``, fetched now when it is new, so
    a takeover needs no network for the code. The checkout is not moved."""
    commit = _commit(incoming)
    if not ss.COMMIT_RE.fullmatch(commit):
        raise Refused(f"{iset.GIT_HEAD} is missing or not a commit id: {commit[:40]!r}")
    if commit == seen:
        return
    try:
        p = ss._git(run_cmd, repo, "fetch", "origin")
        if p.returncode != 0:
            raise Refused(f"git fetch failed: {(p.stderr or '').strip()[:200]}")
        p = ss._git(run_cmd, repo, "merge-base", "--is-ancestor", commit, "origin/main")
    except (OSError, subprocess.SubprocessError) as exc:
        raise Refused(f"git did not run: {exc}") from exc
    if p.returncode != 0:
        raise Refused(f"commit {commit[:12]} of {iset.GIT_HEAD} is not on origin/main")


def _check(incoming, root, base: str, repo, sync: dict, run_cmd,
           latest: dt.datetime) -> None:
    """Every check a fetched set passes, after ``_check_paths``, before it may
    replace one."""
    try:
        state = _parse_state((incoming / iset.STATE).read_text(encoding="utf-8"),
                             latest)
    except (OSError, UnicodeError) as exc:
        raise Refused(f"{iset.STATE} is missing from the set or unreadable") from exc
    try:
        named = (incoming / iset.BASE).read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        named = None
    if state["base"] != base or named != base:
        raise Refused(f"mixed set: asked for base {base}, fetched {iset.STATE} says "
                      f"{state['base']} and {iset.BASE} says {named}")
    _check_pieces(incoming, state)
    held = _held(root)
    accepted = root / base
    _check_stores(incoming, accepted)
    # A new base has no copy of its own yet: the newest one held stands in.
    prev = accepted if accepted.is_dir() else (root / held[-1] if held else None)
    short = ss.shrink_refusals(incoming / iset.DB_DIR,
                               None if prev is None else prev / iset.DB_DIR,
                               sync["shrink_stores"], sync["max_shrink_pct"])
    if short:
        raise Refused("the set shrank: " + "; ".join(short))
    _check_commit(incoming, _commit(root / held[-1]) if held else "", repo, run_cmd)


# --- one pull --------------------------------------------------------------------

def _pull(text: str, remote, root, repo, sync: dict, run_cmd,
          latest: dt.datetime) -> dict:
    """Fetch, check and accept the set ``text`` describes; returns its state."""
    state = _parse_state(text, latest)
    try:
        _check_newer(state, root)
    except Unchanged:
        for leftover in root.glob("*" + INCOMING):
            shutil.rmtree(leftover)
        raise
    base = state["base"]
    accepted, incoming = root / base, root / (base + INCOMING)
    root.mkdir(parents=True, exist_ok=True)
    for other in root.glob("*" + INCOMING):
        if other != incoming:
            shutil.rmtree(other)
    # On a new base the newest set there is stands in: rsync links what is the same
    # file and sends only the differences of what is not.
    held = _held(root)
    basis = accepted if accepted.is_dir() else (root / held[-1] if held else None)
    remote.fetch_intraday(incoming, basis)
    again = remote.intraday_state()
    try:
        _check_paths(incoming)
        _check_same_run(state, iset.read_state(incoming), again)
        _check(incoming, root, base, repo, sync, run_cmd, latest)
    except ProdWrote:
        raise                        # kept: every check runs again on the whole of it
    except Exception:
        # Refused for what it holds, or a check that broke: no basis for a later one.
        shutil.rmtree(incoming, ignore_errors=True)
        raise
    state = iset.read_state(incoming)
    old = root / (base + OLD)
    if accepted.is_dir():
        ic._rename(accepted, old)
    try:
        ic._rename(incoming, accepted)
    except OSError:
        if old.is_dir():
            ic._rename(old, accepted)
        raise
    shutil.rmtree(old, ignore_errors=True)
    return state


def _push(send, title: str, lines: list[str]) -> bool:
    """False when the send raised; an alert must not fail the pull."""
    try:
        if send is None:
            from shared.notify import system_alert
            system_alert.send(title, lines)
        else:
            send(title, lines)
    except Exception as exc:  # noqa: BLE001
        print(f"intraday pull: push not sent ({type(exc).__name__}: {exc})")
        return False
    return True


def _silence(block: dict, now: dt.datetime, answered: bool, settings: dict, send) -> None:
    """One push when prod has not answered for ``peer_silent_min`` inside the
    collection window, and one when it answers again. A standby that never
    accepted a set stays quiet: the feature ships off."""
    if answered:
        if block["silent_alerted"]:
            _push(send, "Prod answers again", ["The standby reached prod again."])
        block.update(unreachable_since=None, silent_alerted=False)
        return
    try:
        since = dt.datetime.fromisoformat(str(block["unreachable_since"]))
    except ValueError:
        since = now
    block["unreachable_since"] = since.isoformat(timespec="seconds")
    silent_min = (now - since).total_seconds() / 60
    if (block["accepted_state_at"] and not block["silent_alerted"]
            and silent_min > settings["peer_silent_min"]
            and mc.in_collection_window(now, eth_eligible=True)):
        block["silent_alerted"] = _push(
            send, "Prod has not answered",
            [f"The standby has not reached prod for {int(silent_min)} minutes.",
             "Nothing was started on the standby."])


def run(now: dt.datetime, *, identity, remote, home: pathlib.Path, repo: pathlib.Path,
        settings: dict, sync: dict, run_cmd=subprocess.run, send=None) -> dict:
    """One pull. Writes ``status.json``'s ``intraday`` block and returns it. While
    another pull or a takeover's apply holds the sets it does nothing, and the
    status on disk stays as it was."""
    home = pathlib.Path(home)
    with file_lock.locked(home / "standby" / LOCK) as held:
        if held:
            return _run(now, identity, remote, home, pathlib.Path(repo), settings,
                        sync, run_cmd, send)
    last = standby_status.read(home).get(KEY)
    return {"base": None, "accepted_state_at": None,
            **(last if isinstance(last, dict) else {}), "result": "busy",
            "reason": "the sets are in use; nothing was done"}


def _run(now, identity, remote, home, repo, settings, sync, run_cmd, send) -> dict:
    root = home / "standby" / KEY
    before = standby_status.read(home).get(KEY)
    block = {"accepted_state_at": None, "base": None, "mode": None,
             "unreachable_since": None, "silent_alerted": False, "sets_alerted": False,
             **(before if isinstance(before, dict) else {})}
    block.update(attempt_at=now.isoformat(timespec="seconds"), result="refused", reason="")
    answered = None                  # None: prod was not asked
    try:
        if ss._promoted(identity, home):
            raise Refused("this box has been promoted")
        if root.is_dir():
            _finish_swaps(root)
        text = remote.intraday_state()
        answered = True
        if text is None:
            block.update(result="idle", reason="prod publishes no intraday set")
        else:
            latest = now + dt.timedelta(minutes=settings["clock_skew_min"])
            state = _pull(text, remote, root, repo, sync, run_cmd, latest)
            block.update(result="accepted", accepted_state_at=state["run_at"],
                         base=state["base"], mode=state.get("mode"))
    except Unchanged:
        block["result"] = "unchanged"
    except (Refused, ss.FetchError) as exc:
        block["reason"] = str(exc)
    except ss.SyncError as exc:
        answered = False
        block.update(result="unreachable", reason=str(exc))
    except OSError as exc:           # this box's own disk
        block["reason"] = f"{type(exc).__name__}: {exc}"
    except Exception as exc:  # noqa: BLE001 - status.json is this tool's trace
        traceback.print_exc(file=sys.stdout)
        block["errors"] = block.get("errors", 0) + 1
        block["reason"] = f"{type(exc).__name__}: {exc}"

    if answered is not None:
        _silence(block, now, answered, settings, send)
    for name in _set_folders(root):
        if _stamp(name) is None:
            print(f"intraday pull: ignoring the folder {name}: its name is no date")
    block["sets"] = _held(root)
    if len(block["sets"]) <= settings["keep_sets"]:
        block["sets_alerted"] = False
    elif answered is not None:
        reason = (f"holding {len(block['sets'])} sets, more than the "
                  f"{settings['keep_sets']} of keep_sets; none is deleted")
        block["result"] = "refused"
        block["reason"] = "; ".join(filter(None, (reason, block["reason"])))
        if not block["sets_alerted"]:
            block["sets_alerted"] = _push(
                send, "The standby is holding too many intraday sets",
                [reason + ".", "The nightly sync has not restored them: check "
                               "~/standby/status.json."])
    standby_status.update(home, lambda s: s.update({KEY: block}))
    return block


def main() -> int:
    identity = standby_config.read_identity()
    if identity is None:
        print("no box identity; nothing to do")
        return 0
    home, sync = pathlib.Path.home(), standby_config.sync_settings()
    try:
        _name, entry = standby_config.peer(identity)
    except ValueError as exc:
        print(f"intraday pull: standby config unusable: {exc}")
        return 0
    block = run(dt.datetime.now(), identity=identity,
                remote=ss.RsyncRemote(entry["ssh"], home, sync["connect_timeout_sec"]),
                home=home, repo=repo_paths.REPO_ROOT,
                settings=standby_config.intraday_settings(), sync=sync)
    print(f"intraday pull: {block['result']} base={block['base'] or '-'} "
          f"accepted={block['accepted_state_at'] or '-'} {block['reason']}".rstrip())
    return 0


if __name__ == "__main__":
    sys.exit(main())
