"""shared.expected_move: the ONE one-sigma move, and the callers bound to it.

Measured 2026-11-28 over one input battery: iv_analysis.calc_expected_move
turned a NaN or infinite IV or day count into a NaN or infinite move and a
negative spot into a negative one, em_cone raised on an infinite day count and
drew NaN cones, and the two ATM-IV inversions passed a negative or NaN IV on.
"""
import ast
import math
import pathlib

import pytest

from shared.expected_move import (
    DAYS_PER_YEAR, iv_decimal, iv_from_daily_move, one_sigma, scan_atm_iv)

REPO = pathlib.Path(__file__).resolve().parents[2]
NAN, INF = float("nan"), float("inf")


class TestOneSigma:
    def test_the_formula(self):
        assert one_sigma(500.0, 0.20, 7) == pytest.approx(500 * 0.20 * math.sqrt(7 / 365))

    def test_calendar_days(self):
        assert DAYS_PER_YEAR == 365.0

    def test_zero_days_and_zero_iv_are_a_real_zero_move(self):
        assert one_sigma(500.0, 0.20, 0) == 0.0
        assert one_sigma(500.0, 0.0, 7) == 0.0

    def test_a_numpy_float_is_a_reading(self):
        np = pytest.importorskip("numpy")
        assert one_sigma(np.float64(500.0), 0.20, 7) == pytest.approx(13.8485, abs=1e-3)

    @pytest.mark.parametrize("spot,iv,days", [
        (0.0, 0.2, 7), (-500.0, 0.2, 7), (NAN, 0.2, 7), (INF, 0.2, 7),
        (True, 0.2, 7), (None, 0.2, 7), ("500", 0.2, 7),
        (500.0, -0.2, 7), (500.0, NAN, 7), (500.0, INF, 7), (500.0, True, 7),
        (500.0, None, 7),
        (500.0, 0.2, -1), (500.0, 0.2, NAN), (500.0, 0.2, INF), (500.0, 0.2, None),
        (500.0, 0.2, "7"),
    ])
    def test_no_reading_is_none(self, spot, iv, days):
        assert one_sigma(spot, iv, days) is None


class TestInversion:
    def test_round_trip(self):
        m = one_sigma(500.0, 0.20, 1)
        assert iv_from_daily_move(m, 500.0) == pytest.approx(0.20)

    @pytest.mark.parametrize("move,spot", [
        (0.0, 500.0), (-5.0, 500.0), (NAN, 500.0), (INF, 500.0), (True, 500.0),
        (5.0, 0.0), (5.0, NAN), (5.0, INF), (None, 500.0),
    ])
    def test_no_reading_is_none(self, move, spot):
        assert iv_from_daily_move(move, spot) is None


class TestIvDecimal:
    @pytest.mark.parametrize("raw,want", [(25.0, 0.25), (0.25, 0.25), (1.5, 1.5), (1.6, 0.016)])
    def test_the_percent_idiom(self, raw, want):
        assert iv_decimal(raw) == pytest.approx(want)

    @pytest.mark.parametrize("raw", [0, -20.0, NAN, INF, True, None, "25"])
    def test_no_reading_is_none(self, raw):
        assert iv_decimal(raw) is None


class TestScanAtmIv:
    def test_the_daily_move_wins(self):
        assert scan_atm_iv(one_sigma(100.0, 0.55, 1), 100.0, 30.0) == pytest.approx(0.55)

    def test_then_current_iv(self):
        assert scan_atm_iv(None, 100.0, 30.0) == pytest.approx(0.30)

    @pytest.mark.parametrize("civ", [None, 0, -20.0, NAN, INF, True])
    def test_then_the_default(self, civ):
        assert scan_atm_iv(NAN, 100.0, civ) == 0.20


# Every caller moved on 2026-11-28 reaches the one module. A new private
# ``spot * iv * sqrt(days / 365)`` is how the dozen copies came about.
BOUND = {
    "options-scanner/iv_analysis.py",
    "options-scanner/scanner_engine.py",
    "options-scanner/strategy_scanner.py",
    "services/options_svc/compute.py",
    "webgui/pages/symbol_facts.py",
}


@pytest.mark.parametrize("rel", sorted(BOUND))
def test_caller_imports_shared_expected_move(rel):
    tree = ast.parse((REPO / rel).read_text(encoding="utf-8"))
    found = any(
        isinstance(n, ast.ImportFrom) and (
            n.module == "shared.expected_move"
            or (n.module == "shared" and any(a.name == "expected_move" for a in n.names)))
        for n in ast.walk(tree))
    assert found, f"{rel} no longer imports shared.expected_move"


def test_the_dead_hours_to_close_move_stays_gone():
    """gamma_tool's calc_expected_move_from_chain had no caller and computed
    time-to-close inline at 15:15 CT, against the one-settlement-instant rule.
    Removed 2026-11-28; a new one goes through shared.expected_move."""
    src = (REPO / "options-scanner/gamma_tool.py").read_text(encoding="utf-8")
    assert "def calc_expected_move_from_chain" not in src
