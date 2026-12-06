"""The authenticator code that unlocks live orders (live-order design, Phase 1).

``config/live_orders.toml totp`` says when it is asked: ``daily`` (before the
first Send of each Central day) or ``every_send``. A right code is recorded in
the app's credential store (``auth_store``, fields ``live_unlock_date`` and
``live_unlock_session``), never in the browser, so a reload or a second tab on
the same sign-in stays unlocked for the rest of that day.

The unlock belongs to ONE sign-in (audit SE-201): it records a digest of the
browser's signed session cookie, and another device, or the same browser after
a new sign-in, asks for its own code. It was one date for every session, so a
second signed-in device rode the first one's code.

It is the sign-in's own second factor, held to the sign-in's own rules:

* ``auth.verify_totp`` with the stored ``last_totp_counter``, which is advanced
  on every accepted code, so a code used here cannot be used again (here or at
  the login) inside its 30-second window;
* a wrong code counts toward the sign-in's failure lockout
  (``login_page.lockout_state``), and a locked-out address cannot try at all,
  so the code box cannot be guessed at.

The service checks it too (audit SE-201): ``proof`` signs the ticket at a
Send this sign-in has unlocked (``shared/live_unlock_proof.py``), and the
service refuses a ``place`` without that signature. In ``every_send`` mode an
accepted code signs ONE Send, within ``ticket_ttl_sec`` of the code.

Lives beside ``auth.py`` and ``login_page.py``: the credential primitives stay
in these files and nowhere else.
"""
from __future__ import annotations

import dataclasses
import datetime as _dt
import hashlib
import logging
import time
from zoneinfo import ZoneInfo

import auth
import auth_middleware
import auth_store
import login_page
from shared import live_orders_config, live_unlock_proof

log = logging.getLogger(__name__)

_CT = ZoneInfo("America/Chicago")

#: What the page shows on a refusal: one sentence for every reason, as the
#: sign-in does, so the box tells a guesser nothing.
REFUSED = "That code was not accepted."


# Codes accepted in this process, by session digest, for ``every_send``: each
# signs one Send. Process memory on purpose: a restart asks again.
_RECENT: dict = {}


def reset_recent():
    """Forget accepted codes (test helper)."""
    _RECENT.clear()


def _today(now: float) -> str:
    return _dt.datetime.fromtimestamp(now, _CT).date().isoformat()


def session_of(request) -> str | None:
    """The signed session cookie a page's request carries, or None."""
    try:
        return request.cookies.get(auth_middleware.SESSION_COOKIE) or None
    except Exception:  # noqa: BLE001 - no request: no session, so the code is asked
        return None


def session_tag(session: str | None) -> str:
    """What is stored for a session: a digest, never the cookie. "" for none."""
    if not session:
        return ""
    return hashlib.sha256(session.encode("utf-8")).hexdigest()


def needed(now: float | None = None, session: str | None = None) -> bool:
    """Whether the next Send in the browser holding ``session`` must ask for the
    code. With no session it is always asked."""
    at = time.time() if now is None else now
    if live_orders_config.totp_mode() == "every_send":
        return True
    try:
        creds = auth_store.load()
    except auth_store.CredentialsError:
        return True
    tag = session_tag(session)
    return (creds is None or not tag or creds.live_unlock_date != _today(at)
            or creds.live_unlock_session != tag)


def unlock(code: str | None, client: str, now: float | None = None,
           session: str | None = None) -> bool:
    """Check ``code``; on a right one, record today's unlock for ``session``.
    Never raises."""
    at = time.time() if now is None else now
    lockout = login_page.lockout_state()
    if lockout.client_locked_until(client, now=at):
        lockout.record_failure(client, now=at, hashed=False)
        log.warning("Live-order code refused for %s (locked out)", client)
        return False
    try:
        creds = auth_store.load()
    except auth_store.CredentialsError:
        creds = None
    if creds is None:
        log.warning("Live-order code refused for %s (credentials unavailable)", client)
        return False
    ok, counter = auth.verify_totp(creds.totp_secret, code, now=at,
                                   last_counter=creds.last_totp_counter)
    if not ok:
        lockout.record_failure(client, now=at, hashed=True)
        log.warning("Live-order code refused for %s (code)", client)
        return False
    try:
        auth_store.save(dataclasses.replace(creds, last_totp_counter=counter,
                                            live_unlock_date=_today(at),
                                            live_unlock_session=session_tag(session)))
    except OSError as exc:
        # A code that cannot be recorded can be replayed: refuse it.
        log.warning("Could not record the live-order unlock: %s", exc)
        return False
    lockout.record_success(client)
    if session_tag(session):
        _RECENT[session_tag(session)] = at
    log.info("Live orders unlocked for %s until the end of the Central day", client)
    return True


def proof(ticket_id: str, session: str | None, now: float | None = None) -> str | None:
    """The signature the service needs to place ``ticket_id``, or None when this
    sign-in has not passed the code for this Send (ask for it again)."""
    at = time.time() if now is None else now
    tag = session_tag(session)
    if not tag:
        return None
    if live_orders_config.totp_mode() == "every_send":
        accepted = _RECENT.pop(tag, None)
        if accepted is None or not 0 <= at - accepted <= live_orders_config.ticket_ttl_sec():
            return None
    elif needed(at, session):
        return None
    return live_unlock_proof.sign(ticket_id, now=at)
