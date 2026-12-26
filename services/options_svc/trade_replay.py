"""One fixed exit rule, replayed over a trade's recorded marks, so every trade
is labelled the same way whatever exit rules were running when it was open.

The outcome is a win when the trade reaches ``target`` (a share of the credit)
before it loses ``stop``, and otherwise the close decides. A replay can only see
marks up to the real close, so both lines should sit INSIDE the app's own exits:
``target`` no further than where the profit trail arms (``[protect]
trail_start``) and ``stop`` no further than ``[stops] stop_mult``. Past either,
the app's rule ended the trade before the line could be tested.

Design: docs/plans/2026-12-26-trade-outcome-models-design.md
"""
from __future__ import annotations

from dataclasses import dataclass

#: The closes the app's own rules make. Anything else is the operator's: the
#: Close dialog's reason is free text, so a hand close is not always spelled
#: MANUAL_CLOSE, and its exit value says nothing about the rules.
AUTOMATIC = ("MONEY_STOP", "DELTA_STOP", "TIME_STOP", "BREAKEVEN_STOP", "MANAGE_DTE",
             "TARGET_HIT", "TIME_EXIT", "TRAIL_STOP", "EXPIRED")


@dataclass(frozen=True)
class Outcome:
    y: int
    #: Marks before this index came before the outcome was known.
    end: int
    #: ``target``, ``stop`` or ``close``.
    how: str


def replay(path, close_frac, reason, held_min, *, target, stop, min_hold,
           first_mark_min=0.0, first_mark_max=None):
    """The ``Outcome`` of a trade whose marks were ``path`` (P&L as a share of
    the credit, oldest first), or ``None`` when the rule cannot label it:

    * a hand close;
    * a first mark more than ``first_mark_max`` minutes after entry: only the
      end of its life was recorded, and what survives that long mostly won;
    * a ``TIME_STOP`` within ``min_hold`` minutes, which fired on the first
      marks, so the trade never had a path;
    * a profit-trail close before either line: the trade was ahead and cut off,
      which is neither a win nor a loss under this rule;
    * an unreadable close with neither line reached."""
    if reason not in AUTOMATIC:
        return None
    if reason == "TIME_STOP" and min_hold and held_min < min_hold:
        return None
    if first_mark_max is not None and first_mark_min > first_mark_max:
        return None
    for i, f in enumerate(path):
        if f >= target:
            return Outcome(1, i, "target")
        if f <= -stop:
            return Outcome(0, i, "stop")
    if reason == "TRAIL_STOP" or close_frac is None:
        return None
    return Outcome(1 if close_frac >= target else 0, len(path), "close")


__all__ = ["AUTOMATIC", "Outcome", "replay"]
