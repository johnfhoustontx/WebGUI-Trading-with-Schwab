# Double Bottom Test Implementation Plan (step 1 of the design)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Test whether a falling stock that turns up from a repeated low does better than one that turns up from an ordinary low on the same day.

**Architecture:** The pipeline in `trade-analyzer/research/patterns/` stays. A swing finder and one detector are added. `TradeRules` gains three fields: which trend a trade needs, whether the market label filters, and whether a control must have just turned. Everything the first two patterns use keeps its default.

**Tech Stack:** Python, numpy, pandas, pytest. No new dependency.

**Spec:** [2026-12-12-double-top-bottom-design.md](2026-12-12-double-top-bottom-design.md). This plan is its step 1. Short selling and a runnable `double_top` are step 2 and get a plan only after the double bottom's result.

## Global Constraints

- Run by hand only. No service or page imports the package, and it imports nothing from `services` or `webgui`. No orders, no change to Trade Ideas.
- Values, verbatim: `swing_atr` 1.5, `tolerance_pct` 1.5, `min_apart` 22 (strictly more), `max_apart` 126 (at most), `hold_bars` 20, `quiet_bars` 5, `break_limit` 20.
- The bull flag's and the pullback's ledgers must not change by a digit, **columns included**. So no column may be added to `trend.features`: every one of its columns is written to every ledger.
- **The pullback's settings hash must stay `1d9499b44b25d9ef`.** The seal finds trial 2's fail by that hash; if it moves, the sealed years could open after a lucky rerun. So no setting may be added to a shared table.
- No layer reads a bar after its own date; `causal.assert_causal` proves it for each new one.
- Every tunable is in `config/pattern_lab.toml`, mirrored in `config.DEFAULTS` and described in `webgui/config_schema.py`, added in the task whose code first reads it.
- **No result of the double bottom on real data is computed while building.** Counting signals is allowed.
- Tests run from inside `trade-analyzer`: `$PY -m pytest tests/research/patterns -q`, where `$PY` is `"D:\WebGUI Trading with Schwab\.venv\Scripts\python.exe"`.

## Review Focus

- **The first or last bars of a stock:** ATR not ready yet, or a low not confirmed by the last bar. Expect no signal and no error. (Task 2)
- **A flat stock:** ATR of zero. Expect no turn. (Task 2)
- **A third touch of the same level:** a signal again, skipped as `already_open` if the stock is held, and the stock stays out of the control. (Tasks 4, 5)
- **A day on which many stocks turn at once:** every one that has its own double bottom is out of the pool, even if it also turned. (Task 5)
- **`--pattern double_top` typed today:** refused by the command line, because it would be bought instead of sold. (Task 4)

---

### Task 1: Pin the pullback before anything moves

**Files:** Modify `tests/research/patterns/test_golden.py`, `test_config.py`; create `tests/research/patterns/golden/pullback/ledger-all_three.csv` and `controls.csv`

**Interfaces:** Produces `golden/pullback/`, written once by today's code and never regenerated.

- [ ] **Step 1:** Run the existing `golden_run` fixture's fetch with `ablation --pattern pullback` on unchanged code and copy its two files into `golden/pullback/`.
- [ ] **Step 2:** Extend the golden test to both patterns: same tolerance, `len(want) > 0`, no NaN in `mean_r_net`, every `n > 5`, and `list(got.columns) == list(want.columns)`.
- [ ] **Step 3:** Add to `test_config.py`:

```python
def test_trial_2_s_fail_is_still_found_by_its_hash():
    assert config.config_hash(config.DEFAULTS, "pullback") == "1d9499b44b25d9ef"
```

- [ ] **Step 4:** Run both files. Expected: PASS. Change `stop.atr_mult` to 2.1 by hand; expected: all five tests FAIL; undo.
- [ ] **Step 5:** Commit `test(research): pin the pullback's ledger and settings before a third pattern`

### Task 2: The swing finder

**Files:** Create `research/patterns/swings.py`, `tests/research/patterns/test_swings.py`

**Interfaces:** Produces `Swing(pos: int, known: int, kind: int)` (frozen dataclass; `kind` +1 a high, −1 a low; `known` is the bar that confirmed it) and `find(close: np.ndarray, atr: np.ndarray, reversal: float) -> list[Swing]`, in order of `known`.

The algorithm is fixed, because the design's counts were made with it:

```
state: direction 0, hi = lo = the first bar with ATR > 0. For each later bar t with ATR > 0:
    close[t] > close[hi]: hi = t        close[t] < close[lo]: lo = t
    direction >= 0 and close[hi] - close[t] >= reversal * atr[t]:
        emit (hi, t, +1); direction = -1; hi = lo = t
    otherwise direction <= 0 and close[t] - close[lo] >= reversal * atr[t]:
        emit (lo, t, -1); direction = +1; hi = lo = t
```

- [ ] **Step 1: Failing tests** (ATR constant at 1, reversal 1.5)

```python
def test_a_low_is_known_on_the_first_close_far_enough_above_it():
    # 10 9 8 9 9.5 11 : high 10 known at bar 2, low 8 known at bar 4
    assert finds([10, 9, 8, 9, 9.5, 11]) == [(0, 2, 1), (2, 4, -1)]
def test_highs_and_lows_alternate(...)                 # random walks, 20 seeds
def test_upside_down_prices_give_the_mirror_image(...)  # close -> 200 - close, kinds negated
def test_an_unconfirmed_low_at_the_end_is_not_reported(...)
def test_no_atr_yet_or_a_flat_stock_gives_no_swing(...)  # leading NaN; ATR 0 throughout
def test_a_swing_never_changes_as_bars_are_added(...)    # find(c[:n]) is a prefix of find(c), every n
```

- [ ] **Step 2:** Run. Expected: FAIL, no module `swings`.
- [ ] **Step 3:** Implement `find`.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit `feat(research): confirmed highs and lows`

### Task 3: The falling trend

**Files:** Modify `research/patterns/trend.py`; test `test_trend.py`

**Interfaces:** Produces `trend.gate(name: str, features: pd.DataFrame, tcfg: dict) -> pd.Series` of bool. `"aligned_long"` returns the existing column. `"aligned_short"` is `above_50 == 0`, `stack_up == 0` and `rs_spy < -rs_min`. Any other name raises `ValueError`.

- [ ] **Step 1: Failing tests:** a steady faller against a flat index is `aligned_short`; a riser is not; a faller that beats a faster-falling index is not; warm-up rows are never (a NaN is not a 0); no row is both long and short; `features` still returns exactly its present columns (list them in the test); the gate is causal.
- [ ] **Step 2:** Run. Expected: FAIL, `gate` missing.
- [ ] **Step 3:** Implement `gate`.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit `feat(research): the mirror of the uptrend test`

### Task 4: The detector

**Files:** Create `research/patterns/double.py`, `tests/research/patterns/test_double.py`; modify `signals.py`, `config.py`, `config/pattern_lab.toml`, `webgui/config_schema.py`, `run.py` (import, so it registers)

**Interfaces:**
- Consumes: `swings.find`, `indicators.atr`.
- Produces:
  - `double.shapes(close, atr, kind, p) -> list[tuple[int, int, int]]`: `(first, second, known)` positions for `kind` −1 (bottom) or +1 (top); `p` is `cfg["double"]`.
  - Pattern `double_bottom`, family `reversal`, side `long`. `entry_ref` is the signal's close; `invalidation` the lower of the two closes; `measured_move` the middle peak minus that; features `apart` (sessions), `gap_pct` (second close over first, minus 1, in percent), `depth_atr` (peak minus lower low, in ATRs at the signal), `peak` (highest close between the lows).
  - `signals.register(name, family, side, turns=None)` and `signals.turns(name, frame, cfg) -> list[pd.Timestamp] | None`: the dates every low was confirmed, for `double_bottom`; `None` for the first two patterns.
  - `config.PATTERN_TABLES: dict[str, str]`, pattern to its table: `double_bottom` and `double_top` both map to `double`. `config_hash(cfg, pattern)` leaves out every pattern table but its own.
- **Not registered: `double_top`.** The simulator can only buy.

For each confirmed swing of `kind`, the first one is the **nearest earlier** swing of the same kind that satisfies all of: more than `min_apart` and at most `max_apart` sessions before; both closes within `tolerance_pct` of their average; no close from the first to the second beyond the more extreme of the two. No match, no signal.

- [ ] **Step 1: Failing tests** on hand-drawn closes with a given ATR:

```python
def test_a_clean_double_bottom_signals_on_the_confirming_close(...)  # date, entry_ref, invalidation, measured_move, every feature
@pytest.mark.parametrize("gap, found", [(22, False), (23, True), (126, True), (127, False)])
def test_how_far_apart(gap, found)
@pytest.mark.parametrize("second, found", [(100 * 1.030, True), (100 * 1.031, False)])
def test_how_near_in_price(second, found)            # 1.5% of the average is 3.04% of the lower
def test_a_lower_close_in_between_is_no_double_bottom(...)
def test_a_third_touch_signals_again_and_pairs_with_the_nearest(...)
def test_upside_down_prices_give_a_double_top(...)    # shapes() only
def test_every_confirmed_low_is_a_turn_signal_or_not(...)
def test_the_detector_and_the_turns_are_causal(...)
def test_a_double_top_cannot_be_run_yet(capsys)       # run.main(["ablation", "--pattern", "double_top"]) -> SystemExit
def test_the_double_s_settings_are_not_in_the_other_patterns_hash(cfg)
```

- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement. Add `[double]` with the four values read here, and a settings section "Double bottom" in plain words. Change `test_every_pattern_has_its_own_table` to: every registered pattern has an entry, and every entry names a table in `DEFAULTS`.
- [ ] **Step 4:** Run the package tests and `webgui/tests/test_config_schema.py`. Expected: PASS, golden files and the pinned hash included.
- [ ] **Step 5:** Commit `feat(research): the double bottom detector`

### Task 5: Who may trade, and who it is compared with

**Files:** Modify `rules.py`, `variants.py`, `run.py`, `config.py`, `config/pattern_lab.toml`, `webgui/config_schema.py`; tests `test_rules.py`, `test_variants.py`, `test_simulate.py`

**Interfaces:**
- Consumes: `trend.gate`, `signals.turns`.
- Produces:
  - `TradeRules` gains `trend: str = "aligned_long"`, `market_filter: bool = True`, `control_turned: bool = False`. `for_pattern("double_bottom", cfg)` is hold 20, no target, the normal slippage, quiet 5, `"aligned_short"`, `False`, `True`.
  - `variants.entries_for(variant, signals, trends, regime, bars, cfg, rules)`.
  - `variants.control_table(bars, trends, signals, rules, cfg, turns=None)` and `control_sets(..., cfg, rules, turns=None)`, where `turns` maps a symbol to its turn dates. With `control_turned`, a stock is eligible on a date only if it turned in the `quiet_bars` + 1 sessions ending there. Missing `turns` with `control_turned` raises.

- [ ] **Step 1: Failing tests**

```python
def test_a_double_bottom_trades_only_in_the_falling_trend_and_under_any_label(cfg)
def test_trend_only_enters_when_the_pattern_s_own_trend_begins(cfg)     # aligned_short for the double bottom
def test_a_control_must_have_turned_in_the_last_five_sessions(market)   # day 0 and 5 in, day 6 out
def test_a_stock_with_its_own_double_bottom_is_never_a_control(market)  # though it also turned
def test_the_first_two_patterns_ask_for_no_turn(cfg)
def test_a_missing_turn_list_is_an_error_not_an_empty_pool(market)
def test_a_double_bottom_and_its_control_trade_by_the_same_rules(...)   # equal hold, stop, cost
def test_the_pool_still_uses_nothing_after_the_signal_date(cfg)          # with turns
```

- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement; add `hold_bars` and `quiet_bars` to `[double]`; pass turns from `run.ablation`.
- [ ] **Step 4:** Run. Expected: PASS, golden files unchanged.
- [ ] **Step 5:** Commit `feat(research): compare a double bottom with ordinary turns`

### Task 6: The second row, the chance count and the report

**Files:** Create `research/patterns/chance.py`, `test_chance.py`; modify `double.py`, `rules.py`, `run.py`, `report.py`, `config.py`, `config/pattern_lab.toml`, `webgui/config_schema.py`; tests `test_double.py`, `test_run.py`, `test_report.py`

**Interfaces:**
- `double.after_break(entries, bars, cfg) -> list[Entry]`: each entry moved to the first close above its `pat_peak`, from the signal's own close to `break_limit` sessions later, with that close as `entry_ref`; dropped if there is none. The trend was judged on the signal's date and is not judged again.
- A `rules.secondary` value may carry `"entries"`, a function `(entries, bars, cfg) -> entries` that `run` applies and removes before calling `simulate`. Title: `after the break of the middle peak`.
- `chance.shuffled(frame, seed) -> pd.DataFrame`: whole days in random order, each keeping its own shape, change from the day before, and volume. `chance.counts(pattern, stocks, start, cfg) -> list[int]`: signals from `start` on, one total per shuffle, seed `[i, len(frame), sum(map(ord, symbol))]`.
- `[chance] shuffles = 10`. `config_hash(cfg, pattern)` leaves `chance` out, because it changes no trade.

- [ ] **Step 1: Failing tests:** a break on the signal's own close, on day 20 and on day 21 (dropped); a shuffled frame has the same multiset of daily changes and a valid high and low; counts repeat from run to run; `chance` does not change any pattern's hash; the report for a double bottom
  - is titled `# Double bottom ablation`;
  - says `similar stocks that turned up from an ordinary low in the 5 sessions to that date, with no double bottom of their own`;
  - says `The market label is not a filter for this pattern, so regime_trend repeats trend_only.`;
  - prints `Signals found: N. With each stock's days shuffled: lowest, average, highest of 10.`;
  - never says "dip" or "flag".
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement. The chance count runs for every pattern and goes into the report only, not the trial log.
- [ ] **Step 4:** Run. Expected: PASS, golden files unchanged.
- [ ] **Step 5:** Commit `feat(research): report the break of the middle and a count on shuffled days`

### Task 7: Is it fair, documents, and the review

**Files:** Modify `tests/research/patterns/test_no_edge.py`, `trade-analyzer/CLAUDE.md`, `docs/CHANGELOG.md`, the design's status line

- [ ] **Step 1:** Add `double_bottom` to the no-edge test, through `one_market` with its rules and turns. If too few markets give matched trades, use more stocks or days, never looser rules. Expected: PASS on the same three limits.
- [ ] **Step 2:** Break it on purpose and undo each: the control held 5 sessions; the control not required to have turned. Record which tests fail. Expected: at least one for each.
- [ ] **Step 3:** In a scratch script, 300 made-up markets: report how often the double bottom beats its control and the mean gap with its standard error. Expected: no lean beyond 3 standard errors and at most about 8%. A worse figure stops the build for a ruling.
- [ ] **Step 4:** Count on the real snapshot, outcomes untouched. Expected: 2,392 signals; 491 in the falling trend on 307 dates; 307 with at least 5 controls on 173 dates. A mismatch is a bug in the code or in the design's count, and is settled before any trial.
- [ ] **Step 5:** Update the documents: built, not yet run on real data. Run the suites: `trade-analyzer` tests, root `tests`, `shared/tests`, `webgui/tests/test_config_schema.py`. Expected: all pass.
- [ ] **Step 6:** Commit, then one fresh review of the whole branch against the design, this plan and the Review Focus list. Fix what matters, tests first.

## After the build, on the operator's word

1. Merge, push, promote.
2. On the server, in a scratch folder: rerun the bull flag and the pullback on the saved snapshot. Both must match trials 1 and 2 byte for byte.
3. Trial 3: `run.py ablation --pattern double_bottom --window recent --snapshot <trial 1's file>`, then an independent replay of every trade.
4. Decide on step 2, the double top.
