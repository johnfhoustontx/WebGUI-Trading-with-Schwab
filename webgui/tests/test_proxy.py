"""Tests for webgui/proxy.py — the thin proxy client wrapper."""
import pathlib

import requests

import proxy as proxy_mod
from repo_paths import PROXY_URL


def test_proxy_url_from_repo_paths():
    """The wrapper sources its base URL from repo_paths.PROXY_URL."""
    assert proxy_mod.PROXY_URL == PROXY_URL


def test_proxy_health_handles_down(monkeypatch):
    """When the proxy is unreachable, health() returns {"up": False}."""
    def boom(*args, **kwargs):
        raise requests.exceptions.ConnectionError("proxy down")

    monkeypatch.setattr(proxy_mod.requests, "get", boom)
    assert proxy_mod.health() == {"up": False}


def test_tier1_holds_no_schwab_client():
    """Tier 1 renders; it does not hold a Schwab-capable client.

    proxy.py used to build SchwabProxyClient / SchwabPyProxyClient singletons,
    which required sys.path glue into the hyphenated schwab-proxy folder. Both
    went on 2026-08-21. This is a SOURCE-level check because an attribute check
    alone would not catch the sys.path insertion coming back.
    """
    src = pathlib.Path(proxy_mod.__file__).read_text(encoding="utf-8")
    body = src.split('"""', 2)[2]          # skip the module docstring
    for banned in ("proxy_client", "SCHWAB_PROXY", "SchwabProxyClient",
                   "SchwabPyProxyClient"):
        assert banned not in body, f"webgui/proxy.py regrew engine glue: {banned}"
    assert not hasattr(proxy_mod, "schwab_client")
    assert not hasattr(proxy_mod, "schwab_py_client")


# --- restarting the tastytrade feed ------------------------------------------
class _Answer:
    def __init__(self, status, body):
        self.status_code, self._body = status, body

    def json(self):
        if self._body is None:
            raise ValueError("not JSON")
        return self._body


def test_restart_tastytrade_posts_and_reports(monkeypatch):
    sent = []
    answer = _Answer(200, {"ok": True})
    monkeypatch.setattr(proxy_mod.requests, "post",
                        lambda url, **kw: sent.append(url) or answer)
    assert proxy_mod.restart_tastytrade() == (True, "")
    assert sent == [f"{PROXY_URL}/feeds/tastytrade/restart"]

    answer = _Answer(502, {"ok": False, "error": "HTTP 503"})
    assert proxy_mod.restart_tastytrade() == (False, "HTTP 503")
    # a proxy older than the route, and an answer that is not JSON
    answer = _Answer(404, {"detail": "Not Found"})
    assert proxy_mod.restart_tastytrade() == (False, "The proxy answered 404.")
    answer = _Answer(200, None)
    assert proxy_mod.restart_tastytrade()[0] is False


def test_restart_tastytrade_never_raises(monkeypatch):
    def boom(*a, **kw):
        raise requests.exceptions.ConnectionError("down")

    monkeypatch.setattr(proxy_mod.requests, "post", boom)
    ok, why = proxy_mod.restart_tastytrade()
    assert ok is False and "did not answer" in why
