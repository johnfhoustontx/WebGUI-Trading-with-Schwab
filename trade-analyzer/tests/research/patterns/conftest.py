"""Fixtures for the pattern pipeline: seeded daily bars and a private config copy."""
import copy

import numpy as np
import pandas as pd
import pytest

from research.patterns import config


def bars_frame(n=600, seed=0, drift=0.0005, vol=0.01, start="2021-01-04"):
    """A seeded random walk as a bar frame (business days)."""
    rng = np.random.default_rng(seed)
    close = 100.0 * np.exp(np.cumsum(drift + vol * rng.standard_normal(n)))
    open_ = np.concatenate([[100.0], close[:-1]]) * np.exp(0.3 * vol * rng.standard_normal(n))
    wick = 0.5 * vol * np.abs(rng.standard_normal((2, n)))
    return pd.DataFrame({
        "open": open_,
        "high": np.maximum(open_, close) * (1 + wick[0]),
        "low": np.minimum(open_, close) * (1 - wick[1]),
        "close": close,
        "volume": rng.integers(500_000, 1_500_000, n).astype(float),
    }, index=pd.bdate_range(start, periods=n, name="date"))


@pytest.fixture
def make_bars():
    return bars_frame


@pytest.fixture
def cfg():
    return copy.deepcopy(config.DEFAULTS)
