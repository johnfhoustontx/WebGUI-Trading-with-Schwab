"""Rings the phone when the PC's x-poster watcher misses something, and notifies it of blog entries.

The watcher (``x-poster/src/watch.js`` on John's PC) opens X's post window for each new trade idea,
market report and blog entry, and checks in here once a minute. This module reads the same public
lists. An item that is followed by a check-in is the watcher's; one with no check-in for ``GRACE_S``
becomes a follow-up due at once, which the ringer sends to the phone and the PC shows as a card.

A new blog entry is also sent to the phone as a notification, watcher or not. Trade ideas and market
reports already are, by ``cos_hub.watcher``, so they are not sent from here.

No check-in is expected until the first one, nor after ``DELETE`` (the watcher was uninstalled).
Installed by ``x-poster/cos-hub/install.py``; titles are never logged.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from fastapi import Depends, FastAPI, HTTPException, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, constr

log = logging.getLogger("cos_hub.xwatch")

SITE = "https://neuralstrike.co"
CHECK_EVERY_S = 60
GRACE_S = 300          # an item with no check-in for this long after it is an alert
REPEAT_S = 3600        # while the watcher stays down, at most one alert in this long
DUE_IN_S = 20          # a follow-up made after its due never rings, so it is due just ahead
BLOG_TTL_S = 86400
_KEEP = 1000
_REPORTS = 20


def _get(path: str) -> str:
    with urllib.request.urlopen(f"{SITE}/{path}", timeout=20) as r:  # noqa: S310 - a fixed https address
        return r.read(5_000_000).decode("utf-8")


def _ideas(get) -> dict[str, str]:
    return {i["full"]: f"trade idea {i['symbol']} {i.get('label', '')}".strip()
            for d in json.loads(get("ideas.json"))["days"] for i in d["ideas"]}


def _reports(get) -> dict[str, str]:
    out = {}
    for line in get("r/sitemap.txt").split()[:_REPORTS]:
        page = line.rstrip("/").rsplit("/", 1)[-1]           # 2026-12-24-4-midday
        out[f"r/{page}"] = f"market report ({page.split('-', 4)[-1].replace('_', ' ')})"
    return out


def _blog(get) -> dict[str, str]:
    return {f"blog/{e['slug']}": f"blog entry {e['title']}" for e in json.loads(get("blog.json"))["entries"]}


LISTS = {"idea": _ideas, "report": _reports, "blog": _blog}


class XWatch:
    def __init__(self, path: Path, add_followup: Callable[[str, datetime], object],
                 now: Callable[[], datetime], get: Callable[[str], str] = _get,
                 notify: Callable[..., object] | None = None) -> None:
        self._path = Path(path)
        self._add = add_followup
        self._now = now
        self._get = get
        self._notify = notify
        self._lock = threading.Lock()
        self._failing: set[str] = set()
        self._alerted_at: datetime | None = None
        try:
            s = json.loads(self._path.read_text(encoding="utf-8"))
            self._armed = s["armed"] is True
            self._kinds = set(s["kinds"])
            self._seen = dict.fromkeys(s["seen"])
            self._waiting = {k: (label, datetime.fromisoformat(at)) for k, (label, at) in s["waiting"].items()}
        except (OSError, ValueError, KeyError, TypeError):   # the first run, or a damaged file
            self._armed, self._kinds, self._seen, self._waiting = False, set(), {}, {}

    def _save(self) -> None:
        self._seen = dict.fromkeys(list(self._seen)[-_KEEP:])
        tmp = self._path.with_name(self._path.name + ".tmp")
        tmp.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps({
            "armed": self._armed, "kinds": sorted(self._kinds), "seen": list(self._seen),
            "waiting": {k: [label, at.isoformat()] for k, (label, at) in self._waiting.items()}}), encoding="utf-8")
        os.replace(tmp, self._path)

    def _ring(self, text: str) -> None:
        self._add(text, self._now() + timedelta(seconds=DUE_IN_S))

    def _tell_blog(self, key: str, label: str) -> None:
        # Sent as a "report": the phone app knows a fixed list of types, and this one has an Open button.
        try:
            self._notify("report", {
                "v": "1", "type": "report", "alert_id": key, "title": "New blog entry",
                "body": label.removeprefix("blog entry "), "detail": "", "at": self._now().isoformat(),
                "url": f"{SITE}/{key}/"}, ttl_s=BLOG_TTL_S)
        except Exception as e:  # noqa: BLE001 - a failed push must not cost the watcher check
            log.warning("could not push %s (%s)", key, type(e).__name__)

    def beat(self, problem: str | None = None) -> None:
        with self._lock:
            changed = bool(self._waiting) or not self._armed
            self._armed, self._waiting, self._alerted_at = True, {}, None
            if changed:
                self._save()
        if problem:
            self._ring(f"X watcher: {problem}")

    def off(self) -> None:
        with self._lock:
            self._armed, self._waiting = False, {}
            self._save()

    def check(self) -> None:
        found: dict[str, dict[str, str]] = {}
        for kind, read in LISTS.items():
            try:
                found[kind] = read(self._get)
                self._failing.discard(kind)
            except Exception as e:  # noqa: BLE001 - one list must not cost the others
                if kind not in self._failing:
                    log.warning("could not read the site's %s list (%s)", kind, type(e).__name__)
                self._failing.add(kind)
        blogs = self._sort(found)
        if self._notify:
            for key, label in blogs:          # outside the lock: a send can take seconds
                self._tell_blog(key, label)

    def _sort(self, found: dict[str, dict[str, str]]) -> list[tuple[str, str]]:
        """Learns what is new, rings for what the watcher missed, and returns the new blog entries."""
        now = self._now()
        blogs: list[tuple[str, str]] = []
        with self._lock:
            changed = False
            for kind, items in found.items():
                first = kind not in self._kinds      # the first look only learns what is there
                self._kinds.add(kind)
                for key, label in items.items():
                    if key in self._seen:
                        continue
                    self._seen[key] = None
                    if kind == "blog" and not first:
                        blogs.append((key, label))
                    if self._armed and not first:
                        self._waiting[key] = (label, now)
                    changed = True
                changed = changed or first
            if changed:
                self._save()
            due = {k: label for k, (label, at) in self._waiting.items() if (now - at).total_seconds() >= GRACE_S}
            if not due or (self._alerted_at and (now - self._alerted_at).total_seconds() < REPEAT_S):
                return blogs
            self._ring("X watcher is not running on the PC. Not opened: " + "; ".join(due.values())
                       + ". Post from Social Cards, or start the watcher.")
            self._alerted_at = now
            for key in due:
                del self._waiting[key]
            self._save()
            log.info("watcher down: alerted for %d item(s)", len(due))
        return blogs

    def run(self, stop: threading.Event) -> None:
        while not stop.is_set():
            try:
                self.check()
            except Exception as e:  # noqa: BLE001 - keep looping
                log.warning("x watch round failed: %s", type(e).__name__)
            stop.wait(CHECK_EVERY_S)


class BeatIn(BaseModel):
    problem: constr(max_length=300) | None = None


def routes(app: FastAPI, devices, watch: XWatch) -> FastAPI:
    bearer = HTTPBearer(auto_error=False)

    def device(creds: HTTPAuthorizationCredentials | None = Depends(bearer)) -> None:
        if not (creds and creds.credentials and devices.verify(creds.credentials)):
            raise HTTPException(401, "unauthorized", headers={"WWW-Authenticate": "Bearer"})

    @app.post("/v1/x-watcher", status_code=204, dependencies=[Depends(device)])
    def beat(body: BeatIn) -> Response:
        watch.beat(body.problem)
        return Response(status_code=204)

    @app.delete("/v1/x-watcher", status_code=204, dependencies=[Depends(device)])
    def off() -> Response:
        watch.off()
        return Response(status_code=204)

    return app


def attach(app: FastAPI, services, data_dir: Path) -> FastAPI:
    """The hub's app with the check-in route, and the site check running on a daemon thread."""
    watch = XWatch(Path(data_dir) / "xwatch.json", services.followups.add, services.now,
                    notify=services.notifier.notify if services.notifier else None)
    threading.Thread(target=watch.run, args=(threading.Event(),), name="x-watch", daemon=True).start()
    return routes(app, services.devices, watch)
