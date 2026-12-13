"""Who gets to trade: the four ablation variants, and the matched control.

The control answers the study's key question. For each real "all three" trade it
takes another stock on the same date, in the same trend and about as volatile, with no
recent pattern. For a pattern built on a turn it must also have just turned. The same date matters: flags cluster on the same market
days, and controls from other days would hide that. Many sets are drawn, so the
verdict compares the real result with a distribution and not with one seed.
"""
import numpy as np
import pandas as pd

from research.patterns import trend as trends
from research.patterns.simulate import Entry, simulate

VARIANTS = ("pattern_only", "trend_only", "regime_trend", "all_three")


def _plain_entry(variant, symbol, date, frame, trend):
    """An entry with no pattern behind it."""
    return Entry(date=date, symbol=symbol, variant=variant, pattern=None,
                 entry_ref=float(frame.at[date, "close"]), invalidation=None,
                 measured_move=None, features=_trend_features(trend, date))


def _trend_features(trend, date):
    return {f"trend_{k}": v for k, v in trend.loc[date].to_dict().items()}


def entries_for(variant, signals_by_symbol, trend_by_symbol, regime, bars, cfg, rules):
    suits = cfg["regime"]["allowed_long"] if rules.side > 0 else cfg["short"]["allowed"]
    allowed = set(regime.index[regime.isin(suits)] if rules.market_filter else regime.index)
    out = []
    for symbol, trend in trend_by_symbol.items():
        aligned = trends.gate(rules.trend, trend, cfg["trend"])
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


def _recent(index, dates, bars):
    """True on each of ``dates`` and the ``bars`` sessions after it."""
    out = np.zeros(len(index), dtype=bool)
    for pos in index.get_indexer(dates):
        out[pos:pos + bars + 1] = True
    return out


def control_table(bars, trend_by_symbol, signals_by_symbol, rules, cfg, turns=None):
    """ATR as a percent of price, dates by symbols, on the days a stock could serve
    as a control: in the pattern's trend, and no trigger that day or in the quiet bars
    before it. A trigger still to come is not known yet, so it rules nothing out. With
    ``control_turned`` the stock must also have turned in those same bars."""
    if rules.control_turned and turns is None:
        raise ValueError("these rules need every stock's turn dates")
    columns = {}
    for symbol in sorted(bars):
        trend = trend_by_symbol[symbol]
        fits = trends.gate(rules.trend, trend, cfg["trend"]) & ~_recent(
            trend.index, [s.date for s in signals_by_symbol[symbol]], rules.quiet_bars)
        if rules.control_turned:
            fits &= _recent(trend.index, turns[symbol], rules.quiet_bars)
        columns[symbol] = _atr_pct(trend, bars[symbol]).where(fits)
    return pd.DataFrame(columns)


def _atr_pct(trend, frame):
    return trend["atr"] / frame["close"] * 100


def control_pool(symbol, date, table, trend_by_symbol, bars, cfg):
    """The stocks a control for this trade is drawn from, nearest in volatility
    first. Only what was known at ``date`` decides it."""
    own = trend_by_symbol[symbol].at[date, "atr"] / bars[symbol].at[date, "close"] * 100
    distance = (table.loc[date].drop(symbol).dropna() - own).abs()
    return list(distance.sort_values(kind="stable").index[:cfg["control"]["nearest"]])


def likeness(ledger, bars, trend_by_symbol, signals_by_symbol, rules, cfg, turns=None):
    """How alike these trades and the stocks they are compared with were. R is measured in
    ATRs, so a calmer side can lead in a rising market with no edge at all."""
    table = control_table(bars, trend_by_symbol, signals_by_symbol, rules, cfg, turns)
    own, theirs, sizes = [], [], []
    for symbol, date in zip(ledger["symbol"], ledger["signal_date"]):
        pool = control_pool(symbol, date, table, trend_by_symbol, bars, cfg)
        if pool:
            own.append(_atr_pct(trend_by_symbol[symbol], bars[symbol]).at[date])
            theirs.append(table.loc[date, pool].mean())
            sizes.append(len(pool))
    if not sizes:
        return {"pattern_atr_pct": None, "pool_atr_pct": None, "pool_size": None}
    return {"pattern_atr_pct": float(np.mean(own)), "pool_atr_pct": float(np.mean(theirs)),
            "pool_size": float(np.median(sizes))}


def _pools(ledger, bars, trend_by_symbol, regime, signals_by_symbol, index_frame, cfg, rules,
           turns):
    """For each of the ledger's trades, one ``(r_net, excess_ret)`` row per stock it is
    compared with."""
    table = control_table(bars, trend_by_symbol, signals_by_symbol, rules, cfg, turns)
    pools = [(date, control_pool(symbol, date, table, trend_by_symbol, bars, cfg))
             for symbol, date in zip(ledger["symbol"], ledger["signal_date"])]
    # A control trade stands alone, so each stock and date has one outcome: simulate
    # every one once, then each set is only a lookup.
    wanted = sorted({(s, date) for date, pool in pools for s in pool})
    results, _ = simulate(
        [_plain_entry("control", s, d, bars[s], trend_by_symbol[s]) for s, d in wanted],
        bars, trend_by_symbol, regime, index_frame, cfg,
        rules=rules, stop_mode="atr", one_per_symbol=False)
    outcome = {(s, d): (r, x) for s, d, r, x in zip(
        results["symbol"], results["signal_date"], results["r_net"], results["excess_ret"])}
    return [np.array([outcome[s, date] for s in pool if (s, date) in outcome])
            for date, pool in pools]


def pool_means(ledger, bars, trend_by_symbol, regime, signals_by_symbol, index_frame, cfg,
               rules, turns=None):
    """The mean net R of the stocks each trade is compared with; NaN where there are too few."""
    pools = _pools(ledger, bars, trend_by_symbol, regime, signals_by_symbol, index_frame, cfg,
                   rules, turns)
    return pd.Series([p[:, 0].mean() if len(p) >= cfg["control"]["min_matches"] else np.nan
                      for p in pools], index=ledger.index, dtype=float)


def control_sets(ledger, bars, trend_by_symbol, regime, signals_by_symbol, index_frame, cfg,
                 rules, turns=None):
    """``(controls, matched)``: one row per drawn set, and which of the ledger's
    trades had enough matches to be compared at all. Controls trade by the same
    ``rules`` as the pattern. With ``draw_the_trade`` a set picks from the trade and its
    matches alike, as a shuffle test does: from a handful of matches alone the sets vary
    too little, and luck passes the check too often."""
    ccfg = cfg["control"]
    pools = _pools(ledger, bars, trend_by_symbol, regime, signals_by_symbol, index_frame, cfg,
                   rules, turns)
    rng = np.random.default_rng(ccfg["seed"])
    total, matched = np.zeros((ccfg["draws"], 2)), []
    own = (ledger[["r_net", "excess_ret"]].to_numpy() if rules.draw_the_trade
           else [None] * len(pools))
    for filled, itself in zip(pools, own):
        matched.append(len(filled) >= ccfg["min_matches"])
        if matched[-1]:
            if itself is not None:
                filled = np.vstack([filled, itself])
            total += filled[rng.integers(len(filled), size=ccfg["draws"])]
    n = sum(matched)
    mean = total / n if n else np.full_like(total, np.nan)
    controls = pd.DataFrame({"draw": range(ccfg["draws"]), "n": n,
                             "mean_r_net": mean[:, 0], "mean_excess_ret": mean[:, 1],
                             "unmatched": len(pools) - n})
    return controls, pd.Series(matched, index=ledger.index, dtype=bool)
