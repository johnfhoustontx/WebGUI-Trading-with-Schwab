# Two Market-Data Feeds (Schwab + tastytrade) Implementation Plan — Part 1 of 2

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The proxy answers `/chains` for an assigned set of symbols from tastytrade's DXLink stream in Schwab's exact JSON shape, each feed takes over the other's symbols on failure, and the gamma history and alert record note which feed produced each row.

**Architecture:** Everything new lives inside the proxy process (`schwab-proxy/`, :8100). tastytrade auth, a DXLink client holding the latest events per contract, a subscription manager, a pure chain builder, health trackers and a router sit in front of the existing `market_store.Gateway`. Consumers keep calling `/chains` and `/quotes` unchanged. Ships `mode = "off"`.

**Tech Stack:** Python 3.11, FastAPI (proxy), `websockets==16.0` and `requests` (both already in `requirements.lock`), sqlite3, pytest.

**Spec:** [docs/plans/2026-12-18-dual-feed-market-data-design.md](2026-12-18-dual-feed-market-data-design.md) (approved 2026-12-18). Read it before any task.

**Scope split.** The design has two parts. **This plan is Part 1:** the dual feed for the equity and index symbols, failover, the feed column, and rollout steps 0–4. **Part 2, /ES and /NQ futures gamma** (the design's "Futures gamma" section, rollout steps 5–6), gets its own plan **after** Task 4's check tool shows futures-option Greeks and Summary arriving on the operator's token. Part 2 depends on Part 1's `dxlink_feed`, `tasty_chain` and router, and its own design facts (FOP streamer symbols, multiplier field) are unverified until then.

## Global Constraints

- tastytrade credentials come only from the environment: `TASTY_CLIENT_ID`, `TASTY_CLIENT_SECRET`, `TASTY_REFRESH_TOKEN` (stack `.env`, never `.env.live`). Never logged, never in a cache view, never on Tier 1, never in a test fixture.
- Every tastytrade HTTP request sends `User-Agent: neuralstrike-proxy/1.0`.
- Token endpoint: `POST https://api.tastyworks.com/oauth/token`, JSON body `grant_type="refresh_token"`, `refresh_token`, `client_secret`. Access token lives 15 minutes; renew at 10. Quote token (`GET /api-quote-tokens` → `data.token`, `data["dxlink-url"]`) lives 24 hours; renew at 20, and on any DXLink `UNAUTHORIZED`.
- Auth failures back off exponentially from 1 minute to `[tasty] auth_backoff_max_min` (60); never a tight retry loop (an IP block lasts about 8 hours).
- DXLink caps: at most 5 sessions; the proxy's own cap `max_subscriptions_per_session` = 20,000; normal running uses `[tasty] sessions` = 2; the rest are failover reserve. A subscription past the cap is refused and logged, never sent.
- Chain window for a tastytrade symbol: every strike, every expiry from today to `[window] days` = 7.
- A contract with no Greeks event yet is **left out** of a built chain, never zero-filled. `mark` = `shared.quotes.mid`. `volatility` in percent like Schwab's.
- A 429 from Schwab is never a feed failure.
- Config: `config/feeds.toml`, read per request (no restart), loader returns defaults on a missing file / key / bad value and never raises; every key catalogued in `webgui/config_schema.py`.
- Modes `off` / `shadow` / `on`; ships `off`. In `off` nothing connects to tastytrade and nothing is constructed.
- Swallowed exceptions in guards of 15+ lines call `_degrade.degraded("<area>")` or the proxy's equivalent counter; tests never reach the network (fake sockets and fake HTTP only); no new dependency.
- The `feed` value is `"schwab"` or `"tastytrade"`; NULL in a store means Schwab.
- Tests (proxy): `cd schwab-proxy && <venv>/python -m pytest tests -q`. In a worktree `<venv>` is the main checkout's `.venv` by absolute path (docs/reference/testing.md). Compare the failing **set** with a run on `main` before the task.

## Review Focus

1. **Events arrive in pieces.** A contract's Quote often lands before its Greeks or Summary. Expected: the contract is absent from the built chain until it has Greeks; with Greeks but no Summary, `openInterest` is 0 and the chain is marked not warm. Test: Task 5 `test_contract_without_greeks_is_left_out`, Task 6 `test_symbol_warm_needs_greeks_and_summary`.
2. **A quote token expires mid-session.** Expected: one reconnect with a new token, subscriptions restored, the live book kept, no failover unless it stays down past `tasty_grace_sec`. Test: Task 3 `test_unauthorized_reauths_and_resubscribes`.
3. **A Schwab chain with a few `-999` contracts.** Expected: no failover below `bad_greeks_pct` (50%). Test: Task 7 `test_some_bad_greeks_is_not_down`.
4. **A proxy restart mid-session.** Expected: owners come from config again, switch counts reset, tastytrade symbols are answered by Schwab until their windows are warm (no empty answers). Test: Task 8 `test_cold_tasty_symbol_is_answered_by_schwab`.
5. **Expiry keys and days to expiry across the date line.** Expected: map keys `YYYY-MM-DD:<dte>` with `dte` counted in Central time from the request day, identical to Schwab's for the same expiry. Test: Task 5 `test_expiry_keys_match_schwab`.

---

### Task 1: The config file and its loader

**Files:**
- Create: `config/feeds.toml`, `shared/feeds_config.py`, `shared/tests/test_feeds_config.py`
- Modify: `webgui/config_schema.py` (a `feeds.toml` entry beside `marketdata.toml`, ~line 3042)

**Interfaces:**
- Produces: `feeds_config.mode() -> str` (`"off"|"shadow"|"on"`), `feeds_config.section(name) -> dict`, `feeds_config.owner_of(symbol: str) -> str` (`"tastytrade"` if the symbol is in any `[assign] tastytrade` list, else `"schwab"`), `feeds_config.failover_to_tasty() -> list[str]`, `feeds_config.reset()`.

`config/feeds.toml` keys and shipped values:
```toml
mode = "off"
[assign]
tastytrade = [...]   # the union of config/symbols.toml [collection] broad + sectors + megacaps, copied exactly, not retyped
[symbols]            # proxy symbol -> tastytrade name (Task 6); Task 4 confirms them
"$SPX" = "SPX"
"$NDX" = "NDX"
"$VIX" = "VIX"
[tasty]
sessions = 2
max_subscriptions_per_session = 20000
fresh_sec = 5
auth_backoff_max_min = 60
auth_failures_alarm = 3
[window]
days = 7
[health]
schwab_fail_streak = 5
bad_greeks_pct = 50
tasty_grace_sec = 60
tasty_stale_sec = 30
[failover]
to_tasty = ["$SPX", "$VIX", "SPY", "QQQ", "$NDX"]
failback_after_min = 15
max_switches_per_session = 2
```

- [ ] **Step 1: Write the failing tests** in `shared/tests/test_feeds_config.py`: `test_missing_file_gives_defaults` (mode `"off"`, sessions 2), `test_bad_mode_reads_off`, `test_owner_of_assigned_and_unassigned` (`owner_of("XLE") == "tastytrade"`, `owner_of("TSLA2") == "schwab"`), `test_sessions_clamped_to_five` (`sessions = 9` → 5), `test_subscription_cap_never_above_25000`.
- [ ] **Step 2: Run** `.venv python -m pytest shared/tests/test_feeds_config.py -v` → FAIL (module missing).
- [ ] **Step 3: Implement** `shared/feeds_config.py` on `shared.config_toml.toml_loader`, modelled on `shared/marketdata_config.py` (same `MODES` tuple, `_usable` clamping).
- [ ] **Step 4: Add** the `feeds.toml` catalogue entry to `webgui/config_schema.py`; run `webgui/tests/test_config_schema.py` → PASS.
- [ ] **Step 5: Run** both test files → PASS. **Commit:** `feat(feeds): config/feeds.toml and its loader (ships off)`.

### Task 2: tastytrade auth

**Files:**
- Create: `schwab-proxy/tasty_auth.py`, `schwab-proxy/tests/test_tasty_auth.py`

**Interfaces:**
- Consumes: `feeds_config.section("tasty")`.
- Produces: `class TastyAuth(client_id, client_secret, refresh_token, *, post, get, clock=time.monotonic, backoff_max_min=60, alarm_after=3)` with `access_token() -> str | None`, `quote_token(force=False) -> tuple[str, str] | None` (token, dxlink_url), `state() -> dict` (`{"ok": bool, "reason": str | None, "failures": int, "next_try_in_sec": float}`). `post` / `get` are `requests`-shaped callables injected for tests. `TastyAuth.from_env(**kw)` reads the three variables and returns `None` when any is missing.

- [ ] **Step 1: Write the failing tests:** `test_access_token_cached_until_ten_minutes`, `test_quote_token_cached_until_twenty_hours`, `test_force_refreshes_quote_token`, `test_failure_backs_off_one_then_two_minutes` (a second call inside the backoff makes **no** HTTP call), `test_backoff_capped_at_max`, `test_alarm_after_three_failures` (`state()["ok"] is False`, reason set), `test_secrets_never_logged` (caplog text contains neither secret nor refresh token, on success and on a 401), `test_user_agent_sent_on_every_call`, `test_from_env_missing_returns_none`.
- [ ] **Step 2: Run** `cd schwab-proxy && python -m pytest tests/test_tasty_auth.py -v` → FAIL.
- [ ] **Step 3: Implement** `tasty_auth.py`. A refresh response with no `access_token` counts as a failure.
- [ ] **Step 4: Run** → PASS. **Commit:** `feat(proxy): tastytrade auth with backoff, secrets never logged`.

### Task 3: The DXLink client and live book

**Files:**
- Create: `schwab-proxy/dxlink_feed.py`, `schwab-proxy/tests/test_dxlink_feed.py`

**Interfaces:**
- Consumes: `TastyAuth.quote_token`.
- Produces:
  - `EVENT_FIELDS: dict[str, list[str]]`: `Quote: [eventSymbol, bidPrice, askPrice, bidSize, askSize]`, `Trade: [eventSymbol, price, dayVolume, size]`, `Summary: [eventSymbol, openInterest, dayOpenPrice, dayHighPrice, dayLowPrice, prevDayClosePrice]`, `Greeks: [eventSymbol, price, volatility, delta, gamma, theta, rho, vega]`.
  - `class LiveBook` (thread-safe): `apply(event_type: str, fields: dict, now: float)`, `get(symbol) -> dict | None` (`{"Quote": {...}, "Trade": {...}, "Summary": {...}, "Greeks": {...}, "at": {type: ts}}`), `newest(symbols) -> float | None`.
  - `class SubscriptionLedger(cap: int)`: `add(session_id, items: list[tuple[str, str]]) -> list` (returns the items accepted; refuses past the cap and logs once), `remove(session_id, items)`, `used(session_id) -> int`.
  - `class DxlinkSession(session_id, auth, book, ledger, *, connect)`: `async run()` (handshake `SETUP` → `AUTH` → `CHANNEL_REQUEST` FEED `{"contract": "AUTO"}` → `FEED_SETUP` COMPACT with `EVENT_FIELDS` → resubscribe the ledger's items → read loop), `async subscribe(items)`, `async unsubscribe(items)`, `connected: bool`, `last_event_at: float | None`. `connect(url)` is injected (real: `websockets.connect`). `KEEPALIVE` every 30 s. COMPACT `FEED_DATA` decodes as `[type, [v1, v2, …, v1, v2, …]]` in `EVENT_FIELDS` order.
  - `class DxlinkFeed(auth, sessions: int, cap: int, *, connect)`: owns a background thread with one asyncio loop running N `DxlinkSession`s; `start()`, `stop()`, `subscribe(items, reserve=False) -> list` (thread-safe; `reserve=True` uses the sessions beyond `[tasty] sessions`), `unsubscribe(items)`, `book: LiveBook`, `state() -> dict` (`connected`, per-session `used`, `last_event_at`).

- [ ] **Step 1: Write the failing tests** with a fake socket (async `send` / `recv` queues): `test_handshake_order`, `test_compact_feed_data_decodes_two_events`, `test_ledger_refuses_past_cap`, `test_keepalive_sent`, `test_unauthorized_reauths_and_resubscribes` (fake server sends `AUTH_STATE UNAUTHORIZED` mid-stream → `quote_token(force=True)` called once, the ledger's items re-sent, book kept), `test_disconnect_reconnects_with_backoff`, `test_nan_fields_stored_as_none` (DXLink sends `"NaN"`).
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** `dxlink_feed.py`.
- [ ] **Step 4: Run** → PASS. **Commit:** `feat(proxy): DXLink client, live book and subscription ledger`.

### Task 4: The step-0 check tool and recorded fixtures

**Files:**
- Create: `tools/tasty_check.py`, `schwab-proxy/tests/fixtures/tasty/` (`nested_SPY.json`, `nested_SPX.json`, `nested_futures_ES.json`, `feed_data_sample.json`, `schwab_chain_SPY.json`), `schwab-proxy/tests/test_fixtures_sanitized.py`

**Interfaces:**
- Consumes: `TastyAuth.from_env`, `DxlinkSession`.
- Produces: fixture files later tasks test against.

- [ ] **Step 1: Write** `tools/tasty_check.py`: gets an access token and a quote token; fetches `GET /option-chains/SPY/nested`, `/option-chains/SPX/nested`, `/futures-option-chains/ES/nested`; opens one DXLink session; subscribes Quote/Trade/Summary/Greeks for SPY, one SPY option, one SPXW option, the /ES front-month future and one /ES option; listens 60 s; prints which event types arrived per symbol, the subscription count a full 7-day every-strike window would need for each of `$SPX`, `SPY`, `QQQ`, `$NDX`, `$VIX` and the `[assign]` list; and with `--record DIR` writes the responses with every `token`, `dxlink-url`, account or customer field removed. Run only by the operator on vps2 (`set -a; . ./.env; set +a; .venv/bin/python tools/tasty_check.py --record /tmp/tasty`).
- [ ] **Step 2: Write** `test_fixtures_sanitized.py`: every fixture file parses, and none contains the keys `token`, `dxlink-url`, `account-number`, `customer-id` or a JWT-shaped string.
- [ ] **Step 3: Until the operator has run it**, create the fixtures by hand from the shapes in tastytrade's docs (nested: `data.items[0].expirations[]` with `expiration-date`, `days-to-expiration`, `expiration-type`, `settlement-type`, `strikes[]` of `strike-price`, `call`, `put`, `call-streamer-symbol`, `put-streamer-symbol`), and copy one real Schwab SPY chain from the proxy into `schwab_chain_SPY.json`. Mark the hand-made ones `"_handmade": true`.
- [ ] **Step 4: Run** the sanitization test → PASS. **Commit:** `feat(tools): tastytrade step-0 check and sanitized fixtures`.
- [ ] **Step 5 (operator, gate):** run the tool on vps2; replace the hand-made fixtures with recorded ones; re-run every proxy test. **Stop and report** if options Greeks or Summary did not arrive, if the SPX root is not `SPXW`/`SPX` as assumed, or if the base symbols' counts exceed 60,000 (then trim `[failover] to_tasty`, $SPX and SPY first, per the design).

### Task 5: The Schwab-shaped chain builder

**Files:**
- Create: `schwab-proxy/tasty_chain.py`, `schwab-proxy/tests/test_tasty_chain.py`

**Interfaces:**
- Consumes: Task 4 fixtures; `LiveBook.get`.
- Produces:
  - `parse_nested(payload: dict) -> list[Contract]`, where `Contract` is a frozen dataclass `(occ_symbol: str, streamer_symbol: str, put_call: str, strike: float, expiration: date, expiration_type: str, settlement_type: str)`.
  - `build_chain(symbol: str, params: dict, contracts: list[Contract], book: LiveBook, *, underlying_streamer: str, today: date) -> dict | None`: Schwab's shape (top level `symbol`, `status="SUCCESS"`, `underlyingPrice`, `underlying`, `numberOfContracts`, `interestRate` from `options_calculator.RISK_FREE_RATE` × 100, `callExpDateMap`, `putExpDateMap`, plus `"feed": "tastytrade"`). Honours `contractType`, `fromDate`, `toDate`. Returns `None` when the underlying has no price.
  - `CONTRACT_FIELDS`: the per-contract keys the design lists (symbol, description, bid, ask, last, mark, delta, gamma, theta, vega, rho, volatility, openInterest, totalVolume, closePrice, netChange, strikePrice, daysToExpiration, expirationDate, expirationType, inTheMoney, theoreticalOptionValue, putCall, multiplier).

- [ ] **Step 1: Write the failing tests:** `test_contract_fields_match_schwab` (the key set of a built contract ⊇ the key set every contract in `schwab_chain_SPY.json` has that `CONTRACT_FIELDS` names), `test_expiry_keys_match_schwab` (`"2026-12-18:0"` style, dte in Central time), `test_volatility_is_percent` (Greeks `volatility` 0.21 → 21.0), `test_mark_is_shared_mid`, `test_contract_without_greeks_is_left_out`, `test_missing_summary_gives_zero_open_interest`, `test_date_window_honoured`, `test_contract_type_call_only`, `test_no_underlying_price_returns_none`, `test_feed_key_present`, `test_negative_999_never_emitted` (a NaN Greek is left out, not -999).
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** as pure functions (no I/O, no clock). `description` mirrors Schwab's format (`"SPY 12/18/2026 600.00 C"`); `inTheMoney` from strike vs underlying.
- [ ] **Step 4: Run** → PASS. **Commit:** `feat(proxy): build a Schwab-shaped chain from tastytrade's stream`.

### Task 6: Chain subscriptions per symbol

**Files:**
- Create: `schwab-proxy/chain_subscriptions.py`, `schwab-proxy/tests/test_chain_subscriptions.py`

**Interfaces:**
- Consumes: `parse_nested`, `DxlinkFeed.subscribe / unsubscribe`, `TastyAuth.access_token`.
- Produces: `class ChainSubscriptions(feed, get_nested: Callable[[str], dict], *, days: int, clock)`: `ensure(symbol: str, today: date, reserve=False) -> bool` (fetches the nested chain once per symbol per day or when a new expiry is listed; subscribes Quote/Trade/Summary/Greeks for every contract in today..today+days, plus Quote/Trade for the underlying; unsubscribes expired ones; returns False if the ledger refused any), `release(symbol)`, `contracts(symbol) -> list[Contract]`, `underlying_streamer(symbol) -> str`, `warm(symbol) -> bool` (every subscribed contract has Greeks and Summary), `symbols() -> list[str]`.
- Index names come from `config/feeds.toml [symbols]` (Task 1) through `feeds_config.tasty_name(symbol) -> str` (the symbol itself when unmapped); add that accessor and its test to Task 1's files.

- [ ] **Step 1: Write the failing tests:** `test_subscribes_every_strike_seven_days`, `test_nested_fetched_once_a_day`, `test_expired_contracts_unsubscribed`, `test_refusal_reports_false`, `test_symbol_warm_needs_greeks_and_summary`, `test_index_symbol_mapped`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit:** `feat(proxy): subscribe every strike of a tastytrade symbol's 7-day chain`.

### Task 7: Feed health

**Files:**
- Create: `schwab-proxy/feed_health.py`, `schwab-proxy/tests/test_feed_health.py`

**Interfaces:**
- Produces:
  - `class SchwabHealth(cfg)`: `record_chain(ok: bool, *, status: int | None, chain: dict | None)` (429 ignored; timeout/5xx counts toward `schwab_fail_streak`; a success resets it; a chain with `-999` gamma on more than `bad_greeks_pct`% of contracts counts as down), `record_token(ok: bool, reason)`, `down() -> bool`, `reason() -> str | None`, `healthy_since() -> float | None`.
  - `class TastyHealth(cfg, auth_state, feed_state, newest_event_for)`: `down(now) -> bool` (auth not ok; or every session disconnected past `tasty_grace_sec`; or, while a session is open, no event for an owned symbol for `tasty_stale_sec`), `reason()`, `healthy_since()`.

- [ ] **Step 1: Write the failing tests:** `test_429_is_not_a_failure`, `test_five_5xx_in_a_row_is_down`, `test_success_resets_streak`, `test_some_bad_greeks_is_not_down` (10% of contracts at -999 → not down), `test_majority_bad_greeks_is_down`, `test_token_rejected_is_down`, `test_tasty_disconnected_inside_grace_is_up`, `test_tasty_stale_symbol_is_down_only_in_session`.
- [ ] **Step 2–4:** fail → implement → pass. **Commit:** `feat(proxy): health of each feed`.

### Task 8: The router and failover

**Files:**
- Create: `schwab-proxy/feed_router.py`, `schwab-proxy/tests/test_feed_router.py`

**Interfaces:**
- Consumes: `feeds_config.owner_of`, `failover_to_tasty`, `SchwabHealth`, `TastyHealth`, `ChainSubscriptions.warm / ensure / release`.
- Produces: `class FeedRouter(cfg, schwab_health, tasty_health, subs, *, clock, on_switch: Callable[[str, str, str, str], None])`:
  - `route_chain(symbol: str, params: dict, max_age: str | None, now: float) -> str` (`"schwab"`, `"tastytrade"` or `"none"`): owner if healthy and the request fits (tastytrade: `toDate` ≤ today + `days` and the symbol warm; `max_age == "0"` also needs every contract fresher than `fresh_sec`); otherwise the other feed if it is healthy and (for tastytrade) warm; otherwise `"none"` (the caller answers 503, never stale data).
  - `tick(now)`: called once a minute; starts cold-standby subscriptions (`subs.ensure(sym, reserve=True)`) for `to_tasty` symbols when Schwab is down; moves symbols back after `failback_after_min` healthy minutes, one per tick; never more than `max_switches_per_session` switches per symbol per session (counts reset at the session date change); calls `on_switch(symbol, from_feed, to_feed, reason)` per switch.
  - `state() -> dict`: per feed `{"down": bool, "reason": str | None}`, `owners: {symbol: feed}`, `switches: {symbol: n}`.

- [ ] **Step 1: Write the failing tests:** `test_unassigned_symbol_goes_to_schwab`, `test_wide_request_goes_to_schwab`, `test_cold_tasty_symbol_is_answered_by_schwab`, `test_tasty_down_moves_its_symbols_to_schwab`, `test_schwab_down_starts_cold_standby_and_switches_when_warm`, `test_schwab_down_and_tasty_cold_answers_none`, `test_failback_after_fifteen_healthy_minutes_one_per_tick`, `test_max_two_switches_per_session`, `test_switch_calls_on_switch_with_reason`, `test_max_age_zero_needs_fresh_stream`.
- [ ] **Step 2–4:** fail → implement → pass. **Commit:** `feat(proxy): route each symbol to its feed, with failover both ways`.

### Task 9: Wire it into the proxy (off / shadow / on)

**Files:**
- Create: `schwab-proxy/shadow_compare.py`, `schwab-proxy/feeds_runtime.py`, `schwab-proxy/tests/test_feeds_runtime.py`, `schwab-proxy/tests/test_feed_routes.py`
- Modify: `schwab-proxy/schwab_proxy.py` (`/chains` ~line 1102, `/quotes` ~1094, `health()` ~806, startup threads ~742)

**Interfaces:**
- Consumes: everything above; `_GATEWAY.chains`, `shared.notify.system_alert.send(title, lines)`.
- Produces:
  - `feeds_runtime.start(gateway, log) -> FeedsRuntime | None` (None when mode is `off` or `TastyAuth.from_env()` is None; never raises), `FeedsRuntime.chains(params, caller, max_age) -> Served`, `.quotes(symbols_csv, caller, max_age) -> Served` (Schwab unless Schwab is down; then tastytrade's stream for the symbols it holds and Schwab's answer for the rest, merged), `.after_schwab(params, served_or_error)` (feeds `SchwabHealth`), `.state() -> dict`. Runs `router.tick` and `subs.ensure` for owned symbols from its own thread, once a minute.
  - `shadow_compare.compare(schwab_chain: dict, tasty_chain: dict) -> dict`: counts of contracts in both / only one, and the median and 95th-percentile absolute gaps in bid, ask, mark, delta, gamma, volatility, openInterest. Kept per symbol in `FeedsRuntime.state()["shadow"]`.
  - A served tastytrade chain carries the header `X-Feed: tastytrade`; a Schwab one `X-Feed: schwab`. `/health` gains `"feeds": FeedsRuntime.state()` (or `{"mode": "off"}`).
  - On every switch: a WARNING log line and `system_alert.send("Market data feed switch", [f"{symbol}: {from} -> {to}", reason])`.

- [ ] **Step 1: Write the failing tests** (FastAPI `TestClient`, fakes for gateway, auth and feed): `test_mode_off_constructs_nothing`, `test_missing_env_keeps_schwab_only`, `test_shadow_answers_schwab_and_records_comparison`, `test_on_answers_tasty_symbol_from_stream_with_header`, `test_on_none_route_is_503`, `test_health_has_feeds_block`, `test_switch_pushes_once`, `test_quotes_merge_in_failover`, `test_compare_counts_and_gaps`.
- [ ] **Step 2–4:** fail → implement → pass. Run the **whole** proxy suite; compare the failing set with `main`.
- [ ] **Step 5: Commit:** `feat(proxy): serve tastytrade chains behind config/feeds.toml (ships off)`.

### Task 10: The feed column in the gamma history and the alert record

**Files:**
- Modify: `options-scanner/gex_history_db.py` (`init_schema` column list ~line 326, `insert_snapshot` ~712; add `feed_clause`), `options-scanner/gex_collector.py` (`RawMinute`, `fetch_minute` ~635, `derive_minute` ~799), `services/options_svc/alert_log.py` (`_SCHEMA`, `_row`, `record`), `services/options_svc/handlers.py:2654`
- Test: `options-scanner/tests/test_gex_feed_column.py`, `services/options_svc/tests/test_alert_log_feed.py`

**Interfaces:**
- Produces: `snapshots.feed TEXT` (nullable); `insert_snapshot` writes `summary.get("feed")`; `gex_history_db.feed_clause(conn, feed: str) -> str` (`"schwab"` → `"(feed IS NULL OR feed = 'schwab')"`; a DB without the column → `"1 = 1"` for schwab, `"1 = 0"` for tastytrade); `RawMinute.feeds: dict[str, str]` from `chain.get("feed", "schwab")`; `gex_collector.last_feed(symbol) -> str` (`"schwab"` when unknown); `alerts.feed TEXT` (nullable); `alert_log.record(alerts, *, source="live", db_path=None, feed_of: Callable[[str], str] | None = None)`; handlers passes `feed_of=gex_collector.last_feed`.

- [ ] **Step 1: Write the failing tests:** `test_feed_column_added_to_old_db`, `test_insert_writes_feed`, `test_feed_clause_old_db`, `test_minute_records_feed_from_chain` (a chain with no `feed` key → `"schwab"`), `test_derive_minute_stores_feed`, `test_alert_feed_recorded`, `test_alert_feed_null_without_lookup`.
- [ ] **Step 2–4:** fail → implement → pass. Run the options-scanner suite (`-p no:randomly`) and `services/options_svc` on its own; compare the failing sets with `main`.
- [ ] **Step 5: Commit:** `feat(gamma): record which feed produced each minute and alert`.

### Task 11: Status page, manuals and the durable record

**Files:**
- Modify: the Status page module that renders the proxy's `/health` (find it from `webgui/pages/` by the `market_store` key it already shows), `webgui/page_help.py` (Status entry), `docs/manuals/` (Technical Reference: the proxy and data feeds; User Guide: Status page; API Reference: `/health` `feeds` block, `X-Feed` header, `config/feeds.toml`), `docs/manuals/diagrams/make_diagrams.py` (the architecture diagram gains tastytrade beside Schwab), `docs/reference/config-files.md`, `docs/webgui-routes.md`, `docs/CHANGELOG.md`, `CLAUDE.md` (one line under "Paths, ports and configuration" or the proxy's folder-map row: the second feed, `config/feeds.toml`, the three `.env` keys, "tastytrade is `read` scope only; orders stay on Schwab"), `docs/dev-prod-environments.md` (a tastytrade section: creating the app and grant, the `.env` keys, `tools/tasty_check.py`, the rollout steps below).
- Test: the page's existing test file gains `test_status_shows_feeds_block` and `test_status_feeds_off_shows_off`.

- [ ] **Step 1: Write the failing page tests.** **Step 2:** fail. **Step 3:** render a "Data feeds" row group: each feed's state and reason, owners grouped by feed, subscriptions used per session, the last switch; `mode = off` shows one line "Schwab only". Tailwind classes and `theme` tokens only (the page-kit and style guards apply).
- [ ] **Step 4:** Update the manuals, `page_help.py`, diagrams and records listed above; rebuild the manuals with `build_docs.py`; run `tests/test_claude_md_size.py` and the webgui suite.
- [ ] **Step 5: Commit:** `docs+ui: the two data feeds on Status and in the manuals`.

### Task 12: Rollout (operator, no code)

Recorded in `docs/dev-prod-environments.md` by Task 11; each step is the operator's, through `tools/promote.sh` and `config/local/feeds.toml`.

- [ ] **Step 0:** after the build is promoted: Task 4 Step 5 (the check tool) — the gate for everything after it, and for Part 2.
- [ ] **Step 1:** `mode = "shadow"` with `[assign] tastytrade = ["XLE", "XLF"]` for one session; read `/health` `feeds.shadow`; set the agreement bands from these numbers.
- [ ] **Step 2:** `shadow` with the full `[assign]` list for one session; read subscriptions used.
- [ ] **Step 3:** `mode = "on"`. Compare the next sessions' Schwab `/chains` count and 429s (`/stats/api_calls`) with the week before.
- [ ] **Step 4:** failover drills outside market hours (Schwab blocked: unset the token file path for a minute; tastytrade killed: wrong `TASTY_CLIENT_SECRET` in a test environment, never repeated past `auth_failures_alarm`), then one in a quiet session. Pass: every moved symbol answered again within 3 minutes.
- [ ] **Then:** write Part 2's plan (futures gamma) from the design's "Futures gamma" section and Step 0's futures findings.
