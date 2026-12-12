"""Who gets to trade: the four ablation variants, and the matched control.

The control answers the study's key question. For each real "all three" trade it
takes a random day in the same stock when the trend and the regime were just as
favourable and no pattern fired. Many sets are drawn, so the verdict compares the
real result with a distribution and not with one lucky or unlucky seed.
"""
import numpy as np
import pandas as pd

from research.patterns.simulate import Entry, simulate

VARIANTS = ("pattern_only", "trend_only", "regime_trend", "all_three")


def _plain_entry(variant, symbol, date, frame, trend):
    """An entry with no pattern behind it."""
    return Entry(date=date, symbol=symbol, variant=variant, pattern=None,
                 entry_ref=float(frame.at[date, "close"]), invalidation=None,
                 measured_move=None, features=_trend_features(trend, date))


def _trend_features(trend, date):
    return {f"trend_{k}": v for k, v in trend.loc[date].to_dict().items()}


def entries_for(variant, signals_by_symbol, trend_by_symbol, regime, bars, cfg):
    allowed = set(regime.index[regime.isin(cfg["regime"]["allowed_long"])])
    out = []
    for symbol, trend in trend_by_symbol.items():
        aligned = trend["aligned_long"]
        if variant in ("trend_only", "regime_trend"):
            before = aligned.shift(1, fill_value=True)     # bar 0 is never a flip
            for date in trend.index[aligned & ~before]:
                if variant == "trend_only" or date in allowed:
                    out.append(_plain_entry(variant, symbol, date, bars[symbol], trend))
            continue
        for s in signals_by_symbol.get(symbol, []):
            if variant == "all_three" and not (aligned[s.date] and s.date in allowed):
                continue
            out.append(Entry(
                date=s.date, symbol=symbol, variant=variant, pattern=s.pattern,
                entry_ref=s.entry_ref, invalidation=s.invalidation,
                measured_move=s.measured_move,
                features={**_trend_features(trend, s.date),
                          **{f"pat_{k}": v for k, v in s.features.items()}}))
    return out


def eligible_control_days(trade, trend_frame, regime, signal_dates, frame, cfg):
    """The days a control for ``trade`` may be drawn from, in date order: the same
    calendar year, else the years either side, else none."""
    dates = frame.index
    ok = (trend_frame["aligned_long"].reindex(dates, fill_value=False).to_numpy(dtype=bool)
          & regime.reindex(dates).isin(cfg["regime"]["allowed_long"]).to_numpy())
    ok[-1] = False                                     # no next open to fill on
    ok &= ~((dates >= trade["signal_date"]) & (dates <= trade["exit_date"]))
    band = cfg["bull_flag"]["cooldown_bars"]
    for pos in dates.get_indexer(signal_dates):
        ok[max(pos - band, 0):pos + band + 1] = False
    year = trade["signal_date"].year
    for years in ((year,), (year - 1, year + 1)):
        days = list(dates[ok & dates.year.isin(years)])
        if days:
            return days
    return []


def control_sets(ledger, bars, trend_by_symbol, regime, signals_by_symbol, index_frame, cfg):
    """One row per drawn set. ``dropped`` counts the real trades with no eligible
    day and the drawn days that could not be filled."""
    pools = [(t["symbol"], eligible_control_days(
        t, trend_by_symbol[t["symbol"]], regime,
        [s.date for s in signals_by_symbol[t["symbol"]]], bars[t["symbol"]], cfg))
        for _, t in ledger.iterrows()]
    # A control trade stands alone, so each eligible day has one outcome: simulate
    # every such day once, then each set is only a lookup.
    days = sorted({(symbol, d) for symbol, pool in pools for d in pool})
    results, _ = simulate(
        [_plain_entry("control", s, d, bars[s], trend_by_symbol[s]) for s, d in days],
        bars, trend_by_symbol, regime, index_frame, cfg,
        stop_mode="atr", one_per_symbol=False)
    outcome = {(s, d): (r, x) for s, d, r, x in zip(
        results["symbol"], results["signal_date"], results["r_net"], results["excess_ret"])}

    rng = np.random.default_rng(cfg["control"]["seed"])
    rows = []
    for draw in range(cfg["control"]["draws"]):
        picks = [(s, pool[rng.integers(len(pool))]) for s, pool in pools if pool]
        got = [outcome[p] for p in picks if p in outcome]
        r, x = np.mean(got, axis=0) if got else (np.nan, np.nan)
        rows.append((draw, len(got), r, x, len(pools) - len(got)))
    return pd.DataFrame(rows, columns=["draw", "n", "mean_r_net", "mean_excess_ret",
                                       "dropped"])
