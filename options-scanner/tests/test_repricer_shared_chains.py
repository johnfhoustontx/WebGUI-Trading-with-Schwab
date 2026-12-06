"""The mark passes share chains instead of wiping each other's (audit API-04).

The tracked, captured and idea passes, and the Ledger's, each started with
``clear_chain_cache()``. They run in different threads at the same minutes, so
one pass wiped the chains another had just fetched, and every pass fetched every
(symbol, expiration) it held again: about 2,700 chain requests a day on 62 open
pairs. A chain is now reused while it is no older than the mark's own age limit
(the limit a mark already passes the proxy), and a pass prunes only what is
older than that.
"""
import types

import pytest

import signal_repricer
from shared import paper_limits


class _Resp:
    status_code = 200

    def __init__(self, payload):
        self._p = payload

    def json(self):
        return self._p


def _client():
    calls = []

    def get_option_chain(symbol, **kw):
        calls.append(symbol)
        return _Resp({"n": len(calls)})

    c = types.SimpleNamespace(
        get_option_chain=get_option_chain, supports_max_age=True,
        Options=types.SimpleNamespace(ContractType=types.SimpleNamespace(ALL="ALL")))
    return c, calls


@pytest.fixture
def clock(monkeypatch):
    now = [5000.0]
    monkeypatch.setattr(signal_repricer.time, "monotonic", lambda: now[0])
    signal_repricer.clear_chain_cache()
    yield now
    signal_repricer.clear_chain_cache()


AGE = 45


def test_a_second_pass_reuses_the_first_pass_chain(clock):
    c, calls = _client()
    signal_repricer.prune_chain_cache()                       # pass one starts
    signal_repricer._fetch_chain(c, "SPY", "2030-01-18", max_age=AGE)
    clock[0] += 20
    signal_repricer.prune_chain_cache()                       # pass two starts
    again = signal_repricer._fetch_chain(c, "SPY", "2030-01-18", max_age=AGE)
    assert calls == ["SPY"] and again == {"n": 1}


def test_a_chain_older_than_the_marks_limit_is_fetched_again(clock):
    c, calls = _client()
    signal_repricer._fetch_chain(c, "SPY", "2030-01-18", max_age=AGE)
    clock[0] += AGE + 1
    assert signal_repricer._fetch_chain(c, "SPY", "2030-01-18", max_age=AGE) == {"n": 2}


def test_a_tighter_limit_is_honoured(clock):
    c, calls = _client()
    signal_repricer._fetch_chain(c, "SPY", "2030-01-18", max_age=AGE)
    clock[0] += 10
    assert signal_repricer._fetch_chain(c, "SPY", "2030-01-18", max_age=5) == {"n": 2}


def test_no_limit_given_reuses_for_the_marks_limit(clock):
    c, calls = _client()
    signal_repricer._fetch_chain(c, "SPY", "2030-01-18")
    clock[0] += paper_limits.mark_chain_max_age_sec() - 1
    signal_repricer._fetch_chain(c, "SPY", "2030-01-18")
    clock[0] += 2
    signal_repricer._fetch_chain(c, "SPY", "2030-01-18")
    assert len(calls) == 2


def test_pruning_drops_only_what_is_too_old(clock):
    c, calls = _client()
    signal_repricer._fetch_chain(c, "OLD", "2030-01-18", max_age=AGE)
    clock[0] += 30
    signal_repricer._fetch_chain(c, "NEW", "2030-01-18", max_age=AGE)
    clock[0] += 20                                             # OLD 50 s, NEW 20 s
    signal_repricer.prune_chain_cache()
    assert set(k[0] for k in signal_repricer._chain_cache) == {"NEW"}


def test_a_fill_still_fetches_now(clock):
    c, calls = _client()
    signal_repricer._fetch_chain(c, "SPY", "2030-01-18", max_age=AGE)
    assert signal_repricer._fetch_chain(c, "SPY", "2030-01-18", max_age=0) == {"n": 2}


@pytest.mark.parametrize("path, needle", [
    ("services/options_svc/tracked.py", "prune_chain_cache()"),
    ("services/options_svc/idea_ledger.py", "prune_chain_cache()"),
])
def test_the_mark_passes_prune_rather_than_clear(path, needle):
    import pathlib
    src = (pathlib.Path(__file__).resolve().parents[2] / path).read_text(encoding="utf-8")
    assert needle in src and "clear_chain_cache()" not in src


def test_no_mark_pass_in_the_service_wipes_the_shared_cache():
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[2]
    for path in ("services/options_svc/compute.py", "services/options_svc/tracked.py",
                 "services/options_svc/idea_ledger.py",
                 "services/options_svc/daily_condor.py", "options-scanner/paper_engine.py"):
        src = (root / path).read_text(encoding="utf-8")
        assert "clear_chain_cache()" not in src, path


def test_a_mark_is_counted_under_its_own_caller(clock):
    seen = []

    def get_option_chain(symbol, **kw):
        seen.append(kw)
        return _Resp({})
    c = types.SimpleNamespace(
        get_option_chain=get_option_chain, supports_max_age=True, supports_caller=True,
        Options=types.SimpleNamespace(ContractType=types.SimpleNamespace(ALL="ALL")))
    signal_repricer._fetch_chain(c, "SPY", "2030-01-18", max_age=AGE)
    assert seen[0]["caller"] == "options_svc.marks"
    plain, calls = _client()                  # a client that takes no caller
    signal_repricer._fetch_chain(plain, "QQQ", "2030-01-18", max_age=AGE)
    assert calls == ["QQQ"]
