"""The engine callers of shared.expected_move (2026-11-28): what each refuses.

Before, a NaN or infinite IV or day count came back as a NaN or infinite move,
a negative spot as a negative one, and a True as 1.
"""
import math

import pytest

import iv_analysis
import scanner_engine
import strategy_scanner

NAN, INF = float("nan"), float("inf")


class TestCalcExpectedMove:
    def test_a_normal_move_is_unchanged(self):
        em = iv_analysis.calc_expected_move(500.0, 20.0, 7)
        assert em["move_dollars"] == round(500 * 0.20 * math.sqrt(7 / 365), 2)
        assert em["dte"] == 7

    def test_zero_dte_still_floors_at_a_quarter_day(self):
        em = iv_analysis.calc_expected_move(500.0, 20.0, 0)
        assert em["move_dollars"] == round(500 * 0.20 * math.sqrt(0.25 / 365), 2)

    @pytest.mark.parametrize("price,iv,dte", [
        (500.0, NAN, 7), (500.0, INF, 7), (500.0, True, 7),
        (500.0, 20.0, NAN), (500.0, 20.0, INF), (500.0, 20.0, None), (500.0, 20.0, "7"),
        (NAN, 20.0, 7), (INF, 20.0, 7), (-500.0, 20.0, 7), (True, 20.0, 7),
    ])
    def test_no_reading_is_none(self, price, iv, dte):
        assert iv_analysis.calc_expected_move(price, iv, dte) is None

    def test_the_daily_em_follows(self):
        assert iv_analysis.expiry_daily_em(500.0, NAN) is None
        assert iv_analysis.expiry_daily_em(-500.0, 20.0) is None


class TestDecimalAtmIv:
    @pytest.mark.parametrize("civ", [NAN, INF, -20.0, True])
    def test_an_unusable_current_iv_is_the_default(self, civ):
        assert scanner_engine.decimal_atm_iv(None, 100.0, {"current_iv": civ}) == 0.20

    def test_a_negative_daily_move_falls_through(self):
        assert scanner_engine.decimal_atm_iv(-1.5, 100.0, {"current_iv": 30.0}) == \
            pytest.approx(0.30)


class TestHalfEm:
    def test_a_normal_target_is_unchanged(self):
        assert strategy_scanner._half_em(500.0, 0.20, 7) == \
            pytest.approx(500 * 0.20 * math.sqrt(7 / 365) / 2)

    @pytest.mark.parametrize("dte", [None, NAN, "7"])
    def test_a_missing_dte_spans_one_day(self, dte):
        assert strategy_scanner._half_em(500.0, 0.20, dte) == \
            pytest.approx(500 * 0.20 * math.sqrt(1 / 365) / 2)

    @pytest.mark.parametrize("spot", [None, NAN, INF, -500.0, True])
    def test_an_unusable_spot_is_no_target(self, spot):
        assert strategy_scanner._half_em(spot, 0.20, 7) == 0.0
