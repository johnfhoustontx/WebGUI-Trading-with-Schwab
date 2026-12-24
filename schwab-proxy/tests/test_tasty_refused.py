"""tastytrade refusing the CREDENTIALS is told apart from an outage.

2026-12-23: a password reset cancelled the grant and the client secret. The
proxy said only "HTTP 400" and signed in every hour for 20 hours. Now its own
reason is shown, and after ``auth_failures_alarm`` refusals in a row nothing
signs in by itself. An outage (503, a timeout) must still be retried for ever.
"""
import logging
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from shared import feeds_config as fc  # noqa: E402
from test_tasty_auth import REFRESH, SECRET, make  # noqa: E402
from test_tasty_recovery import Stack  # noqa: E402

GONE = {"error_code": "invalid_grant", "error_description": "Grant deactivated"}


@pytest.fixture(autouse=True)
def _clean():
    fc.reset()
    yield
    fc.reset()


def refuse(net, body=GONE, status=400):
    net.post_status, net.post_body = status, body


def fail(auth, clock, times):
    for _ in range(times):
        assert auth.access_token() is None
        clock.t += 3601


def test_the_reason_is_tastytrades_own_words():
    auth, net, clock = make()
    refuse(net)
    fail(auth, clock, 3)
    assert auth.state()["reason"] == "access: HTTP 400, Grant deactivated"


@pytest.mark.parametrize("body, reason", [
    ({"error_code": "invalid_grant"}, "HTTP 400, invalid_grant"),
    ({"error": "invalid_client"}, "HTTP 400, invalid_client"),
    ({"error": {"code": "x"}}, "HTTP 400"),
    ({"error_description": 7}, "HTTP 400"),
    (None, "HTTP 400"), ([], "HTTP 400"), ("text", "HTTP 400")])
def test_a_missing_or_odd_answer_falls_back(body, reason):
    auth, net, clock = make()
    refuse(net, body)
    fail(auth, clock, 3)
    assert auth.state()["reason"] == "access: " + reason


@pytest.mark.parametrize("words", [
    f"bad token {REFRESH}", f"secret {SECRET} mismatch",
    "token " + "a1B2" * 12 + " expired", "<b>no</b>", "x " * 200])
def test_an_answer_that_could_carry_a_secret_is_not_repeated(caplog, words):
    auth, net, clock = make()
    refuse(net, {"error_code": "invalid_grant", "error_description": words})
    with caplog.at_level(logging.DEBUG):
        fail(auth, clock, 3)
    assert auth.state()["reason"] == "access: HTTP 400, invalid_grant"
    assert words not in caplog.text


def test_refused_credentials_stop_the_automatic_tries(caplog):
    auth, net, clock = make()
    refuse(net)
    fail(auth, clock, 2)
    assert auth.state()["stopped"] is False
    fail(auth, clock, 1)
    got = auth.state()
    assert got["stopped"] is True and got["ok"] is False
    assert got["next_try_in_sec"] is None
    for _ in range(48):
        clock.t += 3601
        auth.retry_failing()
        auth.quote_token(force=True)
    assert len(net.posts) == 3
    assert caplog.text.count("not trying again") == 1


@pytest.mark.parametrize("status, body", [
    (503, None), (503, GONE), (429, None), (400, None),
    (400, {"error_code": "invalid_request"})])
def test_anything_else_is_tried_again_for_ever(status, body):
    auth, net, clock = make()
    refuse(net, body, status)
    fail(auth, clock, 10)
    assert auth.state()["stopped"] is False
    assert len(net.posts) == 10


def test_only_refusals_in_a_row_count():
    """An outage's failures must not leave one odd refusal to stop the feed."""
    auth, net, clock = make()
    refuse(net, None, 503)
    fail(auth, clock, 7)
    refuse(net)
    fail(auth, clock, 2)
    refuse(net, None, 503)
    fail(auth, clock, 1)
    refuse(net)
    fail(auth, clock, 2)
    assert auth.state()["stopped"] is False


def test_restart_tries_once_and_stays_stopped_when_refused(monkeypatch):
    s = Stack(monkeypatch, restart_min_sec=1)
    refuse(s.net)
    fail(s.auth, s.clock, 3)
    got = s.rt.restart()
    assert got["ok"] is False and "Grant deactivated" in got["error"]
    assert len(s.net.posts) == 4
    for _ in range(120):
        s.clock.t += 60
        s.rt.tick_once()
    assert len(s.net.posts) == 4
    assert s.rt.state()["auth"]["stopped"] is True


def test_restart_brings_a_stopped_feed_back(monkeypatch):
    s = Stack(monkeypatch)
    good = s.net.post_body
    refuse(s.net)
    fail(s.auth, s.clock, 3)
    refuse(s.net, good, 200)
    assert s.rt.restart() == {"ok": True}
    got = s.rt.state()["auth"]
    assert got["ok"] is True and got["stopped"] is False


def test_an_outage_met_by_restart_goes_back_to_retrying(monkeypatch):
    s = Stack(monkeypatch)
    good = s.net.post_body
    refuse(s.net)
    fail(s.auth, s.clock, 3)
    refuse(s.net, None, 503)
    s.rt.restart()
    assert s.auth.state()["stopped"] is False
    refuse(s.net, good, 200)
    s.clock.t += 3601
    s.rt.tick_once()
    assert s.auth.state()["ok"] is True
