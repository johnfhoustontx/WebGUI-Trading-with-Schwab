# Review button on every Portfolio trade: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Review button on every Holdings option row that runs one Claude
review over a code-built, code-priced menu of moves (loss-side and gain-side)
and shows Claude's picks with ThinkorSwim copy text.

**Architecture:** portfolio_svc puts `review_spec` on each readable row;
options_svc's new `trade_review` command gathers the rescue advisory, the
dossier, headlines and regime (handler), adds gain-side moves
(`gain_moves.py`, pure), writes facts and checks Claude's reply
(`trade_review.py`, pure), and caches `cache:options:trade_review`. The page
opens a dialog and polls for its `request_id`.

**Tech Stack:** Python 3.11, NiceGUI, Redis bus, pytest, Claude (Sonnet) via
`claude_cli` / the API.

**Spec:** `docs/plans/2026-12-02-portfolio-trade-review-design.md`

## Global Constraints

- Model `claude-sonnet-5`; never Opus.
- New options_svc modules import nothing from `compute` (its line count can only fall).
- Tier 1: page kit only, Tailwind classes only, no engine import.
- Every tunable in `config/portfolio.toml [review]` + `webgui/config_schema.py`.
- No account number or hash in any cache view.
- Nothing is sent to Schwab: copy buttons only.

## Review Focus

1. Claude's text holds a figure not in the facts -> the reply is withheld, the moves show in engine order, `note` says why.
2. Claude names a move id that is not listed, or one twice -> dropped; zero valid picks with valid text -> still `ok`, read shown, menu in engine order.
3. A losing trade -> no gain moves, Close keeps its stop wording.
4. A roll-in whose new short would be in the money, or whose strike is not in the chain -> not offered.
5. Two quick clicks on different rows -> only the answer whose `request_id` matches the open dialog is painted.

---

### Task 1: `[review]` config

**Files:** Modify `config/portfolio.toml`, `shared/portfolio_config.py`,
`webgui/config_schema.py`; Test `shared/tests/test_portfolio_config.py`.

**Produces:** `portfolio_config.review() -> {"enabled": bool, "model": str,
"engine": "claude_code"|"api", "max_picks": int 1..5, "news_days": int 1..14,
"news_max": int 0..10, "roll_steps": int 1..3}`; shipped `True,
"claude-sonnet-5", "claude_code", 3, 3, 5, 2`.

- [ ] Tests `test_the_shipped_review_settings`, `test_review_settings_bad_values_take_defaults` (out-of-range int, non-bool enabled, unknown engine, blank model -> that key's default).
- [ ] Implement, add the section and schema entries; run `shared/tests/test_portfolio_config.py` and `webgui/tests/test_config_schema.py`.

### Task 2: `review_spec` on every readable row

**Files:** Modify `services/portfolio_svc/progress.py`; Test `services/portfolio_svc/tests/test_progress.py`.

**Produces:** `progress.review_cells(group, row, settings) -> dict` ->
`{"review_spec": {**spec_for(group), "title", "verdict", "verdict_detail"}}`
or `{}` (disabled / unreadable). Called in `attach` beside `rescue_cells`.

- [ ] Tests: every verdict gets one; disabled -> `{}`; unreadable group -> `{}`; `attach` puts it on an On track row that has no `rescue_spec`.

### Task 3: gain-side moves (`services/options_svc/gain_moves.py`)

**Produces:** `gain_moves.moves(spec, mark, price_leg, steps) -> list[dict]`
(rescue card shape, `apply_kind "advisory"`), and
`gain_moves.reword_for_gain(candidates, pnl) -> list[dict]` (copies; Close ->
"Close now and keep the gain", partial close -> "Take part off: close k of n").
`mark = {"current_underlying", "current_value", "unrealized_pnl", "dte"}`.

- [ ] Tests: PCS winner rolls in 1 and 2 widths (strikes, net credit, four legs, new max loss = width*100*qty - (entry + new credit)*100*qty); stops at the money; skipped strike with no price; CCS mirror; NAKED_PUT roll-in; LONG_CALL roll-up takes cash out with new max loss = new price*100*qty; losing trade -> `[]`; IC / butterfly -> `[]`.

### Task 4: facts, call and check (`services/options_svc/trade_review.py`)

**Produces:** `facts(spec, advisory, moves, dossier, headlines, regime, today) -> list[str]`;
`numbers_in(text) -> set[str]`; `check(reply, facts, move_ids, max_picks) -> (ok, cleaned, bad)`;
`review(spec, advisory, moves, dossier, headlines, regime, client, settings, request_id, today) -> dict`
(the cached answer); `headlines_for(feed_payload, symbol, days, limit, now) -> list[str]`.

- [ ] Tests: facts carry the trade line, P&L line, each `Mn` line; `numbers_in("$1,250.00 and 42%")` == {"1250", "42"}; a reply citing a fact's figure passes, one citing 2.35 not in facts fails naming "2.35"; unknown / repeated move ids dropped and picks capped; `review` with a fake client builds `ok` true with picks resolved to moves, with `client=None` gives `ok` false + note + engine order; advisory error -> `ok` false with the engine's sentence.

### Task 5: the `trade_review` command

**Files:** Modify `services/options_svc/handlers.py`; Test `services/options_svc/tests/test_handlers_trade_review.py`.

- [ ] `CACHE_TRADE_REVIEW = "cache:options:trade_review"`, event `events:options:trade_review`; `@_command("trade_review")` -> `run_trade_review(bus, spec, request_id)`; add to `SLOW_LANE` and `_REPLAY_GUARDED`.
- [ ] Test with monkeypatched `compute.compute_rescue_adhoc`, `compute._make_leg_pricer`, `dossier.build_dossier`, the client factory: the view holds the echoed `request_id` and the picks.

### Task 6: the page

**Files:** Modify `webgui/pages/portfolio.py`; Test `webgui/tests/test_portfolio.py`.

**Produces:** `review_request(row, request_id) -> dict|None`;
`review_answers(answer, request_id) -> bool`.

- [ ] The last column's slot holds Review (`v-if="props.row.review_spec"`) and Rescue; widths still sum to 100.
- [ ] Dialog: title, note line, spinner, read, watch, picks (why + rescue card + copy buttons), "Every other move (n)" and "What Claude was given (n)" expansions.
- [ ] Tests for the two pure functions and the slot; harness check in a browser.

### Task 7: documents

- [ ] User Guide, Reference Guide, Technical Reference, `page_help.py`, `docs/webgui-routes.md`, CHANGELOG; rebuild the manuals; run the four suites.
