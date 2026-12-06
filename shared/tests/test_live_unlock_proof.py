"""The signed proof that a live-order Send passed the authenticator (audit SE-201).

The service placed any ``place`` command for a previewed ticket; the code was
asked only by the page. Now the page signs the ticket at the Send it unlocked,
and the service refuses a ``place`` without a fresh, matching signature.
"""
import ast
import pathlib

import pytest

from shared import live_unlock_proof as P

NOW = 1_800_000_000.0
TID = "t" * 24


@pytest.fixture(autouse=True)
def _secret(monkeypatch, tmp_path):
    monkeypatch.setenv("PROXY_SHARED_SECRET", "s3cret")
    monkeypatch.setattr(P, "SHARED_DIR", tmp_path)


def test_a_proof_signed_for_a_ticket_verifies_for_it():
    proof = P.sign(TID, now=NOW)
    assert isinstance(proof, str) and "s3cret" not in proof
    assert P.verify(TID, proof, max_age_sec=30, now=NOW + 5) is None


@pytest.mark.parametrize("ticket, proof, at, said", [
    ("u" * 24, "ok", NOW, "does not match"),                 # another ticket
    (TID, "tampered", NOW, "does not match"),
    (TID, "ok", NOW + 31, "too old"),
    (TID, "ok", NOW - 10, "too old"),                        # signed in the future
    (TID, None, NOW, "no proof"),
    (TID, "", NOW, "no proof"),
    (TID, 12, NOW, "no proof"),
    (TID, "notanumber.abc", NOW, "does not match"),
])
def test_a_proof_that_is_wrong_is_refused(ticket, proof, at, said):
    good = P.sign(TID, now=NOW)
    if proof == "ok":
        proof = good
    elif proof == "tampered":
        proof = good[:-1] + ("0" if good[-1] != "0" else "1")
    assert said in P.verify(ticket, proof, max_age_sec=30, now=at)


def test_with_no_secret_nothing_is_signed_and_nothing_verifies(monkeypatch):
    good = P.sign(TID, now=NOW)
    monkeypatch.delenv("PROXY_SHARED_SECRET")
    assert P.sign(TID, now=NOW) is None
    assert "cannot be checked" in P.verify(TID, good, max_age_sec=30, now=NOW)


def test_the_secret_file_is_the_fallback(monkeypatch, tmp_path):
    monkeypatch.delenv("PROXY_SHARED_SECRET")
    (tmp_path / "proxy_secret.txt").write_text("from-file\n", encoding="utf-8")
    proof = P.sign(TID, now=NOW)
    assert proof and P.verify(TID, proof, max_age_sec=30, now=NOW) is None


def test_another_secret_does_not_verify(monkeypatch):
    good = P.sign(TID, now=NOW)
    monkeypatch.setenv("PROXY_SHARED_SECRET", "other")
    assert "does not match" in P.verify(TID, good, max_age_sec=30, now=NOW)


def test_tier_1_may_import_it():
    """``webgui/live_unlock.py`` signs with it: stdlib and ``repo_paths`` only."""
    tree = ast.parse(pathlib.Path(P.__file__).read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            names.add(node.module)
    assert names <= {"hashlib", "hmac", "os", "pathlib", "time", "repo_paths"}, names
