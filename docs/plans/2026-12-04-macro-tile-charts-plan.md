# Macro Board tile charts Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Hovering a Macro Board tile for 500 ms opens a popup with its existing text plus a TradingView chart (5-minute bars, today), and an Expand button that opens TradingView's full chart in a new window.

**Architecture:** A new config file maps each tile to a TradingView symbol. `market_svc` attaches `chart_symbol` to each tile and a `chart` settings block to `cache:market:dashboard`, so Tier 1 gains no new import. The page swaps each tile's `ui.tooltip` for a hover-opened `ui.menu` (the new-highs pattern), and creates the chart iframe only while a popup is open.

**Tech Stack:** Python 3.11, NiceGUI (`ui.menu`, `ui.element("iframe")`), TradingView's embeddable chart (iframe URL, no script), `shared.config_toml.toml_loader`, pytest.

**Spec:** `docs/plans/2026-12-04-macro-tile-charts-design.md`

## Global Constraints

- Tier 1 (`webgui/`) imports nothing new: everything the page needs travels in `cache:market:dashboard`.
- Tailwind classes only; no `.style()`, no inline `style=`. Buttons through `kit.button`. Every handler and timer wrapped in `guard` / `guard_async`.
- Never `ui.html` for the chart (it strips iframes); `ui.element("iframe")` with `.props(...)`.
- Defaults: `enabled = true`, `interval = "5"`, `theme = "dark"`, `hover_delay_ms = 500`, `timezone = "America/Chicago"`.
- At most ONE chart iframe exists per page at any time; closing a popup removes its iframe. The 2 s repaint never touches an open popup's iframe.
- A tile with no TradingView equivalent gets `chart_symbol: None` and a text-only popup; never a guessed symbol.
- Config loaders return defaults for a missing file/key/bad value and never raise. Every key gets a `webgui/config_schema.py` field.
- Python for tests in this worktree: `"D:/WebGUI Trading with Schwab/.venv/Scripts/python.exe"` (written `$PY` below).
- Manuals change in the same branch: `webgui/page_help.py`, `docs/manuals/user-guide/user-guide.md`, `docs/manuals/reference-guide/reference-guide.md`, `docs/webgui-routes.md`, `docs/CHANGELOG.md`.

## Review Focus

1. **Pointer sweeps across the board** — passing over tiles in under 500 ms opens nothing and creates no iframe. Test: Task 3 `test_leave_before_delay_opens_nothing`.
2. **Moving from tile into popup** — the popup must not close in the gap between tile and popup (the new-highs `_NH_LEAVE_SEC` grace). Test: Task 3 `test_pointer_inside_popup_keeps_it_open`.
3. **A second tile opened while one is open** — the first popup closes and its iframe is removed (one frame rule). Test: Task 3 `test_opening_a_second_popup_closes_the_first`.
4. **A futures tile after a quarterly roll** — `/ES[H27]` must still map (key on the root `/ES`, not the display). Test: Task 2 `test_futures_map_by_root_across_a_roll`.
5. **An old payload with no `chart` block / no `chart_symbol`** (service not yet restarted after promote) — the page treats it as charts off and shows text popups, never raises. Test: Task 3 `test_chart_settings_absent_means_off`.

---

### Task 1: Config file and loader

**Files:**
- Create: `config/market_charts.toml`, `shared/market_charts_config.py`, `shared/tests/test_market_charts_config.py`
- Modify: `repo_paths.py` (add `MARKET_CHARTS_TOML = REPO_ROOT / "config" / "market_charts.toml"` beside `NEW_HIGHS_TOML`), `webgui/config_schema.py` (new `_MARKET_CHARTS` ConfigFile, added to the files tuple at ~line 4196)

**Interfaces:**
- Produces: `shared.market_charts_config.load() -> dict` with keys `enabled: bool`, `interval: str`, `theme: str` ("dark"|"light"), `hover_delay_ms: int` (0..5000), `timezone: str`, `symbols: dict[str, str]` (tile key → TradingView name; `""` = no chart). `reset_cache()`.

- [ ] **Step 1: Write failing tests** in `shared/tests/test_market_charts_config.py`:
  - `test_defaults_when_file_missing` (monkeypatch the path to a missing file): `load()["hover_delay_ms"] == 500`, `["interval"] == "5"`, `["theme"] == "dark"`, `["enabled"] is True`.
  - `test_bad_values_fall_back`: `hover_delay_ms = -3` → 500; `hover_delay_ms = 99999` → 500; `theme = "neon"` → "dark"; `interval = ""` → "5".
  - `test_symbols_keep_only_strings`: `{"VIX": "CBOE:VIX", "X": 3, "Put/Call": ""}` → `{"VIX": "CBOE:VIX", "Put/Call": ""}`.
  - `test_shipped_file_maps_the_index_and_futures_tiles`: the tracked file maps `VIX`, `SPX`, `NDX`, `/ES`, `/NQ`, `/YM`, `/RTY`, `$DXY` to non-empty names and `$ADVN-$DECN`, `Put/Call`, `Net Prem`, `BIG10` to `""`.
- [ ] **Step 2: Run** `$PY -m pytest shared/tests/test_market_charts_config.py -v` from repo root — expect FAIL (module missing).
- [ ] **Step 3: Implement** `shared/market_charts_config.py` on the `shared/new_highs_config.py` pattern (`toml_loader(MARKET_CHARTS_TOML, DEFAULTS, label="market_charts.toml")`, cleaning per key with `shared.numeric.finite`). Write `config/market_charts.toml` with a header comment in the house style (what it does, read on every poll, no restart; the free widget delays futures and CBOE indices) and a `[symbols]` table. Keys are the tile's `display`, except futures, keyed by root (`/ES`). Entries: every `$`-index and futures tile in `services/market_svc/symbols.py` (`VIX`, `VIX1D`, `VIX3M`, `SKEW`, `DSPX`, `MGTN`, `SPX`, `NDX`, `$ADVN`, `$DECN`, `$TICK`, `$DXY`, `/ES`, `/NQ`, `/YM`, `/RTY`, plus any others found there), and `""` for `$ADVN-$DECN`, `Put/Call`, `Net Prem`, `BIG10`. **Confirm every TradingView name resolves** with the TradingView MCP `mcp-tv-search-symbols` tool (or tradingview.com search); a name that does not resolve ships as `""` with a comment saying so. Add the `_MARKET_CHARTS` ConfigFile (`restart=()`; fields `enabled` bool, `interval` choice of `"1","5","15","30","60"`, `theme` choice, `hover_delay_ms` int ms 0..5000 step 50, `timezone` text, `symbols.*` text). Quote keys with `$` / `/` the way `scalp.toml`'s per-symbol tables do.
- [ ] **Step 4: Run** the new test plus `cd webgui && $PY -m pytest tests/test_config_schema.py tests/test_config_editor.py -q` — expect PASS.
- [ ] **Step 5: Commit** `feat(market): config/market_charts.toml for the tile charts`.

### Task 2: market_svc attaches the chart symbol and settings

**Files:**
- Modify: `services/market_svc/compute.py` (`_tile_base`, `build_dashboard`), `shared/contracts/market.py` (`MarketDashboard`: add `chart: dict = {}`)
- Test: `services/market_svc/tests/test_compute.py`

**Interfaces:**
- Consumes: `market_charts_config.load()` (Task 1).
- Produces: `compute.chart_symbol(entry: dict, cfg: dict) -> str | None`; each tile dict gains `chart_symbol`; the payload gains `chart: {"enabled", "interval", "theme", "hover_delay_ms", "timezone"}`.

Rule for `chart_symbol`: `None` if `cfg["enabled"]` is false. Key = `entry.get("future_root") or entry["display"]`. If the key is in `cfg["symbols"]`: the value, or `None` when it is `""`. Otherwise, a `kind == "quote"` entry whose `quote_symbol` matches `^[A-Z][A-Z.]{0,5}$` → that quote symbol. Anything else → `None`.

- [ ] **Step 1: Write failing tests:**
  - `test_plain_ticker_passes_through`: SPY entry → `"SPY"`; XLE (label "Energy") → `"XLE"`.
  - `test_mapped_index`: VIX with `{"VIX": "CBOE:VIX"}` → `"CBOE:VIX"`.
  - `test_futures_map_by_root_across_a_roll`: `symbols.symbol_map(date(2026, 12, 20))` and `symbol_map(date(2027, 3, 1))` `/ES` entries both → `"CME_MINI:ES1!"` with `{"/ES": "CME_MINI:ES1!"}`.
  - `test_blank_mapping_and_unmapped_dollar_symbol_mean_no_chart`: `Put/Call` → `None`; an unmapped `$FOO` quote → `None`; spread and basket entries → `None`.
  - `test_disabled_means_no_symbols`: `enabled=False` → every tile `chart_symbol is None`.
  - `test_payload_carries_chart_settings`: `build_dashboard(...)["chart"] == {"enabled": True, "interval": "5", "theme": "dark", "hover_delay_ms": 500, "timezone": "America/Chicago"}` with defaults, and `MarketDashboard.model_validate(payload).chart` keeps it.
- [ ] **Step 2: Run** `$PY -m pytest services/market_svc/tests/test_compute.py -v` from repo root — expect FAIL.
- [ ] **Step 3: Implement** `chart_symbol`; `build_dashboard` loads the config once per call (add an optional `charts_cfg=None` parameter so tests pass a dict) and sets `t["chart_symbol"]` in `_tile_base`'s caller; add `chart` to the returned dict; add the contract field.
- [ ] **Step 4: Run** the whole `services/market_svc/tests` suite and `shared/contracts/tests` — expect PASS.
- [ ] **Step 5: Commit** `feat(market): tiles carry their TradingView symbol`.

### Task 3: Pure chart helpers for the page

**Files:**
- Create: `webgui/pages/market_chart.py`, `webgui/tests/test_market_chart.py`

**Interfaces:**
- Produces (all pure):
  - `chart_settings(payload: dict | None) -> dict` — the payload's `chart` block cleaned; `{"enabled": False, ...defaults}` when absent or malformed.
  - `chart_url(symbol: str, settings: dict) -> str` — the TradingView embed URL: `https://s.tradingview.com/widgetembed/?` + urlencoded `symbol`, `interval`, `theme`, `timezone`, `style=1`, `hidesidetoolbar=1`, `hidetoptoolbar=1`, `saveimage=0`, `locale=en`, and the parameter that limits the view to today's session (confirmed in Task 5's browser check).
  - `expand_url(symbol: str) -> str` — `https://www.tradingview.com/chart/?symbol=` + urlencoded symbol.
  - `popup_has_chart(tile: dict, settings: dict) -> bool` — `settings["enabled"]` and a non-empty `tile.get("chart_symbol")`.
  - `class PopupState` — the open/close rules, with no NiceGUI in it (the webgui suite has no page-test fixture, so the rules are tested here and the page only obeys them):
    - `enter(key) -> int` — pointer reached a tile; returns a token for the delayed open.
    - `due(key, token) -> str | None` — called after the delay: if the pointer is still on `key` and `token` is current, marks `key` open and returns the key that was open before (to close and clear), else returns `None` **and opens nothing**. Use the sentinel `""` for "opened, nothing to close"; `None` for "do not open".
    - `leave(key)` — pointer left the tile; invalidates a pending token.
    - `set_inside(key, inside: bool)` — pointer entered / left the popup.
    - `should_close(key) -> bool` — after the leave grace: `key` is open and the pointer is on neither the tile nor its popup.
    - `closed(key)` — record that `key` closed; `open_key` property.

- [ ] **Step 1: Write failing tests:** `test_leave_before_delay_opens_nothing` (`t = s.enter("SPY"); s.leave("SPY"); s.due("SPY", t) is None; s.open_key is None`); `test_stale_token_opens_nothing` (enter, leave, enter again → the first token's `due` is `None`, the second's opens); `test_opening_a_second_popup_closes_the_first` (open SPY, then enter + due QQQ → returns `"SPY"`, `open_key == "QQQ"`); `test_pointer_inside_popup_keeps_it_open` (open, `leave`, `set_inside(True)` → `should_close` False; `set_inside(False)` → True); `test_chart_settings_absent_means_off` (None, `{}`, `{"chart": "x"}` → `enabled False`, `hover_delay_ms 500`); `test_chart_url_encodes_symbol` (`"CME_MINI:ES1!"` appears as `CME_MINI%3AES1%21`, `interval=5`, `theme=dark`, `timezone=America%2FChicago` present); `test_expand_url` (`expand_url("CBOE:VIX") == "https://www.tradingview.com/chart/?symbol=CBOE%3AVIX"`); `test_popup_has_chart` (symbol + enabled → True; `None` symbol → False; disabled → False).
- [ ] **Step 2: Run** `cd webgui && $PY -m pytest tests/test_market_chart.py -v` — expect FAIL.
- [ ] **Step 3: Implement** with `urllib.parse.urlencode` / `quote` (stdlib only; module imports nothing outside stdlib).
- [ ] **Step 4: Run** — expect PASS.
- [ ] **Step 5: Commit** `feat(market): chart URL helpers for the tile popup`.

### Task 4: The hover popup on the page

**Files:**
- Modify: `webgui/pages/market.py` (`_build_tile` ~line 784, `_build_card` ~802, the state dict, a new `_tile_wire`)
- Test: `webgui/tests/test_market.py` (source-level guards only; behaviour is Task 3's `PopupState` plus Task 5's browser check)

**Interfaces:**
- Consumes: Task 3 helpers and `PopupState`; `tile["chart_symbol"]`, `payload["chart"]`.
- Produces: `state["popups"][display] = {"menu", "slot", "symbol"}` and one `state["popup_state"] = PopupState()` per page.

Behaviour: each tile gets a `ui.menu().props('no-parent-event anchor="bottom left" self="top left"').classes(f"ns-app {theme.CARD}")` in place of `ui.tooltip`. Inside: the description, or the holdings card built at build time exactly as now (so `_paint_cards` keeps repricing it); then, when `popup_has_chart`, an empty `slot` column and `kit.button("Expand", icon="open_in_new", on_click=...)` running `ui.navigate.to(expand_url(sym), new_tab=True)`. Wiring (all `guard` / `guard_async`): tile `mouseenter` and `click` → `token = ps.enter(key)`, `await asyncio.sleep(settings["hover_delay_ms"] / 1000)`, `prev = ps.due(key, token)`; if `prev is None` stop; if `prev` close that menu and clear its slot; fill this slot with `ui.element("iframe").props(f'src="{chart_url(sym, settings)}" frameborder="0"').classes("w-[400px] h-[220px] border-0")`; open the menu. Tile `mouseleave` → `ps.leave(key)`, sleep `_NH_LEAVE_SEC`, `if ps.should_close(key)` close. Popup box `mouseenter` / `mouseleave` → `ps.set_inside`, and on leave close. Every close clears the slot and calls `ps.closed(key)`. `_update` / `_paint_cards` never touch `state["popups"]`. The card's `delay=250` goes.

- [ ] **Step 1: Write failing source-level tests** in `test_market.py`:
  - `test_tiles_no_longer_use_tooltips`: `market.py`'s source has no `ui.tooltip(t.get("description"` and no `delay=250`.
  - `test_chart_frame_is_built_only_on_open`: the string `ui.element("iframe")` occurs exactly once in `market.py`, inside the function that opens a popup (check with `ast`: its enclosing `FunctionDef` name is the open handler's).
  - `test_repaint_never_touches_popups`: `ast` walk — neither `_update` nor `_paint_cards` references `popups`.
- [ ] **Step 2: Run** `cd webgui && $PY -m pytest tests/test_market.py -v` — expect the new tests to FAIL.
- [ ] **Step 3: Implement** as described; reuse `_NH_LEAVE_SEC`.
- [ ] **Step 4: Run** `test_market.py`, `test_market_chart.py`, `test_no_inline_style.py`, `test_ui_kit_guard.py`, `test_shell.py` — expect PASS.
- [ ] **Step 5: Commit** `feat(market): hover a tile for its TradingView chart`.

### Task 5: Browser check and manuals

**Files:**
- Modify: `webgui/page_help.py` (Market Dashboard guide), `docs/manuals/user-guide/user-guide.md`, `docs/manuals/reference-guide/reference-guide.md`, `docs/webgui-routes.md` (`/market`), `docs/CHANGELOG.md`; `webgui/pages/market_chart.py` only if the URL needs a fix.

- [ ] **Step 1: Seed and run the harness**: write a seed JSON in the scratchpad with `market:dashboard` built by `compute.build_dashboard` from fake quotes, then `$PY tools/ui_harness.py market --seed <seed> --port 9591` (confirm the port is free first); repeat with `--public` on another port.
- [ ] **Step 2: In the browser**, hover SPY, VIX, `/ES`, `$DXY` and Put/Call. Pass = nothing opens before ~0.5 s; moving from the tile into the popup keeps it open; opening a second tile closes the first and leaves one iframe in the page (check with `document.querySelectorAll('iframe').length`); the open chart does not reload across two repaints (re-seed the view with a new SPY price); each mapped tile shows a dark 5-minute chart of TODAY only; Put/Call shows text only; Expand opens tradingview.com's chart for the right symbol in a new tab; a fund tile still shows its holdings above the chart. If the range is not today, fix `chart_url`'s range parameter and its test, then re-check. Screenshot one mapped tile for the record. Stop both harnesses.
- [ ] **Step 3: Update the manuals**: the hover delay, the chart and its delay on futures and CBOE indices, Expand, which tiles have no chart, and the new Settings → Configuration file. CHANGELOG entry dated 2026-12-04.
- [ ] **Step 4: Run** `cd webgui && $PY -m pytest tests/test_docs_cover_the_ui.py tests/test_page_help.py -q` (plus the full webgui suite once, with no edits during the run) — expect PASS.
- [ ] **Step 5: Commit** `docs(market): the tile chart in the guides`.
