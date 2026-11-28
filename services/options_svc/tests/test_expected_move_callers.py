"""The options-service callers of shared.expected_move (2026-11-28)."""
import datetime as dt

import pytest

from services.options_svc import compute

NAN, INF = float("nan"), float("inf")
NOW = dt.datetime(2026, 11, 30, 16, 0, tzinfo=dt.timezone.utc)
MARKS = [NOW + dt.timedelta(hours=h) for h in (0, 24)]
EMPTY_CONE = {"upper": [], "lower": []}


class TestEmCone:
    def test_a_normal_cone_is_unchanged(self):
        cone = compute.em_cone(100.0, 0.20, 1, 0)
        assert cone["upper"][-1][1] == round(100 + 100 * 0.20 * (1 / 365) ** 0.5, 2)

    def test_zero_iv_is_still_a_flat_cone(self):
        assert compute.em_cone(100.0, 0.0, 2, 0)["upper"][-1][1] == 100.0

    def test_an_infinite_dte_draws_nothing_instead_of_raising(self):
        assert compute.em_cone(100.0, 0.20, INF, 0) == EMPTY_CONE

    @pytest.mark.parametrize("spot,iv", [
        (NAN, 0.2), (INF, 0.2), (0.0, 0.2), (-100.0, 0.2), (True, 0.2),
        (100.0, NAN), (100.0, INF), (100.0, True),
    ])
    def test_no_reading_draws_no_cone(self, spot, iv):
        assert compute.em_cone(spot, iv, 5, 0) == EMPTY_CONE


class TestProjectEmCone:
    def test_a_normal_fan(self):
        out = compute.project_em_cone(100.0, 0.20, MARKS, NOW)
        assert out["up"][0] == 100.0
        assert out["up"][1] == pytest.approx(100 + 100 * 0.20 * (1 / 365) ** 0.5)

    @pytest.mark.parametrize("spot,iv", [(NAN, 0.2), (INF, 0.2), (True, 0.2),
                                         (100.0, NAN), (100.0, INF), (100.0, True)])
    def test_no_reading_draws_no_fan(self, spot, iv):
        assert compute.project_em_cone(spot, iv, MARKS, NOW) == {"mid": [], "up": [], "down": []}


class TestScanVolInputs:
    def test_the_daily_move_wins(self):
        dem = 100 * 0.55 * (1 / 365) ** 0.5
        got_dem, iv = compute.scan_vol_inputs(
            {"expected_moves": {"daily": {"move_dollars": dem}}, "current_iv": 30.0}, 100.0)
        assert got_dem == dem and iv == pytest.approx(0.55)

    @pytest.mark.parametrize("bad", [NAN, INF, -5.0, 0.0])
    def test_an_unusable_move_is_none_and_falls_through(self, bad):
        dem, iv = compute.scan_vol_inputs(
            {"expected_moves": {"daily": {"move_dollars": bad}}, "current_iv": 30.0}, 100.0)
        assert dem is None and iv == pytest.approx(0.30)

    @pytest.mark.parametrize("civ", [NAN, INF, -20.0, True])
    def test_an_unusable_current_iv_is_the_default(self, civ):
        assert compute.scan_vol_inputs({"current_iv": civ}, 100.0) == (None, 0.20)
