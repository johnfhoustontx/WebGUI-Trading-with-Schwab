"""The gain-side moves the Review button adds for a trade in profit."""
import pytest

from services.options_svc import gain_moves as gm

EXP = "2026-12-18"


def _pricer(prices):
    """``price_leg`` over ``{(right, strike): mid}``; anything else has no price."""
    def price_leg(_sym, expiry, right, strike):
        assert expiry == EXP
        return prices.get((right, float(strike)))
    return price_leg


def _mark(und, cv=0.30, pnl=140.0):
    return {"current_underlying": und, "current_value": cv,
            "unrealized_pnl": pnl, "dte": 16}


PCS = {"symbol": "NVDA", "strategy": "PCS", "short_strike": 170.0,
       "long_strike": 165.0, "expiration": EXP, "quantity": 2, "entry_credit": 1.00}


def test_a_winning_put_credit_spread_rolls_up_one_and_two_widths():
    price = _pricer({("PUT", 170.0): 0.40, ("PUT", 165.0): 0.10,
                     ("PUT", 175.0): 1.10, ("PUT", 180.0): 2.30})
    found = gm.moves(PCS, _mark(186.0), price, steps=2)
    assert [m["label"] for m in found] == ["Roll up 1 width for more credit",
                                           "Roll up 2 widths for more credit"]
    one = found[0]
    assert one["action"] == "roll_in"
    assert sorted((l["side"], l["strike"]) for l in one["est_fill_legs"]) == [
        ("BUY", 170.0), ("BUY", 170.0), ("SELL", 165.0), ("SELL", 175.0)]
    # close: -0.40 + 0.10; open: +1.10 - 0.40 -> 0.40 a share, x 200
    assert one["gross_cash"] == pytest.approx(80.0)
    # width 500 x 2 = 1000, less the 200 first taken in and the 80 now
    assert one["new_max_loss"] == pytest.approx(720.0)
    assert one["commission"] > 0 and one["net_cash"] < one["gross_cash"]


def test_a_roll_in_stops_before_the_short_strike_reaches_the_price():
    price = _pricer({("PUT", 170.0): 0.40, ("PUT", 165.0): 0.10,
                     ("PUT", 175.0): 1.10, ("PUT", 180.0): 2.30})
    found = gm.moves(PCS, _mark(178.0), price, steps=2)
    assert [m["label"] for m in found] == ["Roll up 1 width for more credit"]


def test_a_strike_with_no_price_is_left_out():
    price = _pricer({("PUT", 170.0): 0.40, ("PUT", 165.0): 0.10,
                     ("PUT", 180.0): 2.30, ("PUT", 175.0): None})
    found = gm.moves(PCS, _mark(190.0), price, steps=2)
    assert [m["label"] for m in found] == []        # 175 is both legs' strike


def test_a_call_credit_spread_rolls_down():
    ccs = dict(PCS, strategy="CCS", short_strike=200.0, long_strike=205.0)
    price = _pricer({("CALL", 200.0): 0.30, ("CALL", 205.0): 0.10,
                     ("CALL", 195.0): 1.00, ("CALL", 200.0 - 0): 0.30})
    found = gm.moves(ccs, _mark(185.0), price, steps=1)
    assert [m["label"] for m in found] == ["Roll down 1 width for more credit"]
    assert {l["strike"] for l in found[0]["est_fill_legs"]} == {195.0, 200.0, 205.0}


def test_a_winning_short_put_rolls_in_one_step():
    naked = {"symbol": "AAPL", "strategy": "NAKED_PUT", "short_strike": 200.0,
             "expiration": EXP, "quantity": 1, "entry_credit": 2.00}
    price = _pricer({("PUT", 210.0): 1.50, ("PUT", 220.0): 4.00})
    found = gm.moves(naked, _mark(230.0, cv=0.40), price, steps=2)
    assert [m["label"] for m in found] == [
        "Roll the short put up 1 step for more credit",
        "Roll the short put up 2 steps for more credit"]
    assert found[0]["gross_cash"] == pytest.approx(110.0)    # (1.50 - 0.40) x 100
    assert found[0]["new_max_loss"] is None


def test_a_winning_long_call_rolls_up_and_takes_cash_out():
    long_call = {"symbol": "AAPL", "strategy": "LONG_CALL", "short_strike": 200.0,
                 "expiration": EXP, "quantity": 1, "entry_credit": -3.00}
    price = _pricer({("CALL", 210.0): 2.50})
    found = gm.moves(long_call, _mark(215.0, cv=15.20), price, steps=2)
    (only,) = found                                  # 220 has no price
    assert only["action"] == "take_cash_roll"
    assert only["label"] == "Roll up 1 step and take cash out"
    assert only["gross_cash"] == pytest.approx(1270.0)
    assert only["new_max_loss"] == pytest.approx(250.0)


@pytest.mark.parametrize("pnl", [None, 0.0, -50.0])
def test_no_gain_moves_without_an_open_profit(pnl):
    price = _pricer({("PUT", 170.0): 0.40, ("PUT", 165.0): 0.10,
                     ("PUT", 175.0): 1.10})
    assert gm.moves(PCS, _mark(186.0, pnl=pnl), price) == []


def test_condors_and_butterflies_get_no_gain_moves():
    ic = dict(PCS, strategy="IC", call_short=200.0, call_long=205.0)
    assert gm.moves(ic, _mark(186.0), _pricer({})) == []


def test_a_pricer_that_raises_leaves_no_moves():
    def boom(*_a):
        raise RuntimeError("chain down")
    assert gm.moves(PCS, _mark(186.0), boom) == []


def test_a_winners_close_is_worded_as_taking_the_gain():
    menu = [{"action": "close", "label": "Close now (systematic stop)",
             "rationale": ["Locks the current loss."]},
            {"action": "partial_close", "label": "Close 1 of 2 contracts (scale down)",
             "rationale": ["x"]},
            {"action": "roll_out", "label": "Roll out", "rationale": ["y"]}]
    won = gm.reword_for_gain(menu, 140.0)
    assert won[0]["label"] == "Close now and keep the gain"
    assert won[0]["rationale"] == ["Banks the open profit of 140.00 and ends all further risk."]
    assert won[1]["label"] == "Close 1 of 2 contracts (take part off)"
    assert won[2] == menu[2]
    assert menu[0]["label"] == "Close now (systematic stop)"      # copies
    assert gm.reword_for_gain(menu, -10.0) == menu
