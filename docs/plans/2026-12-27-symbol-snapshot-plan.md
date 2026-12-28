# Symbol Snapshot Implementation Plan (tiles, board, both origins)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the Symbol Dossier with a tile grid of held symbols and, per symbol, a 16:9 board matching the owner's `Tesla stock analysis.html`, filled from a new stored-figures database and the live views, on the app and the public site.

**Architecture:** `trade_svc` owns a new SQLite store of slow figures and publishes one cache view per symbol. `market_svc` adds the held symbols to its existing batched quote poll. Tier 1 serves the board as a raw HTML document whose script polls a JSON route; the route builds every figure and all four graphics (as SVG strings) in Python from Redis, so the script only swaps text and markup.

**Tech Stack:** Python 3.11, NiceGUI, FastAPI `HTMLResponse` / `JSONResponse`, SQLite, Redis through `shared.bus`, SEC EDGAR company facts, pytest.

**Spec:** [docs/plans/2026-12-27-symbol-snapshot-design.md](2026-12-27-symbol-snapshot-design.md). The owner's file is copied in Task 8 to `docs/plans/assets/symbol-snapshot-reference.html`.

**Not in this plan:** the nightly bull and bear case and the verdict (the cards are built here and stay empty), company logos (a tile and the top bar show the ticker's letters), a published one-year IV rank, tastytrade metrics. They get their own plan.

## Global Constraints

- Read the repo-root `CLAUDE.md` first. Every rule there binds every task.
- Tier 1 imports only what its allow-list names. The one addition is `shared.symbol_snapshot_config` (stdlib + `shared.config_toml` + `repo_paths` only), added to the list in `CLAUDE.md` and pinned by a test.
- No page, and neither `live_main` nor `frame`, may `import main`.
- Every tunable is a key in `config/symbol_snapshot.toml` with an entry in `webgui/config_schema.py`. No path or port literal: `repo_paths` only.
- A store takes `db_path=None` and resolves it at call time. Tests never open a live store or the network.
- The new store is kept in the nightly backup. Never add it to `DB_EXCLUDE`.
- Opening a board makes no Schwab call, no Claude call, and enqueues no command.
- No portfolio positions on either origin. No slider.
- A missing or non-finite figure is `None` in a payload and reads `No reading` on screen. Never zero. Guards come from `shared.numeric`.
- Prices, strikes, ratios, percentages and dollar totals print two decimals through `pages/fmt.py`.
- An index shows with no `$` (`shared.symbols.display_symbol`); everything behind the screen keeps Schwab's name.
- Screen words are whole words, not casual shortenings.
- The tile grid is built from `pages/ui_kit.py` and Tailwind classes; no `.style(...)`. The board document is a raw document and carries its own CSS.
- Green and red in the document are `theme.POS_HEX` / `theme.NEG_HEX`.
- Fonts are served by the app. Never link Google Fonts.
- Write test files with the editor, never a heredoc. Run each suite the way `docs/reference/testing.md` gives it, one suite at a time.
- Commit after each task, in this worktree only. Never run git in the prod checkout.

## Review Focus

1. **A typed or hostile `?symbol=`** (not held, lower case, `../x`, 200 characters): both routes answer the Not covered state and read no per-symbol key. Test in Task 9.
2. **A fund or index** (SPY, `$SPX`): no financials rows. The bottom-left card shows price performance, never empty revenue bars. Tests in Tasks 6 and 7.
3. **A company whose filings lack a tag** (no `Revenues`, or no debt tag): that figure is `None`, the others still store. Test in Task 3.
4. **Levels that are absent, untrusted or out of order** (net gamma 0 or missing, put wall above call wall, spot outside both walls): the stage draws what it has and never divides by a zero span. Test in Task 7.
5. **A cold or stale options feed, or a profile not yet stored**: the board still renders, each part says its own state. Tests in Task 6.

---

### Task 1: Configuration and paths

**Files:**
- Create: `config/symbol_snapshot.toml`, `shared/symbol_snapshot_config.py`
- Modify: `repo_paths.py`, `webgui/config_schema.py`, `CLAUDE.md` (allow-list line)
- Test: `shared/tests/test_symbol_snapshot_config.py`

**Interfaces:**
- Produces: `repo_paths.SYMBOL_SNAPSHOT_TOML`, `repo_paths.SYMBOL_PROFILE_DB` (`TRADE_SVC_DATA / "symbol_profile.db"`).
- Produces: `shared.symbol_snapshot_config.config() -> dict` (cached, read-only) and `reset_config()`, made with `toml_loader`. Keys and shipped values:

```toml
[scope]
exclude = ["$VIX"]
[refresh]
enabled = true
at = "06:50"            # Central, trading days
retry_min = 15
financials_after_days = 7
[performance]
periods_days = [21, 63, 126, 252]
[board]
poll_sec = 3
signals_shown = 3
alerts_shown = 3
revenue_years = 5
[stale]
price_sec = 60
levels_sec = 180
```

- [ ] **Step 1: Write the failing tests**

```python
def test_defaults_when_file_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(repo_paths, "SYMBOL_SNAPSHOT_TOML", tmp_path / "none.toml")
    cfg.reset_config()
    c = cfg.config()
    assert c["scope"]["exclude"] == ["$VIX"]
    assert c["board"]["poll_sec"] == 3
    assert c["refresh"]["at"] == "06:50"

def test_bad_value_falls_back(tmp_path, monkeypatch):
    # poll_sec = 0 and at = "25:99" each read as the default

def test_import_set_is_closed():
    # ast-parse the module: imports are a subset of
    # {"repo_paths", "shared.config_toml"} plus stdlib
```

- [ ] **Step 2: Run them, expect failure** (`module not found`).
- [ ] **Step 3: Implement** the loader, the two paths, the toml, and a `ConfigFile` entry in `config_schema.py` covering every key above.
- [ ] **Step 4: Run** this test and `webgui/tests/test_config_schema.py`; both pass.
- [ ] **Step 5: Commit** `feat(symbol): snapshot config and paths`.

### Task 2: The stored-figures store

**Files:**
- Create: `services/trade_svc/symbol_profile_store.py`
- Test: `services/trade_svc/tests/test_symbol_profile_store.py`

**Interfaces:**
- Produces:
  - `init_db(db_path=None) -> sqlite3.Connection` (Row factory, idempotent schema), `close_db(conn)`.
  - `put_profile(conn, symbol: str, fields: dict, day: str) -> None`, one row per symbol, replaced.
  - `put_financials(conn, symbol: str, rows: list[dict], day: str) -> None`, replaces that symbol's rows. A row: `{"period": "2024" | "TTM", "revenue", "net_income", "fcf", "cash", "debt"}`, any value `None`.
  - `put_performance(conn, symbol: str, rows: list[dict], day: str) -> None`. A row: `{"days": 21, "pct": 4.2}`.
  - `get(conn, symbol: str) -> dict | None` returning `{"symbol", "profile": {...}, "financials": [...], "performance": [...], "profile_day", "financials_day"}`.
  - `financials_day(conn, symbol) -> str | None`.
- Profile fields (all nullable): `name, exchange, kind ("stock"|"fund"|"index"), sector, industry, market_cap, pe, eps, beta, high52, low52, shares, gross_margin, operating_margin, net_margin, short_pct_float, eps_actual, eps_estimate`.

- [ ] **Step 1: Write the failing tests:** round trip of each put through `get`; a second `put_financials` replaces and does not append; `get` of an unknown symbol is `None`; a `None` figure comes back `None`, not `0`; `init_db` twice on one file keeps the rows.
- [ ] **Step 2: Run, expect failure.**
- [ ] **Step 3: Implement.** Three tables keyed by symbol (financials also by period, performance by days).
- [ ] **Step 4: Run, expect pass.** Also run the test that derives the backup's file list from `.gitignore`; the new file must be in it.
- [ ] **Step 5: Commit** `feat(trade_svc): symbol profile store`.

### Task 3: Financials from EDGAR company facts

**Files:**
- Create: `services/trade_svc/edgar_financials.py`
- Create: `services/trade_svc/tests/fixtures/companyfacts_small.json` (hand-made, a few facts per tag)
- Test: `services/trade_svc/tests/test_edgar_financials.py`

**Interfaces:**
- Consumes: `edgar_fundamentals._get`, `_ticker_map`, `cik_for`, `parse_annual_fcf`, and its annual-period window (`_MIN_YEAR_DAYS`, `_MAX_YEAR_DAYS`).
- Produces: `parse_financials(body: dict, years: int) -> list[dict]` (rows in Task 2's shape, oldest first, then `TTM` when four consecutive quarters exist) and `fetch(conn_edgar, symbol: str, years: int) -> list[dict] | None` (`None` when the company has no CIK or the request fails).
- Tag order, first present wins. Revenue: `RevenueFromContractWithCustomerExcludingAssessedTax`, `Revenues`, `SalesRevenueNet`. Net income: `NetIncomeLoss`. Cash: `CashAndCashEquivalentsAtCarryingValue`, `CashCashEquivalentsAndShortTermInvestments`. Debt: sum of `LongTermDebtNoncurrent` and `LongTermDebtCurrent`, else `LongTermDebt`, else `DebtInstrumentCarryingAmount`.

- [ ] **Step 1: Write the failing tests** on the fixture: five annual rows oldest first; revenue taken from the second tag when the first is absent; a company with no debt tag has `debt is None` and its revenue still present; an amended filing's later value for the same period wins; `TTM` absent with only three quarters; cash and debt read at the fiscal year end date (they are instants, not durations).
- [ ] **Step 2: Run, expect failure.**
- [ ] **Step 3: Implement.** Free cash flow per period comes from `parse_annual_fcf`, joined by period.
- [ ] **Step 4: Run, expect pass.**
- [ ] **Step 5: Commit** `feat(trade_svc): revenue, income, cash and debt from EDGAR`.

### Task 4: Daily refresh, publish and scheduler step

**Files:**
- Create: `services/trade_svc/symbol_profile.py`
- Modify: `services/trade_svc/scheduler.py` (a `profile_step` beside `earnings_step`, called from `loop`), `services/trade_svc/app.py` (publish at start)
- Test: `services/trade_svc/tests/test_symbol_profile.py`, additions to the scheduler's test file

**Interfaces:**
- Consumes: Task 1 config, Task 2 store, Task 3 `fetch`, `_proxy.schwab_client.get_fundamentals(symbol)` (raw Schwab `fundamental` dict), `short_interest.for_symbol`, `listed_stocks` for sector and industry, the proxy's daily price history.
- Produces:
  - `VIEW = "trade:symbol_profile"`; a symbol's view is `f"{VIEW}:{symbol}"`; `TILES_VIEW = "trade:symbol_tiles"`.
  - `held_symbols(bus) -> list[str]`: the symbols of the `options:matrix` view's rows, in its order, less `[scope] exclude`. Empty list when the view is absent.
  - `profile_fields(symbol, raw: dict | None, short: dict | None, listing: dict | None) -> dict` (pure). `kind` is `"index"` for a `$` symbol, `"fund"` when Schwab's asset type says ETF, else `"stock"`.
  - `performance_rows(closes: list[float], periods: list[int]) -> list[dict]` (pure).
  - `refresh(conn, symbols, *, today: str) -> int` (symbols stored). Financials are fetched only for `kind == "stock"` and only when `financials_day` is older than `financials_after_days`.
  - `publish(bus, conn, symbols) -> None`: `cache_set` each symbol's `get(...)` and the tiles view `{"symbols": [{"symbol", "name", "kind", "sector", "industry"}]}`, both `skip_unchanged=True` (so neither carries a timestamp).
  - `async profile_step(ev, bus, memo) -> None`: once per trading day at `[refresh] at`, retry after `retry_min`, never raises (the `earnings_step` shape).

- [ ] **Step 1: Write the failing tests:** `profile_fields` maps Schwab's `marketCap`, `peRatio`, `epsTTM`, `beta`, `high52`, `low52`, `sharesOutstanding`, `grossMarginTTM`, `operatingMarginTTM`, `netProfitMarginTTM`; a short-interest `0.0` from Schwab is `None`; `$SPX` is `index`; `performance_rows([100]*253 with last 110, [21, 252])` gives `10.0` for each; with fewer closes than a period that row's `pct is None`; `held_symbols` drops `$VIX`; `refresh` with a failing fundamentals call for one symbol still stores the others and calls `_degrade.degraded`; `publish` writes N+1 views; `profile_step` runs once per day and not on a holiday.
- [ ] **Step 2: Run, expect failure.**
- [ ] **Step 3: Implement.** Fan-out through `services/_parallel.parallel_map`, pool of 4. The run time sits before the open, outside the autoscan's fetch minutes.
- [ ] **Step 4: Run the trade service suite, expect pass.**
- [ ] **Step 5: Commit** `feat(trade_svc): daily symbol profile refresh and views`.

### Task 5: Held symbols on the Macro Board's quote poll

**Files:**
- Modify: `services/market_svc/handlers.py` (and `symbols.py` if the list is built there)
- Test: additions under `services/market_svc/tests/`

**Interfaces:**
- Consumes: `compute.fetch_raw_quotes(syms)`, `symbol_snapshot_config.config()["scope"]["exclude"]`, the `options:matrix` view for the held list.
- Produces: view `market:held_quotes`, payload `{"quotes": {symbol: {"last", "change", "change_pct"}}}`, written `skip_unchanged=True` on every poll.

- [ ] **Step 1: Read** how the poll builds its symbol list and how many `/quotes` requests one poll makes. The rule: the held symbols join an existing request. If the list is already split across requests by size, they join the last one; the request count per poll must not rise by more than one, and that case is written in the commit message.
- [ ] **Step 2: Write the failing tests:** with a fake `fetch_raw_quotes`, one poll publishes `market:held_quotes` for held symbols; a symbol missing from Schwab's answer is omitted, not zero; a non-finite `lastPrice` is omitted; the count of fetch calls per poll is unchanged; an absent matrix view publishes `{"quotes": {}}`.
- [ ] **Step 3: Run, expect failure. Implement. Run the market service suite, expect pass.**
- [ ] **Step 4: Commit** `feat(market_svc): held symbols ride the quote poll`.

### Task 6: The board's figures

**Files:**
- Create: `webgui/pages/snapshot_facts.py`
- Modify: `webgui/pages/symbol.py` (keep the pure builders and `VIEWS` helpers; nothing is deleted yet)
- Test: `webgui/tests/test_snapshot_facts.py`

**Interfaces:**
- Consumes: `symbol.structure_band`, `volatility_band`, `context_band`, `signal_band`, `flow_band`, `gex_freshness`, `earnings_line`, `bus_key`; `symbol_facts.cached_facts`, `context_facts`, `symbol_coverage`; `fmt`.
- Produces:
  - `VIEWS(symbol, *, public) -> tuple[str, ...]`: the live views the board reads (matrix, scan funnel, scan day, gex status, flow alerts, regime, bullbear, `market:held_quotes`, the symbol's profile view). No book view. On public the flow and news names go through `symbol.bus_key(view, public=True)`.
  - `held(symbol, matrix, exclude) -> bool`.
  - `board(symbol, d: dict, *, public: bool, now) -> dict` where `d` maps view name to payload or `None`. Returns:

```python
{"symbol": "TSLA", "state": "ok" | "not_covered",
 "as_of": "10:42:05 CT",
 "header": {"name", "sector_line", "price", "change", "tone",
            "low52", "high52", "range_pct", "metrics": [{"label", "value"}] * 5},
 "stage": {"title", "sub", "state": "live" | "stale" | "cold", "stamp",
           "levels": {"put_wall", "flip", "spot", "call_wall"},   # floats or None
           "bars": [{"label", "value", "lo", "hi", "kind": "move" | "signal"}],
           "context": [{"label", "value"}]},                        # regime, quadrant, momentum rank
 "left": {"kind": "revenue" | "performance" | "none", "title", "sub",
          "bars": [{"label", "value", "current": bool}], "rows": [{"label", "value", "tone"}]},
 "vol": {"title", "sub", "rank", "bars": [{"label", "value", "pct", "tone"}]},
 "flow": {"title", "big", "tone", "sub", "calls", "puts",
          "rows": [{"kind", "what", "tone", "when", "premium"}], "chip"},
 "bull": {"lines": [], "check": False, "date": ""},
 "bear": {"lines": [], "check": False, "date": ""},
 "reason": ""}
```

  - Title rules (fixed strings): stage `Price holds above the gamma flip` / `Price sits below the gamma flip` / `No dealer levels`, each followed, when a wall is known, by `, $X.XX under the call wall` or `, $X.XX above the put wall` (the nearer one). Volatility: `Volatility runs high` / `Volatility runs low` / `Volatility in line` from `symbol_facts.iv_vs_hv`. Flow: `Calls lead the flow` / `Puts lead the flow` / `Flow is balanced` / `No flow alerts today`. Left: `Revenue reaches $X` for a stock, `Price performance` otherwise.
  - `sector_line` is `Sector / Industry` from the profile; one of them alone when the other is missing; `""` when both are.
  - `flow.chip` is the next earnings line from `earnings_line`, or `""`.
  - `vol.bars` are implied volatility, historical volatility and `IV rank (1-year)`. The third reads a published view only; if no view the page may read carries the true one-year rank, its value is `None` (`No reading`). Tier 1 never imports `shared/iv_history.py`.
  - Price and change come from `market:held_quotes`; when the symbol is absent there, from the matrix row.

- [ ] **Step 1: Write the failing tests:** a full TSLA fixture gives the titles above with the reference file's numbers (`$393.52`, flip `388.50`, call wall `400` gives `, $6.48 under the call wall`); an unheld symbol gives `state == "not_covered"` and no other key is read; a fund's `left.kind == "performance"`; a symbol with no profile view has header metrics all `No reading` and still a stage; matrix view `None` gives `stage.state == "cold"`; a stale gex status gives `"stale"` with its stamp; `public=True` never reads a book view and drops a flow row the public filter hides; no `positions` key anywhere in the result; bars hold at most `signals_shown` signals and rows at most `alerts_shown` alerts, newest first; a `-999` or NaN input surfaces as `None`.
- [ ] **Step 2: Run, expect failure. Implement. Run, expect pass.**
- [ ] **Step 3: Commit** `feat(symbol): board figures from the live views and the store`.

### Task 7: The four graphics

**Files:**
- Create: `webgui/pages/snapshot_svg.py`
- Test: `webgui/tests/test_snapshot_svg.py`

**Interfaces:**
- Consumes: Task 6's `stage`, `left`, `vol`, `flow` dicts; `theme.POS_HEX`, `theme.NEG_HEX`.
- Produces, each returning one `<svg ...>` string with a fixed `viewBox` and percentage sizing:
  - `stage_svg(stage: dict) -> str`: a floor grid in perspective, an axis of round strikes spanning the levels and bars with a margin, four upright panes (put wall red, flip grey, last white, call wall green), one horizontal bar per `bars` entry from `lo` to `hi`, labels as SVG text. The projection is the 3x4 matrix in the reference file's script, held as a module constant; world x is `(price - mid) / span * K` so any symbol's range fits the same stage.
  - `bars_svg(left: dict) -> str`: upright bars with a top face, the `current` bar in the accent colour, value above and label below each.
  - `gauge_svg(rank: float | None) -> str`: a half ring filled to `rank` percent, the number and `Vol rank` inside; an empty ring and `No reading` for `None`.
  - `spheres_svg(calls: int, puts: int, cap: int = 10) -> str`: green then red circles with a highlight.

- [ ] **Step 1: Write the failing tests:** each result parses as XML; `stage_svg` with all four levels holds four pane groups (`data-level` attributes) in left-to-right order of price; with `flip` and both walls `None` it holds only the last-price pane and no exception; with `put_wall > call_wall` it still parses and both panes are present; with every level equal it does not divide by zero; a bar whose `lo == hi` has a positive width; `bars_svg` on a `performance` card draws negative bars downward in `NEG_HEX`; `gauge_svg(None)` contains `No reading`; `spheres_svg(5, 2)` has seven circles, `spheres_svg(40, 0)` has `cap`; no output contains `NaN` or `Infinity`; every text is escaped (a name with `&`).
- [ ] **Step 2: Run, expect failure. Implement. Run, expect pass.**
- [ ] **Step 3: Commit** `feat(symbol): stage, bars, gauge and flow drawn as SVG`.

### Task 8: The document, its assets and the app's routes

**Files:**
- Create: `docs/plans/assets/symbol-snapshot-reference.html` (the owner's file, copied from `C:\Users\john_\Desktop\Tesla stock analysis.html`)
- Create: `webgui/static/snapshot/` holding `bull.webp`, `bear.webp` and the six Barlow `woff2` files, each decoded from the reference file's data URLs by a one-off script kept in `tools/extract_snapshot_assets.py`
- Create: `webgui/pages/snapshot_doc.py`, `webgui/snapshot_routes.py`
- Modify: `webgui/main.py`
- Test: `webgui/tests/test_snapshot_doc.py`, `webgui/tests/test_snapshot_routes.py`, the route in `test_shell.py` and the auth-coverage test

**Interfaces:**
- Consumes: Task 6 `board`, `VIEWS`, `held`; Task 7; `bus_client.read`, `read_versions`; `shared.symbols.clean_symbol`.
- Produces:
  - `snapshot_doc.document(*, data_url: str, asset_base: str, poll_sec: int, pos_hex: str, neg_hex: str) -> str`: the reference file's grid, cards and CSS, with every figure an empty element carrying a `data-k` key, four `data-svg` holders, no slider, no script beyond one inline poller. The poller fetches `data_url + "&ver=" + last`, and on a changed answer sets `textContent` for each key and `innerHTML` for each holder.
  - `snapshot_routes.payload(raw_symbol, ver: str | None, *, public: bool) -> dict`: cleans the symbol, builds `ver` from `read_versions(VIEWS(...))`; returns `{"ver": ver, "unchanged": True}` when equal; else Task 6's board plus `"svg": {"stage", "left", "gauge", "spheres"}` and `"ver"`.
  - `snapshot_routes.register(app, *, base: str, public: bool) -> None` adding `GET {base}/board` (document), `GET {base}/board/data` (JSON), `GET {base}/assets/{name}` (a fixed whitelist of the eight files, long cache header).
  - `main.py` calls `register(app, base="/symbol", public=False)`.

- [ ] **Step 1: Write the failing tests:** the document has no `<input`, no `Test a price`, no `fonts.googleapis`, no `position`-named key, and one element per key the payload flattens to (walk Task 6's result and assert each key has a `data-k`); `payload("tsla", None)` equals `payload("TSLA", None)`; `payload` with the returned `ver` answers `unchanged` and reads no payload (count `bus_client.read` calls); `payload("../etc", None)` and a 200-character symbol give `state == "not_covered"`; an asset name off the whitelist is 404; the private routes are behind the login (the auth-coverage test lists them).
- [ ] **Step 2: Run, expect failure. Implement. Run, expect pass.**
- [ ] **Step 3: Verify by eye.** Start `tools/ui_harness.py` on a free port with a TSLA fixture carrying the reference file's numbers, open the board beside the reference file at 1600x900, and compare card by card. Fix spacing and colours until they match; reflections and floor shadows are not expected to. Stop the harness.
- [ ] **Step 4: Commit** `feat(symbol): the board document and its routes`.

### Task 9: The tile grid, the frame, and the public origin

**Files:**
- Modify: `webgui/pages/symbol.py` (`render` rewritten; the `dossier` path, `should_enqueue`, the news and position bands and their tests removed), `webgui/live_main.py`, `webgui/live_screens.py` (the screen's comment), `webgui/page_help.py`
- Create: `webgui/pages/snapshot_tiles.py`
- Test: `webgui/tests/test_snapshot_tiles.py`, updates to the existing symbol page tests, `test_no_inline_style.py`, the public-origin route tests

**Interfaces:**
- Consumes: `trade:symbol_tiles`, `market:held_quotes`, `options:matrix`, `shell.is_public()`, `shell.route_for`, `site_nav.framed_src`, `view_watch.watch_view`, `ui_guard`, `kit`.
- Produces:
  - `snapshot_tiles.rows(tiles_view, quotes_view, matrix, exclude) -> list[dict]` (pure): `{"symbol", "display", "name", "price", "change_pct", "tone"}` in held order; a tile still appears when its quote is missing, with `No reading`.
  - `symbol.render(symbol=None)`: with no symbol, the grid (each tile a link to the same route with `?symbol=`); with a held symbol, a Back to tiles control, a frame whose source is the origin's board route, and on the app only a row of links to Dealer Positioning, Scanner, Flow Alerts and Market News; with any other symbol, the Not covered message and the grid.
  - `live_main` calls `snapshot_routes.register(app, base="/ticker", public=True)`.

- [ ] **Step 1: Write the failing tests:** `rows` order and the missing-quote tile; `rows` drops `$VIX` and shows `SPX` for `$SPX`; the page source holds no `bus_client.request` and no `enqueue`; on the public process the links row is not built and the frame points at `/ticker/board`; the public data route never reads a private flow or news view (assert on the names passed to `read_versions`); `/ticker/board/data?symbol=NVDA` on a fake bus with no matrix answers 200 with a cold stage.
- [ ] **Step 2: Run, expect failure. Implement. Run the whole webgui suite, expect pass.** If nothing else sends the `dossier` command, remove `_cmd_dossier`, `options_svc/dossier.py` and their tests in the same commit, and run the options service suite; if something does, leave them and say so in the commit message.
- [ ] **Step 3: Verify by eye** in the harness: the grid, a tile click, Back, a fund's board, and the public mode.
- [ ] **Step 4: Commit** `feat(symbol): tiles and the snapshot board replace the dossier`.

### Task 10: Manuals and records

**Files:**
- Modify: `docs/manuals/` (User Guide and Reference Guide entries for the Symbol page; Technical Reference for where each figure comes from and how often it moves), `docs/webgui-routes.md`, `docs/CHANGELOG.md`, `CLAUDE.md` (one folder-map row for `symbol_profile.db`: kept, in the backup, never in `DB_EXCLUDE`), `docs/manuals/diagrams/make_diagrams.py` if a diagram names the dossier.

- [ ] **Step 1: Edit** each in place; remove every sentence about looking up a ticker the app does not hold, the Refresh button, and the position band.
- [ ] **Step 2: Run** `build_docs.py`, `tests/test_claude_md_size.py` and the full set of suites named in `docs/reference/testing.md`. Compare the failing set, which must be empty.
- [ ] **Step 3: Commit** `docs(symbol): the snapshot page in the manuals`.

## After the last task

Merge to `main` and promote only on the owner's word, outside market hours. The first run of the refresh on prod is the first real EDGAR and Schwab check: read the store afterwards and report, per held stock, which of revenue, net income, cash and debt came back empty.
