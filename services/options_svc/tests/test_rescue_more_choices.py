"""The rescue's further choices (2026-12-01), all defined-risk: every roll-out
date, strike rolls by one or more widths, the broken-wing butterfly with real
strikes, leg out, and the jade lizard. Design:
docs/plans/2026-12-01-rescue-more-choices-design.md."""
import pytest

from services.options_svc import rescue

E0 = "2026-07-17"
_LISTED = (E0, "2026-07-24", "2026-08-14", "2026-08-21", "2026-09-18")


def _pricer(listed=_LISTED, strikes=None):
    """Prices any strike (or only ``strikes``) on a listed expiry: a later
    expiry is worth more, a strike nearer 101 is worth more."""
    def price_leg(sym, expiry, right, strike):
        if str(expiry)[:10] not in listed:
            return None
        if strikes is not None and float(strike) not in strikes:
            return None
        later = 0.5 if str(expiry)[:10] != E0 else 0.0
        return round(max(0.05, 3.0 - abs(float(strike) - 101.0) / 5) + later, 2)
    price_leg.listed_expiries = lambda sym: list(listed)
    if strikes is not None:
        by_strike = {f"{k:.1f}": [{}] for k in sorted(strikes)}
        price_leg.chain_for = lambda expiry: {"callExpDateMap": {expiry: by_strike},
                                              "putExpDateMap": {expiry: by_strike}}
    return price_leg


def _pos(**kw):
    p = {"symbol": "AAPL", "strategy": "PCS", "short_strike": 100.0,
         "long_strike": 95.0, "width": 5.0, "expiration": E0,
         "entry_credit": 1.50, "quantity": 2, "max_loss_total": 700.0}
    p.update(kw)
    return p


def _ic(**kw):
    return _pos(**{"strategy": "IC", "call_short": 110.0, "call_long": 115.0, **kw})


def _mark(**kw):
    m = {"current_underlying": 101.0, "current_value": 2.50, "unrealized_pnl": -200.0,
         "current_short_delta": -0.40, "dte": 14}
    m.update(kw)
    return m


def _cash(legs):
    return round(sum((1 if l["side"] == "SELL" else -1) * l["price"] * l["qty"] * 100
                     for l in legs), 2)


def _shape(c):
    return {(l["side"], l["right"], l["strike"], l["expiry"]) for l in c["est_fill_legs"]}


# ── the iron condor's roll out moves all four legs ─────────────────────────
def test_an_iron_condor_roll_out_closes_and_reopens_both_sides():
    c = rescue.build_roll_out(_ic(), _mark(), _pricer(), ctx={})
    new = c["new_expiry"]
    assert _shape(c) == {
        ("BUY", "PUT", 100.0, E0), ("SELL", "PUT", 95.0, E0),
        ("BUY", "CALL", 110.0, E0), ("SELL", "CALL", 115.0, E0),
        ("SELL", "PUT", 100.0, new), ("BUY", "PUT", 95.0, new),
        ("SELL", "CALL", 110.0, new), ("BUY", "CALL", 115.0, new)}


def test_an_iron_condor_roll_outs_cash_is_its_own_legs():
    # Before 2026-12-01 the cash was the whole condor's close while the legs
    # moved the put side alone: the card and its own legs disagreed.
    c = rescue.build_roll_out(_ic(), _mark(), _pricer(), ctx={})
    assert c["gross_cash"] == _cash(c["est_fill_legs"])
    assert c["net_cash"] == round(c["gross_cash"] - c["commission"], 2)


def test_an_iron_condor_roll_out_is_advisory_and_says_why():
    c = rescue.build_roll_out(_ic(), _mark(), _pricer(), ctx={})
    assert c["apply_kind"] == "advisory"
    assert any("four-leg" in w for w in c["warnings"])


def test_an_iron_condor_roll_outs_new_risk_is_the_wider_side_less_the_new_credit():
    c = rescue.build_roll_out(_ic(call_long=120.0), _mark(), _pricer(), ctx={})
    new_credit = _cash([l for l in c["est_fill_legs"] if l["expiry"] == c["new_expiry"]])
    assert c["new_max_loss"] == pytest.approx(10.0 * 100 * 2 - new_credit)


def test_an_iron_condor_without_call_strikes_has_no_roll_out():
    assert rescue.build_roll_out(_pos(strategy="IC"), _mark(), _pricer(), ctx={}) is None


def test_a_spreads_roll_out_still_applies_in_paper():
    c = rescue.build_roll_out(_pos(), _mark(), _pricer(), ctx={})
    assert c["apply_kind"] == "execute"


# ── several roll-out dates ─────────────────────────────────────────────────
def test_the_further_roll_outs_are_on_other_listed_dates(monkeypatch):
    monkeypatch.setattr(rescue._trade_mgmt, "rescue_choices",
                        lambda: {"roll_days": [30, 7, 60], "strike_widths": [1],
                                 "broken_wing_widths": 2})
    more = rescue.build_roll_out_more(_pos(), _mark(), _pricer(), ctx={})
    assert [c["new_expiry"] for c in more] == ["2026-07-24", "2026-09-18"]


def test_two_targets_on_one_date_are_one_choice(monkeypatch):
    monkeypatch.setattr(rescue._trade_mgmt, "rescue_choices",
                        lambda: {"roll_days": [30, 29, 31], "strike_widths": [1],
                                 "broken_wing_widths": 2})
    assert rescue.build_roll_out_more(_pos(), _mark(), _pricer(), ctx={}) == []


def test_the_menu_carries_every_roll_out_date():
    cands = rescue.rescue_candidates(_pos(), _mark(), _pricer())
    dates = {c["new_expiry"] for c in cands if c["action"] == "roll_out"}
    assert len(dates) >= 2


# ── strike rolls ───────────────────────────────────────────────────────────
def test_a_call_credit_spread_rolls_up():
    c = rescue.build_roll_down(_pos(strategy="CCS", short_strike=105.0, long_strike=110.0),
                               _mark(), _pricer(), ctx={})
    assert c["label"].startswith("Roll up")
    assert ("SELL", "CALL", 110.0, E0) in _shape(c)


def test_a_two_width_roll_moves_the_spread_two_widths():
    more = rescue.build_roll_down_more(_pos(), _mark(), _pricer(), ctx={})
    assert len(more) == 1 and "2 widths" in more[0]["label"]
    assert {("SELL", "PUT", 90.0, E0), ("BUY", "PUT", 85.0, E0)} <= _shape(more[0])


def test_a_strike_roll_lands_on_listed_strikes():
    # 100 - 5 = 95 is not listed here: the nearest listed pair 5 wide is 96/91.
    strikes = {86.0, 91.0, 96.0, 100.0, 95.0 + 0.5}
    c = rescue.build_roll_down(_pos(long_strike=95.5, width=5.0), _mark(),
                               _pricer(strikes=strikes), ctx={})
    assert {("SELL", "PUT", 96.0, E0), ("BUY", "PUT", 91.0, E0)} <= _shape(c)


def test_an_iron_condor_moves_its_tested_side_away():
    rolls = rescue.build_ic_side_rolls(_ic(), _mark(current_underlying=101.0),
                                       _pricer(), ctx={})
    tested = [c for c in rolls if c["action"] == "roll_tested_side"]
    assert [c["label"] for c in tested] == ["Roll the tested put side down 1 width",
                                           "Roll the tested put side down 2 widths"]
    assert {("SELL", "PUT", 95.0, E0), ("BUY", "PUT", 90.0, E0)} <= _shape(tested[0])


def test_the_untested_side_moves_toward_the_price_but_never_past_it():
    rolls = rescue.build_ic_side_rolls(_ic(), _mark(current_underlying=101.0),
                                       _pricer(), ctx={})
    untested = [c for c in rolls if c["action"] == "roll_untested_side"]
    # 110 -> 105 is still above 101; 110 -> 100 would pass the price.
    assert [c["label"] for c in untested] == ["Roll the untested call side down 1 width"]
    sold = [l for l in untested[0]["est_fill_legs"] if l["side"] == "SELL"
            and l["strike"] != 115.0]
    assert all(l["strike"] > 101.0 for l in sold)


def test_side_rolls_are_for_an_iron_condor_only():
    assert rescue.build_ic_side_rolls(_pos(), _mark(), _pricer(), ctx={}) == []


def test_a_debit_spread_moves_toward_the_price():
    pos = _pos(strategy="VERT_CALL_DEBIT", long_strike=105.0, short_strike=110.0,
               entry_credit=-2.0)
    cands = rescue.debit_candidates(pos, _mark(current_underlying=101.0), _pricer())
    moves = [c for c in cands if c["action"] == "roll_strikes"]
    assert [c["label"] for c in moves] == ["Move the spread down 1 width",
                                          "Move the spread down 2 widths"]
    assert {("BUY", "CALL", 100.0, E0), ("SELL", "CALL", 105.0, E0)} <= _shape(moves[0])


def test_a_butterfly_moves_its_centre_toward_the_price():
    fly = {"symbol": "AAPL", "strategy": "BUTTERFLY_CALL", "expiration": E0,
           "entry_credit": -1.0, "quantity": 1,
           "legs": [{"right": "CALL", "side": "long", "strike": 105.0, "qty": 1},
                    {"right": "CALL", "side": "short", "strike": 110.0, "qty": 2},
                    {"right": "CALL", "side": "long", "strike": 115.0, "qty": 1}]}
    cands = rescue.range_candidates(fly, _mark(current_underlying=101.0), _pricer())
    move = next(c for c in cands if c["action"] == "roll_strikes")
    assert ("SELL", "CALL", 105.0, E0) in _shape(move)
    assert ("BUY", "CALL", 100.0, E0) in _shape(move)
    assert move["apply_kind"] == "advisory"


# ── broken-wing butterfly ──────────────────────────────────────────────────
def test_the_broken_wing_takes_its_far_wing_from_config(monkeypatch):
    monkeypatch.setattr(rescue._trade_mgmt, "rescue_choices",
                        lambda: {"roll_days": [30], "strike_widths": [1],
                                 "broken_wing_widths": 3})
    c = rescue.build_broken_wing(_pos(), _mark(), _pricer(), ctx={})
    assert _shape(c) == {("SELL", "CALL", 100.0, E0), ("BUY", "CALL", 115.0, E0)}
    assert c["warnings"]


def test_a_debit_spread_has_a_broken_wing_too():
    pos = _pos(strategy="VERT_PUT_DEBIT", long_strike=105.0, short_strike=100.0,
               entry_credit=-2.0)
    c = next(c for c in rescue.debit_candidates(pos, _mark(), _pricer())
             if c["action"] == "convert_to_broken_wing")
    assert _shape(c) == {("SELL", "PUT", 100.0, E0), ("BUY", "PUT", 90.0, E0)}


# ── leg out: never a naked leg ─────────────────────────────────────────────
def test_leg_out_buys_back_the_short_and_keeps_the_long():
    (c,) = rescue.build_leg_out(_pos(), _mark(), _pricer(), ctx={})
    assert _shape(c) == {("BUY", "PUT", 100.0, E0)}
    assert c["apply_kind"] == "advisory"


def test_leg_out_never_sells_a_long_leg():
    for pos in (_pos(), _pos(strategy="CCS", short_strike=105.0, long_strike=110.0), _ic()):
        for c in rescue.build_leg_out(pos, _mark(), _pricer(), ctx={}):
            sells = [l for l in c["est_fill_legs"] if l["side"] == "SELL"]
            # A SELL may only close a long that its own short is bought back with.
            buys = {(l["right"]) for l in c["est_fill_legs"] if l["side"] == "BUY"}
            assert all(l["right"] in buys for l in sells), c["label"]


def test_an_iron_condor_legs_out_one_side_at_a_time():
    cands = rescue.build_leg_out(_ic(), _mark(current_underlying=101.0), _pricer(), ctx={})
    assert {c["action"] for c in cands} == {"close_tested_side", "close_untested_side"}
    tested = next(c for c in cands if c["action"] == "close_tested_side")
    assert _shape(tested) == {("BUY", "PUT", 100.0, E0), ("SELL", "PUT", 95.0, E0)}


def test_a_debit_spread_legs_out_by_buying_back_its_short():
    pos = _pos(strategy="VERT_CALL_DEBIT", long_strike=100.0, short_strike=105.0,
               entry_credit=-2.0)
    c = next(c for c in rescue.debit_candidates(pos, _mark(), _pricer())
             if c["action"] == "leg_out")
    assert _shape(c) == {("BUY", "CALL", 105.0, E0)}


# ── jade lizard ────────────────────────────────────────────────────────────
def _short(strategy="NAKED_PUT", **kw):
    p = {"symbol": "AAPL", "strategy": strategy, "short_strike": 100.0,
         "expiration": E0, "entry_credit": 2.0, "quantity": 1}
    p.update(kw)
    return p


def test_a_short_put_gains_a_call_spread_above_the_price():
    c = next(c for c in rescue.single_candidates(_short(), _mark(), _pricer())
             if c["action"] == "jade_lizard")
    sold = next(l for l in c["est_fill_legs"] if l["side"] == "SELL")
    bought = next(l for l in c["est_fill_legs"] if l["side"] == "BUY")
    assert sold["right"] == bought["right"] == "CALL"
    assert 101.0 < sold["strike"] < bought["strike"]


def test_a_short_call_gains_a_put_spread_below_the_price():
    c = next(c for c in rescue.single_candidates(
        _short("NAKED_CALL", short_strike=103.0), _mark(), _pricer())
        if c["action"] == "reverse_jade_lizard")
    sold = next(l for l in c["est_fill_legs"] if l["side"] == "SELL")
    bought = next(l for l in c["est_fill_legs"] if l["side"] == "BUY")
    assert sold["right"] == bought["right"] == "PUT"
    assert bought["strike"] < sold["strike"] < 101.0


def test_a_covered_call_never_gets_a_jade_lizard():
    cands = rescue.single_candidates(_short("COVERED_CALL", short_strike=103.0),
                                     _mark(), _pricer())
    assert not {c["action"] for c in cands} & {"jade_lizard", "reverse_jade_lizard"}


def test_the_jade_lizard_warns_when_the_credits_do_not_cover_the_width():
    c = next(c for c in rescue.single_candidates(_short(entry_credit=0.10), _mark(),
                                                 _pricer())
             if c["action"] == "jade_lizard")
    assert any("width" in w for w in c["warnings"])


def test_a_jade_lizard_takes_a_listed_far_strike_near_its_width():
    # Strike 100 sizes a 5-wide spread; the listing steps by 2.5 above 102.5.
    strikes = {100.0, 102.5, 105.0, 107.5, 110.0}
    c = next(c for c in rescue.single_candidates(_short(), _mark(),
                                                 _pricer(strikes=strikes))
             if c["action"] == "jade_lizard")
    assert {l["strike"] for l in c["est_fill_legs"]} <= strikes
