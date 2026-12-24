"""Tests for ``src.grouping`` - one account's positions into Shares / Options.

The rule under test is the one the Holdings tab shows: a long and a short leg
of the same underlying, expiration and right pair into ONE vertical spread,
credit or debit by the strikes, never by today's prices.
"""
import pytest

from src.grouping import group_positions, group_value, pair_options, parse_option_symbol


def _opt(symbol, qty, avg, mv, day=0.0, total=0.0, underlying="SPY"):
    return {"symbol": symbol, "asset_type": "OPTION", "underlying": underlying,
            "quantity": qty, "avg_price": avg, "market_value": mv,
            "day_pl": day, "total_pl": total}


def _eq(symbol, qty=10, asset_type="EQUITY"):
    return {"symbol": symbol, "asset_type": asset_type, "underlying": symbol,
            "quantity": qty, "avg_price": 100.0, "market_value": qty * 110.0,
            "day_pl": 5.0, "total_pl": qty * 10.0}


# --- parse_option_symbol ----------------------------------------------------

def test_parse_occ_symbol():
    assert parse_option_symbol("SPY   261218P00600000") == {
        "root": "SPY", "expiry": "2026-12-18", "right": "P", "strike": 600.0}
    assert parse_option_symbol("AAPL  270115C00187500")["strike"] == 187.5


@pytest.mark.parametrize("bad", ["AAPL", "", None, 42, "SPY 2612P600"])
def test_parse_refuses_what_is_not_occ(bad):
    assert parse_option_symbol(bad) is None


# --- shares / options / other -------------------------------------------------

def test_group_positions_splits_by_asset_type():
    got = group_positions([
        _eq("MSFT"), _eq("SPY", asset_type="COLLECTIVE_INVESTMENT"), _eq("AAPL"),
        _opt("SPY   261218C00700000", 1, 2.0, 150.0),
        {"symbol": "/ES", "asset_type": "FUTURE", "quantity": 1, "market_value": 0.0},
    ])
    assert [p["symbol"] for p in got["shares"]] == ["AAPL", "MSFT", "SPY"]
    assert len(got["options"]) == 1
    assert [p["symbol"] for p in got["other"]] == ["/ES"]


def test_group_positions_tolerates_none():
    assert group_positions(None) == {"shares": [], "options": [], "other": []}


# --- the four verticals ---------------------------------------------------------

@pytest.mark.parametrize("short_sym,long_sym,label,credit", [
    ("SPY   261218P00600000", "SPY   261218P00595000", "Put Credit Spread", True),
    ("SPY   261218C00700000", "SPY   261218C00705000", "Call Credit Spread", True),
    ("SPY   261218C00705000", "SPY   261218C00700000", "Call Debit Spread", False),
    ("SPY   261218P00595000", "SPY   261218P00600000", "Put Debit Spread", False),
])
def test_a_long_and_a_short_leg_pair_into_one_spread(short_sym, long_sym, label, credit):
    groups = pair_options([_opt(short_sym, -2, 3.0, -500.0),
                           _opt(long_sym, 2, 1.0, 150.0)])
    assert len(groups) == 1
    g = groups[0]
    assert g["kind"] == "spread"
    assert g["label"] == label
    assert g["credit"] is credit
    assert g["contracts"] == 2
    assert g["expiry"] == "2026-12-18"


def test_credit_spread_value_is_net_of_both_legs():
    g = pair_options([
        _opt("SPY   261218P00600000", -2, 3.00, -500.0, day=-20.0, total=100.0),
        _opt("SPY   261218P00595000", 2, 1.00, 150.0, day=8.0, total=-50.0),
    ])[0]
    v = group_value(g)
    assert v["market_value"] == pytest.approx(-350.0)
    assert v["day_pl"] == pytest.approx(-12.0)
    assert v["total_pl"] == pytest.approx(50.0)
    assert v["entry"] == pytest.approx(2.00)      # 3.00 taken - 1.00 paid
    assert v["mark"] == pytest.approx(1.75)       # 350 / (2 contracts x 100)


def test_debit_spread_entry_reads_as_the_debit_paid():
    g = pair_options([
        _opt("SPY   261218C00700000", 1, 4.00, 450.0),
        _opt("SPY   261218C00705000", -1, 1.50, -200.0),
    ])[0]
    assert g["credit"] is False
    v = group_value(g)
    assert v["entry"] == pytest.approx(2.50)
    assert v["mark"] == pytest.approx(2.50)


# --- what does NOT pair --------------------------------------------------------

def test_different_expirations_never_pair():
    groups = pair_options([_opt("SPY   261218P00600000", -1, 3.0, -300.0),
                           _opt("SPY   270115P00595000", 1, 2.0, 200.0)])
    assert [g["kind"] for g in groups] == ["single", "single"]


def test_a_call_and_a_put_never_pair():
    groups = pair_options([_opt("SPY   261218P00600000", -1, 3.0, -300.0),
                           _opt("SPY   261218C00700000", 1, 2.0, 200.0)])
    assert [g["kind"] for g in groups] == ["single", "single"]


def test_two_longs_stay_two_options():
    groups = pair_options([_opt("SPY   261218P00600000", 1, 3.0, 300.0),
                           _opt("SPY   261218P00595000", 1, 2.0, 200.0)])
    assert [g["label"] for g in groups] == ["Long Put", "Long Put"]


def test_different_underlyings_never_pair():
    groups = pair_options([
        _opt("SPY   261218P00600000", -1, 3.0, -300.0),
        _opt("QQQ   261218P00500000", 1, 2.0, 200.0, underlying="QQQ"),
    ])
    assert [g["kind"] for g in groups] == ["single", "single"]


# --- uneven and many legs ---------------------------------------------------------

def test_uneven_legs_pair_the_smaller_count_and_leave_the_rest_single():
    groups = pair_options([
        _opt("SPY   261218P00600000", -3, 3.0, -900.0, day=-30.0, total=60.0),
        _opt("SPY   261218P00595000", 1, 1.0, 100.0),
    ])
    spread = [g for g in groups if g["kind"] == "spread"][0]
    single = [g for g in groups if g["kind"] == "single"][0]
    assert spread["contracts"] == 1
    assert single["contracts"] == -2 and single["label"] == "Short Put"
    # the short leg's money splits by contract count: 1/3 to the spread, 2/3 left
    assert spread["legs"][0]["market_value"] == pytest.approx(-300.0)
    assert single["legs"][0]["market_value"] == pytest.approx(-600.0)
    assert single["legs"][0]["total_pl"] == pytest.approx(40.0)
    # nothing is created or lost by the split
    total_mv = sum(group_value(g)["market_value"] for g in groups)
    assert total_mv == pytest.approx(-800.0)


def test_iron_condor_shows_as_its_two_credit_spreads():
    groups = pair_options([
        _opt("SPY   261218P00590000", -1, 2.0, -150.0),
        _opt("SPY   261218P00585000", 1, 1.0, 80.0),
        _opt("SPY   261218C00620000", -1, 2.0, -150.0),
        _opt("SPY   261218C00625000", 1, 1.0, 80.0),
    ])
    assert sorted(g["label"] for g in groups) == ["Call Credit Spread", "Put Credit Spread"]
    put = [g for g in groups if g["right"] == "P"][0]
    assert put["short_strike"] == 590.0 and put["long_strike"] == 585.0


def test_closest_strikes_pair_first():
    # Short 600; longs at 595 and 580. The 595 is the closer wing.
    groups = pair_options([
        _opt("SPY   261218P00600000", -1, 3.0, -300.0),
        _opt("SPY   261218P00580000", 1, 0.5, 50.0),
        _opt("SPY   261218P00595000", 1, 1.0, 100.0),
    ])
    spread = [g for g in groups if g["kind"] == "spread"][0]
    assert spread["strikes"] == (595.0, 600.0)
    single = [g for g in groups if g["kind"] == "single"][0]
    assert single["strikes"] == (580.0,) and single["label"] == "Long Put"


def test_an_unparseable_option_is_still_shown():
    groups = pair_options([_opt("WEIRD", 1, 1.0, 100.0)])
    assert len(groups) == 1 and groups[0]["legs"][0]["symbol"] == "WEIRD"


def test_inputs_are_not_mutated():
    short = _opt("SPY   261218P00600000", -3, 3.0, -900.0)
    long_ = _opt("SPY   261218P00595000", 1, 1.0, 100.0)
    before = (dict(short), dict(long_))
    pair_options([short, long_])
    assert (short, long_) == before


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf"), True, "x"],
                         ids=["nan", "inf", "-inf", "True", "'x'"])
def test_a_bad_leg_value_reads_as_a_missing_one(bad):
    # 2026-11-28: ``_num`` passed NaN and the infinities, so one bad leg made
    # the whole group's market value nan, and a True added $1.
    def value(v):
        return group_value({"legs": [{"market_value": v}, {"market_value": 100.0}]})
    assert value(bad) == value(None)


# --- two spreads that are one trade (2026-12-01) ------------------------------

from src.grouping import combine_spreads, net_entry  # noqa: E402


def _tsla_butterfly(n=2):
    """Bought the 420/430 call spread for 4.81, then sold the 430/440 for 1.42:
    Schwab reports the 430 as ONE position, short twice the contracts."""
    return [
        _opt("TSLA  261202C00420000", n, 12.00, n * 1150.0, day=-60.0, total=-100.0,
             underlying="TSLA"),
        _opt("TSLA  261202C00430000", -2 * n, 7.19 - 0.90, -2 * n * 400.0, day=-30.0,
             total=40.0, underlying="TSLA"),
        _opt("TSLA  261202C00440000", n, 3.47, n * 50.0, day=5.0, total=-18.0,
             underlying="TSLA"),
    ]


def test_a_debit_and_a_credit_spread_sharing_the_short_strike_are_a_butterfly():
    (g,) = pair_options(_tsla_butterfly(), combine=True)
    assert (g["kind"], g["label"]) == ("butterfly", "Call Butterfly")
    assert g["strikes"] == (420.0, 430.0, 440.0) and g["contracts"] == 2
    assert g["right"] == "C" and g["credit"] is False
    # the body is one position again, short twice the contracts
    assert [(p["quantity"]) for p in g["legs"]] == [2, -4, 2]
    assert g["legs"][1]["market_value"] == pytest.approx(-1600.0)
    assert g["legs"][1]["total_pl"] == pytest.approx(40.0)
    v = group_value(g)
    # nothing is created or lost by the merge
    assert v["market_value"] == pytest.approx(2300.0 - 1600.0 + 100.0)
    assert v["day_pl"] == pytest.approx(-85.0) and v["total_pl"] == pytest.approx(-78.0)
    # 12.00 - 2 x 6.29 + 3.47 = 2.89 a share paid; worth 8.00 / 2 = 4.00 now
    assert v["entry"] == pytest.approx(2.89) and net_entry(g) == pytest.approx(2.89)
    assert v["mark"] == pytest.approx(4.00)


def test_without_combine_the_same_legs_stay_two_spreads():
    groups = pair_options(_tsla_butterfly())
    assert sorted(g["label"] for g in groups) == ["Call Credit Spread", "Call Debit Spread"]


def test_unequal_wings_or_unequal_contracts_stay_two_spreads():
    broken = _tsla_butterfly()
    broken[2] = _opt("TSLA  261202C00445000", 2, 3.0, 80.0, underlying="TSLA")
    assert sorted(g["kind"] for g in pair_options(broken, combine=True)) == [
        "spread", "spread"]
    uneven = [
        _opt("TSLA  261202C00420000", 3, 12.0, 3450.0, underlying="TSLA"),
        _opt("TSLA  261202C00430000", -5, 6.0, -2000.0, underlying="TSLA"),
        _opt("TSLA  261202C00440000", 2, 3.0, 100.0, underlying="TSLA"),
    ]
    assert sorted(g["kind"] for g in pair_options(uneven, combine=True)) == [
        "spread", "spread"]


def _condor(call_short=620.0, call_long=625.0, n=1):
    return [
        _opt("SPY   261218P00590000", -n, 2.0, -n * 150.0),
        _opt("SPY   261218P00585000", n, 1.0, n * 80.0),
        _opt(f"SPY   261218C{int(call_short * 1000):08d}", -n, 2.5, -n * 160.0),
        _opt(f"SPY   261218C{int(call_long * 1000):08d}", n, 1.2, n * 70.0),
    ]


def test_a_put_and_a_call_credit_spread_are_an_iron_condor():
    (g,) = pair_options(_condor(), combine=True)
    assert (g["kind"], g["label"], g["right"]) == ("condor", "Iron Condor", None)
    assert g["strikes"] == (585.0, 590.0, 620.0, 625.0) and g["credit"] is True
    v = group_value(g)
    # took in 2.0 - 1.0 + 2.5 - 1.2 = 2.30; costs (150 - 80 + 160 - 70) / 100 = 1.60 to buy back
    assert v["entry"] == pytest.approx(2.30) and v["mark"] == pytest.approx(1.60)


def test_equal_short_strikes_are_an_iron_butterfly():
    (g,) = pair_options(_condor(call_short=590.0, call_long=595.0), combine=True)
    assert g["label"] == "Iron Butterfly"
    assert g["strikes"] == (585.0, 590.0, 595.0) and len(g["legs"]) == 4


def _aapl_put_condor(n=9):
    """The AAPL put condor of 2026-12-18 as Schwab reported it: four put
    positions, bought 330 / sold 327.5 and sold 322.5 / bought 320."""
    return [
        _opt("AAPL  261218P00330000", n, 2.10, n * 58.5, underlying="AAPL"),
        _opt("AAPL  261218P00327500", -n, 0.55, -n * 16.5, underlying="AAPL"),
        _opt("AAPL  261218P00322500", -n, 1.10, -n * 3.5, underlying="AAPL"),
        _opt("AAPL  261218P00320000", n, 0.63, n * 1.5, underlying="AAPL"),
    ]


def test_a_debit_and_a_credit_spread_of_one_right_with_the_shorts_inside_are_a_condor():
    (g,) = pair_options(_aapl_put_condor(), combine=True)
    assert (g["kind"], g["label"], g["right"]) == ("condor", "Put Condor", "P")
    assert g["strikes"] == (320.0, 322.5, 327.5, 330.0) and g["contracts"] == 9
    assert g["credit"] is False
    assert [p["quantity"] for p in g["legs"]] == [9, -9, -9, 9]
    v = group_value(g)
    # paid 2.10 - 0.55 - 1.10 + 0.63 = 1.08 a share; worth (58.5 - 16.5 - 3.5 + 1.5) / 100 now
    assert v["entry"] == pytest.approx(1.08) and v["mark"] == pytest.approx(0.40)


def test_a_call_condor_and_a_short_condor_are_condors_too():
    calls = [dict(p, symbol=p["symbol"].replace("P00", "C00")) for p in _aapl_put_condor()]
    # calls: bought 320 / sold 322.5 is the debit spread, sold 327.5 / bought 330 the credit
    (g,) = pair_options(calls, combine=True)
    assert (g["kind"], g["label"], g["credit"]) == ("condor", "Call Condor", False)
    short = [dict(p, quantity=-p["quantity"]) for p in _aapl_put_condor()]
    (g,) = pair_options(short, combine=True)
    assert (g["kind"], g["label"], g["credit"]) == ("condor", "Put Condor", True)


def test_a_same_right_condor_with_unequal_wings_or_unequal_contracts_stays_two_spreads():
    broken = _aapl_put_condor()
    broken[3] = _opt("AAPL  261218P00317500", 9, 0.40, 9.0, underlying="AAPL")
    assert sorted(g["kind"] for g in pair_options(broken, combine=True)) == [
        "spread", "spread"]
    uneven = _aapl_put_condor()
    uneven[2]["quantity"], uneven[3]["quantity"] = -5, 5
    assert sorted(g["kind"] for g in pair_options(uneven, combine=True)) == [
        "spread", "spread"]


def test_what_is_not_one_trade_is_left_alone():
    # the call side below the put side is no condor
    inverted = _condor(call_short=580.0, call_long=582.0)
    assert sorted(g["kind"] for g in pair_options(inverted, combine=True)) == [
        "spread", "spread"]
    # another expiration never joins
    other = _condor()
    other[2]["symbol"] = "SPY   270115C00620000"
    other[3]["symbol"] = "SPY   270115C00625000"
    assert sorted(g["kind"] for g in pair_options(other, combine=True)) == [
        "spread", "spread"]
    # a debit spread and a single stay as they are
    lone = pair_options(_tsla_butterfly()[:2] + [_opt("QQQ   261218P00500000", 1, 2.0, 200.0,
                                                     underlying="QQQ")], combine=True)
    assert sorted(g["kind"] for g in lone) == ["single", "single", "spread"]
    assert combine_spreads([]) == []


def test_group_positions_reads_the_switch_once_for_every_caller(monkeypatch):
    from src import grouping
    positions = _condor()
    assert len(group_positions(positions)["options"]) == 1            # shipped: on
    monkeypatch.setattr(grouping._portfolio_config, "holdings_combine", lambda: False)
    assert len(group_positions(positions)["options"]) == 2
    assert len(group_positions(positions, combine=True)["options"]) == 1


# ── legs that were ordered together pair first ───────────────────────────────

def _put(strike, qty, pairs=None):
    pos = {"symbol": f"QQQ   261216P{int(strike * 1000):08d}", "underlying": "QQQ",
           "asset_type": "OPTION", "quantity": qty, "avg_price": 5.0,
           "market_value": qty * 500.0, "day_pl": 0.0, "total_pl": 0.0}
    if pairs:
        pos["pairs"] = [{"with": f"QQQ   261216P{int(k * 1000):08d}", "contracts": n,
                         "rank": r} for k, n, r in pairs]
    return pos


def _spreads(positions):
    return sorted((g["strikes"], abs(g["contracts"])) for g in pair_options(positions))


def test_an_orders_legs_pair_before_the_closest_strikes():
    """2026-12-13: 639/618 and 651/632 were read as 639/632 and 651/618, so
    the stop order on 639/618 matched no trade."""
    plain = [_put(651, 1), _put(632, -1), _put(618, -1), _put(639, 1)]
    assert _spreads(plain) == [((618.0, 651.0), 1), ((632.0, 639.0), 1)]
    told = [_put(651, 1), _put(632, -1), _put(618, -1, [(639, 1, 0)]), _put(639, 1)]
    assert _spreads(told) == [((618.0, 639.0), 1), ((632.0, 651.0), 1)]


def test_an_order_on_part_of_a_spread_leaves_it_one_row():
    assert _spreads([_put(600, -5, [(595, 2, 0)]), _put(595, 5)]) == [((595.0, 600.0), 5)]


def test_an_order_pairs_no_more_contracts_than_it_names():
    # 5 of the 10 shorts were ordered with each long; the 595 has 5 more alone.
    got = _spreads([_put(600, -10, [(595, 5, 0), (580, 5, 1)]), _put(595, 10), _put(580, 5)])
    assert got == [((580.0, 600.0), 5), ((595.0,), 5), ((595.0, 600.0), 5)]


def test_an_order_naming_a_contract_that_is_not_held_changes_nothing():
    assert _spreads([_put(600, -1, [(500, 1, 0)]), _put(595, 1)]) == [((595.0, 600.0), 1)]


# --- a ratio backspread (short one, long two further out) -----------------------

def _spx_backspread(n=1, mark_short=19.70, mark_long=9.10, avg_short=21.30, avg_long=10.05):
    """The $SPX trade of 2026-12-24, which showed as a call credit spread and
    a lone long call: sold one 7430 call, bought two 7455 calls."""
    return [
        _opt("SPXW  261228C07430000", -n, avg_short, -n * mark_short * 100, day=-10.0,
             total=(avg_short - mark_short) * 100 * n, underlying="$SPX"),
        _opt("SPXW  261228C07455000", 2 * n, avg_long, 2 * n * mark_long * 100, day=4.0,
             total=(mark_long - avg_long) * 200 * n, underlying="$SPX"),
    ]


def test_one_short_and_two_longs_further_out_are_one_backspread():
    (g,) = pair_options(_spx_backspread(2), combine=True)
    assert (g["kind"], g["label"], g["right"]) == ("backspread", "Call Backspread", "C")
    assert g["strikes"] == (7430.0, 7455.0) and g["contracts"] == 2
    assert g["credit"] is True                      # 21.30 - 2 x 10.05 taken in
    assert [p["quantity"] for p in g["legs"]] == [-2, 4]
    v = group_value(g)
    assert v["entry"] == pytest.approx(1.20)
    assert v["mark"] == pytest.approx(1.50)         # what it costs to buy back
    assert v["day_pl"] == pytest.approx(-6.0)
    assert v["total_pl"] == pytest.approx(-60.0)


def test_a_backspread_that_pays_to_close_has_a_negative_buy_back():
    (g,) = pair_options(_spx_backspread(mark_short=60.0, mark_long=40.0), combine=True)
    assert group_value(g)["mark"] == pytest.approx(-20.0)


def test_a_put_backspread_opened_for_a_debit():
    (g,) = pair_options([_opt("SPY   261218P00600000", -1, 5.0, -450.0),
                         _opt("SPY   261218P00590000", 2, 3.0, 640.0)], combine=True)
    assert (g["label"], g["credit"]) == ("Put Backspread", False)
    v = group_value(g)
    assert v["entry"] == pytest.approx(1.0) and v["mark"] == pytest.approx(1.9)


def test_what_is_not_one_by_two_is_not_a_backspread():
    # three longs for one short
    legs = _spx_backspread()
    legs[1]["quantity"] = 3
    assert [g["kind"] for g in pair_options(legs, combine=True)] == ["spread", "single"]
    # the two longs NEARER the money: a debit spread and a spare long
    near = [_opt("SPY   261218C00600000", 2, 3.0, 600.0),
            _opt("SPY   261218C00610000", -1, 1.0, -100.0)]
    assert sorted(g["kind"] for g in pair_options(near, combine=True)) == ["single", "spread"]
    # a front ratio, short two, is naked: it stays apart
    front = [_opt("SPY   261218C00600000", 1, 3.0, 300.0),
             _opt("SPY   261218C00610000", -2, 1.0, -200.0)]
    assert sorted(g["kind"] for g in pair_options(front, combine=True)) == ["single", "spread"]
    # no opening price, so credit or debit cannot be told
    blind = _spx_backspread()
    blind[0]["avg_price"] = None
    assert len(pair_options(blind, combine=True)) == 2
    # the switch is off
    assert len(pair_options(_spx_backspread())) == 2
