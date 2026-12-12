"""Daily bars: the swappable source and the frozen snapshot.

Everything downstream reads a ``BarSet`` and nothing else, so bought data is a
second class with a ``fetch`` method and three facts about itself. One fetch is
frozen to one file because a refetch alone moved the swing study's headline
figure by 44%: two runs are comparable only on the same snapshot.
"""
import datetime
import hashlib
import math
import pathlib
import pickle
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Protocol

import numpy as np
import pandas as pd

from research.patterns import config  # noqa: F401  (puts the repo root on sys.path)
from repo_paths import PROXY_URL

SEALED = "bars-sealed-"                      # the start of a sealed snapshot's file name
COLUMNS = ("open", "high", "low", "close", "volume")
SCHWAB_YEARS = (1, 2, 3, 5, 10, 15, 20)      # the only lengths Schwab accepts
BARS_PER_YEAR = 250                          # a little under a real year, so never short
FETCH_THREADS = 8      # the proxy fan-out limit (root CLAUDE.md)


@dataclass(frozen=True)
class BarSet:
    bars: dict         # symbol -> frame indexed by ``date``, columns COLUMNS
    meta: dict


class BarSource(Protocol):
    NAME: str
    SURVIVORSHIP_FREE: bool
    ADJUSTED: str      # "split" | "split_and_dividend" | "none" | "unknown"

    def fetch(self, symbol: str, years: int) -> list | None:
        """At least ``years`` years of daily candles, or all there are."""
        ...


class SchwabBars:
    """Schwab daily history through the proxy.

    ``ADJUSTED`` was measured on 2026-12-12 from stored Schwab bars: NFLX (10 for
    1, 2025-11-17) and NOW (5 for 1, 2025-12-18) are continuous in price and
    volume across their splits. A spin-off is NOT adjusted (CTVA, 2026-09-28);
    ``suspect_splits`` drops one that large. Dividend adjustment is unverified."""
    NAME = "schwab"
    SURVIVORSHIP_FREE = False
    ADJUSTED = "split"

    def __init__(self, get=None):
        self._get = get

    def fetch(self, symbol, years):
        get = self._get
        if get is None:
            import requests
            get = requests.get
        period = next((p for p in SCHWAB_YEARS if p >= years), SCHWAB_YEARS[-1])
        try:
            body = get(f"{PROXY_URL}/pricehistory", params={
                "symbol": symbol, "periodType": "year", "period": period,
                "frequencyType": "daily", "frequency": 1}, timeout=30).json()
            data = body.get("data", body)
            return data.get("candles") or None
        except Exception:
            return None            # recorded in the snapshot as ``no_data``


def to_frame(candles):
    """Candles as a bar frame, or None when a needed column is missing."""
    df = pd.DataFrame(candles)
    if not {"datetime", *COLUMNS} <= set(df.columns):
        return None
    df["date"] = pd.to_datetime(df["datetime"], unit="ms").dt.normalize()
    df = df.drop_duplicates("date", keep="last").set_index("date").sort_index()
    df = df[list(COLUMNS)].apply(pd.to_numeric, errors="coerce").astype("float64")
    prices = df[["open", "high", "low", "close"]]
    usable = np.isfinite(df).all(axis=1) & (prices > 0).all(axis=1)
    return df[usable]


def suspect_splits(frame, pct):
    """Dates whose close moved more than ``pct`` percent from the one before."""
    move = frame["close"].pct_change().abs() * 100
    return list(frame.index[move > pct])


def snapshot_key(symbols, years, warmup_bars, source):
    blob = "|".join([",".join(sorted(symbols)), f"y={years}", f"w={warmup_bars}", source])
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def trade_window(name, cfg, today):
    """``(first trade date, last bar date or None)``."""
    if name == "sealed":
        return pd.Timestamp(cfg["sealed"]["start"]), pd.Timestamp(cfg["sealed"]["end"])
    return pd.Timestamp(today) - pd.DateOffset(years=cfg["data"]["years"]), None


def build_snapshot(source, symbols, cfg, today: datetime.date, window="recent") -> BarSet:
    """Fetch every symbol and say what was dropped and why.

    Trades are taken from ``trade_start``: ``years`` before ``today``, or the start of
    the sealed window, which also keeps no bar after its end. Each stock
    also keeps the ``warmup_bars`` before it, which feed the averages and the market
    label and never trade; anything older is dropped before the checks. A bar dated
    ``today`` is left out: it may still be forming."""
    dcfg = cfg["data"]
    years, warmup = dcfg["years"], dcfg["warmup_bars"]
    start, end = trade_window(window, cfg, today)
    back = today.year - start.year + ((today.month, today.day) > (start.month, start.day))
    ask = back + math.ceil(warmup / BARS_PER_YEAR)
    with ThreadPoolExecutor(max_workers=FETCH_THREADS) as ex:
        raw = dict(zip(symbols, ex.map(lambda s: source.fetch(s, ask), symbols)))
    bars, dropped = {}, {}
    for symbol in symbols:
        if not raw[symbol]:
            dropped[symbol] = "no_data"
            continue
        frame = to_frame(raw[symbol])
        if frame is None:
            dropped[symbol] = "bad_columns"
            continue
        frame = frame[frame.index < pd.Timestamp(today)]
        if end is not None:
            frame = frame[frame.index <= end]
        frame = frame.iloc[max(frame.index.searchsorted(start) - warmup, 0):]
        if len(frame) < dcfg["min_bars"]:
            dropped[symbol] = "too_short"
        elif suspect_splits(frame, dcfg["split_suspect_pct"]):
            dropped[symbol] = "suspect_split"
        else:
            bars[symbol] = frame
    return BarSet(bars, {
        "source": source.NAME, "survivorship_free": source.SURVIVORSHIP_FREE,
        "adjusted": source.ADJUSTED, "fetched": today.isoformat(), "years": years,
        "warmup_bars": warmup, "trade_start": start.date().isoformat(),
        "window": window, "trade_end": None if end is None else end.date().isoformat(),
        "symbols_requested": len(symbols), "symbols_returned": len(bars),
        "dropped": dropped,
        "first": {s: f.index[0].date().isoformat() for s, f in bars.items()},
        "last": {s: f.index[-1].date().isoformat() for s, f in bars.items()},
        "key": snapshot_key(symbols, years if end is None else
                            f"{start.date()}:{end.date()}", warmup, source.NAME)})


def save_snapshot(barset, directory) -> pathlib.Path:
    """One file per key and fetch date, so a refetch never replaces the bars an
    earlier report was measured on."""
    directory = pathlib.Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    mark = SEALED if barset.meta.get("window") == "sealed" else "bars-"
    path = directory / f"{mark}{barset.meta['key']}-{barset.meta['fetched']}.pkl"
    with open(path, "wb") as fh:
        pickle.dump({"bars": barset.bars, "meta": barset.meta}, fh)
    return path


def load_snapshot(path) -> BarSet:
    with open(path, "rb") as fh:
        blob = pickle.load(fh)
    return BarSet(blob["bars"], blob["meta"])


def latest_snapshot(directory, window="recent"):
    """The window's newest by fetch date, then by when it was saved; None when there is
    none. An ordinary run never picks the sealed file."""
    paths = [p for p in pathlib.Path(directory).glob("bars-*.pkl")
             if p.name.startswith(SEALED) == (window == "sealed")]
    return max(paths, key=lambda p: (p.stem[-10:], p.stat().st_mtime)) if paths else None
