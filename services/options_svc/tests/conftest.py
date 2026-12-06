# services/options_svc/tests/conftest.py
import datetime as _dt
import sqlite3 as _sqlite3
import sys as _sys

import pytest

from services.options_svc import compute, handlers
from shared import market_calendar as mc


@pytest.fixture(autouse=True)
def _site_ideas_into_tmp(monkeypatch, tmp_path):
    """A posted trade idea is also written into the public site tree
    (``site_ideas.SITE_ROOT`` = deploy/site). Every test that posts would otherwise
    write cards and ideas.json into this checkout's real deploy/site."""
    from services.options_svc import site_ideas
    monkeypatch.setattr(site_ideas, "SITE_ROOT", tmp_path / "site")


@pytest.fixture(autouse=True)
def _trades_db_into_tmp(monkeypatch, tmp_path):
    """A posted trade idea is also booked into the Paper Ledger (``trades.db``) and
    announced to the proxy's tracker. Every test that posts would otherwise reach
    this checkout's real store (the root conftest refuses it, and the post's
    ledger step would log a degrade instead of booking). The tracker call is
    left real: the root conftest refuses the network and ``track`` logs and
    returns False, which is what a down proxy does."""
    import trades_db
    monkeypatch.setattr(trades_db, "DEFAULT_DB_PATH", tmp_path / "trades.db")
    monkeypatch.setattr(trades_db, "_initialised", set())


@pytest.fixture(autouse=True)
def _operator_toggles_into_tmp(monkeypatch, tmp_path):
    """``set_autoclose`` / ``set_manual_paper_lifecycle`` save the switch to
    ``options-scanner/data/operator_toggles.json``. A test that sends either
    would otherwise write this checkout's real file - and the next test would
    read the switch it left behind."""
    monkeypatch.setattr(handlers, "TOGGLES_PATH", tmp_path / "operator_toggles.json")


@pytest.fixture(autouse=True)
def _no_flow_stream_thread(monkeypatch):
    """``scheduler.loop`` starts the flow-alert stream worker, and several tests
    run that loop. Each would leave a real daemon thread polling for the rest of
    the test process. The worker's own tests call the real ``start`` they kept
    at import (``test_flow_stream._REAL_START``)."""
    import threading
    from services.options_svc import flow_stream
    monkeypatch.setattr(flow_stream, "start", threading.Event)


@pytest.fixture(autouse=True)
def _fresh_flow_sides_state():
    """``flow_sides_tick`` keeps the session's books and flagged contracts in
    module state, and ``run_flow_alerts`` feeds it on every call. Without a
    reset, one handler test's flagged contracts would carry into the next."""
    from services.options_svc import flow_sides_tick
    flow_sides_tick.reset()
    yield
    flow_sides_tick.reset()


@pytest.fixture(autouse=True)
def _no_live_claude(monkeypatch):
    """Neutralize real Claude-client resolution across the whole options_svc suite.

    ``compute._make_analyze_client()`` resolves a real ``anthropic.Anthropic``
    client from the environment / gitignored ``shared/anthropic_key.txt`` — on a
    machine with a real key configured (this dev box has one), any test that
    exercises the ``client = client or _make_analyze_client()`` fallback without
    injecting its own fake client would fire a REAL, BILLED API call. This
    already happened once (the ``_research_news`` no-key test silently made a
    live web-search call). Forcing the resolver to ``None`` makes every test's
    real-client path degrade to the documented no-key behavior — no network,
    regardless of which call site (``gamma_analyze``, ``_research_news``, and
    whatever Task 4 adds next) reaches it. Tests that inject their own fake
    client (the overwhelmingly common case in this file) are unaffected — the
    ``client or _make_analyze_client()`` fallback short-circuits before this
    patched function is ever called. Mirrors ``services/market_svc/tests/conftest.py``.
    """
    monkeypatch.setattr(compute, "_make_analyze_client", lambda: None)
    # The scheduled briefings' Claude Code CLI path spends the SUBSCRIPTION rather
    # than the key, but it is just as real — and on the prod box the CLI and its
    # token are installed. Tests inject their own `run`; the real one must never fire.
    from services.options_svc import claude_cli

    def _no_real_cli(*a, **k):
        raise AssertionError("a test reached the real Claude Code CLI")
    monkeypatch.setattr(claude_cli, "_default_run", _no_real_cli)


@pytest.fixture(autouse=True)
def _no_real_sentiment_bridge(monkeypatch):
    """``regime_filter`` reads ``shared/sentiment_bridge.json`` — gitignored
    machine state: absent in a fresh worktree, days old in a dev checkout, live
    on the prod box. ``compute._rescue_regime`` reaches it from every rescue
    advisory, so without this an advisory's heat and context would depend on the
    machine the suite ran on. "No bridge" is the default; a test that wants a
    regime patches ``regime_filter.evaluate_regime`` or passes its own dict.

    On ``_load_bridge``, not ``BRIDGE_PATH``: ``evaluate_regime(path=BRIDGE_PATH)``
    bound its default at def time, so patching the constant changes nothing.
    """
    import regime_filter
    monkeypatch.setattr(regime_filter, "_load_bridge", lambda path=None: None)


# Wed 2026-08-12, 10:00 CT: a plain trading day inside the 08:00–15:20 CT
# collection window and BEFORE the 2026-08-17 extended-hours activation date.
_RTH_NOW = _dt.datetime(2026, 8, 12, 10, 0, tzinfo=mc.CT)


@pytest.fixture(autouse=True)
def _pin_flow_window_clock(monkeypatch):
    """Pin ``handlers._alert_now`` so the flow-window gate is deterministic.

    ``run_flow_alerts`` / ``publish_flow_skew`` are gated on
    ``handlers._flow_window_open()``, which reads the clock. Without this, every
    test exercising them would pass or fail depending on the hour the suite ran
    (green at 10:00 CT on a weekday, red at midnight or on a Saturday). Pinning
    to a fixed in-window moment makes "the gate is open" the default, matching
    what those tests were written against.

    A test that cares about the gate overrides this by monkeypatching
    ``_alert_now`` (or passing ``now=``) in its own body — a later
    ``monkeypatch.setattr`` wins and is undone LIFO. See
    ``test_flow_alert_window.py``.
    """
    monkeypatch.setattr(handlers, "_alert_now", lambda: _RTH_NOW)


@pytest.fixture(autouse=True)
def _reset_kept_oi_grids():
    """``oi_expiries`` keeps a symbol's wide grid for half an hour; without a
    reset one test's grid would answer the next test that asks for the same
    symbol."""
    from services.options_svc import oi_expiries
    oi_expiries.reset()


@pytest.fixture(autouse=True)
def _reset_hiro_sigma_memo():
    """``handlers._HIRO_SIGMA_MEMO`` is a module-level per-day memo of the HIRO
    prior-session sigma; without a reset one test's sigma would serve the next
    test that happens to share a symbol, date and window."""
    from services.options_svc import handlers as _handlers
    _handlers.reset_hiro_sigma_memo()


@pytest.fixture(autouse=True)
def _in_memory_gex_db(monkeypatch):
    """Give ``gex_history_db.connect`` an EMPTY IN-MEMORY database.

    ``run_flow_alerts`` opens the real ``gex_history.db`` and then reads its
    series behind ``if conn is not None``. That file is gitignored DATA, so on a
    fresh checkout the connect raises, ``conn`` stays None, and the guard
    silently skips the loader the test just monkeypatched — detection sees an
    empty series and the test fails with "lost its alerts".

    The result was a suite that passed or failed on MACHINE STATE: green in a
    checkout that happened to have collected GEX history, red in a fresh worktree
    or on CI. Exactly the same class of problem as ``_pin_flow_window_clock``
    above, which pins the clock so tests do not depend on the hour they run.

    An in-memory DB with the real schema is the honest stand-in: connect
    succeeds, so patched loaders are actually reached, and a test that does NOT
    patch one reads a genuinely empty table instead of a machine's leftovers.
    Tests that fake the whole module via ``sys.modules`` are unaffected — their
    ``setitem`` replaces the module this fixture patched.
    """
    try:
        import gex_history_db as gh
    except Exception:                                   # pragma: no cover
        return                                          # nothing to patch

    def _connect(read_only: bool = False):
        conn = _sqlite3.connect(":memory:", isolation_level=None)
        try:
            gh.init_schema(conn)
        except Exception:                               # pragma: no cover
            pass
        return conn

    monkeypatch.setattr(gh, "connect", _connect)
    # handlers imports it lazily INSIDE the function, so the patch has to land on
    # the module object every later `import gex_history_db` resolves to.
    if "gex_history_db" in _sys.modules:
        monkeypatch.setattr(_sys.modules["gex_history_db"], "connect", _connect,
                            raising=False)


@pytest.fixture(autouse=True)
def _x_posts_log_in_tmp(tmp_path, monkeypatch):
    """Every X attempt (a trade idea, a report, a /x post) appends to
    ``x_posts.jsonl``; a test that forgot its own patch would write into the
    checkout's real log. Per-test patches still win (they run later)."""
    from shared.notify import x_post
    monkeypatch.setattr(x_post, "X_POSTS_LOG", tmp_path / "x_posts.jsonl")


@pytest.fixture(autouse=True)
def _meta_posts_log_in_tmp(tmp_path, monkeypatch):
    """The same for ``meta_posts.jsonl``: every trade idea with a page tries
    Facebook and Instagram, and even a refusal appends a line."""
    from shared.notify import meta_post
    monkeypatch.setattr(meta_post, "META_POSTS_LOG", tmp_path / "meta_posts.jsonl")


class _NoExpirationList:
    """A non-200 proxy response: ``option_expirations`` reads it as ``[]``."""
    status_code = 503

    def json(self):
        return {}


@pytest.fixture(autouse=True)
def _no_live_expiration_list(monkeypatch):
    """Task 1's grouped fetch lists expirations first; unstubbed, every scan test
    makes a live expirationchain call, which on the VPS reaches Schwab."""
    # On the shared CLIENT, not ``compute.option_expirations``: a test that stubs
    # either one still wins, since its own setattr runs after this. With no list
    # a scan takes the single-fetch fallback those tests were written against.
    monkeypatch.setattr(compute._proxy.schwab_py_client, "get_option_expirations",
                        lambda symbol: _NoExpirationList(), raising=False)


# ── The Strategy Finder's whole-chain scan (2026-09-14) ──────────────────────
# Expiries at DTE 3 (under the 7-day front floor), 10 and 38 (a calendar pair
# 28 days apart), 14 (inside the 10's 7-day gap, so too near to be its back
# month, yet a front of its own) and 400 (the long end no DTE max used to reach).
SCAN_ENV_DTES = (3, 10, 14, 38, 400)


def _whole_chain(dtes=SCAN_ENV_DTES, spot=540.0, delta_iv=0.18, price_iv=0.234,
                 lo=400.0, hi=700.0, step=2.5):
    """A symmetric Black-Scholes chain whose marks are priced RICH: at
    ``price_iv`` (1.3x) against deltas at ``delta_iv``. A flat, fairly priced
    chain builds no credit spread at all - ``screen_spreads``'s edge floor wants
    credit/width above |delta| - and only the rich marks give the real engine
    PCS and CCS on more than one expiry. $2.50 strikes, because a $5 width at
    540 cannot be sized under the $250 per-trade cap."""
    import datetime as dt

    import options_calculator as oc

    calls, puts = {}, {}
    for dte in dtes:
        key = f"{(dt.date.today() + dt.timedelta(days=dte)).isoformat()}:{dte}"
        T = dte / 365.0
        calls[key], puts[key] = {}, {}
        n = int(round((hi - lo) / step))
        for i in range(n + 1):
            k = lo + i * step
            for kind, m in (("call", calls[key]), ("put", puts[key])):
                mark = round(max(oc.bs_price(spot, k, T, oc.RISK_FREE_RATE, price_iv, kind),
                                 0.05), 2)
                m[f"{k}"] = [{
                    "delta": round(oc.bs_delta(spot, k, T, oc.RISK_FREE_RATE, delta_iv, kind), 4),
                    "mark": mark, "bid": round(max(mark - 0.05, 0.01), 2),
                    "ask": round(mark + 0.05, 2), "theta": -0.05, "vega": 0.30,
                    "gamma": 0.01, "volatility": price_iv * 100.0,
                    "totalVolume": 1000, "openInterest": 5000}]
    return {"underlyingPrice": spot, "callExpDateMap": calls, "putExpDateMap": puts}


@pytest.fixture
def scan_env(monkeypatch):
    """``swing_scan`` over :func:`_whole_chain` with every non-chain input
    stubbed, the quality cut off, and the REAL builders and ``screen_spreads``.

    Exposes ``chain``, ``ssn`` (strategy_scanner), ``spot``, ``atm_iv`` (the
    value swing_scan derives from the stubbed $5.00 daily move), ``nearest``
    (the DTE-3 expiry) and ``exp_by_dte``."""
    import math
    import types

    import strategy_scanner as ssn

    chain = _whole_chain()
    spot, daily_move = 540.0, 5.0
    monkeypatch.setattr(compute, "fetch_scan_chain", lambda symbol, dte_max, **_: (chain, 0))
    monkeypatch.setattr(compute._proxy.schwab_client, "get_quote",
                        lambda symbol: {"last": spot})
    monkeypatch.setattr(compute.se, "fetch_price_history", lambda client, symbol: {"h": 1})
    monkeypatch.setattr(compute.se, "calc_technicals",
                        lambda hist: {"trend": "NEUTRAL", "rsi14": 50,
                                      "price": spot, "sma20": spot})
    monkeypatch.setattr(compute, "run_iv_analysis",
                        lambda client, symbol, price=None, hist=None, chain=None:
                        {"iv_rank": 50.0,
                         "expected_moves": {"daily": {"move_dollars": daily_move}}})
    # The liquidity gate skips its volume and spread checks outside market hours;
    # pinned so the spread set does not depend on the hour the suite runs.
    monkeypatch.setattr(compute.se, "_is_options_market_open", lambda: False)
    monkeypatch.setattr(compute, "SWING_MIN_SCORE", 0.0)
    monkeypatch.setattr(compute, "SWING_EXCLUDED_GRADES", ())
    exp_by_dte = {int(k.split(":")[1]): k.split(":")[0] for k in chain["callExpDateMap"]}
    return types.SimpleNamespace(
        chain=chain, ssn=ssn, spot=spot, atm_iv=daily_move * math.sqrt(365.0) / spot,
        nearest=exp_by_dte[min(exp_by_dte)], exp_by_dte=exp_by_dte)


@pytest.fixture(autouse=True)
def _no_resting_symbols_between_tests():
    """``gex_collector`` remembers symbols whose chain listed nothing and leaves
    them out of later polls. That memory is module state; one test's empty chain
    must not make another test's poll skip a symbol."""
    try:
        import gex_collector
    except ImportError:          # the engine folder is not on the path yet
        yield
        return
    gex_collector.reset_nothing_listed()
    yield
    gex_collector.reset_nothing_listed()



@pytest.fixture(autouse=True)
def _empty_chain_cache():
    """The repricer's chains are shared across mark passes for the mark's age
    limit (audit API-04), so a chain one test fetched would otherwise reach the
    next. Each test starts with none."""
    import signal_repricer
    import strategy_scanner
    signal_repricer.clear_chain_cache()
    strategy_scanner.clear_parse_cache()      # audit EF-04, the same reason
    yield
    signal_repricer.clear_chain_cache()
    strategy_scanner.clear_parse_cache()
