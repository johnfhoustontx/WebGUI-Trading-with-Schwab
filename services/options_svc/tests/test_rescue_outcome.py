"""The whole trade's worst case, best case and chance of profit after each
rescue choice (``rescue_outcome.py``). The dollars are checked by hand; the
chances against a reference built from the same normal CDF."""
import math

import pytest

from services.options_svc import rescue_outcome as ro

# A 170/165 put credit spread, two contracts, sold for 1.00: +$200 taken in.
PCS = {"symbol": "NVDA", "strategy": "PCS", "short_strike": 170.0,
       "long_strike": 165.0, "expiration": "2026-12-18", "quantity": 2,
       "entry_credit": 1.00}
LONG_CALL = {"symbol": "NVDA", "strategy": "LONG_CALL", "short_strike": 180.0,
             "expiration": "2026-12-18", "quantity": 3, "entry_credit": -2.50}
MARKET = {"spot": 168.0, "iv_for": lambda e: 0.40, "years_to": lambda e: 17 / 365}


def _leg(side, right, strike, expiry, qty, price=1.0):
    return {"side": side, "right": right, "strike": strike, "expiry": expiry,
            "qty": qty, "price": price}


def test_holding_a_credit_spread_keeps_the_credit_or_loses_the_width_less_it():
    out = ro.outcome(PCS, None)
    # best: both expire worthless, +200. worst: 5 wide x 2 x 100 = 1000, less 200.
    assert (out["worst"], out["best"]) == (-800.0, 200.0)
    assert not out["loss_unlimited"] and not out["gain_unlimited"]
    assert out["locked"] is None and out["expiry"] == "2026-12-18"
    assert out["chance_profit"] is None            # no market given


def test_a_close_locks_one_result_the_opening_cash_plus_the_closing_cash():
    close = {"action": "close", "net_cash": -472.6, "est_fill_legs": []}
    out = ro.outcome(PCS, close, **MARKET)
    assert out["locked"] == out["worst"] == out["best"] == -272.6
    assert out["chance_profit"] is None and out["expiry"] is None


def test_a_part_close_leaves_half_the_contracts_rounded_up():
    five = dict(PCS, quantity=5)                    # +500 taken in
    part = {"action": "partial_close", "net_cash": -475.0, "est_fill_legs": []}
    out = ro.outcome(five, part)
    # closes 2, leaves 3: best 500 - 475 = +25; worst 25 - 3 x 500 = -1475
    assert (out["worst"], out["best"]) == (-1475.0, 25.0)


def test_a_roll_carries_the_loss_it_takes_into_both_numbers():
    roll = {"action": "roll_down_out", "net_cash": -255.2, "est_fill_legs": [
        _leg("BUY", "PUT", 170.0, "2026-12-18", 2),
        _leg("SELL", "PUT", 165.0, "2026-12-18", 2),
        _leg("SELL", "PUT", 165.0, "2026-12-24", 2),
        _leg("BUY", "PUT", 160.0, "2026-12-24", 2)]}
    out = ro.outcome(PCS, roll)
    # cash so far: +200 - 255.20 = -55.20; the new 165/160 can lose 1000 more
    assert out["best"] == -55.2 and out["worst"] == -1055.2
    assert out["expiry"] == "2026-12-24"


def test_a_long_call_can_lose_its_debit_and_gain_without_limit():
    out = ro.outcome(LONG_CALL, None)
    assert out["worst"] == -750.0 and out["best"] is None
    assert out["gain_unlimited"] and not out["loss_unlimited"]
    naked = dict(LONG_CALL, strategy="NAKED_CALL", entry_credit=2.50)
    out = ro.outcome(naked, None)
    assert out["best"] == 750.0 and out["worst"] is None and out["loss_unlimited"]


def test_selling_a_call_against_a_long_call_caps_it():
    spread_it = {"action": "convert_spread", "net_cash": 160.0, "est_fill_legs": [
        _leg("SELL", "CALL", 190.0, "2026-12-18", 3)]}
    out = ro.outcome(LONG_CALL, spread_it)
    # -750 + 160 = -590 at worst; 10 wide x 3 x 100 = 3000 more at best
    assert (out["worst"], out["best"]) == (-590.0, 2410.0)
    assert not out["gain_unlimited"]


def test_an_iron_condor_and_a_range_structure_are_read():
    ic = dict(PCS, strategy="IC", call_short=190.0, call_long=195.0, entry_credit=2.0)
    assert (ro.outcome(ic, None)["worst"], ro.outcome(ic, None)["best"]) == (-600.0, 400.0)
    fly = {"strategy": "BUTTERFLY_CALL", "expiration": "2026-12-18", "quantity": 1,
           "entry_credit": -1.0, "legs": [
               {"right": "CALL", "side": "long", "strike": 170.0, "qty": 1},
               {"right": "CALL", "side": "short", "strike": 175.0, "qty": 2},
               {"right": "CALL", "side": "long", "strike": 180.0, "qty": 1}]}
    out = ro.outcome(fly, None)
    assert (out["worst"], out["best"]) == (-100.0, 400.0)
    assert not out["gain_unlimited"] and not out["loss_unlimited"]


def test_what_cannot_be_worked_out_is_none_never_zero():
    assert ro.outcome(PCS, {"action": "futures_hedge", "net_cash": 0.0,
                            "est_fill_legs": []}) is None
    assert ro.outcome(dict(PCS, strategy="COVERED_CALL"), None) is None
    assert ro.outcome(dict(PCS, entry_credit=None), None) is None
    assert ro.outcome(PCS, {"action": "roll_out", "est_fill_legs": []}) is None
    # a remaining position on two expiries has no single expiry to value it at
    calendar = {"action": "roll_out", "net_cash": 50.0, "est_fill_legs": [
        _leg("SELL", "PUT", 165.0, "2027-01-15", 2)]}
    assert ro.outcome(PCS, calendar) is None
    # the partner: the same leg on the held expiry is worked out
    same = {"action": "x", "net_cash": 50.0, "est_fill_legs": [
        _leg("SELL", "PUT", 160.0, "2026-12-18", 2)]}
    assert ro.outcome(PCS, same) is not None


def _reference_chance_above_price(level, spot, iv, years):
    """P(price at expiry > level), from the lognormal's own definition."""
    from options_calculator import RISK_FREE_RATE, norm_cdf
    d2 = (math.log(spot / level) + (RISK_FREE_RATE - iv * iv / 2) * years) \
        / (iv * math.sqrt(years))
    return norm_cdf(d2)


def test_the_chance_of_profit_is_the_chance_of_ending_past_the_break_even():
    out = ro.outcome(PCS, None, **MARKET)
    # sold 170/165 for 1.00: profit above 169.00
    want = _reference_chance_above_price(169.0, 168.0, 0.40, 17 / 365)
    assert out["chance_profit"] == pytest.approx(want, abs=1e-4)
    assert 0.3 < out["chance_profit"] < 0.6
    assert out["chance_beats_close"] is None       # no close to compare with


def test_a_two_sided_trade_wins_between_its_break_evens():
    ic = dict(PCS, strategy="IC", call_short=190.0, call_long=195.0, entry_credit=2.0)
    assert ro.winning_ranges(ro.position_legs(ic), 400.0) == [
        pytest.approx((168.0, 192.0))]
    out = ro.outcome(ic, None, **MARKET)
    want = (_reference_chance_above_price(168.0, 168.0, 0.40, 17 / 365)
            - _reference_chance_above_price(192.0, 168.0, 0.40, 17 / 365))
    assert out["chance_profit"] == pytest.approx(want, abs=1e-4)


def test_an_open_ended_winner_is_counted_to_infinity():
    legs = ro.position_legs(LONG_CALL)
    assert ro.winning_ranges(legs, -750.0) == [(pytest.approx(182.5), math.inf)]
    naked = dict(LONG_CALL, strategy="NAKED_CALL", entry_credit=2.50)
    assert ro.winning_ranges(ro.position_legs(naked), 750.0) == [
        pytest.approx((0.0, 182.5))]


def test_no_usable_market_gives_the_dollars_and_no_chance():
    for bad in ({"spot": None}, {"iv_for": lambda e: None}, {"iv_for": lambda e: 0.0},
                {"years_to": lambda e: 0.0}, {"spot": float("nan")}):
        out = ro.outcome(PCS, None, **{**MARKET, **bad})
        assert out["chance_profit"] is None and out["worst"] == -800.0


def test_attach_measures_every_choice_against_the_menus_own_close():
    cands = [
        {"action": "close", "net_cash": -472.6, "est_fill_legs": []},
        {"action": "roll_down_out", "net_cash": -255.2, "est_fill_legs": [
            _leg("BUY", "PUT", 170.0, "2026-12-18", 2),
            _leg("SELL", "PUT", 165.0, "2026-12-18", 2),
            _leg("SELL", "PUT", 165.0, "2026-12-24", 2),
            _leg("BUY", "PUT", 160.0, "2026-12-24", 2)]},
        {"action": "futures_hedge", "net_cash": 0.0, "est_fill_legs": []},
    ]
    out, hold = ro.attach(PCS, cands, **MARKET)
    assert [c["action"] for c in out] == ["close", "roll_down_out", "futures_hedge"]
    assert out[0]["outcome"]["locked"] == -272.6
    assert out[2]["outcome"] is None
    roll = out[1]["outcome"]
    # its best case is -55.20: it cannot end at a profit, but it can beat -272.60
    assert roll["chance_profit"] == 0.0
    assert 0.0 < roll["chance_beats_close"] < 1.0
    assert hold["worst"] == -800.0 and hold["chance_beats_close"] > hold["chance_profit"]
    assert "outcome" not in cands[0]                # the engine's own dicts are not touched
