"""Per-action rescue candidate builder economics — pins each builder's numbers."""
from services.options_svc import rescue


# --------------------------------------------------------------------------- #
# Fixtures / helpers
# --------------------------------------------------------------------------- #
def _pos(**kw):
    p = {
        "symbol": "AAPL",
        "strategy": "PCS",
        "short_strike": 100.0,
        "long_strike": 95.0,
        "width": 5.0,
        "expiration": "2026-07-17",
        "entry_credit": 1.50,        # per-contract credit
        "quantity": 1,
        "max_loss_total": 350.0,
    }
    p.update(kw)
    return p


def _mark(**kw):
    m = {
        "current_underlying": 101.0,
        "current_value": 2.50,       # per-contract mid debit to close the spread
        "unrealized_pnl": -100.0,
        "current_short_delta": -0.40,
        "dte": 14,
    }
    m.update(kw)
    return m


def _flat_pricer(*a, **k):
    return 1.00


def _dead_pricer(*a, **k):
    return None


# --------------------------------------------------------------------------- #
# build_close
# --------------------------------------------------------------------------- #
def test_close_candidate_uses_current_value_and_2_legs_commission():
    c = rescue.build_close(_pos(quantity=2), _mark(current_value=2.50), _flat_pricer, ctx={})
    assert c["action"] == "close"
    assert c["apply_kind"] == "execute"
    assert c["gross_cash"] == -2.50 * 100 * 2
    assert c["commission"] == 2 * 2 * 0.65
    assert c["net_cash"] == round(c["gross_cash"] - c["commission"], 2)
    assert c["new_max_loss"] == 0.0
    assert c["new_short_delta"] == 0.0
    assert c["est_fill_legs"] == []


def test_close_none_when_no_current_value():
    assert rescue.build_close(_pos(), _mark(current_value=None), _flat_pricer, ctx={}) is None


# --------------------------------------------------------------------------- #
# build_partial_close
# --------------------------------------------------------------------------- #
def test_partial_close_none_when_qty_one():
    assert rescue.build_partial_close(_pos(quantity=1), _mark(), _flat_pricer, ctx={}) is None


def test_partial_close_sheds_half():
    c = rescue.build_partial_close(_pos(quantity=4, max_loss_total=1400.0),
                                   _mark(current_value=2.50), _flat_pricer, ctx={})
    assert c["action"] == "partial_close"
    # close 2 of 4
    assert c["gross_cash"] == -2.50 * 100 * 2
    assert c["commission"] == 2 * 2 * 0.65
    assert c["new_max_loss"] == round(1400.0 * 2 / 4, 2)   # 700.0
    assert c["new_short_delta"] == -0.40


def test_partial_close_none_when_no_current_value():
    assert rescue.build_partial_close(_pos(quantity=2), _mark(current_value=None),
                                      _flat_pricer, ctx={}) is None


# --------------------------------------------------------------------------- #
# build_narrow
# --------------------------------------------------------------------------- #
def test_narrow_pcs_reduces_width():
    c = rescue.build_narrow(_pos(), _mark(), _flat_pricer, ctx={})
    assert c["action"] == "narrow"
    # PCS: new_long = short(100) - round(5/2)=2 -> 98 ; new_width = |100-98| = 2
    assert c["new_width"] == 2.0
    assert c["new_width"] < 5.0
    # flat pricer => p_old==p_new => gross 0
    assert c["gross_cash"] == 0.0
    assert c["commission"] == 2 * 1 * 0.65


def test_narrow_none_when_width_one():
    assert rescue.build_narrow(_pos(width=1.0, long_strike=99.0), _mark(),
                               _flat_pricer, ctx={}) is None


def test_narrow_none_for_ic():
    assert rescue.build_narrow(_pos(strategy="IC"), _mark(), _flat_pricer, ctx={}) is None


def test_narrow_none_when_unpriceable():
    assert rescue.build_narrow(_pos(), _mark(), _dead_pricer, ctx={}) is None


# --------------------------------------------------------------------------- #
# build_convert_ic
# --------------------------------------------------------------------------- #
def test_convert_ic_collects_credit_and_cuts_max_loss():
    c = rescue.build_convert_ic(_pos(max_loss_total=350.0), _mark(), _flat_pricer, ctx={})
    assert c["action"] == "convert_ic"
    # flat pricer: ps==pl==1.0 => credit_pc=0 => gross 0 ... use a spread pricer instead:
    assert c["gross_cash"] >= 0.0


def test_convert_ic_with_credit_pricer():
    def pricer(sym, exp, right, strike):
        # lower (short) strike richer than higher (long) strike -> credit
        return 2.0 if strike < 105 else 1.0
    c = rescue.build_convert_ic(_pos(max_loss_total=350.0), _mark(current_underlying=101.0),
                                pricer, ctx={})
    assert c["gross_cash"] > 0
    assert c["new_max_loss"] < 350.0
    assert c["warnings"]


def test_convert_ic_none_for_ic():
    assert rescue.build_convert_ic(_pos(strategy="IC"), _mark(), _flat_pricer, ctx={}) is None


def test_convert_ic_none_when_unpriceable():
    assert rescue.build_convert_ic(_pos(), _mark(), _dead_pricer, ctx={}) is None


# --------------------------------------------------------------------------- #
# build_convert_butterfly
# --------------------------------------------------------------------------- #
def test_convert_butterfly_credit_cuts_max_loss():
    def pricer(sym, exp, right, strike):
        return 3.0 if strike <= 100 else 1.0
    c = rescue.build_convert_butterfly(_pos(max_loss_total=350.0), _mark(), pricer, ctx={})
    assert c["action"] == "convert_butterfly"
    assert c["gross_cash"] > 0
    assert c["new_max_loss"] < 350.0
    assert c["warnings"]


def test_convert_butterfly_none_for_ic():
    assert rescue.build_convert_butterfly(_pos(strategy="IC"), _mark(),
                                          _flat_pricer, ctx={}) is None


def test_convert_butterfly_none_when_unpriceable():
    assert rescue.build_convert_butterfly(_pos(), _mark(), _dead_pricer, ctx={}) is None


# --------------------------------------------------------------------------- #
# build_roll_down
# --------------------------------------------------------------------------- #
def test_roll_down_pcs():
    c = rescue.build_roll_down(_pos(), _mark(current_value=2.50), _flat_pricer, ctx={})
    assert c["action"] == "roll_down"
    # 4 legs commission
    assert c["commission"] == 4 * 1 * 0.65
    # PCS new_short = 100 - 5 = 95 ; new_long = 90
    # gross = (-cv + credit_new) * 100 * qty ; flat pricer credit_new = 0
    assert c["gross_cash"] == round((-2.50 + 0.0) * 100 * 1, 2)
    assert c["new_short_delta"] is None


def test_roll_down_none_when_no_current_value():
    assert rescue.build_roll_down(_pos(), _mark(current_value=None),
                                  _flat_pricer, ctx={}) is None


def test_roll_down_none_when_unpriceable():
    assert rescue.build_roll_down(_pos(), _mark(), _dead_pricer, ctx={}) is None


def test_roll_down_old_leg_unpriceable_still_valid_candidate():
    # pricer returns None for the OLD short (illiquid) but prices everything else.
    # build_roll_down prices the CLOSE legs (old short/long) inline; an illiquid
    # one-sided strike -> None must NOT land a None price in est_fill_legs.
    # (new_short = 500 - round(10) = 490, new_long = 480 -> distinct from olds.)
    def pricer(sym, expiry, right, strike):
        return None if strike == 500.0 else 1.00
    c = rescue.build_roll_down(_pos(short_strike=500.0, long_strike=490.0, width=10.0),
                               _mark(current_value=2.50), pricer, ctx={})
    assert c is not None
    # no est_fill_leg carries a None price -> the contract can be constructed
    from shared.contracts.options import RescueCandidate
    RescueCandidate(**c)   # must NOT raise
    assert all(l.get("price") is not None for l in c["est_fill_legs"])


# --------------------------------------------------------------------------- #
# build_roll_out
# --------------------------------------------------------------------------- #
def test_roll_out_adds_30_dte():
    c = rescue.build_roll_out(_pos(), _mark(current_value=2.50, dte=14), _flat_pricer, ctx={})
    assert c["action"] == "roll_out"
    assert c["new_expiry"] == "2026-08-16"   # 2026-07-17 + 30
    assert c["dte_after"] == 44
    assert c["commission"] == 4 * 1 * 0.65


def test_roll_out_none_when_no_current_value():
    assert rescue.build_roll_out(_pos(), _mark(current_value=None),
                                 _flat_pricer, ctx={}) is None


def test_roll_out_none_when_unpriceable():
    assert rescue.build_roll_out(_pos(), _mark(), _dead_pricer, ctx={}) is None


# --------------------------------------------------------------------------- #
# build_roll_down_out
# --------------------------------------------------------------------------- #
def test_roll_down_out():
    c = rescue.build_roll_down_out(_pos(), _mark(current_value=2.50, dte=14),
                                   _flat_pricer, ctx={})
    assert c["action"] == "roll_down_out"
    assert c["new_expiry"] == "2026-08-16"
    assert c["dte_after"] == 44
    assert c["commission"] == 4 * 1 * 0.65
    assert c["new_short_delta"] is None


def test_roll_down_out_none_when_unpriceable():
    assert rescue.build_roll_down_out(_pos(), _mark(current_value=2.50),
                                      _dead_pricer, ctx={}) is None


# --------------------------------------------------------------------------- #
# The roll-out expiry is a LISTED one (fixed 2026-11-28)
# --------------------------------------------------------------------------- #
# Every roll out used to reopen at the position's expiry + 30 CALENDAR days and
# fetch a chain for exactly that date. A Friday expiry + 30 is a Sunday, so the
# chain came back empty, the new legs could not be priced and the candidate
# silently left the menu - the tests above never saw it, because their pricers
# price any date. A real chain prices only the expiries Schwab lists.
_LISTED = ("2026-07-17", "2026-08-14", "2026-08-21", "2026-09-18")


def _listed_pricer(listed=_LISTED, price=1.00):
    """A pricer that, like a real chain, prices only the listed expiries."""
    def price_leg(sym, expiry, right, strike):
        return price if str(expiry)[:10] in listed else None
    price_leg.listed_expiries = lambda sym: list(listed)
    return price_leg


def _single_long():
    return {"symbol": "AAPL", "strategy": "LONG_CALL", "short_strike": 100.0,
            "expiration": "2026-07-17", "entry_credit": -2.0, "quantity": 1}


def _single_short():
    return {"symbol": "AAPL", "strategy": "NAKED_PUT", "short_strike": 100.0,
            "expiration": "2026-07-17", "entry_credit": 2.0, "quantity": 1}


def _debit():
    return {"symbol": "AAPL", "strategy": "VERT_CALL_DEBIT", "long_strike": 100.0,
            "short_strike": 105.0, "expiration": "2026-07-17",
            "entry_credit": -2.0, "quantity": 1}


def _fly():
    return {"symbol": "AAPL", "strategy": "BUTTERFLY_CALL", "expiration": "2026-07-17",
            "entry_credit": -1.0, "quantity": 1,
            "legs": [{"right": "CALL", "side": "long", "strike": 95.0, "qty": 1},
                     {"right": "CALL", "side": "short", "strike": 100.0, "qty": 2},
                     {"right": "CALL", "side": "long", "strike": 105.0, "qty": 1}]}


def _rolls(pricer):
    """Every roll-out candidate each builder family offers, by name."""
    m = _mark(current_value=2.50, dte=14)
    return {
        "roll_out": rescue.build_roll_out(_pos(), m, pricer, ctx={}),
        "roll_out_ic": rescue.build_roll_out(_pos(strategy="IC", call_short=110.0,
                                                call_long=115.0), m, pricer, ctx={}),
        "roll_down_out": rescue.build_roll_down_out(_pos(), m, pricer, ctx={}),
        "single_long": next((c for c in rescue.single_candidates(_single_long(), m, pricer)
                             if c["action"] == "roll_out"), None),
        "single_short": next((c for c in rescue.single_candidates(_single_short(), m, pricer)
                              if c["action"] == "roll"), None),
        "debit": next((c for c in rescue.debit_candidates(_debit(), m, pricer)
                       if c["action"] == "roll_out"), None),
        "range": next((c for c in rescue.range_candidates(_fly(), m, pricer)
                       if c["action"] == "roll_out"), None),
    }


def test_every_roll_out_reopens_on_a_listed_expiry():
    # 2026-07-17 + 30 = Sunday 2026-08-16; the nearest listed is Fri 08-14.
    for name, c in _rolls(_listed_pricer()).items():
        assert c is not None, f"{name}: the roll out left the menu"
        assert c["new_expiry"] == "2026-08-14", name
        assert c["dte_after"] == 14 + 28, name
        reopen = [l for l in c["est_fill_legs"] if l["expiry"] != "2026-07-17"]
        assert reopen and all(l["expiry"] == "2026-08-14" for l in reopen), name


def test_the_rationale_names_the_real_days_added():
    c = _rolls(_listed_pricer())
    assert "+28 days" in c["roll_out"]["rationale"][0]
    assert "+28 days" in c["roll_down_out"]["rationale"][0]


def test_roll_expiry_takes_the_listed_one_nearest_the_target():
    p = _listed_pricer()
    assert rescue._roll_expiry(p, "AAPL", "2026-07-17") == ("2026-08-14", 28)


def test_roll_expiry_breaks_a_tie_toward_more_time():
    p = _listed_pricer(("2026-07-17", "2026-08-14", "2026-08-18"))
    assert rescue._roll_expiry(p, "AAPL", "2026-07-17") == ("2026-08-18", 32)


def test_roll_expiry_on_a_monthly_only_name_takes_the_next_monthly():
    p = _listed_pricer(("2026-07-17", "2026-09-18"))
    assert rescue._roll_expiry(p, "AAPL", "2026-07-17") == ("2026-09-18", 63)


def test_roll_expiry_never_picks_the_position_own_or_an_earlier_expiry():
    p = _listed_pricer(("2026-07-10", "2026-07-17", "2026-07-24"))
    assert rescue._roll_expiry(p, "AAPL", "2026-07-17") == ("2026-07-24", 7)


def test_roll_expiry_without_a_list_keeps_the_calendar_date():
    # A pricer with no list (the fakes above), or a list that failed to load,
    # leaves the old behaviour: the chain fetch for that date decides.
    assert rescue._roll_expiry(_flat_pricer, "AAPL", "2026-07-17") == ("2026-08-16", 30)
    p = _listed_pricer(())
    assert rescue._roll_expiry(p, "AAPL", "2026-07-17") == ("2026-08-16", 30)


def test_roll_expiry_reads_its_days_from_config(monkeypatch):
    monkeypatch.setattr(rescue._trade_mgmt, "rescue_roll_out_days", lambda: 7)
    p = _listed_pricer(("2026-07-17", "2026-07-24", "2026-08-14"))
    assert rescue._roll_expiry(p, "AAPL", "2026-07-17") == ("2026-07-24", 7)


# --------------------------------------------------------------------------- #
# build_inverted (advisory)
# --------------------------------------------------------------------------- #
def test_inverted_none_for_pcs():
    assert rescue.build_inverted(_pos(strategy="PCS"), _mark(), _flat_pricer, ctx={}) is None


def test_inverted_advisory_for_ic():
    c = rescue.build_inverted(_pos(strategy="IC", call_short=110.0, call_long=115.0),
                              _mark(), _flat_pricer, ctx={})
    assert c["action"] == "inverted"
    assert c["apply_kind"] == "advisory"
    assert c["gross_cash"] == 0.0
    assert c["commission"] == 0.0
    assert c["net_cash"] == 0.0
    assert c["new_max_loss"] is None
    assert c["est_fill_legs"] == []


# --------------------------------------------------------------------------- #
# build_broken_wing (advisory)
# --------------------------------------------------------------------------- #
def test_broken_wing_advisory_for_pcs():
    c = rescue.build_broken_wing(_pos(), _mark(), _flat_pricer, ctx={})
    # A PCS 100/95 gains the call spread 100/110 (two widths): real legs now.
    assert c["action"] == "broken_wing"
    assert c["apply_kind"] == "advisory"
    legs = {(l["side"], l["right"], l["strike"]) for l in c["est_fill_legs"]}
    short = _pos()["short_strike"]
    w = _pos()["width"]
    assert legs == {("SELL", "CALL", short), ("BUY", "CALL", short + 2 * w)}


def test_broken_wing_none_for_ic():
    assert rescue.build_broken_wing(_pos(strategy="IC"), _mark(), _flat_pricer, ctx={}) is None


# --------------------------------------------------------------------------- #
# build_futures_hedge (advisory)
# --------------------------------------------------------------------------- #
def test_futures_hedge_none_for_equity_ctx():
    assert rescue.build_futures_hedge(_pos(), _mark(), _flat_pricer,
                                      ctx={"kind": "equity"}) is None


def test_futures_hedge_advisory_for_index():
    c = rescue.build_futures_hedge(_pos(quantity=2), _mark(current_short_delta=-0.40),
                                   _flat_pricer, ctx={"kind": "index"})
    assert c["action"] == "futures_hedge"
    assert c["apply_kind"] == "advisory"
    # net_delta_shares = round(-0.40 * 100 * 2) = -80 ; n = max(1, round(80/5)) = 16
    assert c["commission"] == rescue.futures_commission(16)
    assert c["net_cash"] == round(-c["commission"], 2)
    assert c["gross_cash"] == 0.0


# --------------------------------------------------------------------------- #
# roll_out / roll_down_out carry the CLOSE pair too (2026-08-20)
#
# These two used to emit only the 2 reopening legs while net_cash included the
# close debit (-cv). paper_adjust reprices est_fill_legs uniformly, so even
# UNCHANGED quotes read as drift equal to the whole close cost (measured 187%
# vs the 15% tolerance) -> every live apply refused with "prices moved". And
# when repricing was unavailable the apply fell back to closing the old spread
# at scratch, overstating equity by (cv - entry_credit) x 100 x qty.
# --------------------------------------------------------------------------- #

def _keyed_pricer(prices):
    """price_leg keyed by (expiry, strike)."""
    def _pl(sym, expiry, right, strike):
        return prices.get((str(expiry), float(strike)))
    return _pl


def test_roll_out_emits_the_close_pair_first_at_the_old_expiry():
    pl = _keyed_pricer({("2026-07-17", 100.0): 3.00, ("2026-07-17", 95.0): 0.50,
                        ("2026-08-16", 100.0): 4.20, ("2026-08-16", 95.0): 1.70})
    c = rescue.build_roll_out(_pos(), _mark(current_value=2.50), pl, ctx={})
    legs = c["est_fill_legs"]
    assert [(g["side"], g["strike"], g["expiry"]) for g in legs] == [
        ("BUY", 100.0, "2026-07-17"),   # close: buy back the old short
        ("SELL", 95.0, "2026-07-17"),   # close: sell the old long
        ("SELL", 100.0, "2026-08-16"),  # reopen
        ("BUY", 95.0, "2026-08-16"),
    ]
    assert legs[0]["price"] == 3.00 and legs[1]["price"] == 0.50


def test_roll_out_leg_reprice_matches_its_own_net_cash():
    """The stale guard's basis: repricing est_fill_legs with the SAME pricer that
    built the candidate must land on net_cash (leg-based close ~ cv). Pre-fix the
    two differed by the entire close debit."""
    prices = {("2026-07-17", 100.0): 3.00, ("2026-07-17", 95.0): 0.50,
              ("2026-08-16", 100.0): 4.20, ("2026-08-16", 95.0): 1.70}
    pl = _keyed_pricer(prices)
    c = rescue.build_roll_out(_pos(), _mark(current_value=2.50), pl, ctx={})
    gross = 0.0
    for g in c["est_fill_legs"]:
        sign = 1.0 if g["side"] == "SELL" else -1.0
        gross += sign * g["price"] * 100 * g["qty"]
    assert round(gross - c["commission"], 2) == c["net_cash"]


def test_roll_down_out_emits_the_close_pair_too():
    prices = {("2026-07-17", 100.0): 3.00, ("2026-07-17", 95.0): 0.50,
              ("2026-08-16", 95.0): 2.10, ("2026-08-16", 90.0): 0.90}
    c = rescue.build_roll_down_out(_pos(), _mark(current_value=2.50),
                                   _keyed_pricer(prices), ctx={})
    legs = c["est_fill_legs"]
    assert len(legs) == 4
    assert legs[0]["side"] == "BUY" and legs[0]["expiry"] == "2026-07-17"
    gross = sum((1.0 if g["side"] == "SELL" else -1.0) * g["price"] * 100
                for g in legs)
    assert round(gross - c["commission"], 2) == c["net_cash"]


def test_roll_out_close_pair_falls_back_to_the_marks_cv_split():
    """Old legs unpriceable (illiquid/off-hours): the close pair carries the
    mark's cv on the BUY-back and 0.0 on the sell, so the pair debit IS cv —
    the exact number net_cash used — never a fabricated 0.0-0.0 scratch."""
    pl = _keyed_pricer({("2026-08-16", 100.0): 4.20, ("2026-08-16", 95.0): 1.70})
    c = rescue.build_roll_out(_pos(), _mark(current_value=2.50), pl, ctx={})
    legs = c["est_fill_legs"]
    assert legs[0]["price"] == 2.50 and legs[1]["price"] == 0.0


def test_roll_down_close_pair_uses_the_cv_split_when_unpriceable():
    """The 4-leg roll_down had the same hole one layer down: _leg coalesced an
    unpriceable close leg to 0.0, and paper_adjust's _pair_debit read that as a
    REAL price — booking a credit-to-close when only the long was priceable."""
    prices = {("2026-07-17", 95.0): 2.10, ("2026-07-17", 90.0): 0.90}
    # old short (100) unpriceable; new strikes 95/90 priceable
    c = rescue.build_roll_down(_pos(), _mark(current_value=2.50),
                               _keyed_pricer(prices), ctx={})
    legs = c["est_fill_legs"]
    assert legs[0]["price"] == 2.50 and legs[1]["price"] == 0.0


# --------------------------------------------------------------------------- #
# Closing an IRON CONDOR is four legs, not two (2026-08-20)
# --------------------------------------------------------------------------- #

def test_close_charges_four_legs_for_an_iron_condor():
    """`commission_for(2, ...)` is right for a vertical — buy back the short,
    sell the long. An IC has BOTH a put spread and a call spread, so closing it
    is four legs; charging two understated the cost by $0.65 x 2 x qty and made
    every IC close look cheaper than it is."""
    ic = _pos(strategy="IC", quantity=3)
    c = rescue.build_close(ic, _mark(current_value=2.50), _flat_pricer, ctx={})
    assert c["commission"] == round(4 * 3 * 0.65, 4)


def test_close_still_charges_two_legs_for_a_vertical():
    for strat in ("PCS", "CCS"):
        c = rescue.build_close(_pos(strategy=strat, quantity=3),
                               _mark(current_value=2.50), _flat_pricer, ctx={})
        assert c["commission"] == round(2 * 3 * 0.65, 4), strat


def test_partial_close_charges_four_legs_for_an_iron_condor():
    ic = _pos(strategy="IC", quantity=4)
    c = rescue.build_partial_close(ic, _mark(current_value=2.50), _flat_pricer, ctx={})
    assert c is not None
    closed_qty = 4 // 2
    assert c["commission"] == round(4 * closed_qty * 0.65, 4)


def test_close_net_cash_reflects_the_higher_ic_commission():
    ic = _pos(strategy="IC", quantity=3)
    c = rescue.build_close(ic, _mark(current_value=2.50), _flat_pricer, ctx={})
    assert c["net_cash"] == round(c["gross_cash"] - c["commission"], 2)


# --------------------------------------------------------------------------- #
# AC-13: "max loss after" is the risk of the position that REMAINS
# --------------------------------------------------------------------------- #
# A roll closes the tested spread - that loss is realized, in cash, at once -
# and opens a new one. The builders computed the new position's max loss from
# ``entry credit + net roll cash``, which subtracts the realized loss a second
# time: a 10-wide spread sold for 2.40, closed at 5.40 and reopened for 2.40 was
# given a max loss of $1,060 where the new spread risks $760.

def _roll_pricer(new_short, new_long, short_px, long_px):
    def pricer(sym, expiry, right, strike):
        if strike == new_short:
            return short_px
        if strike == new_long:
            return long_px
        return 1.00
    return pricer


def _tested():
    return (_pos(short_strike=100.0, long_strike=90.0, width=10.0,
                 entry_credit=2.40, max_loss_total=760.0),
            _mark(current_value=5.40))


def test_roll_down_max_loss_is_the_new_spreads_own_risk():
    pos, mark = _tested()
    c = rescue.build_roll_down(pos, mark, _roll_pricer(90.0, 80.0, 3.40, 1.00), ctx={})
    assert c["gross_cash"] == round((-5.40 + 2.40) * 100, 2)      # -300: what the roll costs
    assert c["new_max_loss"] == 760.0                              # was 1060.0


def test_roll_out_max_loss_is_the_new_spreads_own_risk():
    pos, mark = _tested()
    c = rescue.build_roll_out(pos, mark, _roll_pricer(100.0, 90.0, 3.40, 1.00), ctx={})
    assert c["new_max_loss"] == 760.0


def test_roll_down_out_max_loss_is_the_new_spreads_own_risk():
    pos, mark = _tested()
    c = rescue.build_roll_down_out(pos, mark, _roll_pricer(90.0, 80.0, 3.40, 1.00),
                                   ctx={})
    assert c["new_max_loss"] == 760.0


def test_narrow_max_loss_is_the_narrower_spreads_own_risk():
    """Selling the old long and buying a closer one is a debit, realized at
    once. The remaining spread risks its new width less the ORIGINAL credit."""
    pos, mark = _tested()

    def pricer(sym, expiry, right, strike):
        return 0.50 if strike == 90.0 else 1.50          # old long 0.50, new long 1.50

    c = rescue.build_narrow(pos, mark, pricer, ctx={})
    assert c["gross_cash"] == -100.0
    assert c["new_width"] == 5.0
    assert c["new_max_loss"] == round(5.0 * 100 - 240.0, 2)        # 260, was 360
