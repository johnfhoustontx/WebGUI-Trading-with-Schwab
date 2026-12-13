"""Small drawn charts, for a plug-in's examples."""
import numpy as np
import pandas as pd


def frame(example):
    """Daily bars whose closes run in straight lines through the example's points. Each
    opens at the close before, and reaches half a percent beyond its body."""
    bars, prices = zip(*example.points)
    close = np.interp(np.arange(bars[-1] + 1), bars, prices)
    open_ = np.concatenate([close[:1], close[:-1]])
    volume = np.full(len(close), 1e6)
    for bar, shares in example.volume:
        volume[bar] = shares
    return pd.DataFrame({
        "open": open_, "high": np.maximum(open_, close) * 1.005,
        "low": np.minimum(open_, close) * 0.995, "close": close, "volume": volume},
        index=pd.bdate_range("2024-01-01", periods=len(close), name="date"))
