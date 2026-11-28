"""The one relative-strength percentile (src.analysis.factors).

It was written out four times until 2026-11-28 (the engine's Position verdict,
trade_svc's Investor inputs, trade_svc's reconstructed daily history, and the
sector read on half the scale). Measured on that day: on healthy series the
copies agreed exactly; on a bad bar they did not - a NaN close made the
percentile NaN (the scorer then raised and the Investor verdict fell back to
HOLD 0), and a zero or negative close scored a full +-100.
"""
import math
import pathlib
import re

import numpy as np
import pandas as pd
import pytest

from src.analysis import factors as F
from src.analysis.scoring import score_relative_strength_percentile

NAN, INF = float("nan"), float("inf")
APP = pathlib.Path(__file__).resolve().parents[2]
REPO = APP.parent


def _s(last, base=100.0):
    """64 bars, so a 63-bar window runs from ``base`` to ``last``."""
    return pd.Series([base] + [100.0] * 62 + [last])


def test_healthy_series_follow_the_formula():
    assert F.rs_percentile(_s(110), _s(100), 63) == pytest.approx(0.75)
    assert F.rs_percentile(_s(90), _s(100), 63) == pytest.approx(0.25)
    assert F.rs_percentile(_s(200), _s(100), 63) == 1.0
    assert F.rs_percentile(_s(110), _s(100), 63, F.SECTOR_RS_SCALE) == pytest.approx(1.0)


@pytest.mark.parametrize("sym, ref", [
    (_s(NAN), _s(100)), (_s(110), _s(NAN)), (_s(110, NAN), _s(100)),
    (_s(110, 0.0), _s(100)), (_s(110), _s(100, 0.0)), (_s(-5), _s(100)),
    (_s(INF), _s(100)), (_s(110), None), (None, _s(100)),
    (pd.Series([100.0] * 10), _s(100))])
def test_a_bad_bar_is_neutral_never_nan_or_an_extreme(sym, ref):
    p = F.rs_percentile(sym, ref, 63)
    assert p == F.RS_NEUTRAL
    assert score_relative_strength_percentile(p) == 0       # and the scorer cannot raise


@pytest.mark.parametrize("v", [None, NAN, INF, -INF, "x", True])
def test_rs_from_excess_no_reading_is_neutral(v):
    assert F.rs_from_excess(v) == F.RS_NEUTRAL


def test_the_series_agrees_with_the_scalar_at_every_bar():
    rng = np.random.default_rng(3)
    sym = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.02, 300))))
    ref = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.01, 300))))
    sym.iloc[150] = NAN
    sym.iloc[200] = 0.0
    series = F.rs_percentile_series(sym, ref, 63)
    for i in range(64, 300):
        assert series.iloc[i] == pytest.approx(
            F.rs_percentile(sym.iloc[:i + 1], ref.iloc[:i + 1], 63)), i
    assert not series.isna().any() and math.isfinite(series.max())


def test_no_copy_of_the_formula_grows_back():
    """``0.5 + excess / 0.40`` (or / 0.20) outside factors.py is a new copy."""
    pat = re.compile(r"0\.5\s*\+[^\n]*/\s*0\.[24]0?\b")
    home = APP / "src" / "analysis" / "factors.py"
    hits = []
    for root in (APP, REPO / "services" / "trade_svc"):
        for p in root.rglob("*.py"):
            if p == home or "tests" in p.parts or p.name.startswith(("test_", "study_")):
                continue
            src = p.read_text(encoding="utf-8", errors="replace")
            hits += [f"{p.relative_to(REPO)}:{src.count(chr(10), 0, m.start()) + 1}"
                     for m in pat.finditer(src)]
    assert not hits, "use src.analysis.factors.rs_percentile: " + ", ".join(hits)
    assert pat.search("0.5 + excess / 0.40"), "the pattern must match the formula"
