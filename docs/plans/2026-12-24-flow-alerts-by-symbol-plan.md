# Flow Alerts by Symbol: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `/options/flow` (public `/flow`) becomes a stated conclusion, a grid of symbols by half hour, and the chosen symbol's alerts beside it, with a plain list as the second view and a replay of the day. Same render on both origins. No service or bus payload change.

**Architecture:** Two new pure modules hold the model and the fragment. They stand on `flow_parts`, `flow_replay` and `replay_hold`, which Net Premium & Flow left behind. `flow.py` keeps the row builders that the Desk and the Symbol page import, and its `render` becomes a thin wire-up.

**Tech Stack:** Python 3.11, NiceGUI, HTML tables in `ui.html`, vanilla JS through `ui.run_javascript`, pytest.

**Spec:** [docs/plans/2026-12-24-flow-alerts-by-symbol-design.md](2026-12-24-flow-alerts-by-symbol-design.md). Read it in full before Task 1.

## Global Constraints

- Tier 1 only. Nothing under `services/`, `shared/contracts/` or any `cache:*` key changes.
- **`flow.alert_rows`, `sides_bar`, `sides_parts`, `sides_view_shown`, `alert_kind_label`, `side_label`, `alert_detail`, `tone_class` and the two bar labels keep their names, arguments and results.** `desk.py`, `symbol_facts.py` and others import them. `git grep` each name before touching it.
- Every alert passes `flow._shown` before anything counts, names or sends it. Call it, and `sides_view_shown`, on the event loop.
- New modules never import `gamma` or `services.*`, and never import `flow` from the model.
- `ui.html` rules: no `<style>`, `data-*`, `on*`, `foreignObject`. Run every builder against `_dompurify_allowlist()` from `test_flow_panels.py`.
- No call or put hex literal in the new modules: `theme.FLOW_INKS`.
- Words: "Alert type" and "What traded" are the Desk's own headings and stay. Never "bullish", "bearish", or a claim of who started a trade. Bought and sold always carry "estimate" or "est.".
- Minus signs are U+2212. Symbols are emitted as stored (`$SPX`); `symbol_display.py` drops the `$`. Events carry the stored name.
- Nothing plays by itself.
- Test files are written with the editor, never a heredoc. Web tests: `cd webgui && ../.venv/Scripts/python.exe -m pytest tests/<file> -q` (absolute venv path from a worktree). Compare the failing SET, never the count.
- `ruff` clean before every commit. One commit per green task. No push and no promote until the owner has seen Task 7.

## Review Focus

1. **A non-public alert on the website** appears in no row, count, headline or script data. Task 5: `test_a_held_alert_leaves_no_trace_on_the_website`.
2. **Hostile event payloads:** an unknown symbol, a dict, a 10,000-character string, `QQQ|99` change nothing and save nothing. Task 5: `test_events_ignore_unknown_payloads`.
3. **A headline the counts do not support:** a noisy day must fall through to "about even". Task 1: `test_no_change_of_side_without_a_real_one`.
4. **Full day and half day** give 15 and 9 columns. Task 1: `test_columns_on_a_full_day_and_a_half_day`.
5. **An alert with no time, or a malformed one,** costs itself only. Task 1: `test_rows_are_total_over_junk`.
6. **Operator colours `#0000FF` / `#FF0000` / `#800080` / `#800000`:** every cell number clears 4.5:1, split cells included. Task 2.
7. **A saved `flow_hidden_kinds` with one hedging type** hides nothing and is not rewritten. Task 1.
8. **New data during a replay** waits, then shows. Task 5: `test_a_held_repaint_is_painted_on_off`.
9. **The Desk and the Symbol page are unchanged.** `test_desk*.py` and the symbol tests keep their failing set after every task.

---

### Task 0: Worktree, baseline, seeds

**Files:**
- Copy in: this plan and its design, from the main checkout's `docs/plans/` (saved there untracked)
- Create in a scratch folder outside the checkout, never committed: `seed-halfday.json`, `seed-fullday.json`, `seed-empty.json`, `seed-bad.json`

- [ ] **Step 1:** `git fetch`, then a worktree on a new branch from `origin/main`.
- [ ] **Step 2:** Run the baseline and keep the failing set: `test_flow_page.py`, `test_desk*.py`, the symbol tests, `test_net_prem_panel.py`, `test_flow_view.py`, `test_options_gamma.py`, `test_live_screens.py`, `test_app_settings.py`, `test_render_size.py`, `test_no_inline_style.py`, `test_ui_kit_guard.py`, `test_tours.py`, `test_page_help.py`, `test_theme_flow_inks.py`.
- [ ] **Step 3:** Seeds for `tools/ui_harness.py`, views `options:flow_alerts`, `options:flow_sides`, `options:flow_followup`:
  - **Half day:** 2026-12-24 from the permanent alert record, `alert_log.db`. The live one is on the server, not in the checkout: ask the owner for a copy from the nightly backup, and only read it. It holds the alerts (`detail_json`), **not** the bought / sold tallies or yesterday's open interest: make those two views up, and say so in the seed's name. The page showed 201 alerts in 70 symbols: 91 outsized, 44 unusual, 58 premium shifts, 2 flips, 3 surges, 3 reversals. If the record differs, say so in the commit and use the record.
  - **Full day:** the busiest full session in the record.
  - **Empty:** a date and no alerts.
  - **Bad:** entries that are `None`, a list, have no `ts`, a text `ts`, no `side`, an unknown `type`, a NaN amount.
- [ ] **Step 4:** Open today's page on the harness with `--frame /options/flow`, and with `--public`, at 1440 and the phone preset. Keep the pictures as "before".
- [ ] **Step 5: Commit** the two documents: `docs(plans): Flow Alerts by symbol, design and plan`.

---

### Task 1: The model

**Files:**
- Create: `webgui/pages/options/flow_alerts_model.py` (pure: no NiceGUI, no bus, no settings)
- Test: `webgui/tests/test_flow_alerts_model.py`

**Interfaces:**
- `KINDS = {"outsized": ("big_delta",), "unusual": ("uoa",), "shift": ("crossover",), "hedging": ("gamma_flip", "hiro_surge", "hiro_flip")}`: chip key to service types, in chip order. Chip labels reuse `flow._KIND_LABEL`'s words; "Hedging" is new.
- `alerts_of(alerts) -> [Alert]`: a frozen dataclass with `id`, `ts | None`, `symbol`, `type`, `kind`, `side` (`"call"`, `"put"` or `None`), and the raw fields the wording needs. Skips what is unusable. Input is the already filtered list, oldest first.
- `columns_of(day) -> [Column(key, label, spoken, start, end)]`: "Pre-open", the half hours from `regular_open_on` to `session_close_on`, then the close on.
- `column_index(alert, columns) -> int | None`: `None` without a time.
- `headline(alerts, columns) -> (title, detail)`: the four rules in the design's order, with `MIN_ALERTS = 10`, `TURN_POINTS = 40`, `LEAD_SHARE = 60`.
- `keep(alerts, side, hidden) -> [Alert]`; `chip_counts(alerts, side) -> {kind: n}`.
- `hidden_kinds(saved) -> frozenset`: chip keys whose every service type is saved as hidden. `saved_after(saved, chip) -> list`: the new `flow_hidden_kinds` after a click; hedging writes or clears all three; unknown saved entries are dropped.
- `grid(alerts, columns, order) -> [Row(symbol, cells, n, biggest, last)]`, cell counts as `(calls, hedging, puts)`; `totals(alerts, columns)`.
- `biggest(alerts) -> Alert`, ranked outsized, unusual, shift, hedging, then amount.
- `chosen(rows, picked, shown) -> symbol | None`: the reader's pick if it has a row; else the one on screen if it still has a row; else the first.
- `sorted_list(alerts, key, reverse, bought) -> [Alert]`: `bought` maps id to share. Missing values last in both directions.
- `words(alert) -> {"what", "size", "unit", "odd", "say"}`: the design's table and sentences. Money through `net_prem_model.money(v / 1e6, signed=False)` if its figures match the design's two decimals; otherwise `fmt.money_short` with a B form. One formatter, not both.
- `followup(rows) -> {"sentence", "rows"}`: `rows` are raw payload rows; expired ones only counted; largest fall first; waiting ones last.
- `frames(alerts, columns, order) -> {"t": [...], "alerts": [[minute, row, column, side, kind], ...], "heads": [[i, title, detail], ...], "big": [[i, row, text], ...]}`: what the replay shows. Only changes are listed. The last state equals `grid`, `totals` and the resting headline.

- [ ] **Step 1: Failing tests.** For each function its normal case, plus:
  - `test_the_day_of_the_mockup`: made-up alerts with that day's counts (83 calls and 14 puts before 11:30, 12 and 26 after; no database in a test), "Calls led the alerts until 11:30, then puts" and "Before 11:30, 83 of 97 contract alerts were calls. Since then, 26 of 38 were puts."
  - `test_no_change_of_side_without_a_real_one` (39 points; 9 alerts on one part; both parts call-led), `test_a_change_from_puts_to_calls`, `test_a_lead_at_60_percent`, `test_about_even`, `test_too_few_to_say`
  - `test_shifts_and_hedging_are_not_counted_in_the_headline`
  - `test_columns_on_a_full_day_and_a_half_day` (15 and 9), `test_an_alert_on_the_boundary_belongs_to_the_later_column`
  - `test_rows_are_total_over_junk` on the bad seed; `test_an_alert_without_a_time_counts_but_has_no_column`
  - `test_one_hidden_hedging_type_hides_nothing`, `test_the_hedging_chip_writes_all_three`, `test_a_new_type_arrives_shown`
  - `test_an_outsized_bet_outranks_a_larger_premium`
  - `test_the_chosen_symbol_does_not_hop`, `test_it_moves_on_when_filtered_out`
  - `test_size_sorts_inside_each_type`, `test_missing_values_sort_last_both_ways`
  - `test_each_type_has_its_words`, `test_model_figures_keep_the_approx_mark`, `test_a_missing_figure_is_left_out_not_zero`
  - `test_followup_sentence_for_the_mockup_day` (167, 136, 4, 27, none), `test_followup_all_waiting`
  - `test_last_frame_is_the_resting_page`
- [ ] **Step 2:** Run: expect FAIL.
- [ ] **Step 3: Implement.** Reuse `shared.numeric.finite` and `shared.market_calendar`.
- [ ] **Step 4:** Run: PASS. Then print the headline for every stored session in the alert record and keep the list for Task 7 (design, Open call 1).
- [ ] **Step 5: Commit** `feat(flow-alerts): the by-symbol model`.

---

### Task 2: Cell tones

**Files:**
- Modify: `webgui/pages/options/flow_parts.py`
- Test: `webgui/tests/test_theme_flow_inks.py`

**Interfaces:**
- `cell_tone(calls, hedging, puts, inks=INK) -> {"background", "ink", "shadow"}`: strength from the total (1, 2, 3 or more), mixed with `ground_board` at 45%, 70%, 100%; a plain colour for one side, else a hard-stop `linear-gradient`; black or white number; `shadow` is the inset top line for calls, bottom for puts.
- `estimate_bar(share) -> html`: bought `ink`, sold a mid grey, unknown `TRACK`, from `flow.shares`' result; an `aria-label` with all three.

- [ ] **Step 1: Failing tests:** `test_every_cell_number_reads` over the four operator colours, all strengths and all mixes, measured on every fill present; `test_a_split_cell_drops_a_strength_when_neither_ink_reads`; `test_calls_mark_the_top_and_puts_the_bottom`; `test_the_estimate_bar_is_not_green_or_red`; `test_unknown_is_always_said`.
- [ ] **Step 2:** Run: expect FAIL.
- [ ] **Step 3: Implement** with `theme.hex_rgb` and `theme.contrast_ratio`.
- [ ] **Step 4:** Run with `test_net_prem_panel.py` and `test_flow_view.py`: PASS.
- [ ] **Step 5: Commit** `feat(flow-alerts): readable grid cells and a neutral estimate bar`.

---

### Task 3: The fragment

**Files:**
- Create: `webgui/pages/options/flow_alerts_panel.py`
- Test: `webgui/tests/test_flow_alerts_panel.py`

**Interfaces:**
- `panel(alerts, sides, before, *, day, state, picks, linked, uid) -> (html, payload | None)`. `sides` maps alert id to `(session, since)` shares; `before` is `followup(...)` or `None`; `state` is `"waiting"`, `"quiet"` or `"ready"`; `picks` is the page's frozen state (Task 5).
- Private builders: `_controls`, `_grid`, `_list`, `_chosen`, `_before`. Look from `flow_parts` (`PANEL`, `MAIN`, `SIDE`, `BUTTON`, `H3`, `headline`, `replay_button`, `empty_box`). `flow_parts.headline` prints the premium caveat: give it a `caveat=CAVEAT` argument and pass this page's own.
- Event names as constants, as `net_prem_panel` has them.

Structure: real `<button>`, `<table>`, `<th scope>`; `aria-pressed` on toggles, `aria-expanded` on alerts, `aria-sort` on list headings. Ids: `{uid}-s{i}` rows, `{uid}-c{i}-{j}` cells (every cell of a drawn row has one, empty or not, because replay fills them), `{uid}-n{i}` counts, `{uid}-b{i}` biggest, `{uid}-t{j}` totals, `{uid}-k-{chip}` chips, `{uid}-a{i}` side-list alerts, `{uid}-l{i}` list rows. The script maps an index back to a symbol or an id through the payload; nothing is read from the page.

The grid box is `overflow-x:auto` with a 600px minimum; the symbol column is `position:sticky; left:0` on its own ground.

- [ ] **Step 1: Failing tests:** `test_one_row_per_symbol_and_the_rest_behind_a_button`; `test_the_all_row_adds_up_to_the_alerts_with_a_time`; `test_a_full_day_labels_whole_hours_and_speaks_every_half_hour`; `test_empty_cells_are_not_buttons`; `test_a_cell_says_its_side_in_words`; `test_the_side_list_is_newest_first_with_one_open`; `test_both_bars_only_when_there_is_volume`; `test_a_picked_half_hour_shows_only_its_alerts_and_a_way_back`; `test_the_list_view_has_the_desks_headings`; `test_hidden_alerts_are_said`; `test_no_match_keeps_the_controls`; `test_waiting_and_quiet_read_differently`; `test_the_gamma_link_only_where_linked`; `test_yesterday_is_absent_without_data`; `test_no_word_of_bullish_or_bearish`; `test_nothing_is_a_live_region`; `test_no_text_is_under_12`; `test_everything_expanded_stays_under_200_kb` (400 alerts, 90 symbols, 15 columns); `test_emits_nothing_dompurify_strips`.
- [ ] **Step 2:** Run: expect FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4:** Run: PASS.
- [ ] **Step 5: Commit** `feat(flow-alerts): the grid, the chosen symbol and yesterday`.

---

### Task 4: The script, replay included

**Files:**
- Modify: `webgui/pages/options/flow_alerts_panel.py` (`script(uid, payload)` through `flow_replay.script`)
- Test: `webgui/tests/test_flow_alerts_panel.py`

`flow_replay.COMMON_JS` supplies ids, focus, `send`, the loop and the hold events. This panel supplies `begin()`, `frame(p)` and `rest()`, and `D.span` (minutes) and `D.of` (the date) that the loop reads.

- `begin()` empties cells, counts, biggest, chips and both lists.
- `frame(p)` applies every step up to the minute, forward only, writing only what changed. A cell's look at each count comes from a short table of tones in the payload, built by `cell_tone`: colour rules stay in Python.
- `rest()` restores the markup saved by `begin()`.
- Clicks go through `send`. A cell click must not also fire its row's.
- After a symbol pick, when the side column sits under the main one, scroll it into view, instantly under reduced motion.

- [ ] **Step 1: Failing tests:** `test_script_data_is_json`; `test_a_symbol_cannot_break_out_of_the_script`; `test_script_runs_in_every_state` (no replay below 10 timed alerts); `test_every_event_name_is_wired`; `test_replay_steps_match_the_model`.
- [ ] **Step 2:** Run: expect FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4:** Run: PASS. On the harness with a throwaway page, both views: replay to the end, stop half-way, click a cell during a replay, Tab across a repaint.
- [ ] **Step 5: Commit** `feat(flow-alerts): picks, replay and kept focus`.

---

### Task 5: Wire the page

**Files:**
- Create: `webgui/pages/options/panel_events.py`: `event_value(args, allowed)`, moved from `gamma.np_event_value`; `gamma.py` imports it under its old name
- Modify: `webgui/pages/options/flow.py` (`render`; retire what only the old table used)
- Test: `webgui/tests/test_flow_page.py`, `webgui/tests/test_flow_alerts_events.py`

**Changes in `render`:**
- `kit.header` stays. Under it one `ui.html`, inside `kit.tour_mark(..., "flow-table")` and the existing `kit.region`.
- `picks`: a dict per page: view, side, order, sort, symbol, cell, open, expanded parts, and `hidden` from `app_settings`. Module-level `apply(picks, event, value, known) -> bool` holds the rules (design, "What a click does"), so `render` holds none.
- A pick by the reader stops the hold and paints. A repaint for new data asks `ReplayHold.defer` first. The poll paints when a hold is `overdue`.
- The 2-second poll and its version checks stay. The age tick goes with the Age column.
- One shared build: `LastFew(8)`, keyed on the payloads' versions, the picks, `hiding` and `uid`.
- `fx_alerts_gamma` keeps `_open_gamma`'s re-check through `clean_symbol`, and exists only when `linked`.
- Delete once `git grep` shows no reader: `flow_columns`, the slots, `kind_chips`, `toggle_kind`, `filter_rows`, `symbol_options`, `filtered_status`, `followup_columns`, `followup_rows`, `age_text`. Keep everything the Global Constraints name, and `status_text` if the Desk's test still compares with it.

- [ ] **Step 1: Failing tests:** `test_a_held_alert_leaves_no_trace_on_the_website` (search the html and the script data); `test_the_estimate_is_hidden_when_not_public`; `test_an_estimate_from_another_day_is_not_shown`; `test_events_ignore_unknown_payloads`; `test_a_chip_is_saved_in_the_app_and_not_on_the_website`; `test_picks_are_per_page` (two renders); `test_a_held_repaint_is_painted_on_off`; `test_a_pick_ends_a_replay`; `test_a_new_minute_without_changes_sends_nothing`; `test_a_symbol_gone_from_the_day_is_forgotten`.
- [ ] **Step 2:** Run: expect FAIL.
- [ ] **Step 3: Implement.** For each test of a deleted builder in `test_flow_page.py`, move the fact it guarded to the new builders or list it in the commit message as no longer applying. The row click test inverts: a row click now picks, and still never navigates.
- [ ] **Step 4:** Run the Task 0 suites: the failing set is unchanged. Do not raise any `CEILINGS`.
- [ ] **Step 5: Commit** `feat(flow-alerts): the page is by symbol`.

---

### Task 6: Tour, help, manuals, whole suite

**Files:**
- Modify: `webgui/tours.py`, then `tools/build_tour_audio.py` (clips and `manifest.json`)
- Modify: `webgui/page_help.py` (`/options/flow`), `webgui/pages/guide.py` if its sentence no longer fits
- Modify: `docs/manuals/user-guide/user-guide.md`, `docs/manuals/reference-guide/reference-guide.md` ("Flow Alerts", and the click table's row) and their built HTML
- Modify: `docs/reference/website-vs-app-screens.md`, `docs/webgui-routes.md`, `docs/CHANGELOG.md`

- [ ] **Step 1:** Tour: replace the three steps with one or two on `flow-table`. "Green alerts lean bullish" goes and is not reworded: an alert has no direction. Rebuild the audio on the dev machine (it calls Microsoft's voice service) and commit the clips.
- [ ] **Step 2:** Page help: the grid, what a cell shows, the headline's rule in plain words, that exposure and premium do not compare, both views, Replay, yesterday. The bar's words change from Buy / Sell to bought / sold **here only**; the Desk's guide keeps the Desk's bar. Split `test_the_help_names_the_bar_in_the_words_on_the_bar` to match.
- [ ] **Step 3:** Correct each document in place. In the reference guide, Flow Alerts "**click a row** → Dealer Positioning" becomes the link in the chosen symbol's heading.
- [ ] **Step 4:** Run `test_page_help.py`, `test_docs_cover_the_ui.py`, `test_tours.py` and the manuals' own tests.
- [ ] **Step 5:** The full `webgui` suite, `shared/tests/`, and the root `tests/`: the failing set equals Task 0's. `ruff` over the changed files. `git grep` for each deleted name.
- [ ] **Step 6: Commit** `docs(flow-alerts): tour, help and manuals for the by-symbol page`.

---

### Task 7: See it, then hand it over

There is no dev environment. State in the CHANGELOG that the check was the page harness.

- [ ] **Step 1:** On `tools/ui_harness.py`, in the app's frame and with `--public`, at 1440, 1100 and the phone preset, for each of the four seeds, with the console open:
  - Both views, every filter, every order and heading, a symbol, a cell, an alert, each "Show all", the Dealer Positioning link, Tab through the grid across a repaint.
  - Replay in both views, stopped half-way, with new data arriving, and with "reduce motion" set.
  - **The full day first of all:** are 15 columns readable at 1440? If not, use the design's fallback and say so.
  - On the phone: the symbol column stays put while the grid scrolls, and a pick brings its alerts into view.
- [ ] **Step 2:** With call and put set to `#0000FF` and `#FF0000` in a scratch theme, then the shipped pair: every number reads, and calls and puts can be told apart by the edge lines alone.
- [ ] **Step 3:** The Desk and the Symbol page look as before.
- [ ] **Step 4:** Put before and after, desktop and phone, half day and full day, in front of the owner, with Task 1's list of past headlines and the design's three open calls. **Stop here for the owner's yes.**
- [ ] **Step 5:** After the yes: merge to `main`, push, and promote outside market hours with the CLAUDE.md command, verbatim, nothing after it:

  ```bash
  ssh vps2 'cd /home/administrator/dev && tools/promote.sh'
  ```

- [ ] **Step 6:** Open the live page once after the promote and once in the next session's first half hour, the busiest: rows arrive, picks hold, replay works on a phone, the console is clean. Roll back with `--rollback` if a figure is wrong; a cosmetic fault goes in the next commit.
