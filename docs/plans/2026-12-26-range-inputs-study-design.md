# Would another input help the range forecast? (ML roadmap Group B)

Date: 2026-12-26. A study run by hand; nothing is scheduled, published or read live.

## The test

`services/options_svc/range_inputs.py` refits the range forecast with one more group of
inputs and scores it against itself without them, on the same rows, each day forecast from
earlier days. Sentiment is the last stored close BEFORE the day. A group earns its place
only with an interval clear below zero over 40 days. `tools/range_inputs_report.py` prints it.

## Sentiment: no

Prod backup of 2026-12-25, 47 scored days, SPY, QQQ and `$SPX`, three horizons, three
groups (direction, distance from neutral, the four components): none of the 27 comparisons
was closer with it, 5 were worse (three of them the rest of the session) and 22 showed no
clear difference. With 27 looks, one or two would be expected to stand out by chance.
Not added. Do not retry it with other cuts of the same days.

## Dealer positioning: not tested yet, on purpose

The declared gamma regime study had spoken for these sessions. It was read on 2026-12-26
([the result](../reference/scalp-regime-study.md)), so they are free. What is left is
history: the roadmap asks for about 80 archived sessions (47 now, roughly February 2027).
Then add a dealer group to `range_inputs.GROUPS`.
