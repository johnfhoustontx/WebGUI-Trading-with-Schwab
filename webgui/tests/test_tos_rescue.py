"""ThinkorSwim text for a rescue option on a real position (the Portfolio
page's Rescue dialog)."""
from pages.options import tos_rescue as tr

# A put credit spread, two contracts, on the monthly expiry (18 Dec 2026 is
# the third Friday), so its series carries no "(Weeklys)".
PCS = {"symbol": "NVDA", "strategy": "PCS", "short_strike": 170.0,
       "long_strike": 165.0, "expiration": "2026-12-18", "quantity": 2,
       "entry_credit": 1.00}
LONG_CALL = {"symbol": "NVDA", "strategy": "LONG_CALL", "short_strike": 180.0,
             "expiration": "2026-12-18", "quantity": 3, "entry_credit": -2.50}


def _leg(side, right, strike, expiry, qty, price):
    return {"side": side, "right": right, "strike": strike, "expiry": expiry,
            "qty": qty, "price": price}


def _texts(spec, cand):
    return [(o["label"], o["text"]) for o in tr.orders(spec, cand)]


def test_a_close_is_the_held_spread_reversed_at_the_cards_cash():
    cand = {"action": "close", "gross_cash": -470.0, "est_fill_legs": []}
    assert _texts(PCS, cand) == [(
        "Copy order",
        "BUY +2 VERTICAL NVDA 100 18 DEC 26 170/165 PUT @2.35 LMT [TO CLOSE/TO CLOSE]")]


def test_a_partial_close_orders_half_the_contracts_rounded_down():
    six = dict(PCS, quantity=5)
    cand = {"action": "partial_close", "gross_cash": -470.0, "est_fill_legs": []}
    assert _texts(six, cand) == [(
        "Copy order",
        "BUY +2 VERTICAL NVDA 100 18 DEC 26 170/165 PUT @2.35 LMT [TO CLOSE/TO CLOSE]")]


def test_a_roll_is_a_closing_order_and_an_opening_order():
    cand = {"action": "roll_down_out", "est_fill_legs": [
        _leg("BUY", "PUT", 170.0, "2026-12-18", 2, 3.00),
        _leg("SELL", "PUT", 165.0, "2026-12-18", 2, 0.65),
        _leg("SELL", "PUT", 165.0, "2026-12-24", 2, 2.10),
        _leg("BUY", "PUT", 160.0, "2026-12-24", 2, 1.00)]}
    assert _texts(PCS, cand) == [
        ("Copy close",
         "BUY +2 VERTICAL NVDA 100 18 DEC 26 170/165 PUT @2.35 LMT [TO CLOSE/TO CLOSE]"),
        ("Copy open",
         "SELL -2 VERTICAL NVDA 100 (Weeklys) 24 DEC 26 165/160 PUT @1.10 LMT [TO OPEN/TO OPEN]")]


def test_a_narrow_sells_the_old_long_to_close_and_buys_the_new_one_to_open():
    cand = {"action": "narrow", "est_fill_legs": [
        _leg("SELL", "PUT", 165.0, "2026-12-18", 2, 0.65),
        _leg("BUY", "PUT", 167.5, "2026-12-18", 2, 1.20)]}
    assert _texts(PCS, cand) == [
        ("Copy close", "SELL -2 NVDA 100 18 DEC 26 165 PUT @0.65 LMT [TO CLOSE]"),
        ("Copy open", "BUY +2 NVDA 100 18 DEC 26 167.5 PUT @1.20 LMT [TO OPEN]")]


def test_a_single_options_actions():
    close = {"action": "close", "est_fill_legs": [
        _leg("SELL", "CALL", 180.0, "2026-12-18", 3, 1.40)]}
    assert _texts(LONG_CALL, close) == [
        ("Copy order", "SELL -3 NVDA 100 18 DEC 26 180 CALL @1.40 LMT [TO CLOSE]")]
    # Selling a further call against it opens a leg and closes nothing.
    spread_it = {"action": "convert_spread", "est_fill_legs": [
        _leg("SELL", "CALL", 190.0, "2026-12-18", 3, 0.55)]}
    assert _texts(LONG_CALL, spread_it) == [
        ("Copy order", "SELL -3 NVDA 100 18 DEC 26 190 CALL @0.55 LMT [TO OPEN]")]
    # A roll out: the same strike on a later date is a different contract.
    roll = {"action": "roll_out", "est_fill_legs": [
        _leg("SELL", "CALL", 180.0, "2026-12-18", 3, 1.40),
        _leg("BUY", "CALL", 180.0, "2027-01-15", 3, 3.10)]}
    assert _texts(LONG_CALL, roll) == [
        ("Copy close", "SELL -3 NVDA 100 18 DEC 26 180 CALL @1.40 LMT [TO CLOSE]"),
        ("Copy open", "BUY +3 NVDA 100 15 JAN 27 180 CALL @3.10 LMT [TO OPEN]")]


def test_an_index_symbol_loses_its_dollar_sign():
    spx = dict(PCS, symbol="$SPX")
    cand = {"action": "close", "gross_cash": -470.0, "est_fill_legs": []}
    assert _texts(spx, cand)[0][1].startswith("BUY +2 VERTICAL SPX 100 ")


def test_an_option_that_is_not_an_order_has_no_text():
    assert tr.orders(PCS, {"action": "futures_hedge", "est_fill_legs": []}) == []
    assert tr.orders(PCS, None) == []
    assert tr.orders(None, {"action": "close", "gross_cash": -470.0}) == []
    assert tr.orders(dict(PCS, strategy="IC"),
                     {"action": "close", "gross_cash": -470.0}) == []
    # a close with no cash figure, or a free one
    assert tr.orders(PCS, {"action": "close", "est_fill_legs": []}) == []
    assert tr.orders(PCS, {"action": "close", "gross_cash": 0.0}) == []
    # one contract has no half to close
    assert tr.orders(dict(PCS, quantity=1),
                     {"action": "partial_close", "gross_cash": -235.0}) == []


def test_a_leg_with_no_usable_price_leaves_the_whole_option_without_text():
    """The engine writes 0.00 for a leg it could not price; half a roll is not
    an order, so neither button is offered."""
    legs = [_leg("BUY", "PUT", 170.0, "2026-12-18", 2, 3.00),
            _leg("SELL", "PUT", 165.0, "2026-12-18", 2, 0.65),
            _leg("SELL", "PUT", 165.0, "2026-12-24", 2, 2.10),
            _leg("BUY", "PUT", 160.0, "2026-12-24", 2, 0.0)]
    assert tr.orders(PCS, {"action": "roll_down_out", "est_fill_legs": legs}) == []
    legs[-1] = _leg("BUY", "PUT", 160.0, "2026-12-24", 2, 1.00)      # the partner
    assert len(tr.orders(PCS, {"action": "roll_down_out", "est_fill_legs": legs})) == 2


def test_the_tooltip_says_what_is_copied_and_how_to_paste_it():
    (order,) = tr.orders(PCS, {"action": "close", "gross_cash": -470.0})
    assert order["summary"] == (
        "Copies the ThinkorSwim order to close this vertical at 2.35, for the "
        "day, with no attached exits. Paste it with Order Entry Tools > Paste "
        "order from clipboard.")


# ── a butterfly and an iron condor ───────────────────────────────────────────

FLY = {"symbol": "TSLA", "strategy": "BUTTERFLY_CALL", "expiration": "2026-12-18",
       "quantity": 2, "entry_credit": -2.89, "legs": [
           {"right": "CALL", "side": "long", "strike": 420.0, "qty": 1},
           {"right": "CALL", "side": "short", "strike": 430.0, "qty": 2},
           {"right": "CALL", "side": "long", "strike": 440.0, "qty": 1}]}
IC = {"symbol": "NVDA", "strategy": "IC", "short_strike": 170.0, "long_strike": 165.0,
      "call_short": 190.0, "call_long": 195.0, "expiration": "2026-12-18",
      "quantity": 2, "entry_credit": 1.80}


def test_closing_a_butterfly_sells_it_back_in_its_own_ratio():
    assert tr.held_legs(FLY) == [
        {"right": "CALL", "qty": 2, "strike": 420.0, "expiry": "2026-12-18"},
        {"right": "CALL", "qty": -4, "strike": 430.0, "expiry": "2026-12-18"},
        {"right": "CALL", "qty": 2, "strike": 440.0, "expiry": "2026-12-18"}]
    close = {"action": "close", "gross_cash": 600.0, "est_fill_legs": []}
    assert _texts(FLY, close) == [(
        "Copy order",
        "SELL -2 BUTTERFLY TSLA 100 18 DEC 26 420/430/440 CALL @3.00 LMT "
        "[TO CLOSE/TO CLOSE/TO CLOSE]")]
    part = {"action": "partial_close", "gross_cash": 300.0, "est_fill_legs": []}
    assert _texts(FLY, part)[0][1].startswith("SELL -1 BUTTERFLY TSLA 100 ")


def test_closing_an_iron_condor_buys_all_four_legs_back():
    close = {"action": "close", "gross_cash": -500.0, "est_fill_legs": []}
    assert _texts(IC, close) == [(
        "Copy order",
        "BUY +2 IRON CONDOR NVDA 100 18 DEC 26 190/195/170/165 CALL/PUT @2.50 LMT "
        "[TO CLOSE/TO CLOSE/TO CLOSE/TO CLOSE]")]


def test_a_butterfly_spec_with_an_unreadable_leg_has_no_text():
    bad = dict(FLY, legs=[dict(FLY["legs"][0], strike=None)] + FLY["legs"][1:])
    assert tr.orders(bad, {"action": "close", "gross_cash": 600.0}) == []


def test_a_roll_one_width_over_closes_the_old_spread_and_opens_the_new_one():
    # 170/165 down one width to 165/160 sells the 165 put twice: once to close
    # the long it holds, once to open the new short (2026-12-01: both used to
    # read as closing, and the text named a three-leg custom order).
    cand = {"action": "roll_down", "est_fill_legs": [
        _leg("BUY", "PUT", 170.0, "2026-12-18", 2, 3.00),
        _leg("SELL", "PUT", 165.0, "2026-12-18", 2, 1.80),
        _leg("SELL", "PUT", 165.0, "2026-12-18", 2, 1.80),
        _leg("BUY", "PUT", 160.0, "2026-12-18", 2, 1.00)]}
    assert [t for _l, t in _texts(PCS, cand)] == [
        "BUY +2 VERTICAL NVDA 100 18 DEC 26 170/165 PUT @1.20 LMT [TO CLOSE/TO CLOSE]",
        "SELL -2 VERTICAL NVDA 100 18 DEC 26 165/160 PUT @0.80 LMT [TO OPEN/TO OPEN]"]


def test_an_iron_condor_roll_out_is_two_four_leg_orders():
    ic = {"symbol": "NVDA", "strategy": "IC", "short_strike": 170.0, "long_strike": 165.0,
          "call_short": 190.0, "call_long": 195.0, "expiration": "2026-12-18",
          "quantity": 1, "entry_credit": 2.0}
    legs = []
    for exp, close in (("2026-12-18", True), ("2027-01-15", False)):
        for right, s, l in (("PUT", 170.0, 165.0), ("CALL", 190.0, 195.0)):
            legs += [_leg("BUY" if close else "SELL", right, s, exp, 1, 2.0),
                     _leg("SELL" if close else "BUY", right, l, exp, 1, 1.0)]
    texts = [t for _l, t in _texts(ic, {"action": "roll_out", "est_fill_legs": legs})]
    assert len(texts) == 2
    assert texts[0].startswith("BUY +1 IRON CONDOR") and "TO CLOSE" in texts[0]
    assert texts[1].startswith("SELL -1 IRON CONDOR") and "TO OPEN" in texts[1]
