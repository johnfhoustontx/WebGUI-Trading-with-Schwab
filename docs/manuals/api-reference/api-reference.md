[TOC]

# About this document

This is the **integration reference** for the NeuralStrike 3-tier
architecture: the contracts, the Redis bus API, each service's commands and
published views, and the Schwab proxy's HTTP surface. It is aimed at developers
extending the stack or wiring a new client to it.

For the math behind the cached payloads, see the *Technical Reference*; for the
end-user view, see the *User Guide* and the *Reference Guide*.

## Finding the service behind a screen

**This document is organised by tier and service, not by menu**, because a service
is not a menu item: `options_svc` alone backs more than twenty screens, and several
screens read more than one domain. Use this map to get from a screen to the service
and cache keys that feed it. Rows follow the rail; a screen's name is the one in
`webgui/screen_names.py`.

| Menu page | Service | Primary cache key(s) |
|---|---|---|
| **Desk** | several: `options_svc`, `sentiment_svc`, `market_svc`, `news_svc` | `cache:options:matrix`, `:flow_alerts`, `:flow_sides`, `:gex_status`, `cache:sentiment:composite`, `:history`, `:regime`, `:bullbear`, `cache:market:read`, `:summary`, `:overnight` (the overnight line), `cache:news:feed` (the Headlines panel) |
| **Macro Board** | `market_svc` :8215 | `cache:market:dashboard`, `:summary`, `:read` (the Desk's Market read), `:volume` (traded volume, for the Market read and the reports), `:holdings` (each fund tile's top holdings, quoted, for the hover card), `:new_highs` and `:new_highs_detail` (the new highs / new lows bar and the lists behind its counts) |
| **Symbol** (the Symbol Snapshot) | `options_svc`, `trade_svc`, `market_svc` (+ `sentiment_svc` for context) | `cache:options:matrix`, `:scan_funnel`, `:scan_day`, `:gex_status`, `:flow_alerts`, `cache:sentiment:regime`, `:bullbear`, `cache:market:held_quotes`, `cache:trade:symbol_tiles`, `cache:trade:symbol_profile:<SYMBOL>`. It sends no command and reads no paper book |
| **Dealer Positioning** | `options_svc` :8211 | `cache:options:gamma`, `:gamma_hist_*`, `:gamma_symbols`, `:gamma_analyze*`, `:gamma_briefings` |
| **Net Premium & Flow** | `options_svc` | `cache:options:net_premium` (Net Prem), `cache:options:gamma` and `:gamma_hist_*` (Flow, and the Open Interest map, which reads the snapshot's per-expiry `term` grid), `:gamma_symbols`; the website reads `:gamma_pub:<SYMBOL>` in place of `:gamma` |
| **Opportunity Board** | `options_svc` | `cache:options:matrix` |
| **Flow Alerts** | `options_svc` | `cache:options:flow_alerts`, `:flow_sides`, `:flow_followup` |
| **Headlines** (Market News) | `news_svc` :8216 | `cache:news:feed`, `:sec`, `:calendar`, `:status` (the public copy reads `:feed_public`, `:sec_public`, `:calendar_public`); also the Desk's Headlines panel (`:feed`) and the Symbol page's news band (`:feed` + `:sec`) |
| **X Feed** | `xfeed_svc` :8219 | `cache:xfeed:latest`, `:accounts`; the page asks `query` (and `add_account` / `remove_account` / `set_group`) on `cmd:xfeed` and reads the answer at `cache:xfeed:answer:<id>` |
| **Sentiment** | `sentiment_svc` :8210 | `cache:sentiment:composite`, `:history`, `:sectors`, `:regime`, `:regime_history`, `:intraday_history` |
| **Bull / Bear Map** | `sentiment_svc` | `cache:sentiment:bullbear` |
| **Sector & Industry** | `sentiment_svc` | `cache:sentiment:sectors` |
| **Sector Rotation** · **RRG** | `sentiment_svc` | `cache:sentiment:rotation` |
| **Momentum** | `sentiment_svc` | `cache:sentiment:momentum` |
| **Calculator** | `options_svc` | `cache:options:calc_chain`, `:calc_result`, `:calc_iv`, `:calc_rating` |
| **Simulator** | `options_svc` | `cache:options:sim_meta`, `:sim_chain`, `:sim_result`, `:sim_replay` |
| **Expected Move** | `options_svc` | `cache:options:em_chain`, `:expected_move` |
| **Option Signals** | `options_svc` | `cache:options:scan_day` (rendered), `:scan` (live counts) |
| **Income Window** | `options_svc` | `cache:options:income` (the once-a-day board), `:income_open` (the Open button's answer) |
| **Captured Signals** | `options_svc` | `cache:options:captured`, `:captured_flags`, `:captured_closed`, `:tracked` |
| **Paper Ledger** | `options_svc` | `cache:options:paper_trades`, `:paper_analyze`, `:paper_create` (the Paper button's answer, read by Option Signals and Strategy Finder), `:paper_live` (the open trades' live P/L, `{"marks": {trade_id: {"unrealized_pnl": total $, "current_value": per share}}}`, every 3 s in the regular session, `skip_unchanged`; `{"marks": {}}` outside it) |
| **Paper Account** | `options_svc` | `cache:options:paper_account`, `:paper_analytics` |
| **Shares** | `options_svc` | `cache:options:paper_account` (the Account's equity lots) |
| **Rescue** | `options_svc` | `cache:options:rescue:<position_id>` (`:rescue:adhoc` for a trade typed into the form), `:rescue_summary`, `:paper_account`, `:captured` |
| **Opening Scalp** | `options_svc` | `cache:options:scalp` |
| **Strategy Finder** | `options_svc` | `cache:options:swing` |
| **Overview** · **Evidence** · **Trade Plan** (Trade Analyzer) | `trade_svc` :8213 | `cache:trade:analysis`, `:deepdive`, `:deepdive_query` |
| **Rank Board** (Trade Analyzer) | `trade_svc` | `cache:trade:rank_board`, `:model_book` |
| **Portfolio** | `portfolio_svc` :8212 | `cache:portfolio:positions`; from `options_svc`: `cache:live_order:fills` (today's filled orders, for the ThinkorSwim exits), `cache:options:rescue:portfolio` (the Rescue button) and `cache:options:trade_review` (the Review button) |
| **EOD Report** | none — pure Tier-1 reader | aggregates the `options:*` keys |
| **Blog** | `blog_svc` :8217 | `cache:blog:drafts`, `:posts`, `:result`; the preview reads the service's data folder through `shared.blog_inbox` |
| **Social Cards** | `blog_svc` + `options_svc` | `cache:blog:social_cards`, `cache:options:social_cards`, `cache:options:report_cards`; the composer's logs `cache:options:x_log`, `:meta_log` |
| **Model Health** | `options_svc` | `cache:options:model_health` |
| **System Status** | none — probes `/health` directly | reads every domain's `:ver` / `:ts` side keys |

---

# 3-Tier Overview

{{diagram: system-overview | The processes, the three tiers and what each one talks to}}

**Rules of the model:**

- The GUI imports `nicegui` and `shared.bus` (never `redis` directly), plus a short
  allow-list: `shared.market_calendar`, `shared.symbols`, `shared.calibration`
  (only `bucket_key`), `repo_paths`, `requests` (only for the `/health` fan-out
  and the proxy helper's loopback calls),
  `fastapi.responses` (report routes) and a lazy `edge_tts` (spoken alerts), and
  the shared request modules a page and its service must agree on, such as
  `shared.blog_inbox` (the Blog page). The complete list, with the test that pins
  each entry, is in `CLAUDE.md`. It
  does **not** import `shared.contracts` — contracts are validated service-side on
  write. It never imports an engine, never calls Schwab, and never computes domain
  results.
- Tier 1 has two entrypoints: `webgui/main.py` (the app, behind the login) and
  `webgui/live_main.py` (the public read-only screens, on a Redis user that can
  read `cache:*` and XADD only to the five public request streams).
- Services never call each other. They communicate only by reading/writing Redis.
- All market data flows through the proxy; no service holds Schwab credentials.
- Every cache write **increments a version counter**; the GUI polls versions
  cheaply and only re-reads the payload when the version changes.

---

# Bus / Redis API

**File:** `shared/bus/client.py`. The `Bus` class wraps redis-py (and `fakeredis`
under pytest). Connection from `repo_paths.MEMURAI_URL` (default
`redis://127.0.0.1:6379/0`).

## Key naming conventions

| Pattern | Meaning |
|---------|---------|
| `cache:{domain}:{view}` | Versioned cache key holding a `CacheEnvelope`. |
| `cache:{domain}:{view}:ver` | Integer version counter, `INCR`'d by `cache_set`. |
| `cache:{domain}:{view}:ts` | ISO freshness stamp, `SET` by `cache_set` in the same pipeline. |
| `cache:{domain}:{view}:sig` | Digest of the stored payload, kept only by `skip_unchanged` writes (below). |
| `events:{domain}:{view}` | Pub/sub channel, `{"version": int}`. Only THREE are published, for the cos-hub outside this repo: `events:options:flow_alerts`, `events:sentiment:regime`, `events:market:summary`. Nothing in this repo subscribes; a page learns of a change from `:ver`. |
| `cmd:{domain}` | Redis Stream of commands (GUI → service RPC). `options_svc` reads six more besides `cmd:options`: `cmd:live_order` and the public site's five (`cmd:finder_public`, `cmd:rescue_public`, `cmd:tools_public`, `cmd:tools_public_math`, `cmd:gamma_public`). |
| `cmd:{domain}:dead` | Dead-letter list for commands that could not be parsed or handled (`Bus.dead_letter_key(stream)` = `{stream}:dead`). |

**Why two side keys.** `:ver` answers *"has this changed?"* and `:ts` answers
*"when did the publisher last confirm this is current?"* — which are different
questions, and the difference matters for `skip_unchanged` writes. A payload that
is republished byte-identically does **not** bump `:ver` (so pollers do not
repaint) but **does** refresh `:ts` (so freshness monitoring still sees a live
publisher). The `/status` page's freshness table reads `:ts`.

## Cache methods

**`cache_set(key, payload, event=None, skip_unchanged=False, ttl=None) -> int`**
Atomically increments `{key}:ver`, stores a `CacheEnvelope` (version + ISO ts +
payload) at `key`, and returns the new version.
- `ttl` — seconds after which the key expires, with its `:ver` and `:ts` side
  keys. It is refreshed on every write. Used for per-request and per-entity keys
  (a Paper answer, a dossier, a rescue board, a live-order ticket), which would
  otherwise pile up: the bus has no delete. ⚠ When such a key expires its `:ver`
  starts again at 1, so a reader compares versions with `!=`, never `>`.
- `event` — when given, publishes `{"version": v}` on that channel in the same
  pipeline.
- `skip_unchanged=True` — if the payload is the one already stored, the
  whole write *and* publish are skipped (no version bump, so GUI pollers don't
  repaint); only `{key}:ts` is refreshed. Used by tick republishers (the matrix,
  GEX status, the Macro Board). The check reads a
  third side key, `{key}:sig` (a digest of the stored payload), so the payload is
  not fetched back to be compared. A write without `skip_unchanged` deletes the
  digest; a key that has none yet is compared in full once.

**`cache_get(key) -> CacheEnvelope | None`** — deserializes the full envelope.

**`cache_version(key) -> int | None`** — reads only the `:ver` counter (cheap; no
payload deserialize). This is what GUI poll timers use.

**`cache_versions(keys) -> dict`** — pipelined `cache_version` for many keys in one
round-trip (use when a page polls several views).

**`cache_metas(keys) -> dict`** — pipelined read of the `:ver` **and** `:ts` side
keys for many keys at once, with no payload deserialize. This is what the app-wide
freshness watcher uses; `ts` is `None` for a key written before the `:ts` side key
existed.

## Dead-lettering

**`enqueue_command`** validates before writing, but a malformed or unhandleable
message that reaches a consumer is moved aside rather than retried forever:

**`dead_letter(stream, raw_fields, reason) -> None`** — records the raw message and
why it failed under `dead_letter_key(stream)` (`{stream}:dead`). The list keeps the
newest `[dead_letters] keep` records (200) per stream. Never raises.

A record is `{"ts", "reason", "fields"}`. **A text field larger than
`[dead_letters] max_field_kb`** (`config/services.toml`; shipped 64, range 1 to
4096, measured in UTF-8 bytes) is cut to that size and ends
`...[truncated, N bytes total]`, and the record gains `"truncated": true`. A
command can carry a whole document (a blog draft is up to 512 KB), and 200 of
those kept whole were about 100 MB on one list. A command under the limit is
recorded exactly as before, with no `truncated` key. ⚠ A truncated record's
`data` is no longer a command anything could decode; nothing reads the list back
as commands, and a replay tool would have to check `truncated`. `reason` is cut
at 2,048 characters and ends `...[truncated, N characters total]`. The setting is
read each time a command is dead-lettered, so a change needs no restart.

**`drain_pending(stream, group, consumer, on_entry=None) -> int`** — claims the
messages a consumer that died mid-handler left pending, **dead-letters and acks
each one** (reason `stranded in PEL (<id>)`), and returns how many it moved. It
never runs them again: a re-run command that opens a trade could open it twice.
`on_entry(fields)` is called for each, so the service can answer a page that is
still waiting. The service scaffold calls this once per stream at startup.

**`dead_letter_len(stream) -> int`** — how many records the stream's dead-letter
list holds (0 on any fault); `/health` reports it as `dead_letters`.

**`persistence() -> str`** — what Redis is set to keep across a restart:
`snapshots`, `append-only file`, `none` or `unknown`. The Status page shows it,
because some day state (alert cooldowns, the day's post counts) lives only in
Redis.

## Pub/sub

**`publish(channel, message) -> None`** — JSON-publish a dict.

**`subscribe(channel)`** — context manager yielding a subscription;
`sub.get_message(timeout)` returns a decoded dict or `None`.

⚠ **Three channels are published, and nothing in this repo subscribes.** The
webgui learns of a change by probing `cache:…:ver` (`bus_client.read_versions`,
`read_gated`). On 2026-12-06 every other `events:*` publish was removed (audit
DC-401), with the GUI-side listener nobody called. The three kept are read by
the cos-hub on the prod box (Redis user `cos`): `events:options:flow_alerts`,
`events:sentiment:regime` and `events:market:summary`, each sent through
`cache_set(..., event=...)`. `tests/test_cos_hub_channels.py` holds them, and
fails on a new publish: add one only with its reader named.

```python
with bus.subscribe("events:market:summary") as sub:
    msg = sub.get_message(timeout=5.0)   # {"version": 42} or None
```

## Command streams

**`enqueue_command(stream, command) -> str`** — validates `command` as a `Command`
(`{type, args}`) and `XADD`s it to the stream; returns the message id. Each write
trims the stream to its cap, `shared.service_limits.stream_keep(stream)`.

**The cap is per stream** (`config/services.toml [stream_keep]`, read on every
enqueue, so a change needs no restart):

| Key | Shipped | Range | Applies to |
|---|---|---|---|
| `default` | 1000 | 10–100000 | every stream not named below |
| `"cmd:blog"` | 50 | 10–500 | the Blog page's uploads and its Publish |

The blog stream is small because one of its commands carries a whole
document, up to `config/blog.toml [limits] max_html_kb` (512 KB): a thousand
would be about 500 MB of Redis, fifty is about 25 MB. ⚠ A new stream whose
commands carry a document needs a row of its own here before anything writes
it. A value for a named
stream that is outside its range, or cannot be read, falls back to that stream's
shipped number, not to `default`.

⚠ **The cap is on the stream, not on its history.** Redis drops the oldest
entries past it whether or not a consumer has read them, with no dead letter and
no error. A service that is stopped or busy while more than N commands arrive
comes back to the newest N. The trim is approximate (`MAXLEN ~`): a stream of
small commands can run about a hundred over; a stream of documents, an entry or
two.

**`consume_commands(stream, group, consumer, block_ms=50, count=10) -> list[(msg_id, Command)]`**
— reads up to `count` new messages for a consumer group, blocking up to
`block_ms` (the scaffold passes 1,000). The consumer group is auto-created on
first call, at the START of the stream: a new group is handed the stream's whole
history, which is why every command carries its enqueue time and old ones are
dropped (below). An entry that cannot be decoded is dead-lettered and acked in
place, and the rest of the batch is returned.

**`ack(stream, group, msg_id) -> None`** — acknowledges a message (the service
scaffold acks after the handler returns, whether it ran, was dropped or raised).

**Command age.** `Command.ts` is stamped at enqueue (ISO, UTC). The scaffold
drops a command on a service's own stream that is older than
`config/services.toml [age] replay_max_sec` (900 s) unless the service lists its
type as safe to run late; the options dispatcher also refuses its side-effect
commands older than `side_effect_max_sec` (180 s). `cmd:live_order` and the
public streams apply stricter limits of their own. This is an age gate, not
idempotency.

---

# Contracts

**Folder:** `shared/contracts/`. Pydantic models a service builds **before**
`cache_set`, so gross shape drift fails on the write side. Every model is listed
below with the view it gates.

⚠ **A contract is a write-side gate on SOME views, not a typed API both tiers
share.** The webgui imports `shared.contracts` nowhere and nothing validates on
read. Most cache views have no model at all: their shape is whatever the builder
last emitted, checked defensively in compute. Treat a contract as a guarantee
only for the views in this table. Most models check the envelope (the containers
exist and have the right types) and leave rows as loose dicts, and every field
carries a default, so a payload Redis kept across a restart still validates.

## Envelope types (`envelope.py`)

| Class | Fields |
|-------|--------|
| `CacheEnvelope` | `version: int`, `ts: str` (ISO), `payload: dict` |
| `Command` | `type: str`, `args: dict = {}`, `ts: str` (ISO UTC, stamped when the command is enqueued; a command decoded without one is stamped then, so it reads as fresh) |

## Domain contracts

| Class | File | Cache key | Key fields |
|-------|------|-----------|-----------|
| `ScanResult` | `options.py` | `cache:options:scan` | `signals_0dte[]`, `signals_swing[]`, `vix_term_structure{}`, `timestamp`, `errors[]`, `warnings[]` |
| `TradeAnalysis` | `trade.py` | `cache:trade:analysis` | `symbol`, `description`, `price`, `volume`, `bias`, `ema_alignment{}`, `momentum{}`, `volume_profile{}`, `sector{}`, `position_verdict{}`, `investor_verdict{}`, `fundamentals{}`, `fundamentals_available`, `swing_model{}` (optional), `classification{}` (optional: `name`, `sector`, `industry`, `sub_industry`, `industry_rank`, `industry_count`, `leaders[]` of `{rank, symbol, name, market_cap}`; `null` for a symbol the listed-stocks file does not list), `timestamp`, `errors[]` |
| `PortfolioModel` | `portfolio.py` | `cache:portfolio:positions` | `holdings_rows[]`, `account_groups[]` (per account: alias, totals, `shares_rows`, `option_rows`, `other_rows`), `sector_rows[]`, `performance_rows[]`, `suggestions{}`, `proxy_up`, `streaming`, `errors[]`, `timestamp` |
| `MarketDashboard` | `market.py` | `cache:market:dashboard` | `categories[]` (ordered frames of display-ready tiles), `proxy_up`, `errors[]` |
| `MarketSummary` | `market.py` | `cache:market:summary` | `headline` (the latest published market report's verdict title), `highlights` (its section headlines in report order, at most 5; the headline alone when the report has no sections), `slot` (`premarket` / `open` / `first_hour` / `midday` / `close`), `slot_label` (the report's own name for the slot, e.g. "Market close"), `report_date` (`YYYY-MM-DD`), `as_of` (the report's own time stamp, e.g. "16:20 CT"), `report_url` (`https://<SITE_HOST>/report.html`, the site's page for the report), `frame_url` (`https://<SITE_HOST>/reports/latest.html?v=<report_date>-<slot>`, the report itself, which the Desk frames in a dialog; the version changes with the report and is omitted when the stamp is unknown), `published_ts` (unix seconds `latest.html` was written, so a restart republishing the same report keeps its time; `0` = unknown). Since 2026-12-19 a six-page report also fills its page 1: `thesis`, `why`, `wrong_if` (strings) and `calls` (`[{call, confidence 0..100, invalidated_if}]`); for one, `highlights` are "Thesis: …", "Why: …", "Wrong if: …" then each call with its confidence, still at most 5. An older report leaves those four empty. Empty until a report has been published. |
| `RankBoard` | `trade.py` | `cache:trade:rank_board` | `status` (`ok` / `no_snapshot` / `legacy_snapshot` / `no_artifact` / `unscoreable`: why the board is empty when it is), `as_of`, `model_version`, `regime_key`, `risk_share`, `horizon_days`, `n`, `thin_cross_section`, `rows[]`, `long_pool[]`, `short_pool[]`, `market_filter{}`, `short_expression`, `gates_evaluated[]` |
| `ModelBook` | `trade.py` | `cache:trade:model_book` | `as_of`, `positions[]`, `summary{}` (long and short apart). The swing model's own paper book: the underlying, never an options structure |
| `MarketRead` | `market.py` | `cache:market:read` | see *The Market read view* |
| `MarketVolume` | `market.py` | `cache:market:volume` | see *The traded volume view* |
| `MarketHoldings` | `market.py` | `cache:market:holdings` | see *The fund holdings view* |
| `MarketOvernight` | `market.py` | `cache:market:overnight` | see *The overnight view* |
| `MarketNewHighs` | `market.py` | `cache:market:new_highs` | `enabled`, `source`, `universe`, `session`, `min_price`, `exchanges[]`, `public`, `stale_after_sec`, `delay_min`, `counts` (`{window: {highs, lows}}`, window `52w` / `13w` / `4w`, each a whole number). A payload carrying the old `rows` key is refused |
| `MarketNewHighsDetail` | `market.py` | `cache:market:new_highs_detail` | `enabled`, `session`, `public`, `lists` (`{window: {side: {total, listed, sectors: [{sector, count, stocks[]}]}}}`) |
| `SummaryCall` | `market.py` | (embedded in `MarketSummary.calls`) | `call`, `confidence` (0..100), `invalidated_if` |
| `CompositeSnapshot` | `sentiment.py` | none of its own: built in `sentiment_svc` as a gate on the composite before `cache:sentiment:composite` is written (skipped when the producer says there is no reading) | `total: float`, `bias: str`, `components{}` |
| `RegimeState` | `sentiment.py` | `cache:sentiment:regime` | `ts`, `as_of`, `memberships{}` and `raw{}` (exactly the five regime keys, each a number), `confidence`, `unclear`, `label`, `committed_label`, `transition` (`{from, to, progress}` or `null`), `evidence[]`, `evidence_detail[]`, `direction` (-1 / 0 / +1), `direction_strong`, `version_info{}` |
| `MomentumSnapshot` | `sentiment.py` | `cache:sentiment:momentum` | `schema`, `computed_at`, `session_date`, `regime{}`, `levels` (exactly `sector` / `industry` / `stock`, each a list), `rank_history{}`, `excluded[]`. The nightly momentum cascade: its own view, never part of the composite |
| `IncomeScan` | `options.py` | `cache:options:income` | `candidates[]` (heterogeneous rows: credit spreads and cash-secured puts in one ranked list), `scanned_symbols`, `vol_filtered`, `errors[]`, `warnings[]`, `ts` |
| `MatrixSnapshot` | `options.py` | `cache:options:matrix` | `date`, `session_date`, `ts`, `rows[]`, `premium{}`, `error` |
| `NetPremiumSnapshot` | `options.py` | `cache:options:net_premium` | `session_date`, `ts`, `series` (`{symbol: [[ts, call_prem, put_prem], …]}`), `error` |
| `ScanFunnel` | `options.py` | `cache:options:scan_funnel` | `timestamp`, `symbols{}` |
| `ScalpView` | `options.py` | `cache:options:scalp` | see the Options service's `cache:options:scalp` |
| `PaperAccountView` · `RescueSummary` · `PaperTradesView` · `LedgerCaps` · `PaperCreateResult` | `options.py` | the five money-path views: `cache:options:paper_account`, `:rescue_summary`, `:paper_trades`, `:ledger_caps`, `:paper_create` | Small on purpose: the container shapes and the few numbers a wrong value of would be read as a real one. The service publishes the payload it validated (not `model_dump()`), so extra keys pass through. A payload that fails is **not published**, the last good view stays, and the failure is counted as a degrade (`options.contract.<view>`) |
| `RescueAdvisory` | `options.py` | `cache:options:rescue:<position_id>` | `position_id` (a paper id, a captured `signal_id`, or a slot name such as `adhoc`), `source` (`paper` / `captured`), `symbol`, `strategy`, `state` (`ok` / `watch` / `tested` / `critical`), `heat`, `mark`, `context[]`, `candidates[]`, `hold`, `verdict`, `priced_from_version`, `ts`, `error` |
| `RescueCandidate` | `options.py` | (embedded in `RescueAdvisory.candidates`) | `action`, `label`, `applies`, `apply_kind` (`execute`\|`advisory`), `gross_cash`, `commission`, `net_cash`, `realized_pnl`, `new_max_loss`, `new_breakeven`, `new_short_delta`, `new_width`, `new_expiry`, `dte_after`, `est_fill_legs[]`, `rationale[]`, `context[]`, `warnings[]`, `score`, `outcome` (the whole trade after this choice, or `null`) |
| `RescueLeg` · `RescueMark` | `options.py` | (embedded in `RescueCandidate.est_fill_legs` and `RescueAdvisory.mark`) | one estimated fill leg; the position's current mark |

---

# Per-Service Reference

Each service is an async FastAPI app built by `services/_scaffold.py:make_app`,
which provides the lifespan, the command-consumer loop, and a `GET /health`
endpoint. `up` is **false**, with a `reason`, when the service's scheduler has
stopped or its last tick is older than `[health] tick_stale_sec` (600 s) in
`config/services.toml`. Other keys: `scheduler_alive`, `scheduler_uptime_s`,
`scheduler_last_tick_age_s`, `dead_letters` (commands the service could not run,
kept for reading and never re-run; `null` if the count cannot be read),
`degrades_total` and `degrades`. A service may add keys of its own through
`make_app(health_extra=...)`, a function of the bus that returns a dict: it can
add keys and never change one the body already has, `up` included, and a
function that raises is counted in `degrades` and leaves the body as it was.

Each command stream has a thread of its own for its blocking read and its
handler; scheduled work shares a pool of `[pool] workers` threads
(`config/services.toml`). On `cmd:options` the long, self-contained commands
(`handlers.SLOW_LANE`: `rescan`, `swing_scan`, `gamma_analyze`, `gamma_explain`,
`gamma_history`, `calc_rate`, `dossier`, `x_post`, `x_post_report`,
`scalp_refresh`, `scalp_prob_refit`, `model_health_rebuild`, `trade_review`) run
on a second, serial **slow lane**, so a paper, reprice or rescue command never
waits behind one. Nothing that changes a paper book is on it. `cmd:xfeed` has a
slow lane too (its three account commands).

The consumer drops a command older than `[age] replay_max_sec` (900 s) unless the
service lists it as safe to run late (`make_app(late_ok=...)`; the options
service's `SAFE_LATE` is `refresh_paper`, `paper_reload`, `captured_reload` and
`calibration_refresh`, which only re-read a local store). The options dispatcher
also refuses its replay-guarded commands (`handlers._REPLAY_GUARDED`) once they
are older than `side_effect_max_sec` (180 s): `rescue_apply`, `gamma_analyze`,
`calc_rate`, `dossier`, `trade_review`, `x_post`, `x_post_report`,
`scalp_refresh`, `scalp_prob_refit`, `paper_reset`, `paper_close`,
`paper_delete`, `paper_delete_closed`, `captured_close`, `set_autoclose` and
`set_manual_paper_lifecycle`. `paper_create` and `income_open` keep a check of
their own on the same 180 s, because they answer the page with a `stale`
outcome. A dropped `paper_create` or `x_post` is answered on its result view
(`make_app(on_dropped=...)`). A command whose handler raises is dead-lettered
(reason `handler raised`) and acked; it is never retried.

## Sentiment service — :8210

**Entry:** `services/sentiment_svc/app.py`. **Scheduler:** full refresh at startup,
composite-only every 120 s in the regular session (at most once per 15 minutes
outside it), trend recompute gated to 15 min, the blended regime every 5 minutes,
the Bull / Bear Map's day moves and the streamed order flow every 30 s (the map
every 5 minutes while the market is closed), rotation at startup, and the momentum
cascade once a night (`config/sessions.toml [slots.momentum]`).
After the session close (`config/sentiment.toml [after_close] hold`, on by
default) the composite view is republished unchanged with `held: true` until
the next trading day's pre-market start (03:00 Central), and the trend is not recomputed
outside the session.

**Commands (`cmd:sentiment`):**

| Type | Args | Effect |
|------|------|--------|
| `refresh` | — | Full refresh: load snapshots + live data, recompute trend if due; publish composite, history, sectors. |
| `refresh_rotation` | — | Rotation assessment + S&P weights + risk threshold. |
| `refresh_momentum` | — | The Momentum page's manual button: a forced run of the momentum cascade (a multi-minute job), then `cache:sentiment:momentum`. One run at a time. |
| `refresh_bullbear` | — | Republishes `cache:sentiment:bullbear` now: the stored momentum tree with live day moves. |

**Published views:**

| Cache key | Event | Payload |
|-----------|-------|---------|
| `cache:sentiment:composite` | — | `{live, composite_at, proxy_up, derived, session, held, refresh_sec}`: `session` is the ISO date of the session the reading was scored in (null outside one), `held` is true while the closing reading is being kept (`composite_at` is then the time of that reading), `refresh_sec` is the time to the next refresh; `derived.sector_value` is the cap-weighted sector move the Sector Performance score was read from; `derived.bias` is one of Bullish, Leans Bullish, Neutral, Leans Bearish, Bearish (`derived.signal` is no longer published; the bridge file keeps its own `bias` and `contrarian_signal` words); `derived.momentum_pos` is that change as a 0 to 1 position across the Desk's five-segment Momentum gauge (null with too little history); `derived.momentum` is the three-session change as a word (Rising Fast, Rising, Flat, Falling, Falling Fast, or null with too little history) |
| `cache:sentiment:history` | (none) | `{snaps[], spy[]}` |
| `cache:sentiment:sectors` | — | `{sector, industries, sector_at, summary}` |
| `cache:sentiment:rotation` | — | `{assessment, weights, risk_threshold, error}` |
| `cache:sentiment:intraday_history` | — | `{points[]}`: the composite's intraday samples, recorded in the regular session |
| `cache:sentiment:regime` | `events:sentiment:regime` | The `RegimeState` contract: the blended five-regime read. `skip_unchanged` |
| `cache:sentiment:regime_history` | — | `{points[]}`: the regime's samples |
| `cache:sentiment:momentum` | — | The `MomentumSnapshot` contract. A payload that fails it is not published and the last good one stays |
| `cache:sentiment:bullbear` | — | The Bull / Bear Map: the nightly momentum tree plus live day moves. `skip_unchanged`; `quoted_at` is when the moves last changed |
| `cache:sentiment:order_flow` | — | `{<symbol>: {aggressor_ratio, n, ...}, ...}`: the streamed aggressor ratio, an input to the market-state classifier. No page reads it |

## Options service — :8211

**Entry:** `services/options_svc/app.py`. Besides `cmd:options` it reads six more
streams, each on a loop and consumer group of its own (`make_app(extra_consumers=...)`):
`cmd:live_order` (below) and the public site's five (*Public request streams*,
below). **Scheduler:** auto-scan (15-min slots,
08:00–15:15 CT, each started `[windows.scan] offset_min` = 2 minutes after the
quarter hour), GEX collection (1-min slots, 08:00–15:20 CT; from 06:30 for
ETH-eligible symbols; `/ES` and `/NQ` on the Globex week when `[futures] gamma`
is on), Paper Account entry + manage (hourly at the top of the
hour, 09:00–14:00 CT, no 15:00 run — also refreshes the Paper Ledger), the paper
books' settle-only pass just after the close (`[slots.paper_settle]`, 15:05 CT,
moved with a half day's close), captured-signal auto-manage (5-min
slots, 08:00–15:15 CT, when auto-close is on), the tracked structures' cycle
(every 15 minutes in session), the periodic tick (every tick in market hours,
every 5 minutes outside them: the Opportunity Board's spot overlay,
`handlers.refresh_matrix_spots`, and `publish_gex_status`, both
skip-unchanged), the once-a-day income scan (`[slots.income]`), the scheduled
Dealer Positioning briefings (`[slots.analyze]`: premarket, open, midday, close;
each a Claude call), the trade idea slots (`[slots.trade_idea]`) with the
self-managed rows' 5-minute marks, the daily 0-DTE condor (`[slots.daily_condor]`),
the nightly calibration and Model Health, the Opening Scalp's morning call (08:36 CT, `[slots.scalp]`), its 15-minute
calls (08:51, 09:06 ... 13:51 CT, `[intraday]`) and its nightly pass (16:20 CT,
`[slots.scalp_bars]`: bar top-up, study rebuild, grading, intraday grading, the scorecard
republished into `cache:options:scalp`, then the intraday study rebuild) and its weekly refit
of the chance-of-target weights (Saturday 08:00 CT, `[slots.scalp_prob]`, weekday
`[prob] refit_weekday`; fires on no trading-day gate and publishes nothing).

**GEX collection and the raw feed.** Each one-minute poll is
`gex_collector.fetch_minute` (the chains, through the proxy) then `derive_minute`
(the rows in `gex_history.db`, priced at the minute). In `config/feed.toml`
`[feed] mode = "tee"` the fetched minute is also written to the raw chain store
(`shared/raw_store.py`: one SQLite file per session, tables `chains`, `minutes`,
`gaps`), and a shadow check re-derives it and publishes its counts and timings to
`cache:feed:shadow`. It adds no Schwab call. The Technical Reference's *The
one-minute GEX collection and the raw feed* has the diagrams and fields.

{{diagram: minute-collection | The one-minute collection today, and what tee adds beside it}}

**Commands (`cmd:options`):**

| Type | Args | Published view |
|------|------|----------------|
| `rescan` | — | `cache:options:scan` |
| `calibration_refresh` | — | `cache:options:calibration` — rebuilds the realized-outcome calibration from `signals.db`. Also run by the scheduler at start and nightly; a command as well so it can be filled where schedulers are off. Safe to run late |
| `swing_scan` | `{symbol, dte_min, dte_max, put_d_min, put_d_max, call_d_min, call_d_max, min_cr_fraction, expiry_choice?}` — `dte_max: null` is **no upper limit** (every listed expiry). A MISSING key takes the handler default, each on its own, and the defaults are the Strategy Finder's untouched scan: `dte_min` 0, `dte_max` null (no limit, so a large chain answers with the choices), the Balanced bands ±0.10–0.20, `min_cr_fraction` 0.10, every group. The page always sends every key but `families`. Every listed expiry in the range is built, a report is flagged rather than dropped, and the best 25 rows of each `type` are kept. **A large range asks first:** more than 30 listed expirations inside `dte_min`..`dte_max` (counted on Schwab's `daysToExpiration`) and no `expiry_choice`, and the answer is the choices — no chain is fetched. `expiry_choice` is one of `next_30` (DTE ≤ 30) · `next_90` (DTE ≤ 90) · `monthly` (Schwab `expirationType` `S` only) · `all`, and builds only those expirations; it is **ignored** on a range of 30 or fewer (the whole range is scanned); an unknown key is refused and answers with `error` set. The Income Window never asks. Measured live, whole chain: NVDA 13.5 s, SPY 26–27 s, `$SPX` 40.1 s | `cache:options:swing` — `{signals[], view, filtered_out, vol_filtered, not_shown, spot, chain_missing, no_expiries_in_range, expiries_failed, needs_choice, expiration_count, expirations_scanned, choices, expiry_choice, symbol, params, error?}`. Published for **every** request: a scan that raises still answers, with `signals: []` and `error` = the exception's class name (test it for truthiness). `spot` is `null` when no price was read, never 0; `expiries_failed` is `null` when the expiration list was unavailable (not counted, which is not zero), and on a choice counts only the **chosen** expirations that failed. `needs_choice: true` marks the chooser answer (`signals: []`, `expiries_failed` 0). `expiration_count` is the in-range count (`null` with no expiration list). `choices` (a large range only, else `null`) is `[{key, label, count, est_seconds}]` in the order above, `est_seconds` = `count × 0.75` rounded half up; a count of 0 is still listed. `expiry_choice` is the key applied and `expirations_scanned` how many it kept — both `null` unless a choice was applied. The IV analysis and expected move stay the whole chain's under any choice. Each row carries `earnings_status`, and a row open through a report adds `spans_earnings: true` + `earnings_date` |
| `income_open` | `{row, qty}` — opens one Income Window candidate (a cash-secured put or a covered call) into the Paper **Account**, not the Ledger. A command older than 180 s is answered `stale` | `cache:options:income_open` (TTL 600 s), written on **every** outcome, a refusal included; `cache:options:paper_account` on a successful open only |
| `refresh_paper` | — | `cache:options:paper_account` |
| `paper_entry` | — | `cache:options:paper_account` |
| `paper_manage` | — | `cache:options:paper_account` |
| `paper_reset` | `{starting_balance}` | `cache:options:paper_account` |
| `paper_create` | `{signal, qty}` — opens into the Paper **Ledger** only if every risk cap in `shared.book_caps` clears against the Ledger's own open trades (its own per-trade cap — none as shipped, `ledger_max_risk_per_trade = 0` — $1,500 per symbol and $1,500 per sector, plus the Account's position-count and deployment caps); a refusal writes nothing | `cache:options:paper_trades` + `cache:options:paper_create` — the outcome, written on **every** answer with a 600 s TTL: `{status, symbol, type, expiration, qty, rungs[], seq, ts}` plus, by `status`: `opened` → `trade_id`; `refused` → `code` (the binding rung), `message` (a plain sentence), `max_quantity` (the largest quantity that clears every cap now; `0` when none does); `error` / `stale` → `message`. `status` is one of `opened` · `refused` · `stale` · `error`. `seq` rises on each publish, so two identical refusals are two answers; the `:ver` counter can reset to 1 when the TTL expires, so compare versions with `!=`. Each rung is `{code, kind, scope, used, after, cap, binds, skipped}` — `kind` `count` or `risk`, a skipped rung has `used`/`after`/`cap` `null` and `binds: false`; `rungs` is `[]` on `stale` and on errors raised before the caps ran. `qty` is `null` on `stale`, the as-sent value on a bad quantity, and absent when the command raised. A command that **raises** publishes an `error` (`message` *The paper ledger could not process the request.*) and is then dead-lettered |
| `paper_reload` | — | `cache:options:paper_trades` |
| `paper_close` | `{trade_id, debit}` — on a trade-idea row (`source == "trade_idea"`) the close is booked by `idea_ledger.manual_close`, exit reason `MANUAL`, and the typed `debit` is the stored `exit_debit` (the Ledger's convention: paid for a credit row, received for a debit row) | `cache:options:paper_trades` |
| `paper_delete` | `{trade_id}` | `cache:options:paper_trades` |
| `paper_delete_closed` | — (deletes every CLOSED / EXPIRED row **except the self-managed rows**: a trade idea, the daily condor, a shadow idea or a vetted idea, by `source`. Those are evidence, so a closed one is stamped `cleared_at` and kept, and the Ledger's list hides it; `paper_delete` of a single such row still removes it). Replay-guarded | `cache:options:paper_trades` |
| `paper_analyze` | `{trade_id}` | `cache:options:paper_analyze` |
| `x_post` | `{text, tags[], link, image_b64?}` — an ad-hoc marketing post from the composer on the `/social` page (Social Cards; `/x` now redirects there). The image is refused over 5 MB or when it does not decode (logged, nothing posted). Replay-guarded | `cache:options:x_log` |
| `x_post_report` | `{report, mtime}` — enqueued by market_svc when the published market report changes; `report` is the `cache:market:summary` payload, `mtime` the epoch seconds of `latest.html`. Posted once per report (`report_date`, `slot`, `as_of`, `headline`); a report older than `x.report_max_age_min` (45), or of unknown age, is skipped. The report's own page (`/r/<day>-<n>-<slot>/`) is written first and linked when it exists. Facebook and Instagram follow, each once per report (`meta_reports`) and only with a page; a stale report is remembered there too. Replay-guarded | `cache:options:x_log` + `cache:options:x_reports` + `cache:options:meta_log` + `cache:options:meta_reports` |
| `scalp_refresh` | — | `cache:options:scalp` — runs the Opening Scalp's `scalp_call.run` now: before the 08:36 CT call time or on a closed day it republishes the last call under a `waiting` / `closed` state and fetches nothing. A call already published today is reused whole, so it only fills in a symbol with none, and no new call is built after entry + `time_stop_min` (09:35 CT). It then runs `scalp_intraday_call.run_slot` for the 15-minute slot whose window is open (`current_slot()`): inside a slot's window (its time up to `[intraday] grace_min`, 5 min) it fills only the symbols that slot has not frozen; outside every window it republishes the slots already published today and makes **no call**, so no `entry_ts` falls between slots. Replay-guarded and on the slow lane (it can fetch bars and three chains, about 30 Schwab calls, and a slot adds about 26 more) |
| `model_health_rebuild` | — | `cache:options:model_health` and the dated report — Model Health's Recompute button: scores the stated chances against their outcomes now, as the nightly step does, whatever `[model_health] enabled` says. Slow lane; not replay-guarded (a replay republishes the same view and bumps no version) |
| `scalp_prob_refit` | — | none published: fits the Opening Scalp's eight chance-of-target models (the 08:36 call and the 15-minute calls, each x four trades) from the stored history, walk-forward checks each and stores them in `scalp.db` `prob_models` under a **new version** (`scalp_prob_fit.refit`; older versions are never touched). The next call reads the new weights; no published call changes. Logs the version, the rows read per kind and the seconds. A failure stores nothing and is counted as a degrade (`options.scalp_prob`). The Saturday 08:00 CT scheduler slot runs the same refit. Replay-guarded (a replay would store another version for nothing) and on the slow lane |
| `captured_reload` | — | `cache:options:captured` |
| `captured_reprice` | — | `cache:options:captured` + `cache:options:captured_flags` |
| `captured_close` | `{signal_id, exit_val, reason}` | `cache:options:captured` |
| `set_autoclose` | `{enabled}` (default true) — the Settings switch for the scheduled captured-signal auto-manage cycle; also saved to disk. Replay-guarded | `cache:options:autoclose_enabled` |
| `set_manual_paper_lifecycle` | `{enabled}` (default false) — the Settings switch for the Paper Account's opt-in break-even lifecycle; also saved to disk. Replay-guarded | `cache:options:manual_paper_lifecycle` |
| `gamma_refresh` | `{symbol}` | `cache:options:gamma` + `cache:options:gamma_hist_{view}` |
| `gamma_explain` | `{symbol}` | `cache:options:gamma_explain` |
| `gamma_analyze` | — (a paid Claude call; replay-guarded) | `cache:options:gamma_analyze`; the briefing is also stored to history under an `adhoc-HHMM` slot and `cache:options:gamma_briefings` republished |
| `gamma_history` | `{date, slot?}` — rebuilds the briefing history report for that day (one slot, or all of them) from the stored briefings; no Claude call | `cache:options:gamma_history` (the HTML) |
| `sim_fetch` | `{symbol, lazy?, expiries?}` — `lazy` lists every expiration and fetches contracts for the nearest two plus `expiries` | `cache:options:sim_chain` (the thinned chain from the same fetch — written first), then `cache:options:sim_meta` (a lazy fetch adds `expirations`: every listed expiry) |
| `sim_fetch_expiry` | `{symbol, expiry}` | adds one expiry to the stashed snapshot; merges its chain into `cache:options:sim_chain`, then `cache:options:sim_meta` with `added`. A symbol with no snapshot or an unlisted expiry writes nothing |
| `sim_run` | `{symbol, legs[], dt, mult}` (legs: `{kind, strike, expiry, side, qty}`; legacy `{expiry, kind, strike, direction}` single-leg args still accepted) | `cache:options:sim_result` — `{spot, symbol, legs, dt, mult, whatif_rows, whatif_baseline, ivshock: {base, shock, units: "position"}}`; the four inputs are echoed so a reader can match a result to what it asked for |
| `sim_replay` | `{symbol, legs[], lookback}` (same multi-leg shape; legacy single-leg args still accepted) | `cache:options:sim_replay` — adds `value` + `pnl` per bar and `units: "position"` (Greeks × 100 × qty) |
| `calc_load` | `{symbol, lazy?, expiries?}` — `lazy` (the Calculator) lists every expiration via Schwab `/expirationchain` and fetches strikes for the nearest two plus `expiries`; without it (Rescue) the fixed today..+60-day fetch | `cache:options:calc_chain` (a lazy load adds `expirations`) |
| `calc_load_expiry` | `{symbol, expiry}` | merges one expiry's strikes into `cache:options:calc_chain`, marked `added` (and `failed` if Schwab returned nothing). A click for another symbol or an unlisted expiry writes nothing |
| `calc_compute` | `{strategy, spot, iv, rate, ivadj, qty, expiry, legs[], range_*}` (each leg carries its own `expiry`/`qty`; `strategy="CUSTOM"` or any non-PCS/CCS/IC/single code → generic numeric summary) | `cache:options:calc_result` |
| `calc_iv` | `{spot, strike, option_type, mark, expiry, rate?}` — implies the volatility from an option's mark at the intraday time to expiry | `cache:options:calc_iv` |
| `calc_rate` | (a command older than 180 s is dropped, as for `dossier`) `{request_id, symbol, structure, legs[]}` — `legs` in the Calculator's shape (`option_type`, `side`, `strike`, `expiry`, `qty`, `premium`); `structure` a Calculator template code or `"CUSTOM"`. Grades against `cache:options:calc_chain` (no chain fetch) with the Strategy Finder's `score_all` and `stamp_candidate`, without the quality cut or the volatility drop. Replay-guarded | `cache:options:calc_rating` — `{request_id, symbol, legs, row, error}`: `row` is a Strategy Finder candidate plus `grade`, `composite_score`, the checklist stamps, `vol_gate_blocks` and `structure_known`; `error` is a sentence when `row` is None (no chain, another symbol's chain, a contract the chain lacks, a failure). Always written, so a request is never left unanswered |
| `expected_move` | `{symbol, expiry, legs[], lookback}` (`lookback` defaults to `auto`) | `cache:options:expected_move` |
| `em_chain` | `{symbol}` (default `SPY`) | `cache:options:em_chain` — the expirations and strike ladders behind the Expected Move page's dropdowns |
| `dossier` | (No page sends it since 2026-12-27, when the Symbol Snapshot replaced the Symbol Dossier; the handler remains.) `{symbol}` — cleaned by `shared.symbols.clean_symbol` (upper-cased, `[A-Z$][A-Z0-9$.]{0,7}`); anything it refuses is logged and writes nothing, because the symbol becomes part of the key name. Replay-guarded (a command older than 180 s is dropped). **Deduplicated** (`DOSSIER_DEDUP_SEC` = 60): if that symbol's dossier was written less than 60 s ago — measured on the envelope's own `ts`, the write time — the command is dropped and nothing is fetched or re-published. A recent success or `no_quote` blocks the fetch; a recent `fetch_failed` does **not** (a retry costs at most one quote call). An unreadable envelope counts as no recent dossier. Otherwise one fetch of **4 Schwab calls, 5 at most** (quote · GEX chain today..+7 d · 1-year daily price history · IV chain +20..+45 d · the IV analysis' own today..+60 d fallback when that window is empty); a `no_quote` or `fetch_failed` answer spends one | **`cache:options:dossier:<SYMBOL>`**, **TTL 900 s**, per symbol so two tabs never share a slot — `{symbol, error, fetched_at, spot, day_pct, flip, put_wall, call_wall, net_gex, iv_rank, current_iv, hv_current, earnings_status, earnings_date}`. Every key is always present; an absent reading is `null`, never 0. `fetched_at` is naive Central ISO. `current_iv` / `hv_current` are **percents** (48.5 = 48.5%); `iv_rank` is the scan's Vol Rank; `day_pct` is always `null` (no day-change parser is shared for a raw quote). `earnings_status` is three-valued: `upcoming` · `none_scheduled` · `not_listed` (the calendar has no data — not "no report"). Walls are assigned by side of spot, and both are `null` when `net_gex` is exactly `0.0` (the after-hours all-zero grid, whose walls would be an argmax tie-break); `flip` is kept either way. `error` is `null` on success, `"no_quote"` when Schwab **answered** and quoted nothing usable for the symbol (a typo — the other legs are skipped), or `"fetch_failed"` when the quote request itself failed (non-200 or raised: proxy down, timeout, token) — the ticker may be fine. One of the three later legs failing blanks only its own keys and records a degrade (`options.dossier_gex` · `_vol` · `_earnings`) |
| `rescue` | `{position_id, source?}` — `source` is `paper` (default; the id is the paper position's integer id) or `captured` (a captured `signal_id`, advisory only) | `cache:options:rescue:<position_id>` (TTL 6 h) |
| `rescue_adhoc` | `{spec, slot?}` — the same ranked advisory for a trade the paper book does not hold, described by `spec`; advisory only, never an Apply. `slot` is `adhoc` (the Rescue page's form, the default) or `portfolio` (the Portfolio page's Rescue button); any other value is answered on `adhoc` | `cache:options:rescue:<slot>` |
| `trade_review` | `{spec, request_id}` — the Portfolio page's Review: the rescue menu, the gain-side moves, the symbol's dossier and headlines and the market regime, then ONE Claude call whose figures are checked against the app's facts (a reply that writes a figure of its own is withheld). Nothing is sent to Schwab. Replay-guarded, slow lane. Off while `config/portfolio.toml` review is disabled (answered `ok: false`) | `cache:options:trade_review` — one answer at a time; match `request_id` |
| `rescue_apply` | `{position_id, candidate}` — replay-guarded; the service applies **its own** candidate from the menu it published for the position, found by the echoed candidate's action and contracts; the echo's prices, cash and risk are ignored. No menu, or no matching row, applies nothing | `cache:options:rescue:<position_id>` |

**Scheduled (not command-driven):** `rescan` (auto-scan window), `refresh_matrix_spots`
(the periodic tick, skip-unchanged), `collect_gex_snapshots` + `publish_gex_status` +
`publish_gamma_symbols` (GEX window), `run_manage_and_refresh` (paper-manage window).
The paper-manage cycle also overlays `rescue_state` / `heat` onto
`cache:options:paper_account` and publishes `cache:options:rescue_summary` (tested +
critical counts) for the nav badge.

**Candidate stamps.** Every candidate row on `cache:options:scan` (and so
`scan_day`), `cache:options:swing` and `cache:options:income` is stamped at publish
time by `compute.stamp_candidate` — from `rescan` (the 0-DTE, swing and Directional
lists and the two `structures_*` lists), `swing_scan` and the income scan. Stamping is best-effort **per row**: a row
whose stamping raises may be left without some stamps, the rows after it are still
stamped, and the pass records one degrade (`options.stamp_scan` · `options.stamp_swing` ·
`options.stamp_income`). On a scan, a symbol whose earnings lookup fails also records
`options.stamp_scan_earnings` (once per symbol) and is stamped `not_listed` with no
date. Every stamp is `null` when unknown, never a guessed zero.

| Field | Meaning |
|---|---|
| `ledger_risk_basis` | The unrounded figure the Paper Ledger books risk from: `{"per_share": x}` (credit structures) or `{"per_contract": y}` (debit structures). `shared.book_caps.booked_risk(basis, qty)` is exactly the `max_loss_total` the Ledger books for `qty` contracts. `null` when the Ledger would refuse the structure or book no positive risk |
| `ledger_risk_per_contract` | `booked_risk(basis, 1)` — the booked risk of one contract, for display. ⚠ Do not multiply it by a quantity: it is cent-rounded, and a sub-cent per-share figure books differently (use the basis) |
| `friction_pct` | The round-trip bid-ask width as a percent of the per-share credit or debit. `null` for any row holding a share leg, and when a leg's quote is missing or crossed |
| `em_to_expiry` | The daily expected move × √max(DTE, 1), in dollars |
| `vol_floor` | The IV-rank floor for the row's trade type (`config/scanner.toml`); a Directional row takes its DTE window's — DTE 0–4 the 0-DTE floor, later the swing floor |
| `iv_rank_known` | Whether the row had an IV rank to gate on |
| `earnings_status` · `earnings_date` | The earnings coverage and next report date. Stamped on scanner and Strategy Finder rows; an income row already carries its own |

**`cache:options:scan`** carries five candidate lists. `signals_0dte` and
`signals_swing` are credit spreads and iron condors in the engine's flat shape
(`short_strike` / `long_strike`, per-share dollars, the premium composite).
`signals_directional`, `structures_0dte` and `structures_swing` are the
**normalized** shape: a `legs` list, per-contract dollars, `rr` (a ratio),
`breakevens` (a list) and the Fit + Quality score. The two `structures_*` lists
(since 2026-10-06) hold everything else the 0-DTE and Swing windows build — debit
spreads, straddles and strangles, butterflies and condors, and on Swing calendars
and diagonals, and since 2026-10-07 ratio backspreads. Each of their rows also
carries `group` (`VERTICAL` / `STRADDLE` / `BUTTERFLY` / `CALENDAR` / `RATIO`,
the family that built it), on a backspread `target_breakeven` (the far
breakeven, the one the score reads), and, when it buys premium and
was kept through an earnings report, `spans_earnings: true` with `earnings_date`.
A payload cached before the two lists existed validates with both empty. They are
not pushed and not counted by `compute.build_matrix`; they are recorded as
tracked rows (`cache:options:tracked`, below). Do not assume one shape across the
five lists, and do not rank a row of one shape against a row of the other.

**`cache:options:tracked`** — the scanner's structures that are recorded to be
measured, never traded (`services/options_svc/tracked.view`). Published at
service start, after each tracked cycle (every 15 minutes in session) and on
`captured_reload`; an unchanged view is not rewritten.

```
{date, counts: {open, closed, closed_today},
 open:  [{signal_id, symbol, strategy, family, scanner_type, expiration,
          dte_at_entry, entry_credit, entry_max_loss, entry_max_profit,
          entry_score, entry_grade, entry_underlying, unbounded,
          entry_spans_earnings, first_seen_ts, current_value, unrealized_pnl,
          current_underlying, recommendation, recommendation_reason,
          last_mark_ts, legs: [{kind, side, strike, expiration, qty, ...}]}],
 closed_today: [{signal_id, symbol, strategy, exit_reason, exit_value,
                 realized_pnl, close_ts, ...}],
 stats: [{strategy, family, n, wins, win_pct, total_pnl, avg_r, unmarkable,
          unbounded, through_earnings}]}
```

`entry_credit`, `current_value`, `exit_value`, `entry_max_loss` and
`entry_max_profit` are per share. `entry_credit` is signed (a debit is negative),
and `current_value` / `exit_value` are the cost to close, so a position worth
money carries a negative one. `unrealized_pnl` and `realized_pnl` are dollars for
one contract. `realized_pnl: null` with `exit_reason: "UNMARKABLE"` means the row
has no result; it is not a zero. `expiration` is the FRONT expiration; a calendar's
back month is on its second leg.

**Reading `signals.db` yourself.** Tracked rows have `scanner_type` `0DTE_STRUCT`
or `SWING_STRUCT` (`shared.structures.TRACKED_SCANNER_TYPES`) and no strike
columns. Every multi-row reader in `signal_db` leaves them out unless called with
`tracked=True`, which returns only them. A query of your own over `signals` must
add `shared.structures.not_tracked_sql(prefix)` unless it means to read them.

**`cache:options:scan_day`** — the day union the Option Signals screen and the Symbol
Snapshot's board read: `{date, scan_seq, signals_0dte[], signals_swing[],
signals_directional[], structures_0dte[], structures_swing[], setups, truncated?}`. `date` is the **Central** trading date —
check it before trusting any row's `live`, because a failed first merge of a new day
leaves yesterday's envelope in place. `scan_seq` is this scan's 1-based number within
the day. Each row is the scan's row plus `live`, `stale_since` (when it dropped out;
`null` while live) and **`setup_key`** — `SYMBOL|TYPE|EXPIRATION`, strikes excluded
(the row's front expiration — its `legs` only when the top-level field is
unreadable), or `null` when a part is
missing. ⚠ `setup_key` is a **lookup into `setups`, never a row key**: row identity
stays `id`, and two adjacent strikes on one expiry are two rows sharing one entry.
`setups` is `{setup_key: {seen, scores[], gaps, last_seq, last_live, first_seen |
age_unknown}}` — `seen` the scans it was live in, `scores` its best composite per
scan (the last 40), `gaps` how many times it went absent and came back. A setup whose
start was not observed (the map rebuilt mid-session) carries `age_unknown: true` and
**no** `first_seen`; nothing is ever stamped with the current time to fill the gap.
`setups` is always present; an empty map on a scan whose persistence step failed
(degrade `options.merge_setups`) means "no reading", never "all new". `truncated`
(`{list: n_dropped}`) appears only when the 2000-per-list cap evicted stale rows; the
map is trimmed after the rows and never loses an entry a surviving row references.

**`cache:options:scan_funnel`** — `{timestamp, symbols: {SYMBOL: account}}`, the
per-symbol account of why a symbol did or did not produce a signal. Each account is
`{price, iv_rank, hv_current, current_iv, earnings_date, stop, buckets}`:
`hv_current` is 30-day realised volatility and `current_iv` the ATM implied
volatility, both **percents**, `null` when the IV analysis did not measure them;
`stop` is `null`, `"no_quote"` or `"no_data"`; `buckets` is keyed `0DTE` / `SWING` /
`DIRECTIONAL` / `STRUCT_0DTE` / `STRUCT_SWING`. The two `STRUCT_*` buckets (since
2026-10-06; a funnel written before then has neither) are flat, like
`DIRECTIONAL`: `{built, vol_gate, earnings, score_cut, capped, outside_rth,
emitted, build_failed}`, with `built == vol_gate + earnings + score_cut + capped
+ outside_rth + emitted` unless `build_failed`. `earnings` counts candidates that
sell premium (or whose vega could not be read) and would be held through a report.
A window the scan had no chain for leaves its `STRUCT_*` bucket at zero; the credit
bucket for the same window (`chain: false`) says why. `outside_rth` (a spread
bucket's `spreads.outside_rth`, a flat bucket's own `outside_rth`) counts the rows
held back because the scan finished outside the regular 08:30–15:00 CT session;
outside it all five of `cache:options:scan`'s candidate lists are empty and
`warnings` carries the reason. A funnel written before 2026-10-02 has no such key.
Written after every scan with `skip_unchanged`.

**`cache:options:ledger_caps`** — the Paper
Ledger's book, as the Paper dialog's preview reads it:
`{limits, starting_balance, realized_pnl, equity, open[], sectors, unmapped_prefix}`.
`limits` is the Ledger's rung map (`max_risk_per_trade`, `max_deployed_risk_pct`,
`max_positions_per_symbol`, `max_risk_per_symbol`, `max_positions_per_sector`,
`max_risk_per_sector`, `max_positions_per_expiry`); `equity` is `starting_balance` +
`realized_pnl` of closed trades; each `open` row is
`{symbol, expiration, max_loss_total, sector}`; `sectors` is the **whole**
`config/sectors.toml` symbol → sector table, so a reader buckets any symbol with
`shared.book_caps.sector_bucket(sectors, symbol)` (an unmapped symbol is its own
`unmapped_prefix` + symbol bucket; `unmapped_prefix` is informational). Written by
`handlers.refresh_ledger_caps` with `skip_unchanged` (an unchanged book bumps no
version and fires no event), under a lock, at the end of every `refresh_paper_trades`
— after every Ledger-changing command (`paper_create`, `paper_reload`, `paper_close`,
`paper_delete`, `paper_delete_closed`; not `paper_analyze`, which publishes only
`cache:options:paper_analyze`) and the paper-manage cycle — even when that view's
own publish raises, and once at service start. A failure is a degrade
(`options.ledger_caps`), never a raise. No TTL. **Self-managed rows are not in it**
(`idea_ledger.SELF_MANAGED_SOURCES`: `trade_idea`, `daily_condor`, `idea_shadow`,
`idea_vetted`): they are left out of `open` and out of `realized_pnl` (so out of
`equity`), because they are not held to the caps.

**Trade-idea rows on `cache:options:paper_trades`.** The trade idea
(`handlers.run_trade_idea`) books each posted idea as an ordinary row of `trades.db`
with `source = "trade_idea"` (the only marker; `notes` reads "Trade idea") through
`idea_ledger.book`, which evaluates no cap. Beyond the Ledger's usual fields it carries
`idea_id`, `idea_posted`, `idea_grade`, `idea_score`, `idea_label`, `target_pnl` and
`stop_pnl` (dollars per contract, positive), `last_mark_pnl` / `last_mark_at` (the latest
5-minute mark, per contract), `mae_pnl` / `mae_at` (the worst point, per contract, `0.0`
until a mark goes negative; a settlement or a hand close lowers it too), `exit_time` and
`exit_reason` (`TARGET` · `STOP` · `EXPIRED` ·
`MANUAL`), `exit_debit` and `exit_debit_total`. An OPEN idea row's `unrealized_pnl` is
`last_mark_pnl x quantity` at any hour. The 5-minute cycle (`scheduler.idea_marks_due` →
`handlers.run_idea_marks_and_publish`, gated by `[idea_trades] mark_interval_min`)
republishes the view without a chain reprice, and a mark appends no `trade_events` row.
Three more sources book and are followed the same way, and are told apart by
`source` alone: `daily_condor` (the 0-DTE iron condor booked at 08:45 CT by
`daily_condor.py`), `idea_shadow` (booked after a scan by `idea_shadow.py`, never
posted) and `idea_vetted` (booked after each hourly idea by `idea_vetted.py`, only
when its pick differs from the hourly's, never posted). A reader that means "any
row the app manages itself" tests `idea_ledger.is_self_managed`; `is_idea` is the
narrower "a posted idea".

**`cache:options:scalp`** — the Opening Scalp page's
only view. Validated on write by `shared.contracts.options.ScalpView`; one that fails is
not published and is counted as a degrade (`options.scalp_view`). Published at 08:36 CT,
on a `scalp_refresh`, and (as `waiting` / `closed` / `error`, carrying the last call) by
every other run. After the nightly grading it is republished with only `scorecard`
replaced (`scalp_call.republish_scorecard`: no build, no fetch, `symbols` unchanged).
`scalp_call.run` and that republish hold one lock, so two builds never run at once.

Top level: `{day, call_day, generated_at, state, symbols, rules, context, scorecard,
next_call, intraday}`. `intraday` is the 15-minute calls' section, described below; the
08:36 publish and the nightly scorecard republish carry it forward unchanged.
- `state` is `call` (a call was built), `waiting` (a trading day before the call
  time: the later of the 08:35 entry and the `[slots.scalp]` time, so 08:36 CT),
  `closed` (not a trading day) or `error` (an unexpected failure). In the last three,
  `symbols` is the **last published call** and `call_day` says which day's it is:
  compare it with `day` before reading a call as today's. `rules` (the target, stop,
  time stop, strikes, volatility multiplier and minimum sample the numbers were made
  under) is present only on `call`.
- `next_call` is the next scheduled call, ISO with the Central offset: today's slot while `waiting`, otherwise the next trading day's.
- `context` is `{report_url, news[], flow[]}`: the reports link, index headlines
  (`{title, url, source, published_at, tickers}`) and today's flow alerts on the scalp
  symbols since 08:30 (`{ts, symbol, type, side, text}`). Shown for context: **not in the
  study's rates.** The headlines and the report link are not in the chance of target
  either; the chance's `flow` factor is its own windowed count of bullish and bearish
  alerts, not this list.
  Both feeds are private views, so this view is read only by the private app.
- `scorecard` is `{days, window, symbols: {SYMBOL: {days, edge, caution, roles}},
  intraday}` from the graded record, or `{}` when nothing has been graded. `intraday`
  is present only once 15-minute calls have graded days: `{days, window, symbols:
  {SYMBOL: {days, blocks: {block: {days, edge, caution, by_word}}}}}`. `days` is
  distinct days throughout (the 08:36 sections count role-days). In a block, `edge`
  and `caution` are `{days, rows, wins, rate, p_base}` (`rows` is slot-roles; `rate`
  and `p_base` are `null` with none) and `by_word` is `{Confirms, Mixed, Contradicts}`,
  each `{days, rows, wins, win_rate}` for the long-with-the-move role. With no 08:36
  grades the scorecard can be `{"intraday": ...}` alone (no `days`, `window` or
  `symbols` at the top). On an 08:36 card `edge` and `caution`
  are `{days, wins, rate, p_base}` (`rate` and `p_base` are `null` with no days);
  `roles` is keyed by role, each `{n, win, loss, timeout, win_rate, chain_n,
  chain_win_rate}`. A win is the model's result; the chain's is beside it.

`symbols` is keyed by the symbol (`config/scalp.toml [universe] symbols`: `$SPX`, `SPY`,
`QQQ`, `/ES`, `/NQ`; a future is called on its own 0-DTE options, whose chain the proxy
serves from tastytrade, so it has a call only while that feed is running). An entry:

| Key | Meaning |
|---|---|
| `direction` | `1` opened up, `-1` down, `null` for none (a flat open, no opening bar, a failed build) |
| `bucket`, `alignment` | `low` / `mid` / `high`, and the 0–1 share of inputs that took a side and agreed; `null` when nobody voted |
| `entry_spot`, `entry_ts` | the close of the 08:30–08:35 bar and the 08:35 boundary (epoch seconds) |
| `inputs`, `agree` | each input's reading and its verdict: `1` agrees, `-1` disagrees, `0` dead zone, `null` absent. `open_range_ratio` is in `inputs` only |
| `vol_at_entry`, `vol_source` | the volatility index read (as a fraction) and which one |
| `chain` | `{spot, atm_iv, expiry}` of the 08:36 chain, or `null` when it failed |
| `sigma`, `sigma_source` | the volatility the strikes and points were priced at, and `chain` or `model` |
| `roles` | keyed `long_with`, `long_against`, `credit_with`, `credit_against`; see below. Empty when the symbol has no call |
| `highlight`, `avoid` | the role with an edge **above** its base rate (or `null`), and the roles with an edge **below** it |
| `chance` | the fitted chance of target (below). **Absent** when `[prob] show` is off, or on a call frozen before the feature existed; `null` for a symbol with no roles (flat, missed, failed, early close); otherwise `{version, fitted_at, by_role, beats_usual, pushes}` |
| `note`, `points_note`, `made_at` | why there is no call or no edge (`no measured edge`, `no opening bar yet`, `opened flat — no direction`, `missed the call window`, `the call could not be built`), why there are no points, and when the call was made. `missed the call window` is only for a morning that had a direction; after the window a flat open or a missing bar keeps its own note, with its inputs, and no `made_at` |
| `rules` | on a called symbol only (one with roles): `{target_pct, stop_pct, time_stop_min, min_premium, iv_scale}` as they were when the call was made. Grading walks the trade under these, never the evening's config |

A role is `{structure, p, lo, hi, n, p_base, n_base, edge, strikes, entry_value,
entry_source, win_points, loss_points, chance}`: `structure` is that morning's contract
(`long_call`, `long_put`, `pcs`, `ccs`); `p`, `lo`, `hi` the bucket's win rate and its
Wilson 95% interval, `n` the bucket's sample, `p_base` / `n_base` the all-mornings
rate; `edge` the study's verdict (Brier below the base rate at every multiplier); and
`strikes` (`[strike]` or `[short, long]`), `entry_value` (a debit for a long option, a
credit for a spread), `entry_source` (`chain` or `model`) and the underlying points to
the target and the stop (`win_points`, `loss_points`; a put's target is negative). A
rate that is not known is `null`, never `0.0`; `ScalpView` rejects a `p`, `lo`, `hi`,
`p_base` or `chance` outside 0..1. Every field has a default, so a payload Redis kept across
a restart still validates.

**`chance`** (an entry's, on the 08:36 entries and the intraday `latest` entries alike;
each role's own `chance` is that role's figure, copied from `by_role`):

```text
{version, fitted_at, by_role, beats_usual, pushes}
  version     the prob_models version the figure was made with; null = no weights stored,
              or the call had no direction (every figure is then null, never 0.5)
  fitted_at   when that version was fitted (ISO, Central offset), or null
  by_role     {long_with, long_against, credit_with, credit_against}: the chance 0..1 that
              the trade wins, or null (a model fitted on no rows says nothing)
  beats_usual {role: bool}: that role's model's walk-forward verdict at the fit - true only
              when its Brier score beat the usual rate's by at least [prob] min_brier_margin
              on weeks it was not fitted on
  pushes      [{factor, reading, points, days, assumed}] for the long_with trade, largest
              |points| first: the factor's key (price:<input>, slope_5|15|60, rsi_5|15|60,
              room, breadth_room, flip_side, netprem, flow, sentiment, block:midday,
              block:afternoon, regime:midday, regime:afternoon), its raw reading signed
              for the call (null for a gap; regime:<block> is never signed: +1 negative
              dealer gamma, -1 positive, null outside its block),
              its push in percentage points of chance, the distinct days its weight rests
              on (for display), and true while the model's data_share for that factor
              is under [prob] assumed_share (0.5): its weight still rests mostly on the
              starting assumption (less than half of it learned from data). A model
              stored without data_share reads every factor as assumed
```

The figure is frozen with the call: a later refit never changes a published entry, and
the grader reads the frozen one. A symbol's chance is computed after its verdict and
changes no rate, price or highlight.

**The `intraday` section** (the 15-minute calls; `scalp_intraday_call.run_slot`, validated
as part of the same `ScalpView`; `{}` before the first slot or in a payload written
before it existed):

```text
{day, slot, next_slot, time_stop_min, latest, timeline}
  day        ISO date the section belongs to; compare it with today's Central date
  slot       the latest slot published ("08:51" ... "13:51")
  next_slot  when the next call is made (ISO, Central offset); the next trading day's
             first slot after 13:51; on an early close, a slot whose trade would pass
             the close is skipped
  time_stop_min  the configured time stop: the page ends a slot that made no trade
             (every symbol flat or short of bars) at its entry plus this (60 when absent)
  latest     {symbol: entry}        the slot's call for each symbol
  timeline   [{slot, symbols: {symbol: {direction, highlight, word,
              edge_p, edge_p_base, n_days, chance, note}}}]   one row per slot published today,
              oldest first; chance is the named trade's (the highlighted role's, else
              long_with's)
```

An `latest` entry has the 08:36 entry's shape (`direction`, `bucket`, `alignment`,
`entry_spot`, `entry_ts`, `inputs`, `agree`, `vol_at_entry`, `vol_source`, `chain`,
`sigma`, `sigma_source`, `roles`, `highlight`, `avoid`, `note`, `points_note`, `rules`,
`made_at`) plus: `slot`; `block` (`morning` / `midday` / `afternoon`); `rates_basis`
(`"all stored days"`: the rates are over every stored day, only the edge flag is
walk-forward); `inputs_failed` and `inputs_note` (the bar symbols the call was built
without fresh bars for); `confirmation`; `dealer_line`. `entry_ts` is the slot floored to
the 5-minute boundary. `made_at` is the wall clock when the entry was built (the slot's
window is judged by the scheduler's tick, which can be earlier by the wait for the run
lock). Its inputs are `since_open`, `vwap_side`, `fut_15m`, `vol_change`,
`breadth_up_share` (a 0..1 share, never a percent) and one `etf:<fund>` per sector fund.
Its roles carry **`n_days` / `n_base_days`** (distinct days) in place of `n` / `n_base`,
and `wall_context` (a list of words naming any call or put wall between entry and the
target or stop). `note` is `no measured edge` (the usual), `flat over the last 15 minutes
— no direction`, `no bars for the last 15 minutes yet`, `missed the call window` (the
slot's trade was already over when it was built), `the market closes early today` (a
half day in `config/sessions.toml [early_close] days`, and the slot's trade would pass the early
close: no roles, nothing fetched or frozen) or `the call could not be built`.

`confirmation` is `{flow, netprem, dealer, sentiment, score, word, n_present,
n_sources, word_note, dealer_line, truncated}`. Each component is `{verdict, raw,
stale}`: `verdict` is `1` agrees, `-1` disagrees, `0` looked and found no side, `null`
no reading; `raw` holds the values it was made from, with a `state` (`ok`, `absent`,
`stale`, `stale_point`, `no_reading`, `no_entry_ts`, `other_day`, `error`) for flow,
net premium and the dealer read (flow is `other_day`, and stale, when the flow view's
`date` is not the slot's day). The **sentiment** component differs: its `raw.state` is
the regime name (`bullish`, `neutral`, ... or `null`) and its status is in `raw.source`
(`ok`, `absent` or `stale`). `score` is the weighted mean in -1..1 (`ScalpView` rejects
one outside it) and `word` is `Confirms`, `Mixed` or `Contradicts`. `n_present` is how
many of the `n_sources` (4) components gave a reading (a zero weight does not count);
with fewer than `[confirm] min_sources` (2) `score` and `word` are `null` and
`word_note` is `"too few sources"` (else `null`). **It is not in the study's rates or in the chance of target** (which reads the recorded
sources, never the word); the page no longer shows the word or its count, and never
printed the score. The dealer component's `raw` carries the matrix row's
`spot`, walls, `flip` and `net_gex`, then `room_spot` (the price the room is measured
from) and `room_spot_source` (`entry`: the call's own `entry_spot`; `matrix`: none was
given), `wall_kind`, `wall`, `room`, `room_pct`, `win_points`, `own_verdict`, `breadth
{with_room, of, share, verdict}` (the big ten at their own matrix spots), `above_flip`
and `walls_untrusted` (net GEX missing or 0: the walls are then no reading).

The service reads **five** views to build the confirmation, none of them through the
proxy: `cache:options:matrix`, `cache:options:net_premium`, `cache:options:flow_alerts`,
`cache:options:flow_sides` (the bought / sold estimate per alert id; used only when its
`date` equals the flow view's) and `cache:sentiment:composite`.

**`scalp.db`** (`services/options_svc/data/scalp.db`, `repo_paths.SCALP_DB`) is the
Opening Scalp's store. It is **kept forever and in the nightly backup**: it holds price
history Schwab no longer serves. All times are epoch seconds (a bar's START); a
function takes `db_path=None`, resolved when it is called.

| Table | Key | Holds | Written by |
|---|---|---|---|
| `bars` | `(symbol, interval, ts)` | open / high / low / close / volume, `interval` 1 or 5 | `scalp_fetch` (backfill, the nightly top-up, and each 15-minute slot's `top_up_today`, which starts one bar before the latest stored bar when that is from an earlier day, so no hole is ever skipped) |
| `chain_slices` | `(day, symbol)` | the 08:36 0DTE chain cut to the strikes near the money, a zlib JSON blob | `scalp_chain` |
| `outcomes` | `(day, symbol, iv_scale, role, interval)` | the modelled result (`win` / `loss` / `timeout` / `skip`), minutes, entry value, `both_in_bar` | `scalp_study.rebuild` |
| `mornings` | `(day, symbol)` | the measured morning, or the reason it was skipped | `scalp_study.rebuild` |
| `verdicts` | `(symbol, role, bucket)` | the Brier scores per multiplier and the stored `edge` | `scalp_study.rebuild` |
| `calls` | `(day, symbol)` | each published call, frozen as shown | `scalp_call` |
| `grades` | `(day, symbol, role)` | `model_result`, `chain_result`, `highlighted`, `avoided`, `p_base` | `scalp_grade` |
| `iv_calibration` | `(day, symbol)` | the chain's at-the-money volatility, the morning's reading and their ratio | `scalp_grade` |

Six more tables hold the 15-minute calls, and two more (`prob_sources`, `prob_models`,
below) the chance of target. They were added with `CREATE TABLE IF NOT EXISTS`;
**the eight tables above are never altered** (prod holds them), and the new ones are
keyed by `(day, slot, symbol)` rather than `(day, symbol)`:

| Table | Key | Holds | Written by |
|---|---|---|---|
| `intraday_readings` | `(day, slot, symbol)` | the confirmation inputs recorded at the slot (`json`: `slot`, `entry_ts`, `recorded_at`, `direction`, `components` with their raw values, `snapshot` of each source's `{state, age_min}` and of walls, flip, net GEX, net premium levels, sentiment (with its `age_min`) and flow counts for the symbol and the big ten; a flow list of another day is recorded as `{date, state: "other_day"}` with no counts). Written for every slot **and** for 08:36, with or without a direction | `scalp_record` |
| `intraday_calls` | `(day, slot, symbol)` | each published 15-minute call, frozen as shown (`json`) | `scalp_intraday_call` |
| `intraday_chain_slices` | `(day, slot, symbol)` | that slot's 0DTE chain cut to the strikes near the money, a zlib JSON blob, with its `ts` | `scalp_intraday_call` |
| `intraday_outcomes` | `(day, slot, symbol, iv_scale, role)` | the modelled result (`win` / `loss` / `timeout` / `skip`), `structure`, `block`, `bucket`, minutes, entry value, `both_in_bar` | `scalp_intraday_study.rebuild` |
| `intraday_verdicts` | `(symbol, block, role, bucket)` | `json`: the Brier scores per multiplier, `edge`, `unit` (`"day"`), and the `min_margin` and `min_samples` the edge was judged under | `scalp_intraday_study.rebuild` |
| `intraday_grades` | `(day, slot, symbol, role)` | `model_result`, `chain_result`, `highlighted`, `avoided`, `confirm_word`, `p_base`, `block` | `scalp_intraday_grade` |

The chance of target's two tables (`scalp_store.save_prob_sources` / `latest_prob_models`
and friends):

| Table | Key | Holds | Written by |
|---|---|---|---|
| `prob_sources` | `(kind, day, slot, symbol)` | `kind` is `morning` (the 08:36 call) or `intraday`; `json` is a `scalp_confirm.snapshot`-shaped record of the dealer, net-premium and flow sources as they stood at that call (sentiment is never loaded here: its history is the live records only): **history only**, rebuilt from old gamma-history copies. A fit reads the live `intraday_readings` row first and this table only where there is none | `tools/scalp_prob_backfill.py load` (re-running replaces the rows of the files it reads) |
| `prob_models` | `(version, kind, role)` | one fitted model: `json` = `{weights, intercepts, scaling, days, n_days, rows, priors, prior_sd, walk_forward}` where `walk_forward` is `{weeks, brier, brier_usual, beats_usual, calibration}`; `fitted_at` is the Central ISO time of the fit. Eight rows per version (`morning` and `intraday` x the four roles), saved in one transaction | `scalp_prob_fit.refit` (the Saturday slot, or the `scalp_prob_refit` command) |

`prob_models` is **append-only**: a refit takes the next version number and never touches
an older one; the live chance reads the highest version. Both tables are kept forever and
in the nightly backup, like the rest of `scalp.db`.

`outcomes`, `mornings` and `verdicts` are deleted and rewritten together in one
transaction every night, so a reader sees the old study or the new one; so are
`intraday_outcomes` and `intraday_verdicts`, together, by the intraday rebuild. `calls`,
`grades`, `iv_calibration`, `intraday_readings`, `intraday_calls`, `intraday_chain_slices`
and `intraday_grades` are records of what was shown or seen and are **never rebuilt**.
A recorded `intraday_readings` row is **write-once**, with one exception: a row stored
with no `direction` is replaced by one that has it (a one-way upgrade). `intraday_calls`
and the grades are written once from what was published. Like `scalp.db` as a whole, they
are **kept forever and in the nightly backup**.
`tools/scalp_prob_backfill.py` (a CLI, not a service) fills `prob_sources` in two steps so
the slow part can run on any box: `extract --gamma <gex_history.db copies> [--flow-db ...]
--out file.jsonl` reads the copies read-only (`mode=ro&immutable=1`), recomputes each call
time's walls, flip, net GEX and net premium as the live matrix does, and writes one JSON
line per `(kind, day, slot, symbol)`; `load --in file.jsonl [...] --db <scalp.db>` merges
the files (the first non-null value of each field wins) and never writes a key
`intraday_readings` already holds.
Dated price history is fetched through the proxy's `/passthrough` (`endpoint=/pricehistory`):
a tool that calls it by hand (`tools/scalp_backfill.py`) must have the stack's `.env`
loaded, or every request is a 401 (`PROXY_SHARED_SECRET`).

### Live orders to ThinkorSwim (`cmd:live_order`)

A trade can be sent to the Schwab account as a real order, and cancelled while it works (Phases 1-3 of the
[design](../../plans/2026-11-05-live-order-to-thinkorswim-design.md)): a single option, a
vertical, an iron condor, a straddle, a strangle, a butterfly, a condor, a calendar, a
diagonal, or any other all-option mix as `CUSTOM` (`live_order.SENDABLE_TYPES`). The ticket
is in the private app. A detail panel (`live_order_link.open_ticket`) and the idea banner
open it as a WINDOW over the page (`pages/send_order.open_window`, built on `kit.window`);
the route `/send-order` serves the same ticket as a page. Either way it names its trade
one of two ways:

- `trade=<trade_id>`: a trade idea the Paper Ledger booked; the service reads
  its legs from the Ledger.
- `spec=<token>`: any other detail panel. `webgui/live_order_link.py` stashes
  the panel's trade as a SPEC `{symbol, legs, label, price}` under a 32-hex token (in the
  webgui process's memory, the newest 64), and the commands carry the spec itself. The
  service checks it again with `live_order.read_spec` (the ticker allow-list, each leg,
  a sendable structure, no expired leg, no short far leg, no uncovered call), refuses a
  feed symbol, and prices it itself; `price` is only what the panel showed, for the drift
  warning.

The service is `options_svc` (`live_order_handlers.py`, store `live_order_store.py`).
Everything is off while `config/live_orders.toml mode = "off"`, the shipped value.

**Commands (`cmd:live_order`, domain `live_order`).** Each is dropped unread when it carries
no time or is older than `max_command_age_sec` (30).

| Command | Args | Does |
|---|---|---|
| `quote` | `trade_id`, or `quote_id` (32 hex) + `spec` | Reprices the trade's legs from a fresh chain (`maxAge: 0`, every expiry the legs use) and publishes the quote view under the `trade_id` or the `quote_id` |
| `preview` | `ticket_id` (32 hex, new), `trade_id` + `idea_posted` or `quote_id` + `spec`, `alias`, `contracts`, `limit` | Builds the order, sends it to `/orders/preview`, stores the ticket (`previewed` if Schwab accepted it, else `refused`; good for `ticket_ttl_sec` 120) and publishes the ticket view. A repeated `ticket_id` is ignored |
| `place` | `ticket_id`, `proof` | Sends a `previewed` ticket once: mode `live`, a signed `proof` that the Send passed the authenticator code (`shared/live_unlock_proof.py`; refused when missing, for another ticket, or older than `max_command_age_sec`), the regular session, not expired, the order unchanged (a digest), the size inside the ceilings. Claimed with one conditional UPDATE, then ONE POST to `/orders/place`. Ends `sent`, `rejected` or `unknown` (settled by listing the account's orders: exactly one match on legs and price) |
| `status` | `ticket_id` | Expires a stale preview, settles an `unknown`, or reads a `sent` order's Schwab status; republishes the ticket view and the day's list |
| `cancel` | `ticket_id` | (Phase 3) Reads the ticket's order from Schwab and, only when Schwab says `cancelable`, sends ONE `DELETE /orders/{hash}/{order_id}`. Refused while the mode is `off` or for a ticket that is not `sent`; any hour. The outcome is the ticket view's `error` line ("Cancel sent", "Schwab refused the cancel", "No answer"), with Schwab's status read again |
| `today` | none | (Phase 3) Reads each open ticket sent since midnight Central from Schwab and publishes the day's list |

**Views** (24-hour TTL):

| Key | Holds |
|---|---|
| `cache:live_order:quote:<trade_id or quote_id>` | `mode`, `aliases`, `in_session`, `symbol`, `structure`, `strategy`, `expiration`, `expirations[]`, `price_source` (`idea` or `panel`), `debit`, `posted_price`, `legs[]` (each with its `mid`), `live_price`, `max_loss_per_contract`, `max_profit_per_contract` (`null` when unbounded, or with two expiries when it depends on volatility), `default_contracts`, `drift_pct`, `drift_warn`, `exits` (`target`, `stop`, `stop_on_order`, `exit_tif`, `pcts`); `error` when it could not be priced |
| `cache:live_order:ticket:<ticket_id>` | `status`, `alias`, `contracts`, `limit`, `max_loss`, `verdict`, `messages[]`, `legs[]` (instruction, quantity, option symbol), `expires_epoch`, `order_id`, `order_status`, `error`, `exits`, `in_session`, `can_cancel` |
| `cache:live_order:today` | `checked_at`, `mode`, `orders[]`: each `ticket_id`, `alias`, `symbol`, `structure`, `contracts`, `limit`, `debit`, `max_loss`, `status`, `order_id`, `order_status`, `sent_at`, `error`, `can_cancel` (newest first, at most 50) |

⚠ Neither view carries an account number or hash: the alias is looked up to a hash in the
service on each send (`[[accounts]]` in the operator's `config/local/live_orders.toml`), and
Schwab's answers pass through `live_order.scrub` first. The public Redis user can read
`cache:*`, so this is the rule, not a courtesy; no public module reads these keys.

**The opening order goes alone** (`attach_exits = false`, the shipped value): no target
and no stop ride on it. A fill watch (`live_order_handlers.watch_fills`, a thread of its
own started by the scheduler) reads each sent order every `[fills] poll_sec` (5) until
Schwab says it is done; every read is a read, and nothing is sent. On a fill it records
the net fill price per unit (`live_order.fill_price`, worked out from the executions),
publishes **`cache:live_order:fills`** and asks the Portfolio service to rebuild
(`cmd:portfolio` `refresh`). The view is `{checked_at, fills: [...]}`, every ticket
filled since midnight Central, newest first; a fill is `{ticket_id, alias, symbol,
structure, contracts, debit, limit, fill_price, fill_source, filled_at, filled_epoch,
legs}`. `fill_source` is `fill` or, when the executions could not be read, `limit`
(the order's own limit price); `legs` is `null` for a ticket stored before the legs
were kept. The Portfolio page and the "Order filled" banner write the ThinkorSwim
exit orders from it, priced off the fill: text for the operator to paste, never an
order the app places.

**Store:** `services/options_svc/data/live_orders.db` (`tickets`), kept and backed up: it is
the record of what was sent.

### Public request streams

The public site (`webgui/live_main.py`, `live.neuralstrike.co`) is read-only but for
five streams, each XADD-only for its Redis user and each read by `options_svc` on a
loop of its own, so a visitor's request never queues with the owner's commands on
`cmd:options` or with another public tool's. The request builders, validators, key
helpers and config loaders are in `shared/public_scan.py`, `public_rescue.py`,
`public_tools.py` and `public_gamma.py`; `webgui/bus_client.py` holds the only
writers (`request_public_scan`, `request_public_ladder`, `request_public_rescue`,
`request_public_tool`, `request_public_math`, `request_public_gamma`).

| Stream | Command `type` | Handler | Answers on |
|---|---|---|---|
| `cmd:finder_public` | `public_scan` `{symbol}` | `finder_public.handle` — one Strategy Finder scan with the pinned public filters | `cache:options:swing_pub:<SYMBOL>` (a result is written only by a scan that ran); every outcome per symbol in `cache:options:finder_public_status` |
| `cmd:rescue_public` | `public_rescue_ladder` `{symbol, expiry?}` · `public_rescue` `{spec}` | `rescue_public.handle` — the strikes list, and the private form's own advisory (never an Apply) | `cache:options:pub_chain:<SYMBOL>` (the ONE public chain per symbol, shared with the Calculator and Simulator); `cache:options:rescue_pub:<hash of the trade>`; each request's outcome at `cache:options:rescue_pub_answer:<request key>`; counts only in `cache:options:rescue_public_status` |
| `cmd:tools_public` | `public_tool`, kind `chain` · `expiry` · `rate` · `sim_snapshot` · `sim_expiry` · `em` | `tools_public.handle_tools` — the requests that spend Schwab calls | `cache:options:tools_pub:<request key>` and `cache:options:tools_pub_answer:<request key>`; `cache:options:tools_public_status` |
| `cmd:tools_public_math` | `public_math`, kind `price` · `iv` · `sweep` | `tools_public.handle_math` — pure pricing over data already held | the same two key families |
| `cmd:gamma_public` | `gamma_public` `{symbol}` | `gamma_public.handle` — leases the symbol into the hot set the one-minute GEX branch publishes; it spends no Schwab call itself | `cache:options:gamma_pub:<SYMBOL>` and `cache:options:gamma_pub_hist_<SYMBOL>_<view>` from the next tick (a TTL on a visitor-picked symbol; `$SPX`, `SPY` and `QQQ` are always published); `cache:options:gamma_public_status`; the dropdown's list is `cache:options:gamma_pub_symbols` |

Every request ends in exactly one outcome from the module's `OUTCOMES`, and the
refusals are decided before any Schwab call, in a fixed order: `invalid` (the shared
validator, the ticker allow-list), `expired` (older than `max_wait_sec`, or stamped
in the future; this is also the replay guard for a new consumer group), `cached`,
`duplicate`, `closed` (outside the tool's `[windows.*_public]` in
`config/sessions.toml`) and `budget`. The Rescue form, the Calculator, the Simulator
and Expected Move share ONE daily Schwab budget, counted in
`cache:options:public_budget` (`public_budget.spend`); the Finder has its own
(`daily_budget`). A result key is a hash of the clean request, so two visitors
making the same request share one run, and no list of visitors' trades is kept.

⚠ A figure read off a contract's own quote is published only while
`public_scan.show_leg_quotes()` is on: the public chain carries expirations and
strikes always, and bid, ask and mark only then.

## Portfolio service — :8212

**Entry:** `services/portfolio_svc/app.py`. **Scheduler:** initial rebuild, then two
SSE stream workers (stocks on the proxy's `/stream/quotes`, the option legs' marks on
`/stream/options`); throttled publish ≤ every 2 s while ticks are pending; a full
rebuild (the positions read again from Schwab) every `config/portfolio.toml [refresh]
positions_sec` (120) in the regular session and every `offhours_sec` outside it, or
at once on a queued refresh. The streams restart only when a position opened or
closed. The same loop runs the trade monitor's stop notices (`stop_alerts.py`) and
digest (`digest.py`).

**Commands (`cmd:portfolio`):**

| Type | Args | Effect |
|------|------|--------|
| `refresh` | — | Sets `state.rebuild_requested`; the scheduler performs the rebuild at once. Sent by the page's Refresh button and by `options_svc` when a live order fills. |

**Published view:** `cache:portfolio:positions` →
the `PortfolioModel` contract.

## Trade service — :8213

**Entry:** `services/trade_svc/app.py`. **Scheduler:** `services/trade_svc/scheduler.py`,
three daily jobs. The dividend pull (`dividends.refresh`: the watchlist plus the
stocks under the open option trades), once a trading day at or
after `[calendar.dividends] refresh_at` (06:40 CT) in `config/news.toml`, one proxy
`/quotes` passthrough call per followed symbol, into `services/trade_svc/data/dividends.db`
(`shared/dividends.py`). The earnings-calendar pull (`earnings_step`), the calendar
every earnings gate reads. And the Rank Board rebuild, then the model book, before
the open on trading days (`board_step`, `config/swing_model.toml [board]`). Gated by
the environment's `schedulers` flag.

**Commands (`cmd:trade`):**

| Type | Args | Effect |
|------|------|--------|
| `analyze` | `{symbol}` | MTF technical + fundamental analysis, plus the **validated swing model** verdict (Position) and the Investor verdict → `cache:trade:analysis`. |
| `deepdive` | `{symbol}` | Runs the EquityDeepDive quant report for the symbol → `cache:trade:deepdive` (`{html, symbol, ts}`), which the webgui serves raw at `/trade/deepdive`. |
| `deepdive_query` | `{symbol}` | Builds the chat-prompt query for the symbol → `cache:trade:deepdive_query` (markdown, served in a copyable page). |
| `rank_board` | none | Rebuilds the ranked cross-section from the day's universe snapshot → `cache:trade:rank_board` (`RankBoard`, `skip_unchanged`). The scheduler runs the same rebuild before the open. |
| `model_book` | none | Ticks the swing model's own paper book and publishes it → `cache:trade:model_book` (`ModelBook`, `skip_unchanged`). Paper only, the underlying, isolated from the other paper books. |
| `dividends_refresh` | none | Runs the dividend pull now, past the once-a-day guard (~one proxy call per followed symbol). Writes the store only — `news_svc` picks it up on its next calendar pass. Ignored while `[calendar.dividends] enabled = false`; a command older than **180 s** (`DIVIDENDS_REFRESH_MAX_AGE_SEC`) is dropped as a replay. |

**Published views:**

| Cache key | Event | Payload |
|-----------|-------|---------|
| `cache:trade:analysis` | — | `TradeAnalysis` — verdicts + momentum + sector + fundamentals + the optional `swing_model` block. |
| `cache:trade:rank_board` | — | `RankBoard` — today's whole cross-section, ranked, with `status` saying why it is empty when it is. |
| `cache:trade:model_book` | — | `ModelBook` — `{as_of, positions[], summary}`. |
| `cache:trade:deepdive` · `cache:trade:deepdive_query` | — | Loose `{html \| markdown, symbol, ts}` dicts, not projected onto a contract. |
| `cache:trade:universe_factors` | — | Daily swing-model factor snapshot `{factors{factor: [values]}, date}` across a curated universe; rebuilt lazily once/day and read by `analyze` as the **secondary** cross-sectional fallback basis (the artifact's `norm` is primary). No event. |

**`swing_model` block** (additive, optional — present when the artifact loaded and the
symbol scored; absent → the page shows the legacy verdict). Produced by
`services/trade_svc/swing_model.py:score_symbol`:

| Field | Meaning |
|-------|---------|
| `verdict` | `BUY` (top calibration band) / `SELL` (bottom) / `HOLD`. |
| `score` | The signed-IC-weighted composite (`Σ signed_weight · clip(z, ±3)`). |
| `percentile` | Band-quantile percentile (top band of 5 → ~90th). |
| `expected_fwd` | The band's mean forward excess return over the horizon. |
| `hit_rate` | The band's beat-SPY hit-rate (`P(forward > 0)`). |
| `horizon_days` | The label horizon (20). |
| `contributions[]` | Per factor `{factor, z, weight, contribution, ic}`, sorted by \|contribution\|. |
| `model_version` | The artifact's `version` (fit date). |
| `oos_ic` | The artifact's walk-forward out-of-sample IC. |
| `source` | `"validated"`. |

**Offline artifact (not a service view).** `trade-analyzer/data/swing_model.json`
(`repo_paths.SWING_MODEL`, gitignored) is fit **offline** by
`trade-analyzer/fit_swing_model.py` (run monthly by `trading-<env>-swing-refit.timer`,
shipping only past `config/swing_model.toml`'s gate — never imported by a
service) using the pure `src/analysis/factors.py` + `src/analysis/backtest.py`. It
stores, per regime key (`"all"`), the signed `weights`, per-factor `factor_ic`
(`mean_ic`/`icir`/`n_days`), the cross-sectional `norm` (`{factor: {mean, std}}` — the
live scorer's primary z-score basis), the `calibration` bands
(`{band, score_lo, score_hi, mean_fwd, hit_rate, n}`), and `oos_ic`/`oos_ic_by_fold`/
`n_folds`. A markdown research report is written alongside (`SWING_MODEL_REPORT`).
Re-running the fit (e.g. after a regime shift) is the supported maintenance path.

## Market service — :8215

**Entry:** `services/market_svc/app.py`. Publishes the macro-ticker board that backs
`/market` and the market summary that feeds both the bottom ticker and the Desk's
Market report button and dialog.

**Scheduler cadence** (`services/market_svc/scheduler.py`):

| Constant | Value | When |
|---|---|---|
| `RTH_INTERVAL_SEC` | `3` | Regular trading hours. |
| `OFFHOURS_INTERVAL_SEC` | `15` | Outside RTH — futures trade nearly around the clock, so the board stays live. |
| `WEEKEND_INTERVAL_SEC` | `60` | Saturday and Sunday before 17:00 CT, when futures are closed. |

Each tick polls the proxy's raw `/quotes`, normalizes `change` across INDEX / EQUITY
/ FUTURE instrument types, computes the `$ADVN-$DECN` breadth spread and the
`BIG10` basket, reads the cap-weighted put/call from `cache:sentiment:composite` and
the dollar-weighted premium skew from `cache:options:matrix`, and publishes
`cache:market:dashboard`.

**The tile map is a function, `symbols.symbol_map(today=None)`, not a constant.**
Two of its entries are futures, and a futures contract expires every quarter, so
their `display` (`/ES[Z26]`), `quote_symbol` (`/ESZ26`) and `description` are
built on each call from `shared.futures.front_month(root, today)`. A consumer that
finds a tile by `display` must not hard-code the contract: ask
`front_month("/ES").display`, as `tools/nq_instruments.py` does. The roll offset
is `[futures] roll_days_before_expiry` in `config/symbols.toml` (default 8),
read on every call.

**The summary is read off the published market report, with no Claude call**
(2026-09-16). The daily market reports are rendered outside this repo and uploaded
five times a trading day into `deploy/site/reports/` as `latest.html` (the page)
and `latest.txt` (`"<day> <n> <slot> <as_of>"`). On the same poll loop,
`scheduler.refresh_summary(bus, last_stamp)` stats those two files
(`report_summary.report_stamp` — modification time and size) and, only when the
stamp has changed, parses the page (`report_summary.read_report`): the
`div.slotchip` text ("<label> · <as_of>"), the `h1` verdict headline, and each
section's `h2` headline. Highlights are the section headlines in report order,
capped at `MAX_HIGHLIGHTS` (`5`), falling back to the headline when the report has
no sections. A six-page report (since 2026-12-19) is read from its page 1 instead: the slot chip's
`data-label` / `data-as-of`, the `ns-thesis` / `ns-why` / `ns-wrong_if` elements and each
`tr.ns-call` row (its `th` the call, `data-confidence` 0..100, `td.ns-invalid` the level
that ends it; a row with a bad confidence is skipped). Its highlights become Thesis, Why,
Wrong if and the calls, so the ticker, the Desk and the phone card show the call itself. The payload is validated against `MarketSummary` and written with
`skip_unchanged=True`. A report that does not parse (no `h1`) publishes nothing —
the last good summary stays — and its stamp is still remembered, so the same
bytes are not re-read until the report is replaced. A stat per poll is the whole
steady-state cost; the service no longer uses `ANTHROPIC_API_KEY` or the
environment's `allow_claude` flag.

**Commands (`cmd:market`):** none. `handle_command` dispatches nothing and ignores
every command type, including a replayed `enable_summary` / `disable_summary` from
an older webgui — those, and the `cache:market:summary_enabled` key they wrote,
were retired 2026-09-10. The ticker toggle only hides the marquee. The service
SENDS one command: when the published market report changes it enqueues
`x_post_report` on `cmd:options` (above).

**Beside the poll.** Five more refreshes run from the same loop, each off the poll
(a slow fetch never delays the board), at most one of each at a time, each
returning at once when it is not due and never raising:

| Module | Publishes | When |
|---|---|---|
| `volume_read.py` | `cache:market:volume` | every 5 minutes in the session, once for each other part of the day |
| `holdings.py` | `cache:market:holdings` | `config/etf_holdings.toml`: every 15 s in the session, 300 s outside it |
| `new_highs.py` | `cache:market:new_highs_detail`, then `cache:market:new_highs` | `config/new_highs.toml rth_refresh_sec` (60) in the session, and once after the close. **The one request this service makes outside the proxy**: TradingView's unofficial screener (no sign-in). A refresh publishes every count or none |
| `breadth_daily.py` | no view: one row per series per session in `shared/data/breadth.db` | after the close, and a correction the next morning (`config/breadth.toml`) |
| `overnight.py` | `cache:market:overnight` | every 5 minutes from 20:00 CT to the open |

`cache:market:futures_ref` (`{contracts: {...}}`, `skip_unchanged`) keeps each
futures contract's final price from the last halt, so a futures tile's change
survives a restart; it is the service's own memory and no page reads it. The Market
read (`market_read.py`, `cache:market:read`) is built on the poll's clock slots.

### The Market read view

**`cache:market:read`** is one reading of the Desk's scorecard, replaced on each clock
slot in the regular session:

```
{enabled, date, ts, slot, interval_min, glow_min, next_slot, final, public, tally, rows, history}
```

- `enabled: false` is a **retraction**: the operator switched the Market read off. It
  has no rows, and a reader must show nothing, not "no reading yet".

- `slot` and `next_slot` are `"HH:MM"` Central; `next_slot` is `null` after the close
  reading, which has `final: true`.
- `glow_min` is how many minutes the Desk's two header buttons glow after a new
  reading or report (`config/market_read.toml`); `0` = never.
- `tally` is `{tailwind, headwind, neutral, none}` counts.
- `rows` is seven objects in a fixed order — `direction`, `breadth`, `structure`,
  `volatility`, `flow`, `cross_asset`, `volume` — each `{key, verdict, facts, prev}`. `verdict`
  is `tailwind`, `headwind`, `neutral` or `none`. **`none` means no reading and must
  never be shown or counted as `neutral`.** `facts` are the numbers the verdict was
  decided from, and differ per row; `prev` is the same row's `{verdict, facts}` at the
  previous slot, or `null`. The `flow` row carries `estimate: true` and its own
  `public`, which is the bought/sold estimate's switch and can be `false` while the
  reading's is `true`. The `structure` row's facts carry `stale: true` when the dealer
  levels were not current.
- `history` is `[{slot, verdicts: {key: code}}]` for the day.

A reader must check `date` against today, treat a reading older than two
`interval_min` in the session as stopped, and on the public origin show it only when
`public` is exactly `true`, and a row that carries its own `public` only when that is
exactly `true` too (recounting `tally` without it). The rules and thresholds are in the Technical Reference,
*Market read*.

### The fund holdings view

**`cache:market:holdings`** (`MarketHoldings`) is built by
`services/market_svc/holdings.py` from `config/etf_holdings.toml`, every
`rth_refresh_sec` (15) seconds in the session and `offhours_refresh_sec` (300)
outside it, with ONE proxy `/quotes` request for every holding at once:

```
{enabled, ts, as_of, funds: {<fund>: {rows: [{symbol, name, last, change_pct, stale, traded}], note}}}
```

- `<fund>` is the tile's display symbol. The Macro Board draws a holdings card on any
  tile whose symbol is a key here, and the one-line description on every other.
- `change_pct` is the quote's own percent change from the previous close, as a tile's.
- `stale` is true when the line's last trade is older than `stale_after_h` (96):
  `change_pct` is then `null` and `traded` is that trade's `YYYY-MM-DD`. A line with
  no trade on record at all is `stale` with `last`, `change_pct` and `traded` all
  `null`. A holding Schwab returned nothing for has `last` and `change_pct` `null`
  and `stale` false.
- `as_of` is the date the lists were checked by hand; `ts` when the quotes were fetched.
- Switched off (`enabled = false`), the view is published once as `{enabled: false,
  funds: {}}` and the cards go.

### The overnight view

**`cache:market:overnight`** (`MarketOvernight`) is built by
`services/market_svc/overnight.py`, every 5 minutes from 20:00 to the open:

```
{active, session, as_of, since, until, stale_after_sec, rolled,
 moves: [{symbol, pct, at}], range_pct, range_word, nights, path}
```

- `active: false` is a reading taken down (the open, or the switch). A reader also
  stops at `until`, so a service that died in the night leaves nothing up.
- Instants are unix seconds: `as_of` the last finished bar, `since` the close the
  moves are measured from, `until` the open.
- `rolled` nights carry no `/ES` entry in `moves`. `range_word` is null with too few
  nights to compare.

### The traded volume view

**`cache:market:volume`** (`MarketVolume`) is built by
`services/market_svc/volume_read.py`, every 5 minutes in the session and once for each
other part of the day:

```
{enabled, date, ts, phase, session_date, through, symbols, sectors, range_hint, statements}
```

- `date` is the Central day it was built. `session_date` is the session its figures
  describe, an **earlier** one when `phase` is `before_open` or `closed` (`session` and
  `after_close` are the other two).
- `through` is `"HH:MM"` Central, the end of the last finished five-minute bar.
- `symbols` is `[{symbol, pace, up_share, word, bars, baseline_sessions}]`. `pace` is
  volume so far over the median of the last `baseline_sessions` sessions by the same
  time of day. `up_share` is volume in rising bars over volume in rising and falling
  bars. `word` is `heavy`, `usual`, `light` or `null`.
- `sectors` is `{up_share, funds}`, the share of the dollars traded across the sector
  funds in rising sectors, or `null`. It is present only in the session and at the close.
- `range_hint` is `wider` or `narrower` when every symbol reads heavy or every one
  reads light, in the session only, else `null`.
- `statements` are the figures as finished sentences. The market reports print them
  word for word.
- **A missing figure is `null`, never 0**, and must not be shown as light volume.
- ⚠ `pace` and `up_share` are on the basis of the five-minute bars, and a sector's
  `totalVolume` is not: a bar series sums to about 0.6 to 0.7 of a daily bar. Do not
  compare across them.

## News service — :8216

**Entry:** `services/news_svc/app.py` (`make_app("news", scheduler=scheduler.loop,
command_handler=handlers.handle_command)`). Polls free public feeds —
`config/news.toml [[feeds]]`, read through `shared/news_config.py` — and the economic
calendar's sources into `services/news_svc/data/news.db`, and publishes eight views.
**No Schwab call, no Claude call, no proxy**; the dividends come from a store
`trade_svc` writes, opened read-only. One optional credential, `FRED_API_KEY`, read
from the process environment (the stack `.env`). Designs:
`docs/plans/2026-09-25-news-feed-design.md`, `docs/plans/2026-09-26-news-v2-design.md`.

**Scheduler** (`services/news_svc/scheduler.py`): the loop wakes every `TICK_S`
(30 s), beats the heartbeat, and launches three branches as keyed background tasks —
a branch whose previous task is still running is skipped, never doubled, and one
branch's failure never stops another:

| Branch | Runs | Cadence |
|---|---|---|
| `feeds` | `compute.poll_now` | `[collector]`: `rth_poll_min` 2 (08:30–15:00 CT on a trading day), `eth_poll_min` 5 (06:30–08:25 and 15:00–15:15 CT), `offhours_poll_min` 30 (a trading day outside those), `weekend_poll_min` 30 (weekends, NYSE holidays); counted from when the last poll **ended**; never faster than `MIN_INTERVAL_S` (60 s) |
| `calendar` | `econ_calendar.refresh_now` | every tick; fetches only the sources whose own `refresh_min` is due, then republishes (`skip_unchanged`) |
| `watch` | `econ_calendar.watch_now` | every tick; fetches only a series whose release just passed and whose value has not landed, every `release_poll_min` (2) for `release_watch_min` (60); does nothing otherwise |

Config is re-read every pass (mtime-cached), so an edit applies without a restart.
Gated by the environment's `schedulers` flag like every other loop.

**Commands (`cmd:news`):**

| Type | Payload | Effect |
|---|---|---|
| `news_refresh` | none | The private page's Refresh: re-checks the calendar (only the sources that are due — a click never forces one early), then polls every enabled feed. Each cycle runs one at a time: while one runs, that step returns at once and is logged as skipped; a calendar failure never costs the feed poll. Its end is visible as a new `cache:news:status` publish. |

**Views:**

| Key | Payload | Written |
|---|---|---|
| `cache:news:feed` | `{"items": [item, ...]}` — the newest `view_items` (300) **headlines**: every kind but `edgar_form4` / `edgar_filings` | `skip_unchanged`; no timestamp in the payload, so read "last confirmed current" from `cache:news:feed:ts` |
| `cache:news:feed_public` | the same shape, only rows whose **primary** feed is public under the CURRENT `[feed_flags]`; `sources` and `tickers` cut to what public feeds contributed; `impact` re-scored from that row | `skip_unchanged` |
| `cache:news:sec` | `{"items": [...]}` — the newest `sec_view_items` (100) `edgar_form4` / `edgar_filings` items | `skip_unchanged` |
| `cache:news:sec_public` | the SEC items under the same public rule as `feed_public` | `skip_unchanged` |
| `cache:news:status` | `{"feeds": [{name, kind, enabled, public, last_ok, last_poll, error, inserted}], "ts": <ISO UTC>}` — one row per configured feed, `inserted` is this poll's count | every poll, even one that failed |
| `cache:news:calendar` | the calendar payload (below), dividends for every followed ticker | `skip_unchanged`; no timestamp |
| `cache:news:calendar_public` | the same, BUILT with the GEX collection list as the dividend symbol set, so `[tickers] extras` never appear | `skip_unchanged`; no timestamp |
| `cache:news:calendar_status` | `{"sources": [{name, last_ok, last_poll, error}]}` — one row per source, `error` redacted. **Private** | every calendar pass, `skip_unchanged`; no timestamp (read `cache:news:calendar_status:ts`) |

An **item** is `{id, source, sources, original_source, title, teaser, url,
published_at, first_seen, tickers, kind, topics, detail, public, impact}`: `id` a hash
of the canonical URL; `source` the feed whose title / url / teaser are stored and
`sources` every feed that carried the story (primary first); times are UTC ISO strings
(an unparseable publish time is stored as `"undated"`); `kind` is the adapter (`rss`,
`yahoo_ticker`, `google_news`, `edgar_form4`, `edgar_filings`); `topics` is structural
only (`SEC Filing`, `Insider Transaction`, `Offering`); `detail` is `{}` except for
EDGAR — a Form 4 carries `symbol, company, insider, insiders, relationship, groups,
total_value, transaction_date`, an offering `form, cik, accession`. **`impact`** is
`{"band": "high" | "med" | "low", "score": int, "reasons": [code, ...]}`, or `null`
when never scored; a High older than `[impact] stale_after_h` is published as `med`
with `"stale"` appended. Reason codes: `kw:<tier>:<word>`, `source:<feed>`,
`sources:<n>`, `watchlist`, `form4:$<total>`, `officer`, `filing:<form>`,
`untracked`. Every string in an item is third-party text: render it escaped, and never
use `url` as a link without checking it is http(s).

The **calendar payload**:

```
{"events":    [{"title", "at", "date", "high"}],
 "dividends": [{"symbol", "ex_date", "pay_date", "amount", "high"}],
 "ipos":      [{"symbol", "company", "date", "price", "price_range", "offer_usd",
                "high"}],
 "data":      [{"key", "label", "tile", "unit", "high", "next_release_at",
                "next_date", "last_release_at", "latest", "prior"}],
 "sources":   {name: "ok" | "stale" | "never" | "off"},
 "settings":  {"release_watch_min", "actual_fresh_h"}}
```

`at` / `*_release_at` / `first_seen` are aware UTC ISO instants or `null`; dates are
`YYYY-MM-DD`. `latest` / `prior` are `{obs_date, value, first_seen, bootstrap}` or
`null`, `value` the DERIVED figure per `unit` (`pct_mom`, `change_k`, `level_pct`,
`level_k`, `pct_saar`). `amount` is a positive per-payment figure or `null` (never 0).
`high` is a real bool on every row — the producer's "draw this highlighted": an event
whose title contains a `[calendar.events] high_impact` phrase (case-insensitive), a
data entry whose indicator has `high = true`; a dividend or an IPO is always `false`.
The page highlights only a real `true` (`news_view.calendar_groups`).
`sources` names `fed`, `bls`, `bea`, `dividends`, `nasdaq_ipo`, `fred_calendar`,
`fred_api`, `fredgraph` — the FRED observation path not in use reports `off`. The
payload carries FACTS only: whether an indicator is *released*, *awaiting* or
*upcoming* depends on `now`, so the reader decides it
(`webgui/pages/news_view.indicator_state`).

⚠ The public origin's Redis user reads `~cache:*`, which covers every private news key
too — `feed`, `sec`, `calendar` and `calendar_status` (which carries error text).
Keeping them off `live.neuralstrike.co` is the job of the code that chooses the key
(`pages/news_live.py`, `desk.bus_key`), not of the ACL.

## Blog service — :8217

**Entry:** `services/blog_svc/app.py` (`make_app("blog", scheduler=scheduler.loop,
command_handler=handlers.handle_command, on_dropped=handlers.on_dropped)`). Owns the
site Blog's drafts and entries and is the only writer of the blog's public files
under `deploy/site/`. **No Schwab call, no Claude call, no proxy.** The one request
that leaves the box is the typeface copy at upload, to `fonts.googleapis.com` and
`fonts.gstatic.com` only. Design: `docs/plans/2026-10-06-site-blog-design.md`;
detail: `docs/reference/blog.md`.

This service reads `cmd:blog` only. The connector the design also described (a
second stream fed by a separate gate) was never built, and what was held for it
went on 2026-12-06 (audit DC-203).

### Commands (`cmd:blog`)

Built by `shared.blog_inbox` and sent by the private Blog page. Every command
carries a `request_id` (16 hex characters, `blog_inbox.new_id()`); one without a
usable id is dropped, because nothing could be told how it ended.

| `type` | `args` | Effect |
|---|---|---|
| `draft_submit` | `request_id`, `source`, `html`, `fields` `{title, summary, tags, slug}`, and optionally `revises` (the address of the entry this replaces) | The document is cleaned, its typefaces copied, and the result stored as a draft. Never writes to the site. `source` is ignored: the service stamps `upload`. |
| `publish` | `request_id`, `draft_id`, `fields` | The draft becomes an entry (or replaces the entry it revises), the draft is deleted, the site is rebuilt. A title is required. A new entry needs an address `clean_slug` accepts; a replacement keeps its entry's address. With `[site] enabled = false` the entry is stored and the answer says nothing was written to the site. |
| `discard` | `request_id`, `draft_id` | The draft and its staged document are deleted. Nothing public changes. |
| `unpublish` | `request_id`, `slug` | The entry is removed and the site rebuilt. With `[site] enabled = false` the entry is removed from the store and the answer says its page is still on the site; it comes down at the scheduler's next pass after the site is switched back on. |

A replacement draft (`draft_submit` with `revises`) takes its tags from the entry
it replaces when the command's `fields` carry none; its title and summary are the
new document's.

`blog_inbox.submit_command(html, fields, *, source, request_id, revises=None)`
builds the first. `revises` is the address of the entry being replaced: left out,
the command has no `revises` key; given, it must be an address `existing_slug`
accepts or no command is built. `blog_inbox.owner_command(kind, request_id, **args)` builds the other three, and
returns `None` for an unknown kind, a bad id, an unusable target, or an argument
the kind does not take. The service runs every validator again on what it reads.

⚠ `handle_command` never raises. The scaffold dead-letters a command whose handler
raised, and a `draft_submit` carries a whole document.

### Views

`cache:blog:*` is readable by the public live process. **No view carries a
document.**

**`cache:blog:drafts`** — `{"drafts": [row, …]}`, newest first. Written
`skip_unchanged`, so it holds no timestamp of its own.

| Field | Type | Meaning |
|---|---|---|
| `id` | str | The draft id, 16 hex characters |
| `source` | str | `upload` in this build |
| `revises` | str | The address of the entry this replaces, or `""` |
| `slug` | str | The proposed address |
| `title`, `summary` | str | As typed, else from the document's `<title>` / first `<h1>` and first paragraph |
| `tags` | list[str] | At most `[limits] max_tags` |
| `removed` | dict[str, int] | What cleaning took out, by kind: `script`, `form`, `handler`, `link`, `css`, `img`, `iframe`, `href` and any other removed element's name |
| `font_note` | str | `""`, or one sentence saying which typefaces were not copied |
| `bytes` | int | The staged document's size |
| `digest` | str | SHA-256 of the staged document; the preview serves only the file that matches |
| `received_at` | str | ISO, UTC |

**`cache:blog:posts`** — `{"entries": [row, …]}`, newest first publication first (a
revision does not move an entry up). `skip_unchanged`. Each row: `slug`, `title`,
`summary`, `tags`, `published_at`, `updated_at`.

**`cache:blog:social_cards`** — `{"cards": [row, …]}`, one row per published entry
that has a card on the site. `skip_unchanged`. A row is `shared.social_cards.row`:
`key` (`blog:<address>`), `kind` (`blog`), `at` (the publish time), `title`,
`caption`, `link` (the entry's address), `png` and `jpg` (paths under the site
folder) and `listed` (true when the post is on or after `[cards] listed_from`;
the Social Cards page shows only listed rows), and `x_text` and `meta_text`, the
finished posts the page's Post to X and Post to Meta open (`shared/social_posts.py`).
The sibling view
`cache:options:social_cards` has the same rows for posted trade ideas, plus
`site_enabled`: false when trade ideas are not published to the site, in which
case `cards` is empty. `cache:options:report_cards` has them for the market reports
(`key` `report:<page id>`, `kind` `report`, `png` null). A blog entry whose picture is
still being made is left out of its list, for at most `[pictures] hold_min` minutes.

**`cache:blog:result`** — how the last command ended. Written plainly, so the same
answer twice is two events.

```json
{"request_id": "…", "command": "publish", "ok": true,
 "message": "The entry is published.", "draft_id": "…", "slug": "an-entry"}
```

Always all six keys; an id or address that is not one is `""`. `message` is one of
the service's own whole sentences (`handlers.MESSAGES`), never an exception's text.
A reader must match `request_id` against a request it sent: the view holds the last
answer whoever sent the command.

### `shared.blog_inbox` — the shared surface

Imports stdlib, `repo_paths` and `shared.config_toml` only (pinned by
`shared/tests/test_blog_inbox.py`), so Tier 1 may import it.

| Name | What it is |
|---|---|
| `OWNER_DOMAIN` (`"blog"`), `VIEW_DRAFTS`, `VIEW_POSTS`, `VIEW_RESULT` | The stream's domain and the three view names |
| `new_id()`, `is_id(raw)` | A fresh request or draft id; whether a string is one |
| `submit_command`, `owner_command`, `OWNER_KINDS` | The command builders |
| `html_ok(html)` | A non-blank `str` of at most `max_html_kb` in UTF-8 bytes |
| `clean_fields(raw)` | Always `{"title", "summary", "tags", "slug"}`, each cut to its limit, invisible characters removed; unusable is `""` or `[]` |
| `clean_slug(raw)`, `existing_slug(raw)`, `slugify(title)` | A NEW address held to `slug_chars`; an EXISTING entry's, held to the limit's ceiling; an address made from a title |
| `SLUG_RE`, `RESERVED_SLUGS`, `ID_RE`, `FONT_NAME_RE` | The patterns. Each ends in `\Z` |
| `ENTRY_SANDBOX`, `ENTRY_CSP` | The frame's `sandbox` tokens and the policy sent on an entry document (`img-src` is `data:` only). One definition for the site writer, the Caddyfile generator and the private preview |
| `STAGING_DIR`, `PUBLISHED_DIR`, `FONTS_DIR`, `DOC_NAME`, `NEXT_NAME` | The store's folder and file names |
| `read_document(folder, digest)`, `read_font(fonts_folder, name)`, `font_name_for(data)` | The only two ways to read a stored file from outside the service, and the name a typeface's bytes are stored under |
| `limits()`, `site()`, `fonts(over=None)`, `BOUNDS`, `DEFAULTS`, `reset_cache()` | `config/blog.toml`, validated |

### On disk

```
services/blog_svc/data/            repo_paths.BLOG_DATA (gitignored; in the nightly backup)
  blog.db                          the rows
  staging/<draft id>/entry.html    a draft's cleaned document
  published/<slug>/entry.html      an entry's document
  fonts/<20 hex>.woff2             one pool of typefaces, named by content

deploy/site/                       repo_paths.SITE_ROOT (the blog paths below are gitignored)
  blog.json                        {"updated", "entries": [{slug, title, summary, tags, published, updated, card}], "new_until"}
  blog/<slug>/index.html           the entry's page: the site menu around a sandboxed frame
  blog/<slug>/entry.html           the entry document
  blog/fonts/<20 hex>.woff2        the typefaces published entries use
  blog/sitemap.txt                 the entries' addresses
```

The data folder is the source of truth; the site folder is rebuilt from it. While
a replacement is being put in place, the current document can be under
`entry.html.next`: read with `read_document`, which picks the file whose SHA-256
is the row's, and never by opening `entry.html`.

### Scheduler and health

`scheduler.loop` wakes every 30 s. First pass: `store.repair()`, a full site
rebuild, the two list views. Then every `[site] republish_min` (30): the rebuild
again (idempotent: it rewrites only what differs from the store, which is how a
site switched back on catches up) and the views again. `/health`
degrade areas: `blog.handlers`, `blog.clean`, `blog.clean.too_slow`,
`blog.clean.unsettled`, `blog.fonts.fetch`, `blog.fonts.reader`,
`blog.fonts.apply`, `blog.fonts.guard`, `blog.store`, `blog.site`, `blog.repair`,
`blog.scheduler`.

### The private preview routes (webgui)

| Route | Serves |
|---|---|
| `GET /blog/preview/{draft_id}/entry.html` | A waiting draft's cleaned document, with `Content-Security-Policy: <ENTRY_CSP>` and `Cache-Control: no-store`. 404 unless `cache:blog:drafts` lists the id and a file with the listed digest is on disk. |
| `GET /blog/preview/fonts/{name}` | One typeface as `font/woff2`. 404 unless the name matches `FONT_NAME_RE` and the file's content hashes to it. |

Both are behind the login and exist only in the private process.

### The private Social Cards routes (webgui)

| Route | Serves |
|---|---|
| `GET /social` | The Social Cards page: the cards from `cache:blog:social_cards`, `cache:options:social_cards` and `cache:options:report_cards`, newest first, with the X composer and the post logs on tabs of their own. `GET /x` answers 308 to it. |
| `GET /social/card/{key}/{fmt}` | One card's image, `fmt` `png` (`image/png`) or `jpg` (`image/jpeg`); `?download=1` sets `Content-Disposition: attachment`. 404 unless the key is a listed card and the file is the one that row names under the site folder. |

Both are behind the login and exist only in the private process.

## X Feed service — :8219

**Entry:** `services/xfeed_svc/app.py` (`make_app("xfeed", scheduler=scheduler.loop,
command_handler=handlers.handle_command, slow_commands=handlers.SLOW)`). Polls the FxEmbed API (`api.fxtwitter.com`,
no key) for each watched X account into `services/xfeed_svc/data/xfeed.db` (the
standalone Node feed's schema: `accounts`, `posts`, `gaps`, `settings`; times in epoch
milliseconds) and publishes two views. **No Schwab call, no Claude call, no proxy.**
Posts are kept `[retention] posts_days` (45; 0 keeps all): at the end of a poll cycle,
at most hourly, the poller deletes posts whose feed time and stored time are both older,
and the gaps that end before them; an original older than that window is never shown
as new again (a pinned post is stored hidden). The `raw` column (FxEmbed's whole answer)
is no longer written, and was emptied once, with a `VACUUM`, on the first cycle after
2026-12-06 (`settings.raw_dropped`).
Tunables are `config/xfeed.toml` (`[fxembed]`, `[poller]`, `[views]`, `[page]`, `[public]`, `[retention]`, `[discord]`), re-read
every tick — except `[fxembed]`: the FxEmbed client is built once, so those keys need an
`xfeed_svc` restart (Settings says so). The fetch deadline watchdog is `shared/http_watchdog.py`, shared with
`news_svc`. Design: `docs/plans/2026-11-13-x-feed-design.md`.

**Scheduler** (`services/xfeed_svc/scheduler.py`): the loop wakes every `tick_s` (5 s),
beats the heartbeat and starts a poll cycle when `interval_s` (60, minimum 30) has passed
since the last one ENDED. A cycle never doubles and runs off the loop, and ends by
republishing both views (`skip_unchanged`, so only their `:ts` stamp moves when nothing
changed) — with no account due the page would otherwise read the service as not answering.
A fault is counted (`_degrade`) and never escapes. An unexpected fault while polling one
account is counted (`xfeed.poller`) and recorded on it as `internal error` with a backoff. Gated by the `schedulers` flag.

**Commands (`cmd:xfeed`)**, each carrying a `request_id` (32 hex chars, made by the page):

| Type | Payload | Effect |
|---|---|---|
| `add_account` | `handle`, `group?` | Baselines the handle from FxEmbed (slow). Errors: `Invalid handle`, `Already watching @x`, `Account not found`, `Could not reach FxEmbed (...)`, group too long |
| `remove_account` | `handle` | Stops watching it (its posts stay). Waits for a poll of that account to finish (slow). Error: `Not watching that account` |
| `set_group` | `handle`, `group` (null = Ungrouped) | Trims and collapses spaces, at most `group_name_max` (30) characters, reuses an existing group's spelling case-insensitively. Waits for a poll of that account to finish (slow) |
| `query` | `group?`, `ungrouped?`, `account?`, `type?`, `q?`, `ticker?`, `before?`, `before_key?`, `limit` | One filtered page of posts and gap rows |

The three slow commands run on the stream's slow lane (one at a time, in order), so a
`query` never waits behind them. There is no reply on the stream. Every command is ANSWERED on
`cache:xfeed:answer:<request_id>` (a TTL of `answer_ttl_s`, 120 s; no event):
`{request_id, command, ok, error}` plus the command's own fields. A `query` answer adds
`rows`, `limit` (the page size actually used, `limit` clamped to `1..query_limit_max`,
1000), `tickers` and `counts`. An unknown command or a handler fault is answered too.

**Views:**

| Key | Payload | Written |
|---|---|---|
| `cache:xfeed:latest` | `{"rows": [...], "tickers": [{tag, n}, ...], "total": n, "limit": n}` — the newest `latest_rows` (300) visible posts and gap rows across active accounts, the top `top_tickers` (10), and `limit`, the row cap in force | `skip_unchanged`; no timestamp (read `cache:xfeed:latest:ts`) |
| `cache:xfeed:accounts` | `{"accounts": [...], "counts": {...}, "interval_s": n, "page": {...}}` — active accounts (handle, name, avatar, group, last checked / ok, error, fail count), post counts per account and per group, the poll interval and the page's tunables (`new_highlight_s`, `answer_poll_s`, `answer_timeout_s`) | `skip_unchanged`; no timestamp |
| `cache:xfeed:latest_public` | The shape of `cache:xfeed:latest`, holding only the accounts `[public]` names (an empty set is no rows, never every account) | `skip_unchanged`; read by the public site's X Feed only |
| `cache:xfeed:accounts_public` | `{"accounts": [{handle, display_name, avatar_url, group_name, last_checked_at}], "counts": {...}, "interval_s": n, "page": {"new_highlight_s": n}}` — the same accounts, with no error text, schedule or backoff | `skip_unchanged`; read by the public site's X Feed only |

Every string in a row (text, names, URLs) is third-party text: render it escaped, and
never use a URL as a link without checking it is http(s).

**To Discord** (`services/xfeed_svc/discord_feed.py`, ships off). The poll cycle hands
each account's newly visible posts (the ones the page shows, `live` or `catchup`, never
`baseline`) to `Sender.offer`, which takes those of the `[discord] types` named (all
three as shipped), from accounts its group rule takes (`groups = ["*"]`,
`ungrouped = true`, the `[public]` rule's shape), no older than `max_age_min` (60) by
`sort_at`, oldest first, at most `max_per_poll` (10) per account poll. Each is claimed in
the `discord_sent` table of `xfeed.db` (keyed on the status id alone, written BEFORE it
is queued) so it is offered at most once, across restarts and across two accounts
reposting it. One daemon thread POSTs `{"content": "https://fixupx.com/<author>/status/<id>",
"allowed_mentions": {"parse": []}}`, `send_gap_s` (2) apart; a 429 waits Discord's
`retry_after` (capped at 60 s), a 5xx or no answer waits 1, 2, 4 s, each up to
`max_retries` (3); another 4xx fails at once. Discord draws the post from the FxEmbed
link. The webhook is `routes.x_feed.discord` in `shared/notifications.json`, read by
`channels.discord_route_only`: no fall back to the legacy or global webhook, off with
the master `enabled` (so off outside prod) and with the `x_feed` Discord switch in
`config/notify.toml`. Only an exception's type is logged, because a `requests`
exception's text holds the webhook URL and its token. A post still queued at shutdown
is not sent later.

---

# Schwab Proxy

**Entry:** `schwab-proxy/schwab_proxy.py`, port **8100**. Central token manager +
HTTP gateway. Market-data calls are spaced ~200 ms apart (5 a second, shared by
every service) and a retryable failure (a timeout, a dropped connection, a 5xx)
is tried up to 3 times in all, with a jittered backoff from 0.25 s that doubles.
A market-data **429** is tried once more after about 5 s
(`config/marketdata.toml [retry] rate_limited_retries` = 1,
`rate_limited_wait_sec` = 5, the wait jittered by 0.75 to 1.25); a 429 that is
still refused is returned as a 429. A deterministic 4xx is never retried.

Every read of Schwab is a GET: `trader_request` refuses any other method. There
are exactly **three brokerage writes**, each a route of its own with a single
attempt and its own switch in `config/live_orders.toml` (`mode`, read by the proxy
on every request, shipped `off`): `POST /orders/preview` (checks an order, places
nothing), `POST /orders/place` and `DELETE /orders/{account_hash}/{order_id}`
(*Trader API*, below). Until the operator sets `mode = "live"` nothing can place
an order.

The proxy binds loopback and is never on the public domain. Its access log holds
failed requests only, unless `config/marketdata.toml [access_log] successes` is
on.

**Request header: `X-Priority: 1`** on `/chains`, `/quotes` or `/quote` — send
this request ahead of ordinary ones that are waiting for a slot. It is for the
one-minute collection poll (`gex_collector`, through
`get_option_chain(..., priority=True)` / `get_quotes(..., priority=True)`).
After `[limiter] priority_run` marked requests (4 as shipped) have gone ahead of
a waiting ordinary one, an ordinary one is sent; `0` switches the lane off. The
rate is unchanged. A request answered from the local store never waits.

## Health & auth

| Endpoint | Method | Returns |
|----------|--------|---------|
| `/health` | GET | `{status, has_token, token_expired, refresh_token_expired, refresh_token_rejected, refresh_token_expires_at, refresh_token_hours_left, account_routes, token_file, timestamp}`. `refresh_token_hours_left` is what the daily sign-in check reads (null when unknown); it counts down from 168 at the sign-in and a token refresh does not reset it. `account_routes` is `locked_no_secret` (every caller refused) or `secret_required`. Also carries `market_store` and `feeds` (below) |
| `/auth` | GET | HTML OAuth login page |
| `/auth/callback` | GET | Exchanges the OAuth `code`/`url` for tokens |
| `/auth/info` | GET | `{auth_url, callback_url}` — Schwab's login link for this app, for the web app's Authorize dialog. Carries the app key (a public client id), never the secret |
| `/auth/exchange` | POST | Body `{"url": "<the address Schwab redirected to>"}`. Signs in and answers `{"ok": true}`; `{"ok": false, "error": ...}` with 400 when the address holds no code, 502 when Schwab refuses it. A POST so the one-time code is not in the access log |
| `/feeds/tastytrade/restart` | POST | No body. Signs in to tastytrade again and rebuilds its connections: `{"ok": true}`, or `{"ok": false, "error": ...}` with 409 (feed not running), 429 (asked again within `[tasty] restart_min_sec`; also `wait_sec`) or 502 (sign-in refused; open connections kept) |
| `/stats/api_calls` | GET | `{today, last_7_days, last_30_days, since, store, store_degrades}` — calls sent to Schwab per day, plus today's request breakdown (see *Local market-data store* below) |

## Market data

| Endpoint | Params | Returns |
|----------|--------|---------|
| `/quote` | `symbol, maxAge?` | Single quote |
| `/quotes` | `symbols` (comma-sep), `maxAge?` | Quotes, keyed by symbol |
| `/chains` | `symbol, contractType, range, fromDate?, toDate?, strikeCount?, maxAge?` | Options chain |
| `/pricehistory` | `symbol, periodType, period, frequencyType, frequency, needExtendedHoursData, maxAge` | Price bars. `maxAge` (seconds) is the oldest stored daily series the caller accepts; `0` forces a fetch. It can only tighten the store's own rules. ⚠ Schwab ends a series sent with no `endDate` at the PREVIOUS business day's close, so the proxy adds `endDate` = now to a minute series once today's regular session has opened; before the open, on a closed day and for a daily series it sends none (the last session) |
| `/instruments` | `symbol, projection` (e.g. `fundamental`) | `{instruments:[{fundamental, symbol, description, ...}]}` |
| `/passthrough` | `endpoint, params` | One of five market-data endpoints, matched exactly: `/expirationchain`, `/quotes`, `/instruments`, `/pricehistory`, `/chains`. Anything else is **400**. Needs `X-Proxy-Secret` when a secret is configured |

Each returns Schwab's JSON body as Schwab sent it, with one exception: a class
share. Ask for it with a dot (`BRK.B`, `BF.B`). The proxy sends Schwab the slash
form it requires (`BRK/B`) and names the symbol with a dot again in the answer,
so quote keys and each `symbol` field match what was asked. Option contract
symbols are unchanged. A failure is the upstream HTTP
status with `{"detail": ...}`. A token that cannot be made valid (none, or the
refresh token expired or rejected) answers **500** with a JSON `detail` naming the
error.

## Two data feeds

**Settings:** `config/feeds.toml` (Settings → Configuration → *Market-data feeds*, which writes the override `config/local/feeds.toml`), read on every
request. **Off as shipped** (`mode = "off"`); `off` → `shadow` or `on` needs a proxy restart,
and `shadow` ↔ `on` switches per request. The three `.env` keys `TASTY_CLIENT_ID`,
`TASTY_CLIENT_SECRET` and `TASTY_REFRESH_TOKEN` live in the stack's `.env` on vps2 only;
the grant is `read` scope, and orders stay on Schwab. See the Technical Reference,
*Two market-data feeds*, for the behaviour.

**`/health` `feeds`.** `{"mode": "off"}` when off. Otherwise:

| Key | Contents |
|---|---|
| `mode` | `shadow` or `on` (`{"mode": ..., "error": "unavailable"}` when the block could not be built) |
| `router` | `{schwab: {down, reason}, tastytrade: {down, reason}, owners: {symbol: feed}, switches: {symbol: count}, fallbacks: {symbol: count}}` — the feeds as the last minute check saw them; `fallbacks` counts today's requests answered by the other feed because the owner's was down (mode `on` only) |
| `health` | `{schwab: {down, reason, bad_greeks_events}, tastytrade: {reason}}` — a `tastytrade.reason` of `null` is up; `bad_greeks_events` counts Schwab chains of a `[failover] to_tasty` symbol with unusable Greeks since the proxy started |
| `feed` | `{connected, sessions: [{id, connected, used, last_event_age_sec}]}` — `used` is the subscriptions on that connection |
| `auth` | `{ok, reason, stopped, next_try_in_sec}` — the sign-in's state; it never holds a token. `stopped` is true once tastytrade has refused the credentials too often: nothing is tried by itself and `next_try_in_sec` is `null` |
| `warm` | `{symbol: bool}` — is the symbol subscribed and holding data; a cold one is `false` |
| `shadow` | `{symbol: {warm, both, only_schwab, only_tasty, gaps, age_sec}}` — the last comparison; `{warm: false}` before the symbol is warm |
| `dropped` | background comparisons skipped because the queue (`[runtime] work_queue_max`) was full |
| `health_dropped` | Schwab answers whose health check was skipped because its queue (`[runtime] health_queue_max`) was full |

**Response header `X-Feed`** (`schwab` or `tastytrade`) is added to `/chains` and `/quotes`
answers whenever the mode is not `off`. During a Schwab failover `/quotes` may merge quotes
held from the stream: its `X-Store` header then says `tastytrade` for the whole answer, and
an entry built from the stream carries `"feed": "tastytrade"`; Schwab's entries carry no
`"feed"` field. A chain from tastytrade carries a
top-level `"feed": "tastytrade"`; the collector stores it in `gex_history.db`'s nullable
`feed` column (`NULL` = Schwab), and alerts carry the same column in `alert_log.db`.
`gex_history_db.feed_clause(conn, feed)` filters by model. When a route fails and neither
feed can answer, the proxy still tries Schwab, then answers 503 (a Schwab 429 stays a 429).
A `/chains` request is answered from tastytrade only with a `toDate` inside `[window] days`,
no `strikeCount` and `range` absent or `ALL`.

**Futures chains (`/chains?symbol=/ES` or `/NQ`).** Served from tastytrade only; Schwab is
never asked for a futures chain, whatever `mode` is. The front-month contract by
expiration date, multiplier 50 (/ES) or 20 (/NQ), strikes within `[futures] band_pct` of the
future over `[window] days`. The answer carries `"feed": "tastytrade"`; the underlying price
is the future's own last trade. **503 with a plain reason** when `[futures] gamma` is `off`
("futures gamma is off"), when `mode` is `off` ("the tastytrade feed is off"), when the
proxy started with the feed off or without its credentials ("the tastytrade feed is not
running"; going from off to shadow or on needs a proxy restart), when no band is held yet
("not warm"), or when the future has sent nothing for `stale_sec` ("stale"); so through
the 16:00-17:00 CT halt, a weekend and a holiday. The band's contract is the front month
of the futures SESSION, by `[futures] band_roll_days` (0: the expiring contract is kept
through its expiry session and the band moves at the next 17:00 CT session start), not the
Macro Board's `symbols.toml` roll.
⚠ Behaviour change: with `mode = "off"` a futures symbol used to go to Schwab (which has no
futures chains); it now answers 503. Callers: `options_svc/futures_collect.py` only, under
the caller name `futures_gamma`, off the one-minute poll's priority lane. The Status page's
Data feeds block carries a futures line per symbol (`/health` `feeds.futures`: `state` `subscribed` / `waiting` / `not subscribed`, the band's `centre`, `contracts` held, the `front` contract).

## Local market-data store

**File:** `schwab-proxy/market_store.py`. **Settings:** `config/marketdata.toml`
(Settings → Configuration → *Local market data*), read on every request, so a saved
change needs no restart. Design:
`docs/plans/2026-10-03-market-data-store-design.md`.

The proxy keeps what it fetches for `/quote`, `/quotes`, `/chains` and **daily**
`/pricehistory` in memory (nothing on disk, nothing in Redis; a restart starts
empty). Whether it answers from that copy is set by `mode`:

| `mode` | What the proxy does |
|---|---|
| `off` | Sends every request to Schwab. |
| `shadow` (**shipped**) | Sends every request to Schwab and returns Schwab's answer. It also records what `on` *would* have answered and whether that matched. No request is answered locally. |
| `on` | Answers a repeat request from the stored copy when the copy is fresh and covers the request. |

Anything else reads as `off`. Each store also has its own `enabled` switch
(`[chains]`, `[quotes]`, `[bars]`). Intraday price history always goes to Schwab.

**Request: `maxAge=<seconds>`** on `/quote`, `/quotes` and `/chains` — the oldest
stored answer this caller will accept. It is a hint, sent as text: a value that is
not a usable number (text, negative, NaN) means "none given" and never fails the
request with a 422. It is capped at 3,600. `maxAge=0` always fetches. With none
given the configured limit applies: chains `chains.max_age_sec` (45) while a session
is open and `chains.closed_max_age_sec` (1,800) while every session is closed;
quotes `quotes.max_age_sec` (5). `proxy_client.SchwabPyProxyClient.get_option_chain`
takes it as `max_age=`.

**Request header: `X-Caller`** — who is asking, for the per-caller counts. Both
client classes in `proxy_client.py` set it from the service's folder name (or
`TRADING_CALLER`); a caller using plain `requests` sets it with
`proxy_client.caller_label(name)`. The proxy keeps letters, digits, `_`, `.` and
`-`, at most 40 characters; a request without it is counted as `unknown`; a dev
checkout's label is prefixed `dev.`. One proxy process counts at most 64 distinct
names — a new name past that is counted as `other`.
`get_option_chain(caller=...)` sends a different name for one request: the
repricer's mark chains are counted as `options_svc.marks`.

**Request header: `X-Deadline-Sec`** — how many seconds the caller will wait.
Both client classes send their own timeout (30). The proxy starts no Schwab
attempt after that deadline, cuts an attempt's timeout to the time left, and
answers 504 (`the caller's deadline passed`) when it ran out before the first
attempt. Missing, non-numeric, zero or longer than `[retry]
max_client_deadline_sec` (300) means no deadline. A retry waits a jittered
0.5 to 1.5 times its backoff; one attempt waits `[retry] attempt_timeout_sec`
(30). Applies to the market-data and account reads, the order reads included;
never to the three brokerage writes (preview, place, cancel), which keep their
own single attempt.

**Response headers** on the four endpoints above, in every mode:

| Header | Value |
|---|---|
| `X-Store` | Answered locally: `hit` (the stored answer to this exact request), `subset` (a chain cut from a wider stored chain), `coalesced` (shared the fetch another identical request was already making), `composed` (a daily series whose bar for today was built from the live quote). Fetched from Schwab: `miss`, `partial` (quotes — only the symbols that were missing or too old were fetched), `pass` (the store played no part: mode `off` or `shadow`, an intraday series, or a store fault). |
| `X-Store-Age` | Seconds since the data left Schwab, one decimal. `0.0` for a fresh fetch. `proxy_client` exposes both as `FakeResponse.store_kind` / `store_age`. |

**Rules the store keeps.** A chain is cut to a narrower date window only when both
the stored chain and the request ask for every strike and both sides; a request with
`strikeCount`, a `range` other than `ALL` or one contract type is answered only by
its own exact stored copy. An entry stored in one market session is never served in
another. An entry past its limit is never served because Schwab failed — the error
is returned. An empty answer is never stored, and a cut that would hold no
expiration is never served.

**`/stats/api_calls`** gains more keys. `today` / `last_7_days` / `last_30_days` still
count calls **sent to Schwab** — a locally answered request is not in them. A
count that cannot be read is `null`, never 0. `?day=YYYY-MM-DD` returns `store`
for an earlier day (`store_day` names it; an unreadable day is a 400).
`market_store` is `{mode, stores, faults, faults_by_area}` — the same block
`/health` carries — or `null`. A chain request that just missed and whose
week-wide refetch failed records the outcome `wide_failed` before its own
`upstream`.

| Key | Contents |
|---|---|
| `store` | Today's requests: `served_locally` (total answered without a Schwab call), `by_outcome` (`{outcome: count}` over every row), and `rows` — `[{endpoint, caller, outcome, n}]`, the 500 largest. Outcomes: `upstream`, `hit`, `subset`, `coalesced`, `composed`, `partial`, and in shadow mode the `shadow_*` names (for example `shadow_hit_match`, `shadow_subset_mismatch`, `shadow_bar_match`, and for a daily series in the session `shadow_moving_same` / `_under_10bp` / `_under_50bp` / `_over_50bp` — how far the stored close for today sat from the fresh one). |
| `store_degrades` | `{area: count}` — store faults since this process started that fell back to a plain fetch. Empty is normal. |

## Trader API

Account reads, and the three order writes. All of it is closed unless the caller
proves itself. Each route needs the
header **`X-Proxy-Secret`** equal to `PROXY_SHARED_SECRET`. With no secret
configured they answer **503** with a `detail` naming the variable (they refuse
everyone, where before 2026-10-03 they answered everyone); with a wrong or
missing header, **401**. `proxy_client._apply_secret(session)` attaches it. See
`docs/SECURITY.md`.

| Endpoint | Method | Returns |
|----------|--------|---------|
| `/accounts` | GET | `[{hashValue, accountNumber, ...}]` |
| `/positions` | GET | `{positions}` merged across ALL linked accounts, same-symbol holdings folded into one row. One account's failure is logged and skipped; **502** when every account failed, **404** with no linked account |
| `/positions/{account_hash}` | GET | Normalized positions (net qty; options carry underlying; `description` is Schwab's name, `""` when absent), and `balances: {cash}` - Schwab's `cashBalance` from the same response, `null` when absent |
| `/transactions/{account_hash}` | GET (`start_date, end_date`) | Normalized TRADE transactions |
| `/orders/preview` | POST `{account_hash, order}` | Schwab's `previewOrder` answer, with Schwab's status code: it CHECKS the order and places nothing. **403** unless `config/live_orders.toml mode` is `preview` or `live` (read per request); **400** for a bad hash or an order over 16 KB |
| `/orders/place` | POST `{account_hash, order}` | PLACES the order: `{order_id, unknown, error}` with Schwab's status code. ONE attempt, never retried; a timeout, a 5xx or a 201 with no order id in `Location` sets `unknown: true` (settle it by listing the orders, never by sending again). **403** unless the mode is `live`; **400** as above. Its one caller is `options_svc` (`cmd:live_order place`) |
| `/orders/{account_hash}/{order_id}` | GET | Schwab's order (its `status`, legs, fills); **400** for an id that is not digits |
| `/orders/{account_hash}/{order_id}` | DELETE | CANCELS the order (`trader_cancel`): `{cancelled, error}`, `cancelled` true, false (Schwab refused) or null (no answer). ONE attempt. **403** only while the mode is `off`, so it still works in `preview`; **400** for a bad hash or id. Its one caller is `options_svc` (`cmd:live_order cancel`) |
| `/orders/{account_hash}` | GET (`from_time, to_time`, ISO UTC) | The account's orders entered in that window; how an `unknown` place is settled |

## Trade-stream tracker

Daemon threads register paper trades and stream option ticks (degrade gracefully if
streaming fails).

| Endpoint | Method | Body |
|----------|--------|------|
| `/track` | POST | `{trade_id, symbol, strategy, expiration, quantity, entry_credit, short_strike, long_strike, call_short, call_long, target_mid, stop_mid}` |
| `/untrack` | POST | `{trade_id}` |

Both routes need the **`X-Proxy-Secret`** header, like the Trader API (503 with
no secret configured, 401 with a wrong one). `/track` tracks the Ledger's own
open row for `trade_id`; the body's other fields are not trusted, and a
`trade_id` that is not an open Ledger trade is `refused`.

`/track` otherwise answers HTTP 200 with a `status`:

| `status` | Meaning |
|----------|---------|
| `ok` | The trade is tracked; `legs` maps each leg to its option symbol. |
| `skipped` | The tracker will not follow this trade, and `detail` says why: a structure other than a put credit spread, a call credit spread or an iron condor; a missing strike or credit; or an expiration already past. No option chain is fetched. |
| `error` | A failure that may clear (the chain could not be fetched, or a strike is not in it); `detail` says which. |

Every 30 seconds the proxy also reconciles against the paper ledger's open trades. A skipped trade is not tried again while it stays open. A failed one is tried again after 30 seconds, then 60, 120 and so on: up to 5 minutes when Schwab did not send the chain (an error status, or a Schwab sign-in that needs renewing), and up to 30 minutes otherwise. Both limits are in `config/marketdata.toml` under `[tracker]`. `GET /stats/api_calls` reports the tracker's state as `tracker: {tracked, not_followed, failing}`.

## Streaming (server-sent events)

Two read-only streams fan level-one ticks out from the proxy's one Schwab
streaming session. Each is a long-lived `GET` answering `text/event-stream`: one
`data: {json}` event per tick, and a `: keepalive` comment after 15 seconds of
silence. A consumer should treat about 45 seconds with nothing at all as a dead
connection and reconnect.

| Endpoint | Query | Tick |
|----------|-------|------|
| `/stream/quotes` | `symbols=SPY,QQQ` | `{symbol, last, net_change, bid, ask, bid_size, ask_size, last_size, total_volume}` |
| `/stream/options` | `symbols=<contract symbol>,…` | `{symbol, last, last_size, bid, ask, total_volume}` |

- Every value is a float or `null`. **A tick after the first carries only the fields
  that changed**, so a consumer must merge ticks per symbol.
- A contract symbol is Schwab's 21-character form and is case- and space-sensitive:
  `SPY   261009C00770000`. A symbol Schwab does not know is accepted without an
  error and never carries a real quote, so a typo looks subscribed.
- `total_volume` is the day's cumulative volume. Level one merges rapid trades, so
  `last_size` is one trade of several; the **change** in `total_volume` is the only
  complete size.
- The whole set travels in the query string. Keep it to a few hundred contracts
  (`options_svc` never sends more than 500), and remember Schwab's own limit of 3,000
  streamed option symbols, shared with paper-trade tracking.
- A flow subscription can never drop a leg the paper-trade tracker is following.

Consumers today: `portfolio_svc` and `sentiment_svc` (`/stream/quotes`);
`sentiment_svc`, `portfolio_svc`, `options_svc/flow_stream.py` (the bought / sold
estimate) and `options_svc/ledger_live.py` (the Paper Ledger's live marks)
(`/stream/options`).
`services/_sse.py` has the line parser and the reconnect backoff.

---

# Cache Key Index

Every Redis key by domain, with the contract that gates it on write where there
is one (*Contracts*). A view with none is checked defensively in compute. A key
with a `<...>` part is one key per symbol, position or request, and carries a TTL
unless it says otherwise.

**Sentiment:**

```
cache:sentiment:composite
cache:sentiment:history
cache:sentiment:intraday_history
cache:sentiment:sectors
cache:sentiment:rotation
cache:sentiment:regime             events:sentiment:regime   (RegimeState; every 5 min)
cache:sentiment:regime_history
cache:sentiment:momentum           (MomentumSnapshot; the nightly cascade)
cache:sentiment:bullbear           (Bull / Bear Map: the momentum tree + live day moves, every 30 s)
cache:sentiment:order_flow         (streamed aggressor ratio, every 30 s; read by the service itself)
cmd:sentiment
```

**Options:**

```
cache:options:scan                                          (ScanResult contract)
cache:options:scan_day                                      (the DAY UNION the Scanner renders, + setups)
cache:options:scan_funnel                                   (ScanFunnel; per-symbol "why no trade?" account)
cache:options:income                                        (IncomeScan; the Income Window's once-a-day board)
cache:options:income_open                                   (TTL 600 s; the Income Window's Open answer)
cache:options:tracked                                       (the scanner's tracked structures: measured, never traded)
cache:options:calibration                                   (realized-outcome calibration by bucket; nightly + calibration_refresh; read by the detail panels' checklist)
cache:options:dossier:<SYMBOL>                                   (TTL 900 s; the `dossier` command's look-up; no page reads it since 2026-12-27)
cache:market:held_quotes                                    ({quotes: {SYMBOL: {last, change, change_pct, ext?}}}; ext = {session: pre|post, pct}, a stock's move off the regular close, only outside the session; the held symbols, on the Macro Board's quote poll; Symbol Snapshot)
cache:trade:symbol_tiles                                    ({symbols: [{symbol, name, kind, sector, industry, verdict}]}; once a trading day and after the nightly case; the Symbol page's tiles)
cache:trade:symbol_profile:<SYMBOL>                         ({symbol, profile, profile_day, financials, financials_day, performance, case}; once a trading day, from symbol_profile.db; case = {day, bull[3], bear[3], verdict, reason} or null)
cache:trade:symbol_logos                                    ({symbols: [SYMBOL]}; the stocks that have a logo; once a day and after a start)
cache:trade:symbol_logo:<SYMBOL>                            ({png: base64}; the logo, shrunk; served by /symbol/logo and /ticker/logo)
cache:options:matrix                                        (MatrixSnapshot; Opportunity Board; each 1-min GEX tick, spots overlaid by the periodic tick)
cache:options:flow_alerts      events:options:flow_alerts   (Flow Alerts, today only)
cache:options:flow_alert_cooldowns  (uncapped seen-map behind the per-symbol counts)
cache:options:flow_sides                                    (bought/sold estimate per contract alert, today)
cache:options:flow_followup                                 (previous session's flagged contracts + next-day open interest)
cache:options:hiro                                          (HIRO-model hedging flow, per-symbol summary; no reader yet)
cache:options:flow_skew                                     (per-index 25-delta skew; read by sentiment_svc)
cache:options:net_premium                                   (NetPremiumSnapshot; Net Premium & Flow's Net Prem tab; each 1-min GEX tick)
cache:options:swing
cache:options:paper_account                                 (PaperAccountView)
cache:options:paper_trades                                  (PaperTradesView)
cache:options:paper_live                                    (the open Ledger trades' live P/L, every 3 s in session)
cache:options:paper_create                                   (PaperCreateResult; TTL 600 s; the Paper button's answer)
cache:options:ledger_caps                                    (LedgerCaps; the Paper Ledger's book, for the Paper dialog preview)
cache:options:paper_analyze
cache:options:captured
cache:options:captured_flags
cache:options:gamma
cache:options:gamma_hist_gex | _charm | _dex | _vanna   (per-view intraday history)
cache:options:gamma_futures_last:<ES | NQ>              (a future's last snapshot that built, shown while it is not trading; private; no TTL)
cache:options:gamma_explain
cache:options:gamma_analyze
cache:options:gamma_symbols
cache:options:gamma_history
cache:options:gamma_briefings
cache:options:gamma_analyze_premarket | _open | _midday | _close   (per-slot auto briefings)
cache:options:gamma_regime_state
cache:options:trade_idea                                    (scheduled post: last result + today's posted set)
cache:options:idea_shadow                                   (the shadow ideas' state: the last scan's keys and the last decision; no page reads it)
cache:options:idea_vetted                                   (the vetted picker's state for the day's slots; no page reads it)
cache:options:model_health                                  (Model Health: stated chances against outcomes; nightly + model_health_rebuild)
cache:options:range_live                                    (the live range forecast, shadow: every 15 minutes of the session; the private Expected Move page and the market reports read it)
cache:feed:shadow                                           (config/feed.toml mode "tee" only: the shadow check's counts and timings)
cache:options:x_log                                         (every X post attempt, newest first, last 100)
cache:options:x_count                                       (X posts made today, CT day - the daily cap)
cache:options:x_reports                                     (market reports already posted to X)
cache:options:meta_log                                      (every Facebook / Instagram attempt, one entry per network, newest first, last 100)
cache:options:meta_count                                    (Facebook and Instagram posts made today, per network, CT day - the daily caps)
cache:options:meta_ideas                                    ({facebook: [page ids], instagram: [...]}: trade ideas already posted, last 100)
cache:options:meta_reports                                  ({facebook: [report ids], instagram: [...]}: market reports already posted, last 100)
cache:options:social_cards                                  (posted trade ideas' social cards; site_enabled)
cache:options:report_cards                                  (market reports' social cards)
cache:options:report_picture_pending                        (the report whose picture is being made; for a restart)
cache:options:em_chain                                      (Expected Move ladders)
cache:options:calc_iv
cache:options:calc_rating                                   (Rate my trade)
cache:options:paper_analytics
cache:options:captured_closed
cache:options:captured_perf                                 (the captured score's rows, for the EOD Report)
cache:options:autoclose_enabled           (Settings toggle)
cache:options:manual_paper_lifecycle      (Settings toggle)
cache:options:notified_scan | :notified_captured    (alert de-duplication)
cache:options:eth_eligible
cache:options:sim_meta
cache:options:sim_result
cache:options:sim_chain
cache:options:sim_replay
cache:options:calc_chain
cache:options:calc_result
cache:options:gex_status
cache:options:expected_move
cache:options:rescue:<position_id | adhoc | portfolio>                    (RescueAdvisory contract; TTL 6 h)
cache:options:rescue_summary                                (RescueSummary; the nav badge's counts)
cache:options:trade_review                                  (TTL 6 h; the Portfolio page's Review answer, matched on request_id)
cache:options:scalp                                        (Opening Scalp; ScalpView contract)
cmd:options
```

**Live orders** (written by `options_svc`, read by the private app only; 24-hour TTL):

```
cache:live_order:quote:<trade_id | quote_id>                (a ticket's live price)
cache:live_order:ticket:<ticket_id>                         (one previewed or sent ticket)
cache:live_order:today                                      (the day's sent orders)
cache:live_order:fills                                      (the day's filled tickets, with the fill price)
cmd:live_order
```

**The public site's keys** (written by `options_svc` for `live.neuralstrike.co`; see *Public request streams*):

```
cache:options:swing_pub:<SYMBOL>                            (a public Strategy Finder scan)
cache:options:finder_public_status                          (each symbol's last outcome, the newest 200)
cache:options:pub_chain:<SYMBOL>                            (the one public chain: Rescue, Calculator, Simulator, Expected Move)
cache:options:rescue_pub:<hash>                             (a public Rescue advisory)
cache:options:rescue_pub_answer:<request key>               (how that request ended)
cache:options:rescue_public_status                          (counts only)
cache:options:tools_pub:<request key>                       (a public tools result)
cache:options:tools_pub_answer:<request key>                (how that request ended)
cache:options:tools_public_status
cache:options:public_budget                                 (the day's shared Schwab budget, spent by kind)
cache:options:gamma_pub:<SYMBOL>                            (a published Gamma snapshot; no TTL for $SPX, SPY, QQQ)
cache:options:gamma_pub_hist_<SYMBOL>_<view>                (its per-view history)
cache:options:gamma_pub_symbols                             (the public dropdown's list)
cache:options:gamma_public_status                           (the hot set: which symbols are live, the cap, the window)
cmd:finder_public   cmd:rescue_public   cmd:tools_public   cmd:tools_public_math   cmd:gamma_public
```

**Facebook and Instagram** go through `shared/notify/meta_post.post`, the only
caller of Meta's Graph API (`https://graph.facebook.com/<version>`), called only
from `options_svc` (`run_trade_idea` after X, and the `x_post_report` handler).
Facebook is `GET /<page_id>?fields=access_token` with the stored System User
token (a Page's feed takes only a Page token; a token that is already the
Page's answers with none and is used as it is), then `POST /<page_id>/feed`
(`message`, `link`) with the Page token; Instagram is
`POST /<ig_user_id>/media` (`image_url` = the page's `card.jpg`, `caption`), a
`GET /<container>?fields=status_code` until `FINISHED`, then
`POST /<ig_user_id>/media_publish` (`creation_id`). Each `meta_log` entry is
`{at, kind, network, status, reason, id, link, text, meta}` and is appended to
`options-scanner/data/meta_posts.jsonl` too. `status` is `posted`, `unknown` (a
`feed` or `media_publish` call that timed out or got a 5xx: it may be live, it
counts toward the cap and is never retried), `failed`, `refused` or `dry_run`
(a dry run makes only the read-only calls, the Page token and
`GET /<ig_user_id>?fields=username`, so it proves the ids and the token). An
idea or report with no page of its own is logged `refused` with reason
`no page` (`meta_post.record_skip`) while the `meta` block is enabled.
The credentials and switches are the `meta` block of `shared/notifications.json`
(`enabled`, `dry_run`, `page_id`, `ig_user_id`, `access_token`; ships off and
dry, and a suppressed environment zeroes `enabled`); everything tunable (the
Graph version, timeouts, the Instagram check count, per-network `enabled`,
`daily_cap` and `max_tags`, the per-kind switches, the hashtag lists and the
caption lines) is `config/meta_post.toml`, read through `shared/meta_text.py`.
The token is sent as a form field and never logged: no exception text is kept,
and Meta's own error message has the token cut out.

**`cache:options:flow_alerts`** is `{date, alerts: [...]}`, oldest first, capped at
300, today only. Each alert carries `type` — `crossover`, `uoa`, `gamma_flip`,
`big_delta`, `hiro_surge` or `hiro_flip` — plus `side`, `symbol`, `ts`, `id` and
`text`. The two `hiro_*` types also carry two flags the service stamps from
`[hiro]` in `config/flow_alerts.toml`: **`quiet`** (true while `push` is off — not
pushed, and the Desk does not speak it) and **`public`** (false while `public` is
off — hidden on the public live screens). A reader that
shows flow-alert rows must go through `webgui/pages/options/flow.alert_rows` (its
`_shown` filter does the hiding); an alert with no `public` key is shown. The
`hiro_*` alerts are not counted in `flow_alert_cooldowns`-derived counts (the board's Score,
`n_alerts`) while the model is unvalidated. A `uoa` or `big_delta` alert also carries
**`osi`**, the contract's own Schwab symbol (`null` when the chain row had none).

**`cache:options:flow_sides`** is `{date, public, contracts: {<alert id>: {poll,
stream, volume, at_alert, side, osi}}}`. `side` is `call` or `put` and `osi` is the
contract's symbol, so a reader that pools the estimate needs this view alone. `poll`, `stream` and `at_alert` are each `{bought,
sold, unlabelled}` in contracts; `stream` is `null` until the contract has been
streamed; `volume` is the contract's volume for the day and equals the sum of
`poll`. `at_alert` is `poll` as it stood the minute the alert fired and never
changes; it is `null` when that is not known. `poll` minus `at_alert` is the poll's
reading over the window `stream` covers. It is an **estimate**
(see the Technical Reference, *Bought / sold estimate on flow alerts*). Three rules
for a reader:

- Join it to `flow_alerts` by alert id **and check that `date` matches**: it is
  published only once a contract is flagged, so a quiet morning still holds
  yesterday's.
- It is written with `skip_unchanged` and carries no timestamp of its own.
- On the public origin show it only when `public` is exactly `true`. Go through
  `webgui/pages/options/flow.sides_view_shown`; a missing flag is closed.

**`cache:options:flow_followup`** is `{date, public, rows: [...]}`, where `date` is
the **previous** session and each row is a `flow_contract_days` row: `session_date,
alert_id, symbol, osi, side, strike, expiry, alert_type, fired_ts, oi_prev, volume,
poll_bought, poll_sold, poll_unlabelled, stream_bought, stream_sold,
stream_unlabelled, at_bought, at_sold, at_unlabelled, oi_next, oi_next_date,
verdict, oi_ratio`. `verdict` is `opened`,
`closed`, `mixed`, `expired`, `none`, or `null` while the next open interest has not
been read. The same `public` rule applies.

**`cache:options:hiro`** is `{date, symbols: {SYM: {ts, spot, impact, cum,
window_impact, sigma, mult, unclassified_share}}}`, `ts` being that symbol's newest
stored minute. Gate on `date` **and** each symbol's `ts` against the clock — a stalled
collector also leaves a today-dated view.

**Trade / Portfolio / Market:**

```
cache:trade:analysis                                          (TradeAnalysis)
cache:trade:deepdive
cache:trade:deepdive_query
cache:trade:rank_board                                        (RankBoard - the Rank Board; daily before the open + rank_board)
cache:trade:model_book                                        (ModelBook - the swing model's paper book)
cache:trade:universe_factors
cache:portfolio:positions                                     (PortfolioModel)
cache:market:dashboard                                        (MarketDashboard)
cache:market:summary           events:market:summary          (MarketSummary)
cache:market:read                                             (MarketRead - the Desk's seven readings)
cache:market:volume                                           (MarketVolume - traded volume, also read by the market reports)
cache:market:overnight                                        (MarketOvernight - the overnight line)
cache:market:holdings                                         (MarketHoldings - the Macro Board's fund hover card)
cache:market:new_highs                                        (MarketNewHighs - new highs / lows made today, 52 / 13 / 4 weeks; every 60 s in session)
cache:market:new_highs_detail                                 (MarketNewHighsDetail - the stocks behind each count, by sector)
cache:market:futures_ref                                      (each futures contract's final price from the last halt; the service's own memory)
cache:news:feed                                               (headlines - every kind but the SEC ones)
cache:news:feed_public                                        (public feeds only - a live-origin key)
cache:news:sec                                                (Form 4s and offering filings)
cache:news:sec_public                                         (public feeds only - a live-origin key)
cache:news:calendar                                           (the economic calendar)
cache:news:calendar_public                                    (dividends cut to the collection list - a live-origin key)
cache:news:calendar_status                                    (private: per-source errors)
cache:news:status
cache:blog:drafts                                             (drafts waiting - metadata and a digest, never a document)
cache:blog:posts                                              (published entries - metadata)
cache:blog:social_cards                                       (blog entries' social cards - paths and captions)
cache:xfeed:latest                                            (X Feed - the newest posts and gap rows, top tickers, the row cap)
cache:xfeed:accounts                                          (X Feed - the watched accounts, counts, poll interval, page tunables)
cache:xfeed:latest_public                                     (the public site's X Feed - only the [public] accounts)
cache:xfeed:accounts_public                                   (the public site's X Feed - those accounts, no error text)
cache:xfeed:answer:<request_id>                               (one command's answer - a TTL, NO event)
cache:blog:result                                             (how the last cmd:blog command ended)
cmd:trade   cmd:portfolio   cmd:market   cmd:news   cmd:blog   cmd:xfeed
```

---

# Service Scaffold

**File:** `services/_scaffold.py`. Each service is one call:

```python
app = make_app(
    "trade",
    scheduler=scheduler.loop,              # optional async def loop(bus)
    command_handler=handlers.handle_command,  # optional callable(bus, command)
    # all optional:
    late_ok=frozenset(),          # command types that may run at any age
    on_dropped=None,              # callable(bus, command, why): a command that will never run
    slow_commands=frozenset(),    # command types that run on the stream's slow lane
    extra_consumers=(),           # ((stream, handler), ...): more streams, each on its own loop
    health_extra=None,            # callable(bus) -> dict: more keys for /health
)
```

The scaffold provides:

1. **Lifespan** — creates the `Bus` (Redis, or `fakeredis` under pytest), spawns the
   scheduler task and one command-consumer loop per stream, and cancels them on
   shutdown. The scheduler is not started where the environment's `schedulers` flag
   is off; one that dies is restarted after a pause, up to a cap, after which
   `/health` reports `scheduler_alive: false`.
2. **Command consumer** — per stream, a thread of its own. At start it drains what
   a crashed consumer left pending to the dead-letter list (never re-running it,
   and telling `on_dropped` with `"restart"`). Then
   `consume_commands(stream, group="{domain}-svc", consumer="c1")`, blocking up to
   `poll_block_ms` (1,000 ms) per read, up to 10 messages per batch. On the
   service's own stream a command older than `[age] replay_max_sec` and not in
   `late_ok` is dropped (`on_dropped` with `"expired"`); an extra stream answers an
   expired request itself. A command in `slow_commands` runs on the stream's serial
   slow lane and is not waited for. A handler that raises is logged, the command is
   dead-lettered (`handler raised`), and the loop goes on. Every command is acked
   exactly once, whatever happened to it.
3. **Health** — `GET /health` → `{"domain": ..., "up": true}` plus the keys listed under
   *Per-Service Reference*. A service may add keys of its own with
   `make_app(health_extra=lambda bus: {...})`; it can add and never change one the body
   already has, and a function that raises is counted in `degrades`.

> **Process isolation matters.** Several app folders expose same-named top-level
> modules (`config`, `scoring`, `notifier`, `src`). Running two service test suites
> in one process re-triggers those collisions — run service suites **one folder at a
> time**.

---

# End-to-End Flow Example

{{diagram: request-flow | One request, from a click to the repaint}}

**User clicks "Analyze SPY" on the Trade page:**

1. GUI: `bus_client.request("trade", {"type": "analyze", "args": {"symbol": "SPY"}})`,
   which is `Bus.enqueue_command("cmd:trade", ...)`.
2. The command lands in Redis Stream `cmd:trade`; the consumer group `trade-svc`
   is auto-created on first poll.
3. The trade service consumer reads it and dispatches to
   `handlers.handle_command(bus, command)`.
4. The handler runs `compute.analyze("SPY")` → a result dict (price, bias, momentum,
   verdicts, fundamentals, errors).
5. The dict is projected onto the `TradeAnalysis` contract (defaults filled, types
   validated).
6. `bus.cache_set("cache:trade:analysis", payload)` increments
   `cache:trade:analysis:ver` and stores the envelope.
7. The message is acked.
8. The page's version poll (`view_watch.watch_view`, every 2 s on this page) sees
   the new version, reads `cache:trade:analysis`, and repaints the verdict cards.

A developer can drive this entire path headlessly — bypassing the browser — with:

```python
from shared.bus import Bus
bus = Bus()
bus.enqueue_command("cmd:trade", {"type": "analyze", "args": {"symbol": "SPY"}})
# ...wait briefly...
env = bus.cache_get("cache:trade:analysis")
print(env.payload)
```

---

# Ports & Paths

`repo_paths.py` (reading `config/ports.toml`) is the single source of truth — never
hard-code a port or an absolute path. There is no 8214 (the removed driver's) and
no 8218.

| Component | Port | `repo_paths` |
|-----------|------|--------------|
| schwab-proxy | 8100 | `PROXY_PORT` / `PROXY_URL` |
| Redis | 6379 | `MEMURAI_PORT` / `MEMURAI_URL` |
| sentiment_svc | 8210 | `SERVICE_PORTS["sentiment"]` / `SERVICE_URLS["sentiment"]` |
| options_svc | 8211 | `SERVICE_PORTS["options"]` |
| portfolio_svc | 8212 | `SERVICE_PORTS["portfolio"]` |
| trade_svc | 8213 | `SERVICE_PORTS["trade"]` |
| market_svc | 8215 | `SERVICE_PORTS["market"]` |
| news_svc | 8216 | `SERVICE_PORTS["news"]` |
| blog_svc | 8217 | `SERVICE_PORTS["blog"]` |
| xfeed_svc | 8219 | `SERVICE_PORTS["xfeed"]` |
| webgui (NiceGUI) | 8500 | `NICEGUI_PORT` / `NICEGUI_URL` |
| webgui_live (public screens) | 8501 | `NICEGUI_LIVE_PORT` / `NICEGUI_LIVE_URL` |

> The web GUI is on **8500**. (The retired React frontend's `dashboard_frontend = 5173`
> entry was removed from `config/ports.toml` in September 2026.)

## Environments — the ports above are the *prod* profile

⚠ **The box runs ONE checkout and it is prod.** There is no dev environment
running: the dev profile below is working code with nothing using it (it exists so
a second checkout could run beside prod without colliding). `repo_paths.py`
resolves the identity and every port consumer follows it with no edit of its own:

| | prod | dev |
|---|---|---|
| `[services]` ports | 8210–8213, 8215–8217, 8219 | **9210–9213, 9215–9217, 9219** (`port_offset`) |
| webgui | 8500 | **9500** |
| webgui_live | 8501 | **9501** |
| Redis | Redis db **0** | Redis db **1** |
| schwab-proxy | **owns** it on 8100 | **borrows** prod's — starts none |
| schedulers, Claude calls, notifications | on | **off** (`schedulers`, `allow_claude`, `allow_notifications` in `config/environments.toml`) |

Identity comes from `config/env.local.toml` (**gitignored**, so a deploy can never
carry it between checkouts); a missing marker resolves to **prod**, which is why the
table above is the default. Exports: `ENV_NAME`, `ENV_FLAGS`, `IS_DEV`,
`OWNS_PROXY`, `REDIS_DB`, `PEER_ROOT`. Which BOX is prod (prod or the warm
standby) is a separate question, answered by `~/.config/neuralstrike/box.toml`.

The stack runs on Linux as `systemd --user` units generated by
`deploy/systemd/generate_units.py` (Redis → proxy → the eight services → webgui;
`webgui_live` needs only Redis). Every process binds `127.0.0.1`; Caddy fronts the
two web apps, and the proxy and the services are never on the public domain. Code
reaches prod only through `tools/promote.sh`. See `docs/dev-prod-environments.md`.

> **`[services]` ports are offset automatically; a top-level port is not.** That is
> correct for a process this repo does not start, and a bug for one it does.

> **Under pytest the process presents as PROD** regardless of the marker — ports,
> Redis DB, `owns_proxy` and `ENV_NAME` — with every behaviour suppression
> forced on. Consequence for anyone writing tests: a dev-only branch is only ever
> reached by monkeypatch. Patch a flag with
> `monkeypatch.setitem(repo_paths.ENV_FLAGS, …)`, but patch a by-value export like
> `IS_DEV` with `monkeypatch.setattr` **on the module that consumed it**.

**Key paths:**

| Path | Holds | Status |
|------|-------|--------|
| `shared/appsettings.json` | Schwab API keys | gitignored (template `*.example.json`) |
| `shared/tokens.json` | Schwab OAuth tokens | gitignored |
| `schwab-proxy/proxy_tokens.json` | Proxy runtime tokens | gitignored |
| `shared/sentiment_bridge.json` | Sentiment bridge (legacy shim) | gitignored |
| `shared/notifications.json` | Telegram / Discord / SMS push credentials, the X keys and the Meta token | gitignored (template `*.example.json`) |
| the stack's `.env` | `PROXY_SHARED_SECRET`, `FRED_API_KEY`, the three `TASTY_*` keys | gitignored; the public site's unit loads `.env.live`, never this file |
| `repo_paths.REPO_ROOT` | Repo root | — |
