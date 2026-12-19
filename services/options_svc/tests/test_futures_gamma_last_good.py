"""A future's Gamma page at the 16:00-17:00 halt and over the weekend.

The proxy refuses a /ES or /NQ chain whenever the future is not trading (a 503
after ``[futures] stale_sec``), and a snapshot needs a chain to build. So each
futures snapshot that builds is kept in Redis (``futures_last_good_key``) and
served, unchanged and with its ``futures_session``, while the future is not
trading (outside ``market_calendar.in_futures_window``). Inside the window an
empty build stays empty: the honest blank, never an unlabelled old picture.
An equity is unchanged.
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
    state["now"] = dt.datetime(2026, 12, 21, 16, 30, tzinfo=CT)   # Monday's halt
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


# -- Ruling K: the stand-in is only for when the future is not trading --------

THU_1630 = dt.datetime(2026, 12, 17, 16, 30, tzinfo=CT)   # the daily halt
TUE_1000 = dt.datetime(2026, 12, 22, 10, 0, tzinfo=CT)    # Globex trading


def _kept(bus):
    env = bus.cache_get(handlers.futures_last_good_key("/ES"))
    return env.payload if env is not None else None


def _seed_last_good(bus, session="2026-12-17"):
    snap = {"symbol": "/ES", "views": {"GEX": {"rows": [1]}},
            "futures_session": session, "spot": 6000.0}
    bus.cache_set(handlers.futures_last_good_key("/ES"), snap)
    return snap


@pytest.mark.parametrize("now", [THU_1630, SAT_1200])
def test_outside_the_window_the_last_good_stands_in(now):
    reset_fake_bus()
    bus = Bus(fake=True)
    seeded = _seed_last_good(bus)
    got = handlers._futures_last_good(bus, "/ES", {"symbol": "/ES", "views": {}},
                                      now=now)
    assert got == seeded


def test_inside_the_window_an_empty_build_stays_empty():
    reset_fake_bus()
    bus = Bus(fake=True)
    seeded = _seed_last_good(bus)
    empty = {"symbol": "/ES", "views": {}}
    got = handlers._futures_last_good(bus, "/ES", empty, now=TUE_1000)
    assert got["views"] == {}, "an in-session gap must show the honest blank"
    assert _kept(bus) == seeded, "the last good must not be overwritten"


def test_inside_the_window_a_build_still_refreshes_the_last_good():
    reset_fake_bus()
    bus = Bus(fake=True)
    _seed_last_good(bus)
    fresh = {"symbol": "/ES", "views": {"GEX": {"rows": [2]}},
             "futures_session": "2026-12-22", "spot": 6100.0}
    got = handlers._futures_last_good(bus, "/ES", fresh, now=TUE_1000)
    assert got == fresh
    assert _kept(bus) == fresh


def test_refresh_gamma_in_session_with_a_refused_chain_is_blank(env):
    """The page path: built Friday 15:30, then the chain is refused Tuesday
    10:00 while Globex trades -- the page is blank, not Friday's picture."""
    bus, _conn, state, _mp = env
    handlers.refresh_gamma(bus, "/ES")
    state["now"], state["chain"] = TUE_1000, False
    handlers.refresh_gamma(bus, "/ES")
    assert _main(bus)["views"] == {}
    assert _kept(bus)["futures_session"] == "2026-12-18"


def test_known_limit_expiry_day_hour_after_settle_has_no_stand_in():
    """The documented known-limit hour: Fri 2026-12-18 15:30 CT, after
    ``settle_time`` on the quarterly expiry session, the proxy refuses /ES.
    It is inside the Globex window, so no last good stands in: the page is
    blank until the 16:00 halt."""
    reset_fake_bus()
    bus = Bus(fake=True)
    seeded = _seed_last_good(bus)
    got = handlers._futures_last_good(bus, "/ES", {"symbol": "/ES", "views": {}},
                                      now=FRI_1530)
    assert got["views"] == {}
    assert _kept(bus) == seeded
