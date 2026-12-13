# Pattern Pairs as Plug-ins Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A chart pattern becomes two new files and no edits, and each gives a bullish half and a bearish half that is sold short.

**Architecture:** `pairs.py` holds what a plug-in may say and finds every file in `plugins/`. A bearish half runs the same `find` on the 1/price chart. The simulator sells short by working on negated prices, so one set of rules serves both sides. Settings sit in `config/patterns/`, one file per pair, with the words the Settings page shows.

**Tech Stack:** Python, numpy, pandas, pytest, TOML. No new dependency.

**Spec:** [2026-12-12-pattern-pairs-plugins-design.md](2026-12-12-pattern-pairs-plugins-design.md), approved 2026-12-12.

## Global Constraints

- Research only: run by hand, no orders, nothing in Trade Ideas, no import from `services` or `webgui`, and neither imports the package.
- **Trades of trials 1 to 3 do not change by a byte, columns included.** Golden files are never regenerated. No column is added to `trend.features` or to the ledger.
- **Hashes stay:** bull flag `6d2f2b290217a020`, pullback `1d9499b44b25d9ef`, double bottom `5e44c83ea677fd5d`. No key is added to a shared or existing pattern table. `[short]` is hashed for bearish halves only; `[chance]` for none.
- A plug-in cannot set the verdict, the control, the stop or the costs.
- No layer reads a bar after its own date.
- **No result of a new half on real data while building.** Counting signals is allowed.
- Triangle values, verbatim: `swing_atr` 1.5, `tolerance_pct` 1.5, `min_bars` 15, `max_bars` 126, `break_limit` 20, `hold_bars` 20, `quiet_bars` 5.
- Every tunable is in TOML and on the Settings page.
- Tests: from `trade-analyzer`, `$PY -m pytest tests/research/patterns -q`, with `$PY` = `"D:\WebGUI Trading with Schwab\.venv\Scripts\python.exe"`. Never edit while a suite runs.

## Review Focus

- **An operator's saved change to a pattern setting:** it must not dirty the prod checkout (which blocks a promote) and must be in the backup. (Task 3)
- **A plug-in with a mistake** (no `PAIR`, no settings file, a name already used): the command line names the file; the Settings page still opens. (Tasks 2, 3)
- **A short that opens above its stop, or gaps down past the entry limit:** skipped, like its mirror. A gap up through the stop fills at that open and loses more than 1 R. (Task 4)
- **Figures from the upside-down chart reaching real prices:** entry, stop and target are always real prices. (Task 5)
- **A bearish report that still speaks of buying:** "turned up", "upper bound" and the survivor note must all be right for a short. (Task 6)

## File map

| File | Role |
|---|---|
| `research/patterns/pairs.py` (new) | `Pair`, `Rules`, `Other`, `Example`, `Shape`, `Chart`, `Half`, `halves()` |
| `research/patterns/draw.py` (new) | small drawn charts for examples |
| `research/patterns/plugins/{bull_flag,pullback,double,triangle}.py` | one pair each; the first three move here |
| `config/patterns/{bull_flag,pullback,double,triangle}.toml` | one table named like the file, plus `[about]` |
| `signals.py`, `rules.py`, `config.py`, `simulate.py`, `variants.py`, `report.py`, `run.py` | changed |
| `webgui/pattern_catalogue.py` (new), `config_schema.py`, `config_store.py`, `pages/config_editor.py` | Settings reads the folder |
| `tests/research/patterns/test_plugins.py` (new) | the shared tests |
| `docs/reference/pattern-plugins.md` (new) | the guide |

Names: a plug-in's file, its settings file and its settings table share one name (`double.py`, `double.toml`, `[double]`).

---

### Task 1: Pin the double bottom before anything moves

**Files:** Modify `tests/research/patterns/test_golden.py`, `test_config.py`; create `golden/double_bottom/ledger-all_three.csv`, `controls.csv`

- [ ] **Step 1:** Add `"double_bottom": ("trial-001-double_bottom-recent", GOLDEN / "double_bottom")` to `FOLDERS`, with the fixture setting `loose["double"]["tolerance_pct"] = 8.0` for that pattern only. Write both files once, from unchanged code. If six stocks leave `n <= 5`, use twelve made-up stocks for this pattern only; the other two patterns' input must not move.
- [ ] **Step 2:** Add a test of all three hashes in Global Constraints. Run both files. Expected: PASS.
- [ ] **Step 3:** Set `stop.atr_mult` to 2.1 by hand. Expected: every golden and hash test FAILS. Undo.
- [ ] **Step 4:** Commit `test(research): pin the double bottom before patterns become plug-ins`

### Task 2: Pairs, and the three patterns moved in

**Files:** Create `pairs.py`, `draw.py`, `plugins/__init__.py`, `plugins/bull_flag.py`, `plugins/pullback.py`, `plugins/double.py`, `config/patterns/{bull_flag,pullback,double}.toml`, `tests/research/patterns/test_pairs.py`; delete the three old modules; modify `signals.py`, `rules.py`, `config.py`, `run.py`, `config/pattern_lab.toml`, `repo_paths.py` (`PATTERN_SETTINGS_DIR`)

**Interfaces, produced:**

```python
@dataclass(frozen=True)
class Shape:                     # what find returns, bullish way up
    at: int                      # bar whose close completes it
    stop: float                  # price that proves it wrong
    move: float | None = None    # its own target distance
    features: dict = field(default_factory=dict)

class Chart:                     # what find is given
    frame; dates; open; high; low; close; volume; atr       # arrays, except frame and dates
    def swings(self, reversal) -> list[Swing]

@dataclass(frozen=True)
class Rules:                     # strings name a key of the pair's own settings
    trend: str = "with"          # "with" | "against"
    hold: str | None = "hold_bars"       # None: time limit by market label, and a 2 R target
    entry: str = "plain"         # "plain" | "breakout"
    quiet: str = "quiet_bars"
    market_filter: bool = True

@dataclass(frozen=True)
class Other:                     # a reported row the verdict does not read
    title: str                   # may use {setting}
    stop: str | None = None      # "pattern"
    target: str | None = None    # "height"
    hold: str | None = None
    exit_ma: str | None = None
    above: str | None = None     # a feature: wait for a close above it ...
    wait: str | None = None      # ... this many sessions

@dataclass(frozen=True)
class Example:
    words: str
    points: tuple                # ((bar, close), ...), joined by straight lines
    volume: tuple = ()           # ((bar, volume), ...), 1,000,000 elsewhere
    at: int | None = None        # bar of the signal; None in not_found

@dataclass(frozen=True)
class Pair:
    bullish: str; bearish: str; family: str
    find: Callable               # (chart, settings) -> list[Shape]
    rules: Rules; found: tuple; not_found: tuple
    ordinary: Callable | None = None     # (chart, settings) -> list[int], bars
    ordinary_words: tuple = ()   # ("turned up from an ordinary low", "turned down from ...")
    other: tuple = ()
    note: str = ""               # printed in the bullish half's report
    loosened: dict = field(default_factory=dict)   # settings for made-up test markets

@dataclass(frozen=True)
class Half:  name: str; side: int; table: str; pair: Pair    # side +1 bullish, -1 bearish

def halves() -> dict[str, Half]          # cached, sorted by name
```

`signals.detect(name, symbol, frame, cfg)` and `signals.turns(name, frame, cfg)` keep their signatures. `TradeRules` keeps its fields. Ruled here, not by a plug-in: giving `ordinary` sets `control_turned` and `draw_the_trade`.

- [ ] **Step 1: Failing tests** in `test_pairs.py`:
  - `halves()` finds a plug-in from a temp folder added with `monkeypatch` to `plugins.__path__`, with no other edit.
  - each mistake raises `ValueError` naming the file: no `PAIR`; no settings file; settings table not named like the file; a half name used twice; a `Rules` or `Other` string that is no key of the settings.
  - `config.load()["double"]` equals today's table, and holds no `about`.
  - `for_pattern` and `secondary` return exactly what `test_rules.py` pins today for all three.
- [ ] **Step 2:** Run. Expected: FAIL, no module `pairs`.
- [ ] **Step 3:** Write `pairs.py` and `draw.py`. `draw.frame(example)` gives a 1% day range and business-day dates. A missing or unreadable settings file raises: a study must not run on values nobody chose.
- [ ] **Step 4:** Move the detectors, changing only where arrays come from. `double.shapes` drops its `kind` argument. `after_break` becomes one general function in `rules.py` behind `Other(above="peak", wait="break_limit")`. The bull flag's `quiet` is `"cooldown_bars"`.
- [ ] **Step 5:** `config.load()` adds each pair's table to the shared settings under the name it has today, so hashes stay. `config_hash(cfg, pattern)` leaves out every other pair's table, `[chance]`, and `[short]` for a bullish half. `DEFAULTS` mirrors `pattern_lab.toml` only; test fixtures copy `config.load()`.
- [ ] **Step 6:** Register only bullish halves for now: `halves()` skips a bearish one until Task 5.
- [ ] **Step 7:** Extend `test_every_setting_is_read_by_the_code` and the no-`services`-import test to `plugins/`, checking each pair's keys against its own file.
- [ ] **Step 8:** Run the suite. Expected: PASS, golden and hash tests untouched. Commit `refactor(research): make each pattern a plug-in with its own settings file`

### Task 3: The Settings page reads the folder

**Files:** Create `webgui/pattern_catalogue.py`, `webgui/tests/test_pattern_catalogue.py`; modify `config_schema.py`, `config_store.py`, `pages/config_editor.py`, `webgui/tests/test_config_schema.py`, `.gitignore`, `tools/backup_local.py`

The settings file carries its own words:

```toml
[double]
swing_atr = 1.5

[about]
title = "Double bottom and top"
summary = "A stock that turns twice from about the same price."

[about.swing_atr]
label = "A low counts once price rises by"
help = ""
kind = "float"
unit = "ATR"
min = 0.5
max = 5
step = 0.1
```

**Interfaces, produced:** `pattern_catalogue.files(folder, ConfigFile, Section, Field) -> tuple`, with `name="patterns/double.toml"`. Classes are passed in so the two modules do not import each other.

- [ ] **Step 1: Failing tests:**
  - the existing round-trip, coverage and label tests run over the pattern files too.
  - every label, help text, range and unit is word for word what `_PATTERN_LAB` says today.
  - a file that cannot be read, or a setting with no `[about]` entry, is logged and left out; every other file still shows.
  - `store.load("patterns/double.toml")` has no `about`, and a save writes only `config/patterns/local/double.toml`.
  - `git check-ignore config/patterns/local/double.toml` succeeds, and the backup's file list includes that folder.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement. Move the three sections' words out of `_PATTERN_LAB`. The navigation gets a third group, "Chart patterns", between Settings and System. Add `config/patterns/local/` to `.gitignore` and the backup.
- [ ] **Step 4:** Run the webgui config tests and `tools/tests/test_backup_local.py`. Expected: PASS. Open Settings → Configuration in `tools/ui_harness.py`; check that a pattern's settings show and that a change saves and resets. Stop the harness.
- [ ] **Step 5:** Commit `feat(settings): show each chart pattern's settings from its own file`

### Task 4: Selling short

**Files:** Modify `rules.py`, `simulate.py`, `variants.py`; test `test_simulate.py`, `test_variants.py`

**Interfaces, produced:** `TradeRules.side: int = 1`, `TradeRules.control_slippage_bps: float | None = None` (None: the plain slippage). `for_pattern` sets it to the pattern's own entry slippage when the pair gives `ordinary`, because both sides then enter on the same kind of event; a plug-in cannot set it.

The method is fixed: for a short, `_Stock` holds negated prices, with high and low swapped (`high = -low`, `low = -high`), and `entry_ref` and `invalidation` are negated. Every comparison in `_walk` and `_trade` then holds as it stands. Percent steps become `fill = opened * (1 + side * bps / 10000)` and `out = raw * (1 - side * bps / 10000)`; returns become `side * (out / fill - 1)`, the index's too. Prices are turned back when the row is written.

- [ ] **Step 1: Failing tests.** Flat open 100, ATR 2, slippage 5 bps, short:

```python
def test_a_short_by_hand(cfg):                 # held 3 sessions, last close 95
    t = one(tape_falling_to_95, cfg, rules=SHORT, index=index_50_to_51)
    assert t["entry_price"] == approx(99.95) and t["stop"] == approx(103.95)
    assert t["exit_price"] == approx(95.0475) and t["exit_reason"] == "time"
    assert t["r_net"] == approx(1.225625) and t["r_gross"] == approx(1.25)
    assert t["ret"] == approx(0.0490495248)
    assert t["index_ret"] == approx(-0.02) and t["excess_ret"] == approx(0.0690495248)
```

  and: a high of 104 stops it at 103.95; an open of 108 after entry fills at 108 and `r_net < -2`; an entry open above a pattern stop is skipped as `open_above_stop`; an open more than 1 ATR below the signal's close is `gap_too_large`; a bar touching stop and target is a stop; a target fills below the entry; the average exit leaves on the first close below it; a tightened stop only comes down; commission is charged on both sides.
- [ ] **Step 2: A mirror test:** the same random tape, long on real prices and short on prices reflected about 100 (`200 - price`) at zero cost and 2 ATR, gives equal `r_gross` and equal exit dates for 200 entries.
- [ ] **Step 3: Control tests:** control trades use the pattern's side; with `control_slippage_bps=15` they pay 15 bps; the bull flag's control still pays 5 and the double bottom's pays what it paid.
- [ ] **Step 4:** Run. Expected: FAIL. Implement. Run the suite. Expected: PASS, golden files untouched.
- [ ] **Step 5:** Commit `feat(research): sell short in the simulator`

### Task 5: The bearish half

**Files:** Modify `pairs.py`, `signals.py`, `rules.py`, `variants.py`, `config.py`, `config/pattern_lab.toml`, `webgui/config_schema.py`; test `test_pairs.py`, `test_variants.py`, `test_config.py`

**Interfaces, produced:** `pairs.turn_over(frame) -> frame` (`k = first close squared`; open and close `k / price`, high `k / low`, low `k / high`, volume unchanged); `[short] allowed = ["range", "trend_down"]`.

- [ ] **Step 1: Failing tests:**
  - turning over twice gives the frame back (relative tolerance 1e-12); high stays the highest price of each bar; cutting later bars changes no earlier one.
  - a bearish signal's `entry_ref` is the real close; its `invalidation` is above it; `measured_move` equals the real distance to the target, `close - k / (turned_close + move)`.
  - trends: bear flag, rally and bearish triangle in `aligned_short`; double top in `aligned_long`.
  - labels: bear flag and rally trade under `range` and `trend_down`, not under the two rising labels; double top under any.
  - the `Other(above=...)` row for a bearish half waits for a close **below** the real line, and its `entry_ref` is the real close that day.
  - changing `[short]` moves the hash of every bearish half and of no bullish one; the three pinned hashes hold.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement. Features stay bullish way up, as the upside-down chart gives them; the docstring says so. `[short]` goes in `DEFAULTS` and `_PATTERN_LAB`. Remove the skip from Task 2 Step 6 and the old test that a double top is refused.
- [ ] **Step 4:** Run the suite. Expected: PASS. Commit `feat(research): give every pattern its bearish half`

### Task 6: The report speaks for both sides

**Files:** Modify `report.py`, `run.py`, `config/pattern_lab.toml`, `config.py`, `webgui/config_schema.py`; test `test_report.py`, `test_run.py`

**Interfaces, produced:** `[chance] lucky_pass_pct = 8.0`; `report.tests_so_far(path) -> int`, the different pattern-and-settings pairs run on the recent years.

- [ ] **Step 1: Failing tests:** a bearish report
  - says the trades are sold short and measured against shorting the index;
  - says the borrowing fee and dividends owed are not charged, so the profit is overstated, and that missing failed companies work the other way; it does not say "upper bound";
  - uses `ordinary_words[1]`;
  - on a sealed pass ends "with borrowing costs left out".

  Every report says: "Counting this one, N different tests have been run on the recent years. Luck alone would be expected to pass about X of them, so a pass counts only if the sealed years agree." (N x 8%, one decimal.) A rerun on the same settings does not raise N. The bullish reports' other words are as they are.
- [ ] **Step 2:** Run. Expected: FAIL. Implement. Run. Expected: PASS.
- [ ] **Step 3:** Commit `feat(research): report a short for what it is, and how many passes luck would give`

### Task 7: The shared tests

**Files:** Create `tests/research/patterns/test_plugins.py`; modify `test_no_edge.py`; move the examples in the old detector tests that fit into each plug-in's `found` and `not_found`

Each test below runs on every half from `pairs.halves()`. A bearish half gets each drawn chart turned over.

- [ ] **Step 1:** Write:
  - every `found` example signals on its `at` bar, and every `not_found` gives nothing; at least one of the first and two of the second.
  - causal, for signals and ordinary events, on made-up stocks with `loosened` settings; at least one signal must occur, or the test fails.
  - a flat stock, and stocks of 1, 5 and 20 bars, give nothing and no error.
  - changing one of its settings moves its own two hashes and no other.
  - `fetch` then `ablation` works from the command line, and every row's stop is on the losing side of its entry.
  - no false edge: the existing 30-market test, 80 stocks by 600 days, costs zero.
- [ ] **Step 2:** Run on the three pairs. Expected: PASS. If the no-edge test adds more than three minutes in all, cut days before markets, and say so in the commit.
- [ ] **Step 3: Show the tests can fail.** One at a time, by hand: let `find` read the next bar; drop `turn_over`'s high and low swap; make a short's control trade long; delete an example's shape. Expected: a failure each time. Undo each.
- [ ] **Step 4:** Commit `test(research): one set of tests that every pattern plug-in must pass`

### Task 8: The triangle, as two files

**Files:** Create `plugins/triangle.py`, `config/patterns/triangle.toml`. **Nothing else.** If another file must change, the two-file claim is false: fix the cause in its own commit first.

Fixed algorithm, because the design's counts were made with it. `find`, for each confirmed low `s`:

1. Take the last two highs and the last two lows confirmed up to `s`. Fewer: none.
2. Highs `h1, h2`: `abs(h1 - h2) / (h1 + h2) <= tolerance_pct / 100`. Lows `l1, l2`: `(l2 - l1) / (l1 + l2) > tolerance_pct / 100`.
3. `line = max(h1, h2)`. Look from `s.known` to the earlier of `s.known + break_limit` and the bar the next swing is known.
4. The first close above `line` is the signal, if `min_bars <= t - first point <= max_bars`. Otherwise none; do not look further.

`Shape(at=t, stop=l2, move=line - l1)`, features `length`, `height_atr`, `rise_pct`, `top_gap_pct`.

`ordinary`: after each confirmed swing of either kind, in the same window, the first close above the last confirmed high whose day before was not above it.

`Rules(trend="with", hold="hold_bars", entry="breakout", market_filter=False)`; `Other("target at the triangle's height", target="height")`; words "broke above an ordinary recent high" / "broke below an ordinary recent low".

- [ ] **Step 1:** Write the settings file and the examples first: found, a clean ascending triangle; not found: highs 2.5% from each other, flat lows, a break on session 21, a shape of 14 sessions, a new lower high before the break. Run the shared tests. Expected: FAIL.
- [ ] **Step 2:** Write `find` and `ordinary`. Run. Expected: PASS for both halves.
- [ ] **Step 3: Count only,** on the local copy of trial 1's bars: 432 and 366 signals, 196 and 148 in trend, 167 and 107 with five comparable stocks; bear flag 756 and 220 tradable; rally 14,879 and 1,071; double top 2,532 and 451. Expected: equal. A difference is explained before going on. Print no price after a signal.
- [ ] **Step 4:** `git show --stat` lists exactly two files. Commit `feat(research): add the bullish and bearish triangle as a plug-in`

### Task 9: The guide, the docs and one review

- [ ] **Step 1:** Write `docs/reference/pattern-plugins.md`, one page: the two files, a worked example, what each field means, the command, what the shared tests check, and the three rules a writer can break (reading ahead, tuning on the same years, editing an old pattern's settings).
- [ ] **Step 2:** Update `trade-analyzer/CLAUDE.md`, `docs/reference/config-files.md`, the root `CLAUDE.md` config line (within its size limit) and the CHANGELOG. Mark the design approved.
- [ ] **Step 3:** Run trade-analyzer, root, webgui config, shared and tools suites, and ruff. Expected: PASS.
- [ ] **Step 4:** One independent review of the whole branch, with this file's Review Focus. Fix what matters, test first.
- [ ] **Step 5:** Commit. Then stop: merging, pushing and promoting are the operator's call.

After a promote: rerun trials 1 to 3 on the server in a temp folder and confirm identical files, then run trials 4 to 8 (bullish triangle, bearish triangle, bear flag, rally, double top).
