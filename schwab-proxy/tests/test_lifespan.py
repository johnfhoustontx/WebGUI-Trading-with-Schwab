"""The proxy starts and stops through a lifespan handler, not ``on_event``.

FastAPI deprecated ``@app.on_event`` (both hooks logged a DeprecationWarning at
every proxy start on prod, 2026-12-20). The lifespan calls the module's
``startup`` and ``shutdown`` by name, so they stay plain functions a test can
stub - which this one does: the real startup opens Schwab streams and threads.
"""
import sys
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import schwab_proxy  # noqa: E402


def test_no_deprecated_on_event_hooks_are_registered():
    assert schwab_proxy.app.router.on_startup == []
    assert schwab_proxy.app.router.on_shutdown == []


def test_the_lifespan_runs_startup_then_shutdown(monkeypatch):
    # Checked first, so the old code fails here without running the real startup.
    assert schwab_proxy.app.router.on_startup == []
    calls = []
    monkeypatch.setattr(schwab_proxy, "startup", lambda: calls.append("startup"))
    monkeypatch.setattr(schwab_proxy, "shutdown", lambda: calls.append("shutdown"))
    with TestClient(schwab_proxy.app):
        assert calls == ["startup"]
    assert calls == ["startup", "shutdown"]
