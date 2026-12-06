"""live_unlock.py: the authenticator code before the first live Send of the day."""
import datetime as _dt
import json
from zoneinfo import ZoneInfo

import pyotp
import pytest

import auth
import auth_middleware
import auth_store
import live_unlock
import login_page
from shared import live_orders_config

CT = ZoneInfo("America/Chicago")
T0 = _dt.datetime(2026, 11, 6, 9, 0, tzinfo=CT).timestamp()
SECRET = "JBSWY3DPEHPK3PXP" * 2
CLIENT = "203.0.113.7"


@pytest.fixture(autouse=True)
def _fresh_lockout():
    login_page.reset_lockout()
    yield
    login_page.reset_lockout()


@pytest.fixture
def creds(tmp_path, monkeypatch):
    c = auth_store.Credentials(password_hash=auth.hash_password("pw"), totp_secret=SECRET,
                               session_secret="k" * 43)
    path = tmp_path / "webgui_auth.json"
    auth_store.save(c, path)
    monkeypatch.setattr(auth_store, "DEFAULT_PATH", path)
    monkeypatch.setattr(live_orders_config, "load",
                        lambda: {**live_orders_config.DEFAULTS, "totp": "daily"})
    return c


def _code(at):
    return pyotp.TOTP(SECRET).at(at)


SESSION = "signed.session.cookie.A"


def test_asked_on_the_first_send_and_not_again_that_day(creds):
    assert live_unlock.needed(T0, session=SESSION)
    assert live_unlock.unlock(_code(T0), CLIENT, T0, session=SESSION)
    assert not live_unlock.needed(T0 + 60, session=SESSION)
    assert not live_unlock.needed(_dt.datetime(2026, 11, 6, 23, 59, tzinfo=CT).timestamp(),
                                  session=SESSION)


def test_another_sign_in_asks_for_its_own_code(creds):
    """Audit SE-201: the unlock was one date for every session, so a second
    signed-in device rode the first one's code."""
    assert live_unlock.unlock(_code(T0), CLIENT, T0, session=SESSION)
    assert live_unlock.needed(T0 + 60, session="signed.session.cookie.B")
    assert live_unlock.needed(T0 + 60, session=None)          # no session: always asked
    stored = auth_store.load()
    assert stored.live_unlock_session == live_unlock.session_tag(SESSION)
    assert SESSION not in stored.live_unlock_session           # a digest, not the cookie


def test_the_session_is_read_from_the_page_request():
    class _Req:
        cookies = {auth_middleware.SESSION_COOKIE: "tok"}
    assert live_unlock.session_of(_Req()) == "tok"
    assert live_unlock.session_of(None) is None


def test_asked_again_after_midnight_central(creds):
    live_unlock.unlock(_code(T0), CLIENT, T0)
    assert live_unlock.needed(_dt.datetime(2026, 11, 7, 0, 1, tzinfo=CT).timestamp())


def test_every_send_asks_every_time(creds, monkeypatch):
    monkeypatch.setattr(live_orders_config, "load",
                        lambda: {**live_orders_config.DEFAULTS, "totp": "every_send"})
    live_unlock.unlock(_code(T0), CLIENT, T0)
    assert live_unlock.needed(T0 + 1)


def test_the_unlock_is_stored_server_side_and_advances_the_replay_guard(creds):
    live_unlock.unlock(_code(T0), CLIENT, T0)
    stored = auth_store.load()
    assert stored.live_unlock_date == "2026-11-06"
    assert stored.last_totp_counter > 0
    # The same code cannot be used again inside its window, here or at the login.
    assert not live_unlock.unlock(_code(T0), CLIENT, T0 + 5)


def test_a_wrong_code_counts_toward_the_sign_in_lockout(creds):
    assert not live_unlock.unlock("000000", CLIENT, T0)
    assert login_page.lockout_state().tracked_failures(CLIENT) == 1
    assert live_unlock.needed(T0)


def test_a_locked_out_address_cannot_try(creds):
    at = T0
    for i in range(60):
        at = T0 + i
        live_unlock.unlock("000000", CLIENT, at)
        if login_page.lockout_state().client_locked_until(CLIENT, now=at):
            break
    assert login_page.lockout_state().client_locked_until(CLIENT, now=at)
    assert not live_unlock.unlock(_code(at), CLIENT, at)


def test_no_credentials_means_asked_and_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(auth_store, "DEFAULT_PATH", tmp_path / "absent.json")
    assert live_unlock.needed(T0)
    assert not live_unlock.unlock("123456", CLIENT, T0)


def test_an_older_credentials_file_reads_with_no_unlock(tmp_path, monkeypatch):
    path = tmp_path / "old.json"
    path.write_text(json.dumps({"password_hash": "h", "totp_secret": SECRET,
                                "session_secret": "s", "epoch": 1,
                                "last_totp_counter": 5}), encoding="utf-8")
    monkeypatch.setattr(auth_store, "DEFAULT_PATH", path)
    assert auth_store.load().live_unlock_date == ""


# ── the proof the service checks (audit SE-201) ─────────────────────────────

@pytest.fixture
def secret(monkeypatch):
    monkeypatch.setenv("PROXY_SHARED_SECRET", "test-secret")
    live_unlock.reset_recent()
    yield
    live_unlock.reset_recent()


def _verifies(proof, ticket="t1", at=T0):
    from shared import live_unlock_proof
    return live_unlock_proof.verify(ticket, proof, max_age_sec=30, now=at) is None


def test_no_proof_before_the_code_is_accepted(creds, secret):
    assert live_unlock.proof("t1", SESSION, T0) is None
    assert not live_unlock.unlock("000000", CLIENT, T0, session=SESSION)
    assert live_unlock.proof("t1", SESSION, T0) is None


def test_a_daily_unlock_signs_that_sign_ins_sends_all_day(creds, secret):
    assert live_unlock.unlock(_code(T0), CLIENT, T0, session=SESSION)
    assert _verifies(live_unlock.proof("t1", SESSION, T0 + 3), at=T0 + 3)
    assert _verifies(live_unlock.proof("t1", SESSION, T0 + 3600), at=T0 + 3600)
    assert live_unlock.proof("t1", "signed.session.cookie.B", T0 + 3) is None
    assert live_unlock.proof("t1", None, T0 + 3) is None


def test_every_send_signs_once_per_code(creds, secret, monkeypatch):
    monkeypatch.setattr(live_orders_config, "load",
                        lambda: {**live_orders_config.DEFAULTS, "totp": "every_send"})
    assert live_unlock.unlock(_code(T0), CLIENT, T0, session=SESSION)
    assert _verifies(live_unlock.proof("t1", SESSION, T0 + 10), at=T0 + 10)
    assert live_unlock.proof("t1", SESSION, T0 + 11) is None      # the code is spent


def test_every_send_does_not_sign_a_code_left_too_long(creds, secret, monkeypatch):
    monkeypatch.setattr(live_orders_config, "load",
                        lambda: {**live_orders_config.DEFAULTS, "totp": "every_send"})
    assert live_unlock.unlock(_code(T0), CLIENT, T0, session=SESSION)
    late = T0 + live_orders_config.ticket_ttl_sec() + 1
    assert live_unlock.proof("t1", SESSION, late) is None
