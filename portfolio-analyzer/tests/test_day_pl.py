# portfolio-analyzer/tests/test_day_pl.py
"""An option leg's day P/L, worked out from its own parts.

The numbers are the SOFI 2026-12-04 puts as prod held them on 2026-12-02,
read from Schwab through the proxy at 11:25 CT that day:

    14.50 put  +22  held overnight      mark 0.68   yesterday's close 0.74
    14.00 put  +20  bought today @ 0.40 mark 0.315  yesterday's close 0.3897
    13.50 put  -42  22 held overnight,  mark 0.115  yesterday's close 0.165
                    20 sold today @ 0.15

Schwab's own ``currentDayProfitLoss`` was -132, -170 and +1,671. The first
two are right; the third is not (the short leg moved about +$180), and it made
the Put Debit Spread 13.50 / 14.50 read +153% on a day it fell about 1.7%.
"""
import pytest

from src.day_pl import correct_option_day_pl, leg_day_pl

DAY = "2026-12-02"
P145, P140, P135 = ("SOFI  261204P00014500", "SOFI  261204P00014000",
                    "SOFI  261204P00013500")
CLOSES = {P145: 0.74, P140: 0.3897, P135: 0.165}


def _fill(symbol, qty, price, side, day=DAY, asset="OPTION"):
    return {"trade_id": f"{symbol}{qty}{side}", "symbol": symbol,
            "asset_type": asset, "underlying": "SOFI", "quantity": qty,
            "price": price, "instruction": side, "trade_date": day}


FILLS = [_fill(P140, 18.0, 0.40, "BUY"), _fill(P135, 18.0, 0.15, "SELL"),
         _fill(P140, 2.0, 0.40, "BUY"), _fill(P135, 2.0, 0.15, "SELL"),
         # yesterday's fills are not today's: they must change nothing
         _fill(P145, 22.0, 0.57, "BUY", day="2026-12-01"),
         _fill(P135, 22.0, 0.12, "SELL", day="2026-12-01")]


def _pos(symbol, qty, mv, day_pl, asset="OPTION"):
    return {"symbol": symbol, "asset_type": asset, "underlying": "SOFI",
            "quantity": qty, "avg_price": 0.0, "market_value": mv,
            "day_pl": day_pl, "total_pl": 0.0}


SCHWAB = [_pos(P145, 22.0, 1496.0, -132.0),
          _pos(P140, 20.0, 630.0, -170.0),
          _pos(P135, -42.0, -483.0, 1671.0)]


def test_a_leg_held_overnight_moves_from_yesterdays_close():
    # 22 x (0.68 - 0.74) x 100: Schwab's own figure, which was right
    assert leg_day_pl(22.0, 1496.0, 0.74, []) == pytest.approx(-132.0)


def test_a_leg_opened_today_moves_from_its_fill():
    # no close needed: nothing was held overnight
    fills = [_fill(P140, 20.0, 0.40, "BUY")]
    assert leg_day_pl(20.0, 630.0, None, fills) == pytest.approx(-170.0)


def test_the_short_leg_added_to_today_is_both_parts():
    # 22 held short from 0.165 to 0.115 (+110), 20 sold today at 0.15 (+70)
    fills = [_fill(P135, 20.0, 0.15, "SELL")]
    assert leg_day_pl(-42.0, -483.0, 0.165, fills) == pytest.approx(180.0)


def test_a_leg_held_overnight_with_no_close_is_no_figure():
    assert leg_day_pl(22.0, 1496.0, None, []) is None
    assert leg_day_pl(22.0, 1496.0, float("nan"), []) is None


def test_an_unreadable_fill_is_no_figure():
    assert leg_day_pl(-42.0, -483.0, 0.165,
                      [_fill(P135, 20.0, "x", "SELL")]) is None
    assert leg_day_pl(-42.0, -483.0, 0.165,
                      [_fill(P135, 20.0, 0.15, "HOLD")]) is None


def test_the_sofi_book_is_corrected_on_the_short_leg_only():
    out = correct_option_day_pl(SCHWAB, FILLS, CLOSES, DAY)
    assert [p["day_pl"] for p in out] == pytest.approx([-132.0, -170.0, 180.0])
    # Schwab's own rows are never written to
    assert SCHWAB[2]["day_pl"] == 1671.0


def test_the_spread_reads_its_real_move():
    """The 13.50 / 14.50 debit spread: its 22-of-42 share of the short leg
    plus its long leg, against the value at the day's basis."""
    out = {p["symbol"]: p for p in correct_option_day_pl(SCHWAB, FILLS, CLOSES, DAY)}
    share = 22 / 42
    mv = out[P145]["market_value"] + share * out[P135]["market_value"]
    day = out[P145]["day_pl"] + share * out[P135]["day_pl"]
    change = (abs(mv) - abs(mv - day)) / abs(mv - day)
    assert day == pytest.approx(-37.71, abs=0.01)
    assert change == pytest.approx(-0.0296, abs=0.0005)   # was +153%


def test_unknown_fills_keep_schwabs_figures():
    """A fills fetch that failed is None: nothing can be worked out, so
    Schwab's figures stand rather than a guess."""
    assert [p["day_pl"] for p in correct_option_day_pl(SCHWAB, None, CLOSES, DAY)] \
        == [-132.0, -170.0, 1671.0]


def test_a_leg_with_no_close_keeps_schwabs_figure():
    closes = {P140: 0.3897, P135: 0.165}            # none for the 14.50 put
    out = correct_option_day_pl(SCHWAB, FILLS, closes, DAY)
    assert [p["day_pl"] for p in out] == pytest.approx([-132.0, -170.0, 180.0])
    assert out[0] is SCHWAB[0]


def test_shares_are_left_alone():
    stock = _pos("SOFI", 100.0, 1389.0, 4.0, asset="EQUITY")
    fills = [_fill("SOFI", 100.0, 13.80, "BUY", asset="EQUITY")]
    assert correct_option_day_pl([stock], fills, {"SOFI": 13.85}, DAY) == [stock]
