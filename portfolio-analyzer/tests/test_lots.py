# portfolio-analyzer/tests/test_lots.py
"""A contract's open lots, from its own fills (first in, first out).

The SOFI 13.50 put's real history in the prod account, 2026-11-30 to
2026-12-02 (from the proxy's /transactions): a long position of 28 opened
before the window, 25 more bought 11-30, all 53 sold 12-01 (in nine fills),
then 22 more sold the same day (short), and 20 more sold 12-02.
"""
from src.lots import open_lots

P135 = "SOFI  261204P00013500"


def _f(tid, qty, price, side, day):
    return {"trade_id": str(tid), "symbol": P135, "asset_type": "OPTION",
            "quantity": qty, "price": price, "instruction": side, "trade_date": day}


HISTORY = [
    _f(137400000000, 28, 0.30, "BUY", "2026-11-25"),
    _f(137542477208, 25, 0.48, "BUY", "2026-11-30"),
    _f(137665826609, 4, 0.17, "SELL", "2026-12-01"),
    _f(137665826610, 4, 0.17, "SELL", "2026-12-01"),
    _f(137665826611, 1, 0.17, "SELL", "2026-12-01"),
    _f(137665826641, 2, 0.17, "SELL", "2026-12-01"),
    _f(137665826650, 1, 0.17, "SELL", "2026-12-01"),
    _f(137665826663, 6, 0.27, "SELL", "2026-12-01"),
    _f(137665826669, 6, 0.27, "SELL", "2026-12-01"),
    _f(137665826676, 1, 0.27, "SELL", "2026-12-01"),
    _f(137665826892, 28, 0.24, "SELL", "2026-12-01"),
    # out of id order on purpose: the order is the date, then the id
    _f(137727612593, 16, 0.12, "SELL", "2026-12-01"),
    _f(137727612585, 5, 0.12, "SELL", "2026-12-01"),
    _f(137727612586, 1, 0.12, "SELL", "2026-12-01"),
    _f(137800556336, 18, 0.15, "SELL", "2026-12-02"),
    _f(137800556255, 2, 0.15, "SELL", "2026-12-02"),
]


def test_the_short_put_is_two_lots_after_the_long_one_closed():
    lots = open_lots(HISTORY, -42.0, today="2026-12-02")
    assert [(lot["qty"], lot["price"], lot["date"], lot["today"]) for lot in lots] == [
        (-5.0, 0.12, "2026-12-01", False),
        (-1.0, 0.12, "2026-12-01", False),
        (-16.0, 0.12, "2026-12-01", False),
        (-2.0, 0.15, "2026-12-02", True),
        (-18.0, 0.15, "2026-12-02", True)]


def test_lots_that_do_not_reach_the_position_are_none():
    # the window began after the long lot was opened: 53 sold, 25 bought
    assert open_lots(HISTORY[1:], -42.0, today="2026-12-02") is None
    assert open_lots([], 22.0, today="2026-12-02") is None
    assert open_lots(HISTORY, -41.0, today="2026-12-02") is None


def test_an_unreadable_fill_is_none():
    bad = HISTORY + [_f(137800556999, "x", 0.15, "SELL", "2026-12-02")]
    assert open_lots(bad, -42.0, today="2026-12-02") is None
    odd = HISTORY + [_f(137800556999, 1, 0.15, "HOLD", "2026-12-02")]
    assert open_lots(odd, -42.0, today="2026-12-02") is None


def test_a_partial_close_takes_the_oldest_lot_first():
    fills = [_f(1, 10, 1.00, "BUY", "2026-11-20"), _f(2, 5, 2.00, "BUY", "2026-11-21"),
             _f(3, 12, 1.50, "SELL", "2026-11-24")]
    assert [(lot["qty"], lot["price"]) for lot in open_lots(fills, 3.0, today=None)] \
        == [(3.0, 2.00)]
