"""The proxy's /health is answered on the event loop (audit API-05).

It was a plain ``def`` route, so FastAPI ran it in the same 40-thread pool as
the fetches, which can each hold a thread for up to 90 s: with the pool busy a
slow Schwab read as "proxy down", and the app asks every 4 s (21,229 a day).
"""
import asyncio
import inspect

import schwab_proxy


def _route(path):
    return next(r for r in schwab_proxy.app.routes if getattr(r, "path", None) == path)


def test_the_health_route_is_a_coroutine():
    assert inspect.iscoroutinefunction(_route("/health").endpoint)


def test_it_answers_what_health_answers(monkeypatch):
    monkeypatch.setattr(schwab_proxy, "health", lambda: {"status": "ok", "x": 1})
    assert asyncio.run(_route("/health").endpoint()) == {"status": "ok", "x": 1}
