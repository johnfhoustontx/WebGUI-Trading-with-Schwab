"""The bull flag's trades on made-up data, pinned before a second pattern was added.

Never regenerate these files to make a change pass: trial 1 was measured on the code
that wrote them. Compared with a tolerance because the last digit of ``exp`` differs
between Windows and Linux."""
import pathlib

import pandas as pd
import pytest

from research.patterns import run
from tests.research.patterns.test_bars import FakeSource
from tests.research.patterns.test_run import (FIRST, TODAY, UNI, frames,  # noqa: F401
                                              loose)           # (a fixture)

GOLDEN = pathlib.Path(__file__).parent / "golden"


@pytest.fixture
def golden_run(tmp_path, loose):  # noqa: F811
    loose["control"]["min_matches"] = 1        # six stocks never give five matches
    run.main(["fetch"], source=FakeSource(frames()), out_dir=tmp_path, universe=UNI, today=TODAY)
    run.main(["ablation"], out_dir=tmp_path, universe=UNI)
    return tmp_path


@pytest.mark.parametrize("name", ["ledger-all_three.csv", "controls.csv"])
def test_the_bull_flag_is_what_it_was_before_the_second_pattern(golden_run, name):
    got, want = pd.read_csv(golden_run / FIRST / name), pd.read_csv(GOLDEN / name)
    assert len(want) > 0 and want.notna().any(axis=None)
    if name == "controls.csv":
        assert (want["n"] > 5).all() and want["mean_r_net"].notna().all()
    pd.testing.assert_frame_equal(got, want, check_exact=False, rtol=1e-9)
