# Trade Ideas Checked Against the Market — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A shadow picker that runs at every hourly trade-idea slot, drops candidates the market contradicts (nine veto rules over six layers), books its pick into the Paper Ledger when it differs from the hourly's, and records every layer's verdict for every slot so each rule can be measured on its own.

**Architecture:** A pure verdict module (`idea_context.py`) judges one idea against a plain `ctx` dict; a gatherer (`idea_context_inputs.py`) builds `ctx` once per slot from existing cache views and three read-only stores; a pure picker (`idea_vetted.py`) applies the vetoes and calls the hourly's own `pick_within_risk`; `handlers.run_idea_vetted` books and records. A replay tool runs the same verdict on the backups first, and its write-up is a checkpoint before the live wiring. The hourly post, Scanner, Account and Ledger rules are unchanged.

**Tech Stack:** Python 3.11, pytest, sqlite3, the repo's `shared.bus` / `config_toml` / `numeric`.

**Spec:** [docs/plans/2026-12-19-trade-idea-market-context-design.md](2026-12-19-trade-idea-market-context-design.md) — read it in full before Task 1.

## Global Constraints

- Tier 2 only. No Schwab, proxy or Claude call: every input is an existing cache view or an existing store opened read-only (`file:...?mode=ro`, `uri=True`).
- Absence skips, never vetoes: a missing, stale (another day's), non-finite or placeholder reading makes its layer `absent`. Use `shared.numeric` guards; never `or 0`.
- A NEUTRAL idea (`bias == "neutral"`) is never vetoed by a direction rule.
- Tilts and the sector are RECORDED ONLY: they never reorder and never veto. `sector_opposes` ships `false`.
- The vetted picker keeps `trade_idea.pick`'s order unchanged (symbol not posted today, score, grade, variety).
- Every tunable lives in `config/paper.toml [idea_context]`, read through `shared/paper_limits.idea_context()`, and has a `webgui/config_schema.py` Field. Shipped values: `mode = "shadow"`; all nine rule switches `true` except `sector_opposes = false`; `broad_against_min = 4`; `broad_min_rows = 4`; `breadth_strong = 0.60`; `breadth_weak = 0.40`; `flow_window_min = 60`; `flow_veto_min = 2`; `flow_side_share = 0.5`; `momentum_low = 33`; `momentum_high = 67`.
- The new Ledger source is `"idea_vetted"`, tag text `"Vetted idea"`.
- The new store `services/options_svc/data/idea_context.db` is kept forever and in the nightly backup; never in `DB_EXCLUDE`.
- A fault anywhere in the shadow can never stop, delay past its own work, or change the hourly post: every call from `run_trade_idea` sits after the post inside a `_degrade.degraded("options.run_idea_vetted")` guard.
- Test files are written with the editor, never a heredoc. Service suites run from the repo root, one suite at a time: `"D:/WebGUI Trading with Schwab/.venv/Scripts/python.exe" -m pytest <path> -q`.
- Compare the failing SET before and after each task, never the count.

## Review Focus

1. **A morning slot before 08:30 CT** (no Board rows, no flow alerts, today's Market read not yet published): board, dealer, flow and broad layers are `absent`; the idea is judged on the backdrop alone. Test in Task 2/3: `test_pre_open_ctx_vetoes_nothing_but_backdrop`.
2. **Yesterday's views still in Redis** (Market read dated yesterday, `sentiment_regime.active == False` from a stale bridge, a Board row with `gex_regime == "na"`): each is `absent`, never `pass` or `veto`. Tests in Task 2/3 named per case.
3. **The hourly is vetoed several hours running:** the vetted picker must not book the same alternative twice in a day. Test in Task 5: `test_same_alternative_not_rebooked`.
4. **The gatherer or the store raises:** the hourly post still goes out and `cache:options:trade_idea` is written as before. Test in Task 6: `test_vetted_fault_never_costs_the_post`.
5. **An index symbol (`$SPX`) or a symbol the sector map lacks:** sector layer `absent`, other layers judged normally. Test in Task 2: `test_index_symbol_sector_absent`.

---

### Task 1: The `[idea_context]` config

**Files:**
- Modify: `config/paper.toml` (new `[idea_context]` table after `[idea_shadow]`, commented like it)
- Modify: `shared/paper_limits.py` (`DEFAULTS["idea_context"]`, `IDEA_CONTEXT_RULES`, `idea_context()`)
- Modify: `webgui/config_schema.py` (a Section "Trade ideas checked against the market", after the shadow-ideas Section, `restart=(OPTIONS,)`)
- Test: `shared/tests/test_paper_limits_idea_context.py`

**Interfaces:**
- Produces: `paper_limits.IDEA_CONTEXT_RULES: tuple[str, ...]` = `("regime_opposes", "state_leans_against", "stressed_no_short_premium", "broad_market_opposes", "breadth_opposes", "sector_opposes", "board_trend_opposes", "short_premium_below_flip", "flow_opposes")`.
- Produces: `paper_limits.idea_context() -> dict` with keys `mode` (`"shadow"|"off"`), `rules` (`dict[str, bool]`, one per rule), and the numeric keys of Global Constraints with these ranges (out of range or wrong type → that key's default alone): `broad_against_min` int 1..7, `broad_min_rows` int 1..7, `breadth_strong` float 0.5..1.0, `breadth_weak` float 0.0..0.5, `flow_window_min` int 5..390, `flow_veto_min` int 1..10, `flow_side_share` float 0.5..1.0, `momentum_low` float 0..50, `momentum_high` float 50..100. Never raises.

- [ ] **Step 1: Write the failing tests** — `test_defaults_match_the_design` (every shipped value of Global Constraints, `rules["sector_opposes"] is False`, the other eight `True`); `test_bad_value_falls_back_alone` (`breadth_strong = 2.0` → 0.60 while `flow_veto_min = 3` is kept); `test_rule_switch_must_be_bool` (`regime_opposes = "yes"` → `True`); `test_unknown_mode_is_shadow`. Follow `test_paper_limits_idea_shadow.py`'s way of feeding a TOML.
- [ ] **Step 2: Run** `... -m pytest shared/tests/test_paper_limits_idea_context.py -q` — expect FAIL (`idea_context` missing).
- [ ] **Step 3: Implement** `idea_context()` on the `idea_shadow()` pattern (`_idea_int` and a float twin), the TOML table, and one `Field` per key (`rules` as `idea_context.rules.<name>`, kind `bool`).
- [ ] **Step 4: Run** the new test and `webgui/tests/test_config_schema.py` — expect PASS (the schema test fails on a key the catalogue lacks).
- [ ] **Step 5: Commit** `feat(ideas): the [idea_context] config`.

---

### Task 2: The direction layers — backdrop, broad market, sector

**Files:**
- Create: `services/options_svc/idea_context.py`
- Test: `services/options_svc/tests/test_idea_context.py`

**Interfaces:**
- Consumes: `paper_limits.idea_context()` dict (Task 1) as `cfg`.
- Produces, all pure, none raises:
  - `LAYERS = ("backdrop", "broad", "sector", "board", "dealer", "flow")`; `RULE_LAYER: dict[str, str]` mapping each of the nine rules to its layer.
  - `direction(idea) -> int` — +1 bullish, −1 bearish, 0 neutral/unknown, from `idea["bias"]`.
  - `sells_premium(idea) -> bool | None` — `position_vega < 0`; `None` when vega is absent.
  - `layer_backdrop(idea, ctx, cfg) -> dict`, `layer_broad(...)`, `layer_sector(...)`, each returning `{"state": "pass"|"veto"|"absent", "fired": [{"rule": str, "text": str}], "tilts": dict[str, int], "facts": list[str]}`. `fired` lists every rule whose condition held, switched on or not; `state` is `veto` only when a fired rule is switched on.
- The `ctx` keys these layers read (Task 4 builds them): `regime_verdict` (the scan's `sentiment_regime` dict or `None`), `prior_state` (str|None), `current_state` (str|None), `regime_key` (`committed_label` str|None), `market_read` (the `cache:market:read` payload, already filtered to today, or `None`), `prior_up_share` (float|None), `stock_momentum` (`{symbol: percentile}`), `sector_of` (`{symbol: sector name|None}`), `sector_readings` (`{sector name: {"day_pct", "momentum_pct", "quadrant"}}`, any value `None`).

Rules, exactly as the design states them:
- `regime_opposes`: `regime_verdict["active"]` true; the per-symbol entry (else the global) has `allow_ccs` false and the idea is bearish, or `allow_pcs` false and it is bullish. `active` false or no verdict → backdrop `absent` for this rule.
- `state_leans_against`: `prior_state == "lack_of_bearishness"` and bearish, or `"lack_of_bullishness"` and bullish. `current_state` goes in `facts` only.
- `stressed_no_short_premium`: `regime_key in ("crisis", "choppy")` and `sells_premium(idea) is True`.
- `broad_market_opposes`: over `market_read["rows"]` count `against` (verdict `headwind` for a bullish idea, `tailwind` for a bearish one) and `for`; rows with verdict `none` count for neither; readable rows < `broad_min_rows` → absent; fires when `against >= broad_against_min and for_ <= 1`.
- `breadth_opposes`: `prior_up_share > breadth_strong` and bearish, or `< breadth_weak` and bullish.
- `sector_opposes`: the sector's `day_pct` sign opposes the direction (ships off; recorded). Tilts `sector_day`, `sector_momentum` (above `momentum_high` = +1 for bullish, below `momentum_low` = +1 for bearish, opposite −1), `sector_rotation` (quadrant `leading`/`improving` +1 bullish, `lagging`/`weakening` +1 bearish). Sector name `None` or `"INDEX"` → `absent`.
- Stock momentum tilt `stock_momentum` on the backdrop layer, same thirds.

- [ ] **Step 1: Write the failing tests** — for each rule: `test_<rule>_fires`, `test_<rule>_passes`, `test_<rule>_absent` with the absent cases the design names (stale verdict `active: False`; `market_read` `None`; fewer than 4 readable rows; `prior_up_share` `None`). Plus `test_neutral_idea_never_direction_vetoed`, `test_switched_off_rule_fires_but_does_not_veto` (sector_opposes: `fired` has it, `state != "veto"`), `test_index_symbol_sector_absent`, `test_sells_premium_none_without_vega`. Use the exploratory evidence's case for `state_leans_against`: bearish idea, `prior_state = "lack_of_bearishness"` → fired.
- [ ] **Step 2: Run** `... -m pytest services/options_svc/tests/test_idea_context.py -q` — expect FAIL (module missing).
- [ ] **Step 3: Implement** the three layers and helpers. Fact lines name the reading and its value in plain words (e.g. `"Breadth: 64% of NYSE volume rose yesterday"`); exact wording is the builder's.
- [ ] **Step 4: Run** — expect PASS.
- [ ] **Step 5: Commit** `feat(ideas): idea_context direction layers`.

---

### Task 3: Board, dealer and flow layers, and the verdict

**Files:**
- Modify: `services/options_svc/idea_context.py`
- Test: `services/options_svc/tests/test_idea_context.py`

**Interfaces:**
- Consumes: Task 2's layer shape.
- `ctx` keys: `board` (`{symbol: cache:options:matrix row}`), `alerts` (`{symbol: [alert dict as alert_log stores it: type, side, ts, alert_id]}`, already windowed by Task 4), `sides` (`{alert_id: {"poll": {...}, ...}}` from `cache:options:flow_sides` `contracts`).
- Produces:
  - `layer_board(idea, ctx, cfg)`, `layer_dealer(idea, ctx, cfg)`, `layer_flow(idea, ctx, cfg)` — same return shape.
  - `alert_direction(alert, sides, share) -> int | None` — `crossover`: `calls_over` +1, `puts_over` −1; `uoa`/`big_delta`: from `sides[alert_id]["poll"]`, bought share > `share` → call +1 / put −1, sold share > `share` → call −1 / put +1, else `None`; any `hiro_*` or an alert with `quiet` true → `None`. (Read `flow_sides_tick.py`'s publish, ~line 543, for the poll tally's field names before writing the test fixture.)
  - `verdict(idea, ctx, cfg) -> dict` = `{"vetoed": bool, "vetoes": [fired rules switched on], "fired": [every fired rule], "layers": {layer: state}, "tilts": {name: int}, "facts": [str]}`. Pure aggregation of the six layers.
- Rules: `board_trend_opposes` (`trend_state` `strong_down` vs bullish, `strong_up` vs bearish); `short_premium_below_flip` (`gex_regime == "below"` and `sells_premium is True`); `flow_opposes` (directional alerts against ≥ `flow_veto_min` and for == 0). A row with `gex_regime == "na"` or no row → board AND dealer `absent`. Tilts recorded only: `board_flow` (row `signal` buy/sell vs direction), `dealer_fit` (+1 long-premium structure below flip or range structure above; −1 the reverse; type sets: long premium = `LONG_CALL, LONG_PUT, LONG_STRADDLE, LONG_STRANGLE, CALL_BACKSPREAD, PUT_BACKSPREAD`; range = `BUTTERFLY_CALL, BUTTERFLY_PUT, IRON_BUTTERFLY, CONDOR_CALL, CONDOR_PUT, IC`), `flow_for`. Fact when a bullish idea's highest breakeven is above `call_wall` or a bearish idea's lowest is below `put_wall`.

- [ ] **Step 1: Write the failing tests** — per rule fires/passes/absent; `test_degraded_board_row_is_absent` (`gex_regime "na"`, `trend_state "flat"`); `test_unlabelled_uoa_is_no_reading`; `test_sold_put_reads_bullish`; `test_hiro_ignored`; `test_pre_open_ctx_vetoes_nothing_but_backdrop` (empty `board`, `alerts`, `market_read None`: only backdrop can be non-absent); `test_verdict_vetoed_only_by_switched_on_rules`.
- [ ] **Step 2: Run** — expect FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the file — expect PASS.
- [ ] **Step 5: Commit** `feat(ideas): idea_context board, dealer, flow layers and verdict`.

---

### Task 4: The replay tool, run on the backups — CHECKPOINT

**Files:**
- Create: `tools/idea_context_compare.py` (two modes: `replay` now, `compare` added in Task 7)
- Test: `tools/tests/test_idea_context_compare.py`
- Create (from the run): `docs/reference/idea-context-study.md`

**Interfaces:**
- Consumes: `idea_context.verdict`, `paper_limits.idea_context`.
- Produces: `replay(backup_dir: Path, cfg: dict) -> list[dict]` (one row per closed `trade_idea`/`idea_shadow` trade: `trade_id, entry_day, R, verdict`), `rule_table(rows) -> list[dict]` (per rule and per state `fired`/`passed`/`absent`: `n, days, mean_r, win_pct, t_day`), and a `main()` printing the table as Markdown. `R = realized_pnl / max_loss_total`; `t_day` is the day-clustered t (mean of day means over their standard error), as `tools/signal_calibration.py` reads it.
- Reconstruction from a backup, prior session = last date before the entry day: idea `bias` from `strategy` (`BEAR_PUT`, `LONG_PUT` → bearish; `BULL_CALL`, `LONG_CALL` → bullish; else neutral), `position_vega` from `entry_vega`; `prior_state` from `sentiment-dashboard/data/market_state.db`; `prior_up_share` from `shared/data/breadth.db` series `nyse_up_share`; `stock_momentum` from `momentum.db` `momentum_scores` level `stock` at the prior session; sector via `config/sectors.toml`, sector day move from `momentum.db` `daily_bars` of the sector ETF; `alerts` from `alert_log.db` in the `flow_window_min` before entry (no `sides` in a backup → contract alerts are no reading; say so in the output); `board`, `regime_verdict`, `market_read`, `regime_key` → `None` (not reconstructible; those rules report `absent`).

- [ ] **Step 1: Write the failing tests** on tmp_path SQLite fixtures: `test_prior_session_not_same_day`, `test_bias_from_strategy`, `test_rule_table_day_clustered` (two days, three trades: `days == 2`), `test_unreconstructible_layers_absent`.
- [ ] **Step 2: Run** `... -m pytest tools/tests/test_idea_context_compare.py -q` — expect FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — expect PASS.
- [ ] **Step 5: Run it** on the newest backup: `... tools/idea_context_compare.py replay --backup E:/TradingBackups/<newest prod_*>`. Copy each store to the scratchpad first; open nothing on E: for writing.
- [ ] **Step 6: Write** `docs/reference/idea-context-study.md` unedited from the output: the table, the date range, the note that SPY sat below its 20-day average on most entry days (one regime), and which rules could not be judged.
- [ ] **Step 7: Commit** `feat(ideas): idea context replay tool and first study`.
- [ ] **Step 8: STOP and report to the operator:** per rule, the fired-vs-passed result, and any shipped value the study argues against. Changing a shipped default or dropping a rule is the operator's decision; continue to Task 5 only on their answer.

---

### Task 5: The vetted picker and its store

**Files:**
- Create: `services/options_svc/idea_vetted.py` (pure)
- Create: `services/options_svc/idea_context_db.py`
- Test: `services/options_svc/tests/test_idea_vetted.py`, `services/options_svc/tests/test_idea_context_db.py`

**Interfaces:**
- Consumes: `idea_context.verdict`; `trade_idea.pick_within_risk`; `idea_shadow.trade_key`.
- Produces:
  - `idea_vetted.day_state(state, today) -> {"date": str, "keys": list[str]}`.
  - `idea_vetted.decide(ideas, hourly_pick, posted_before, state, ctx, cfg, *, grades, max_risk) -> dict` = `{"pick": idea|None, "reason": "same as hourly"|"differs"|"already booked"|"all vetoed"|"nothing eligible", "hourly_verdict": verdict|None, "pick_verdict": verdict|None, "veto_counts": {rule: int}, "fired_counts": {rule: int}, "candidates": int, "kept": int}`. Kept = not `vetoed` and `trade_key` not in `state["keys"]`; pick = `pick_within_risk(kept, posted_before, grades=grades, max_risk=max_risk)[0]`.
  - `idea_vetted.record(state, idea) -> dict` (adds the trade key).
  - `idea_context_db.DB_PATH = Path(repo_paths.SCALP_DB).parent / "idea_context.db"`; `record_slot(row: dict, db_path=None) -> None`; `load(db_path=None) -> list[dict]`. Table `slots` (PK `slot_at`): `slot_at, session_date, slot, reason, hourly_id, hourly_key, hourly_symbol, vetted_id, vetted_key, vetted_symbol, booked_trade_id, hourly_verdict_json, vetted_verdict_json, veto_counts_json, fired_counts_json`. `db_path=None` resolved at call time, on `alert_log.py`'s pattern; a repeat `slot_at` replaces.

- [ ] **Step 1: Write the failing tests** — `test_no_veto_means_same_as_hourly` (identical pick, reason `"same as hourly"`); `test_vetoed_hourly_gives_next_unvetoed`; `test_all_vetoed`; `test_same_alternative_not_rebooked`; `test_order_unchanged_tilts_ignored` (a candidate with higher tilts but lower score is NOT picked); `test_record_slot_roundtrip`; `test_db_path_resolved_at_call_time`.
- [ ] **Step 2: Run** both files — expect FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — expect PASS.
- [ ] **Step 5: Commit** `feat(ideas): the vetted picker and its slot store`.

---

### Task 6: Gather the context and wire the shadow into the hourly slot

**Files:**
- Modify: `services/options_svc/idea_ledger.py` (`VETTED_SOURCE = "idea_vetted"`, added to `SELF_MANAGED_SOURCES` so `mark_cycle` marks the rows) and its twin `options-scanner/trades_db.py` `SELF_MANAGED_SOURCES` (a services test pins that they agree, so both move in this task)
- Modify: `shared/contracts/options.py` (`ScanResult.sentiment_regime: dict | None = None`), `services/options_svc/handlers.py` (`_SCAN_DEFAULTS["sentiment_regime"] = None`; `CACHE_IDEA_VETTED = "cache:options:idea_vetted"`; `run_idea_vetted`; the call in `run_trade_idea`)
- Modify: `services/options_svc/alert_log.py` (`recent(symbols, since_ts, db_path=None) -> dict[str, list[dict]]`, read-only)
- Create: `services/options_svc/idea_context_inputs.py`
- Test: `services/options_svc/tests/test_idea_context_inputs.py`, `services/options_svc/tests/test_idea_vetted_wiring.py`, and the existing scan-contract test

**Interfaces:**
- Produces: `idea_context_inputs.gather(bus, now, cfg, scan, symbols) -> dict` (the `ctx` of Tasks 2–3). Reads: `scan["sentiment_regime"]`; `cache:sentiment:regime` (`committed_label`); the live five-state for `current_state` from wherever `sentiment_svc/handlers.py` (~line 357, the `trend` state it records) publishes it, `None` if no cache view carries it; `cache:market:read` (kept only when its `date` is today); `cache:sentiment:momentum` (`levels.stock` percentiles; `levels.sector` rows for `momentum_pct`); `cache:sentiment:sectors` and `cache:sentiment:rotation` for `day_pct` / `quadrant` (read each builder for field names: `sentiment_svc/compute.py`); `cache:options:matrix` rows by symbol; `cache:options:flow_sides` `contracts`; `market_state.db` (`repo_paths.MARKET_STATE_HISTORY_DB`, read-only, last date before today); `breadth.db` `nyse_up_share` (last day before today); `alert_log.recent` over `flow_window_min`. Each read in its own guard: a failed read is that key `None`, logged, never raised.
- Produces: `handlers.run_idea_vetted(bus, slot, ideas, hourly_pick, posted_before, now) -> dict` — loads `idea_context()`; `mode == "off"` → writes `{"reason": "off"}` and returns; gathers; decides; books `pick` with `idea_ledger.book(pick, now, source=idea_ledger.VETTED_SOURCE)` only when reason is `"differs"`; updates its day state on `booked`/`duplicate`; writes `CACHE_IDEA_VETTED` (`{"at", "slot", "reason", "hourly", "pick", "veto_counts", "state", "ledger"}`); calls `idea_context_db.record_slot`; refreshes paper trades on a booking as `run_idea_shadow` does.
- In `run_trade_idea`: capture `posted` (the pre-post list), `ideas`, and `idea` right after `pick_within_risk`; inside `_finish`, when they were captured, call `run_idea_vetted` under `_degrade.degraded("options.run_idea_vetted")`, AFTER `bus.cache_set(CACHE_TRADE_IDEA, result)`.

- [ ] **Step 1: Write the failing tests** — `test_vetted_is_self_managed` (both twins); `test_scan_contract_keeps_sentiment_regime`; inputs: `test_market_read_from_yesterday_dropped`, `test_prior_state_is_last_day_before_today`, `test_failed_view_read_is_none`; wiring: `test_vetted_runs_after_post_with_pre_post_list` (the hourly's pick is not excluded from the vetted pool), `test_differs_books_vetted_row`, `test_same_as_hourly_books_nothing`, `test_vetted_fault_never_costs_the_post` (`gather` raises → hourly status `posted`, `cache:options:trade_idea` written), `test_mode_off_books_nothing`, `test_stale_scan_slot_runs_no_vetted`.
- [ ] **Step 2: Run** the three files — expect FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** them, then the whole `services/options_svc/tests` suite — no new failures in the set.
- [ ] **Step 5: Commit** `feat(ideas): run the vetted shadow at each hourly slot`.

---

### Task 7: The `idea_vetted` source everywhere a self-managed source is named

**Files:**
- Modify: `services/options_svc/idea_ledger.py` (`book` docstring names the vetted source), `webgui/pages/options/paper.py` (`VETTED_TAG = "Vetted idea"`, `VETTED_TAG_CLASS = "bg-amber-400/15 text-amber-300 rounded-[6px]"`, `_TAGS`, and the same frame as the shadow ideas), `webgui/pages/eod.py` and `webgui/pages/symbol_facts.py` (`_MEASURED_SOURCES`), `tools/idea_context_compare.py` (`compare` mode)
- Test: the existing twin-pin tests, `webgui/tests/` for the Ledger tag, `tools/tests/test_idea_context_compare.py`

**Interfaces:**
- Produces: `compare(backup_dir) -> dict` — over `idea_context.db` slots with reason `"differs"`: the hourly trade's R vs the vetted trade's R, paired by slot (n, days, mean of paired differences, day-clustered t); per rule over ALL slots: hourly trades it fired on vs not.

- [ ] **Step 1:** `grep -rn "idea_shadow" --include=*.py .` outside tests; every site that names the shadow source as self-managed or measured gets `idea_vetted` beside it. Write failing tests: the Ledger tag renders `"Vetted idea"`, `test_compare_pairs_by_slot`.
- [ ] **Step 2: Run** — expect FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `services/options_svc/tests`, `webgui/tests` (no edits while it runs), `tools/tests`, `options-scanner` tests from inside `options-scanner/` — no new failures.
- [ ] **Step 5: Commit** `feat(ideas): the Vetted idea source in the Ledger, EOD and Symbol page`.

---

### Task 8: Documentation

**Files:**
- Modify: `CLAUDE.md` (folder map: a row for `services/options_svc/data/idea_context.db`, kept forever, never `DB_EXCLUDE`, design link; the self-managed-sources sentence names `"idea_vetted"`)
- Modify: `docs/CHANGELOG.md` (dated entry)
- Modify: `docs/webgui-routes.md` (the Ledger's tags)
- Modify: `docs/manuals/` Technical Reference (how the shadow picks, the nine rules, the recorded-only tilts and sector) and User Guide (what a Vetted idea row is); rebuild with `build_docs.py`
- Modify: `webgui/page_help.py` if the Ledger's guide lists the tags

- [ ] **Step 1:** Write each change; run `tests/test_claude_md_size.py` — PASS.
- [ ] **Step 2:** Rebuild the manuals; run the manuals' tests — PASS.
- [ ] **Step 3: Commit** `docs(ideas): the vetted shadow`.
