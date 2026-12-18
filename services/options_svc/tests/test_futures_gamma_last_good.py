"""A future's Gamma page at the 16:00-17:00 halt and over the weekend.

The proxy refuses a /ES or /NQ chain whenever the future is not trading (a 503
after ``[futures] stale_sec``), and a snapshot needs a chain to build. So each
futures snapshot that builds is kept in Redis (``futures_last_good_key``) and
served, unchanged and with its ``futures_session``, while the chain is refused.
The gamma slot is never overwritten with an empty view for a future that has
one. An equity is unchanged.
"""
import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from services.options_svc import compute, handlers
from services.options_svc.tests import test_futures_matrix as tfm
from shared import feeds_config
from shared.bus import Bus
from shared.bus.client import reset_fake_bus

CT = ZoneInfo("America/Chicago")
FRI_1530 = dt.datetime(2026, 12, 18, 15, 30, tzinfo=CT)
FRI_1630 = dt.datetime(2026, 12, 18, 16, 30, tzinfo=CT)
SAT_1200 = dt.datetime(2026, 12, 19, 12, 0, tzinfo=CT)
SUN_1710 = dt.datetime(2026, 12, 20, 17, 10, tzinfo=CT)


@pytest.fixture
def env(monkeypatch):
    """A fake bus, a store holding Friday's /ES rows, and a chain switch."""
    from services.options_svc import scheduler
    reset_fake_bus()
    bus = Bus(fake=True)
    conn = tfm._store()
    tfm._write_futures(conn, tfm.FRI_1000, monkeypatch)
    monkeypatch.setattr(feeds_config, "futures_gamma", lambda: "show")
    monkeypatch.setattr(tfm.gh, "connect", lambda *a, **k: tfm._Shared(conn))
    state = {"now": FRI_1530, "chain": True}
    monkeypatch.setattr(scheduler, "_market_now", lambda: state["now"])
    monkeypatch.setattr(compute, "_take_tick_chain", lambda s: None)
    monkeypatch.setattr(compute._oi_expiries, "grid", lambda *a, **k: {})

    def fetch(symbol):
        if not state["chain"]:
            return None                       # the proxy's 503
        return tfm._fut_chain(symbol, 6000.0, 50.0)

    monkeypatch.setattr(compute, "_gamma_fetch_chain", fetch)
    compute.reset_gamma_history_memo()
    return bus, conn, state, monkeypatch


def _main(bus):
    return bus.cache_get(handlers.CACHE_GAMMA).payload


def _hist(bus, view="GEX"):
    return bus.cache_get(handlers.gamma_history_key(view)).payload


def test_the_key_has_no_slash_and_only_futures_have_one():
    assert handlers.futures_last_good_key("/ES") == "cache:options:gamma_futures_last:ES"
    assert handlers.futures_last_good_key("/nq") == "cache:options:gamma_futures_last:NQ"
    for sym in ("SPY", "$SPX", "/ZZ", "../x", ""):
        assert handlers.futures_last_good_key(sym) is None


@pytest.mark.parametrize("later", [FRI_1630, SAT_1200])
def test_halt_and_weekend_show_the_last_good(env, later):
    bus, _conn, state, _mp = env
    handlers.refresh_gamma(bus, "/ES")
    built = _main(bus)
    assert built["views"] and built["futures_session"] == "2026-12-18"
    state["now"], state["chain"] = later, False
    handlers.refresh_gamma(bus, "/ES")
    shown = _main(bus)
    assert shown["symbol"] == "/ES"
    assert shown["views"], "the halt must not blank the page"
    assert shown["futures_session"] == "2026-12-18"
    assert shown["spot"] == built["spot"]
    assert _hist(bus)["symbol"] == "/ES" and _hist(bus)["rows"]


def test_a_fresh_build_replaces_the_last_good(env):
    bus, conn, state, mp = env
    handlers.refresh_gamma(bus, "/ES")
    tfm._write_futures(conn, dt.datetime(2026, 12, 20, 17, 5, tzinfo=CT), mp)
    mp.setattr(feeds_config, "futures_gamma", lambda: "show")
    state["now"] = SUN_1710
    handlers.refresh_gamma(bus, "/ES")
    assert _main(bus)["futures_session"] == "2026-12-21"
    state["chain"] = False
    handlers.refresh_gamma(bus, "/ES")
    assert _main(bus)["futures_session"] == "2026-12-21"
    kept = bus.cache_get(handlers.futures_last_good_key("/ES")).payload
    assert kept["futures_session"] == "2026-12-21"


def test_no_last_good_is_the_empty_view(env):
    bus, _conn, state, _mp = env
    state["chain"] = False
    handlers.refresh_gamma(bus, "/ES")
    assert _main(bus)["views"] == {} and _main(bus)["symbol"] == "/ES"


def test_an_equity_keeps_no_last_good_and_blanks_as_before(env):
    bus, _conn, state, _mp = env
    handlers.refresh_gamma(bus, "SPY")
    state["chain"] = False
    handlers.refresh_gamma(bus, "SPY")
    assert _main(bus)["views"] == {}
    assert bus.cache_get("cache:options:gamma_futures_last:SPY") is None


def test_another_futures_last_good_is_never_served(env):
    bus, _conn, state, _mp = env
    handlers.refresh_gamma(bus, "/ES")
    state["chain"] = False
    handlers.refresh_gamma(bus, "/NQ")
    assert _main(bus)["symbol"] == "/NQ" and _main(bus)["views"] == {}


def test_no_public_reader_names_the_key():
    """Private only: no webgui module (the public process builds from the
    same pages) reads the futures last-good key."""
    from pathlib import Path
    root = Path(__file__).resolve().parents[3] / "webgui"
    hits = [p for p in root.rglob("*.py")
            if "tests" not in p.parts
            and "gamma_futures_last" in p.read_text(encoding="utf-8", errors="ignore")]
    assert hits == []
