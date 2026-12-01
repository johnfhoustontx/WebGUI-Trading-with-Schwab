# Rescue button on an at-risk Portfolio trade: implementation plan

**Goal:** an At risk option row on `/portfolio` gets a Rescue button that opens
a dialog with the ranked rescue menu, each order copyable as ThinkorSwim text.

**Architecture:** `portfolio_svc` publishes a `rescue_spec` on each eligible
option row; the page sends it on `cmd:options` as `rescue_adhoc` with
`slot = "portfolio"`; `options_svc` answers on `cache:options:rescue:portfolio`;
the page draws the existing candidate cards in a dialog and writes each
card's ThinkorSwim text with a new pure module.

**Spec:** [the design](2026-12-01-portfolio-rescue-button-design.md)

## Global constraints

- Tier 1 imports no engine; no account number or hash in a view.
- Page kit only, Tailwind classes only, no `:g`, two-decimal prices.
- Config values in `config/portfolio.toml [rescue]`, catalogued in
  `webgui/config_schema.py`.
- Nothing is sent to Schwab.

## Review focus

1. A row with fractional or zero contracts, or no opening price: no spec, no button.
2. A second click before the first answer lands: the dialog never shows the
   older trade's menu (version gate plus the symbol check).
3. A candidate leg priced 0.00 (the engine's "no price"): no Copy button.
4. A roll whose opening leg sits on another expiry: the two orders split
   correctly and the open is tagged `(Weeklys)` by its own date.
5. An unknown `slot`: answered on the ad-hoc key, never a new key.

## Tasks

### 1. Config: `[rescue]`
- `shared/portfolio_config.py`: `DEFAULTS["rescue"] = {"enabled": True,
  "verdicts": ["At risk"]}`; `rescue() -> dict`, verdicts validated against
  `NOTIFY_VERDICTS` in any letter case.
- `config/portfolio.toml`: the `[rescue]` section. `webgui/config_schema.py`:
  two fields.
- Test: `shared/tests/` beside the existing portfolio-config tests.

### 2. Service: the spec on the row
- Create `services/portfolio_svc/rescue_spec.py`: `spec_for(group) -> dict | None`
  (pure). Strategy map and signed `entry_credit` as the design says;
  `quantity` a whole number of contracts or None.
- `progress.attach`: after `option_cells`, when `[rescue]` is on and the
  verdict is listed, set `rescue_spec` and `rescue_title` on the option row.
- Tests: `services/portfolio_svc/tests/test_rescue_spec.py`, and an attach
  test in `test_progress.py` (At risk gets it, Behind does not, off removes it).

### 3. Service: the slot
- `handlers.run_rescue_adhoc(bus, spec, slot="adhoc")`; `RESCUE_SLOTS =
  ("adhoc", "portfolio")`; `_cmd_rescue_adhoc` reads `args["slot"]`.
- Test in `services/options_svc/tests/`: each slot's key, and an unknown slot.

### 4. Page: ThinkorSwim text
- Create `webgui/pages/options/tos_rescue.py`: `held_legs(spec)`,
  `orders(spec, candidate) -> [{"label", "text"}]` (0, 1 or 2 entries), built
  on `tos_order.structure`.
- Test: `webgui/tests/test_tos_rescue.py` (close, partial close, roll, narrow,
  single, unpriced leg, no-order card).

### 5. Page: column, button, dialog
- `rescue.render_candidate_card(..., footer=None)`.
- `portfolio.py`: `rescue` column and slot, widths, the dialog, the poll.
- Tests in `webgui/tests/test_portfolio.py`; update the width test.

### 6. Verify, then the manuals
- Suites: shared, portfolio_svc, options_svc, portfolio-analyzer, webgui.
- `tools/ui_harness.py` render of `/portfolio` with a fake At risk row.
- `page_help.py`, User Guide, Reference Guide, `docs/webgui-routes.md`,
  `docs/CHANGELOG.md`.
