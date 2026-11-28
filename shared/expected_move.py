"""The one-sigma expected move: the ONE definition of ``spot * iv * sqrt(days/365)``.

Measured 2026-11-28: the formula was written out at a dozen sites in six files,
and the ATM-IV inversion (``daily_move * sqrt(365) / spot``) twice, word for
word. Over one battery of inputs, ``iv_analysis.calc_expected_move`` (the
engine's root, read by the scanner, the scoring and the trade analyzer) turned
a NaN or an infinite IV or day count into a NaN or infinite move and a negative
spot into a negative one; ``em_cone`` raised on an infinite day count and drew
NaN cones; the two inversions passed a negative or NaN IV on as the scan's
volatility; and a ``True`` spot or IV priced as 1.

What stays the caller's, on purpose: the day-count FLOOR (a quarter day, half
a day, one day: each site's own, and each one a decision about what "0 DTE"
means there) and what an unusable reading becomes.

``math`` and ``shared.numeric`` only, so every tier may import it; pinned for
Tier 1 by ``webgui/tests/test_expected_move_tier1.py``.
"""
from __future__ import annotations

import math

from shared.numeric import finite, positive_finite

# Calendar days. The repo prices time on calendar days (see
# options_calculator.expiry_time_to_years); trading-day 252 is realized vol's.
DAYS_PER_YEAR = 365.0


def one_sigma(spot, iv, days) -> float | None:
    """The one-standard-deviation dollar move over ``days`` calendar days.

    ``iv`` is a DECIMAL (0.20, not 20). None when ``spot`` is not a positive
    finite number, ``iv`` or ``days`` is not a finite number at or above zero,
    or any of them is a bool. Zero IV or zero days is a real zero move.
    """
    s, v, d = finite(spot), finite(iv), finite(days)
    if s is None or v is None or d is None or s <= 0 or v < 0 or d < 0:
        return None
    return s * v * math.sqrt(d / DAYS_PER_YEAR)


def iv_from_daily_move(daily_move, spot) -> float | None:
    """The DECIMAL IV a one-day move implies: :func:`one_sigma` inverted.

    None unless both are positive finite numbers.
    """
    m, s = positive_finite(daily_move), positive_finite(spot)
    if m is None or s is None:
        return None
    return m * math.sqrt(DAYS_PER_YEAR) / s


def iv_decimal(iv) -> float | None:
    """An IV that may be a percent or a decimal, as a DECIMAL.

    The repo's percent/decimal idiom: above 1.5 it is a percent (Schwab reports
    28.0 for 28%), at or below it a decimal. None unless positive and finite.
    """
    v = positive_finite(iv)
    if v is None:
        return None
    return v / 100.0 if v > 1.5 else v


def scan_atm_iv(daily_move, spot, current_iv, default: float = 0.20) -> float:
    """The scan's ATM IV as a DECIMAL: from the daily move when it is usable,
    else from ``current_iv`` (percent or decimal), else ``default``."""
    iv = iv_from_daily_move(daily_move, spot)
    if iv is None:
        iv = iv_decimal(current_iv)
    return default if iv is None else iv
