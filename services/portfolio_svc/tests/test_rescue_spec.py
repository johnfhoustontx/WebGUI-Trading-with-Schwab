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
