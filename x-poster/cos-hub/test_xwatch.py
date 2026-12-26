import json
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from cos.clock import CT
from cos.followups import FollowUpStore, rings
from cos_hub.db import Database
from cos_hub.devices import Devices
from cos_hub.followups import HubFollowUps
from cos_hub.xwatch import XWatch, routes


class Rig:
    def __init__(self, tmp_path):
        self.t = datetime(2026, 12, 28, 9, 0, tzinfo=CT)
        self.site = {"ideas.json": {"days": [{"ideas": []}]}, "blog.json": {"entries": []}, "r/sitemap.txt": ""}
        self.down = set()
        self.path = tmp_path / "xwatch.json"
        self.db = Database(tmp_path / "h.db")
        self.store = HubFollowUps(FollowUpStore(tmp_path / "f.json", self.now), self.db)
        self.pushed = []
        self.w = self.start()

    def now(self):
        return self.t

    def get(self, path):
        if path in self.down:
            raise OSError("down")
        v = self.site[path]
        return v if isinstance(v, str) else json.dumps(v)

    def start(self):
        return XWatch(self.path, self.store.add, self.now, self.get, self.push)

    def push(self, type, data, *, ttl_s):
        self.pushed.append((type, data))

    def idea(self, n, symbol="SPY"):
        self.site["ideas.json"]["days"][0]["ideas"].insert(
            0, {"full": f"ideas/2026-12-28/{n}-{symbol}.png", "symbol": symbol, "label": "Iron Condor"})

    def later(self, minutes, beat=False):
        for _ in range(minutes):
            self.t += timedelta(minutes=1)
            if beat:
                self.w.beat()
            self.w.check()

    def rung(self):
        return [f.text for f in self.store.upcoming()]


@pytest.fixture
def rig(tmp_path):
    return Rig(tmp_path)


def test_an_item_with_no_check_in_after_it_rings_once(rig):
    rig.w.beat()
    rig.w.check()
    rig.t += timedelta(minutes=1)
    rig.w.beat()               # the last sign of life, just before the item
    rig.idea("0910")
    rig.w.check()
    rig.later(4)
    assert rig.rung() == []
    rig.later(1)
    (text,) = rig.rung()
    assert "not running" in text and "trade idea SPY Iron Condor" in text
    (f,) = rig.store.upcoming()
    assert rings(f) and f.due > rig.t
    rig.later(30)
    assert len(rig.rung()) == 1


def test_a_running_watcher_never_rings(rig):
    rig.w.beat()
    rig.w.check()
    rig.idea("0910")
    rig.later(30, beat=True)
    assert rig.rung() == []


def test_nothing_rings_before_the_first_check_in_or_after_off(rig):
    rig.w.check()
    rig.idea("0910")
    rig.later(10)
    rig.w.beat()
    rig.w.off()
    rig.idea("0940")
    rig.later(10)
    assert rig.rung() == []


def test_while_it_stays_down_the_rest_are_gathered_hourly(rig):
    rig.w.beat()
    rig.w.check()
    rig.idea("0910", "AAA")
    rig.later(6)
    rig.idea("0940", "BBB")
    rig.site["r/sitemap.txt"] = "https://neuralstrike.co/r/2026-12-28-3-first_hour/\n"
    rig.site["blog.json"]["entries"].append({"slug": "a", "title": "A Title"})
    rig.later(50)
    assert len(rig.rung()) == 1
    rig.later(15)
    second = [t for t in rig.rung() if "AAA" not in t]
    assert len(second) == 1
    assert "BBB" in second[0] and "market report (first hour)" in second[0] and "blog entry A Title" in second[0]


def test_a_new_outage_rings_again_at_once(rig):
    rig.w.beat()
    rig.w.check()
    rig.idea("0910", "AAA")
    rig.later(6)
    rig.later(2, beat=True)
    rig.idea("0940", "BBB")
    rig.later(6)
    assert len(rig.rung()) == 2


def test_a_hub_restart_keeps_what_is_waiting(rig):
    rig.w.beat()
    rig.w.check()
    rig.idea("0910")
    rig.later(3)
    rig.w = rig.start()
    rig.later(3)
    assert len(rig.rung()) == 1


def test_a_list_that_cannot_be_read_costs_only_itself_and_is_learned_later(rig):
    rig.down = {"blog.json"}
    rig.site["blog.json"]["entries"].append({"slug": "old", "title": "Old"})
    rig.w.beat()
    rig.w.check()
    rig.down = set()
    rig.idea("0910")
    rig.later(7)
    (text,) = rig.rung()
    assert "Old" not in text


def test_a_new_blog_entry_is_notified_once_watcher_or_not(rig):
    rig.site["blog.json"]["entries"].append({"slug": "old", "title": "Old"})
    rig.w.check()                       # the first look only learns
    rig.site["blog.json"]["entries"].append({"slug": "new-one", "title": "New One"})
    rig.idea("0910")                    # ideas and reports are the hub's own alerts, not sent again
    rig.site["r/sitemap.txt"] = "https://neuralstrike.co/r/2026-12-28-3-first_hour/"
    rig.later(3)
    rig.w = rig.start()
    rig.later(3)
    ((type_, data),) = rig.pushed
    assert type_ == data["type"] == "report" and data["title"] == "New blog entry"
    assert data["body"] == "New One" and data["url"] == "https://neuralstrike.co/blog/new-one/"
    assert all(isinstance(v, str) for v in data.values())
    assert rig.rung() == []


def test_a_push_that_fails_does_not_stop_the_check(rig):
    def broken(*a, **k):
        raise RuntimeError("no")
    rig.push = broken
    rig.w = rig.start()
    rig.w.beat()
    rig.w.check()
    rig.site["blog.json"]["entries"].append({"slug": "a", "title": "A"})
    rig.later(7)
    assert len(rig.rung()) == 1


def test_a_problem_the_watcher_reports_rings(rig):
    rig.w.beat("idea:x was not opened: locked")
    assert rig.rung() == ["X watcher: idea:x was not opened: locked"]


def test_the_route_needs_a_device_token(rig):
    devices = Devices(rig.db, rig.now)
    token = devices.add("x-poster", "phone")
    client = TestClient(routes(FastAPI(), devices, rig.w))
    assert client.post("/v1/x-watcher", json={}).status_code == 401
    assert client.delete("/v1/x-watcher", headers={"Authorization": "Bearer no"}).status_code == 401
    good = {"Authorization": f"Bearer {token}"}
    assert client.post("/v1/x-watcher", json={"problem": None}, headers=good).status_code == 204
    assert client.post("/v1/x-watcher", json={"problem": "x" * 301}, headers=good).status_code == 422
    assert client.delete("/v1/x-watcher", headers=good).status_code == 204
