"""Entries in, a trade ledger out. One simulator for every variant and the control.

A signal known at a close fills at the next open. Inside one bar the order is:
an open through the stop, then the stop, then the target, so a bar that touches
both is a loss; a close above the exit average and the time limit come last. How
long a trade is held, and its target, come from the pattern's ``TradeRules``. Risk per
trade is a fixed dollar amount; nothing compounds.

A short is worked on negated prices, where a fall is a rise and the stop above is a stop
below, so one set of rules serves both sides. Only the percent steps know the side, and
the ledger holds real prices. Its return is measured against shorting the index.
"""
from dataclasses import dataclass

import numpy as np
import pandas as pd

from research.patterns import indicators as ind

LEDGER_COLUMNS = (
    "variant", "symbol", "pattern", "signal_date", "entry_date", "entry_price",
    "stop", "target", "exit_date", "exit_price", "exit_reason", "bars_held",
    "shares", "r_gross", "r_net", "ret", "index_ret", "excess_ret",
    "regime_at_entry", "stop_mode", "target_mode")
SKIPPED_COLUMNS = ("variant", "symbol", "signal_date", "reason")


@dataclass(frozen=True)
class Entry:
    date: pd.Timestamp            # the signal's bar; the fill is the next one
    symbol: str
    variant: str
    pattern: str | None           # None: no pattern, so an ATR stop and an R target
    entry_ref: float
    invalidation: float | None
    measured_move: float | None
    features: dict                # already prefixed trend_ / pat_


class _Stock:
    """One stock's bars as arrays, with the regime and ATR lined up to them."""

    def __init__(self, frame, atr, regime, exit_ma, side):
        if side < 0:
            frame = pd.DataFrame({"open": -frame["open"], "high": -frame["low"],
                                  "low": -frame["high"], "close": -frame["close"]})
        self.dates = frame.index
        self.open, self.high, self.low, self.close = (
            frame[c].to_numpy() for c in ("open", "high", "low", "close"))
        self.atr = atr.reindex(frame.index).to_numpy(dtype="float64")
        self.regime = regime.reindex(frame.index).to_numpy(dtype=object)
        self.above = (None if exit_ma is None else
                      (frame["close"] > ind.sma(frame["close"], exit_ma)).to_numpy())


def _walk(s, e, stop, target, limit, entry_regime, fcfg):
    """``(position, raw price, reason, left at the open)`` of the exit."""
    flipped = leave = False
    for i in range(e, len(s.dates)):
        if leave:
            return i, s.open[i], "flip", True
        if s.open[i] <= stop:
            return i, s.open[i], "stop", True
        if s.low[i] <= stop:
            return i, stop, "stop", False
        if s.high[i] >= target:
            return i, target, "target", False
        if s.above is not None and s.above[i]:
            return i, s.close[i], "average", False
        if i - e + 1 >= limit:
            return i, s.close[i], "time", False
        if not flipped and not pd.isna(s.regime[i]) and s.regime[i] != entry_regime:
            flipped = True
            if fcfg["action"] == "exit":
                leave = True
            elif fcfg["action"] == "tighten_stop" and np.isfinite(s.atr[i]):
                stop = max(stop, s.close[i] - fcfg["tighten_atr"] * s.atr[i])
    last = len(s.dates) - 1
    return last, s.close[last], "end_of_data", False


def _trade(entry, s, index_frame, cfg, rules, stop_mode, target_mode):
    """A ledger row, or the reason there is no trade."""
    e = int(s.dates.searchsorted(entry.date, side="right"))
    if e >= len(s.dates):
        return "no_next_bar"
    regime, atr = s.regime[e - 1], s.atr[e - 1]
    if pd.isna(regime):
        return "no_regime"
    if not atr > 0:
        return "no_atr"
    costs, risk_dollars = cfg["costs"], cfg["size"]["equity"] * cfg["size"]["risk_pct"] / 100
    opened, side = s.open[e], rules.side
    plain = (costs["slippage_bps"] if rules.control_slippage_bps is None
             else rules.control_slippage_bps)
    bps = rules.entry_slippage_bps if entry.pattern else plain
    fill = opened * (1 + side * bps / 10000)

    stop_mode = "atr" if entry.invalidation is None else stop_mode
    stop = (side * entry.invalidation if stop_mode == "pattern"
            else fill - cfg["stop"]["atr_mult"] * atr)
    if opened <= stop:
        return "open_below_stop" if side > 0 else "open_above_stop"
    if opened - side * entry.entry_ref > cfg["entry"]["max_gap_atr"] * atr:
        return "gap_too_large"
    risk = fill - stop
    if not rules.target:
        target_mode, target = "none", np.nan           # no high reaches NaN
    else:
        target_mode = "r_multiple" if entry.measured_move is None else target_mode
        target = fill + (entry.measured_move if target_mode == "measured_move"
                         else cfg["target"]["r_mult"] * risk)
    shares = risk_dollars / risk

    limit = rules.hold_bars or cfg["time_limit_bars"][regime]
    x, raw, reason, at_open = _walk(s, e, stop, target, limit, regime, cfg["flip"])
    out = raw * (1 - side * costs["slippage_bps"] / 10000)
    ret = side * (out / fill - 1)
    index_in = index_frame["open"].get(s.dates[e], np.nan)
    index_out = index_frame["open" if at_open else "close"].get(s.dates[x], np.nan)
    index_ret = side * (index_out / index_in - 1)
    commission = 2 * costs["commission_per_share"] * shares
    return {
        "variant": entry.variant, "symbol": entry.symbol, "pattern": entry.pattern,
        "signal_date": entry.date, "entry_date": s.dates[e], "entry_price": side * fill,
        "stop": side * stop, "target": side * target, "exit_date": s.dates[x], "exit_price": side * out,
        "exit_reason": reason, "bars_held": x - e + 1, "shares": shares,
        "r_gross": (raw - opened) / risk,
        "r_net": ((out - fill) * shares - commission) / risk_dollars,
        "ret": ret, "index_ret": index_ret, "excess_ret": ret - index_ret,
        "regime_at_entry": regime, "stop_mode": stop_mode, "target_mode": target_mode,
        **entry.features}


def simulate(entries, bars, trend_by_symbol, regime, index_frame, cfg, *, rules,
             stop_mode=None, target_mode=None, one_per_symbol=True):
    """``(ledger, skipped)``; together they account for every entry."""
    stop_mode = stop_mode or cfg["stop"]["mode"]
    target_mode = target_mode or cfg["target"]["mode"]
    stocks, busy_until, rows, skipped = {}, {}, [], []
    for entry in sorted(entries, key=lambda en: (en.date, en.symbol)):
        sym = entry.symbol
        if sym not in stocks:
            stocks[sym] = _Stock(bars[sym], trend_by_symbol[sym]["atr"], regime,
                                 rules.exit_ma, rules.side)
        if one_per_symbol and sym in busy_until and entry.date <= busy_until[sym]:
            trade = "already_open"
        else:
            trade = _trade(entry, stocks[sym], index_frame, cfg, rules, stop_mode,
                           target_mode)
        if isinstance(trade, str):
            skipped.append((entry.variant, sym, entry.date, trade))
            continue
        busy_until[sym] = trade["exit_date"]
        rows.append(trade)
    extra = sorted({k for r in rows for k in r} - set(LEDGER_COLUMNS))
    ledger = pd.DataFrame(rows, columns=[*LEDGER_COLUMNS, *extra])
    ledger = ledger.sort_values(["entry_date", "symbol"], kind="stable").reset_index(drop=True)
    return ledger, pd.DataFrame(skipped, columns=list(SKIPPED_COLUMNS))
