# Trade ideas checked against the market — design

2026-12-19. The operator asked for the trade idea's selection to take in four
things it ignores today: the market's sentiment, trend, momentum and regime; the
Opportunity Board; dealer positioning; and flow alerts. They chose **vetoes**
(an input may stop a trade from posting, not only reorder) and **shadow first**
(the hourly post is unchanged; a second picker with the vetoes books its choices
in the Paper Ledger until the comparison convinces them).

## Why

The hourly idea (`trade_idea.candidates` → `pick_within_risk`) reads only the
scanner's rows: grade, score, earnings, expiry, bounded loss, the $1,500 cap,
variety. The scanner's own market checks reach only part of what it emits:

| Check | Reaches |
|---|---|
| Sentiment + trend regime (`regime_filter.filter_signals`, both votes must agree) | credit spreads only (`signals_0dte` / `signals_swing`, not IC, not `mode == "DIRECTIONAL"`) |
| Dealer-gamma gate (`scanner_engine.apply_gex_gate`) | index credit trades only |
| GEX / DEX wall proximity | 8 of 100 points of the credit score |
| Opportunity Board, flow alerts | nothing |

But the posted ideas are almost all debit trades. In the 2026-12-17 prod backup
(`trades.db`, `source = 'trade_idea'`, 2026-10-21 to 2026-12-17) **291 of 339
were put debit spreads**, 16 call debit spreads, 13 long puts, the rest condors
and butterflies. None of them passed any check against the market.

## What was measured before designing (exploratory, not a result)

Closed `trade_idea` + `idea_shadow` rows in that backup, R = realized P&L over
`max_loss_total`, joined to the PRIOR session's five-state reading
(`market_state.db committed_state`) and the stock's prior-session momentum
percentile (`momentum.db`, level `stock`):

| Idea direction | Prior-day market state | n | days | mean R | win |
|---|---|---|---|---|---|
| bearish | bearish | 19 | 1 | +0.33 | 89% |
| bearish | lack of bullishness | 96 | 8 | +0.20 | 71% |
| bearish | neutral | 188 | 20 | +0.17 | 69% |
| bearish | **lack of bearishness** | 164 | 12 | **−0.00** | 63% |
| bullish | any | 16 | ~10 | −0.4 to −0.6 | 0–27% |

- Bearish ideas the day after a "lack of bearishness" (resilient tape) reading
  broke even while the rest made +0.17 to +0.20 R. That is the state the
  validated classifier is best at (its edge sits in the two middle states,
  `five-state-validation-result`), and it is the kind of contradiction a veto
  would remove. **12 days is thin**: this justifies building the shadow, not
  switching anything.
- Bearish ideas on the stock's LOW momentum third made +0.15 R, the middle third
  +0.06; too few high-momentum rows to read.
- Days, not trades, are the independent unit (`score-calibration-result`): every
  number above must be re-read day-clustered in the replay below.

## Goals, non-goals, anti-goals

- **Goal:** for every hourly slot, know which of the four layers would have
  vetoed the posted trade and what the best un-vetoed trade was, and book that
  alternative so the two can be compared on real outcomes.
- **Goal:** each layer measured ON ITS OWN, so a layer that does nothing can be
  removed without guessing.
- **Non-goal:** changing the Scanner, the paper Account, the Ledger's rules, the
  calibration capture, or the hourly post. Nothing posts differently until the
  operator switches it.
- **Non-goal:** a new score. The layers veto and break ties; they never add
  points to `composite_score`.
- **Anti-goal:** a missing reading that blocks trades. Before the open, a stale
  bridge, a futures row, an empty board — absence skips the layer, never vetoes.
- **Anti-goal:** HIRO alerts in any decision (unvalidated, out of rankings by the
  owner's decision, `hiro-alert-shipped`).
- **Anti-goal:** model-written reasons. The "why now" facts are code-stated.

## Approaches considered

- **A. Vetoes inside the scanner** — one filtered list for Scanner, Account and
  ideas. Rejected: it changes the Account's trading and the captured calibration
  data, so those books stop being comparable with their history.
- **B. Vetoes in the idea picker only (chosen)** — a pure module next to
  `trade_idea.py`; only the ideas see it.
- Rollout: **shadow first (chosen)** over a straight switch, so the comparison
  runs on live trades before any post changes.

## The design

### `services/options_svc/idea_context.py` (new, pure)

No bus, no clock, no Schwab, imports nothing from `compute`. One entry:

```
verdict(idea, ctx, cfg) -> {
    "vetoes":  [{"layer": "backdrop", "rule": "regime_opposes", "text": "..."}],
    "tilts":   {"board_flow": +1, "flow_alerts": 0, ...},
    "facts":   ["Market: Neutral, composite 5.8", "Board: flow Buy", ...],
    "layers":  {"backdrop": "pass"|"veto"|"absent", "board": ..., "dealer": ..., "flow": ...},
}
```

`ctx` is a plain dict the handler assembles once per run from cache views (below);
the module only reads it. `idea["bias"]` (bullish / bearish / neutral, already on
every normalized idea) is the direction every rule compares against.

### The four layers

Each rule has an on/off switch and its thresholds in config (`[idea_context]`,
below). A neutral idea (IC, butterfly, condor, straddle) is never vetoed by a
direction rule; only the dealer layer speaks to it.

**1. Market backdrop (sentiment, trend, momentum, regime)**
- *Veto `regime_opposes`*: the scanner's own per-symbol regime verdict blocks
  the idea's side — a bearish idea where the regime blocks CCS (bullish tape),
  a bullish idea where it blocks PCS. Source: the `sentiment_regime` the scan
  computes (`run_full_scan`, `results["sentiment_regime"]`, per-symbol
  `allow_ccs` / `allow_pcs`), so the idea and the credit spreads are judged by
  the SAME rule at the same moment. ⚠ It is NOT in `cache:options:scan` today:
  the publish cuts the result to the `ScanResult` contract fields
  (`handlers.py` `_SCAN_DEFAULTS`). *Our call:* add it as one OPTIONAL field to
  `ScanResult` and `_SCAN_DEFAULTS`. A verdict with `active: False` (stale or
  missing bridge, `regime_filter.py:137`) is recorded `absent`, never `pass`.
- *Veto `state_leans_against`*: the five-state reading is the lean opposite
  the idea — `lack_of_bearishness` vetoes a bearish idea, `lack_of_bullishness`
  a bullish one. This is the rule the exploratory table points at. *Our call:*
  the veto reads the PRIOR session's committed state (`market_state.db`
  `committed_state`, the last date before today), because that is what the
  evidence measured; the current intraday state is recorded beside it as a
  fact, so the two can be compared later, but vetoes nothing.
- *Tilt*: stock momentum percentile (`cache:sentiment:momentum`, level stock)
  agreeing with the direction (low third for bearish, high third for bullish);
  the stock's sector leading/lagging in `cache:sentiment:rotation`.
- *Regime*: in the Stressed or Whipsaw regime (`cache:sentiment:regime`, its
  `committed_label` — keys `crisis` / `choppy` — never `label`, which has
  disagreed with the committed regime before), veto a premium-selling idea
  (position vega < 0, the same sign test as `vol_gate`).

**1b. Broad market (added 2026-12-19 at the operator's request)**
- *Veto `broad_market_opposes`*: the Desk's Market read (`cache:market:read`,
  seven rows, each `tailwind` / `headwind` / `neutral` / `none` for stocks, with
  a `tally`) is strongly against the idea: at least `broad_against_min` (4) rows
  against its direction and at most 1 for it. `none` rows count for neither;
  fewer than `broad_min_rows` (4) readable rows = `absent`. A view from another
  day is `absent`.
- *Veto `breadth_opposes`*: the PRIOR session's NYSE up-volume share
  (`shared/data/breadth.db`, series `nyse_up_share`) above `breadth_strong`
  (0.60) vetoes a bearish idea, below `breadth_weak` (0.40) a bullish one.
  Exploratory support: bearish ideas after a >60% up-volume day made −0.05 R,
  51% win (115 trades, 10 days), against +0.25 R / +0.13 R after middling and
  weak days.
- ⚠ The whole sample (2026-10-21 to 12-17) is one mostly falling market: SPY sat
  below its 20-day average on 36 of the 41 entry days. A broad-market rule is
  judged here on one regime only; the replay must say so in its write-up.

**1c. Sector performance (added 2026-12-19 at the operator's request)**
- The stock's sector: `shared.sectors.sector_of`; an `INDEX` or unmapped symbol
  is `absent`. Readings: the sector's day move and its industries
  (`cache:sentiment:sectors`), its rotation quadrant (`cache:sentiment:rotation`)
  and its sector-level momentum percentile (`cache:sentiment:momentum`).
  ⚠ The Sector & Industry page and Sector Rotation can disagree (different
  quantities on different scales, CLAUDE.md); each is recorded as its own
  reading, never merged into one verdict.
- Exploratory: the intuitive rule ran BACKWARDS on the backup. Bearish ideas in
  a sector LAGGING SPY over 5 days made +0.06 R (161 trades, 37 days) against
  +0.16 R in a LEADING sector (110, 30); after a sector's down day +0.06 R
  against +0.17 R after an up day. A "sector must agree" veto would have removed
  the better trades.
- **The sector is RECORDED ONLY (the operator's decision, 2026-12-19).** The
  readings are recorded on every candidate as tilts; the veto rule
  `sector_opposes` is built, evaluated and recorded, but ships OFF, until the
  replay says which way the sector actually cuts. Turning it on is a later,
  separate decision.

**2. Stock from the Opportunity Board (`cache:options:matrix`, the symbol's row)**
- A row whose `gex_regime` is `"na"` is a degraded row (`matrix.py:479-510`):
  its `trend_state: "flat"` and `signal: "neutral"` are placeholders, so the
  WHOLE row is `absent` for layers 2 and 3.
- *Veto `board_trend_opposes`*: `trend_state` is `strong_down` for a bullish
  idea, `strong_up` for a bearish one.
- *Tilt*: the row's `signal` (buy / sell) agrees with the direction.
- Hotness is NOT used: it counts the scanner's own signals, which would reward
  the scanner twice.

**3. Dealer positioning (the same row: `gex_regime`, `flip`, `call_wall`, `put_wall`)**
- *Veto `short_premium_below_flip`*: a premium-selling idea on a symbol below
  its gamma flip (the dealer playbook's cascade side; the scanner's index gate
  already does this for index credit trades).
- *Tilt*: below the flip favours long-premium structures (long options,
  straddles, strangles, backspreads); above it favours range structures
  (butterflies, condors). Measured support is the range effect only
  (`gamma-regime-predicts-afternoon-scalp-range`), so this is a tilt, not a veto.
- *Fact, flagged*: a bullish idea whose breakeven sits above the call wall, or a
  bearish one below the put wall.

**4. Flow alerts (this symbol, the last `flow_window_min`)**
- *Source, our call:* `alert_log.db` (every alert, written once when it fires),
  not `cache:options:flow_alerts`, which is a 300-alert rolling list across all
  symbols and can drop a symbol's last hour on a busy day — reading "no alerts"
  where there were some. The handler opens the store read-only.
- An alert counts as directional only when it says which way:
  - `crossover`: `calls_over` is bullish, `puts_over` bearish.
  - `uoa` / `big_delta` carry only `side` (call / put); the bought/sold estimate
    lives in `cache:options:flow_sides`, joined on the contract (`osi`). The
    POLL estimate alone is used (the poll and stream figures are never blended,
    CLAUDE.md), and the alert is directional only when bought or sold is a
    majority of the contract's volume: bought call or sold put = bullish, sold
    call or bought put = bearish. Mostly unlabelled = no reading.
- *Veto `flow_opposes`*: at least `flow_veto_min` directional alerts against the
  idea and none for it.
- *Tilt*: directional alerts for the idea.
- `hiro_*` and any alert stamped `quiet` are ignored.

### The order

The shadow picker runs the hourly's own pipeline on the same scan, then:

1. drop vetoed candidates;
2. `pick_within_risk` over what is left, with `pick`'s own order unchanged
   (symbol not posted today, then score, then grade, then variety — the
   operator's order of 2026-10-14).

**The tilts are RECORDED ONLY (the operator's decision, 2026-12-19).** They are
computed on every candidate and stored with its verdict, but they do not reorder
in this shadow: if they did, the vetted pick would differ from the hourly's even
in slots where nothing was vetoed, and the comparison could no longer tell what
the vetoes did from what the new order did. So the vetted pick differs from the
hourly's only when a veto removed the hourly's trade. The tilts' effect is read
from the store; letting them reorder is a later, separately measured step.

A slot where every candidate is vetoed books nothing and says so.

### The shadow: `services/options_svc/idea_vetted.py` + a handler

- Runs **at each hourly slot**, right after `run_trade_idea`, off the same scan
  and the posted state as it was BEFORE this slot's post (`run_trade_idea` adds
  its pick to `result["posted"]` after sending, `handlers.py:3104`; reading
  that list would exclude the hourly's pick and make every slot differ).
- Compares against the hourly's PICK whether or not its send succeeded. The
  vetted pool is a subset of the hourly's (same candidates, same cap), so a slot
  where the hourly had no pick cannot have a vetted pick.
- Keeps its OWN posted-today state (like `idea_shadow.record_pick`): a trade it
  booked today is never booked again, since `idea_ledger.book` only dedupes on
  idea id + post time and a repeatedly vetoed hourly would otherwise re-book the
  same alternative every hour.
- Records, for every slot: the hourly's pick, its verdict (every layer, even the
  ones that passed), the vetted pick and its verdict, and per-layer veto counts
  over all candidates.
- **Books into the Paper Ledger only when its pick differs from the hourly's**
  (the same trade twice measures nothing). New source `idea_vetted`, which joins
  `idea_ledger.SELF_MANAGED_SOURCES`, `trades_db.SELF_MANAGED_SOURCES`, the
  Ledger page's `_TAGS`, and `_MEASURED_SOURCES` in `/eod` and the Symbol page
  (CLAUDE.md: a new self-managed source goes in all of them). It is followed by
  `idea_ledger.mark_cycle` exactly like the posted ideas.
- Writes `cache:options:idea_vetted` (today's slots and reasons, for a page or
  a quick read) and appends each slot to a permanent store,
  `services/options_svc/data/idea_context.db` (one row per slot: both picks,
  both verdicts as JSON, the trade ids booked). **Kept forever and in the
  nightly backup** — the cache is today-only, and this record is what the
  comparison is measured on. Never add it to `DB_EXCLUDE`.
- The hourly's own verdict is the richest data: every posted idea gets a
  per-layer verdict, and its outcome is already booked as `trade_idea`, so each
  layer's effect on the posted trades is read straight from the store.

### Configuration (`config/paper.toml [idea_context]`, all in `config_schema.py`)

`mode` (`shadow` / `off`), and per rule an on/off switch: `regime_opposes`,
`state_leans_against`, `stressed_no_short_premium`, `board_trend_opposes`,
`short_premium_below_flip`, `flow_opposes`, `broad_market_opposes`,
`breadth_opposes`, `sector_opposes`; plus `broad_against_min` (4),
`broad_min_rows` (4), `breadth_strong` (0.60), `breadth_weak` (0.40),
`flow_window_min` (60),
`flow_veto_min` (2), the momentum thirds (33 / 67). All on in shadow except `sector_opposes` (see
1c): the store records each layer separately, so they are measured apart even
while combined, and a rule that is off is still evaluated and recorded.
A later "live" mode that makes the hourly post use the vetoes is a separate
operator decision, not in this build.

### Measuring it

`tools/idea_context_compare.py` (read-only, run on a backup):
- for each layer, the posted ideas it would have vetoed vs those it passed:
  n, days, mean R, win, day-clustered t;
- slots where the picks differed: hourly R vs vetted R, paired by slot;
- the count of empty slots (everything vetoed).

Before the shadow runs, the same tool's **replay** mode reconstructs the
backdrop and flow layers for the posted ideas since 2026-10-21 from the backups
(`market_state.db`, `momentum.db` (its `daily_bars` hold the sector ETFs and
SPY), `breadth.db`, `sentiment_intraday.db` / `regime_intraday`,
`alert_log.db`) and the board and dealer layers where `gex_history` /
`gex_archive` still hold the session. Its result sets the shipped thresholds and
can drop a layer before it is built further. It is written up unedited in
`docs/reference/idea-context-study.md`.

## Constraints

- Tier 2 only; Tier 1 gains at most a reader of `cache:options:idea_vetted`
  later. No new Schwab or proxy call: every input is an existing cache view.
- `idea_context.py` takes `shared.numeric` guards; a missing or non-finite
  reading is absent, never zero.
- A layer's absence is recorded as `absent`, so the measurement can tell "passed"
  from "could not judge".
- The time a slot ran is recorded in Central time; the five-state reading used
  live is the CURRENT one (the replay uses the prior session's, which is what
  existed at the time).

## Left to the builder

- Where in `run_trade_idea`'s flow the shadow call sits (after the post, inside
  its own `_degrade` guard, so a fault in it can never stop a post).
- The exact text of each `facts` line.
- Whether `regime_intraday` or `cache:sentiment:regime` supplies the live
  Stressed / Whipsaw key (whichever already carries the five regime KEYS).
