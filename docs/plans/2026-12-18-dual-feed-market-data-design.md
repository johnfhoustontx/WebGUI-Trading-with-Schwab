# Two market-data feeds: Schwab and tastytrade, split by symbol — design

**Date:** 2026-12-18 · **Status:** design, not built · **Owner decision so far:** split by symbol, with failover both ways.

## Why

Schwab is the only market-data feed. Its weak points have all cost real sessions:

- **429 refusals** on the 5-minute marks (1,454 from 2026-11-15 to 2026-12-14), nearly all on
  the one-minute chain poll, which is most of the proxy's Schwab traffic.
- **Bad data**: on 2026-10-19 every contract came back with Greeks of `-999` and frozen quotes,
  and Dealer Positioning went flat.
- **One point of failure**: a lapsed Schwab sign-in or an outage stops every page and service.

The operator has a funded tastytrade account. tastytrade streams quotes, Greeks and open
interest over DXLink (dxFeed), with a refresh token that never expires. The operator chose to
**spread the load by symbol**: each symbol is served by one feed, and if a feed fails its
symbols move to the other.

## Goals

1. Fewer Schwab chain requests, so fewer 429s: every symbol tastytrade serves is about one
   Schwab `/chains` call a minute removed.
2. No single feed's failure stops the one-minute poll: a failed feed's symbols move to the
   other feed within a minute or two.
3. **Nothing downstream changes, with one exception.** `options_svc`, `market_svc`, the scanners
   and the pages keep calling the proxy's `/chains` and `/quotes` and keep receiving
   Schwab-shaped JSON. The exception is the feed column below (decision 3).

## Non-goals

- Orders. Every order stays on Schwab (`/orders/*`). The tastytrade grant gets the `read` scope only.
- Price history (`/pricehistory`). It stays on Schwab; DXLink caps `Candle` subscriptions at 100.
- Futures orders, and futures other than /ES and /NQ. (/ES and /NQ **gamma** is in scope: see
  "Futures gamma" below.)
- Folding /ES gamma into $SPX's as one combined S&P picture. It can be added on top later.
- Alternating feeds per request (rejected: see Approaches).

## Anti-goals (a failure even if it works)

- A symbol's readings **switching models minute to minute**. Schwab's Greeks and dxFeed's
  differ; a GEX history that zig-zags between them corrupts walls, flips and the flow alerts.
  A symbol changes feed only on a failure or a failback, and each change is logged.
- **Getting locked out of tastytrade.** Its docs say too many failed sign-ins block the IP for
  about 8 hours. An auth failure must never be retried in a tight loop.
- tastytrade credentials in git, in a log line, in a cache view or on Tier 1.
- Overrunning a DXLink cap. Going over "fails rather than throttles", so the proxy counts its
  own subscriptions and never sends one past the cap.

## Constraints (from the repo and the vendors)

- The proxy (`schwab-proxy/`, :8100) is the only place either feed is called. Every service
  reads through it, and it already has a store (`market_store.py`, `config/marketdata.toml`)
  and a 5-per-second Schwab limiter (`rate_gate.py`).
- What consumers read in a chain (counted across the code): `callExpDateMap` /
  `putExpDateMap` (keyed `YYYY-MM-DD:<dte>` → strike string → `[contract]`), and per contract
  `symbol`, `description`, `bid`, `ask`, `last`, `mark`, `delta`, `gamma`, `theta`, `vega`,
  `rho`, `volatility` (percent), `openInterest`, `totalVolume`, `closePrice`, `netChange`,
  `strikePrice`, `daysToExpiration`, `expirationDate`, `expirationType`, `inTheMoney`,
  `theoreticalOptionValue`; at the top `symbol`, `status`, `underlyingPrice`, `underlying`,
  `numberOfContracts`, `interestRate`. A tastytrade-built chain must carry all of them with the
  same meaning and units.
- tastytrade (verified on developer.tastytrade.com, 2026-12-17/18):
  - Personal OAuth app → "Create Grant" gives a refresh token that does not expire and is not
    rotated. `POST https://api.tastyworks.com/oauth/token` with `grant_type`, `refresh_token`,
    `client_secret` returns a 15-minute access token. Every request needs a
    `User-Agent: product/version` header.
  - `GET /api-quote-tokens` returns a 24-hour quote token and the `dxlink-url`.
  - DXLink: `SETUP` → `AUTH` → `CHANNEL_REQUEST` (FEED) → `FEED_SETUP` (COMPACT) →
    `FEED_SUBSCRIPTION` add/remove; `KEEPALIVE` about every 30 s (server times out at 60 s).
  - Event types Quote, Trade, Summary (with `openInterest`), Greeks (volatility, delta, gamma,
    theta, rho, vega). Options are implied, not shown in the docs: **unverified until the
    first live connection**.
  - Caps: 5 sessions per set of credentials, 25,000 subscriptions per session, 10,000
    subscription changes a minute. REST limits are unpublished; 429s carry no headers.
  - The option chain's structure comes from REST (`GET /option-chains/{symbol}/nested`), with
    a `streamer-symbol` per contract. Prices come only from the stream.
- Credentials live in the stack's `.env` (gitignored): `TASTY_CLIENT_ID`,
  `TASTY_CLIENT_SECRET`, `TASTY_REFRESH_TOKEN`. Never `.env.live`.
- Repo rules that bind this build: configurable by default (a new `config/feeds.toml`, every
  key in `webgui/config_schema.py`); a swallowed exception calls `_degrade.degraded`; tests
  never reach the network (a fake DXLink server under `allow_network` only if it is local);
  a new dependency goes in `requirements.lock` by hand; the manuals and `page_help.py` change
  in the same commit as a user-visible change.

## Approaches

| | Approach | Trade-off | Verdict |
|---|---|---|---|
| A | **Split by symbol**: each symbol has one owning feed for the session; the proxy builds a Schwab-shaped chain from the stream for tastytrade's symbols | Removes the most Schwab calls; the biggest build (a strike-window manager on DXLink) | **Chosen by the operator** |
| B | Split by kind of data: tastytrade streams quotes, Schwab keeps all chains | Small build, but chains are where the 429s are | Not chosen; its quote stream becomes rollout phase 1 |
| C | Alternate per request | No per-request chain exists on tastytrade, and a symbol's Greeks would flip models every minute | Rejected |

## The design

### Parts (all inside the proxy process; no new port or service)

1. **`tasty_auth.py`**: refresh token → 15-minute access token (renewed at about 10 minutes),
   and the 24-hour quote token (renewed at about 20 hours, and on any DXLink `UNAUTHORIZED`).
   An auth failure backs off exponentially from 1 minute up to `[tasty] auth_backoff_max_min`
   (60), and after `auth_failures_alarm` (3) in a row the feed is marked down with the reason.
2. **`dxlink_feed.py`**: up to `[tasty] sessions` DXLink WebSocket sessions (default 2, at most
   5) in a background asyncio thread. It holds the latest Quote, Trade, Summary and Greeks per
   streamer symbol in memory with the time each arrived, and counts subscriptions per session.
   It refuses any subscription that would pass `max_subscriptions_per_session` (default
   20,000, under the 25,000 cap) and logs it.
3. **`chain_subscriptions.py`**: for each symbol tastytrade owns, fetches the nested chain once
   a session (and again when it lists a new expiry), and subscribes Quote, Trade, Summary and
   Greeks for **every strike** of every expiry from today to `[window] days` (7). This matches
   the collector's own request (`gex_collector._fetch`: `contractType=ALL`, no `strikeCount`,
   today → +7 days, so Schwab returns every strike). *My call:* the full strike range, not a
   band around spot, so a tastytrade symbol's GEX, walls, flip, premium and flow totals are
   computed over the same strikes as today. The cost is subscriptions: the budget is set by
   measurement in rollout step 0, and the `[assign]` list shrinks to fit two sessions if it
   must. No re-centring is needed; only new expiries are added and expired ones removed.
4. **`tasty_chain.py`**: pure function, live state + request parameters → Schwab-shaped chain
   JSON, with the field mapping in a table and tests against a recorded Schwab chain. `mark` is
   `shared.quotes.mid`; `volatility` is in percent like Schwab's; a contract with no Greeks
   event yet is left out, never filled with zeros. The answer carries `"feed": "tastytrade"`
   at the top level and an `X-Feed` header.
5. **`feed_router.py`**: decides who answers each `/chains` and `/quotes` request.
   - **Owner**: from `config/feeds.toml [assign]`. Proposed start: tastytrade owns the
     `broad`, `sectors` and `megacaps` lists; Schwab keeps `base` ($SPX, $VIX, SPY, QQQ, $NDX),
     which carry the gamma-flip alert and the longest histories. *My call:* a symbol in no
     `[assign]` list (a watchlist-only name from `Top 20.xlsx`, anything a scan asks for) is
     Schwab's. Those already run on the 3-minute tail and the stored-chain carry, and adding
     them to tastytrade mid-session would make the subscription budget unpredictable.
   - **Answer from the owner** when it is healthy and the request fits inside what it holds
     (tastytrade: inside the subscribed window). A request wider than tastytrade's window (a
     45-day scan, the Strategy Finder, the 10-day term structure) goes to Schwab, as today.
   - **`/quotes`** stays on Schwab while it is healthy: it is one batched call for many
     symbols, so moving symbols saves almost nothing. tastytrade answers quotes only in a
     failover (it streams Quote and Trade for each owned underlying anyway).
   - A `maxAge=0` request (a paper fill, a Rescue apply) for a tastytrade symbol is answered
     from the stream when every contract it returns is fresher than `[tasty] fresh_sec` (5);
     otherwise it goes to Schwab.

### Which feed produced a stored row (decision 3, 2026-12-18)

The cutover to tastytrade, and every failover, changes the Greeks model under a symbol. So the
two stores the studies lean on record the feed:

- `gex_history.db`: a nullable `feed` column on the minute rows, `"schwab"` or
  `"tastytrade"`. The collector takes it from the chain's top-level `feed` key (absent means
  Schwab). Existing rows stay NULL, which means Schwab.
- `alert_log.db`: the same column on each alert, from the chain the alert fired on.
- A helper beside `gex_history_db.fetched_only_clause` (e.g. `feed_clause(feed)`) lets a
  study keep one model's rows. No study is changed by this build; the column only makes
  filtering possible later.
- The Gamma Archive, `scalp.db` and the calibration stores do not get the column in this build.

### Public site (decision 2, 2026-12-18)

The operator decided that tastytrade-sourced data may appear on `live.neuralstrike.co`, the
same as Schwab-sourced data. No per-view source tagging or public filtering is built.

### Futures gamma: /ES and /NQ (decision 10, 2026-12-18: approach A)

**Why:** the operator reads it both overnight, for the Sunday Globex report and before the cash
open, and during the day beside $SPX. Schwab serves no futures option chains, so these two
symbols are **tastytrade-only**: no Schwab fallback, and a tastytrade outage leaves them empty
(said on the page, never filled with stale data).

**Approach A, chosen:** /ES and /NQ become two more symbols in the existing gamma system,
not a separate module. Rejected: a separate futures panel with its own gamma math (a second
copy of the math, no history or heatmap); folding /ES into $SPX (an analysis for later).

- **Proxy.** `/chains?symbol=/ES` (and `/NQ`) is always answered by tastytrade, from its
  futures option chain (`GET /futures-option-chains/ES/nested`, streamer symbols like
  `./ES…`), in Schwab's shape. The chain holds **only options whose underlying is the
  front-month future**, picked by the roll rule the Macro Board already uses
  (`shared/futures.py`, `config/symbols.toml [futures] roll_days_before_expiry`), so the
  chain has one underlying, as the gamma math expects. `underlyingPrice` is that future's
  live price from the stream. The same 7-day, every-strike window as the equity symbols.
- **Contract multiplier.** `gamma_tool.py` writes 100 into about a dozen formulas (GEX,
  charm, DEX, vanna, drift). *My call:* each formula reads the contract's own `multiplier`
  field, which Schwab's chain already carries as 100, with 100 as the default when absent.
  The tastytrade chain sets 50 for /ES and 20 for /NQ, taken from tastytrade's instrument
  data, never a table in code. A test pins that a Schwab chain's numbers do not change.
- **Collection hours.** /ES and /NQ are polled every minute through the CME Globex week:
  Sunday 17:00 CT to Friday 16:00 CT, skipping the daily 16:00–17:00 CT halt and CME
  holidays. A new `[windows.futures_collection]` in `config/sessions.toml` holds those
  times; the equity symbols keep `[windows.collection]` unchanged. A chain built from the
  stream costs no Schwab call, so the overnight poll adds no load to Schwab.
- **Session date.** *My call:* a minute after 17:00 CT belongs to the **next** trading day,
  the CME convention, so Sunday night's minutes are Monday's session. That is the date
  `gex_history.db` stores and the archive and the five-session retention count by; the
  builder makes sure the nightly archive does not cut a futures session at the cash close.
- **Storage.** Rows go into `gex_history.db` under `/ES` and `/NQ` with `feed =
  "tastytrade"`, so Dealer Positioning, the heatmap, walls, flip and the Gamma Archive carry
  them with no new view. The overnight poll adds about 1,380 minutes a day for two symbols:
  the builder measures the size in shadow and says so before turning it on.
- **Pages and reports.** /ES and /NQ join the Dealer Positioning symbol list. The Sunday
  Globex report and the weekday reports' collector read their walls, flip and net GEX from
  the stored rows. Whether they appear on the public Gamma page follows decision 2 (yes) and
  that page's own symbol list.
- **Not in this build:** flow alerts, net premium and the Opening Scalp for /ES and /NQ.
  Overnight futures-option volume is thin, and those detectors were measured on equity
  options only.
- **Rollout:** after step 3 (equity symbols on tastytrade), and only if step 0 showed Greeks
  and Summary (open interest) arriving for a futures option on the operator's token.

#### After step 0 (2026-12-18): room, the Desk, and the switch

Step 0 showed Greeks, Quote, Summary and Trade arriving for an /ES option, so Part 2 goes
ahead. It also showed the stream has no room for every-strike futures chains: the five
connections were already split 3 for `[assign]` (about 55,000 needed) and 2 for the standby
(about 32,000), and an /ES or /NQ chain over 7 days at every strike is likely 40,000 or more
on its own.

- **Strike band (operator, decision 15).** A futures chain holds every strike within
  `[futures] band_pct` (5) of the future's price, over the same 7 days. *My call:* the band
  is re-centred at the daily contract-list refresh and whenever the future has moved more
  than `[futures] recentre_pct` (2) from the band's centre; strikes that leave the band are
  unsubscribed. Far strikes carry almost no gamma, so walls, flip and net GEX barely move;
  the page says the chain is banded.
- **Cap raised (operator, decision 16).** `[tasty] max_subscriptions_per_session` 20,000 →
  24,000, under tastytrade's 25,000. Five connections then hold 120,000. *My call:* futures
  subscribe on the `[assign]` connections (3 x 24,000 = 72,000 for about 55,000 plus the
  futures); the standby keeps 2 x 24,000 = 48,000 for about 32,000. The first build task
  extends `tools/tasty_check.py` to count /ES and /NQ inside the band, and the operator
  runs it before anything is switched on. A futures chain that does not fit is not
  subscribed at all (logged), never half.
- **Cadence (operator, decision 19).** Every minute from 07:00 to 16:00 CT (which covers the
  cash session, so /ES and /NQ line up minute for minute with `$SPX` and `$NDX`), and every
  5 minutes from 17:00 CT to 07:00 CT the next trading day. `[futures] day_interval_min` (1),
  `night_interval_min` (5) and `night_end` ("07:00"); the Globex bounds stay in
  `config/sessions.toml [windows.futures_collection]`. The band is plus or minus 5% of the
  future's price (operator: "adequate"). A 5-minute minute is stamped at its own minute, so
  the heatmap shows the gap rather than repeating a reading.
- **The switch (my call).** `config/feeds.toml [futures] gamma` = `off` / `collect` /
  `show`, ships `off`. `collect` builds and stores the rows (rollout step 5); `show` also
  puts them on the pages. Futures need the tastytrade runtime running, so `mode` must be
  `shadow` or `on`; they do not depend on the equity symbols being moved.
- **The symbol name (my call).** Stored and shown as `/ES` and `/NQ`, as the Macro Board
  writes them. The ticker allow-list (`shared.symbols.SYMBOL_RE`) refuses a slash, and it
  is not widened: `[futures] gamma_symbols = ["/ES", "/NQ"]` is an exact allow-list that
  `clean_symbol` also accepts, so no other slashed string reaches a Redis key.
- **Dealer Positioning (operator).** /ES and /NQ join its symbol list while the switch is
  `show`.
- **The Desk (operator, decision 17).** The dealer panel's four rows become six, each index
  beside its ETF and its future: `$SPX`, SPY, /ES, then `$NDX`, QQQ, /NQ. The list moves
  from `desk.py`'s `DESK_SYMBOLS` to `config/news.toml [desk] dealer_symbols` (the standing
  config rule). A futures row appears only while the switch is `show` and the matrix
  carries it; the matrix builder publishes the futures rows through the Globex week, so
  overnight they are the panel's live rows while the equity rows hold the last close.

### Failover, both ways

| Feed | Counts as down when | What moves |
|---|---|---|
| Schwab | `[health] schwab_fail_streak` (5) chain requests in a row fail with a timeout or 5xx (**a 429 is not a failure**: it is retried as today; a token that cannot be refreshed lands here, as every call then answers 500); or `[health] bad_greeks_chains` (2) chains in a row of a `[failover] to_tasty` symbol arrive with `-999` gamma on more than `[health] bad_greeks_pct` (50%) of contracts (final review F3: other symbols never count) | **Cold standby** (decision 4, 2026-12-18): only now is every Schwab symbol in `[failover] to_tasty` (default: all `base` symbols) subscribed on tastytrade, in the sessions held in reserve. Until a symbol's chain has received its first Greeks and Summary events it has no answer: those poll minutes are lost, as they are today in a Schwab outage, and the store's rule that an entry is never served past its limit because Schwab failed is **kept**. Then the router switches it. |
| tastytrade | Auth or quote token fails (after the backoff above); or every session is disconnected past `[health] tasty_grace_sec` (60); or, in a session, no event for an owned symbol for `[health] tasty_stale_sec` (30) | Its symbols go back to Schwab, which is today's load and today's rate. Nothing new is needed. |

- **Headroom is reserved**: normal running uses at most `[tasty] sessions` sessions and the
  rest of the 5 are free for a Schwab failover. Step 0 counted the contracts on 2026-12-18
  (7-day window, 4 subscriptions a contract): `[assign]` needs about 55,000 and the five
  `base` symbols about 50,000, `$NDX` alone about 18,000. So `[tasty] sessions` is 3
  (60,000 for `[assign]`, 40,000 for the standby) and `$NDX` is off `[failover] to_tasty`
  (the operator chose that over raising the per-session cap to 24,000). `$SPX` is built from
  the SPX and SPXW roots only (`[roots]`): tastytrade also lists SPXO, which Schwab's `$SPX`
  chain does not carry.
- **Failback** (my call, configurable): once the failed feed has been healthy for
  `[failover] failback_after_min` (15) minutes, its symbols move back, one at a time, on a
  minute boundary. A symbol may switch at most `max_switches_per_session` (2) times a session;
  past that it stays where it is until the next session.
- **Every switch is recorded**: a WARNING line with symbol, from, to and reason; a push
  notification through the existing notify path; and a `feeds` block on the proxy's
  `/health` (each feed's state and reason, the owner of each symbol, subscriptions used per
  session). The Status page shows that block.

### Modes (`config/feeds.toml mode`, read per request, like `marketdata.toml`)

- `off`: Schwab answers everything; nothing connects to tastytrade. **Ships off.**
- `shadow`: tastytrade connects and subscribes its symbols; Schwab still answers every
  request. For each tastytrade symbol the proxy builds its chain and compares it with
  Schwab's: contracts present in both, and the gaps in bid, ask, mark, delta, gamma, IV and
  open interest, kept as per-symbol counts on `/health`. No switch happens.
- `on`: the router above.

### Rollout

0. **Credentials check**: a small tool (`tools/tasty_check.py`) that gets an access token and a
   quote token, opens one DXLink session, subscribes SPY and one SPY option, and prints which
   event types arrive. It **proves the unverified points**: options Greeks and Summary on a
   real token, and the symbol spellings for $SPX/SPXW and $NDX/NDXP.
1. `shadow` with one or two `sectors` symbols for a session. Read the comparison.
2. `shadow` with all proposed tastytrade symbols for a session; measure subscriptions used.
3. `on` for the tastytrade symbols. Compare the next sessions' Schwab `/chains` count and 429s
   with the week before.
4. A failover drill outside market hours each way (block Schwab; kill the DXLink sessions),
   then one during a quiet session.
5. /ES and /NQ in `shadow` (built and stored, not shown) for one Globex week. Check the
   chains against a futures-option chain in a trading platform, and measure the store's growth.
6. /ES and /NQ on: Dealer Positioning, then the Globex and weekday reports.

### Success

- Schwab `/chains` calls a day fall by about the tastytrade symbols' share, and the 429 count falls with them.
- In both drills, every moved symbol is answered again **within 3 minutes** of its feed being
  declared down (cold standby), and no symbol is lost for longer.
- The shadow comparison stays inside agreed bands (to be set from rollout step 1's numbers).

## Left to the builder

- The threading model inside the proxy (one asyncio thread for DXLink beside FastAPI's threads)
  and the lock around the live state.
- The WebSocket library: prefer the one schwab-py already pulls in, and pin it in the lock.
- File and class names beyond the ones above, and the exact comparison metrics in `shadow`.
- How the collector's carry logic (`tail_interval_min`, `carried_age_sec`) treats a
  tastytrade answer: it is always live, so it should never be marked as carried.

## Decisions

| # | Question | Decided by | Answer |
|---|---|---|---|
| 1 | Split how? | Operator | By symbol, with failover both ways |
| 2 | May tastytrade data reach the public site? | Operator | Yes |
| 3 | Mark the feed on stored rows? | Operator | Yes: `gex_history.db` and `alert_log.db` |
| 4 | Standby for the Schwab symbols? | Operator | Cold; back within 3 minutes |
| 5 | Strike range on tastytrade | Claude | Every strike, 7 days, to match the collector |
| 6 | Owner of a symbol on no list | Claude | Schwab |
| 7 | `/quotes` in normal running | Claude | Schwab; tastytrade only in a failover |
| 8 | Failback | Claude | After 15 healthy minutes, at most 2 switches a symbol a session |
| 9 | tastytrade grant scope | Claude | `read` only |
| 10 | /ES and /NQ gamma | Operator | In scope; approach A (two more symbols in the existing gamma system), overnight and day |
| 11 | Futures contract multiplier | Claude | Read from each contract's `multiplier` field; 100 when absent |
| 12 | Which futures options | Claude | Only those on the front-month future, by the Macro Board's roll rule |
| 13 | Futures session date | Claude | After 17:00 CT counts as the next trading day |
| 14 | Futures flow alerts, net premium, scalp | Claude | Not in this build |
| 15 | Futures strike range | Operator | A band, `[futures] band_pct` (5) around the future's price, 7 days |
| 16 | Room for the futures | Operator | Raise `max_subscriptions_per_session` to 24,000; futures on the `[assign]` connections |
| 17 | Where futures gamma shows | Operator | Dealer Positioning and the Desk's dealer panel (six rows) |
| 18 | Futures switch | Claude | `[futures] gamma` off / collect / show, ships off |
| 19 | Futures cadence | Operator | 1 minute 07:00-16:00 CT; 5 minutes 17:00-07:00 CT |
