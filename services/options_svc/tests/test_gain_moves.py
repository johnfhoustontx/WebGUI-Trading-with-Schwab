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


# ── a winning debit spread (the NVDA put debit spread of 2026-12-02) ─────────

# NVDA 2026-12-07: strikes a dollar apart below 150, 2.50 apart above it.
_NVDA_STRIKES = [float(k) for k in range(130, 150)] + [150.0, 152.5, 155.0, 157.5,
                                                       160.0, 162.5, 165.0]
PDS = {"symbol": "NVDA", "strategy": "VERT_PUT_DEBIT", "long_strike": 162.5,
       "short_strike": 152.5, "expiration": EXP, "quantity": 2, "entry_credit": -5.10}


def _listed_pricer(prices, strikes=_NVDA_STRIKES, right="PUT"):
    """A pricer with ``chain_for``, as ``compute._make_leg_pricer`` has, so a
    move can snap to the strikes the chain lists."""
    price_leg = _pricer(prices)
    key = "putExpDateMap" if right == "PUT" else "callExpDateMap"
    price_leg.chain_for = lambda e: {key: {f"{e}:5": {str(k): [{}] for k in strikes}}}
    return price_leg


def test_a_winning_debit_spread_can_take_part_off():
    price = _listed_pricer({("PUT", 162.5): 9.70, ("PUT", 152.5): 3.70})
    found = gm.moves(PDS, _mark(154.66, cv=6.00, pnl=179.35), price, steps=1)
    part = next(m for m in found if m["action"] == "partial_close")
    assert part["label"] == "Close 1 of 2 contracts (take part off)"
    assert sorted((l["side"], l["strike"], l["qty"]) for l in part["est_fill_legs"]) == [
        ("BUY", 152.5, 1), ("SELL", 162.5, 1)]
    assert part["gross_cash"] == pytest.approx(600.0)        # (9.70 - 3.70) x 100
    assert part["realized_pnl"] == pytest.approx(89.675, abs=0.01)   # half of 179.35
    assert part["new_max_loss"] == pytest.approx(510.0)      # the debit on the one left


def test_one_contract_has_nothing_to_take_part_off():
    price = _listed_pricer({("PUT", 162.5): 9.70, ("PUT", 152.5): 3.70})
    one = dict(PDS, quantity=1)
    found = gm.moves(one, _mark(154.66, cv=6.00, pnl=89.0), price, steps=1)
    assert "partial_close" not in {m["action"] for m in found}


def test_a_winning_put_debit_spread_rolls_down_on_listed_strikes_and_takes_cash():
    # 162.50/152.50 down one width is 152.50/142.50, and 142.50 is not listed:
    # the short leg snaps to the nearest listed strike, the narrower on a tie.
    price = _listed_pricer({("PUT", 162.5): 9.70, ("PUT", 152.5): 3.70,
                            ("PUT", 143.0): 1.00, ("PUT", 142.0): 0.90})
    found = gm.moves(PDS, _mark(154.66, cv=6.00, pnl=179.35), price, steps=2)
    roll = [m for m in found if m["action"] == "take_cash_roll"]
    assert [m["label"] for m in roll] == ["Roll down 1 width and take cash out"]
    legs = sorted((l["side"], l["strike"]) for l in roll[0]["est_fill_legs"])
    # close: SELL 162.50, BUY 152.50; open: BUY 152.50, SELL 143.00
    assert legs == [("BUY", 152.5), ("BUY", 152.5), ("SELL", 143.0), ("SELL", 162.5)]
    # close +6.00, open -(3.70 - 1.00) = -2.70: 3.30 a share out, x 200
    assert roll[0]["gross_cash"] == pytest.approx(660.0)
    assert roll[0]["new_max_loss"] == pytest.approx(540.0)   # 2.70 x 200
    assert roll[0]["new_width"] == pytest.approx(9.5)


def test_a_winning_call_debit_spread_rolls_up():
    cds = {"symbol": "AAPL", "strategy": "VERT_CALL_DEBIT", "long_strike": 200.0,
           "short_strike": 210.0, "expiration": EXP, "quantity": 1, "entry_credit": -3.00}
    strikes = [float(k) for k in range(190, 241, 5)]
    price = _listed_pricer({("CALL", 200.0): 16.0, ("CALL", 210.0): 8.0,
                            ("CALL", 220.0): 3.0}, strikes=strikes, right="CALL")
    found = gm.moves(cds, _mark(215.0, cv=8.00, pnl=500.0), price, steps=1)
    (roll,) = [m for m in found if m["action"] == "take_cash_roll"]
    assert roll["label"] == "Roll up 1 width and take cash out"
    assert {l["strike"] for l in roll["est_fill_legs"]} == {200.0, 210.0, 220.0}
    assert roll["gross_cash"] == pytest.approx(300.0)        # 8.00 - (8.00 - 3.00)


def test_a_debit_roll_whose_new_leg_has_no_price_is_left_out():
    # before the open a far strike quotes 0.00 bid: the pricer refuses it
    price = _listed_pricer({("PUT", 162.5): 9.70, ("PUT", 152.5): 3.70})
    found = gm.moves(PDS, _mark(154.66, cv=6.00, pnl=179.35), price, steps=1)
    assert "take_cash_roll" not in {m["action"] for m in found}
    assert "partial_close" in {m["action"] for m in found}


def test_a_debit_roll_without_a_strike_list_uses_the_arithmetic_strikes():
    price = _pricer({("PUT", 162.5): 9.70, ("PUT", 152.5): 3.70, ("PUT", 142.5): 0.95})
    found = gm.moves(PDS, _mark(154.66, cv=6.00, pnl=179.35), price, steps=1)
    (roll,) = [m for m in found if m["action"] == "take_cash_roll"]
    assert {l["strike"] for l in roll["est_fill_legs"]} == {162.5, 152.5, 142.5}


def test_a_losing_debit_spread_gets_no_gain_moves():
    price = _listed_pricer({("PUT", 162.5): 9.70, ("PUT", 152.5): 3.70})
    assert gm.moves(PDS, _mark(160.0, cv=3.00, pnl=-420.0), price) == []


def test_a_winners_close_is_worded_as_taking_the_gain():
    menu = [{"action": "close", "label": "Close now (systematic stop)",
             "rationale": ["Locks the current loss."]},
            {"action": "partial_close", "label": "Close 1 of 2 contracts (scale down)",
             "rationale": ["x"]},
            {"action": "roll_out", "label": "Roll out", "rationale": ["y"]}]
    won = gm.reword_for_gain(menu, 140.0)
    assert won[0]["label"] == "Close now and keep the gain"
    assert won[0]["rationale"] == [
        "Banks the open profit of 140.00 before the commission to close, and ends "
        "all further risk."]
    assert won[1]["label"] == "Close 1 of 2 contracts (take part off)"
    assert won[2] == menu[2]
    assert menu[0]["label"] == "Close now (systematic stop)"      # copies
    assert gm.reword_for_gain(menu, -10.0) == menu


def test_a_winners_close_names_what_it_locks_in_after_commission():
    # 2026-12-02: the close said "Banks the open profit of 179.35" and Claude
    # wrote "locking in the 179.35", though the close locks in 176.75.
    menu = [{"action": "close", "label": "Sell to close", "rationale": ["x"],
             "outcome": {"locked": 176.75, "worst": 176.75, "best": 176.75}}]
    (won,) = gm.reword_for_gain(menu, 179.35)
    assert won["rationale"] == [
        "Locks in 176.75 after the commission to close, and ends all further risk."]
    assert "179.35" not in won["rationale"][0]
