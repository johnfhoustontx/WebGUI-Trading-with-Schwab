# portfolio-analyzer/tests/test_lot_split.py
"""A leg shared by two spreads is split by its LOTS, not by contract count.

The SOFI puts as prod held them at 11:25 CT on 2026-12-02 (Day P/L already
rebuilt by ``day_pl.py``). The short 13.50 put is 42 contracts: 22 sold
12-01 at 0.12 with the 14.50 put, 20 sold 12-02 at 0.15 with the 14.00 put.
Split by count, the 14.00 spread opened that morning showed Trade Price 0.27
(its fill was 0.25) and +$645.71 Day P/L.
"""
import pytest

from src.grouping import pair_options
from src.view_model import format_account_groups

P145, P140, P135 = ("SOFI  261204P00014500", "SOFI  261204P00014000",
                    "SOFI  261204P00013500")


def _lot(qty, price, date, today=False):
    return {"qty": qty, "price": price, "date": date, "today": today}


def _leg(symbol, qty, avg, mv, day, total, lots=None, close=None):
    pos = {"symbol": symbol, "underlying": "SOFI", "asset_type": "OPTION",
           "quantity": qty, "avg_price": avg, "market_value": mv,
           "day_pl": day, "total_pl": total}
    if lots is not None:
        pos["lots"] = lots
    if close is not None:
        pos["prev_close"] = close
    return pos


def _legs(with_lots=True):
    return [
        _leg(P145, 22.0, 0.576609, 1496.0, -132.0, 227.4602,
             [_lot(16.0, 0.57, "2026-12-01"), _lot(6.0, 0.57, "2026-12-01")]
             if with_lots else None, close=0.74),
        _leg(P140, 20.0, 0.40, 630.0, -170.0, -170.0,
             [_lot(20.0, 0.40, "2026-12-02", True)] if with_lots else None,
             close=0.3897),
        _leg(P135, -42.0, 0.130821238095, -483.0, 180.0, 66.4492,
             [_lot(-22.0, 0.12, "2026-12-01"), _lot(-20.0, 0.15, "2026-12-02", True)]
             if with_lots else None, close=0.165),
    ]


def _spreads(legs):
    groups = pair_options(legs)
    return {g["long_strike"]: g for g in groups if g["kind"] == "spread"}


def _short(group):
    return next(p for p in group["legs"] if p["quantity"] < 0)


def test_each_spread_gets_the_lot_opened_with_its_partner():
    s = _spreads(_legs())
    today, earlier = _short(s[14.0]), _short(s[14.5])
    assert (today["quantity"], earlier["quantity"]) == (-20.0, -22.0)
    # today's 20 at 0.15 and the 22 at 0.12, each less its share of the fees
    # (Schwab's average is 14.55 dollars short of the fills, spread per contract)
    assert today["avg_price"] == pytest.approx(0.14654, abs=1e-5)
    assert earlier["avg_price"] == pytest.approx(0.11654, abs=1e-5)
    assert today["day_pl"] == pytest.approx(70.0)       # (0.15 - 0.115) x 20
    assert earlier["day_pl"] == pytest.approx(110.0)    # (0.165 - 0.115) x 22
    # the parts still add up to Schwab's whole leg
    assert today["total_pl"] + earlier["total_pl"] == pytest.approx(66.4492)
    assert today["market_value"] + earlier["market_value"] == pytest.approx(-483.0)


def test_the_two_sofi_rows_read_what_each_trade_did():
    rows = format_account_groups(
        {"accounts": [{"label": "A", "positions": _legs()}]},
        today="2026-12-02")[0]["option_rows"]
    by = {r["strikes"]: r for r in rows}
    opened_today = by["13.50 / 14.00"]
    assert opened_today["trade_price"] == "0.25"           # was 0.27
    assert opened_today["day_pl"] == "-$100.00"            # was +$645.71
    assert opened_today["change_pct"] == "-20.00%"
    assert opened_today["total_pl"] == "-$106.93"
    held = by["13.50 / 14.50"]
    assert held["trade_price"] == "0.46"                   # 0.45 + fees
    assert held["day_pl"] == "-$22.00"                     # was +$765.29
    assert held["change_pct"] == "-1.74%"                  # was +153.14%


def test_without_lots_the_split_is_by_contract_count_as_before():
    s = _spreads(_legs(with_lots=False))
    today = _short(s[14.0])
    assert today["avg_price"] == pytest.approx(0.130821238095)
    assert today["day_pl"] == pytest.approx(180.0 * 20 / 42)


def test_an_older_lot_with_no_close_splits_the_day_by_count():
    legs = _legs()
    del legs[2]["prev_close"]
    s = _spreads(legs)
    assert _short(s[14.0])["day_pl"] == pytest.approx(180.0 * 20 / 42)
    # the lots still price the entry
    assert _short(s[14.0])["avg_price"] == pytest.approx(0.14654, abs=1e-5)


def test_a_single_leftover_gets_the_lots_left():
    legs = _legs()[1:]                                 # no 14.50 put
    groups = pair_options(legs)
    single = next(g for g in groups if g["kind"] == "single")
    assert single["contracts"] == -22.0
    assert single["legs"][0]["avg_price"] == pytest.approx(0.11654, abs=1e-5)
