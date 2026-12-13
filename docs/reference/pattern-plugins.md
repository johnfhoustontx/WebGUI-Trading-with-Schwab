# Writing a chart pattern plug-in

A new pair of chart patterns is **two files and nothing else**. The bullish triangle and
its bearish half are the worked example:

| File | Holds |
|---|---|
| [`trade-analyzer/research/patterns/plugins/triangle.py`](../../trade-analyzer/research/patterns/plugins/triangle.py) | how the bullish half is found, how the pair is traded, and small drawn examples, in one `PAIR` |
| [`config/patterns/triangle.toml`](../../config/patterns/triangle.toml) | its numbers, in a `[triangle]` table, and under `[about]` the words Settings → Configuration shows for each |

The file name, the table name and the settings file name are the same word. Once both files
exist, the command line, the report, Settings → Configuration and the tests all know the
pattern.

You write the **bullish half only**. The bearish half is the same code on the chart turned
upside down, sold short on the real prices.

## Steps

1. Write the settings file: each number with a comment, and its `[about.<key>]` with a label,
   `min`, `max` and `step`. `kind` is `"int"`, `"bool"`, `"fraction"` (0.5 shown as 50%) or, left out, any number.
2. Write the plug-in with the examples first: at least one chart that is the pattern
   (`found`, with the bar of the signal in `at`), and two that nearly are (`not_found`), each
   wrong in one way. `find` returns `[]` for now.
3. Run the shared tests and watch the examples fail:

   ```powershell
   cd trade-analyzer; python -m pytest tests/research/patterns/test_plugins.py -k triangle
   ```
4. Write `find(chart, settings)`. It returns a `Shape` for each find.
5. Run the shared tests again, then `tests/research/patterns/test_no_edge.py -k triangle`
   (about two minutes), and, for the words Settings shows:

   ```powershell
   cd webgui; python -m pytest tests/test_pattern_catalogue.py
   ```

   A settings file with a mistake in `[about]` is left out of Settings with only a line in
   the log.
6. Commit the two files. Only then run it on real bars:

   ```powershell
   python trade-analyzer/research/patterns/run.py ablation --pattern bullish_triangle
   python trade-analyzer/research/patterns/run.py ablation --pattern bearish_triangle
   ```

   **Each run is a logged trial and cannot be taken back.**

## What `find` is given and gives back

`chart` holds `open`, `high`, `low`, `close`, `volume` and `atr` as arrays, `frame` (the
same bars as a table), `dates`, and `swings(reversal)`: the confirmed highs (`kind` 1) and
lows (`kind` -1), each with `pos`, the bar it is on, and `known`, the bar on which it became
known.

A `Shape` is `at` (the bar whose close completes the pattern), `stop` (the price that proves
it wrong, below that close), `move` (the pattern's own target distance, or `None`) and
`features` (numbers kept in the ledger). Features are kept as `find` saw them, so a price
among a bearish half's features is one from the chart turned over, not a real price.

An `Example` is closes in straight lines through `points`. Each day opens at the last close; a
day that must look otherwise is drawn in full in `candles`, as `(bar, open, high, low, close)`
(see [`candle.py`](../../trade-analyzer/research/patterns/plugins/candle.py)).

## What `PAIR` says

| Field | Meaning |
|---|---|
| `bullish`, `bearish` | the two names, as typed after `--pattern` |
| `family` | `"continuation"` or `"reversal"` |
| `find` | the function above |
| `rules.trend` | `"with"`: bought in a rising stock. `"against"`: bought in a falling one |
| `rules.hold` | the setting that says how many sessions a trade is held; `None` for a target of twice the risk |
| `rules.entry` | `"breakout"` pays the higher entry slippage, `"plain"` the normal |
| `rules.quiet` | the setting that says for how many sessions after a signal the stock is no comparison |
| `rules.market_filter` | whether the market's label must suit the side |
| `ordinary`, `ordinary_words` | the same event without the shape (a plain break above a recent high), so that the pattern is compared with that and not with any day |
| `other` | extra rows in the report. The verdict does not read them. Give a `bearish_title` when the title is wrong upside down |
| `support` | a feature that may add weight to a signal, the setting it is split at, and its name in words. The report compares the trades on each side. No trade and no verdict depends on it. It must hold on the recent years and on the sealed ones. Like the titles and `ordinary_words`, the words may use `{setting}` |
| `note` | a sentence for the bullish half's report |
| `loosened` | settings that let the pattern show on made-up test stocks, when the real ones are too strict |
| `found`, `not_found` | the drawn examples |

The verdict, the comparison, the stop and the costs belong to the pipeline. No plug-in can
set them.

## What the shared tests check, on both halves

- Each example is found on its day and on no other, and each near miss is not found.
- Nothing after a signal's own date can change it: later bars are cut off, then made wild.
- The stop is on the losing side, and every price is a real one.
- A flat, empty or very short stock gives no signal and no error.
- A setting changes the settings mark of its own two halves and of no other pattern.
- A whole run from the command line works, and a stopped trade loses.
- On made-up markets with no edge, the pattern does not beat its comparison.

## Three rules the tests cannot hold for you

1. **Never read ahead.** A swing is usable from `known`, not from `pos`. The tests catch
   most of this, not all.
2. **Never tune on the years you test on.** Fix the numbers from a book or from the shape
   itself before the first run. Count signals if you must; look at no result. A changed
   number is a new test, the report counts it, and luck alone passes about one in twelve.
3. **Never edit a pattern that has been run.** Its settings file is part of its result: a new
   key, or a new number, makes the old result look like a run on other settings, and the
   sealed years may open for it again. Write a new pair instead.

[Design](../plans/2026-12-12-pattern-pairs-plugins-design.md).
