# Futures Gamma (/ES, /NQ) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** /ES and /NQ dealer gamma (walls, flip, net GEX, heatmap) built from tastytrade's futures-option stream, collected through the Globex week, and shown on Dealer Positioning and the Desk's dealer panel.

**Architecture:** /ES and /NQ become two more symbols in the existing gamma system (design approach A). The proxy answers `/chains?symbol=/ES` from a banded, front-month tastytrade chain in Schwab's shape with the contract's own multiplier; the options service collects them on their own cadence and session date into `gex_history.db`; the matrix and the gamma symbol list carry them only while `[futures] gamma = "show"`, so Tier 1 needs no new switch.

**Tech Stack:** Python 3.11, FastAPI proxy, DXLink websocket (existing `dxlink_feed`), SQLite, NiceGUI, pytest.

**Spec:** `docs/plans/2026-12-18-dual-feed-market-data-design.md`, section "Futures gamma: /ES and /NQ" and its subsection "After step 0" (decisions 10-19). Part 1 (`docs/plans/2026-12-18-dual-feed-market-data-plan.md`) is built and on `main`.

## Global Constraints

- Ships inert: `config/feeds.toml [futures] gamma = "off"`. With `off`, no futures subscription, no futures poll, no futures row anywhere, and every existing output is byte-identical.
- Futures need the tastytrade runtime running (`mode` = `shadow` or `on`); they do not depend on the equity symbols being moved.
- /ES and /NQ are tastytrade-only: never sent to Schwab, never filled with stale data; no data = absent row, said on the page.
- Only options whose underlying is the front-month future, by `shared/futures.front_month` (`config/symbols.toml [futures] roll_days_before_expiry`).
- Strike band: every strike within `[futures] band_pct` = 5 (plus or minus 5% of the future's price), expiries over `[window] days` (7). Re-centre at the daily contract-list refresh and when the price moves more than `[futures] recentre_pct` = 2 from the band's centre.
- `[tasty] max_subscriptions_per_session` 20000 → 24000 (never above 25000). Futures subscribe on the `[assign]` (normal) connections. A futures chain that does not fit is not subscribed at all (logged), never half.
- Cadence: every `[futures] day_interval_min` = 1 minute 07:00-16:00 CT; every `[futures] night_interval_min` = 5 minutes from 17:00 CT to `[futures] night_end` = "07:00" the next trading day. Globex bounds (Sunday 17:00 CT to Friday 16:00 CT, daily halt 16:00-17:00, CME holidays) in `config/sessions.toml [windows.futures_collection]`.
- Session date: a minute at or after 17:00 CT belongs to the next trading day (Sunday night → Monday). Zone-aware (America/Chicago), never a fixed UTC offset.
- Multiplier: each formula reads the contract's own `multiplier`; 100 when absent. The tastytrade futures chain sets it from tastytrade's instrument data (`/instruments/futures`), never a table in code. A Schwab chain's numbers must not change.
- Names: stored and shown as `/ES` and `/NQ`. `shared.symbols.SYMBOL_RE` is NOT widened; `config/symbols.toml [futures] gamma_symbols = ["/ES", "/NQ"]` is an exact allow-list `clean_symbol` also accepts.
- Not in this build: flow alerts, net premium, the Opening Scalp, the public Gamma page's list, folding /ES into `$SPX`, and the market reports (their collector lives outside this repo, in `~/neuralstrike-reports` on vps2; adding /ES and /NQ walls to the Sunday Globex report is a follow-up once `show` is on).
- Repo rules (CLAUDE.md): configurable by default (every tunable in config + `webgui/config_schema.py`); Tier 1 imports only its allow-list; Tailwind-first, page kit, theme tokens; `_degrade.degraded` on a swallowed exception; no secret in logs, `/health`, fixtures or docs; never a `D:\` path or port literal; tests write with the editor, never a heredoc; never `pytest services` across several suites.

## Review Focus

1. **The Sunday open and the daily halt.** A poll at 16:30 CT, a poll on Saturday, and a poll on a CME holiday must not run; the first minute after Sunday 17:00 is Monday's session. Test owner: Task 2 (`test_futures_window_*`), Task 8 (`test_futures_gex_due_*`).
2. **The quarterly roll.** On the roll date the chain moves to the next contract and drops the old one's options; options on the expiring contract never mix into the new one's chain. Test owner: Task 4 (`test_chain_holds_only_front_month_options`), Task 5 (`test_roll_moves_subscriptions`).
3. **A fast overnight move.** The band re-centres when the price has moved more than `recentre_pct`; it never subscribes before it has a price. Test owner: Task 5 (`test_band_waits_for_a_price`, `test_band_recentres_after_move`).
4. **A Schwab chain through the multiplier change.** Every GEX/charm/DEX/vanna/drift output for a Schwab-shaped chain equals the pre-change value exactly. Test owner: Task 3 (`test_schwab_chain_numbers_unchanged`).
5. **The archive and retention across 17:00.** A futures session is never cut at the cash close or at midnight; the nightly archive and the 5-session retention count futures sessions by the futures session date. Test owner: Task 7 (`test_archive_keeps_futures_session_whole`).

---

### Task 1: Count the futures in the band, raise the cap (operator gate)

**Files:**
- Modify: `tools/tasty_check.py`
- Modify: `config/feeds.toml`, `shared/feeds_config.py`, `webgui/config_schema.py` (the `[futures]` table's `band_pct` only, and the cap)
- Test: `schwab-proxy/tests/test_fixtures_sanitized.py`, `shared/tests/test_feeds_config.py`

**Interfaces:**
- Produces: `tasty_check.band_count(nested, price, band_pct, today, days, underlying) -> int` (contracts with strike within ±band_pct% of price, expiring in the window, on `underlying`); `feeds_config.section("futures")` with `band_pct` (5). `[tasty] max_subscriptions_per_session` = 24000.

- [ ] **Step 1: Failing tests**

```python
def test_band_count_keeps_strikes_inside_the_band():
    es = json.loads((FIXTURES / "nested_futures_ES.json").read_text())
    n_all = tc.band_count(es, 6000.0, 100, dt.date(2026, 12, 18), 30, "/ESH7")
    n_band = tc.band_count(es, 6000.0, 0.5, dt.date(2026, 12, 18), 30, "/ESH7")
    assert n_all > n_band > 0

def test_band_count_skips_other_underlyings():
    es = json.loads((FIXTURES / "nested_futures_ES.json").read_text())
    assert tc.band_count(es, 6000.0, 100, dt.date(2026, 12, 18), 30, "/ESZ6") == 0

def test_cap_is_24000():               # shared/tests/test_feeds_config.py
    assert fc.section("tasty")["max_subscriptions_per_session"] == 24000

def test_futures_band_default():
    assert fc.section("futures")["band_pct"] == 5
```

- [ ] **Step 2: Run, expect FAIL** — `cd schwab-proxy && python -m pytest tests/test_fixtures_sanitized.py -q` and `python -m pytest shared/tests/test_feeds_config.py -q` from the repo root.
- [ ] **Step 3: Implement.** `band_count` in `tasty_check.py`. In `main`: for `/ES` and `/NQ` (product codes `ES`, `NQ`), fetch `/instruments/futures?product-code=<code>` and `/futures-option-chains/<code>/nested`; take the active-month future's `streamer-symbol` and its live price from the 60-second listen (subscribe both futures in the listen), print `band_count` for each and add them to the `[assign]` group's total against `room_split(...) * cap`. With `--record`, save `instruments_futures_ES.json`, `instruments_futures_NQ.json`, `nested_futures_ES.json`, `nested_futures_NQ.json` (through `sanitize`). Print the futures instrument's multiplier field name and value (expected `notional-multiplier`; print every key containing `multiplier`). Cap 24000 in `feeds.toml`, `DEFAULTS`, schema help ("Never more than 25,000"). `[futures] band_pct = 5` in all three.
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Commit** `feat(feeds): count futures inside the band; cap 24,000`.
- [ ] **Step 6: OPERATOR GATE.** After promote, the operator runs `tools/tasty_check.py --record <dir>` on vps2 after the close and pastes the output. Execution stops here until (a) the `[assign]` + futures total fits `3 x 24,000`, and (b) the recorded `nested_futures_ES.json` / `instruments_futures_ES.json` (and NQ) are copied, sanitized, into `schwab-proxy/tests/fixtures/tasty/`, replacing the hand-made `nested_futures_ES.json`. If (a) fails, the operator picks a smaller `band_pct` before Task 4. `test_every_fixture_parses_and_is_clean` must pass on the new files.

### Task 2: Futures config, the allow-list and the Globex calendar

**Files:**
- Modify: `config/feeds.toml`, `shared/feeds_config.py` (`[futures]`: `gamma`, `recentre_pct`, `day_interval_min`, `night_interval_min`, `night_end`)
- Modify: `config/symbols.toml` (`[futures] gamma_symbols`), `shared/symbols.py`
- Modify: `config/sessions.toml` (`[windows.futures_collection]`), `shared/market_calendar.py`
- Modify: `webgui/config_schema.py`
- Test: `shared/tests/test_feeds_config.py`, `shared/tests/test_symbols.py`, `shared/tests/test_market_calendar_futures.py` (new)

**Interfaces:**
- Produces:
  - `feeds_config.futures_gamma() -> str` (`"off"` / `"collect"` / `"show"`; anything else is `"off"`).
  - `shared.symbols.futures_gamma_symbols() -> tuple[str, ...]` (`("/ES", "/NQ")`); `clean_symbol` returns a member unchanged and still refuses any other slashed string.
  - `market_calendar.in_futures_window(now) -> bool` (Globex: Sun 17:00 → Fri 16:00 CT, not 16:00-17:00 daily, not a CME holiday; holidays from `[windows.futures_collection] holidays`, default the NYSE list).
  - `market_calendar.futures_session_date(now) -> date` (at or after 17:00 CT → the next trading day; else today).
  - `market_calendar.futures_session_bounds(d) -> (datetime, datetime)` (zone-aware: the calendar day before `d` at 17:00 CT, `d` at 16:00 CT).
  - `market_calendar.futures_interval_min(now) -> int` (`day_interval_min` from 07:00 to 16:00 CT, else `night_interval_min`).

- [ ] **Step 1: Failing tests** (`test_market_calendar_futures.py`; all times `America/Chicago`)

```python
def test_futures_window_sunday_open():
    assert not mc.in_futures_window(ct(2026, 12, 20, 16, 59))  # Sunday
    assert mc.in_futures_window(ct(2026, 12, 20, 17, 0))

def test_futures_window_daily_halt():
    assert not mc.in_futures_window(ct(2026, 12, 21, 16, 30))
    assert mc.in_futures_window(ct(2026, 12, 21, 17, 0))

def test_futures_window_friday_close_and_saturday():
    assert not mc.in_futures_window(ct(2026, 12, 18, 16, 0))
    assert not mc.in_futures_window(ct(2026, 12, 19, 12, 0))

def test_futures_window_holiday():
    assert not mc.in_futures_window(ct(2026, 12, 25, 10, 0))

def test_futures_session_date_after_17_is_next_trading_day():
    assert mc.futures_session_date(ct(2026, 12, 20, 18, 0)) == date(2026, 12, 21)
    assert mc.futures_session_date(ct(2026, 12, 18, 17, 30)) == date(2026, 12, 21)
    assert mc.futures_session_date(ct(2026, 12, 21, 9, 0)) == date(2026, 12, 21)

def test_futures_session_bounds_monday():
    a, b = mc.futures_session_bounds(date(2026, 12, 21))
    assert (a.weekday(), a.hour, b.hour) == (6, 17, 16)

def test_futures_interval():
    assert mc.futures_interval_min(ct(2026, 12, 21, 7, 0)) == 1
    assert mc.futures_interval_min(ct(2026, 12, 21, 15, 59)) == 1
    assert mc.futures_interval_min(ct(2026, 12, 21, 17, 0)) == 5
    assert mc.futures_interval_min(ct(2026, 12, 22, 6, 59)) == 5
```

```python
def test_futures_gamma_ships_off(): assert fc.futures_gamma() == "off"
def test_futures_gamma_bad_value_is_off(monkeypatch): ...  # "yes" -> "off"
def test_clean_symbol_accepts_only_listed_futures():
    assert symbols.clean_symbol("/ES") == "/ES"
    assert symbols.clean_symbol("/es") == "/ES"
    assert symbols.clean_symbol("/CL") is None
    assert symbols.clean_symbol("/ES/../x") is None
```

- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement** the accessors and config with the values in Global Constraints. `[windows.futures_collection]`: `open_day = "sun"`, `open = "17:00"`, `close_day = "fri"`, `close = "16:00"`, `halt_start = "16:00"`, `halt_end = "17:00"`. Every new key gets a `config_schema.py` field. `shared/symbols.py` reads `gamma_symbols` from `symbols.toml` as it reads `roll_days_before_expiry` (no new import).
- [ ] **Step 4: Run, expect PASS**, plus `webgui/tests/test_config_schema.py` and the Tier-1 import pins (`webgui/tests/test_*_tier1.py`).
- [ ] **Step 5: Commit** `feat(futures): config, allow-list and the Globex calendar`.

### Task 3: The contract multiplier in the gamma math

**Files:**
- Modify: `options-scanner/gamma_tool.py` (every `100` that is a contract multiplier: GEX, charm, DEX, vanna, drift, `project_0dte_*`, `calc_gamma_acceleration`, `dealer_hedge_shares` callers)
- Modify: any copy of those formulas in `services/options_svc/compute.py` and its sibling modules (find with `grep -n "\* 100\b\|100 \*" `); NOT `iv_pct / 100.0`
- Test: `options-scanner/tests/test_contract_multiplier.py` (new)

**Interfaces:**
- Produces: `gamma_tool.contract_multiplier(contract: dict) -> float` (the contract's `multiplier` when a finite number > 0, else 100.0).

- [ ] **Step 1: Failing tests**

```python
def test_multiplier_default_100():
    assert gt.contract_multiplier({}) == 100.0
    assert gt.contract_multiplier({"multiplier": "x"}) == 100.0
    assert gt.contract_multiplier({"multiplier": 50}) == 50.0

def test_schwab_chain_numbers_unchanged():
    chain = _load_schwab_fixture()          # an existing options-scanner chain fixture
    before = _golden()                      # values captured from the code at BASE, stored in the test
    assert gt.calc_gex_from_chain(chain) == before["gex"]   # and charm, dex, vanna, drift

def test_futures_multiplier_scales_gex():
    chain = _with_multiplier(_load_schwab_fixture(), 50)
    assert net(gt.calc_gex_from_chain(chain)) == pytest.approx(net(before) * 0.5)
```

Capture the golden values by running the functions at BASE before editing (paste them into the test as literals).
- [ ] **Step 2: Run, expect FAIL** (`contract_multiplier` missing; the 50 test fails).
- [ ] **Step 3: Implement** — replace each multiplier literal with `contract_multiplier(c)` for the contract being summed.
- [ ] **Step 4: Run** the new test, then the whole options-scanner suite and options_svc suite. Expect PASS with no other change.
- [ ] **Step 5: Commit** `feat(gamma): each contract's own multiplier, 100 when absent`.

### Task 4: The futures chain from the stream

**Files:**
- Create: `schwab-proxy/tasty_futures.py`
- Modify: `schwab-proxy/tasty_chain.py`
- Test: `schwab-proxy/tests/test_tasty_futures.py` (new), `schwab-proxy/tests/test_tasty_chain.py`

**Interfaces:**
- Consumes: Task 1's recorded fixtures (their real field names win over anything written here); `shared.futures.front_month(root, today)`.
- Produces:
  - `tasty_futures.Front` (dataclass: `symbol` e.g. `/ES`, `code` e.g. tastytrade's `/ESH7`, `streamer` e.g. `/ESH27:XCME`, `multiplier` float).
  - `tasty_futures.front(symbol, instruments_payload, today) -> Front | None` (the instrument matching `front_month`; `None` when absent or without a usable multiplier).
  - `tasty_chain.Contract` gains `underlying: str | None = None` (the expiration's underlying symbol).
  - `tasty_chain.parse_nested(payload, roots=None, underlying=None)` keeps only contracts on `underlying` when given.
  - `tasty_chain.build_chain(..., multiplier=100.0)` writes `multiplier` on every contract row.

- [ ] **Step 1: Failing tests**

```python
def test_front_picks_the_roll_rule_month(): ...        # 2026-12-18 -> the March contract
def test_front_reads_multiplier_from_instruments(): assert f.multiplier == 50.0  # /ES; 20.0 for /NQ
def test_front_none_without_multiplier(): ...
def test_chain_holds_only_front_month_options():
    cs = tc.parse_nested(nested_es, underlying=front.code)
    assert cs and all(c.underlying == front.code for c in cs)
def test_build_chain_writes_the_multiplier():
    chain = tc.build_chain("/ES", {}, cs, book, underlying_streamer=front.streamer,
                           today=TODAY, multiplier=50.0)
    assert {r[0]["multiplier"] for m in (chain["callExpDateMap"], chain["putExpDateMap"])
            for s in m.values() for r in s.values()} == {50.0}
def test_equity_build_chain_unchanged(): ...           # default multiplier still 100.0
```

- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement.** No futures table in code: the multiplier and streamer symbol come only from the instruments payload.
- [ ] **Step 4: Run** the proxy suite. Expect PASS.
- [ ] **Step 5: Commit** `feat(proxy): build a front-month futures chain from the stream`.

### Task 5: Banded futures subscriptions

**Files:**
- Modify: `schwab-proxy/chain_subscriptions.py`
- Test: `schwab-proxy/tests/test_futures_subscriptions.py` (new)

**Interfaces:**
- Consumes: Task 4 (`Front`, `parse_nested(..., underlying=)`), Task 2 (`band_pct`, `recentre_pct`).
- Produces: `ChainSubscriptions.ensure_futures(symbol, today, front, price) -> bool` (subscribes the future's underlying events always; when `price` is a finite number > 0, subscribes the options of `front` within ±band_pct% over the window, all or nothing on the normal connections; re-selects when `abs(price - centre) / centre * 100 > recentre_pct` or the day or `front.code` changed; returns `False` with no option subscribed when `price` is absent). `ChainSubscriptions.band_centre(symbol) -> float | None`.

- [ ] **Step 1: Failing tests**

```python
def test_band_waits_for_a_price():
    assert subs.ensure_futures("/ES", TODAY, front, None) is False
    assert only_underlying_subscribed(feed)
def test_band_subscribes_strikes_inside_band(): ...
def test_band_recentres_after_move():               # 6000 -> 6130 (>2%): reselects; 6060: keeps
def test_band_all_or_nothing_when_full():          # FakeFeed(limit) refuses part -> rolled back, False, logged
def test_roll_moves_subscriptions():               # front.code changes -> old options unsubscribed
def test_nested_failure_backs_off_for_futures(): ...
```

- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement**, reusing `ensure`'s all-or-nothing, rollback and backoff machinery (do not copy it).
- [ ] **Step 4: Run** the proxy suite.
- [ ] **Step 5: Commit** `feat(proxy): banded, re-centring futures subscriptions`.

### Task 6: The proxy answers /ES and /NQ

**Files:**
- Modify: `schwab-proxy/feeds_runtime.py` (nested fetcher: `/futures-option-chains/<code>/nested` and `/instruments/futures?product-code=<code>` for a futures symbol, cached for the day; `chains()` for a futures symbol; the tick keeps futures warm while `futures_gamma() != "off"`; `state()["futures"]`)
- Modify: `schwab-proxy/feed_router.py` only if routing needs it (a futures symbol is never routed to Schwab)
- Modify: `webgui/pages/status.py` (`feeds_view`: a futures line per symbol: subscribed / waiting / not subscribed, band centre, contracts)
- Test: `schwab-proxy/tests/test_feeds_runtime_futures.py` (new), `webgui/tests/test_status.py`

**Interfaces:**
- Produces: `GET /chains?symbol=/ES` → the Task 4 chain with `"feed": "tastytrade"`, header `X-Feed: tastytrade`; 503 (never Schwab, never stale) when `futures_gamma()` is `off`, the runtime is not running, the chain is not warm, or it is older than `[futures] stale_sec` (60, config + schema). `/health` `feeds.futures = {symbol: {state, centre, contracts, front}}`.

- [ ] **Step 1: Failing tests**

```python
def test_futures_chain_served_from_stream(): ...
def test_futures_never_sent_to_schwab(): ...          # Schwab fake asserts no call for "/ES"
def test_futures_503_when_off(): ...
def test_futures_503_when_cold_or_stale(): ...
def test_off_mode_unchanged(): ...                    # mode off: /chains?symbol=SPY identical to before
def test_status_shows_futures_lines(): ...
```

- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the proxy suite and `webgui/tests/test_status.py`.
- [ ] **Step 5: Commit** `feat(proxy): /ES and /NQ chains from tastytrade only`.

### Task 7: The futures session in the gamma store and the archive

**Files:**
- Modify: `options-scanner/gex_history_db.py` (every reader that bounds a day by `_today_local_unix_range` / `_local_unix_range` takes the symbol into account: a futures symbol uses `market_calendar.futures_session_bounds`; `purge_keep_sessions` counts futures sessions by futures session date)
- Modify: `tools/archive_gex.py` / `options-scanner/gex_archive.py` (a futures session archived whole, by its session date, only after its 16:00 CT close)
- Test: `options-scanner/tests/test_futures_sessions_store.py` (new)

**Interfaces:**
- Produces: `gex_history_db.session_range(symbol, d=None) -> (int, int)` (unix seconds; the equity range is exactly today's `_local_unix_range`).

- [ ] **Step 1: Failing tests**

```python
def test_equity_range_unchanged(): assert db.session_range("SPY", d) == db._local_unix_range(d)
def test_futures_range_starts_previous_evening(): ...      # Monday: Sunday 17:00 -> Monday 16:00
def test_load_today_futures_includes_overnight_rows(): ...
def test_purge_counts_futures_sessions(): ...
def test_archive_keeps_futures_session_whole(): ...        # rows 17:00 Sun .. 16:00 Mon in one archived session
```

- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement.** Equity paths must keep their current SQL and bounds exactly.
- [ ] **Step 4: Run** the options-scanner suite and `tools/` tests for the archive.
- [ ] **Step 5: Commit** `feat(gamma): futures sessions run 17:00 to 16:00 in the store and archive`.

### Task 8: Collecting /ES and /NQ

**Files:**
- Modify: `services/options_svc/scheduler.py` (a `futures_gex_due(now, last_slot)` gate and branch beside `gex_due`, never inside it)
- Modify: `services/options_svc/handlers.py` (`collect_futures_gex(bus)`: collect the futures symbols, then `publish_matrix`, `publish_gamma_symbols`, `refresh_gamma_current`)
- Modify: `services/options_svc/compute.py` only to pass the futures symbols through the existing collect path (new code in a sibling module; `compute.py`'s line ceiling only falls)
- Test: `services/options_svc/tests/test_futures_collection.py` (new)

**Interfaces:**
- Consumes: Task 2 (`futures_gamma`, `in_futures_window`, `futures_interval_min`, `futures_gamma_symbols`), Task 6 (the proxy route).
- Produces: `scheduler.futures_gex_due(now, last_slot) -> (bool, slot)`: False when `futures_gamma() == "off"` or outside `in_futures_window`; one slot per `futures_interval_min(now)` minutes, aligned to the clock (`:00, :05, ...` at night).

- [ ] **Step 1: Failing tests**

```python
def test_futures_gex_due_off_by_default(): ...
def test_futures_gex_due_every_minute_in_the_day(): ...
def test_futures_gex_due_every_five_minutes_at_night(): ...   # 17:00, 17:05; not 17:03
def test_futures_gex_due_not_in_halt_or_saturday(): ...
def test_equity_gex_due_unchanged(): ...
def test_collect_futures_writes_rows_with_feed_tastytrade(): ...   # fake proxy chain -> gex_history rows, feed column
def test_collect_futures_skips_a_503_without_a_row(): ...
```

- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement.** A futures poll never touches the equity symbols' collection, slot or 429 carry.
- [ ] **Step 4: Run** the options_svc suite.
- [ ] **Step 5: Commit** `feat(options): collect /ES and /NQ on the Globex cadence`.

### Task 9: The matrix and the gamma symbol list carry the futures

**Files:**
- Modify: `services/options_svc/compute.py` / its matrix sibling (`build_options_matrix` loads futures rows by the futures session date; a futures row carries the dealer fields and no flow/premium fields), `compute.gamma_symbol_options`
- Test: `services/options_svc/tests/test_futures_matrix.py` (new)

**Interfaces:**
- Produces: `cache:options:matrix` rows for `/ES` and `/NQ` and `cache:options:gamma_symbols` members `/ES`, `/NQ` ONLY while `futures_gamma() == "show"`; the public Gamma key (`public_gamma.SYMBOLS_KEY`) never gets them in this build.

- [ ] **Step 1: Failing tests**

```python
def test_matrix_has_no_futures_unless_show(): ...      # off and collect: absent
def test_matrix_futures_row_overnight(): ...           # 21:00 CT: row from the futures session date
def test_futures_row_has_no_flow_fields(): ...
def test_gamma_symbols_add_futures_only_when_show(): ...
def test_public_gamma_symbols_never_have_futures(): ...
def test_matrix_snapshot_contract_still_validates(): ...
```

- [ ] **Step 2: Run, expect FAIL.**  **Step 3: Implement.**  **Step 4: Run** options_svc.  **Step 5: Commit** `feat(options): futures in the matrix and the gamma list when shown`.

### Task 10: Dealer Positioning shows /ES and /NQ

**Files:**
- Modify: `webgui/pages/options/gamma.py` (and its helpers) so a futures symbol renders: the heatmap and history over its 17:00-16:00 session; a note "Futures options, strikes within 5% of the price" (band from the payload, never a literal); panels with no futures data (flow, premium) hidden, not zero; the dropdown order keeps `/ES` after `$SPX` and `/NQ` after `$NDX`
- Modify: `services/options_svc/handlers.py` `refresh_gamma_current` payload: `banded_pct`, `feed` for a futures symbol
- Modify: `webgui/page_help.py`
- Test: `webgui/tests/test_gamma_futures.py` (new)

- [ ] **Step 1: Failing tests** — `test_futures_symbol_in_dropdown_order`, `test_band_note_from_payload`, `test_no_flow_panels_for_futures`, `test_page_help_mentions_futures`, `test_overnight_axis_spans_session` (a payload with 18:00-15:59 rows draws one session).
- [ ] **Step 2: Run, expect FAIL.**  **Step 3: Implement** (Tailwind classes, page kit, `gamma.palette`; `gamma.render`'s size ceiling only falls: new code in a sibling module).  **Step 4: Run** the webgui suite (no edits while it runs).  **Step 5: Commit** `feat(gamma page): /ES and /NQ`.

### Task 11: The Desk's dealer panel has six rows

**Files:**
- Modify: `config/news.toml [desk]` (`dealer_symbols = ["$SPX", "SPY", "/ES", "$NDX", "QQQ", "/NQ"]`), `shared/news_config.py`, `webgui/config_schema.py`
- Modify: `webgui/pages/desk.py` (`DESK_SYMBOLS` → `news_config.desk_dealer_symbols()`; the panel's fixed height follows the list's length)
- Test: `webgui/tests/test_desk_dealer_rows.py` (new or extend the Desk tests)

**Interfaces:**
- Produces: `news_config.desk_dealer_symbols() -> tuple[str, ...]` (default the six above; a non-string entry dropped).

- [ ] **Step 1: Failing tests**

```python
def test_dealer_rows_order_six():
    rows = desk.dealer_rows(matrix_with(["$SPX", "SPY", "/ES", "$NDX", "QQQ", "/NQ"]), False)
    assert [r["symbol"] for r in rows] == ["$SPX", "SPY", "/ES", "$NDX", "QQQ", "/NQ"]

def test_dealer_rows_without_futures_is_today_four():
    rows = desk.dealer_rows(matrix_with(["$SPX", "SPY", "$NDX", "QQQ"]), False)
    assert [r["symbol"] for r in rows] == ["$SPX", "SPY", "$NDX", "QQQ"]

def test_desk_symbols_from_config(monkeypatch): ...
```

- [ ] **Step 2: Run, expect FAIL.**  **Step 3: Implement.**  **Step 4: Run** the webgui suite.  **Step 5: Commit** `feat(desk): /ES and /NQ beside their index and ETF`.

### Task 12: Docs and manuals

**Files:** `docs/reference/config-files.md` (every new key), `docs/webgui-routes.md` (Dealer Positioning, Desk), `docs/manuals/user-guide/user-guide.md`, `reference-guide.md`, `technical-reference.md` (cadence, band, multiplier, session date), `api-reference.md` (`/chains?symbol=/ES`, `/health feeds.futures`), `docs/dev-prod-environments.md` §14 (the futures rollout), `docs/CHANGELOG.md`; rebuild with `docs/manuals/build_docs.py` (keep only the manuals whose source changed); one CLAUDE.md line only if an invariant changed (the futures session date is one: a timezone-aware 17:00 boundary).

- [ ] **Step 1:** write; **Step 2:** `webgui/tests` manual and page-help tests, `tests/test_claude_md_size.py`; **Step 3:** commit `docs: futures gamma`.

### Task 13: Rollout (operator)

1. Promote after 15:20 CT. Run Task 1's gate if not run yet.
2. `[futures] gamma = "collect"` (Settings → Configuration → Market-data feeds) with `mode` at `shadow` or `on`; proxy restart only if the mode was `off`.
3. For one Globex week: compare /ES walls and flip with a trading platform's futures-option gamma; read the Status page's futures lines; measure `gex_history.db` growth.
4. `[futures] gamma = "show"`: Dealer Positioning and the Desk show them.
