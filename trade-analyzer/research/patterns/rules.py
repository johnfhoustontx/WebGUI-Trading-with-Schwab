"""How each pattern's trades are entered, held and left.

The control is traded by the same rules as the pattern under test, so the signal is
the only planned difference between the two sides.
"""
from dataclasses import dataclass, replace

from research.patterns import pairs


@dataclass(frozen=True)
class TradeRules:
    hold_bars: int | None        # None: ``time_limit_bars``, by the regime at entry
    target: bool                 # False: no profit target
    entry_slippage_bps: float    # an entry with a pattern; a plain one pays ``slippage_bps``
    quiet_bars: int              # bars after a signal in which the stock is no control
    exit_ma: int | None = None   # leave at the first close above this average
    trend: str = "aligned_long"  # the trend a trade and its control must be in
    market_filter: bool = True   # only under the allowed market labels
    control_turned: bool = False     # a control must have made the pattern's kind of turn
    draw_the_trade: bool = False     # a control set may also pick the trade itself
    side: int = 1                # 1 bought, -1 sold short
    control_slippage_bps: float | None = None    # None: ``slippage_bps``


def for_pattern(name, cfg):
    half = pairs.halves()[name]
    said, own, costs = half.pair.rules, cfg[half.table], cfg["costs"]
    event = half.pair.ordinary is not None       # compared with the same event, no shape
    enters = costs["breakout_entry_slippage_bps" if said.entry == "breakout"
                   else "slippage_bps"]
    return TradeRules(
        hold_bars=None if said.hold is None else own[said.hold], target=said.hold is None,
        entry_slippage_bps=enters, control_slippage_bps=enters if event else None,
        side=half.side,
        quiet_bars=own[said.quiet],
        trend="aligned_long" if (said.trend == "with") == (half.side > 0) else "aligned_short",
        market_filter=said.market_filter, control_turned=event, draw_the_trade=event)


@dataclass(frozen=True)
class AfterBreak:
    """Each entry moved to the first close above its ``feature``, from its own close to
    ``wait`` sessions on, or dropped. A short waits on the chart turned over, where its
    feature was read. The trend was judged on the signal's date and is not judged again."""
    feature: str
    wait: int
    side: int = 1

    def __call__(self, entries, bars, cfg):
        out = []
        for entry in entries:
            real = bars[entry.symbol]["close"]
            close = (real if self.side > 0
                     else pairs.turn_over(bars[entry.symbol])["close"])
            pos = close.index.get_loc(entry.date)
            near = close.iloc[pos:pos + self.wait + 1]
            above = near[near > entry.features[f"pat_{self.feature}"]]
            if len(above):
                out.append(replace(entry, date=above.index[0],
                                   entry_ref=float(real[above.index[0]])))
        return out


def secondary(name, cfg):
    """Rows the verdict does not read: title to keyword arguments for ``simulate``,
    and under ``move`` a function that first moves or drops the entries."""
    half, plain = pairs.halves()[name], for_pattern(name, cfg)
    own, out = cfg[half.table], {}
    for other in half.pair.other:
        modes, changed = {}, {}
        if other.stop == "pattern":
            modes["stop_mode"] = "pattern"
        if other.target == "height":
            modes["target_mode"], changed["target"] = "measured_move", True
        if other.hold:
            changed["hold_bars"] = own[other.hold]
        if other.exit_ma:
            changed["exit_ma"] = own[other.exit_ma]
        if other.above:
            modes["move"] = AfterBreak(other.above, own[other.wait], half.side)
        if (new := replace(plain, **changed)) != plain:
            modes["rules"] = new
        title = other.title if half.side > 0 else other.bearish_title or other.title
        out[title.format(**own)] = modes
    return out
