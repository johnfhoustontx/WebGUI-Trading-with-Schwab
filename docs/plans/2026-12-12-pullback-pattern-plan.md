# Pullback Pattern Test Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Test whether buying a short dip in an uptrend beats buying a similar stock that did not dip, with five older years kept sealed until the first run passes.

**Architecture:** The existing pipeline in `trade-analyzer/research/patterns/` stays. What was fixed for the bull flag (how long to hold, whether there is a target, what an entry costs, how long a stock stays out of the control) becomes a small per-pattern record, `TradeRules`. A second detector, a second data window and a gate on that window are added around it.

**Tech Stack:** Python, numpy, pandas, pytest. No new dependency.

**Spec:** [2026-12-12-pullback-pattern-design.md](2026-12-12-pullback-pattern-design.md)

## Global Constraints

- Run by hand only. No service or page imports the package, and it imports nothing from `services` or `webgui`. No orders, no change to Trade Ideas.
- Values, verbatim: `rsi_period` 2, `rsi_max` 10, `hold_bars` 5, `quiet_bars` 5, `exit_ma` 5, `exit_ma_limit` 10, `entry_slippage_bps` 5; sealed window 2016-12-12 to 2021-12-11.
- Trial 1's bull flag ledgers must not change by a digit.
- No layer reads a bar after its own date; `causal.assert_causal` proves it for each new one.
- Every tunable is in `config/pattern_lab.toml`, mirrored in `config.DEFAULTS` and described in `webgui/config_schema.py`.
- **No result of the pullback on real data is computed while building.** Counting signals is allowed.
- `trials.jsonl` is append-only. Trial 1's files on the server stay where they are.
- `$PY` is `/d/WebGUI Trading with Schwab/.venv/Scripts/python.exe`. Tests run from `trade-analyzer/` as `$PY -m pytest tests/research/patterns -q`.

## Review Focus

1. A stock still held when it dips again: the second signal is skipped as `already_open`, and the stock is still kept out of the control. (Tasks 3, 4)
2. A dip that gaps below the planned stop on a later open: sold at that open, not at the stop. (Task 2)
3. A flat stock, with no gain and no loss in the RSI window: no reading and no signal. (Task 3)
4. An ordinary run after the sealed file exists: it must still pick the recent snapshot. (Task 5)
5. A sealed run that crashes before its report: it is not logged, so it can be run again. (Task 6)

## Files

| File | Responsibility |
|---|---|
| `research/patterns/rules.py` (new) | `TradeRules`, one per pattern, and each pattern's secondary rows |
| `research/patterns/pullback.py` (new) | The detector |
| `research/patterns/seal.py` (new) | Whether the sealed window may be opened |
| `research/patterns/{indicators,simulate,variants,bars,run,report,config}.py` | Extended |
| `tests/research/patterns/golden/` (new) | The bull flag's ledger and controls on made-up data, from before the change |

---

### Task 1: Pin the bull flag before touching anything

**Files:**
- Create: `tests/research/patterns/test_golden.py`, `tests/research/patterns/golden/ledger-all_three.csv`, `tests/research/patterns/golden/controls.csv`

**Interfaces:**
- Consumes: `run.main`, and `frames()`, `UNI`, `TODAY` and the `out` and `loose` fixtures of `test_run.py`.
- Produces: `test_golden.py`, which later tasks must keep green without regenerating its files.

- [ ] **Step 1: Write the test.** `test_the_bull_flag_is_what_it_was_before_the_second_pattern(out)` reads each of the two files from `out` and from `golden/`, asserts equal length (above 0) and columns, and compares with `pd.testing.assert_frame_equal(got, want, check_exact=False, rtol=1e-9)`. A tolerance, not a hash, because the last digit of `exp` differs between Windows and Linux.
- [ ] **Step 2: Run it.** Expected: FAIL, the golden files do not exist.
- [ ] **Step 3: Generate the two files** from the unchanged code with the same fixture, and run again. Expected: PASS.
- [ ] **Step 4: Prove it can fail.** Set `stop.atr_mult` to 2.1 in the `loose` fixture and run. Expected: FAIL. Undo it.
- [ ] **Step 5: Commit** — `test(research): pin the bull flag's ledger before a second pattern`

---

### Task 2: Per-pattern trade rules

**Files:**
- Create: `research/patterns/rules.py`, `tests/research/patterns/test_rules.py`
- Modify: `research/patterns/simulate.py`, `variants.py`, `run.py`, `config.py`, `config/pattern_lab.toml`, `webgui/config_schema.py`
- Test: `tests/research/patterns/test_simulate.py`, `test_variants.py`

**Interfaces:**
- Produces:

```python
@dataclass(frozen=True)
class TradeRules:
    hold_bars: int | None          # None: time_limit_bars, by the regime at entry
    target: bool                   # False: no profit target
    entry_slippage_bps: float      # an entry with a pattern; a plain entry pays costs.slippage_bps
    quiet_bars: int                # bars after a signal in which the stock is no control
    exit_ma: int | None = None     # leave at the first close above this average

def for_pattern(name: str, cfg: dict) -> TradeRules
def secondary(name: str, cfg: dict) -> dict[str, dict]     # row title -> keyword arguments for simulate
```

- `simulate(entries, bars, trend_by_symbol, regime, index_frame, cfg, *, rules, stop_mode=None, target_mode=None, one_per_symbol=True)`; `rules` is required.
- `control_table(bars, trend_by_symbol, signals_by_symbol, rules)` and `control_sets(ledger, bars, trend_by_symbol, regime, signals_by_symbol, index_frame, cfg, rules)`.

- [ ] **Step 1: Add the config.** `[pullback]` with the seven values above, in `pattern_lab.toml` (one comment each) and `config.DEFAULTS`. In `config_schema.py` a section "Pullback", described as "A sharp dip of a few days in a stock that is in an uptrend.", with whole-word labels and no unexplained acronym; RSI is written "Relative strength index (RSI)".
- [ ] **Step 2: Write the failing tests.** In `test_rules.py`:

```python
def test_the_bull_flag_keeps_its_rules(cfg):
    assert rules.for_pattern("bull_flag", cfg) == rules.TradeRules(
        hold_bars=None, target=True, entry_slippage_bps=15.0, quiet_bars=10)
    assert rules.secondary("bull_flag", cfg) == {
        "pattern stop": {"stop_mode": "pattern"},
        "measured move": {"target_mode": "measured_move"}}

def test_the_pullback_is_held_five_sessions_at_plain_cost(cfg):
    plain = rules.for_pattern("pullback", cfg)
    assert plain == rules.TradeRules(hold_bars=5, target=False,
                                     entry_slippage_bps=5.0, quiet_bars=5)
    assert plain.entry_slippage_bps == cfg["costs"]["slippage_bps"]
    assert rules.secondary("pullback", cfg) == {"first close above the 5-day average": {
        "rules": replace(plain, hold_bars=10, exit_ma=5)}}
```

  In `test_simulate.py`, give the `run` helper `rules=None`, meaning the bull flag's, and add, with ATR 2 (so fill 100.05, stop 96.05, risk 4) and `HOLD5 = TradeRules(5, False, 5.0, 5)`:

```python
def test_a_fixed_hold_sells_at_the_fifth_close(cfg):
    t = one(tape([FLAT] * 9), cfg, rules=HOLD5)
    assert (t["exit_reason"], t["bars_held"]) == ("time", 5)
    assert t["r_net"] == pytest.approx((99.95 - 100.05) / 4)
    assert t["target_mode"] == "none" and np.isnan(t["target"])

def test_without_a_target_a_high_price_sells_nothing(cfg):
    spike = (100.0, 500.0, 99.0, 100.0)
    assert one(tape([FLAT, FLAT, spike] + [FLAT] * 6), cfg, rules=HOLD5)["bars_held"] == 5

def test_the_stop_still_works_and_a_gap_through_it_fills_at_the_open(cfg):
    assert one(tape([FLAT, FLAT, (99.0, 99.5, 95.0, 98.0)] + [FLAT] * 6), cfg,
               rules=HOLD5)["exit_price"] == pytest.approx(96.05 * 0.9995)
    assert one(tape([FLAT, FLAT, (90.0, 91.0, 89.0, 90.0)] + [FLAT] * 6), cfg,
               rules=HOLD5)["exit_price"] == pytest.approx(90.0 * 0.9995)

def test_the_average_exit_leaves_at_the_first_close_above_it(cfg):
    f = tape([(c, c + 1, c - 1, c) for c in (100.0, 98.0, 97.0, 99.0, 99.0, 99.0)])
    t = one(f, cfg, rules=TradeRules(10, False, 5.0, 5, exit_ma=2))
    assert (t["exit_reason"], t["bars_held"]) == ("average", 3)     # 99 against a mean of 98
    assert t["exit_price"] == pytest.approx(99.0 * 0.9995)
```

  In `test_variants.py`, `test_control_trades_are_held_like_the_pattern`: `control_sets` with `HOLD5` leaves no control trade with `bars_held` above 5 and gives at least one of exactly 5. Parametrize the cooldown test over `quiet_bars` 10 and 5, the first bar back in the pool being `quiet_bars + 1` after the signal.
- [ ] **Step 3: Run.** Expected: FAIL, no module `rules`.
- [ ] **Step 4: Implement.** In `_walk`, the average is checked at a close, after the stop and the target and before the time limit; a close equal to the average is not above it. `target` is NaN with no target, which no high can reach. `run.ablation` takes its secondary rows from `rules.secondary` in place of `SECONDARY`.
- [ ] **Step 5: Run the package's tests.** Expected: PASS, `test_golden.py` included and its files unchanged (`git status` shows none).
- [ ] **Step 6: Run** `cd webgui && $PY -m pytest tests/test_config_schema.py -q`. Expected: PASS.
- [ ] **Step 7: Commit** — `refactor(research): give each pattern its own trade rules`

---

### Task 3: RSI and the pullback detector

**Files:**
- Create: `research/patterns/pullback.py`, `tests/research/patterns/test_pullback.py`
- Modify: `research/patterns/indicators.py`
- Test: `tests/research/patterns/test_indicators.py`

**Interfaces:**
- Produces: `indicators.rsi(close: pd.Series, n: int) -> pd.Series`; the pattern `"pullback"`, registered with `family="reversal"`, `side="long"`.
- Each signal has `entry_ref` the close, `invalidation` the signal bar's low, `measured_move` None, and features `rsi`, `fall_atr` and `down_closes`.

- [ ] **Step 1: Write the failing tests.** The RSI, worked by hand with Wilder's seed (the plain mean of the first `n` changes):

```python
def test_rsi_by_hand():
    got = ind.rsi(pd.Series([10.0, 11.0, 10.5, 10.0]), 2)
    assert got[:2].isna().all()
    assert got[2] == pytest.approx(66.6667, abs=1e-4)
    assert got[3] == pytest.approx(40.0)

def test_rsi_has_no_reading_when_nothing_moved():
    assert ind.rsi(pd.Series([10.0] * 6), 2).isna().all()

def test_rsi_is_100_with_only_gains_and_0_with_only_losses():
    assert ind.rsi(pd.Series([1.0, 2.0, 3.0, 4.0]), 2)[3] == 100.0
    assert ind.rsi(pd.Series([4.0, 3.0, 2.0, 1.0]), 2)[3] == 0.0
```

  The detector:
  - `test_a_signal_is_the_first_close_below_ten`: on `bars_frame(700, seed=3, vol=0.02)`, the signal dates equal the dates where `rsi < 10` and the day before's `rsi >= 10`, computed in the test from `ind.rsi`, and there are more than 20.
  - `test_staying_below_ten_is_one_signal`: a rising tape, then four falling closes, gives one signal, on the first close below 10.
  - `test_a_flat_stock_gives_no_signal`.
  - `test_every_fresh_dip_is_reported_even_soon_after_the_last`: two dips three bars apart give two signals.
  - `test_features_by_hand`: for one signal, `down_closes` is the run of falling closes ending that day, and `fall_atr` is (highest high of the last 10 bars, that day included, less the close) over that day's ATR of `trend.atr_period`.
  - `test_the_detector_is_causal`: `assert_causal` on `signals_frame(detect(...))`, the way `test_bull_flag.py` does it.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement both.** A signal needs a reading on both days.
- [ ] **Step 4: Run the package's tests.** Expected: PASS.
- [ ] **Step 5: Commit** — `feat(research): the pullback detector`

---

### Task 4: The control is fair for a dip

**Files:**
- Modify: `tests/research/patterns/test_no_edge.py`, `tests/research/patterns/test_variants.py`

**Interfaces:**
- Consumes: `rules.for_pattern`, the `"pullback"` pattern.
- Produces: `one_market(seed, stocks, days, cfg, pattern="bull_flag")`.

- [ ] **Step 1: Write the tests.**
  - Parametrize the no-edge test over both patterns. The pullback uses the shipped signal values, and both need `len(runs) >= 20`. The same three assertions hold for each.
  - `test_a_dipping_stock_is_never_a_control`: on eight `bars_frame` walks with real pullback signals, no stock in any pool had a signal that day or in the five sessions before it, and at least one stock was left out for that reason.
  - `test_a_second_dip_while_held_is_skipped_but_still_bars_the_stock`: signals at bars 20 and 22 give one trade and one `already_open`, and the stock is out of the pool on bar 27 and back on bar 28.
- [ ] **Step 2: Run.** Expected: PASS if Tasks 2 and 3 are right. A failure of the no-edge test is a real finding: stop and diagnose it, never widen the tolerance.
- [ ] **Step 3: Prove each can fail.** (a) Make the control leave at the 5-day average while the pattern holds five sessions; (b) set the pullback's `quiet_bars` to 0. Record which tests fail. If (a) does not fail the no-edge test, `test_control_trades_are_held_like_the_pattern` must. Undo both.
- [ ] **Step 4: Commit** — `test(research): the pullback does not beat its control when there is no edge`

---

### Task 5: The sealed data window

**Files:**
- Modify: `research/patterns/bars.py`, `config.py`, `config/pattern_lab.toml`, `webgui/config_schema.py`
- Test: `tests/research/patterns/test_bars.py`

**Interfaces:**
- Produces: `build_snapshot(source, symbols, cfg, today, window="recent")`; `meta["window"]`, and `meta["trade_end"]` (None for recent); `latest_snapshot(directory, window="recent")`.
- Config `[sealed] start = "2016-12-12"`, `end = "2021-12-11"`.

- [ ] **Step 1: Write the failing tests.**
  - `test_the_sealed_window_holds_nothing_after_its_end`: on a long made-up stock from 2014 to 2026, the last bar is on or before 2021-12-11, `trade_start` is 2016-12-12, and exactly 300 bars come before it.
  - `test_the_sealed_window_asks_for_enough_years`: fetched on 2026-12-12 the source is asked for 12 years, which Schwab's list turns into 15.
  - `test_an_ordinary_run_never_picks_the_sealed_file`: with a newer sealed file beside an older recent one, `latest_snapshot(dir)` gives the recent file and `latest_snapshot(dir, "sealed")` the other.
  - `test_a_snapshot_from_trial_1_is_a_recent_one`: a file named `bars-<key>-2026-12-12.pkl` whose meta has no `window` is found by `latest_snapshot(dir)`.
  - The two windows give different snapshot keys.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** Recent files keep their name, `bars-<key>-<date>.pkl`; sealed ones are `bars-sealed-<key>-<date>.pkl`. Years asked for are the whole years from the window's start to `today`, rounded up, plus the warm-up's, so a recent fetch still asks for 7.
- [ ] **Step 4: Run the package's tests and the settings test.** Expected: PASS.
- [ ] **Step 5: Commit** — `feat(research): an older data window that stays apart from the recent one`

---

### Task 6: The gate, the command line and the report

**Files:**
- Create: `research/patterns/seal.py`, `tests/research/patterns/test_seal.py`
- Modify: `research/patterns/run.py`, `report.py`
- Test: `tests/research/patterns/test_run.py`, `test_report.py`

**Interfaces:**
- Produces: `seal.refusal(log_path, pattern: str, config_hash: str) -> str | None`, the reason in plain words, or None when the sealed window may be opened.
- Commands: `fetch [--window recent|sealed] [--pattern NAME]`; `ablation [--pattern NAME] [--window recent|sealed] [--snapshot PATH]`. The defaults are `bull_flag` and `recent`.
- Each trial record gains `"pattern"` and `"window"`. A record without them, like trial 1's, is read as `bull_flag`, `recent`.

- [ ] **Step 1: Write the failing gate tests**, each on a hand-written `trials.jsonl`:

| Log holds, for this pattern | Refused |
|---|---|
| Nothing | yes |
| A recent fail with these settings | yes |
| A recent pass with other settings | yes |
| A recent pass by another pattern | yes |
| A recent fail and then a recent pass, same settings | yes: a refetch must not turn a no into a yes |
| A recent pass with these settings | **no** |
| That pass, and a sealed run of this pattern with any settings | yes: it opens once |

- [ ] **Step 2: Write the failing command tests.**
  - `test_each_run_writes_its_own_folder`: a bull flag run then a pullback run give `trial-001-bull_flag-recent/` and `trial-002-pullback-recent/`, each with the report, four ledgers and the controls, and the first folder is unchanged by the second run. `trials.jsonl` stays at the top.
  - `test_sealed_fetch_and_run_are_refused_without_a_pass`: both return 1 and print the reason, the fake source is never asked for anything, and no trial is logged.
  - `test_a_sealed_run_that_fails_partway_is_not_logged`: with `report.render_report` made to raise, the log is unchanged and the gate still says yes.
  - `test_a_snapshot_of_the_wrong_window_is_refused`.
  - `test_the_pullback_run_ends_to_end`: `pattern_only` and `all_three` have trades, no trade in any ledger has `bars_held` above 5, and the report holds the "first close above the 5-day average" row.
- [ ] **Step 3: Write the failing report tests.** The title and every sentence use the pattern's words ("bull flag", "pullback"). The headline is one of:

| Window, verdict | Headline |
|---|---|
| recent, fail | No measured edge for the pullback. |
| recent, pass | The pullback passed on the recent years. Not confirmed until the sealed years are run. |
| sealed, fail | Not confirmed: the pullback failed on the sealed years. |
| sealed, pass | Edge measured for the pullback on both windows, as an upper bound. |

  On Schwab data a pullback report also says: "A dip that never recovered is the kind of stock most likely to be missing, and the control shares only part of that bias."
- [ ] **Step 4: Run.** Expected: FAIL.
- [ ] **Step 5: Implement.** `ablation` appends the trial record last, as now. Update the existing tests' paths and wording, and `test_golden.py`'s path to the new folder; the golden files themselves do not change.
- [ ] **Step 6: Run the package's tests.** Expected: PASS.
- [ ] **Step 7: Commit** — `feat(research): run a pattern by name, and seal the older years until it passes`

---

### Task 7: Documents, full check and review

**Files:**
- Modify: `trade-analyzer/CLAUDE.md` (the pipeline section: both patterns, the sealed rule, the commands), `docs/CHANGELOG.md`, the design's status line

- [ ] **Step 1: Update the documents.** The rule to keep in `CLAUDE.md`: the sealed window opens once, after a pass; never fetch or read it any other way.
- [ ] **Step 2: Run the suites:** trade-analyzer `tests`, root `tests`, `shared/tests`, webgui `tests/test_config_schema.py`. Expected: no failure.
- [ ] **Step 3: Fresh review** of the whole branch against the design, with the Review Focus list. Fix Critical and Important findings test-first.
- [ ] **Step 4: Commit** — `docs(research): the pullback test`

---

## After the build (the operator's steps)

1. Merge and push, then promote, on the operator's word.
2. On the server, run the bull flag again on trial 1's snapshot **into a scratch folder** (call `run.main` with `out_dir`) and compare its four ledger hashes with trial 1's report. They must be identical. No trial is logged.
3. Count the pullback's signals in the `all_three` gate on that snapshot. Expected: 1,327, the figure in the design, which was counted with separate code.
4. Only then run trial 2: `run.py ablation --pattern pullback --window recent --snapshot <trial 1's file>`.
5. The sealed window only if trial 2 passes all four checks.
