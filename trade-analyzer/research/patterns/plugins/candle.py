"""The bullish candle: a strong up day off a five-day low that is an engulfing candle or a
hammer, in a rising stock. Reversal of a dip. Its bearish half is an engulfing candle or a
shooting star after a bounce in a falling stock."""
import numpy as np
import pandas as pd

from research.patterns.pairs import Example, Other, Pair, Rules, Shape, Support


def _before(values):
    return np.concatenate([[np.nan], values[:-1]])


def _dip(chart, p):
    """The lowest low of the last sessions, the bar's own with them."""
    return pd.Series(chart.low).rolling(p["dip_bars"]).min().to_numpy()


def _strong_days(chart, p):
    """The days both sides of the comparison share: off the low, up, and not small."""
    if not len(chart):
        return np.zeros(0, dtype=bool)
    lower = np.fmin(chart.low, _before(chart.low))
    return ((lower <= _dip(chart, p)) & (chart.close > _before(chart.close)) & (chart.atr > 0)
            & (chart.high - chart.low >= p["min_range_atr"] * chart.atr))


def ordinary(chart, p):
    """Every such day, whether it is a candle or not."""
    return [int(t) for t in np.flatnonzero(_strong_days(chart, p))]


def find(chart, p):
    strong = _strong_days(chart, p)
    if not strong.any():
        return []
    open_, high, low, close = chart.open, chart.high, chart.low, chart.close
    was_open, was_close = _before(open_), _before(close)
    engulfing = (was_close < was_open) & (open_ <= was_close) & (close >= was_open)
    body, top, bottom = np.abs(close - open_), np.fmax(open_, close), np.fmin(open_, close)
    hammer = ((low <= _dip(chart, p)) & (bottom - low >= p["shadow_to_body"] * body)
              & (high - top <= p["max_upper_shadow"] * (high - low)))
    usual = _before(pd.Series(chart.volume).rolling(p["volume_ma"]).mean().to_numpy())
    out = []
    for t in np.flatnonzero(strong & (engulfing | hammer)):
        out.append(Shape(
            at=int(t), stop=float(min(low[t], low[t - 1]) if engulfing[t] else low[t]),
            features={"engulfing": int(engulfing[t]),
                      "volume_ratio": (float(chart.volume[t] / usual[t]) if usual[t] > 0
                                       else float("nan")),
                      "range_atr": float((high[t] - low[t]) / chart.atr[t])}))
    return out


_FALL, _AFTER = ((0, 110), (20, 100)), ((22, 102.5), (26, 104))
_ENGULFING = (21, 99.8, 102.0, 99.4, 101.8)

PAIR = Pair(
    bullish="bullish_candle", bearish="bearish_candle", family="reversal", find=find,
    rules=Rules(trend="with", market_filter=False),
    ordinary=ordinary,
    ordinary_words=("had a strong up day off a low of {dip_bars} sessions",
                    "had a strong down day off a high of {dip_bars} sessions"),
    other=(Other("stop under the candle", stop="pattern", bearish_title="stop above the candle"),),
    support=Support("volume_ratio", "strong_volume",
                    "volume, as a multiple of the average of the {volume_ma} sessions before"),
    # A made-up day opens where the last one closed, so a candle of full size is rare on one.
    loosened={"min_range_atr": 0.5},
    found=(Example("a day that opens below the last close and closes above the last open",
                   (*_FALL, *_AFTER), at=21, candles=(_ENGULFING,)),
           Example("a hammer: a long shadow below a small body, and almost none above",
                   (*_FALL, *_AFTER), at=21, candles=((21, 99.9, 100.35, 97.0, 100.3),))),
    not_found=(
        Example("the body stops short of the open before", (*_FALL, *_AFTER),
                candles=((21, 99.8, 102.0, 99.4, 100.4),)),
        Example("the shadow is 1.9 times the body", (*_FALL, *_AFTER),
                candles=((21, 99.2, 100.45, 96.92, 100.4),)),
        Example("a long shadow above the body too", (*_FALL, *_AFTER),
                candles=((21, 99.9, 101.5, 97.0, 100.3),)),
        Example("the same candle with no dip before it", ((0, 90), (19, 109), (20, 108.7), (26, 113)),
                candles=((21, 108.6, 110.6, 108.0, 110.4),)),
        Example("an engulfing day smaller than the stock's usual range", ((0, 140), (20, 100), (26, 106)),
                candles=((21, 99.95, 102.1, 99.5, 102.05),)),
        Example("a hammer that closes below the day before", (*_FALL, *_AFTER),
                candles=((21, 99.5, 99.75, 97.0, 99.7),))))
