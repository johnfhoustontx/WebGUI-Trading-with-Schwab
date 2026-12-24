# Net Premium & Flow Redesign: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Net Premium becomes a stated conclusion, a line chart with one line in the spotlight over faint context lines, and one board that both shows and picks symbols. Flow becomes price above premium on one clock, the net filled and bracketed, with the strike ladder beside it. Both can replay the session. Same render on both origins, no service or bus payload change.

**Architecture:** Three new pure sibling modules hold the model, the Net Premium fragment and the Flow fragment. `flow_panels.py` keeps the shared primitives (Open Interest imports eight of them). `gamma.render` loses its checkbox block and gains six short `ui.on` handlers that check browser input against known lists. Replay runs in the browser over data already sent; every sentence it shows is worked out in Python.

**Tech Stack:** Python 3.11, NiceGUI, hand-written SVG in `ui.html`, vanilla JS through `ui.run_javascript`, pytest.

**Spec:** [docs/plans/2026-12-24-net-premium-flow-redesign-design.md](2026-12-24-net-premium-flow-redesign-design.md). Read it in full before Task 1.

## Global Constraints

- Tier 1 only. Nothing under `services/`, `shared/contracts/` or any `cache:*` key changes.
- **Two parts.** Release 1 of `2026-12-24-plotly-charts-design.md` is being built on `claude/gui-charting-evaluation-a96a92` and is rewriting `gamma.py`.
  - **Part 1 (Tasks 0 to 6) may start now.** It must not edit `gamma.py`, `CLAUDE.md`, `page_help.py`, the manuals or `docs/reference/`.
  - **Part 2 (Tasks 7 to 12) starts only when release 1 is on `origin/main`.** Its first step is a rebase.
- New modules never import `gamma` (it imports them) or `services.*`.
- `ui.html` rules: no `dominant-baseline`, `vector-effect`, `foreignObject`, `<filter>`, `<style>`, `data-*` or `on*`. Centre SVG text with `dy="0.35em"`. Every builder is run against `_dompurify_allowlist()`.
- Call and put are never printed raw: fills and lines through `theme.readable(..., 3.0)`, text through `theme.readable(..., 4.5)`. No call, put or per-symbol hex literal in the new modules.
- `NET_PREM_COLORS` does not change.
- Nothing plays by itself. Replay starts on a click only.
- Wording: never "traded", "bought", "sold" or "buying" for premium, except in the caveat "it is not net buying".
- Minus signs are U+2212. Index symbols are emitted as `$SPX`; `symbol_display.py` drops the `$`. Event payloads carry the stored name, never text read back from the page.
- `CEILINGS["pages.options.gamma"]` in `test_render_size.py` is `(1437, 58)` today and release 1 may lower it. Task 7 lowers it again from whatever it is then. Never raised.
- Test files are written with the editor, never a heredoc. Web tests: `cd webgui && ../.venv/Scripts/python.exe -m pytest tests/<file> -q` (absolute venv path from a worktree). Compare the failing SET, never the count.
- `ruff` clean before every commit. One commit per green task. No push and no promote until the owner has seen Task 12.

## Review Focus

1. **Cold load:** the page before its first read says "Loading", never "never been published". Task 7: `test_unread_payload_says_loading`.
2. **Malformed payload:** `{"SPY": "x"}`, `{"SPY": [[1]]}`, `{"SPY": [None]}` cost one symbol, never the page. Task 2: `test_points_are_total_over_junk`.
3. **Hostile event payload:** an unknown symbol, a dict, a 10,000-character string change nothing and are not saved. Task 7: `test_pick_ignores_unknown_payloads`.
4. **Half day (2026-12-24):** the close is marked at 12:00 and the pill is not LIVE at 12:54 with a sample seconds old. Task 2 and Task 4.
5. **Operator colours `#0000FF` / `#FF0000` / `#800080` / `#800000`:** every figure clears 4.5:1. Task 1.
6. **Two visitors on one public process:** a pick on one page leaves the other's selection alone. Task 7: `test_selection_is_per_page`.
7. **Open Interest still draws.** It shares `_fx._tone`, `_esc`, `_id`, `_num`, `_CHIP_BG`, `_CHIP_RING`, `_PANEL_BG`, `_PANEL_SHADOW`. `test_gamma_oi.py` passes after every task.
8. **New data lands during a replay:** the replay finishes, then the new data shows. A replay whose browser went away releases the page after 20 seconds. Task 8: `test_a_held_repaint_is_painted_on_off`, `test_the_hold_expires`.
9. **An opening minute with wild skew** (one contract, ±100%) makes no ring and no "changed hands". Task 2: `test_opening_noise_is_not_a_side_change`.

---

## Part 1: may start now

### Task 0: Worktree, baseline, seed

**Files:**
- Copy in: this plan and its design, from the main checkout's `docs/plans/` (they were saved there untracked; the main checkout sits on the old `Using_Highcharts` branch)
- Create in a scratch folder outside the checkout, never committed: `seed-session.json`, `seed-empty.json`, `seed-halfday.json`, `seed-bad.json`

- [ ] **Step 1:** `git fetch`, then a worktree on a new branch from `origin/main`. (`claude/flow-net-premium-redesign-8557af` is an unrelated branch from August: do not reuse it.)
- [ ] **Step 2:** Run the baseline and keep the failing set: `tests/test_flow_panels.py tests/test_flow_panels_status.py tests/test_net_premium_flow.py tests/test_options_gamma.py tests/test_gamma_oi.py tests/test_gamma_public_page.py tests/test_live_screens.py tests/test_app_settings.py tests/test_render_size.py tests/test_no_inline_style.py tests/test_ui_kit_guard.py tests/test_tours.py tests/test_page_help.py tests/test_theme.py tests/test_theme_gamma.py`.
- [ ] **Step 3:** Write the four seeds for `tools/ui_harness.py`: `options:net_premium` (`{"ts", "session_date", "series": {sym: [[ts, call, put], ...]}}`, dollars not millions, 27 symbols, XLRE absent, one point a minute) and a `$SPX` gamma snapshot with `flow`, `prem_ladder`, `dte`, `session_dte`, `spot`. The half-day seed is dated 2026-12-24, moves until 12:00 CT and is flat to 12:54.
- [ ] **Step 4:** Open today's page on the harness with `--frame /options/net-premium-flow`, and with `--public`, at desktop and phone widths. Keep the pictures as "before".
- [ ] **Step 5: Commit** the two documents: `docs(plans): Net Premium & Flow redesign, design and plan`.

---

### Task 1: Readable colours and the new `[flow]` keys

**Files:**
- Modify: `webgui/pages/options/theme.py` (`readable`, `flow_inks`, `_DEFAULTS["flow"]`, `_FLOW_KEYS`)
- Modify: `config/theme.toml` `[flow]`
- Regenerate if its test asks: `deploy/site/assets/tokens.css` (`tools/build_site_tokens.py`)
- Test: `webgui/tests/test_theme_flow_inks.py`

**Interfaces:**
- `readable(colour: str, ground: str, ratio: float) -> str`: `colour` unchanged when `contrast_ratio(colour, ground) >= ratio`; else the same hue lightened in small HSL steps until it passes; white if nothing does. A malformed colour returns the ground's best plain ink. Never raises.
- `flow_inks(theme) -> dict` with `call_fill`, `put_fill` (3.0) and `call_ink`, `put_ink` (4.5), each measured against `ground_board`, the lighter of the two grounds.
- New keys `ground`, `ground_board`, `rule`, `rule_zero`, `ink`, `ink_2`, `ink_3`, `ghost` with the design's values. `panel_from` stays until Task 9, when nothing reads it. `panel_mid` and `panel_to` are kept for good: `gamma_oi.py` reads both directly.

- [ ] **Step 1: Failing tests:** `test_a_colour_that_passes_is_returned_untouched`; `test_every_operator_pair_becomes_readable` over `#0000FF`, `#FF0000`, `#800080`, `#800000`, `#000000`, at both ratios and both grounds; `test_hue_is_kept` (within 3 degrees); `test_junk_never_raises` (`None`, `"red"`, `"#12"`); `test_inks_follow_a_chosen_gamma_colour`; `test_text_inks_clear_4_5` for `ink`, `ink_2`, `ink_3` on both grounds.
- [ ] **Step 2:** Run: expect FAIL.
- [ ] **Step 3: Implement.** Use the existing `hex_rgb` and `contrast_ratio`, and `colorsys` from the standard library.
- [ ] **Step 4:** Run it with `test_theme.py`, `test_theme_gamma.py`, `test_config_schema.py`: PASS.
- [ ] **Step 5: Commit** `feat(flow): readable call and put inks, flat grounds`.

---

### Task 2: The Net Premium model

**Files:**
- Create: `webgui/pages/options/net_prem_model.py` (pure: no NiceGUI, no bus, no settings)
- Test: `webgui/tests/test_net_prem_model.py`

**Interfaces** (`points` is always `{symbol: [(ts, call_dollars, put_dollars), ...]}`, ascending):
- `MAX_PLOTTED = 11`
- `points_of(series, rows_of) -> dict`: `rows_of(series, symbol)` is `gamma._np_rows`, handed in so this module does not import `gamma`. Symbols with nothing usable are absent.
- `value(call, put, mode) -> float | None`: dollars in $M; skew in percent, `None` when `call + put <= 0`. Must equal `gamma.net_prem_value` on the same row; a test compares the two.
- `latest(points) -> {symbol: {"ts", "call", "put", "net", "skew"}}`: the last row.
- `headline(latest, baskets) -> {"title", "detail"}`, worded as the design says.
- `board(groups, latest, selected, group) -> [{"label", "rows": [{"symbol", "skew", "net", "on", "has_data"}]}]`: skew descending, no-data rows last.
- `split(latest, selected) -> [{"symbol", "call", "put", "net", "call_share"}]`, largest `call + put` first.
- `toggle(selected, symbol, known) -> list`: adds or removes, in `known` order; an add at `MAX_PLOTTED` changes nothing; an unknown symbol changes nothing.
- `thin(pairs, most=90) -> list`: always keeps the first and last.
- `nice_axis(lo, hi, mode) -> (lo, hi, ticks)`: includes zero; steps of 25 in skew, 1 / 2 / 2.5 / 5 × 10ⁿ in dollars; five to eight ticks for any non-empty range.
- `close_of(ts) -> int | None`: the epoch of `market_calendar.session_close_on` for that sample's Central date.
- `side_changes(pairs, settle=3, skip_min=15) -> [(ts, side)]`: `side` is +1 or −1; a change counts when `settle` readings in a row are on the new side, stamped at the first of them; readings in the first `skip_min` minutes of the session are ignored. Shared by both tabs.
- `first_on_current_side(pairs) -> ts | None`: the first of `side_changes` onto the side of the latest reading; `None` if the symbol never changed.
- `spotlight(points, selected, previous=None, window_min=120, margin=5.0) -> symbol | None`: the plotted symbol whose skew changed most between the reading `window_min` before the end and the end, where the end is the last reading at or before the close. `previous` is kept while it is plotted unless another beats it by `margin` points. Ties go to `known` order.
- `frames(points, baskets, step_min=2) -> {"t": [...], "board": {symbol: [[skew, net], ...]}, "heads": [[index, title, detail], ...]}`: what replay shows. A symbol with no reading yet is `None` at that step. `heads` holds only the steps where the wording changes. The last frame equals `latest` and `headline` exactly. Figures at four significant digits.
- `money(v_millions, signed=True) -> str`: `+$1.02B`, `+$433M`, `−$18.2M`, `+$920K`, `$0`.

- [ ] **Step 1: Failing tests.** For each function its normal case, plus:
  - `test_points_are_total_over_junk` (Review Focus 2)
  - `test_basket_is_not_counted_in_the_headline`, on the 2026-12-24 latest readings: "Calls lead in 21 of 26 symbols", "Put-led: QQQ, XLP, NDX, XLY and AAPL."
  - `test_headline_turns_round_when_puts_lead`, `test_headline_with_no_put_led_symbol`, `test_headline_names_five_then_counts`, `test_headline_with_no_data`
  - `test_zero_net_counts_on_neither_side`
  - `test_value_agrees_with_gamma_net_prem_value`
  - `test_toggle_at_the_limit_is_a_no_op`, `test_toggle_unknown_is_a_no_op`
  - `test_close_is_noon_on_a_half_day` (2026-12-24) and `test_close_is_1500_on_a_full_day`
  - `test_opening_noise_is_not_a_side_change`, `test_a_flicker_is_not_a_side_change` (two readings), `test_first_on_current_side_after_several_changes`
  - `test_spotlight_is_the_largest_move_in_skew`, `test_spotlight_ignores_the_flat_hours_after_the_close` (the half-day seed must not pick by noise after 12:00), `test_spotlight_does_not_hop_inside_the_margin`, `test_spotlight_follows_when_the_symbol_is_removed`
  - `test_last_frame_is_the_latest_reading`, `test_heads_change_only_when_the_words_do`, `test_a_late_starter_is_absent_until_it_has_data`
  - `test_small_money_prints_in_thousands` (0.03 → `+$30K`; the current axis formatter prints `0`)
- [ ] **Step 2:** Run: expect FAIL.
- [ ] **Step 3: Implement.** Reuse `shared.numeric.finite`; `test_numeric.py` fails on a new private `_num`.
- [ ] **Step 4:** Run: PASS.
- [ ] **Step 5: Commit** `feat(flow): the Net Premium model`.

---

### Task 3: The Net Premium chart

**Files:**
- Create: `webgui/pages/options/net_prem_panel.py`
- Test: `webgui/tests/test_net_prem_panel.py`

**Interfaces:**
- `chart(points, selected, ghosts, colours, mode, spot, uid) -> (svg, geom)`: view box 860 × 480; plot box x 56 to 736, y 12 to 440; end labels to its right. `geom` carries `xs`, the time labels and one y-list per plotted line, so the hover marks and the drawing share one set of coordinates.
- Reuse from `flow_panels`: `_scale`, `_path`, `_broken_paths`, `_esc`, `_id`, `_text`, `_tone`, `declutter`, `fmt_time`. `_text` takes `family`; pass IBM Plex Sans.

Draw order: after-close shade; gridlines; faint lines (`thin`, `ghost`, 1px, ids `{uid}-g{i}`); the spotlight area; zero line; plotted lines (1.5px, 3px for `spot`, no halo); rings; the replay cover (hidden); end dots and labels; cursor (hidden); hit rectangle last.

The spotlight area is two paths, above and below zero, filled by two `linearGradient`s in `userSpaceOnUse` units that fade to nothing at the zero line. Colours are `call_fill` and `put_fill`. A break in the data breaks the area. The areas for every symbol are not sent: the script builds one when the light moves, from the y-list for a plotted symbol, and from `frames` and the axis ends for an unplotted one.

The replay cover is one rectangle in `ground` over the plot, right of the moving edge. Uncovering is cheaper than redrawing paths, and keeps one set of coordinates. Faint lines sit in a nested `<svg>` with the plot box's size and `overflow="hidden"`. Confirm the allow-list keeps that; if it does not, clip the points in Python.

All symbols share one timeline, the union of their timestamps, for the reason `field_series` documents.

- [ ] **Step 1: Failing tests:** `test_scale_ignores_faint_lines`; `test_a_gap_is_not_bridged`; `test_each_line_wears_its_fixed_colour_at_any_selection`; `test_close_is_shaded_only_when_data_runs_past_it`; `test_end_labels_keep_order_and_do_not_overlap` with eleven symbols; `test_no_plotted_symbol_still_draws_the_field`; `test_only_the_spotlit_line_is_heavy_and_filled`; `test_the_area_stops_at_zero_on_both_sides`; `test_a_ring_for_each_side_change_and_a_label_on_one`; `test_no_text_is_under_12`; `test_emits_nothing_dompurify_strips`.
- [ ] **Step 2:** Run: expect FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4:** Run: PASS.
- [ ] **Step 5: Commit** `feat(flow): the Net Premium chart over its field`.

---

### Task 4: The Net Premium fragment

**Files:**
- Modify: `webgui/pages/options/net_prem_panel.py`
- Modify: `webgui/pages/options/flow_panels.py` (`session_pill` gains the close)
- Test: `webgui/tests/test_net_prem_panel.py`, `webgui/tests/test_flow_panels_status.py`

**Interfaces:**
- `panel(points, *, selected, group, mode, groups, baskets, colours, flow_symbols, spot, state, now, uid) -> (html, payload | None)`. `spot` is `spotlight(...)`, worked out by the page, which remembers the previous one. `state` is `"loading"`, `"never"` or `"ready"`.
- `session_pill(times, now=None)` keeps its shape; past `session_close_on` it returns `live: False` and `Closed 12:00`. Sentence case replaces the capitals in all its texts.
- `CAVEAT`: the design's sentence, one constant, also used by Flow.

Structure: headline, detail, caveat; scale row with **Replay session**, Clear and Reset; chart; split table; board. The replay button is left out below ten readings. Real `<button>`, `<table>`, `<th scope>`; `aria-pressed` on every toggle. Ids: `{uid}-r{i}` board rows, `{uid}-f{i}` filters, `{uid}-m-{key}` scale, `{uid}-do-{clear|reset|group}`, `{uid}-flow`, `{uid}-play`. Headline and detail have ids, and each board row's bar, skew and net cells do, because replay writes to them. The script maps an id's index to a symbol through its payload, so no symbol is read from the page. Board bars: centre mark at 50%, half-width `abs(skew) / 2`%. The chart box is `overflow-x:auto` with a 620px minimum.

- [ ] **Step 1: Failing tests:** `test_every_published_symbol_has_one_board_row`; `test_a_symbol_without_data_has_no_button`; `test_the_board_filter_shows_one_group`; `test_plot_this_group_only_with_a_group`; `test_the_limit_is_stated_and_disables_the_rest`; `test_flow_link_names_the_largest_symbol_on_offer`, `test_no_flow_link_when_none_is_on_offer`; `test_the_caveat_is_always_on_screen` (loading and empty included); `test_never_says_traded_or_buying` (scan the text minus the caveat); `test_three_empty_states_read_differently`; `test_figures_are_never_the_raw_call_or_put_colour`; `test_fragment_and_payload_stay_under_250_kb` with 27 symbols × 440 points, `frames` included; `test_no_replay_button_below_ten_readings`; `test_nothing_in_the_fragment_is_a_live_region`; `test_emits_nothing_dompurify_strips`; in the status file, `test_a_fresh_sample_after_a_half_day_close_is_not_live`.
- [ ] **Step 2:** Run: expect FAIL.
- [ ] **Step 3: Implement.** Update the pill tests that assert the old capitals.
- [ ] **Step 4:** Run both files and `test_gamma_oi.py`: PASS.
- [ ] **Step 5: Commit** `feat(flow): the Net Premium panel and its board`.

---

### Task 5: The client script, replay included

**Files:**
- Modify: `webgui/pages/options/net_prem_panel.py` (`script(uid, payload) -> str`)
- Test: `webgui/tests/test_net_prem_panel.py`

What it does, on ids it owns only:
- Pointer over the plot: nearest index from the pointer's share of the hit box's width (as `_SCRUB_JS` does); moves the cursor; fills the hover box, highest value first; flips the box to the left past 60% of the width. Leaving hides both.
- Hover or focus on a board row: the spotlight moves to that symbol (weight, area, ring label), plotted or not, and returns to `spot` after.
- Replay: `requestAnimationFrame`, 14 seconds whatever the session's length. Each frame moves the cover and the time label, slides end dots and labels along the y-lists, and shows a ring once its time is passed. When the two-minute step changes it writes the board cells from `frames`, and the headline when `heads` has a new entry. It ends by restoring the latest reading and the button's words.
- Replay emits `fx_replay` `on` at its start and `off` at its end, once each, and `off` before any other event it emits.
- `prefers-reduced-motion`: replay jumps 15 session minutes at a time, evenly over the same 14 seconds.
- A second click on the button stops it. So does leaving the page (`cancelAnimationFrame` when the root is gone).
- Clicks: `emitEvent` with the design's event names and the value from the payload.
- Focus: a `focusin` listener stores the focused id on `window` under the uid. On the next bind, if focus is on `<body>` and that id exists again, focus it with `preventScroll`.
- Runs with no plotted symbol and in the empty states: the board and the scale stay usable.

- [ ] **Step 1: Failing tests:** `test_script_has_no_placeholders_left`; `test_script_is_emitted_with_nothing_plotted`; `test_script_data_is_json` (parse the inlined literal); `test_a_symbol_cannot_break_out_of_the_script` (feed `</script>` and quotes through a label and check the encoding); `test_reduced_motion_has_its_own_branch`; `test_replay_sends_on_and_off_only`.
- [ ] **Step 2:** Run: expect FAIL.
- [ ] **Step 3: Implement** with `json.dumps` for every inlined value, as `scrub_js` does.
- [ ] **Step 4:** Run: PASS. Then load the panel on the harness with a throwaway page and try hover, click, Tab, replay, and a click during a replay by hand.
- [ ] **Step 5: Commit** `feat(flow): Net Premium hover, spotlight, picks, replay and kept focus`.

---

### Task 6: The Flow fragment

**Files:**
- Create: `webgui/pages/options/flow_view.py`
- Test: `webgui/tests/test_flow_view.py`

The old Flow builders stay in `flow_panels.py` until Task 9: `gamma.py` still calls them.

**Interfaces:**
- `series_of(rows) -> dict`: `divergence_series` plus `call_vol` and `put_vol` (whole numbers or `None`).
- `lead(call_m, put_m, symbol) -> str`: the headline.
- `story(series, upto) -> str`: the second line, from `net_prem_model.side_changes` and the widest gap up to that reading.
- `top_strikes(rows) -> (most_calls, most_puts) | None` for one minute's ladder.
- `price_axis(spots, latest_strikes) -> (lo, hi, ticks)`: the session's range, stretched to take in the two strikes when that at most doubles it; round steps.
- `chart(series, ladder, uid) -> (svg, geom)`: view box 860 × 580; price plot y 24 to 196, premium plot y 254 to 560; one set of x positions. Lines 2px for price, 2.5px for premium. High and low tags. The filled area through `ribbon_segments`. Two level lines, two dots, the bracket and its label, all with ids.
- `panel(rows, ladder, symbol, dte, *, now, uid) -> (html, payload | None)`.
- `script(uid, payload) -> str`: cursor, figures, bracket, ladder, level lines and replay. The replay half (frame loop, button words, `fx_replay`, reduced motion) is written once, in a string both tabs' scripts include. Move it out of `net_prem_panel.py` into `webgui/pages/options/flow_replay.py` here.

The payload carries, for each minute, the figures, the y positions and the ladder rows as today, plus `heads` as in Task 2. The script finds the two top strikes from the ladder rows it is already drawing, and their y from the axis ends in the payload.

Kept behaviour, each with its existing test carried over: a missing spot breaks the price line and is not bridged; the fill splits exactly at the crossing; a minute with no ladder says so and never borrows the previous one; session totals are the last reading, not a sum; the tenor falls back to "Nearest expiry".

- [ ] **Step 1: Failing tests:** `test_price_and_premium_never_share_a_plot` (their y ranges do not overlap); `test_headline_for_calls_puts_and_level`; `test_story_when_the_lead_never_changed` ("Puts have not led at any point today. The gap was widest at 11:30."); `test_story_counts_changes_and_names_the_last`; `test_level_lines_match_the_ladder`; `test_one_line_when_both_tops_are_one_strike`; `test_a_far_strike_does_not_squash_the_price`; `test_no_level_lines_without_a_ladder`; `test_ladder_is_highest_strike_first`; `test_the_word_wall_is_not_on_the_panel`; `test_contracts_missing_reads_as_a_dash`; `test_caveat_is_on_screen`; `test_close_is_marked`; `test_figures_are_never_the_raw_call_or_put_colour`; `test_fragment_and_payload_stay_under_250_kb` with 440 minutes and ten strikes; `test_both_tabs_use_one_replay_script`; `test_emits_nothing_dompurify_strips`; `test_empty_state_keeps_the_frame`.
- [ ] **Step 2:** Run: expect FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4:** Run `test_flow_view.py test_net_prem_panel.py test_flow_panels.py test_gamma_oi.py`: PASS. Load it on the harness with a throwaway page: hover, replay, stop.
- [ ] **Step 5: Commit** `feat(flow): price above premium on one clock, the net filled, with replay`.

---

## Part 2: only when Plotly release 1 is on `origin/main`

Before Task 7: `git fetch`, rebase on `origin/main`, rerun the Task 0 baseline and record the new failing set and the new `CEILINGS` value. Release 1 replaces the Highcharts elements in `render`, `_show_panel` and `_render_view`, so find code by name, not by the line numbers or snippets here. The panels keep one contract with the page: `_show_panel(html, kind, payload, uid)` puts a fragment on screen and hides every chart element, whatever draws them.

### Task 7: Wire Net Premium into the page

**Files:**
- Modify: `webgui/pages/options/gamma.py`
- Modify: `webgui/app_settings.py` (`gamma_netprem_mode` → `"skew"`), `webgui/live_screens.py` (`_NETPREM` → `"skew"`)
- Test: `webgui/tests/test_options_gamma.py`, `test_net_premium_flow.py`, `test_live_screens.py`, `test_app_settings.py`, `test_render_size.py`

**Changes in `render`:**
- Remove the whole `np_box` block and everything only it used: checkboxes, group tabs, the hidden scale select, the three buttons, the count, the status label, `_np_current`, `_sync_np_controls`, `_on_np_group`, `_on_np_symbol`, `_np_bulk_set`, `_np_clear`, `_np_select_all`, `_np_only_group`, `np_bulk`.
- The selection, group and mode live in the page's `state`, seeded from `app_settings` through `_np_selected` (drops retired and non-text entries) and cut to `MAX_PLOTTED`. The cut is not written back.
- `state["np_read"]` starts `False` and becomes `True` when the first `options:net_premium` read returns, whatever it returned. `loading` until then, `never` if it returned nothing.
- `ui.on` for `fx_net_prem_mode`, `_pick`, `_group`, `_do`. Each unwraps a one-element list, checks the value is a `str` in its list, updates `state`, saves, repaints. `fx_replay` is Task 8, `fx_net_prem_flow` Task 10.
- `state["np_spot"]` holds the last spotlight and is handed back to `spotlight(...)` on each repaint.
- Module-level, so `render` shrinks: `np_event_value(args, allowed) -> str | None` and `np_apply(np_state, event, value) -> bool` (changed or not).
- The publisher's error and STALE wording from `net_prem_status_text` moves into the panel's last line. The one-second `_tick` must still refresh it without a full repaint: give that line an id and set its text by script.
- Delete `net_prem_only_group` and `net_prem_with_group` with their tests. "Plot this group" is `net_prem_group_symbols`.

- [ ] **Step 1: Failing tests:** `test_unread_payload_says_loading`; `test_read_but_absent_payload_says_never_published`; `test_pick_ignores_unknown_payloads` (`"NOPE"`, `{}`, `None`, `["SPY", "QQQ"]`, a 10,000-character string: state and settings unchanged); `test_a_saved_selection_over_the_limit_is_cut_and_not_rewritten`; `test_selection_is_per_page` (two renders); `test_skew_is_the_default_on_both_origins`; `test_a_saved_dollars_choice_still_wins`; `test_stale_line_updates_without_a_repaint`; `test_the_spotlight_is_remembered_between_repaints`.
- [ ] **Step 2:** Run: expect FAIL.
- [ ] **Step 3: Implement.** Replace the source-slice tests in `test_options_gamma.py` that name removed widgets (search for `np_all_btn`, `np_only_btn`, `np_boxes`, `np_status_lbl`) with tests of `np_apply` and `np_event_value`. Keep what each one guarded; list any guarantee that no longer applies in the commit message.
- [ ] **Step 4:** Lower `CEILINGS["pages.options.gamma"]` to the new size. Run the Task 0 suites: the failing set is unchanged.
- [ ] **Step 5: Commit** `feat(flow): Net Premium picks from its board; Skew % by default`.

---

### Task 8: Hold repaints during a replay

**Files:**
- Create: `webgui/pages/options/replay_hold.py` (pure)
- Modify: `webgui/pages/options/gamma.py`
- Test: `webgui/tests/test_replay_hold.py`, `webgui/tests/test_net_premium_flow.py`

**Interfaces:**
- `HOLD_SEC = 20`
- `class ReplayHold`: `start(now)`, `stop()`, `active(now) -> bool` (false once `HOLD_SEC` has passed), and `due`, set when a repaint was asked for while active. The clock is passed in.

**Changes in `render`:** one `ui.on("fx_replay")`: `on` starts the hold, `off` stops it and repaints if `due`; anything else is ignored. A repaint caused by new data asks the hold first. A repaint caused by the reader (pick, filter, scale, symbol, tab) stops the hold and paints at once. The one-second `_tick` paints when a hold has expired and one is due. Data is still read and stored while held; only the painting waits.

- [ ] **Step 1: Failing tests:** `test_a_held_repaint_is_painted_on_off`; `test_the_hold_expires`; `test_a_reader_change_ends_the_hold`; `test_nothing_due_nothing_painted`; `test_unknown_replay_payloads_are_ignored`; `test_hold_is_per_page`.
- [ ] **Step 2:** Run: expect FAIL.
- [ ] **Step 3: Implement.** Keep `render` within the Task 7 ceiling.
- [ ] **Step 4:** Run them with the Task 0 suites: the failing set is unchanged.
- [ ] **Step 5: Commit** `feat(flow): new data waits for a replay to finish`.

---

### Task 9: Switch Flow over and clear out the old panels

**Files:**
- Modify: `webgui/pages/options/gamma.py` (the Flow branch of `_render_view`), `webgui/pages/options/flow_panels.py`, `webgui/pages/options/theme.py` and `config/theme.toml` (retire `panel_from`)
- Test: `webgui/tests/test_flow_panels.py`, `test_flow_panels_status.py`, `test_theme_gamma.py`

- [ ] **Step 1:** Point the Flow branch at `flow_view.panel` and `flow_view.script`. Keep the `session_dte` fallback to `dte`.
- [ ] **Step 2:** Point `_PANEL_BG` at the flat `ground` and `_PANEL_SHADOW` at a hairline; Open Interest picks both up.
- [ ] **Step 3:** Delete `divergence_*`, `field_*`, `mode_toggle_html`, `toggle_js`, `scrub_js`, `_SCRUB_JS`, the pill, chip and rail helpers once `git grep` shows no reader. Keep what the new modules import (`ribbon_segments`, `declutter`, `_scale`, `_path`, `_broken_paths`, `_text`, the formatters) and `MODE_EVENT`, `FIELD_MODE_KEYS`, `normalize_mode`. Drop `panel_from` last (`theme.py` default and `_FLOW_KEYS`, `theme.toml`, the key list in `test_theme_gamma.py`). `panel_mid` and `panel_to` stay.
- [ ] **Step 4:** Delete the tests of deleted builders only when the same fact is tested on the new ones; list any that are not. Run the Task 0 suites and `test_desk_gauges.py` (it imports the allow-list helper from `test_flow_panels.py`: keep that helper there). The failing set is unchanged.
- [ ] **Step 5: Commit** `refactor(flow): the old Flow and Net Premium panels go`.

---

### Task 10: The page around the panels

**Files:**
- Modify: `webgui/pages/options/gamma.py`
- Test: `webgui/tests/test_net_premium_flow.py`, `test_gamma_public_page.py`

- [ ] **Step 1: Failing tests:** `test_heatmap_controls_are_hidden_on_flow` ("Level movement", the Spot style, the bar size) and still shown on the four Greek views; `test_the_projection_guide_is_not_on_this_page` and still on Dealer Positioning; `test_the_strip_has_no_session_word_on_this_page` and keeps it on Dealer Positioning; `test_open_flow_switches_tab_and_symbol`; `test_open_flow_refuses_a_symbol_not_on_offer`; `test_open_flow_on_the_website_goes_through_the_same_pick` (so the visitor limits count it).
- [ ] **Step 2:** Run: expect FAIL.
- [ ] **Step 3: Implement** in `_sync_spot_controls`, `status_strip_text(..., show_session=True)`, the expansion's build condition and one `ui.on("fx_net_prem_flow")` handler. Keep `render` within the Task 7 ceiling.
- [ ] **Step 4:** Run the Task 0 suites: the failing set is unchanged.
- [ ] **Step 5: Commit** `fix(flow): drop controls and a guide that did nothing on this page`.

---

### Task 11: Tour, help, manuals, whole suite

**Files:**
- Modify: `webgui/tours.py`, then `tools/build_tour_audio.py` (clips and `manifest.json`)
- Modify: `webgui/page_help.py` (the page's guide and its three group entries), `webgui/pages/guide.py` if its Net Premium sentence no longer fits
- Modify: `docs/manuals/user-guide/user-guide.md`, `docs/manuals/reference-guide/reference-guide.md` and their built HTML
- Modify: `docs/reference/website-vs-app-screens.md`, `docs/reference/config-files.md`, `docs/reference/webgui-shell.md`, `docs/webgui-routes.md`, `docs/CHANGELOG.md`

- [ ] **Step 1:** The step `net-premium-flow-symbols` marked the removed checkbox block, and the fragment cannot carry `data-tour`. Remove that step and describe the board, the spotlight and the Replay button in the chart step. The header step says more is "being spent on calls": reword it to today's volume at current prices. Update `test_page_help.py`'s expected sub-tab keys if the group entries go.
- [ ] **Step 2:** Rebuild the audio. It calls Microsoft's voice service, so it needs the network: run it on the dev machine and commit the clips. Run `test_tours.py`: PASS.
- [ ] **Step 3:** Correct each document in place. The page help says how the spotlight chooses its symbol. In the user guide, "The group tabs filter the tick-boxes, not the chart" is no longer true.
- [ ] **Step 4:** Run `test_page_help.py`, `test_docs_cover_the_ui.py`, `test_tours.py` and the manuals' own tests.
- [ ] **Step 5: Commit** `docs(flow): tour, help and manuals for the new Net Premium & Flow`.

**Then the whole suite:**

- [ ] **Step 6:** The full `webgui` suite and `shared/tests/test_cross_tier_mirrors.py`, `test_numeric.py`, `test_symbols.py`; the root `tests/`. The failing set equals the one recorded before Task 7.
- [ ] **Step 7:** `ruff` over the changed files. `git grep` for each deleted name: no reader left.
- [ ] **Step 8:** Fix what this turns up, one commit per cause.

---

### Task 12: See it, then hand it over

There is no dev environment. State in the CHANGELOG that the check was the page harness.

- [ ] **Step 1:** On `tools/ui_harness.py`, in the app's frame and with `--public`, at 1440, 1100 and the phone preset, for each of the four seeds, with the console open:
  - Net Premium: pick, remove, reach the limit, filter, "Plot this group", Clear, Reset, both scales, hover, Tab through the board across a repaint, replay to the end, replay and pick a row half-way, replay with new data arriving (reseed the fake bus).
  - Flow: hover both plots, the ladder, bracket and level lines following, a minute with no ladder, replay.
  - Both with "reduce motion" set.
  - Open Interest and Dealer Positioning: unchanged but for the flat ground on Open Interest.
- [ ] **Step 2:** With `[gamma]` call and put set to `#0000FF` and `#FF0000` in a scratch theme, then to the shipped pair: every figure is readable.
- [ ] **Step 3:** Compare with the "before" pictures. Put before and after, desktop and phone, in front of the owner with the design's three open calls. **Stop here for the owner's yes.**
- [ ] **Step 4:** After the yes: merge to `main`, push, and promote outside market hours with the CLAUDE.md command, verbatim, nothing after it:

  ```bash
  ssh vps2 'cd /home/administrator/dev && tools/promote.sh'
  ```

- [ ] **Step 5:** Open the live page once after the promote and once during the next session. Check that the first paint says "Loading", that picks and replay work on a phone over mobile data, and that the console is clean. Roll back with `--rollback` if a figure is wrong; a cosmetic fault goes in the next commit.
