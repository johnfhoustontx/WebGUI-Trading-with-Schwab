"""Tests for the rescue integration layer in compute (Task 6.1).

``_make_leg_pricer`` / ``compute_rescue`` / ``assess_open_positions`` wire the
pure ``rescue`` engine to the live data path (option chains, signal_repricer,
gamma_snapshot, paper_account_db). The heavy deps are monkeypatched so these
tests never touch a proxy or the paper DB — mirroring the patterns in
``test_compute.py`` (monkeypatch the engine names / ``_proxy``).
"""
import pytest

from services.options_svc import compute, rescue
from shared.contracts.options import RescueAdvisory


def _pos(**kw):
    base = dict(position_id=7, symbol="SPY", strategy="PCS",
                short_strike=500.0, long_strike=495.0, call_short=None,
                call_long=None, width=5.0, expiration="2099-07-31",
                entry_credit=1.00, quantity=2, max_loss_total=800.0,
                status="OPEN", current_value=2.50, unrealized_pnl=-300.0,
                current_short_delta=0.35)
    base.update(kw)
    return base


def _mark(**kw):
    base = dict(current_value=2.50, unrealized_pnl=-300.0,
                current_underlying=501.0, current_short_delta=0.35,
                error=None)
    base.update(kw)
    return base


# ── _make_leg_pricer ─────────────────────────────────────────────────────────

def _fake_chain(strike, bid, ask, right="PUT", expiry="2099-07-31"):
    map_key = "putExpDateMap" if right == "PUT" else "callExpDateMap"
    return {
        map_key: {
            f"{expiry}:30": {
                f"{strike:.1f}": [{"bid": bid, "ask": ask}],
            }
        }
    }


def test_make_leg_pricer_returns_mid(monkeypatch):
    chain = _fake_chain(495.0, 1.00, 1.50)
    monkeypatch.setattr(compute, "_fetch_chain_for_expiry",
                        lambda symbol, expiry: chain)
    price_leg = compute._make_leg_pricer("SPY")
    assert price_leg("SPY", "2099-07-31", "PUT", 495.0) == 1.25


def test_make_leg_pricer_none_on_missing(monkeypatch):
    monkeypatch.setattr(compute, "_fetch_chain_for_expiry",
                        lambda symbol, expiry: _fake_chain(495.0, 1.0, 1.5))
    price_leg = compute._make_leg_pricer("SPY")
    # strike not in chain -> None
    assert price_leg("SPY", "2099-07-31", "PUT", 999.0) is None


def test_make_leg_pricer_none_on_chain_fail(monkeypatch):
    monkeypatch.setattr(compute, "_fetch_chain_for_expiry",
                        lambda symbol, expiry: None)
    price_leg = compute._make_leg_pricer("SPY")
    assert price_leg("SPY", "2099-07-31", "PUT", 495.0) is None


def test_make_leg_pricer_lists_the_symbol_expiries_once(monkeypatch):
    # The roll builders snap their +30 days to one of these (rescue._roll_expiry).
    calls = []
    monkeypatch.setattr(compute, "option_expirations",
                        lambda api: calls.append(api) or ["2099-07-31", "2099-08-28"])
    price_leg = compute._make_leg_pricer("SPY")
    assert price_leg.listed_expiries("SPY") == ["2099-07-31", "2099-08-28"]
    assert price_leg.listed_expiries("SPY") == ["2099-07-31", "2099-08-28"]
    assert calls == ["SPY"]


def test_make_leg_pricer_listed_expiries_empty_on_failure(monkeypatch):
    def boom(api):
        raise RuntimeError("proxy down")
    monkeypatch.setattr(compute, "option_expirations", boom)
    assert compute._make_leg_pricer("SPY").listed_expiries("SPY") == []


def test_make_leg_pricer_caches_per_expiry(monkeypatch):
    calls = {"n": 0}

    def _fetch(symbol, expiry):
        calls["n"] += 1
        return _fake_chain(495.0, 1.0, 1.5)

    monkeypatch.setattr(compute, "_fetch_chain_for_expiry", _fetch)
    price_leg = compute._make_leg_pricer("SPY")
    price_leg("SPY", "2099-07-31", "PUT", 495.0)
    price_leg("SPY", "2099-07-31", "PUT", 495.0)
    assert calls["n"] == 1  # cached per expiry


# ── compute_rescue ───────────────────────────────────────────────────────────

def _patch_happy(monkeypatch, position=None, reprice=None):
    position = position if position is not None else _pos()
    reprice = reprice if reprice is not None else {
        "current_value": 2.50, "unrealized_pnl": -300.0,
        "current_underlying": 501.0, "current_short_delta": 0.35,
        "error": None,
    }
    monkeypatch.setattr(compute, "_load_position", lambda pid: position)
    monkeypatch.setattr(compute, "reprice_swing", lambda trade, client, today=None: reprice)
    monkeypatch.setattr(compute, "_light_gex_context",
                        lambda symbol: {"spot": 501.0, "views": {
                            "GEX": {"flip": 505.0, "walls": [490.0, 510.0]}}})
    monkeypatch.setattr(compute, "_rescue_regime", lambda: None)
    monkeypatch.setattr(compute, "_make_leg_pricer", lambda symbol: (lambda *a, **k: 1.0))


def test_compute_rescue_happy_path(monkeypatch):
    _patch_happy(monkeypatch)
    result = compute.compute_rescue(7)
    assert result.get("error") is None
    # validates as the contract
    adv = RescueAdvisory(**result)
    assert adv.position_id == 7
    assert adv.symbol == "SPY"
    assert adv.state in ("ok", "watch", "tested", "critical")
    assert isinstance(adv.heat, float)
    assert adv.candidates, "expected non-empty candidate list"
    assert any(c.action == "close" for c in adv.candidates)


def test_compute_rescue_position_not_found(monkeypatch):
    monkeypatch.setattr(compute, "_load_position", lambda pid: None)
    result = compute.compute_rescue(999)
    assert "error" in result and result["error"]


def test_compute_rescue_defensive_on_reprice_raise(monkeypatch):
    monkeypatch.setattr(compute, "_load_position", lambda pid: _pos())

    def _boom(*a, **k):
        raise RuntimeError("proxy down")

    monkeypatch.setattr(compute, "reprice_swing", _boom)
    monkeypatch.setattr(compute, "_light_gex_context", lambda symbol: None)
    monkeypatch.setattr(compute, "_rescue_regime", lambda: None)
    monkeypatch.setattr(compute, "_make_leg_pricer", lambda symbol: (lambda *a, **k: None))
    result = compute.compute_rescue(7)
    # Must not raise; falls back to stored marks OR returns an error dict.
    assert isinstance(result, dict)
    # if it produced an advisory it must validate; either way it never raises
    if result.get("error") is None:
        RescueAdvisory(**result)


def test_compute_rescue_gamma_none_ok(monkeypatch):
    _patch_happy(monkeypatch)
    monkeypatch.setattr(compute, "_light_gex_context", lambda symbol: None)
    result = compute.compute_rescue(7)
    assert result.get("error") is None
    RescueAdvisory(**result)


def test_compute_rescue_drops_one_bad_candidate_not_whole_advisory(monkeypatch):
    # one valid candidate + one invalid (None leg price) -> advisory still
    # returns the valid one (per-candidate construction = defense in depth).
    _patch_happy(monkeypatch)

    def _candidates(*a, **k):
        return [
            {"action": "close", "label": "Close", "apply_kind": "execute",
             "gross_cash": -100.0, "commission": 1.3, "net_cash": -101.3},
            {"action": "roll_down", "label": "Roll", "apply_kind": "execute",
             "gross_cash": 0.0, "commission": 2.6, "net_cash": -2.6,
             "est_fill_legs": [{"side": "BUY", "right": "PUT",
                                "strike": 500.0, "price": None}]},
        ]

    monkeypatch.setattr(compute, "_rescue_candidates", _candidates)
    result = compute.compute_rescue(7)
    assert "error" not in result or result.get("candidates")
    actions = [c["action"] for c in result["candidates"]]
    assert "close" in actions and "roll_down" not in actions


def test_compute_rescue_falls_back_to_snapshot_spot(monkeypatch):
    # reprice supplies NO underlying (off-hours / quote gap) but a valid
    # value/delta; the gamma snapshot's live ``spot`` must fill it in.
    _patch_happy(monkeypatch, reprice={
        "current_value": 2.50, "unrealized_pnl": -300.0,
        "current_underlying": 0.0, "current_short_delta": 0.35,
        "error": None,
    })
    monkeypatch.setattr(compute, "_light_gex_context",
                        lambda symbol: {"spot": 126.0, "views": {
                            "GEX": {"flip": 130.0, "walls": [120.0, 132.0]}}})
    result = compute.compute_rescue(7)
    assert result.get("error") is None
    assert result["mark"]["underlying"] == 126.0


def test_compute_rescue_reprice_underlying_wins_over_snapshot(monkeypatch):
    # when reprice DOES provide a real underlying it must win over snap spot.
    _patch_happy(monkeypatch, reprice={
        "current_value": 2.50, "unrealized_pnl": -300.0,
        "current_underlying": 501.0, "current_short_delta": 0.35,
        "error": None,
    })
    monkeypatch.setattr(compute, "_light_gex_context",
                        lambda symbol: {"spot": 126.0, "views": {
                            "GEX": {"flip": 130.0, "walls": [120.0, 132.0]}}})
    result = compute.compute_rescue(7)
    assert result.get("error") is None
    assert result["mark"]["underlying"] == 501.0


# ── compute_rescue(source="captured") ────────────────────────────────────────

def _captured_signal(**kw):
    base = dict(signal_id="SIG1", scanner_type="swing", symbol="SPY",
                strategy="PCS", short_strike=500.0, long_strike=495.0,
                call_short=None, call_long=None, width=5.0,
                expiration="2099-07-31", entry_credit=1.00, quantity=2)
    base.update(kw)
    return base


def _patch_captured_happy(monkeypatch, signal=None, reprice=None):
    signal = signal if signal is not None else _captured_signal()
    reprice = reprice if reprice is not None else {
        "current_value": 2.50, "unrealized_pnl": -300.0,
        "current_underlying": 501.0, "current_short_delta": 0.35,
        "error": None,
    }
    import sys as _sys
    import types as _types
    monkeypatch.setitem(_sys.modules, "signal_db",
                        _types.SimpleNamespace(get_signal=lambda sid: signal))
    monkeypatch.setattr(compute, "reprice_swing", lambda trade, client, today=None: reprice)
    monkeypatch.setattr(compute, "_light_gex_context",
                        lambda symbol: {"spot": 501.0, "views": {
                            "GEX": {"flip": 505.0, "walls": [490.0, 510.0]}}})
    monkeypatch.setattr(compute, "_rescue_regime", lambda: None)
    monkeypatch.setattr(compute, "_make_leg_pricer", lambda symbol: (lambda *a, **k: 1.0))


def test_compute_rescue_captured_advisory_only(monkeypatch):
    _patch_captured_happy(monkeypatch)
    result = compute.compute_rescue("SIG1", source="captured")
    assert result.get("error") is None
    adv = RescueAdvisory(**result)
    assert adv.position_id == "SIG1"
    assert adv.source == "captured"
    assert adv.symbol == "SPY"
    assert adv.candidates, "expected non-empty candidate list"
    # EVERY candidate is advisory (no executable paper position).
    assert all(c.apply_kind == "advisory" for c in adv.candidates)


def test_compute_rescue_captured_signal_not_found(monkeypatch):
    import sys as _sys
    import types as _types
    monkeypatch.setitem(_sys.modules, "signal_db",
                        _types.SimpleNamespace(get_signal=lambda sid: None))
    result = compute.compute_rescue("nope", source="captured")
    assert "error" in result and result["error"]


def test_compute_rescue_captured_strategy_from_type(monkeypatch):
    """A signal carrying only ``type`` (no ``strategy``) maps to strategy."""
    sig = _captured_signal(strategy=None)
    sig["type"] = "CCS"
    sig["short_strike"] = 500.0
    sig["long_strike"] = 505.0
    sig["call_short"] = 500.0
    sig["call_long"] = 505.0
    _patch_captured_happy(monkeypatch, signal=sig)
    result = compute.compute_rescue("SIG1", source="captured")
    assert result.get("error") is None
    adv = RescueAdvisory(**result)
    assert adv.strategy == "CCS"


def test_compute_rescue_paper_path_unchanged_source_paper(monkeypatch):
    """The default paper path still works and carries source='paper'."""
    _patch_happy(monkeypatch)
    result = compute.compute_rescue(7)
    assert result.get("error") is None
    adv = RescueAdvisory(**result)
    assert adv.position_id == 7
    assert adv.source == "paper"


# ── compute_rescue_adhoc ─────────────────────────────────────────────────────

def _patch_adhoc_happy(monkeypatch, reprice=None):
    reprice = reprice if reprice is not None else {
        "current_value": 2.50, "unrealized_pnl": -300.0,
        "current_underlying": 501.0, "current_short_delta": 0.35,
        "error": None,
    }
    monkeypatch.setattr(compute, "reprice_swing", lambda trade, client, today=None: reprice)
    monkeypatch.setattr(compute, "_light_gex_context",
                        lambda symbol: {"spot": 501.0, "views": {
                            "GEX": {"flip": 505.0, "walls": [490.0, 510.0]}}})
    monkeypatch.setattr(compute, "_rescue_regime", lambda: None)
    monkeypatch.setattr(compute, "_make_leg_pricer", lambda symbol: (lambda *a, **k: 1.0))


def _adhoc_spec(**kw):
    base = dict(symbol="SPY", strategy="PCS", short_strike=500.0,
                long_strike=495.0, call_short=None, call_long=None,
                expiration="2099-07-31", quantity=2, entry_credit=1.00)
    base.update(kw)
    return base


def test_compute_rescue_adhoc_happy_path(monkeypatch):
    _patch_adhoc_happy(monkeypatch)
    result = compute.compute_rescue_adhoc(_adhoc_spec())
    assert result.get("error") is None
    adv = RescueAdvisory(**result)
    assert adv.position_id == "adhoc"
    assert adv.source == "adhoc"
    assert adv.symbol == "SPY"
    assert adv.strategy == "PCS"
    assert adv.candidates, "expected non-empty candidate list"
    # advisory-only (no executable paper position)
    assert all(c.apply_kind == "advisory" for c in adv.candidates)


def test_every_choice_says_what_the_whole_trade_can_still_make_or_lose(monkeypatch):
    """Sold 500/495 twice for 1.00 (+$200): holding can keep the 200 or lose
    800, and a close locks the opening cash plus the closing cash."""
    _patch_adhoc_happy(monkeypatch)
    result = compute.compute_rescue_adhoc(_adhoc_spec())
    assert (result["hold"]["worst"], result["hold"]["best"]) == (-800.0, 200.0)
    by_action = {c["action"]: c for c in result["candidates"]}
    close = by_action["close"]
    assert close["outcome"]["locked"] == pytest.approx(200.0 + close["net_cash"])
    # the stub pricer has no chain, so there is no volatility: dollars, no chance
    assert result["hold"]["chance_profit"] is None
    assert RescueAdvisory(**result).hold == result["hold"]


def test_the_chance_of_profit_reads_the_chains_own_volatility(monkeypatch):
    chain = {"putExpDateMap": {"2099-07-31:9": {
        "500.0": [{"bid": 2.4, "ask": 2.6, "volatility": 22.0}],
        "495.0": [{"bid": 0.9, "ask": 1.1, "volatility": 24.0}]}}}
    monkeypatch.setattr(compute, "reprice_swing", lambda trade, client, today=None: {
        "current_value": 2.50, "unrealized_pnl": -300.0, "current_underlying": 501.0,
        "current_short_delta": 0.35, "error": None})
    monkeypatch.setattr(compute, "_light_gex_context", lambda symbol: {"spot": 501.0})
    monkeypatch.setattr(compute, "_rescue_regime", lambda: None)
    monkeypatch.setattr(compute, "_fetch_chain_for_expiry",
                        lambda symbol, expiry, **kw: chain)
    monkeypatch.setattr(compute, "option_expirations", lambda symbol: ["2099-07-31"])
    result = compute.compute_rescue_adhoc(_adhoc_spec())
    chance = result["hold"]["chance_profit"]
    assert chance is not None and 0.0 < chance < 1.0
    assert result["hold"]["chance_beats_close"] >= chance


def test_a_credit_spread_gets_one_condor_or_butterfly_verdict(monkeypatch):
    """Both conversions are on the menu, so the advisory says which fits, reads
    the dealer levels only when the chain's net gamma is real, and puts its
    pick first."""
    quotes = lambda lo: {  # noqa: E731
        f"{k:.1f}": [{"bid": p - 0.05, "ask": p + 0.05, "volatility": 22.0}]
        for k, p in ((490.0, lo), (495.0, 2.0), (500.0, 3.5), (505.0, 2.2), (510.0, 1.1))}
    chain = {"putExpDateMap": {"2099-07-31:9": quotes(1.0)},
             "callExpDateMap": {"2099-07-31:9": quotes(9.0)}}
    monkeypatch.setattr(compute, "reprice_swing", lambda trade, client, today=None: {
        "current_value": 2.50, "unrealized_pnl": -300.0, "current_underlying": 501.0,
        "current_short_delta": 0.35, "error": None})
    snap = {"spot": 501.0, "views": {"GEX": {"flip": 495.0, "walls": [480.0, 520.0],
                                              "net_total": 4e6}}}
    monkeypatch.setattr(compute, "_light_gex_context", lambda symbol: snap)
    monkeypatch.setattr(compute, "_rescue_regime", lambda: None)
    monkeypatch.setattr(compute, "_income_earnings", lambda symbol: ("none", None))
    monkeypatch.setattr(compute, "_fetch_chain_for_expiry",
                        lambda symbol, expiry, **kw: chain)
    monkeypatch.setattr(compute, "option_expirations", lambda symbol: ["2099-07-31"])
    result = compute.compute_rescue_adhoc(_adhoc_spec())
    verdict = result["verdict"]
    assert verdict["lean"] == "butterfly" and verdict["expected"]["condor"] is not None
    assert RescueAdvisory(**result).verdict == verdict
    actions = [c["action"] for c in result["candidates"]]
    if verdict["pick"]:
        other = {"convert_ic": "convert_butterfly", "convert_butterfly": "convert_ic"}
        assert actions.index(verdict["action"]) < actions.index(other[verdict["action"]])
    snap["views"]["GEX"]["net_total"] = 0.0
    assert compute.compute_rescue_adhoc(_adhoc_spec())["verdict"]["lean"] is None


def test_no_verdict_on_a_menu_without_both(monkeypatch):
    _patch_adhoc_happy(monkeypatch)
    monkeypatch.setattr(compute, "_make_leg_pricer", lambda symbol: (lambda *a, **k: None))
    assert compute.compute_rescue_adhoc(_adhoc_spec())["verdict"] is None


def test_compute_rescue_adhoc_ic_requires_call_legs(monkeypatch):
    _patch_adhoc_happy(monkeypatch)
    spec = _adhoc_spec(strategy="IC", call_short=None, call_long=None)
    result = compute.compute_rescue_adhoc(spec)
    assert "error" in result and result["error"]


def test_compute_rescue_adhoc_ic_happy(monkeypatch):
    _patch_adhoc_happy(monkeypatch)
    spec = _adhoc_spec(strategy="IC", short_strike=490.0, long_strike=485.0,
                       call_short=510.0, call_long=515.0)
    result = compute.compute_rescue_adhoc(spec)
    assert result.get("error") is None
    adv = RescueAdvisory(**result)
    assert adv.strategy == "IC"


def test_compute_rescue_adhoc_missing_short_strike(monkeypatch):
    _patch_adhoc_happy(monkeypatch)
    spec = _adhoc_spec()
    del spec["short_strike"]
    result = compute.compute_rescue_adhoc(spec)
    assert "error" in result and result["error"]


def test_compute_rescue_adhoc_bad_strategy(monkeypatch):
    _patch_adhoc_happy(monkeypatch)
    # BULL_CALL (debit vertical) is out of scope for both the spread and single
    # paths -> still errors. (LONG_CALL is now a SUPPORTED single strategy.)
    result = compute.compute_rescue_adhoc(_adhoc_spec(strategy="BULL_CALL"))
    assert "error" in result and result["error"]


def test_compute_rescue_adhoc_missing_symbol(monkeypatch):
    _patch_adhoc_happy(monkeypatch)
    spec = _adhoc_spec()
    del spec["symbol"]
    result = compute.compute_rescue_adhoc(spec)
    assert "error" in result and result["error"]


def test_compute_rescue_adhoc_coerces_string_numerics(monkeypatch):
    _patch_adhoc_happy(monkeypatch)
    # strikes/qty/credit arrive from a GUI form as strings.
    spec = _adhoc_spec(short_strike="500", long_strike="495",
                       quantity="3", entry_credit="1.25")
    result = compute.compute_rescue_adhoc(spec)
    assert result.get("error") is None
    adv = RescueAdvisory(**result)
    assert adv.symbol == "SPY"
    assert adv.candidates


def test_compute_rescue_adhoc_bad_numeric_errors(monkeypatch):
    _patch_adhoc_happy(monkeypatch)
    result = compute.compute_rescue_adhoc(_adhoc_spec(short_strike="notanumber"))
    assert "error" in result and result["error"]


def test_compute_rescue_adhoc_never_raises(monkeypatch):
    def _boom(*a, **k):
        raise RuntimeError("proxy down")
    monkeypatch.setattr(compute, "reprice_swing", _boom)
    monkeypatch.setattr(compute, "_light_gex_context", lambda symbol: None)
    monkeypatch.setattr(compute, "_rescue_regime", lambda: None)
    monkeypatch.setattr(compute, "_make_leg_pricer", lambda symbol: (lambda *a, **k: None))
    result = compute.compute_rescue_adhoc(_adhoc_spec())
    assert isinstance(result, dict)
    if result.get("error") is None:
        RescueAdvisory(**result)


# ── compute_rescue_adhoc — SINGLE strategies ─────────────────────────────────

def _patch_single_happy(monkeypatch, current_value=1.00, spot=100.0):
    monkeypatch.setattr(compute, "_make_leg_pricer",
                        lambda symbol: (lambda *a, **k: current_value))
    monkeypatch.setattr(compute, "_light_gex_context",
                        lambda symbol: {"spot": spot, "views": {
                            "GEX": {"flip": spot + 3, "walls": [spot - 5, spot + 5]}}})
    monkeypatch.setattr(compute, "_rescue_regime", lambda: None)


def _single_spec(**kw):
    base = dict(symbol="SPY", strategy="LONG_CALL", short_strike=105.0,
                expiration="2099-07-31", quantity=2, entry_credit=-2.50)
    base.update(kw)
    return base


def test_compute_rescue_adhoc_long_call(monkeypatch):
    _patch_single_happy(monkeypatch, spot=95.0)   # OTM long call, underwater
    result = compute.compute_rescue_adhoc(_single_spec(strategy="LONG_CALL"))
    assert result.get("error") is None
    adv = RescueAdvisory(**result)
    assert adv.position_id == "adhoc" and adv.source == "adhoc"
    assert adv.strategy == "LONG_CALL"
    assert adv.candidates
    assert all(c.apply_kind == "advisory" for c in adv.candidates)
    actions = [c.action for c in adv.candidates]
    assert "close" in actions and actions[0] == "close"


def test_compute_rescue_adhoc_long_put(monkeypatch):
    _patch_single_happy(monkeypatch, spot=110.0)
    result = compute.compute_rescue_adhoc(
        _single_spec(strategy="LONG_PUT", short_strike=100.0))
    assert result.get("error") is None
    adv = RescueAdvisory(**result)
    assert adv.strategy == "LONG_PUT"
    assert {c.action for c in adv.candidates} >= {"close"}
    assert all(c.apply_kind == "advisory" for c in adv.candidates)


def test_compute_rescue_adhoc_naked_put(monkeypatch):
    _patch_single_happy(monkeypatch, spot=98.0)   # underlying near/below strike
    result = compute.compute_rescue_adhoc(
        _single_spec(strategy="NAKED_PUT", short_strike=100.0, entry_credit=1.50))
    assert result.get("error") is None
    adv = RescueAdvisory(**result)
    assert adv.strategy == "NAKED_PUT"
    assert adv.candidates
    assert all(c.apply_kind == "advisory" for c in adv.candidates)
    actions = [c.action for c in adv.candidates]
    assert "close" in actions and "buy_protection" in actions


def test_compute_rescue_adhoc_naked_call(monkeypatch):
    _patch_single_happy(monkeypatch, spot=102.0)
    result = compute.compute_rescue_adhoc(
        _single_spec(strategy="NAKED_CALL", short_strike=100.0, entry_credit=1.50))
    assert result.get("error") is None
    adv = RescueAdvisory(**result)
    assert adv.strategy == "NAKED_CALL"
    assert all(c.apply_kind == "advisory" for c in adv.candidates)


def test_compute_rescue_adhoc_single_coerces_strings(monkeypatch):
    _patch_single_happy(monkeypatch)
    result = compute.compute_rescue_adhoc(_single_spec(
        short_strike="105", quantity="3", entry_credit="-2.50"))
    assert result.get("error") is None
    RescueAdvisory(**result)


def test_compute_rescue_adhoc_single_missing_strike(monkeypatch):
    _patch_single_happy(monkeypatch)
    spec = _single_spec()
    del spec["short_strike"]
    result = compute.compute_rescue_adhoc(spec)
    assert "error" in result and result["error"]


def test_compute_rescue_adhoc_single_never_raises(monkeypatch):
    monkeypatch.setattr(compute, "_make_leg_pricer",
                        lambda symbol: (lambda *a, **k: None))
    monkeypatch.setattr(compute, "_light_gex_context", lambda symbol: None)
    monkeypatch.setattr(compute, "_rescue_regime", lambda: None)
    result = compute.compute_rescue_adhoc(_single_spec())
    assert isinstance(result, dict)
    if result.get("error") is None:
        RescueAdvisory(**result)


# ── compute_rescue_adhoc — DEBIT verticals ───────────────────────────────────

def _debit_spec(**kw):
    # call debit: long lower call (100) + short higher call (105); debit paid.
    base = dict(symbol="SPY", strategy="VERT_CALL_DEBIT", long_strike=100.0,
                short_strike=105.0, expiration="2099-07-31", quantity=2,
                entry_credit=-2.00)
    base.update(kw)
    return base


def test_compute_rescue_adhoc_vert_call_debit(monkeypatch):
    _patch_single_happy(monkeypatch, spot=95.0)   # underwater call debit
    result = compute.compute_rescue_adhoc(_debit_spec(strategy="VERT_CALL_DEBIT"))
    assert result.get("error") is None
    adv = RescueAdvisory(**result)
    assert adv.position_id == "adhoc" and adv.source == "adhoc"
    assert adv.strategy == "VERT_CALL_DEBIT"
    assert adv.candidates
    assert all(c.apply_kind == "advisory" for c in adv.candidates)
    actions = [c.action for c in adv.candidates]
    assert "close" in actions and actions[0] == "close"
    # underlying flows through into the published mark.
    assert adv.mark.underlying == 95.0


def test_compute_rescue_adhoc_vert_put_debit(monkeypatch):
    _patch_single_happy(monkeypatch, spot=110.0)  # underwater put debit
    result = compute.compute_rescue_adhoc(
        _debit_spec(strategy="VERT_PUT_DEBIT", long_strike=100.0, short_strike=95.0))
    assert result.get("error") is None
    adv = RescueAdvisory(**result)
    assert adv.strategy == "VERT_PUT_DEBIT"
    assert adv.candidates
    assert all(c.apply_kind == "advisory" for c in adv.candidates)
    assert {c.action for c in adv.candidates} >= {"close"}


def test_compute_rescue_adhoc_debit_coerces_strings(monkeypatch):
    _patch_single_happy(monkeypatch)
    result = compute.compute_rescue_adhoc(_debit_spec(
        long_strike="100", short_strike="105", quantity="3", entry_credit="-2.00"))
    assert result.get("error") is None
    RescueAdvisory(**result)


def test_compute_rescue_adhoc_debit_missing_long_strike(monkeypatch):
    _patch_single_happy(monkeypatch)
    spec = _debit_spec()
    del spec["long_strike"]
    result = compute.compute_rescue_adhoc(spec)
    assert "error" in result and result["error"]


def test_compute_rescue_adhoc_debit_never_raises(monkeypatch):
    monkeypatch.setattr(compute, "_make_leg_pricer",
                        lambda symbol: (lambda *a, **k: None))
    monkeypatch.setattr(compute, "_light_gex_context", lambda symbol: None)
    monkeypatch.setattr(compute, "_rescue_regime", lambda: None)
    result = compute.compute_rescue_adhoc(_debit_spec())
    assert isinstance(result, dict)
    if result.get("error") is None:
        RescueAdvisory(**result)


# ── compute_rescue_adhoc — single-type range structures (condor/butterfly) ────

def _condor_spec(**kw):
    base = dict(symbol="SPY", strategy="CONDOR_CALL", expiration="2099-07-31",
                quantity=2, entry_credit=-2.00,
                legs=[{"right": "CALL", "side": "long", "strike": 95.0, "qty": 1},
                      {"right": "CALL", "side": "short", "strike": 100.0, "qty": 1},
                      {"right": "CALL", "side": "short", "strike": 105.0, "qty": 1},
                      {"right": "CALL", "side": "long", "strike": 110.0, "qty": 1}])
    base.update(kw)
    return base


def _fly_spec(**kw):
    base = dict(symbol="SPY", strategy="BUTTERFLY_PUT", expiration="2099-07-31",
                quantity=1, entry_credit=-1.50,
                legs=[{"right": "PUT", "side": "long", "strike": 110.0, "qty": 1},
                      {"right": "PUT", "side": "short", "strike": 100.0, "qty": 2},
                      {"right": "PUT", "side": "long", "strike": 90.0, "qty": 1}])
    base.update(kw)
    return base


def test_compute_rescue_adhoc_condor_call(monkeypatch):
    _patch_single_happy(monkeypatch, spot=118.0)   # past the upper wing
    result = compute.compute_rescue_adhoc(_condor_spec())
    assert result.get("error") is None
    adv = RescueAdvisory(**result)
    assert adv.position_id == "adhoc" and adv.source == "adhoc"
    assert adv.strategy == "CONDOR_CALL"
    assert adv.candidates
    assert all(c.apply_kind == "advisory" for c in adv.candidates)
    actions = [c.action for c in adv.candidates]
    assert actions[0] == "close"
    assert adv.mark.underlying == 118.0


def test_compute_rescue_adhoc_butterfly_put(monkeypatch):
    _patch_single_happy(monkeypatch, spot=90.0)    # at the lower wing
    result = compute.compute_rescue_adhoc(_fly_spec())
    assert result.get("error") is None
    adv = RescueAdvisory(**result)
    assert adv.strategy == "BUTTERFLY_PUT"
    assert adv.candidates
    assert all(c.apply_kind == "advisory" for c in adv.candidates)
    assert {c.action for c in adv.candidates} >= {"close"}


def test_compute_rescue_adhoc_range_cv_is_positive_long_structure(monkeypatch):
    # non-degenerate pricer: a long call condor priced live must have a POSITIVE
    # structure value (+long −short), so `close` is a CREDIT — pins the cv sign.
    def _pricer(sym, exp, right, strike):
        return {95.0: 13.0, 100.0: 6.0, 105.0: 2.0, 110.0: 0.5}.get(float(strike))
    monkeypatch.setattr(compute, "_make_leg_pricer", lambda symbol: _pricer)
    monkeypatch.setattr(compute, "_light_gex_context",
                        lambda symbol: {"spot": 102.0, "views": {}})
    monkeypatch.setattr(compute, "_rescue_regime", lambda: None)
    result = compute.compute_rescue_adhoc(_condor_spec(quantity=1))
    assert result.get("error") is None
    adv = RescueAdvisory(**result)
    # cv = (13.0 + 0.5) − (6.0 + 2.0) = 5.5 > 0
    assert adv.mark.current_value == 5.5
    close = next(c for c in adv.candidates if c.action == "close")
    assert close.gross_cash == 550.0     # +cv*100*qty, a credit to close


def test_compute_rescue_adhoc_range_coerces_strings(monkeypatch):
    _patch_single_happy(monkeypatch)
    spec = _condor_spec(quantity="2", entry_credit="-2.00",
                        legs=[{"right": "CALL", "side": "long", "strike": "95", "qty": "1"},
                              {"right": "CALL", "side": "short", "strike": "100", "qty": "1"},
                              {"right": "CALL", "side": "short", "strike": "105", "qty": "1"},
                              {"right": "CALL", "side": "long", "strike": "110", "qty": "1"}])
    result = compute.compute_rescue_adhoc(spec)
    assert result.get("error") is None
    RescueAdvisory(**result)


def test_compute_rescue_adhoc_range_missing_legs(monkeypatch):
    _patch_single_happy(monkeypatch)
    spec = _condor_spec()
    spec["legs"] = []
    result = compute.compute_rescue_adhoc(spec)
    assert "error" in result and result["error"]


def test_compute_rescue_adhoc_range_never_raises(monkeypatch):
    monkeypatch.setattr(compute, "_make_leg_pricer",
                        lambda symbol: (lambda *a, **k: None))
    monkeypatch.setattr(compute, "_light_gex_context", lambda symbol: None)
    monkeypatch.setattr(compute, "_rescue_regime", lambda: None)
    result = compute.compute_rescue_adhoc(_fly_spec())
    assert isinstance(result, dict)
    if result.get("error") is None:
        RescueAdvisory(**result)


# ── assess_open_positions ────────────────────────────────────────────────────

def test_assess_open_positions_counts(monkeypatch):
    benign = _pos(position_id=1, current_underlying=520.0,
                  current_short_delta=0.10, unrealized_pnl=50.0,
                  current_value=0.5)
    tested = _pos(position_id=2, current_underlying=500.5,
                  current_short_delta=0.40, unrealized_pnl=-300.0,
                  current_value=2.5)
    monkeypatch.setattr(compute, "_load_open_positions",
                        lambda: [benign, tested])
    out = compute.assess_open_positions()
    assert set(out["per_position"].keys()) == {1, 2}
    summ = out["summary"]
    assert summ["n_tested"] >= 1
    assert 2 in summ["position_ids"]
    # each per-position entry has state + heat
    for pid, info in out["per_position"].items():
        assert "state" in info and "heat" in info


def test_assess_open_positions_defensive(monkeypatch):
    def _boom():
        raise RuntimeError("db gone")

    monkeypatch.setattr(compute, "_load_open_positions", _boom)
    out = compute.assess_open_positions()
    assert out["summary"]["n_tested"] == 0
    assert out["per_position"] == {}


def test_assess_open_positions_no_chain_fetch(monkeypatch):
    """assess_open_positions must NOT fetch chains / gamma (cheap pass)."""
    called = {"chain": False, "gamma": False}
    monkeypatch.setattr(compute, "_fetch_chain_for_expiry",
                        lambda *a, **k: called.__setitem__("chain", True))
    monkeypatch.setattr(compute, "_light_gex_context",
                        lambda *a, **k: called.__setitem__("gamma", True))
    monkeypatch.setattr(compute, "_load_open_positions", lambda: [_pos()])
    compute.assess_open_positions()
    assert called == {"chain": False, "gamma": False}


# ── _rescue_regime ───────────────────────────────────────────────────────────
# The helper called ``evaluate_regime`` as a bare name this module never bound
# (ruff F821), so every call raised NameError into its own ``except`` and came
# back None: the regime tilt and the "Regime:" context line never reached an
# advisory, with nothing logged. Every other test in this file replaces the
# helper with ``lambda: None``, which is how that stayed green - so these call
# the REAL one, captured before any test can patch it.

_REAL_RESCUE_REGIME = compute._rescue_regime


def _patch_evaluate_regime(monkeypatch, result):
    """Stand in for ``regime_filter.evaluate_regime``; an exception is raised."""
    import regime_filter

    def _evaluate(*a, **k):
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(regime_filter, "evaluate_regime", _evaluate)


def test_rescue_regime_returns_the_bridge_trend_state(monkeypatch):
    _patch_evaluate_regime(monkeypatch, {"trend_state": "bearish",
                                         "trend_confidence": 0.8, "active": True})
    assert compute._rescue_regime() == {"trend_state": "bearish",
                                        "trend_confidence": 0.8}


def test_rescue_regime_reads_a_missing_confidence_as_zero(monkeypatch):
    _patch_evaluate_regime(monkeypatch, {"trend_state": "bullish",
                                         "trend_confidence": None})
    assert compute._rescue_regime() == {"trend_state": "bullish",
                                        "trend_confidence": 0.0}


def test_rescue_regime_without_a_trend_state_is_none_and_not_a_degrade(monkeypatch):
    """No bridge, or a stale one, is ``evaluate_regime``'s ordinary inactive
    answer - an expected condition, so it must not be counted as a failure."""
    from services import _degrade

    _patch_evaluate_regime(monkeypatch, {"trend_state": None,
                                         "trend_confidence": None, "active": False})
    _degrade.reset()
    assert compute._rescue_regime() is None
    assert "options.rescue_regime" not in _degrade.counts()


def test_rescue_regime_failure_degrades_to_none_and_leaves_a_trace(monkeypatch):
    from services import _degrade

    _patch_evaluate_regime(monkeypatch, RuntimeError("bridge unreadable"))
    _degrade.reset()
    assert compute._rescue_regime() is None
    assert _degrade.counts().get("options.rescue_regime") == 1


def test_the_suite_never_reads_a_real_sentiment_bridge(tmp_path):
    """``shared/sentiment_bridge.json`` is gitignored machine state: absent in a
    fresh worktree, days old in a dev checkout, live on the prod box. With the
    helper working, an advisory test that read it would pass or fail by machine."""
    import json

    import regime_filter

    bridge = tmp_path / "sentiment_bridge.json"
    bridge.write_text(json.dumps({"composite_score": 2.0, "bias": "short",
                                  "trend_regime": {"state": "bearish",
                                                   "confidence": 0.9}}),
                      encoding="utf-8")
    assert regime_filter.evaluate_regime(path=bridge)["trend_state"] is None


def test_compute_rescue_applies_the_regime_tilt_and_names_it(monkeypatch):
    """End to end through the real helper: a put credit spread in a confirmed
    bearish tape gains the +6 modifier and its context says why. State is
    untouched - gex/regime are modifiers, never standalone triggers."""
    _patch_happy(monkeypatch)
    calm = compute.compute_rescue(7)
    assert calm.get("error") is None
    assert calm["heat"] + 6 <= 100          # or the clamp would hide the tilt
    assert not any(n.startswith("Regime:") for n in calm["context"])

    monkeypatch.setattr(compute, "_rescue_regime", _REAL_RESCUE_REGIME)
    _patch_evaluate_regime(monkeypatch, {"trend_state": "bearish",
                                         "trend_confidence": 0.8})
    tilted = compute.compute_rescue(7)
    assert tilted.get("error") is None
    assert tilted["heat"] == calm["heat"] + 6
    assert tilted["state"] == calm["state"]
    assert "Regime: bearish (confidence 80%)." in tilted["context"]


# --- AC-140: the apply path prices from a chain fetched for it ------------------
#
# Rescue's stale-price guard re-prices the candidate's legs and aborts on a 15%
# drift. It re-priced from the SAME stored chain the candidate was built from:
# inside the store's age limit the drift was exactly zero, so the guard could
# not fire, and the apply booked at that price.

class _ChainClient:
    """A proxy client stand-in that records each chain request and answers
    with a one-strike put chain."""

    def __init__(self):
        self.seen = []

    def get_option_chain(self, symbol, **kw):
        self.seen.append(kw)
        chain = {"putExpDateMap": {"2026-07-31:10": {
            "500.0": [{"bid": 1.00, "ask": 1.20}]}}}

        class _Resp:
            status_code = 200

            @staticmethod
            def json():
                return chain

        return _Resp()


def test_the_leg_pricer_can_demand_a_fresh_chain(monkeypatch):
    client = _ChainClient()
    monkeypatch.setattr(compute._proxy, "schwab_py_client", client)
    price = compute._make_leg_pricer("SPY", max_age=0)("SPY", "2026-07-31", "PUT", 500.0)
    assert price == pytest.approx(1.10)                 # the chain really was read
    assert client.seen[0]["max_age"] == 0


def test_the_leg_pricer_sends_no_limit_unless_asked(monkeypatch):
    client = _ChainClient()
    monkeypatch.setattr(compute._proxy, "schwab_py_client", client)
    price = compute._make_leg_pricer("SPY")("SPY", "2026-07-31", "PUT", 500.0)
    assert price == pytest.approx(1.10)
    assert "max_age" not in client.seen[0]
