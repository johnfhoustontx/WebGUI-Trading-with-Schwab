"""Prod's in-session watch of the intraday copy (``tools/intraday_watch.py``)."""
from __future__ import annotations

import datetime as dt
import json
import types

import pytest

from shared.standby_config import Identity
from tools import intraday_watch as iw

PROD = Identity("vps2", "prod", False)
STANDBY = Identity("vps3", "standby", False)
NOW = dt.datetime(2026, 8, 18, 11, 0)          # a Tuesday, mid session
CLOSED = dt.datetime(2026, 8, 18, 18, 0)


def _at(minutes_ago, now=NOW):
    return (now - dt.timedelta(minutes=minutes_ago)).isoformat(timespec="seconds")


def _status(accepted_min=2, result="accepted", reason="", now=NOW):
    return json.dumps({"intraday": {
        "result": result, "reason": reason,
        "accepted_state_at": None if accepted_min is None else _at(accepted_min, now),
        "sets": ["x"]}})


def _settings(**over):
    return {"mode": "on", "stale_min": 20, "max_consecutive_skips": 3,
            "offsite_every_min": 60, "watch_every_min": 15, **over}


def _prod_files(backups, *, run_min=3, offsite_min=30, now=NOW, state=None,
                record=None):
    (backups / "intraday").mkdir(parents=True, exist_ok=True)
    full = {"run_at": _at(run_min, now), "run_seconds": 4.2, "stores": {},
            "gex": {"skips": 0, "unnamed_tables": [], "missing_tables": []},
            "refused": 0, "failures": []}
    full.update(state or {})
    (backups / "intraday" / "STATE.json").write_text(json.dumps(full), encoding="utf-8")
    rec = {"at": _at(offsite_min, now), "result": "uploaded",
           "uploaded_at": _at(offsite_min, now), "bytes": 500 * 1024 * 1024}
    rec.update(record or {})
    (backups / "intraday.offsite.json").write_text(json.dumps(rec), encoding="utf-8")


class Box:
    """One prod box: its backups folder, a fake standby, push and bus."""

    def __init__(self, tmp_path):
        self.backups = tmp_path / "backups"
        self.state = self.backups / iw.STATE_NAME
        self.text = _status()
        self.sent, self.views, self.fetched = [], [], 0
        self.delivers = True
        _prod_files(self.backups)

    def fetch(self):
        self.fetched += 1
        return self.text

    def send(self, title, lines):
        self.sent.append((title, list(lines)))
        return ["telegram"] if self.delivers else []

    def run(self, now=NOW, identity=PROD, **over):
        return iw.run(now, identity=identity, settings=_settings(**over),
                      fetch=self.fetch, send=self.send, state_path=self.state,
                      backups=self.backups, publish=self.views.append)

    @property
    def view(self):
        return self.views[-1]


@pytest.fixture
def box(tmp_path):
    return Box(tmp_path)


# --- assess ----------------------------------------------------------------------

def test_assess_healthy():
    assert iw.assess(_status(2), NOW, 20) is None


def test_assess_did_not_answer():
    assert iw.assess(None, NOW, 20) == "standby did not answer"


@pytest.mark.parametrize("text", [
    "nonsense", "[]", "{\"intraday\": 4}",
    json.dumps({"intraday": {"accepted_state_at": "yesterday"}}),
])
def test_assess_unreadable(text):
    assert iw.assess(text, NOW, 20) == "standby status unreadable"


def test_assess_behind():
    assert iw.assess(_status(45, result="unchanged"), NOW, 20) == (
        "the standby has not pulled since 10:15")


def test_assess_behind_says_the_last_refusal():
    text = _status(45, result="refused", reason="the set shrank: x")
    assert iw.assess(text, NOW, 20) == (
        "the standby refused the copy: the set shrank: x")


def test_assess_one_refusal_with_a_fresh_set_is_healthy():
    text = _status(5, result="refused", reason="prod wrote during the pull")
    assert iw.assess(text, NOW, 20) is None


def test_assess_never_accepted():
    text = json.dumps({"result": "ok"})
    assert iw.assess(text, NOW, 20) == "the standby has not accepted any copy yet"


def test_assess_age_not_judged():
    assert iw.assess(_status(900), NOW, 20, judge_age=False) is None


# --- the alerts ------------------------------------------------------------------

def test_healthy_publishes_and_sends_nothing(box):
    assert box.run() is None
    assert box.sent == []
    assert box.view == {
        "mode": "on", "state": "ok", "fresh_for_min": 30,
        "summary": "last copy 10:57, standby has it to 10:58, Drive 10:30",
        "market_closed": False, "checked_at": NOW.isoformat(timespec="seconds"),
        "last_run": _at(3), "run_seconds": 4.2, "run_age_min": 3,
        "standby_accepted": _at(2), "standby_age_min": 2,
        "standby_result": "accepted", "offsite_at": _at(30),
        "offsite_age_min": 30, "offsite_mb": 500, "problem": None}


def test_alert_once_then_silence_then_recovery_once(box):
    box.text = _status(45, result="unchanged")
    assert box.run() == "the standby has not pulled since 10:15"
    assert [t for t, _ in box.sent] == ["The intraday copy is behind"]
    assert box.view["state"] == "problem"
    box.run()
    box.text = _status(50, result="unchanged")      # same problem, other words
    box.run()
    assert len(box.sent) == 1
    box.text = _status(1)
    box.run()
    box.run()
    assert [t for t, _ in box.sent][1:] == ["The intraday copy has caught up"]


def test_a_problem_that_comes_back_is_sent_again(box):
    for text in (None, None, _status(1), None, None):
        box.text = text
        box.run()
    assert [t for t, _ in box.sent] == [iw.TITLE, iw.CAUGHT_UP, iw.TITLE]


def test_a_new_problem_beside_an_old_one_is_sent(box):
    box.text = None
    box.run()
    box.run()
    _prod_files(box.backups, state={"refused": 2})
    box.run()
    assert len(box.sent) == 2
    assert any("2 paths were refused" in line for line in box.sent[1][1])


def test_a_push_that_did_not_go_is_tried_again(box):
    box.text, box.delivers = None, False
    box.run()
    box.run()
    box.delivers = True
    box.run()
    box.run()
    assert len(box.sent) == 2


def test_a_push_that_raises_does_not_stop_the_view(box):
    def boom(title, lines):
        raise RuntimeError("no")
    box.text, box.send = None, boom
    box.run()
    assert box.run() == "standby did not answer"
    assert box.view["problem"] == "standby did not answer"


def test_outside_the_window_nothing_is_stale_and_nothing_is_sent(box):
    box.text = _status(600, now=CLOSED)
    _prod_files(box.backups, run_min=600, offsite_min=600, now=CLOSED)
    assert box.run(now=CLOSED) is None
    assert box.sent == []
    assert box.view["market_closed"] is True
    assert box.view["state"] == "ok"
    assert box.view["summary"].endswith(", market closed")
    assert box.view["standby_accepted"] == _at(600, CLOSED)


def test_the_last_standby_value_is_kept_when_it_does_not_answer(box):
    box.run()
    box.text = None
    box.run(now=CLOSED)
    assert box.view["standby_accepted"] == _at(2)
    assert box.view["standby_result"] is None


def test_measure_checks_and_publishes_but_never_pushes(box):
    box.text = None
    assert box.run(mode="measure") == "standby did not answer"
    assert box.sent == []
    assert box.view["mode"] == "measure"
    assert box.view["state"] == "warning"


def test_off_checks_nothing(box):
    box.text = None
    assert box.run(mode="off") is None
    assert box.fetched == 0 and box.sent == []
    assert box.view["mode"] == "off" and box.view["state"] == "off"
    assert box.view["summary"] == "off" and box.view["problem"] is None


@pytest.mark.parametrize("identity", [None, STANDBY])
def test_not_prod_does_nothing(box, identity):
    assert box.run(identity=identity) is None
    assert box.fetched == 0 and box.sent == [] and box.views == []


# --- one failed ssh --------------------------------------------------------------

def test_one_miss_then_an_answer_sends_nothing(box):
    box.text = None
    assert box.run() == "standby did not answer"
    assert box.view["state"] == "problem"          # the view says it at once
    box.text = _status(1)
    box.run()
    box.text = None
    box.run()                                      # not two in a row
    assert box.sent == []


def test_two_misses_send_one_push_and_one_recovery(box):
    box.text = None
    for _ in range(4):
        box.run()
    assert [t for t, _ in box.sent] == [iw.TITLE]
    box.text = _status(1)
    box.run()
    box.run()
    assert [t for t, _ in box.sent] == [iw.TITLE, iw.CAUGHT_UP]


def test_a_miss_outside_the_window_is_not_counted(box):
    box.text = None
    box.run()
    box.run(now=CLOSED)
    box.run()
    assert box.sent == []


def test_one_miss_does_not_say_an_older_problem_has_cleared(box):
    box.text = _status(45, result="unchanged")
    box.run()
    box.text = None
    box.run()
    box.text = _status(50, result="unchanged")
    box.run()
    assert [t for t, _ in box.sent] == [iw.TITLE]


# --- switching on ----------------------------------------------------------------

def test_switching_off_to_on_waits_for_the_first_upload(box):
    (box.backups / "intraday.offsite.json").unlink()
    box.run(mode="off")
    for later in (0, 30, 60, 75):
        now = NOW + dt.timedelta(minutes=later)
        _prod_files(box.backups, now=now)
        (box.backups / "intraday.offsite.json").unlink()
        box.text = _status(2, now=now)
        assert box.run(now=now) is None, later
    now = NOW + dt.timedelta(minutes=95)
    _prod_files(box.backups, now=now)
    (box.backups / "intraday.offsite.json").unlink()
    box.text = _status(2, now=now)
    assert box.run(now=now) == "no Drive copy has been uploaded"


# --- prod's own half -------------------------------------------------------------

def test_prod_has_not_made_a_copy(box):
    _prod_files(box.backups, run_min=45)
    assert box.run() == "this server has not made a copy since 10:15"


def test_prod_has_no_state_at_all(box):
    (box.backups / "intraday" / "STATE.json").unlink()
    assert box.run() == "this server has no intraday copy"


def test_skipped_stores_and_missing_tables(box):
    _prod_files(box.backups, state={
        "stores": {"a/data/x.db": {"skips": 3}, "b/data/y.db": {"skips": 1}},
        "gex": {"skips": 4, "missing_tables": ["hiro_minutes"],
                "unnamed_tables": []}})
    problem = box.run()
    assert "2 stores have not been copied for 3 runs or more" in problem
    assert "the gamma copy is not whole: hiro_minutes" in problem
    assert "x.db" not in problem


def test_drive_copy_behind(box):
    _prod_files(box.backups, offsite_min=95,
                record={"at": _at(5), "result": "failed"})
    assert box.run() == "the Drive copy was last uploaded at 09:25"


def test_drive_copy_within_its_slack(box):
    _prod_files(box.backups, offsite_min=75)
    assert box.run() is None


def test_drive_copy_off_is_not_judged(box):
    (box.backups / "intraday.offsite.json").unlink()
    assert box.run(offsite_every_min=0) is None
    assert box.view["summary"].endswith("no Drive copy")


def test_drive_copy_never_uploaded_and_not_just_switched_on():
    assert [f.text for f in iw.assess_offsite({}, NOW, _settings())] == [
        "no Drive copy has been uploaded"]


def test_measured_is_healthy_in_measure_mode_and_just_after_it(box):
    record = {"result": "measured", "uploaded_at": None}
    _prod_files(box.backups, record=record)
    assert box.run(mode="measure") is None
    assert "Drive size measured 10:30" in box.view["summary"]
    assert box.run() is None


def test_a_failed_measure_is_said(box):
    _prod_files(box.backups, record={"result": "failed", "uploaded_at": None})
    assert box.run(mode="measure") == "the Drive copy could not be measured"


# --- what the public site could read ---------------------------------------------

def test_the_view_names_no_path_host_or_address(box):
    reason = ("a folder of the set cannot be read: [Errno 13] "
              "'/home/someone/standby' at 100.64.0.9 vps9.tail.ts.net")
    box.text = _status(45, result="refused", reason=reason)
    box.run()
    assert box.view["problem"] == (
        "the standby refused the copy: a folder of the set could not be read")
    assert reason in box.sent[0][1][0]              # the push says it all
    said = json.dumps(box.view)
    assert "/home" not in said and "100.64" not in said and "ts.net" not in said


def test_an_unknown_reason_and_result_are_not_copied(box):
    box.text = _status(45, result="/etc/x", reason="ssh: host vps9 said no")
    box.run()
    assert "vps9" not in json.dumps(box.view)
    assert box.view["standby_result"] is None


# --- main ------------------------------------------------------------------------

def test_main_publishes_on_the_bus_and_exits_zero(tmp_path, monkeypatch):
    from shared.bus import Bus
    monkeypatch.setattr(iw.standby_config, "read_identity", lambda: PROD)
    monkeypatch.setattr(iw.standby_config, "intraday_settings",
                        lambda: _settings(mode="off"))
    monkeypatch.setattr(iw.pathlib.Path, "home", classmethod(lambda _c: tmp_path))
    assert iw.main() == 0
    assert Bus().cache_get(iw.VIEW_KEY).payload["mode"] == "off"


def test_main_fails_when_it_breaks_and_the_view_says_so(tmp_path, monkeypatch,
                                                        capsys):
    from shared.bus import Bus

    def boom(*_a, **_k):
        raise RuntimeError("broken")

    monkeypatch.setattr(iw.standby_config, "read_identity", lambda: PROD)
    monkeypatch.setattr(iw.standby_config, "intraday_settings",
                        lambda: _settings())
    monkeypatch.setattr(iw.pathlib.Path, "home", classmethod(lambda _c: tmp_path))
    monkeypatch.setattr(iw, "run", boom)
    assert iw.main() == 1
    assert "RuntimeError: broken" in capsys.readouterr().out
    view = Bus().cache_get(iw.VIEW_KEY).payload
    assert view["state"] == "problem" and view["problem"] == iw.FAILED
    assert "broken" not in json.dumps(view)


def test_main_fails_even_when_the_view_cannot_be_written(monkeypatch, capsys):
    def boom(*_a):
        raise RuntimeError("broken")
    monkeypatch.setattr(iw.standby_config, "read_identity", boom)
    monkeypatch.setattr(iw, "_publish", boom)
    assert iw.main() == 1
    assert "broken" in capsys.readouterr().out


def test_main_exits_zero_when_the_standby_does_not_answer(tmp_path, monkeypatch):
    monkeypatch.setattr(iw.standby_config, "read_identity", lambda: PROD)
    monkeypatch.setattr(iw.standby_config, "intraday_settings",
                        lambda: _settings(mode="measure"))
    monkeypatch.setattr(iw.standby_config, "peer",
                        lambda _i: ("vps3", {"ssh": []}))
    monkeypatch.setattr(iw.standby_watch, "fetch_status", lambda *_a: None)
    monkeypatch.setattr(iw.pathlib.Path, "home", classmethod(lambda _c: tmp_path))
    assert iw.main() == 0


def test_main_fetches_through_the_standby_watch(tmp_path, monkeypatch):
    asked = []

    def fetch_status(targets, timeout):
        asked.append((targets, timeout))
        return _status()

    monkeypatch.setattr(iw.standby_config, "read_identity", lambda: PROD)
    monkeypatch.setattr(iw.standby_config, "intraday_settings",
                        lambda: _settings(mode="measure"))
    monkeypatch.setattr(iw.standby_config, "peer",
                        lambda _i: ("vps3", {"ssh": ["a-target"]}))
    monkeypatch.setattr(iw.standby_config, "sync_settings",
                        lambda: types.MappingProxyType({"connect_timeout_sec": 7}))
    monkeypatch.setattr(iw.standby_watch, "fetch_status", fetch_status)
    monkeypatch.setattr(iw.pathlib.Path, "home", classmethod(lambda _c: tmp_path))
    assert iw.main() == 0
    assert asked == [(["a-target"], 7)]
