"""Final review F4 (nested-chain backoff grows; a 401 drops the access token)
and the underlying's real close (Summary's prevDayClosePrice, never 0.0)."""
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import chain_subscriptions as cs  # noqa: E402
import dxlink_feed as dx  # noqa: E402
import feeds_runtime as fr  # noqa: E402
import tasty_auth as ta  # noqa: E402
import tasty_chain as tc  # noqa: E402
from test_chain_subscriptions import Clock, FakeFeed, _load  # noqa: E402
from test_tasty_auth import make  # noqa: E402

TODAY = date(2026, 12, 18)


# -- F4: the nested-chain backoff ------------------------------------------

def _failing(clock, max_sec=1800.0):
    calls = []

    def boom(sym):
        calls.append(sym)
        raise RuntimeError("down")

    subs = cs.ChainSubscriptions(FakeFeed(), boom, days=7, clock=clock,
                                 nested_backoff_max_sec=max_sec)
    return subs, calls


def test_nested_failure_backoff_doubles_to_the_cap():
    clock = Clock()
    subs, calls = _failing(clock, max_sec=300.0)
    waits = []
    for _ in range(5):
        assert subs.ensure("SPY", TODAY) is False
        waits.append(subs._retry_at["SPY"] - clock.t)  # noqa: SLF001
        clock.t = subs._retry_at["SPY"]  # noqa: SLF001
    assert waits == [60.0, 120.0, 240.0, 300.0, 300.0]
    assert len(calls) == 5


def test_nested_backoff_resets_on_success():
    clock = Clock()
    payload = _load("nested_SPY.json")
    state = {"fail": True}

    def get(sym):
        if state["fail"]:
            raise RuntimeError("down")
        return payload

    subs = cs.ChainSubscriptions(FakeFeed(), get, days=7, clock=clock)
    subs.ensure("SPY", TODAY)
    clock.t = subs._retry_at["SPY"]  # noqa: SLF001
    subs.ensure("SPY", TODAY)
    assert subs._retry_at["SPY"] - clock.t == 120.0  # noqa: SLF001
    clock.t = subs._retry_at["SPY"]  # noqa: SLF001
    state["fail"] = False
    assert subs.ensure("SPY", TODAY) is True
    state["fail"] = True
    assert subs.ensure("SPY", date(2026, 12, 19)) is False
    assert subs._retry_at["SPY"] - clock.t == 60.0  # noqa: SLF001


def test_nested_backoff_max_from_config(monkeypatch):
    from shared import feeds_config as fc
    assert fc.DEFAULTS["tasty"]["nested_backoff_max_sec"] == 1800
    seen = {}
    real = cs.ChainSubscriptions

    def spy(*a, **kw):
        seen.update(kw)
        return real(*a, **kw)

    monkeypatch.setattr(fr.chain_subscriptions, "ChainSubscriptions", spy)
    monkeypatch.setattr(fc, "load", lambda: {
        **fc.DEFAULTS, "mode": "shadow",
        "tasty": {**fc.DEFAULTS["tasty"], "nested_backoff_max_sec": 600}})
    fc.reset()

    class Auth:
        def state(self):
            return {"ok": True}

    class Feed:
        def __init__(self, *a, **kw):
            self.book = dx.LiveBook()

        def state(self):
            return {}

    fr.start(None, None, auth_factory=lambda **kw: Auth(),
             feed_factory=Feed, get_nested=lambda n: {}, notify=lambda *a: None,
             today=lambda: TODAY, in_session=lambda: True,
             submit=lambda fn: fn(), run_threads=False)
    assert seen["nested_backoff_max_sec"] == 600.0


# -- F4: a 401 drops the cached access token --------------------------------

class Resp:
    def __init__(self, status, body=None):
        self.status_code, self._body = status, body

    def json(self):
        return self._body


class Auth:
    def __init__(self):
        self.invalidated = 0

    def access_token(self):
        return "fake-access"

    def invalidate_access(self):
        self.invalidated += 1


def test_nested_401_invalidates_the_access_token():
    auth = Auth()
    fetch = fr.nested_fetcher(auth, get=lambda *a, **kw: Resp(401, {}))
    with pytest.raises(RuntimeError) as err:
        fetch("SPY")
    assert auth.invalidated == 1
    assert "fake-access" not in str(err.value)


def test_nested_500_keeps_the_access_token():
    auth = Auth()
    fetch = fr.nested_fetcher(auth, get=lambda *a, **kw: Resp(500, {}))
    with pytest.raises(RuntimeError):
        fetch("SPY")
    assert auth.invalidated == 0


def test_tasty_auth_invalidate_access_forces_a_refresh():
    auth, net, _ = make()
    assert auth.access_token() == "atoken-111"
    assert len(net.posts) == 1
    auth.invalidate_access()
    auth.access_token()
    assert len(net.posts) == 2


# -- the underlying's close -------------------------------------------------

def test_underlying_summary_is_subscribed():
    assert "Summary" in cs.UNDERLYING_EVENTS


def _chain(with_summary):
    contracts = tc.parse_nested(_load("nested_SPY.json"))[:2]
    book = dx.LiveBook()
    book.apply("Trade", {"eventSymbol": "SPY", "price": 600.0}, 1.0)
    if with_summary:
        book.apply("Summary", {"eventSymbol": "SPY", "prevDayClosePrice": 595.5}, 1.0)
    return tc.build_chain("SPY", {}, contracts, book,
                          underlying_streamer="SPY", today=TODAY)


def test_underlying_close_is_the_previous_close():
    assert _chain(True)["underlying"]["close"] == 595.5


def test_underlying_close_absent_is_left_out():
    assert "close" not in _chain(False)["underlying"]


def test_tasty_auth_has_invalidate():
    assert callable(getattr(ta.TastyAuth, "invalidate_access", None))
