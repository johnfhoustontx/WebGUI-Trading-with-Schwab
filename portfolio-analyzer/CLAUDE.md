# CLAUDE.md — portfolio-analyzer

Per-app guidance. Read the repo-root `CLAUDE.md` first for monorepo-wide rules
(paths/ports via `repo_paths.py`, proxy-owns-auth, secrets in `shared/`).

## Role

Single-user **desktop** portfolio / sector analyzer. On-demand: the user
launches it to break their holdings down by sector and compare each position's
performance against its sector, with live-streaming prices and P&L, plus a
Performance tab with live per-position grades and advisory suggestions. It is
**not** part of the automated startup chain and binds no cross-app port. It is a
*consumer* of `schwab-proxy` (like the scanner/sentiment/trade-analyzer apps).

## Entry point

`portfolio_analyzer.py` — a `customtkinter` GUI launched under
`if __name__ == '__main__'`. The repo root is added to `sys.path`; it imports
`PROXY_URL` / `PORTFOLIO_ANALYZER` from `repo_paths`.

```powershell
cd portfolio-analyzer && python portfolio_analyzer.py   # proxy must be up on :8100
```

## Proxy endpoints used

Every Schwab call funnels through `{PROXY_URL}` — this app owns **no**
OAuth/tokens (the proxy does). It relies on the proxy's `/accounts`,
`/positions`, `/transactions/{account_hash}`, `/pricehistory`, and the SSE
`/stream/quotes` endpoints. The three account routes need the proxy's shared
secret (`PROXY_SHARED_SECRET`); `src/data.py` attaches it, and with none
configured the proxy refuses them. There is no order route: the proxy only
READS the brokerage API. Add new Schwab access as a
method on the relevant client — never reintroduce direct `api.schwabapi.com`
access or a local token file.

> **Whole-account, not first-account.** Both `/positions` (proxy aggregates +
> merges every linked account, same-symbol rows folded into one) and the daily
> **transaction sync** (`sync.py` iterates `data.account_hashes()`) now span **all**
> linked Schwab accounts — fixed 2026-06-25, when a 2-account user was only seeing
> the first account's positions. The portfolio is therefore an aggregate book keyed
> by symbol. Keep new account-scoped Schwab access multi-account (loop
> `account_hashes()`), not `first_account_hash()`.
>
> **Since 2026-11-24 the service fetches per account** (`get_account_positions`)
> so the Holdings tab can show each account, and folds them itself with
> `shared.positions.merge_positions` (the proxy's own rule) for the symbol-keyed
> book. `grouping.py` splits an account into Shares / Options / Other and pairs
> option legs into vertical spreads. An account number never leaves Tier 2.

## Architecture (`src/`)

- **`data.py`** — `PortfolioData`, the proxy-backed data client (positions,
  accounts, transactions, daily price history, and the SSE quote-stream
  consumer `stream_quotes`). `account_hashes()` returns every linked account's
  hashValue (the multi-account analog of `first_account_hash()`).
- **`trade_store.py`** — persistent JSON trade store
  (`data/entries.json`): dedupe-by-`trade_id` merge, `last_sync` watermark.
  Pure logic + filesystem, no network.
- **`sync.py`** — incremental **daily auto-sync**: on the first launch each day
  it pulls new trades since `last_sync` from the proxy — **across every linked
  account** (`data.account_hashes()`) — and merges them in (dedupe by `trade_id`).
  The decision helpers are pure; `sync_trades` takes the data client by injection
  so it tests offline.
- **`live.py`** — pure live-update logic for streamed quotes (`apply_tick`,
  `stream_symbols`, `parse_sse_line`); no network/GUI imports so it unit-tests
  in isolation. The blocking SSE thread lives in `data.py`; the Tk refresh
  wiring lives in `portfolio_analyzer.py`.
- **`sectors.py`** / **`benchmark.py`** / **`portfolio.py`** — sector grouping,
  vs-sector / vs-benchmark relative strength, and `build_portfolio`. Sector
  classification + relative strength reuse
  `shared/analysis_lib/sector_analysis.py` — do not duplicate that logic here.
- **`execution.py` is NOT in this repo** (it was the source repo's
  order-execution stub and was never copied), and the proxy route it targeted
  was deleted 2026-10-03.
- **`evaluation.py`** — split-speed per-position scorecard: `compute_baseline`
  runs once at load on the worker; `evaluate_portfolio` runs per tick.
  Baselines/evaluation are **EQUITY-only by design** — options and other
  non-equity holdings get no baseline and land on a minimal REVIEW card.
- **`suggestions.py`** — advisory-only rules engine (never auto-trades);
  `Thresholds`-injected so rule boundaries stay tunable and testable.
- **`thresholds.py`** — tunable rule boundaries persisted to
  `data/eval_settings.json`.
- **`grouping.py`** — one account's positions into Shares / Options /
  Other, option legs paired into vertical spreads (credit or debit by strikes),
  and two spreads that are one trade combined into a butterfly, an iron
  condor or a one-right (put / call) condor, and a credit spread with its spare
  long leg into a 1x2 backspread, whose mark is signed (`combine_spreads`; `group_positions` reads the `[holdings] combine`
  switch itself so every caller groups alike).
- **`day_pl.py`** — an option leg's day P/L rebuilt from its market value,
  yesterday's close and the day's fills. ⚠ Schwab's `currentDayProfitLoss` is
  NOT trusted on an option leg (it was +$1,671 on a leg that moved +$180,
  2026-12-02); never feed it back in where this module's figure exists.
  ⚠ The quote's `closePrice` turns into TODAY's close some time after the
  close: after the close the service passes only the closes it read during
  the session (`services/portfolio_svc/prior_closes.py`).
- **`lots.py`** — an option contract's open lots, first in first out, from
  one account's fills; `None` unless they rebuild the position exactly.
  `grouping.pair_options` splits a leg two groups share by these lots (same
  day as the partner leg first); without them, by contract count. Lots are
  one account's: `shared.positions.merge_positions` drops them on a fold.
- **`view_model.py`** / **`entries.py`** — GUI-facing view model and trade-entry
  shaping.

## Tests

```powershell
cd portfolio-analyzer && python -m pytest tests
```

`tests/conftest.py` puts the app folder and repo root on `sys.path` so
`from src...` and `import repo_paths` resolve. The suite is pure — it does not
need the proxy running (network-bound code like the streaming thread
is exercised via injected fakes / pure helpers).
