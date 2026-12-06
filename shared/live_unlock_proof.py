"""A signed proof that a live-order Send passed the authenticator (audit SE-201).

The page asks for the authenticator code before it enqueues a ``place``
(``webgui/live_unlock.py``), but the service placed any ``place`` it was handed
for a previewed ticket: nothing in the command said the code had been asked.
Now the page signs the ticket id and the moment of the Send, and only after the
code was accepted for that browser's sign-in; ``live_order_handlers.place``
refuses a command whose proof is missing, signed for another ticket, or older
than the command age the stream already allows (``max_command_age_sec``).

The key is derived from the proxy's shared secret (env ``PROXY_SHARED_SECRET``,
else the gitignored ``shared/proxy_secret.txt``, the same two places
``proxy_client`` reads), which both the app and the service already hold: live
orders cannot reach the proxy without it, so this asks the operator for nothing
new. With no secret nothing is signed and nothing verifies.

Tier 1 imports it: stdlib and ``repo_paths`` only
(``shared/tests/test_live_unlock_proof.py`` pins the import set).
"""
import hashlib
import hmac
import os
import pathlib
import time

from repo_paths import SHARED_DIR

# Separates this key from the secret itself and from any other use of it.
_LABEL = b"neuralstrike live-order unlock proof v1"


def _secret():
    env = os.environ.get("PROXY_SHARED_SECRET")
    if env and env.strip():
        return env.strip()
    try:
        p = pathlib.Path(SHARED_DIR) / "proxy_secret.txt"
        s = p.read_text(encoding="utf-8").strip() if p.exists() else ""
        return s or None
    except OSError:
        return None


def _mac(key, ticket_id, issued):
    return hmac.new(key, f"{ticket_id}|{issued}".encode("utf-8"), hashlib.sha256).hexdigest()


def _key():
    secret = _secret()
    if not secret:
        return None
    return hmac.new(secret.encode("utf-8"), _LABEL, hashlib.sha256).digest()


def sign(ticket_id, now=None):
    """``"<issued>.<mac>"`` for ``ticket_id``, or None with no secret."""
    key = _key()
    if key is None or not isinstance(ticket_id, str):
        return None
    issued = int(time.time() if now is None else now)
    return f"{issued}.{_mac(key, ticket_id, issued)}"


def verify(ticket_id, proof, max_age_sec, now=None):
    """None when ``proof`` was signed for ``ticket_id`` within ``max_age_sec``;
    else the reason, a sentence for the ticket page. Never raises."""
    if not isinstance(proof, str) or not proof:
        return "no proof that the authenticator code was asked; send again"
    key = _key()
    if key is None:
        return "the authenticator check cannot be checked here (no shared secret)"
    issued_text, _, mac = proof.partition(".")
    try:
        issued = int(issued_text)
    except ValueError:
        return "the authenticator proof does not match this ticket"
    if not isinstance(ticket_id, str) or not hmac.compare_digest(
            mac, _mac(key, ticket_id, issued)):
        return "the authenticator proof does not match this ticket"
    at = time.time() if now is None else now
    if not -5 <= at - issued <= max_age_sec:
        return "the authenticator proof is too old; send again"
    return None
