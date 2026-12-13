"""The earlier patterns' trades on made-up data, each pinned before the next was added.

Never regenerate these files to make a change pass: trials 1 to 3 were measured on the
code that wrote them. Compared with a tolerance because the last digit of ``exp`` differs
between Windows and Linux."""
import pathlib

import pandas as pd
import pytest

from research.patterns import run
from tests.research.patterns.conftest import bars_frame
from tests.research.patterns.test_bars import FakeSource
from tests.research.patterns.test_run import (FIRST, TODAY, UNI, frames,  # noqa: F401
                                              loose)           # (a fixture)

GOLDEN = pathlib.Path(__file__).parent / "golden"


FOLDERS = {"bull_flag": (FIRST, GOLDEN),
           "pullback": ("trial-001-pullback-recent", GOLDEN / "pullback"),
           "double_bottom": ("trial-001-double_bottom-recent", GOLDEN / "double_bottom")}

TWELVE = {f"S{i:02d}": "XLK" for i in range(12)}


def going_nowhere():
    """Twelve stocks with no drift: the other two patterns' six rising ones never give a
    double bottom a stock to be compared with."""
    return {**frames(), **{s: bars_frame(1250, seed=i, drift=0.0, vol=0.025)
                           for i, s in enumerate(TWELVE)}}


@pytest.fixture
def golden_run(tmp_path, loose):  # noqa: F811
    loose["control"]["min_matches"] = 1        # six stocks never give five matches

    def go(pattern):
        made_up, stocks = frames, UNI
        if pattern == "double_bottom":
            made_up, stocks = going_nowhere, TWELVE
            loose["double"] = {**loose["double"], "tolerance_pct": 8.0}
        run.main(["fetch"], source=FakeSource(made_up()), out_dir=tmp_path, universe=stocks,
                 today=TODAY)
        run.main(["ablation", "--pattern", pattern], out_dir=tmp_path, universe=stocks)
        return tmp_path / FOLDERS[pattern][0]
    return go


@pytest.mark.parametrize("name", ["ledger-all_three.csv", "controls.csv"])
@pytest.mark.parametrize("pattern", FOLDERS)
def test_an_earlier_pattern_is_what_it_was_before_the_next_one(golden_run, pattern, name):
    got = pd.read_csv(golden_run(pattern) / name)
    want = pd.read_csv(FOLDERS[pattern][1] / name)
    assert len(want) > 0 and want.notna().any(axis=None)
    if name == "controls.csv":
        assert (want["n"] > 5).all() and want["mean_r_net"].notna().all()
    assert list(got.columns) == list(want.columns)
    pd.testing.assert_frame_equal(got, want, check_exact=False, rtol=1e-9)
