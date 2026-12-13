"""What a pattern plug-in may say, and the finding of every plug-in.

A plug-in describes the bullish half of a pair, on a chart the right way up; the
bearish half is the same code on the chart turned over, sold short on the real prices. The
verdict, the comparison, the stop and the costs are the pipeline's, and no plug-in can set
them.
"""
import functools
import importlib
import pkgutil
from dataclasses import dataclass, field
from typing import Callable

from research.patterns import config, plugins, swings
from research.patterns import indicators as ind


def turn_over(frame):
    """The chart upside down: each price ``p`` becomes ``k / p``, so a 5% rise is about a 5%
    fall. ``k`` only keeps the prices near where they were, and is the first bar's, so
    later bars change nothing."""
    k = frame["close"].iloc[0] ** 2 if len(frame) else 1.0
    return frame.assign(open=k / frame["open"], high=k / frame["low"],
                        low=k / frame["high"], close=k / frame["close"])


@dataclass(frozen=True)
class Shape:
    """One find, bullish way up."""
    at: int                      # the bar whose close completes it
    stop: float                  # the price that proves it wrong
    move: float | None = None    # the pattern's own target distance
    features: dict = field(default_factory=dict)


class Chart:
    """One stock's bars as arrays, as a plug-in sees them."""

    def __init__(self, frame, atr_period):
        self.frame, self.dates, self._period = frame, frame.index, atr_period
        self.open, self.high, self.low, self.close, self.volume = (
            frame[c].to_numpy() for c in ("open", "high", "low", "close", "volume"))

    def __len__(self):
        return len(self.dates)

    @functools.cached_property
    def atr(self):
        return ind.atr(self.frame, self._period).to_numpy()

    def swings(self, reversal):
        """Every confirmed high and low, in the order each became known."""
        return swings.find(self.close, self.atr, reversal)


@dataclass(frozen=True)
class Rules:
    """How the pair is traded. ``hold`` and ``quiet`` name keys of its own settings."""
    trend: str = "with"          # "with": a bullish half in a rising stock; or "against"
    hold: str | None = "hold_bars"   # None: a 2 R target, and a limit by the market's label
    entry: str = "plain"         # "breakout" pays the higher entry slippage
    quiet: str = "quiet_bars"    # days after a signal in which the stock is no comparison
    market_filter: bool = True   # only under market labels that suit the side


@dataclass(frozen=True)
class Other:
    """One more row in the report, which the verdict does not read. ``title`` may use
    ``{setting}``; ``hold``, ``exit_ma`` and ``wait`` name settings."""
    title: str
    stop: str | None = None      # "pattern": the shape's own stop
    target: str | None = None    # "height": the shape's own move
    hold: str | None = None
    exit_ma: str | None = None   # leave at the first close beyond this average
    above: str | None = None     # a feature: enter at the first close above it ...
    wait: str | None = None      # ... within this many sessions
    bearish_title: str = ""      # when ``title`` is wrong for a chart turned over


@dataclass(frozen=True)
class Example:
    """A small drawn chart: closes in straight lines through ``points``."""
    words: str
    points: tuple                # ((bar, close), ...)
    at: int | None = None        # the bar of the signal, when there is one
    volume: tuple = ()           # ((bar, volume), ...), one million elsewhere
    candles: tuple = ()          # ((bar, open, high, low, close), ...): days drawn in full


@dataclass(frozen=True)
class Support:
    """A feature that may add weight to a signal. The report splits the trades by it; no
    trade is taken or left out because of it, and the verdict does not read it."""
    feature: str
    at: str                      # the setting that holds where the split is
    words: str                   # what the feature is, for the report


@dataclass(frozen=True)
class Pair:
    bullish: str
    bearish: str
    family: str                  # "continuation" | "reversal"
    find: Callable               # (chart, settings) -> list[Shape]
    rules: Rules
    found: tuple
    not_found: tuple
    # The same event without the shape, as bars: what the pattern is compared with.
    ordinary: Callable | None = None     # (chart, settings) -> list[int]
    ordinary_words: tuple = ()   # ("turned up from an ordinary low", "turned down ...")
    other: tuple = ()
    support: Support | None = None
    note: str = ""               # for the bullish half's report
    loosened: dict = field(default_factory=dict)   # settings a made-up test market can meet


@dataclass(frozen=True)
class Half:
    name: str
    side: int                    # 1 bought, -1 sold short
    table: str                   # its settings, shared with the other half
    pair: Pair


def _check(stem, pair):
    """A mistake in a plug-in is said here, with its file, and not deep in a run."""
    where = f"plugins/{stem}.py"
    if stem in config.DEFAULTS:
        raise ValueError(f"{where}: {stem} is the name of a shared settings table")
    if not isinstance(pair, Pair):
        raise ValueError(f"{where} has no PAIR")
    try:
        keys = set(config.pattern_settings(stem))
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise ValueError(f"{where} needs config/patterns/{stem}.toml with a [{stem}] "
                         f"table: {e}") from e
    named = {pair.rules.hold, pair.rules.quiet}
    named |= {getattr(o, f) for o in pair.other for f in ("hold", "exit_ma", "wait")}
    named |= {pair.support.at} if pair.support else set()
    for key in sorted((named - {None}) | set(pair.loosened)):
        if key not in keys:
            raise ValueError(f"{where} names {key}, which is not in config/patterns/{stem}.toml")
    for rule, allowed in ((pair.rules.trend, ("with", "against")),
                          (pair.rules.entry, ("plain", "breakout")),
                          (pair.family, ("continuation", "reversal"))):
        if rule not in allowed:
            raise ValueError(f"{where}: {rule!r} is not one of {allowed}")
    if pair.ordinary is not None and len(pair.ordinary_words) != 2:
        raise ValueError(f"{where}: ordinary needs ordinary_words for both halves")


@functools.lru_cache(maxsize=1)
def halves():
    """Every half of every plug-in, by name."""
    out = {}
    for stem in sorted(m.name for m in pkgutil.iter_modules(plugins.__path__)):
        pair = getattr(importlib.import_module(f"{plugins.__name__}.{stem}"), "PAIR", None)
        _check(stem, pair)
        for name, side in ((pair.bullish, 1), (pair.bearish, -1)):
            if name in out:
                raise ValueError(f"plugins/{stem}.py: the name {name} is taken by "
                                 f"plugins/{out[name].table}.py")
            out[name] = Half(name, side, stem, pair)
    return dict(sorted(out.items()))
