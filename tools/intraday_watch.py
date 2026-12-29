#!/usr/bin/env python
"""Prod's in-session watch of the intraday copy: is this server still making it,
does the standby still take it, and is the Drive copy still going up?

The pull sends nothing when it keeps refusing, so this is the only alarm for
that. The standby is judged by the AGE of the set it last accepted, never by one
refusal: a pull that lands while prod is writing is refused, and that is normal.
One push when a problem first appears, one when everything is healthy again.
Outside the gamma collection window nothing is stale and nothing is pushed.
Design: docs/plans/2026-12-29-intraday-copy-design.md, section 7.

    .venv/bin/python tools/intraday_watch.py

What it found goes to ``cache:system:intraday_copy`` for the Status page. That
key is readable by the PUBLIC site's process, so it holds no path, host name or
address: the standby's own words go only into the push.

Exit codes:
  0  it ran, whatever it found (mode off, market closed, no answer from the
     standby included)
  1  the watch itself failed: the trace is printed, the view says so, and the
     failed unit sends the usual push
"""
from __future__ import annotations

import datetime as dt
import json
import os
import pathlib
import re
import sys
import traceback
from dataclasses import dataclass

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from shared import market_calendar as mc  # noqa: E402
from shared import standby_config  # noqa: E402
from tools import intraday_offsite  # noqa: E402
from tools import intraday_set as iset  # noqa: E402
from tools import standby_watch  # noqa: E402

VIEW_KEY = "cache:system:intraday_copy"
STATE_NAME = "intraday.watch.json"      # beside the set, never inside it
TITLE = "The intraday copy is behind"
CAUGHT_UP = "The intraday copy has caught up"

SILENT = "standby did not answer"
FAILED = "the check itself failed"
# One failed ssh is not news: this many runs in a row before it is pushed.
SILENT_RUNS = 2
# A reading is good for this many of the watch's intervals (one run missed).
FRESH_INTERVALS = 2
UNREADABLE = "standby status unreadable"

RESULTS = ("accepted", "unchanged", "idle", "refused", "unreachable", "busy")

# How the standby's refusal reads in the public view: fixed words chosen by how
# tools/intraday_pull.py's sentence starts, never the sentence itself.
_REASONS = (
    ("prod wrote during the pull", "this server was writing during the pull"),
    ("mixed set", "the set held parts of two runs"),
    ("the set shrank", "a store shrank"),
    ("the set's base", "the set was older than the one held"),
    ("the set's run_at", "the set was older than the one held"),
    ("quick_check", "a store failed its check"),
    ("refused path", "the set held a file that is not allowed"),
    ("symlink", "the set held a file that is not allowed"),
    ("not a regular file", "the set held a file that is not allowed"),
    ("a folder of the set", "a folder of the set could not be read"),
    ("state.json", "the set's state file was not usable"),
    ("git", "its code version could not be checked"),
    ("commit", "its code version could not be checked"),
    ("this box has been promoted", "the standby has been promoted"),
    ("holding ", "it is holding too many sets"),
)


@dataclass(frozen=True)
class Finding:
    """One problem. ``key`` is what makes it the same problem on the next run;
    ``text`` goes into the push and ``public`` into the view."""
    key: str
    text: str
    public: str


def _finding(key: str, text: str, public: str | None = None) -> Finding:
    return Finding(key, text, text if public is None else public)


# --- reading ---------------------------------------------------------------------

def _when(raw) -> dt.datetime | None:
    """A naive Central time written as ISO text, else None."""
    try:
        when = dt.datetime.fromisoformat(raw) if isinstance(raw, str) else None
    except ValueError:
        return None
    return None if when is None or when.tzinfo else when


def _clock(when: dt.datetime, now: dt.datetime) -> str:
    return when.strftime("%H:%M" if when.date() == now.date() else "%a %H:%M")


def _age_min(when: dt.datetime | None, now: dt.datetime) -> int | None:
    return None if when is None else max(0, int((now - when).total_seconds() // 60))


def _stale(when: dt.datetime, now: dt.datetime, limit_min: int) -> bool:
    return (now - when).total_seconds() > limit_min * 60


def _read_json(path: pathlib.Path) -> dict:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _pull_block(status_text: str) -> dict | None:
    """``status.json``'s ``intraday`` block: ``{}`` when the standby has never
    pulled, None when the file or the block cannot be read."""
    try:
        status = json.loads(status_text)
    except ValueError:
        return None
    if not isinstance(status, dict):
        return None
    block = status.get("intraday", {})
    if not isinstance(block, dict):
        return None
    accepted = block.get("accepted_state_at")
    if accepted is not None and _when(accepted) is None:
        return None
    return block


# --- judging, all pure -----------------------------------------------------------

def _public_reason(reason: str) -> str:
    low = reason.lower()
    return next((words for start, words in _REASONS if low.startswith(start)),
                "for a reason recorded on the standby")


def _standby_finding(status_text, now, stale_min, judge_age) -> Finding | None:
    if status_text is None:
        return _finding("standby_silent", SILENT)
    block = _pull_block(status_text)
    if block is None:
        return _finding("standby_unreadable", UNREADABLE)
    accepted = _when(block.get("accepted_state_at"))
    if not judge_age or (accepted is not None
                         and not _stale(accepted, now, stale_min)):
        return None
    reason = block.get("reason")
    if block.get("result") == "refused" and isinstance(reason, str) and reason:
        lead = "the standby refused the copy: "
        return _finding("standby_behind", lead + reason,
                        lead + _public_reason(reason))
    if accepted is None:
        return _finding("standby_behind",
                        "the standby has not accepted any copy yet")
    return _finding("standby_behind",
                    f"the standby has not pulled since {_clock(accepted, now)}")


def assess(status_text: str | None, now: dt.datetime, stale_min: int, *,
           judge_age: bool = True) -> str | None:
    """The standby's half: None when healthy, else the one-line reason."""
    found = _standby_finding(status_text, now, stale_min, judge_age)
    return None if found is None else found.text


def assess_prod(state: dict, now: dt.datetime, settings: dict) -> list[Finding]:
    """This server's own run, from its ``STATE.json`` (``{}`` when unreadable)."""
    made = _when(state.get("run_at"))
    if made is None:
        return [_finding("prod_no_copy", "this server has no intraday copy")]
    found = []
    if _stale(made, now, settings["stale_min"]):
        found.append(_finding("prod_no_copy", "this server has not made a copy "
                                              f"since {_clock(made, now)}"))
    limit = settings["max_consecutive_skips"]
    stores, gex = state.get("stores"), state.get("gex")
    entries = list(stores.values()) if isinstance(stores, dict) else []
    entries.append(gex)
    skipped = sum(1 for e in entries if isinstance(e, dict)
                  and isinstance(e.get("skips"), int) and e["skips"] >= limit)
    if skipped:
        many = "store has" if skipped == 1 else "stores have"
        found.append(_finding("prod_stores", f"{skipped} {many} not been copied "
                                             f"for {limit} runs or more"))
    tables = sorted({str(name) for key in ("missing_tables", "unnamed_tables")
                     for name in (gex.get(key) or [] if isinstance(gex, dict) else [])
                     if re.fullmatch(r"\w+", str(name))})
    if tables:
        found.append(_finding("prod_tables",
                              f"the gamma copy is not whole: {', '.join(tables)}"))
    refused = state.get("refused")
    if isinstance(refused, int) and refused > 0:
        many = "path was" if refused == 1 else "paths were"
        found.append(_finding("prod_paths", f"{refused} {many} refused and left "
                                            "out of the copy"))
    return found


def assess_offsite(record: dict, now: dt.datetime, settings: dict,
                   on_since: dt.datetime | None = None) -> list[Finding]:
    """The Drive copy, from ``intraday.offsite.json``. Late is the interval plus
    ``stale_min``. ``measure`` uploads nothing, so there it is the run itself
    that is judged. With no upload ever, the age counts from ``on_since``, the
    first run that saw the mode ``on``."""
    every = settings["offsite_every_min"]
    if not every:
        return []
    limit = every + settings["stale_min"]
    ran, uploaded = _when(record.get("at")), _when(record.get("uploaded_at"))
    ran_lately = ran is not None and not _stale(ran, now, limit)
    if settings["mode"] == "measure":
        if ran_lately and record.get("result") != "failed":
            return []
        return [_finding("offsite", "the Drive copy could not be measured")]
    if uploaded is not None and not _stale(uploaded, now, limit):
        return []
    if uploaded is None:
        if on_since is not None and not _stale(on_since, now, limit):
            return []       # the first upload has not come round
        return [_finding("offsite", "no Drive copy has been uploaded")]
    return [_finding("offsite", "the Drive copy was last uploaded at "
                                f"{_clock(uploaded, now)}")]


# --- the view --------------------------------------------------------------------

def _view(mode: str, now: dt.datetime, settings: dict, **values) -> dict:
    view = {"mode": mode, "state": "off", "summary": "off", "market_closed": False,
            "checked_at": now.isoformat(timespec="seconds"),
            "fresh_for_min": FRESH_INTERVALS * settings["watch_every_min"],
            "last_run": None,
            "run_seconds": None, "run_age_min": None, "standby_accepted": None,
            "standby_age_min": None, "standby_result": None, "offsite_at": None,
            "offsite_age_min": None, "offsite_mb": None, "problem": None}
    view.update(values)
    return view


def _summary(view: dict, now: dt.datetime, settings: dict) -> str:
    def at(key):
        when = _when(view[key])
        return None if when is None else _clock(when, now)

    made, held, drive = at("last_run"), at("standby_accepted"), at("offsite_at")
    if not settings["offsite_every_min"]:
        third = "no Drive copy"
    elif drive is None:
        third = "no Drive upload yet"
    else:
        third = ("Drive size measured " if view["mode"] == "measure"
                 else "Drive ") + drive
    parts = [f"last copy {made}" if made else "no copy yet",
             f"standby has it to {held}" if held else "standby has none",
             third]
    if view["market_closed"]:
        parts.append("market closed")
    return ", ".join(parts)


def _build_view(now, settings, *, state, record, block, held, market_closed,
                found) -> dict:
    mode = settings["mode"]
    made = _when(state.get("run_at"))
    accepted = _when(block.get("accepted_state_at")) or _when(held)
    drive = _when(record.get("at" if mode == "measure" else "uploaded_at"))
    size, seconds = record.get("bytes"), state.get("run_seconds")
    result = block.get("result")

    def iso(when):
        return None if when is None else when.isoformat(timespec="seconds")

    bad = "warning" if mode == "measure" else "problem"
    view = _view(
        mode, now, settings, state=bad if found else "ok",
        market_closed=market_closed,
        last_run=iso(made), run_age_min=_age_min(made, now),
        run_seconds=seconds if isinstance(seconds, (int, float)) else None,
        standby_accepted=iso(accepted), standby_age_min=_age_min(accepted, now),
        standby_result=result if result in RESULTS else None,
        offsite_at=iso(drive), offsite_age_min=_age_min(drive, now),
        offsite_mb=(round(size / intraday_offsite.MB)
                    if isinstance(size, int) else None),
        problem="; ".join(f.public for f in found) or None)
    view["summary"] = _summary(view, now, settings)
    return view


# --- the run ---------------------------------------------------------------------

def _write_state(path: pathlib.Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + iset.PARTIAL)
    partial.write_text(json.dumps(state) + "\n", encoding="utf-8", newline="\n")
    os.replace(partial, path)


def _push(send, title: str, lines: list[str]) -> bool:
    """True when something was sent; a failed alert is printed, and tried again
    on the next run."""
    try:
        sent = send(title, lines)
    except Exception as exc:  # noqa: BLE001 - the view must still be written
        print(f"intraday watch: alert not sent ({type(exc).__name__}: {exc})")
        return False
    print(f"intraday watch: alert {'sent' if sent else 'not sent'}: {title}")
    return bool(sent)


def _alert(send, found: list[Finding], alerted: set, *,
           unsure: bool = False) -> set:
    """Push what is new, and one "caught up" when nothing is left; returns the
    problems the operator has now been told about.

    ``unsure``: the standby has missed too few runs to say so. Its miss is not
    pushed, and nothing already told about the standby counts as cleared."""
    held = set()
    if unsure:
        found = [f for f in found if f.key != "standby_silent"]
        held = {k for k in alerted if k.startswith("standby_")}
    keys = {f.key for f in found} | held
    if keys - alerted:
        lines = [f.text for f in found]
        lines.append("A takeover would use an older copy until this is fixed.")
        return keys if _push(send, TITLE, lines) else alerted & keys
    if not keys and alerted:
        done = _push(send, CAUGHT_UP, ["This server, the standby and the Drive "
                                       "copy are all up to date."])
        return set() if done else alerted
    return alerted & keys


def run(now: dt.datetime, *, identity, settings: dict, fetch, send,
        state_path: pathlib.Path, backups: pathlib.Path, publish) -> str | None:
    """One check; returns the problem sentence, or None. ``fetch()`` is the
    standby's status text (or None), ``send(title, lines)`` the push and
    ``publish(view)`` the Status page's view."""
    if identity is None or identity.role != "prod":
        return None
    mode = settings["mode"]
    if mode not in ("measure", "on"):
        state_path.unlink(missing_ok=True)      # a later problem is a new one
        publish(_view(mode, now, settings))
        return None
    backups = pathlib.Path(backups)
    in_window = mc.in_collection_window(now, eth_eligible=True)
    state = _read_json(backups / iset.DIR / iset.STATE)
    record = _read_json(backups / intraday_offsite.RECORD)
    memory = _read_json(state_path)
    text = fetch()
    block = (_pull_block(text) if text is not None else None) or {}
    on_since = None
    if mode == "on":
        on_since = _when(memory.get("on_since")) or now
    silent = memory.get("silent_runs")
    silent = silent if isinstance(silent, int) else 0
    silent = silent + 1 if in_window and text is None else 0

    found = []
    if in_window:
        found = assess_prod(state, now, settings)
        found += assess_offsite(record, now, settings, on_since)
        theirs = _standby_finding(text, now, settings["stale_min"], True)
        if theirs is not None:
            found.append(theirs)

    alerted = {k for k in memory.get("alerted") or [] if isinstance(k, str)}
    if mode != "on":
        alerted = set()
    elif in_window:
        alerted = _alert(send, found, alerted,
                         unsure=0 < silent < SILENT_RUNS)

    view = _build_view(now, settings, state=state, record=record, block=block,
                       held=memory.get("standby_accepted"),
                       market_closed=not in_window, found=found)
    _write_state(state_path, {
        "alerted": sorted(alerted), "silent_runs": silent,
        "on_since": on_since and on_since.isoformat(timespec="seconds"),
        "standby_accepted": view["standby_accepted"]})
    publish(view)
    return "; ".join(f.text for f in found) or None


def _publish(view: dict) -> None:
    from shared.bus import Bus
    Bus().cache_set(VIEW_KEY, view)


def _publish_failure(settings: dict | None, identity) -> None:
    """Say on the Status page that the check failed, if that can still be done."""
    if identity is not None and identity.role != "prod":
        return
    try:
        settings = settings or standby_config.intraday_settings()
        mode = settings["mode"] if settings["mode"] != "off" else "on"
        _publish(_view(mode, dt.datetime.now(), settings, state="problem",
                       summary="no reading", problem=FAILED))
    except Exception:  # noqa: BLE001 - the exit code still says it failed
        print(f"intraday watch: view not written\n{traceback.format_exc()}")


def main() -> int:
    identity = settings = None
    try:
        identity = standby_config.read_identity()
        backups = pathlib.Path.home() / "backups"

        def fetch():
            try:
                _name, entry = standby_config.peer(identity)
            except ValueError as exc:
                print(f"intraday watch: standby config unusable ({exc})")
                return None
            targets = [t for t in entry.get("ssh") or [] if isinstance(t, str) and t]
            return standby_watch.fetch_status(
                targets, standby_config.sync_settings()["connect_timeout_sec"])

        from shared.notify import system_alert
        settings = standby_config.intraday_settings()
        problem = run(dt.datetime.now(), identity=identity,
                      settings=settings, fetch=fetch,
                      send=system_alert.send, state_path=backups / STATE_NAME,
                      backups=backups, publish=_publish)
        print(f"intraday watch: {problem or 'nothing to report'}")
    except Exception:  # noqa: BLE001 - the trace and the exit code are the record
        print(f"intraday watch: failed\n{traceback.format_exc()}")
        _publish_failure(settings, identity)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
