"""pages/options/tos_exits.py: the ThinkorSwim exits of a trade already open,
priced off its fill (2026-12-19)."""
import ast
import pathlib

import pytest

from pages.options import tos_exits

CFG = {"debit": {"target_pct": 100.0, "stop_pct": 50.0, "trail_pct": 50.0},
       "credit": {"target_pct": 50.0, "stop_pct": 100.0, "trail_pct": 100.0},
       "exit_tif": "GTC", "stop_type": "fixed", "quantity": 1}
TICKS = {"under_3": 0.05, "from_3": 0.10, "penny_under_3": 0.01, "penny_from_3": 0.05,
         "penny": ["SPY", "SPX", "QQQ"]}
EXP = "2026-12-30"
PCS = [{"kind": "put", "side": "short", "strike": 600, "qty": 1, "expiration": EXP},
       {"kind": "put", "side": "long", "strike": 595, "qty": 1, "expiration": EXP}]
LONG_CALL = [{"kind": "call", "side": "long", "strike": 610, "qty": 1, "expiration": EXP}]


def _orders(legs=PCS, price=1.23, contracts=2, **kw):
    return tos_exits.exit_orders("SPY", legs, price, contracts,
                                 cfg=kw.pop("cfg", CFG), ticks=TICKS, **kw)


def test_a_credit_spread_closes_for_a_debit_below_its_fill():
    stop, limit, _both = _orders()
    assert limit["kind"] == "limit" and stop["kind"] == "stop"
    assert limit["price"] == 0.62                                 # 50% of 1.23, on the penny
    assert limit["text"] == ("BUY +2 VERTICAL SPY 100 (Weeklys) 30 DEC 26 600/595 PUT "
                             "@0.62 LMT GTC [TO CLOSE/TO CLOSE]")
    assert stop["price"] == 2.46                                  # 100% above 1.23
    assert stop["text"] == ("BUY +2 VERTICAL SPY 100 (Weeklys) 30 DEC 26 600/595 PUT "
                            "STP 2.46 MARK GTC [TO CLOSE/TO CLOSE]")
    assert "1.23 credit" in limit["summary"] and "below" in limit["summary"]


def test_a_debit_closes_for_a_credit_above_its_fill():
    stop, limit, _both = _orders(LONG_CALL, price=2.40, contracts=1)
    assert limit["text"] == "SELL -1 SPY 100 (Weeklys) 30 DEC 26 610 CALL @4.80 LMT GTC [TO CLOSE]"
    assert stop["text"] == "SELL -1 SPY 100 (Weeklys) 30 DEC 26 610 CALL STP 1.20 MARK GTC [TO CLOSE]"
    assert stop["price"] == 1.20                                  # 50% below 2.40


def test_the_stop_is_off_the_fill_not_the_mark():
    """The fixed stop is a PRICE worked from the trade price, so a mark that has
    moved against the trade since the fill cannot move it (2026-12-19)."""
    (stop,) = _orders(LONG_CALL, price=2.40, contracts=1, missing=("stop",))
    assert "TRSTP" not in stop["text"] and "MARK-" not in stop["text"]


def test_a_trailing_stop_is_still_an_option():
    (stop,) = _orders(LONG_CALL, price=2.40, contracts=1, missing=("stop",),
                      cfg={**CFG, "stop_type": "trailing"})
    assert "TRSTP MARK-50.00% MARK GTC" in stop["text"]
    assert stop["price"] == 1.20                                  # where the trail starts


def test_only_the_missing_exits_are_written():
    assert [o["kind"] for o in _orders(missing=("limit",))] == ["limit"]
    assert [o["kind"] for o in _orders(missing=("stop",))] == ["stop"]


def test_day_exits_carry_no_tif():
    (limit,) = _orders(missing=("limit",), cfg={**CFG, "exit_tif": "DAY"})
    assert limit["text"].endswith("@0.62 LMT [TO CLOSE/TO CLOSE]")


@pytest.mark.parametrize("legs, price, contracts", [
    ([], 1.0, 1), (None, 1.0, 1), (PCS, None, 1), (PCS, 0, 1), (PCS, "x", 1),
    (PCS, 1.0, 0), (PCS, 1.0, 1.5),
    ([{"kind": "stock", "side": "long", "qty": 1}], 1.0, 1),
])
def test_what_cannot_be_written_is_nothing(legs, price, contracts):
    assert _orders(legs, price=price, contracts=contracts) == []


FILL = {"ticket_id": "t1", "symbol": "SPY", "legs": PCS, "fill_price": 1.10,
        "contracts": 2, "debit": False}
SPEC = {"symbol": "SPY", "legs": list(reversed(PCS)), "contracts": 2, "price": 1.30,
        "debit": False, "missing": ["limit", "stop"]}


def test_a_row_is_priced_off_its_watched_fill_when_there_is_one():
    orders, price, source = tos_exits.for_row(SPEC, [FILL], cfg=CFG, ticks=TICKS)
    assert (price, source) == (1.10, "fill") and orders[1]["price"] == 0.55
    orders, price, source = tos_exits.for_row(SPEC, [], cfg=CFG, ticks=TICKS)
    assert (price, source) == (1.30, "position") and orders[1]["price"] == 0.65


def test_another_trades_fill_is_not_this_rows():
    other = dict(FILL, legs=[dict(PCS[0], strike=605), PCS[1]])
    assert tos_exits.fill_for(SPEC, [other]) is None
    assert tos_exits.fill_for(SPEC, [dict(FILL, symbol="QQQ")]) is None
    assert tos_exits.fill_for(dict(SPEC, symbol="$SPX"), [dict(FILL, symbol="SPX")]) is not None


def test_a_fill_gives_both_exits():
    assert [o["kind"] for o in tos_exits.for_fill(FILL, cfg=CFG, ticks=TICKS)] \
        == ["stop", "limit", "both"]


def test_both_is_the_stop_and_the_limit_in_one_copy():
    """Three buttons (2026-12-21): the stop, the limit, and both at once."""
    stop, limit, both = _orders()
    assert [o["kind"] for o in (stop, limit, both)] == ["stop", "limit", "both"]
    assert both["text"] == stop["text"] + "\n" + limit["text"]
    assert both["label"] == "Copy both (2.46 stop, 0.62 limit)"
    assert stop["label"] == "Copy stop (2.46)"
    assert limit["label"] == "Copy limit, profit (0.62)"


def test_both_needs_both_lines():
    """A row that lacks only one exit gets that one button, no Both."""
    assert [o["kind"] for o in _orders(missing=("stop",))] == ["stop"]
    assert [o["kind"] for o in _orders(missing=("limit",))] == ["limit"]
    kinds = [o["kind"] for o in _orders(missing=("limit", "stop"),
                                       cfg={**CFG, "stop_type": "trailing"})]
    assert kinds == ["stop", "limit", "both"]


def test_it_imports_only_tier_one_modules():
    tree = ast.parse(pathlib.Path(tos_exits.__file__).read_text(encoding="utf-8"))
    mods = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert mods <= {"shared", None}
