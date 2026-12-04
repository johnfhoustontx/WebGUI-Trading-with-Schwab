"""The 08:00-15:00 CT trading-day window, in one place.

The header's market pill (``frame.py``) and the app's alert gates
(``alerts.py``: the scanner chime and the health alerts) read the same window.
It lives here rather than in ``alerts`` because ``alerts`` imports the scanner
page, and the frame is a seam the public process loads: it may never pull a
page module in (``tests/test_shell_seam.py``).
"""
import datetime as dt
from zoneinfo import ZoneInfo

from shared.market_calendar import is_trading_day as _cal_is_trading_day

CT = ZoneInfo("America/Chicago")
_OPEN, _CLOSE = dt.time(8, 0), dt.time(15, 0)   # CT trading window


def in_market_hours(now):
    """True on a trading day within 08:00–15:00 CT (now is a tz-aware datetime).

    A trading day is a weekday that is NOT an NYSE full-closure holiday, so
    market-hours-gated alerts (scanner chimes + health/staleness alerts) stay
    silent on weekends AND holidays.
    """
    ct = now.astimezone(CT)
    return _cal_is_trading_day(ct.date()) and _OPEN <= ct.time() <= _CLOSE
