"""The same stocks with their days in random order: how many shapes does luck make?"""
import numpy as np
import pandas as pd

from research.patterns import chance, double, signals  # noqa: F401  (registers)


def test_shuffled_days_keep_their_shape_change_and_volume(make_bars):
    f = make_bars(300, vol=0.02)
    g = chance.shuffled(f, 1)
    assert g.index.equals(f.index) and list(g.columns) == list(f.columns)

    def days(x):
        prev = x["close"].shift(1)
        out = pd.DataFrame({c: x[c] / prev for c in ("open", "high", "low", "close")})
        return out.assign(volume=x["volume"]).iloc[1:]
    a, b = days(f), days(g)
    assert not np.allclose(a["close"], b["close"])
    assert np.allclose(np.sort(a["close"]), np.sort(b["close"]))
    order = np.argsort(a["close"].to_numpy()), np.argsort(b["close"].to_numpy())
    assert np.allclose(a.to_numpy()[order[0]], b.to_numpy()[order[1]])
    assert (g["high"] >= g[["open", "close", "low"]].max(axis=1) - 1e-9).all()


def test_the_counts_repeat_and_start_at_the_first_traded_day(make_bars, cfg):
    stocks = {s: make_bars(600, seed=i, vol=0.02) for i, s in enumerate(("AA", "BB", "CC"))}
    cfg["chance"]["shuffles"] = 4
    start = stocks["AA"].index[300]
    got = chance.counts("double_bottom", stocks, start, cfg)
    assert len(got) == 4 and got == chance.counts("double_bottom", stocks, start, cfg)
    every = chance.counts("double_bottom", stocks, stocks["AA"].index[0], cfg)
    assert len(set(every)) > 1 and all(0 < a < b for a, b in zip(got, every))
