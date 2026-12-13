"""Small drawn charts, for a plug-in's examples."""
import numpy as np
import pandas as pd


def frame(example):
    """Daily bars whose closes run in straight lines through the example's points. Each
    opens at the close before, and reaches half a percent beyond its body, save the days the
    example draws in full."""
    bars, prices = zip(*example.points)
    close = np.interp(np.arange(bars[-1] + 1), bars, prices)
    for bar, *_, last in example.candles:
        close[bar] = last
    open_ = np.concatenate([close[:1], close[:-1]])
    volume = np.full(len(close), 1e6)
    for bar, shares in example.volume:
        volume[bar] = shares
    out = pd.DataFrame({
        "open": open_, "high": np.maximum(open_, close) * 1.005,
        "low": np.minimum(open_, close) * 0.995, "close": close, "volume": volume},
        index=pd.bdate_range("2024-01-01", periods=len(close), name="date"))
    for bar, *day in example.candles:
        out.iloc[bar, :4] = day
    return out
