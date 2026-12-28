# Paths, ports and configuration files

> Moved here VERBATIM from `CLAUDE.md` on 2026-10-04 (audit CQ-09), when
> that file was cut from 327 KB to under 100 KB. `CLAUDE.md` keeps the rules;
> this file keeps the detail behind them: the incident, the measurement and
> the reasoning. It is a living reference. Correct it in place, exactly as
> the rules in `CLAUDE.md` say, and never append a correction under a wrong
> sentence. Its section headings are the ones `CLAUDE.md` used.

## Paths and ports: `repo_paths.py` + `config/ports.toml`

`repo_paths.py` at the repo root is the single source of truth for cross-app
paths and ports. Each entrypoint prepends the repo root to `sys.path` and imports
the constants it needs:

```python
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))  # repo root
from repo_paths import PROXY_URL, APPSETTINGS, TOKENS, NICEGUI_PORT  # etc.
```

`config/ports.toml`:

```toml
proxy = 8100
nicegui = 8500            # the NiceGUI app
nicegui_live = 8501       # the PUBLIC read-only screens (a second NiceGUI process)
memurai = 6379            # Redis backbone (Tier 3)

[services]                # Tier-2 domain services (repo_paths → SERVICE_PORTS/SERVICE_URLS)
sentiment = 8210
options   = 8211
portfolio = 8212
trade     = 8213
market    = 8215
news      = 8216
blog      = 8217
xfeed     = 8219   # X accounts feed (xfeed_svc)
```

**STANDING RULE — configurable by default (the user's instruction, 2026-09-19).**
Where it is possible, a value an operator could reasonably want to tune — a
threshold, a window, a cadence, a limit, a symbol list, a model name, a TTL —
lives in a `config/*.toml` file read through `shared/config_toml.toml_loader`,
**not** as a literal in code. Two obligations come with it:
1. **New code** puts every such value in config from the start.
2. **Code you touch** that already hard-codes one moves it while you are there.
A value that goes into a TOML must also get an entry in
`webgui/config_schema.py`, the catalogue behind **Settings → Configuration**, so
the operator can see and edit it with a plain-English label and help text. A key
missing from the catalogue still works, but it is invisible in the app, and
`webgui/tests/test_config_schema.py` fails on it. The exceptions are values that
are not operator choices: mathematical constants, contract/unit conventions
(100 shares per contract), data-driven colour maps, and anything whose change
needs code to follow it.

**Rule: never hard-code `D:\` paths or port numbers in the apps.** Add them to
`repo_paths.py` / `config/ports.toml` and import them.

`config/commissions.toml` is the single source of truth for **commission rates**
(Schwab standard: options $0.65/contract per leg, futures $2.25/side, index-exchange-fee
passthrough), loaded by `services/options_svc/commission.py` (used by the Rescue
candidate menu). **Rule: don't hard-code commission rates** — add them here.

`options-scanner/options_calculator.py` holds **`RISK_FREE_RATE = 0.045`**, the single
source for the pricing `r` used by the calculator, the simulator, `gamma_tool`,
`options_svc.compute` (`calc_iv` + the projection band) and `backtest_0dte`. **Rule:
import it; never re-declare a rate literal.** It is code, not TOML, because every
consumer is a pricing module that already imports `options_calculator` — a config round
trip would buy nothing. ⚠ This rule is written down because the codebase *thought* it
already held: the 2026-07-01 accuracy audit closed finding **C7 ("single-source `r`")**
as FIXED, and `test_expiry_time_rate_consistency.py` documented "a single `RISK_FREE_RATE`
source of truth" — while `gamma_tool` still carried five `0.045` literals and
`backtest_0dte` its own `RISK_FREE = 0.04`. The test only ever checked the three modules
that had been converted, so the claim and the guard were both narrower than they read.
A **source-level** guard in that file now fails on any new rate literal in the pricing
modules, which is the part a value check cannot do.

**A TZ-NAIVE datetime in this project means CENTRAL time, and getting that wrong
cost an hour of phantom option value on three screens (fixed 2026-08-20).**
`options_simulator/data.py` builds its price-history index with
`.tz_convert("America/Chicago").tz_localize(None)` — the documented project-wide
convention — and `as_of=datetime.now()` is host-local on the CT box. But
`options_calculator.expiry_time_to_years`'s naive branch settled against a **naive
16:00**, i.e. 16:00 CT = **17:00 ET**, an hour past the real close. Every Replay
bar and IV-shock theo priced with **T + 1 hour** (a 0-DTE ATM at 14:00 CT showed
$5.80 against a true $4.10, and options still carried time value 30 minutes after
they were dead). The naive branch now **localizes to `NAIVE_WALLCLOCK_TZ`** so
both branches resolve to the one settlement instant, 16:00 America/New_York.

⚠ **This was introduced by a "fix".** Audit item C6 moved that branch from
`hour=15` to `hour=16` and wrote tests asserting a naive 13:00 leaves three hours
— which silently asserts the naive clock is Eastern. The pre-C6 `hour=15` had been
**correct for CT input all along**. The lesson is in the test shape: a test over a
naive datetime cannot state which zone it means, so it pins whatever the code
does. The guard that actually holds is
`test_naive_and_aware_paths_agree_on_the_same_instant` — a naive CT wall-clock and
the tz-aware datetime for the same instant must return the same T.

**Two more time-basis bugs shared that root and are fixed with it.**
`_leg_expiry_years` (the Calculator's P&L grid) hand-rolled its own
`datetime(y, m, d, 16)` against a naive `now()`, so the grid's "Now" column
disagreed with the summary tiles above it and the T=0 "Exp" column printed ~$4/share
of time value instead of the kinked payoff; it now delegates to
`expiry_time_to_years`. And the Simulator's **What-if** sweep took whole-day DTE
(`(exp - today).days`) floored at 0.01 days, so every 0-DTE leg — and the P/L
baseline it is measured against — priced at T ≈ 14 minutes no matter how many
hours remained: a **4.6× understatement** at five hours to the close, on the same
page whose other two engines were intraday-aware. It now calls the new
`compute._leg_days_to_expiry`. **Rule: never compute a time-to-expiry inline.
There is one settlement instant (16:00 ET) and one helper per tier —
`options_calculator.expiry_time_to_years` and `options_svc.compute.time_to_expiry_years`.**

⚠ **`proxy_client`'s `get_intraday_history` / `get_daily_history` return NAIVE
UTC** in their `datetime` column (`pd.to_datetime(ms, unit="ms")`), so they break
the convention above the moment a naive stamp reaches a pricer. The Replay path
did exactly that until 2026-09-11 — every bar priced five hours late, a 0-DTE
option "expired" by 10:00 CT — and `compute._replay_index` is the conversion to
reuse. Daily candles are stamped at midnight **Central** (05:00/06:00 UTC), so
converting keeps their date. A naive pandas `Timestamp.timestamp()` reads as
UTC, which is why the Expected Move path's epoch-ms happened to come out right.

**Four config files were extracted on 2026-08-21 and a fifth added 2026-10-03, and
all five exist because the value is shared by modules that CANNOT import each
other.** That is the
test for whether a value belongs in a TOML here: a config file genuinely
deduplicates a cross-tier constant, where moving a single-consumer constant just
relocates it.

| file | holds | read by |
|---|---|---|
| **`config/gamma_heat.toml`** | the Dealer Positioning heatmap's tunables — `[balanced]`, the rule for marking a strike whose calls and puts nearly cancel (`max_polarity`, `min_size_quantile`, `max_marks`), and `[lock]`, how the heatmap's Locked colour scale is set (`minutes`, `quantile`, `headroom`). Read per paint and per snapshot build through `shared/gamma_heat_config.py`, so a saved change needs **no restart**. ⚠ The lock is recomputed on every snapshot from the session's first minutes with the CURRENT `[lock]` numbers, so changing one during a session moves that session's scale within a minute. `[show] change_window_min` is how far back the heatmap's shorter Change view looks. And `[window]`: `n_side`, the strikes shown each side of spot (it replaced a literal 20 in each tier), and `spot_side`, the height of the heatmap's From spot frame and the number of extra strikes the service keeps around the session's low and high for it. ⚠ `spot_side` is paid for in every view's history every minute: measure a change with `tools/measure_gamma_crop.py` first. `[smooth]` (`minutes`, `strikes`) is the width of the heatmap's Medium smoothing along time and across strikes; Light is half and Strong twice. `[contours]` (`steps`, `min_columns`, `max_points`) sets the heatmap's contour lines: how many levels each side of zero, the shortest line drawn, and the most points sent. `[well] height` is `"root"` or `"linear"`: how the gravity well draws a strike's height. `[ridge]` (`every_min`, `overlap`, `height`) sets the ridge plot: how often a profile is drawn, how many rows the typical profile's peak spans, and the same two height choices. ⚠ `every_min` fixes that chart's series count, so reload an open page after changing it. Design: [value, scale and frame](../plans/2026-10-09-gamma-heatmap-value-scale-frame-design.md) | `webgui/pages/options/gamma.py` (`HeatControls.read`), `services/options_svc/compute.gamma_snapshot` (through `gamma_window.scale_lock`) |
| **`config/net_premium.toml`** | Net Premium & Flow's own numbers: `[board] max_plotted`, the most symbols drawn at once; `[spotlight]` (`window_min`, `margin_pts`), how the lit line is chosen; `[side_change]` (`settle_readings`, `skip_min`), when a change of side counts; `[replay]` (`play_sec`, `hold_sec`, `min_readings`), how long a replay takes and how long new data waits for one; and, for Flow Alerts, `[alerts_headline]` (`min_alerts`, `turn_points`, `lead_share`), when its headline names a side or a change of side. Each bad value falls back on its own. Web app and public screens restart. Design: [net premium & flow](../plans/2026-12-24-net-premium-flow-redesign-design.md), [flow alerts](../plans/2026-12-24-flow-alerts-by-symbol-design.md) | `webgui/pages/options/net_prem_config.py` |
| **`config/trade_mgmt.toml`** | stop/target rules — TP fraction, stop multiple, delta drift + hard ceiling, cut-DTE, the trail ladders, plus `[structures.*]`, the PER-STRUCTURE overlay on all of them | `options-scanner/signal_recommender.py` (auto-manage) **and** `options_svc/rescue.py` (the at-risk board) |
| **`config/scanner.toml`** | selection floors — IV-rank minimums, per-VIX-regime credit floors, directional delta band, score cutoffs | `scanner_engine.py`, `signal_recorder.py`, `options_svc/compute.py` |
| **`config/symbols.toml`** | the traded universe — GEX collection list, Net-Prem display groups, the BIG10 basket — plus `[futures] roll_days_before_expiry`, how many days before expiry the Macro Board's /ES and /NQ tiles (and the NQ/ES HUD) switch to the next quarterly contract. ⚠ That one key is read at CALL time through `shared/futures.py`, so it needs **no restart**; the lists are resolved at import and need a restart (edit, then restart `options_svc`, `market_svc` and the webgui); `[futures] gamma_symbols` (`["/ES", "/NQ"]`, each a slash and 1-3 capitals) is the futures the gamma pages may show: only `clean_symbol(raw, futures=True)` lets one through (every other caller still refuses a slash), it is resolved at import, so it needs `options_svc` and the webgui restarted; `[indices] schwab_indices` (`$SPX`, `$NDX`, `$VIX` …, each `$` and 1-7 capitals or digits) is the indices a plain typed name is mapped to (`clean_symbol` and `schwab_symbol`: `SPX` → `$SPX`); the file is loaded once per process, so restart `options_svc`, `news_svc` and the webgui | `gex_collector.py`, `options_svc/net_premium.py`, `market_svc/symbols.py`, `shared/futures.py` (and through it `tools/nq_instruments.py`), **and Tier-1 `webgui/pages/options/gamma.py`** |
| **`config/sectors.toml`** | symbol → GICS sector, behind the paper engine's SECTOR cap. A file because nothing here derives a sector, and the workbook that existed covered 48 of 80 watchlist names | `shared/sectors.py`, read by `options-scanner/paper_concentration.py` |
| **`config/market_read.toml`** | the Desk's Market read scorecard — `enabled`, `public`, `interval_min` (15 or 30), `stale_after_sec`, `dashboard_stale_after_sec`, `retry_sec`, and one table of thresholds per row (`[direction]`, `[breadth]` with `min_tiles`, `[structure]` with its own `stale_after_sec`, `[volatility]`, `[flow]`), and `[volume]`, which also sets what `cache:market:volume` fetches for the Volume row and the market reports (the pairs `heavy_ratio` / `light_ratio` and `up_share_strong` / `up_share_weak` fall back together; `baseline_sessions` tops out at 9; `settle_sec` cannot go below 60). Read on every poll through `shared/market_read_config.py`, which returns a cleaned copy: a bad value falls back per key, a pair that must be ordered (the breadth shares; `near_pct` below `room_pct`) falls back together, and the two switches are on only for a literal `true` and apply between readings. ⚠ `[structure] stale_after_sec` mirrors `desk.STALE_AFTER_SEC` (pinned). **No restart** | `services/market_svc/scheduler.refresh_read` |
| **`config/news.toml` `[desk]`** | the Desk's `headlines` (1-30) and `dealer_symbols`, the Dealer Positioning rows in order (default `$SPX, SPY, /ES, $NDX, QQQ, /NQ`; a future draws a row only while `[futures] gamma = "show"`). Read at import through `shared/news_config.py`. Web app restart | `webgui/pages/desk.py` |
| **`config/overnight.toml`** | the overnight line — `enabled`, `refresh_min`, `settle_sec`, `retry_sec`, `stale_after_min`, `stocks`; `[futures] bars_roll_days`, when Schwab's `/ES` bars change contract; `[range]`, the nights compared with and the Quiet / Wide bounds; `[path]`, what counts as a direction. When the night starts and ends is `sessions.toml [day_phases]` | `shared/overnight_config.py`, read by `market_svc/overnight.py` at each refresh (no restart) |
| **`config/breadth.toml`** | the breadth history's daily writes (`shared/data/breadth.db`) — `enabled`; `settle_min`, minutes after the close before the closing quotes are read (the early close on a half day); `correct_at` / `correct_until`, the morning window in which yesterday's row is replaced by Schwab's history bar, with `retry_min` between tries in both; `tolerance_pct`, how far a correction may move a value before it is counted as a degrade; `min_issues`, the fewest NYSE advancers plus decliners a closing quote must show to be written; and, for `tools/breadth_backfill.py`, `history_years` and `timeout_sec`. Read on every poll through `shared/breadth_config.py`, which cleans each value back to its default when out of range; **no restart**. Design: [market cycle](../plans/2026-11-27-market-cycle-design.md) | `services/market_svc/breadth_daily.refresh`, `tools/breadth_backfill.py` |
| **`config/pattern_lab.toml`** | the chart pattern research's shared settings — the years, the market's label, the stock's trend, the stop, the costs, the comparison, the verdict's bars; `[short] allowed`, the labels a short may trade in; `[chance]`, report figures only | `trade-analyzer/research/patterns/`, run by hand; no service |
| **`config/patterns/<name>.toml`** | one chart pattern pair's own numbers, and under `[about]` the words Settings shows. The operator's override goes to `config/patterns/local/<name>.toml` (gitignored, backed up). ⚠ The file is part of a run's result: never add a key to a pattern that has been run. A new pattern: [pattern-plugins.md](pattern-plugins.md) | its plug-in of the same name |
| **`config/marketdata.toml`** | the proxy's local market-data store — `mode` (`off` / `shadow` / `on`) and the age limits and size bounds for chains, quotes and daily bars — plus the autoscan's wide fetch (`[scan]`), the collector's tail interval and carry limits, and the switch for recording traded premium (`[collection]`) the proxy's paper-trade tracker retry limits (`[tracker]`) and the order its Schwab calls are sent in (`[limiter]`). ⚠ Read at CALL time through `shared/marketdata_config.py`, so a saved change needs **no restart** — the exception to trap (1) below | `schwab-proxy/market_store.py` (through `schwab_proxy`'s gateway), `options-scanner/scanner_engine.py`, `options_svc/compute.collection_tiers` (which hands the collector its tiers), `options_svc/traded_premium.py` |
| **`config/feeds.toml`** | which market-data feed serves which symbol: Schwab (the default) or tastytrade's DXLink stream, which the proxy turns into Schwab's JSON shape. `mode` (`off` / `shadow` / `on`; ships `off`; **off → shadow or on needs a proxy restart**, shadow ↔ on switches per request). `[assign] tastytrade` (symbols served from tastytrade when `on`; a test fails if it drifts from `config/symbols.toml` `[collection]` broad + sectors + megacaps). `[symbols]` (proxy symbol → tastytrade's name, e.g. `"$SPX" = "SPX"`). `[roots]` (the option roots a symbol's chain is built from; `"$SPX" = ["SPX", "SPXW"]`, leaving out tastytrade's SPXO, which Schwab's chain does not carry; a symbol not listed takes every root). `[tasty]`: `sessions` (DXLink connections that carry `[assign]`, 1-5; ships 3, the rest are the standby's), `max_subscriptions_per_session` (never above 25000; ships 24000), `fresh_sec` (a quote older than this is not fresh), `auth_backoff_max_min`, `auth_failures_alarm` (failed sign-ins in a row before an alarm), `healthy_cycle_sec` (a connection that lasted this long resets its retry wait), `restart_min_sec` (shortest time between two presses of Restart on the tastytrade card), `refusal_backoff_sec` (wait before asking again for a chain the stream refused), `nested_timeout_sec` (longest wait for a symbol's contract list), `nested_backoff_max_sec` (a failed contract list is retried after 60 s, doubling up to this; 1800), `subscription_changes_per_min` (subscriptions added or dropped a minute, all connections together; 9000, never above tastytrade's 10000; read at proxy start. A reconnect re-sends about 46,000, so it takes about five minutes, underlyings and futures options first). With a `[failover] to_tasty` list at most 4 sessions are normal: one is the standby's. `[futures] band_pct` (/ES and /NQ options held within this % either side of the future's price; 5); `gamma` (`off` / `collect` / `show`; ships `off`, anything else reads off), `recentre_pct` (re-centre the held strikes after the future moves this %; 2), `day_interval_min` (1) and `night_interval_min` (5) (minutes between futures gamma reads, day = `night_end` to 16:00 Central), `night_end` (`"07:00"`, Central), `settle_time` (`"15:00"`, Central: a /ES or /NQ option expiring today leaves the chain from then, and its `expirationDate` is that time), `stale_sec` (a /ES or /NQ chain whose future has sent nothing this long is refused with a 503, never served; 60), `band_roll_days` (calendar days before expiry, measured on the futures session date (`futures_session_date`), the held strikes move to the next contract; weekends and holidays are not skipped; the session date moves at 17:00 Central; 0 keeps the expiring contract through its whole expiry session and rolls at 17:00 on the expiry day, because the week's options sit on the expiring contract until then; held to 0-30; separate from `symbols.toml [futures] roll_days_before_expiry`, the Macro Board tiles' roll), `stale_walls_min` (the Desk hides a future's walls when that future's newest gamma read is older than this; 10, twice the night cadence; carried on each futures matrix row as `walls_stale_sec` beside the row's `snapshot_ts`, read by `options_svc` at every matrix build, no restart). `[window] days` (expiry window held per symbol). `[health]`: `schwab_fail_streak` (failed Schwab calls in a row = down), `bad_greeks_pct` (% of a chain with unusable Greeks = bad), `bad_greeks_chains` (bad chains in a row of a `to_tasty` symbol = Schwab down; 2), `tasty_grace_sec` (wait after a tastytrade connect), `tasty_stale_sec` (no data this long = tastytrade down), `failure_dedupe_sec` (Schwab failures of one symbol this close count once). `[failover]`: `to_tasty` (symbols moved while Schwab is down; cold standby until then; ships `$SPX`, `$VIX`, SPY, QQQ — `$NDX` does not fit), `failback_after_min`, `max_switches_per_session`. `[shadow] compare_every_sec`. `[runtime] work_queue_max` (background comparisons waiting at most), `health_queue_max` (Schwab answers waiting for the health check; past it the oldest is skipped; 256). Going from shadow or on back to off answers from Schwab at once but keeps the DXLink connections open until a proxy restart. Read per request by `shared/feeds_config.py`. Edited under **Settings → Configuration → Market-data feeds**, which writes the operator's override to `config/local/feeds.toml` (hand-editing that file is the fallback); the page's caution says the proxy restart for off → shadow/on. The credentials are NOT here: `TASTY_CLIENT_ID`, `TASTY_CLIENT_SECRET`, `TASTY_REFRESH_TOKEN` are in the stack's `.env` on vps2 only | `schwab-proxy/feeds_runtime.py`, `feed_router.py`, `feed_health.py`, `tasty_chain.py` |

**`config/sessions.toml [windows.futures_collection]`** is the Globex week the /ES and /NQ gamma follows, in Central time (`shared/market_calendar.in_futures_window`, `futures_session_date`, `futures_session_bounds`, `futures_interval_min`): `open_day` (`sun`) and `open` (`17:00`), `close_day` (`fri`) and `close` (`16:00`), the daily break `halt_start` (`16:00`) to `halt_end` (`17:00`, where a session date rolls to the next trading day), and `holidays` (YYYY-MM-DD days the exchange is shut; empty means the NYSE calendar). ⚠ Leave it empty: the session dating (`futures_session_date`) always steps over the NYSE calendar, so a filled list that differs from it collects on a day the dating skips (or the reverse). A day name or time that cannot be read is the shipped one. A holiday is closed all of its calendar day and the evening before it. The day and night cadence is `config/feeds.toml [futures]`.

Plus **`config/sessions.toml` gained `[slots]`** — the scheduled Claude-analyze
briefings, the thrice-daily action digest, the nightly momentum cascade, and the
nightly **`calibration`** rebuild (16:30 CT, after `[windows.collection] stop`
so the day's outcomes have settled — it reads `signals.db` only and costs no
Schwab or Claude call), and the once-daily **`income`** scan (08:52 CT, kept off the 08:45 rescan — the
30–45 DTE window, against the ~690 `/chains` calls the autoscan cadence would
cost; since 2026-09-14 that is more than one call per symbol — each adds an
expiration-list call, and a symbol listing daily expiries needs several fetch
runs), and **`paper_settle`** (15:05 CT — the paper books' expiry settlement;
see "Expiry settlement has ONE rule"), and **`token_watch`** (07:30 CT, every
day — a systemd timer that warns before the Schwab sign-in lapses), and
**`stock_rank`** (Saturday 08:00 CT — a systemd timer that re-ranks the
listed-stocks classification file; its scoring and its coverage floor are
`config/listed_stocks.toml`, read at run time by
`tools/rank_listed_stocks.py`; the same file's `[display] industry_top` is how
many of an industry's top-ranked stocks a classification lookup returns, read by
`services/trade_svc/listed_stocks.py` on every lookup). They
are named clock marks, the same thing `[windows]` already models, and **each
`analyze` slot is a paid Claude call** while `income` is the largest scheduled
Schwab spend on that table, so it is the direct control on both.

**`[slots.idea_review]`** (`at = "15:30"` CT, added 2026-10-20) is the weekly
trade-idea review's time of day, and like `token_watch` and `stock_rank` it is read
by **systemd, not by a service**: `deploy/systemd/generate_units.py` turns it into
the `trading-<env>-idea-review.timer`'s `OnCalendar` (Mon-Fri, not `Persistent`).
Changing it needs `python -m deploy.systemd.generate_units --install` and a
`systemctl --user daemon-reload`; a service restart does nothing. Only the TIME is
config: which weekday is the review day is `shared/idea_review.is_review_day` (the
last trading day of the ISO week), because systemd has no market calendar. It sits
after the 15:00 close and the 15:05 `paper_settle` pass so the week's settled ideas are
in the books it reads. (`market_calendar._DEFAULTS["slots"]` carries it too, since
`slot_times` raises on a slot with no built-in default.)

**`config/paper.toml [idea_trades]`** (2026-10-20) is how the hourly trade ideas are
booked into the Paper Ledger and followed, and how the weekly review judges them. Read
through `shared/paper_limits.idea_trades()` (defaults for a missing file, key or bad
value; a bad value reads as its default and never raises), edit + restart
`options_svc`; the weekly review reads `clean_mae_pct`, `min_n` and `review_model`
when it runs, so those three apply at its next run without a restart. All seven keys
have a field under Settings -> Configuration -> *Trade ideas in the Paper Ledger*.
There is no length setting for the weekly judgment: it runs on the Claude Code CLI,
which takes no `max_tokens`, so the tool passes a constant (`MAX_TOKENS`):

| key | default | meaning |
|---|---|---|
| `enabled` | `true` | Book each POSTED idea. `false` stops **new bookings only**: open idea rows are still marked, closed and settled, so turning it off never strands a row open. |
| `quantity` | `1` | Contracts per booked idea (a whole number, 1 or more). |
| `mark_interval_min` | `5` | Minutes between marks of the open idea rows (1 to 60). The cycle only runs inside the regular session and skips the proxy's busy minutes: the autoscan's start minute and the three after it at each quarter hour (from `config/sessions.toml [windows.scan] offset_min`, so they move with it) and the first minute after the hour and half hour. |
| `debit_stop_frac` | `0.60` | The idea book's OWN stop on a debit idea the exit rules give no stop: closed when it has lost this fraction of what it cost (above 0, up to 1). Separate from `config/trade_mgmt.toml [structures.*] debit_stop_frac`, which ships unset and governs the user's Ledger. |
| `clean_mae_pct` | `25.0` | The weekly review calls a TARGET a *clean win* when its worst drawdown stayed shallower than this percent of the maximum loss (above 0, up to 100). A TARGET that never went below zero is a clean win even when its maximum loss is missing. |
| `min_n` | `5` | The fewest booked ideas in a group before the weekly review draws a conclusion from it; a smaller group is labelled thin. |
| `review_model` | `"sonnet"` | The Claude model tier the weekly written judgment uses (a tier name, never a version). |

**`shared/config_toml.py:toml_loader(path, defaults)` is the one loader.** It
returns `(load, reset)` and encodes the contract every config file here follows:
built-in defaults are the real values and the TOML only overrides · deep-merged
so a file setting one key keeps every sibling · mtime-cached · **never raises**.
`flow_alerts.py` and `market_calendar.py` still carry their own older copies of
that logic; new config goes through the factory.

**The operator OVERRIDE layer (2026-09-19): `config/local/<name>.toml`, gitignored.**
Load order is built-in defaults ← tracked `config/<name>.toml` ← local override,
and **every** loader honours it — the factory, the two older copies above, both
commission modules and `theme.load_theme` all read through
`config_toml.read_layered`, with `layered_mtime` as the cache key so a saved
override is seen without a restart where the value is not a module constant.
Settings → Configuration (and the Appearance editor) write ONLY the override,
through `config_toml.write_overrides` (atomic, round-trip-checked), and only
values that differ from the shipped file. ⚠ **Never make the app write a tracked
config file**: it dirties the prod checkout and `tools/promote.sh` refuses a dirty
tree — the Appearance editor did exactly that until 2026-09-19. ⚠ Under pytest the
layer is **ignored** (`"pytest" in sys.modules`, not `PYTEST_CURRENT_TEST`, because
module-level constants resolve at collection time), so a tuned prod checkout still
tests the shipped values; a test of the layer sets
`TRADING_CONFIG_OVERRIDES_IN_TESTS=1`. `config/local/` is in
`backup_local.DATA_TREES`, and `changes.jsonl` there is the edit history. ⚠ A loader
added outside these must use `read_layered`, or the page will save a value the
service never reads. ⚠ `load()` hands back the
CACHED mapping, so **treat a config dict as read-only** — copying on every
hot-path read would defeat the cache.

⚠ **Two traps when wiring one of these.** (1) The consumers keep module-level
CONSTANTS resolved at import (`MIN_IV_RANK = _scfg.min_iv_rank()`), matching the
"edit + restart" contract — so a test that merely asserts `settings.X ==
config.X` **proves nothing**, since the literal it replaced had the same value.
The discriminating test monkeypatches the accessor and `importlib.reload`s the
consumer. Every one of these extractions ships with that test, because the first
draft of each passed green before the code was wired. (2) The shapes the engines
index are preserved deliberately — `MIN_CREDIT_PCT["0-DTE"][regime]`,
tuple delta bands, a tuple `SINGLE_LEG_EXCLUDED_GRADES`, tuple-of-dicts
`netprem_groups` — TOML gives lists and flat tables, so the shared modules convert
rather than making every call site change.

**`shared/symbols.py` is now on the Tier-1 allow-list**, alongside
`shared.market_calendar`. `webgui/pages/options/gamma.py` used to hold a
deliberate byte-copy of `net_premium.GROUPS` under a comment explaining that Tier
1 may not import `services.*`, with tests as the only thing keeping the two in
step. **Reading a config FILE is not a `services` import** — and `theme.toml` is
the standing precedent for Tier 1 doing exactly that — so the duplication is gone
rather than merely policed.

`config/theme.toml` is the single source of truth for the **webgui styling palette**
(surfaces/cards/text, buttons, semantic state colors, the
Sentiment/Rotation chart palette, and since 2026-10-11 `[gamma]`, the Dealer
Positioning heat map's put and call colours and their grading), loaded once at webgui
startup by `webgui/pages/options/theme.py:load_theme()` — edit + restart the webgui to
restyle without code changes; missing keys fall back to the built-in dark-navy defaults.
See the "App theme — dark-navy 'dashboard'" section. **ONE section is still a page-scoped language, NOT the app-wide palette and NOT
surfaced in Settings → Appearance:** `[flow]` — the
`/options/net-premium-flow` subtabs only (builder `flow_colors` +
`FLOW_KEYFRAMES_CSS`, injected via that page's ONE `ui.add_css` escape-hatch block).
⚠ **It survives for a reason the others did not have:** the panels are built as ONE
raw `ui.html` SVG fragment each, the documented out-of-scope case for the
Tailwind-first rule — so even its `title` / `label` / `panel_*` / `ground` / `ink` keys, which
would read as surface anywhere else, are INSIDE the chart. `call` and `put` are also
byte-identical to `gamma.POS_COLOR` / `NEG_COLOR`, so the pages read as one instrument.
Net Prem and Flow never print them raw: `theme.flow_inks` lightens each until it reads
on their ground (3:1 for a line or bar, 4.5:1 for a figure), keeping its hue.

**FOUR more sections survive as DATA ONLY** (2026-09-20, Phases 2, 3 & 4 of the UI
consistency work): `[console]` keeps its semantic set, the six `regime_*` hues and
`accent` (the dial arc); `[sectors]` keeps `up` / `dn` / `warn`, the regime word and
its dot; `[macro]` keeps the risk-on/off tile colours; and **`[calc]` went 33 keys to
four** — `pos`, `neg`, `accent`, `warn` — losing `.calc-v3`, `build_calc_css`,
`CALC_KEYFRAMES_CSS` and its JetBrains Mono link. ⚠ Nothing it encoded was lost:
`leg_editor.DEFAULT_LEG_TOKENS` and `entry_panel.DEFAULT_PANEL_TOKENS` already carried
bid-green, ask-red, ATM-amber, the ITM wash, long-cyan/short-green and the typed-price
amber, and the P&L matrix ramp was never in the TOML at all. ⚠ `.calc-v2` was never the
Calculator's either — it was the shared navy scope — and it is **gone** as of
2026-09-20: `pages/trade.py`'s unrouted `render` held the last element wearing it, and
the class died with that function. Their background, text, button
and font keys are gone, because `/sentiment`, `/desk`, `/symbol`, `/sentiment/sectors`
and `/market` now wear the app surface and IBM Plex. **`[rotation]` is gone entirely**
— `void`, `panel` and `font_url` were its only keys and all three were surface.

⚠ **The neutral ladder those screens shared went with it.** `rotation_view.NEUTRAL`
→ `NT` / `NB` / `NE` was a warm-neutral lightness ladder carrying text, edge and
background roles across RRG, Rotation, Bull/Bear and Momentum. It was load-bearing on
four screens with **no guard of its own**, and no test anywhere pinned it. What
survives in `rotation_view` is data — `QUAD_HUE` / `QUAD_CHROMA` and `TONE` — and note
**`TONE["flat"]` had to be given its own neutral first**, because it was built out of
the ladder and would have died with it.

⚠ **A neutral is SURFACE wherever it lives, and three of them survived the first
sweep by their ADDRESS rather than their nature.** `LEVEL_GROOVE`, `LEVEL_TRACK` and
`ALIGN_OFF` sat in `momentum_view` rather than `rotation_view`; measured in the
harness, the groove covered 566,000px of the Momentum page at 1.094:1 against the app
gradient — a warm near-black card directly under a navy control bar. The rule that
settles it: **chroma ≤ 0.01 at hue 90 is that ladder whatever file it sits in.** The
same test then caught `_ROW_RULE` / `_HEAD_RULE` on the Desk (hairlines *darker* than
the app's card, which read as smudges), `MB_FAINT` / `MB_PANEL_BG` / `MB_TILE_BG` on
the Macro Board, and two sites the greps had missed because they were spelled with
single quotes — the Desk's row hover washes and `shell.PANEL_SCROLL_CSS`, whose hexes
had been sampled off the console's gradient card.

Their colour ramps are deliberately NOT config-driven: both are data-driven cell maps
(the category excluded above, alongside the gauge face and the score/heat/P&L zone
maps), living in `webgui/pages/sector_heat.py` and `webgui/pages/rotation_view.py`.
`webgui/pages/oklch.py` holds the oklch→sRGB conversion both use — both supplied
designs were authored in oklch, and both sit at the dark end of the range where an
sRGB interpolation visibly bunches the low steps. ⚠ The heat ramp's flat step was
chosen to sit one hair above the OLD `#080808` ground; measured against the app navy
on 2026-09-20 it reads **1.025:1** (the strongest cell 1.24:1), so it still fades into
the page and was deliberately left un-re-anchored.

**There is now ONE quadrant palette** — `rotation_view.QUAD_HUE`/`QUAD_CHROMA`
(Leading 158 / Improving 232 blue / Weakening 80 olive / Lagging 22), imported by
`rrg_view` and `momentum_view` so the Rotation, RRG and Momentum screens cannot
drift. The old local set (`sentiment_rotation.quadrant_color`, Leading `#66bb6a`
/ Improving `#3fb6c7` cyan / Weakening `#ffd54f` / Lagging `#ef5350`) was
**deleted on 2026-08-17**: its two consumers were the Highcharts RRG scatter and
the Sector & Industry RRG column, and both went in those pages' rebuilds. This
closes the "two palettes" question that redesign opened. `pages/sentiment.py`'s own
`rrg_color`/`rrg_text_class` went in the same 2026-08-17 cleanup.

`config/flow_alerts.toml` is the single source of truth for the **options-flow alert
thresholds** (crossover `band`/`min_premium`/`cooldown_min`; UOA `k`/`vol_floor`/
`premium_floor`/`top_n`; **gamma_flip `enabled`/`band_pct`/`cooldown_min`/`symbols`** — the
dealer gamma-regime flip alert; the `enabled` server kill-switch), loaded by
`services/options_svc/flow_alerts.py:load_thresholds()` (defaults if the file is missing) —
edit + restart `options_svc` to tune. See the 2026-07-18 + 2026-07-22 "Last updated" entries.
Two later tables are re-read every minute and need **no restart**:
**`[sides]`** (`enabled`, `public`, `stream`, `stream_max_contracts`) switches the
bought / sold estimate on the contract-level alerts, and **`[followup]`** (`enabled`,
`opened_ratio`, `closed_ratio`, `keep_sessions`) the next-day open-interest reading.
Every switch in both is on only for a literal `true`, so a hand-typed `"true"` is OFF.
`stream_max_contracts` is clamped to 500 in code (`flow_sides_tick.STREAM_HARD_MAX`):
the stream's contract set travels to the proxy as one request line.

`config/sessions.toml` is the single source of truth for **market session windows +
the extended-hours activation date** (2026-08-02). All times are **CT** (ET and CT
shift together for DST, so the values are stable year-round). It holds
`[activation] extended_hours_from` (**2026-08-17** — every ETH branch is inert
before it, so a Cboe slip is a one-line edit), the three sessions
(`[sessions.gth|regular|curb]`), the named operating windows
(`[windows.scan|collection|session_flip|market_snapshot|…]`, each
optionally carrying its own `tz` and `end_exclusive` — no shipped window sets
either since the driver's `driver_entry` went, 2026-09-22),
`[alerts] fire_in_extended_hours`, and since 2026-11-19 **`[early_close]`** (`days`, a
LIST of half days, and `time`, 12:00 CT). The half days are listed, not derived like the
holidays: the NYSE's July rule turns on the weekday the 4th falls on. They reach callers
through `early_close_on(d)` / `session_close_on(d)`, which only the Market read, Traded
volume, the Opening Scalp and the site's generated clock use so far; `regular_close_on`,
`mins_to_close` and `session_at` still read 15:00 on a half day. After changing the list,
regenerate `deploy/site/assets/market-clock.js` (`python -m tools.generate_market_clock`).
Since 2026-12-01 it also holds **`[day_phases]`** (`from`, `overnight_start`,
`premarket_start`, `postmarket_end`): from `from` (2026-12-06, the overnight stock
session's first evening) the app header's market pill names the phase of the day
through `market_calendar.day_phase` (Overnight, Pre-market, Market open, Post-market,
Market closed). Pre-market ends at `[sessions.regular] start` and Post-market starts at
`session_close_on`, so a half day's post-market starts at its early close. An evening is
Overnight only when the next day trades. The three times are read together: a set out of
order around the regular session is the shipped values whole. It names the time and gates
nothing; `Session` (GTH, Curb) is still what gates collection and alerts. Since
2026-12-06 two more keys: **`show_next`** (default true) puts the next phase's start
after the pill's word (`market_calendar.next_day_phase`; `OVERNIGHT 20:00`, `ENDS 19:00`),
except where it is the same instant the header countdown counts to (the open, the
close), and **`weekday_after_h`** (default 12) is how many hours away a next time that
is not today must be before it carries its weekday (`OVERNIGHT SUN 20:00`). Loaded by
**`shared/market_calendar.py:load_config()`** (mtime-cached, mirroring
`flow_alerts.load_thresholds`; a malformed file degrades to built-in defaults for
bad **values and bad shapes** and never raises). **Edit + restart the affected
service.** One knob is load-bearing and easy to get wrong:
`[windows.session_flip].at` is held SEPARATE from `collection.start` so widening
GTH collection can't silently move the Gamma display flip. See the 2026-08-02 "Last updated" entry.

**`webgui/pages/fmt.py` is the shared numeric vocabulary** — `num` (strict: a real
reading or None, rejecting NaN AND bool, since `float(True)` is 1.0), `float_or`
(permissive: coerce with a fallback, NaN passes through), `clamp`,
`round_or_none`, `fixed`, `signed_pct`. ⚠ **`num` and `float_or` differ on
purpose and a test pins it**: use `num` for anything feeding a comparison, a
colour or a direction; use `float_or` when you have a sensible fallback and the
value is about to be formatted. `num` alone had SIX byte-identical copies before
2026-08-20. Options table helpers (`rescue_highlight`, `AT_RISK_STATES`) live in
`pages/options/rescue.py` beside `heat_border_class`.

**`webgui/pages/copy.py` is its sibling for shared SENTENCES** (2026-09-04) —
text more than one screen shows for one condition, where two screens wording it
differently is a defect rather than a style difference. It holds
`WAITING_OPTIONS` / `WAITING_SENTIMENT` / `WAITING_MARKET` and imports nothing
from `pages`, which is what makes it safe to import at any depth: `desk.py`
imports `pages.options.flow` and `pages.options.matrix`, so neither of those can
import `desk` back. ⚠ **These are the lines for a feed that has published
NOTHING** — never for one that is fine and has nothing to report. Every screen
drawing one keeps its own quiet-market line (`desk.EMPTY_*`,
`flow.status_text`'s empty branch), because a dead service and a still tape
rendering the same words is what the "never print a zero you did not read" rule
exists to prevent. `webgui/tests/test_shared_copy.py` reads the source of every
page module and fails on a reintroduced literal — the guard a per-page test
cannot be, and it caught a site the hand-written grep behind it had missed.

**The screen vocabulary is written from the READER's side (the 2026-09-04
pass).** A label names what the number is FOR, not which mechanism produced it;
an empty state says what is true rather than which service is cold; and an
action toast says what to expect rather than that a command was enqueued. Two
traps that pass turned up repeatedly and are worth assuming on any page not yet
audited: **a `Credit` column is wrong wherever the book holds debits** (a debit
is stored as a NEGATIVE credit — hit on the Paper Ledger, Captured Signals, Paper
Account and the EOD report), and **an `entry_*` field rendered under a bare
label reads as live** (`dte_at_entry` under "DTE" on a tracking page). Per-page
decisions and the deliberate divergences — `/desk` keeping `STRAT`/`QTY` for
width, `/options/paper` keeping plain `P&L` because its rows can be closed — are
in the eight `docs/plans/2026-09-04-*-copy-design.md` docs, each pinned by test.

**The version-gate poll idiom is `webgui/pages/view_watch.watch_view(view, on_change)`**
— seed the version, probe the cheap `{key}:ver` on a timer, repaint only when it
moves. It was written out longhand on 22 pages; 4 (the sentiment screens sharing
the canonical shape) were converted 2026-08-20, the rest have genuinely different
shapes. ⚠ It deliberately does NOT swallow repaint errors — only the
deleted-client case, via `ui_guard`. Anything else propagates so NiceGUI logs it.
⚠ An `async def` `on_change` works only because the tick RETURNS its result for
NiceGUI's timer to await; a wrapper that calls it and drops the coroutine
repaints nothing, silently.

**`shared/market_calendar.py` is the single source of truth for the NYSE calendar**
(holidays **derived algorithmically** — no yearly edit) **and session/window
predicates**. Ten duplicated holiday sets and fourteen hardcoded window constants
were consolidated onto it. **Do not add a new holiday literal or window constant
anywhere** — add it here, or to `config/sessions.toml`. The two `tools/` copies went on 2026-08-20 (their justifying comment named the
wrong module — market_calendar pulls in no heavy deps, measured). The last site
outside it, `claude-driver/config.py`, was deleted with that folder on 2026-09-19.
`shared/` is a namespace package, so
`from shared.market_calendar import ...` resolves once the repo root is on
`sys.path`; legacy app-dir callers (`options-scanner/scanner.py`,
`scanner_engine.py`, `gex_status.py`) carry the three-line bootstrap.

⚠ **The marketing site consumes that calendar too, and its artifact is generated AND
COMMITTED.** `tools/generate_market_clock.py` emits
`deploy/site/assets/market-clock.js` — the holiday list plus the regular session
bounds, converted CT→ET — so a static page can decide open/closed in the visitor's
browser. It is **committed**, against this repo's own "generated state is gitignored"
pattern, because it is source a fresh clone needs to serve a working site, and nothing
on the serving box ever rewrites it; a test compares the committed bytes to the
generator's output, and that test **legitimately goes red on 1 January**, since the file
covers only the year it was generated in and the next. ⚠ **Early closes (13:00 ET, ~3
afternoons a year) are NOT handled, and the gap is deliberate** — nothing in this repo
models a half day, and the fix must not be a second hand-maintained date list, which is
what the rule above forbids.
