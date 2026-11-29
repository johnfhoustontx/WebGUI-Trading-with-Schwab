"""shared.market_calendar.add_trading_days: the one "N sessions later".

Until 2026-11-28 services/trade_svc/model_book.py and trade_plan.py each held a
weekdays-only copy. Measured that day over two years of start dates and
n in (0, 1, 5, 20): 641 of 2,920 answers moved (each one session or more
later), and 104 of the old answers were an NYSE holiday, a time stop on a day
the market is shut.
"""
import ast
import datetime as dt
import pathlib

import pytest

from shared.market_calendar import add_trading_days, is_trading_day

ROOT = pathlib.Path(__file__).resolve().parents[2]


def test_skips_weekends_and_holidays():
    # Wed 2026-11-25 + 1 skips Thanksgiving (Thu 26) -> Fri 27.
    assert add_trading_days(dt.date(2026, 11, 25), 1) == dt.date(2026, 11, 27)
    # Fri 2026-12-24 + 1 skips Christmas and the weekend -> Mon 28.
    assert add_trading_days(dt.date(2026, 12, 24), 1) == dt.date(2026, 12, 28)
    # Fri + 1 -> Mon.
    assert add_trading_days(dt.date(2026, 11, 20), 1) == dt.date(2026, 11, 23)


def test_zero_or_negative_is_the_start():
    d = dt.date(2026, 11, 28)          # a Saturday: no rounding either way
    assert add_trading_days(d, 0) == d
    assert add_trading_days(d, -3) == d


@pytest.mark.parametrize("n", [1, 5, 20])
def test_always_lands_on_a_session(n):
    d0 = dt.date(2026, 1, 1)
    for i in range(400):
        assert is_trading_day(add_trading_days(d0 + dt.timedelta(days=i), n))


def test_the_plan_and_the_book_use_it():
    from services.trade_svc import model_book, trade_plan
    assert model_book._add_trading_days is add_trading_days
    assert trade_plan._add_trading_days is add_trading_days


@pytest.mark.parametrize("rel", ["services/trade_svc/model_book.py",
                                 "services/trade_svc/trade_plan.py"])
def test_no_weekday_counter_grows_back(rel):
    tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
    names = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    assert "_add_trading_days" not in names, f"{rel}: use market_calendar"
