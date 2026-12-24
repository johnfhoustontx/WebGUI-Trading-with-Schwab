"""The rescue spec a Holdings option row carries for its Rescue button."""
import pytest

from services.portfolio_svc import rescue_spec as rs
from services.portfolio_svc import stop_alerts as sa


def _pos(right, strike, qty, avg, root="NVDA", expiry="261218"):
    return {"symbol": f"{root:<6}{expiry}{right}{int(strike * 1000):08d}",
            "underlying": root, "asset_type": "OPTION", "quantity": qty,
            "avg_price": avg, "market_value": qty * (avg or 0.0) * 100}


def _group(*positions):
    (group,) = sa.grouping.pair_options(list(positions))
    return group


@pytest.mark.parametrize("legs,strategy,short,long_,entry", [
    ((_pos("P", 170, -2, 2.50), _pos("P", 165, 2, 1.50)), "PCS", 170.0, 165.0, 1.00),
    ((_pos("C", 180, -2, 2.50), _pos("C", 185, 2, 1.50)), "CCS", 180.0, 185.0, 1.00),
    ((_pos("C", 185, -2, 1.50), _pos("C", 180, 2, 2.50)), "VERT_CALL_DEBIT", 185.0, 180.0, -1.00),
    ((_pos("P", 165, -2, 1.50), _pos("P", 170, 2, 2.50)), "VERT_PUT_DEBIT", 165.0, 170.0, -1.00),
])
def test_a_vertical_is_named_by_its_right_and_which_way_the_money_went(
        legs, strategy, short, long_, entry):
    spec = rs.spec_for(_group(*legs))
    assert spec == {"symbol": "NVDA", "expiration": "2026-12-18", "quantity": 2,
                    "strategy": strategy, "short_strike": short,
                    "long_strike": long_, "entry_credit": pytest.approx(entry)}


@pytest.mark.parametrize("right,qty,strategy,entry", [
    ("C", 3, "LONG_CALL", -2.50), ("P", 3, "LONG_PUT", -2.50),
    ("C", -3, "NAKED_CALL", 2.50), ("P", -3, "NAKED_PUT", 2.50),
])
def test_a_single_option_is_signed_by_the_side_it_is_held_on(right, qty, strategy, entry):
    spec = rs.spec_for(_group(_pos(right, 170, qty, 2.50)))
    assert spec == {"symbol": "NVDA", "expiration": "2026-12-18", "quantity": 3,
                    "strategy": strategy, "short_strike": 170.0, "entry_credit": entry}
    assert "long_strike" not in spec


def test_a_trade_the_engine_could_not_read_has_no_spec():
    assert rs.spec_for(None) is None
    # an option whose symbol is not an OCC symbol: no expiration, no strike
    odd = dict(_pos("P", 170, -1, 2.50), symbol="ODDBALL")
    assert rs.spec_for(_group(odd)) is None
    # no opening price
    assert rs.spec_for(_group(_pos("P", 170, -1, 0.0))) is None
    assert rs.spec_for(_group(_pos("P", 170, -1, None))) is None
    # a fractional contract count
    half = _group(_pos("P", 170, -1, 2.50))
    assert rs.spec_for(dict(half, contracts=-0.5)) is None
    # a credit spread whose opening prices say it paid
    upside_down = _group(_pos("P", 170, -2, 1.00), _pos("P", 165, 2, 1.50))
    assert rs.spec_for(upside_down) is None
    # the partner: the same spread with real prices is read
    assert rs.spec_for(_group(_pos("P", 170, -2, 2.50), _pos("P", 165, 2, 1.50)))


def test_the_spec_holds_no_account_and_no_contract_symbol():
    spec = rs.spec_for(_group(_pos("P", 170, -2, 2.50), _pos("P", 165, 2, 1.50)))
    assert set(spec) == {"symbol", "strategy", "short_strike", "long_strike",
                         "expiration", "quantity", "entry_credit"}


def test_the_title_names_the_trade():
    spread = _group(_pos("P", 170, -2, 2.50), _pos("P", 165, 2, 1.50))
    assert rs.title_for(spread) == "NVDA Put Credit Spread 170.00 / 165.00 · 2026-12-18"
    single = _group(_pos("C", 1170, 1, 2.50))
    assert rs.title_for(single) == "NVDA Long Call 1,170.00 · 2026-12-18"


# ── a butterfly and an iron condor (two spreads shown as one trade) ──────────

def _combined(*positions):
    (group,) = sa.grouping.pair_options(list(positions), combine=True)
    return group


def _fly():
    return _combined(_pos("C", 420, 2, 12.00, root="TSLA"),
                     _pos("C", 430, -4, 6.29, root="TSLA"),
                     _pos("C", 440, 2, 3.47, root="TSLA"))


def _ic():
    return _combined(_pos("P", 170, -2, 2.50), _pos("P", 165, 2, 1.50),
                     _pos("C", 190, -2, 2.00), _pos("C", 195, 2, 1.20))


def test_a_butterfly_goes_up_as_the_engines_range_family():
    spec = rs.spec_for(_fly())
    assert spec == {
        "symbol": "TSLA", "expiration": "2026-12-18", "quantity": 2,
        "strategy": "BUTTERFLY_CALL", "entry_credit": pytest.approx(-2.89),
        "legs": [{"right": "CALL", "side": "long", "strike": 420.0, "qty": 1},
                 {"right": "CALL", "side": "short", "strike": 430.0, "qty": 2},
                 {"right": "CALL", "side": "long", "strike": 440.0, "qty": 1}]}
    assert rs.title_for(_fly()) == (
        "TSLA Call Butterfly 420.00 / 430.00 / 440.00 · 2026-12-18")


def test_an_iron_condor_goes_up_as_ic_with_a_positive_entry():
    spec = rs.spec_for(_ic())
    assert spec == {
        "symbol": "NVDA", "expiration": "2026-12-18", "quantity": 2, "strategy": "IC",
        "short_strike": 170.0, "long_strike": 165.0, "call_short": 190.0,
        "call_long": 195.0, "entry_credit": pytest.approx(1.80)}


def _put_condor(sign=1):
    return _combined(_pos("P", 330, sign * 9, 2.10, root="AAPL"),
                     _pos("P", 327.5, -sign * 9, 0.55, root="AAPL"),
                     _pos("P", 322.5, -sign * 9, 1.10, root="AAPL"),
                     _pos("P", 320, sign * 9, 0.63, root="AAPL"))


def test_a_long_put_condor_goes_up_as_the_engines_range_family():
    spec = rs.spec_for(_put_condor())
    assert spec == {
        "symbol": "AAPL", "expiration": "2026-12-18", "quantity": 9,
        "strategy": "CONDOR_PUT", "entry_credit": pytest.approx(-1.08),
        "legs": [{"right": "PUT", "side": "long", "strike": 320.0, "qty": 1},
                 {"right": "PUT", "side": "short", "strike": 322.5, "qty": 1},
                 {"right": "PUT", "side": "short", "strike": 327.5, "qty": 1},
                 {"right": "PUT", "side": "long", "strike": 330.0, "qty": 1}]}
    assert rs.title_for(_put_condor()) == (
        "AAPL Put Condor 320.00 / 322.50 / 327.50 / 330.00 · 2026-12-18")
    trade = sa._trade("Trading", _put_condor())
    assert (trade["side"], trade["entry"]) == ("debit", pytest.approx(1.08))


def test_a_short_condor_the_engine_has_no_family_for_has_no_spec():
    assert rs.spec_for(_put_condor(sign=-1)) is None


def test_a_combined_trade_with_no_opening_price_has_no_spec():
    fly = _fly()
    fly["legs"][1]["avg_price"] = None
    assert rs.spec_for(fly) is None
    assert rs.spec_for(_fly()) is not None              # the partner


def test_the_stop_monitor_reads_a_combined_trade_at_its_net_price():
    trade = sa._trade("Trading", _fly())
    assert (trade["side"], trade["strikes"]) == ("debit", "420.00/430.00/440.00")
    assert trade["entry"] == pytest.approx(2.89)
    # 2 x 12.00 - 4 x 6.29 + 2 x 3.47 per the helper's marks = its opening value
    assert trade["mark"] == pytest.approx(2.89)
    assert len(trade["symbols"]) == 3 and trade["contracts"] == 2
    # each leg's mark is per contract of THAT leg: the body is not doubled
    assert [round(leg["mark"], 2) for leg in trade["legs"]] == [12.00, 6.29, 3.47]
    ic = sa._trade("Trading", _ic())
    assert (ic["side"], ic["entry"]) == ("credit", pytest.approx(1.80))
    assert ic["mark"] == pytest.approx(1.80) and len(ic["symbols"]) == 4


@pytest.mark.parametrize("sold", [5.0, 3.0])            # for a credit, for a debit
def test_a_backspread_has_no_rescue_spec(sold):
    """The rescue engine has no family for one: no button, never a guess."""
    group = _combined(_pos("P", 600, -1, sold), _pos("P", 590, 2, 2.00))
    assert group["kind"] == "backspread"
    assert rs.spec_for(group) is None
