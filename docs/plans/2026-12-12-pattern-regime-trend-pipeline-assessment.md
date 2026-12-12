# Pattern, regime and trend pipeline: integration assessment

**Date:** 2026-12-12 · **Status:** assessment only. Nothing is designed or built.
**Source:** the operator's spec "Pattern, regime and trend strategy pipeline:
implementation spec" (`pattern-regime-trend-pipeline-spec.md`, kept outside the
repo). The spec's scope is research and backtesting only: no live or paper orders.
**Method:** code and docs were read; nothing was run. Items marked *unverified*
need a check before a design relies on them.
**Scope note (operator, 2026-12-12):** the pattern layer is not limited to the
bull flag. The spec uses it as the worked example; the pipeline must take
several patterns. Which ones is an open decision (see the end). Volume
profiles (volume by price: point of control, value area, high and low volume
nodes) are in scope too, as inputs to the layers and to the stops and targets.

**See also:** [how the pipeline differs from Lo, Mamaysky and Wang (2000)](2026-12-12-pattern-pipeline-vs-lo-mamaysky-wang.md).

## Summary

About half of the pipeline's plumbing already exists in the swing-model research
code. The pattern detector, the trade simulator and the trade-level validation
are new. The app's own earlier measurements say direction edges here are thin
and mostly market beta, so the spec's ablation and market benchmark are the
parts most likely to pay off.

## 1. What is already available

| Spec module | Already in the app | Gap |
|---|---|---|
| Data loading | `trade-analyzer/fit_swing_model.py` pulls 5 years of daily bars for 78 symbols (about 170 in `research/universe.py`) plus SPY and sector ETFs through the proxy. `research/panel_cache.py` freezes one fetch so every variant runs on identical data. | The panel holds factor values per (date, symbol); the pattern layer needs high, low and volume too. |
| Regime layer | `trade-analyzer/src/analysis/regime.py`: a causal daily SPY classifier with three states (`trend`, `chop`, `highvol`), using a trailing volatility percentile and distance from the 200-day average. `trade_svc/market_filter.spy_trend` gives above and rising 200-day. | No up/down split, no 50-day slope, no breadth input. The spec's four states are an extension of this one. |
| Trend layer | `src/analysis/factors.py` has relative strength against SPY and sector, `below_200ema`, `trend_quality` and momentum, all causal. | No weekly timeframe, no distance in ATR units, no single `aligned_long` flag. |
| Volume profile | `shared/analysis_lib/technical.calculate_volume_profile`: point of control and 70% value area over a window, 20 bins, each bar's volume placed at its close. `sentiment-dashboard/scoring/profile_shape.py`: an intraday profile for the index, classed as balance, trend or double. `scalp.db` keeps 1-minute and 5-minute bars forever for the symbols the Opening Scalp follows. | No rolling, causal profile per stock per day. No high or low volume nodes. No anchored profile (from a swing low or a pole's start). Nothing turns a profile into features or levels. |
| Pattern layer | Nothing. No chart-pattern detector exists anywhere in the repo. | All of it. |
| Edge model | `shared/ml/` has logistic regression, walk-forward, baselines and metrics in pure numpy. `src/analysis/backtest.py` has walk-forward scoring and calibration bands. | No pattern x regime expectancy table, no triple-barrier labels. |
| Sizing and exits | `trade_svc/trade_plan.py` has an ATR stop (1.8x) and a time stop on the NYSE calendar. `trade_svc/model_book.py` is a stock-level paper book with stop, target and time stop. `config/commissions.toml` holds costs. | No historical bar-by-bar trade simulator, no fixed-fractional sizing, no regime-flip action. The model book runs forward only. |
| Validation | `trade_svc/labeler.py` already records excess return against SPY and beta-adjusted return per horizon. The swing refit has an out-of-sample gate. | No ablation runner, no purging of overlapping trades, no trial log, no drawdown or R metrics. |

The app also has conventions the spec asks for: config-driven thresholds, a
causality rule in `regime.py`, and research tools that run offline and are never
imported by a service.

## 2. What needs to be developed

- **Pattern library, not one detector.** Each pattern is a numeric definition
  that emits the same record: time, symbol, side, entry reference, invalidation
  level (the stop reference) and its own quality features. The bull flag is the
  first entry. Three things follow from taking several patterns:
  - **A shared swing-point primitive.** Flags, triangles, double tops and
    bottoms, head and shoulders and base breakouts are all defined on swing
    highs and lows. A causal swing-point finder (a pivot is known only some bars
    after it forms) is built once and every detector reads it. It is the piece
    most exposed to lookahead.
  - **A family per pattern** (continuation, reversal, base breakout), because
    the gate maps families to regimes: continuation in trending states, reversal
    where a trend is ending or in a range.
  - **Both sides.** Bearish patterns (bear flag, double top, head and shoulders)
    make the pipeline long and short. The trend layer then needs an
    `aligned_short` beside `aligned_long`, and `market_filter`'s rule applies: a
    short in a rising tape is a relative trade, not a directional one.
- **Volume profile engine.** A causal profile per stock per day, over a rolling
  window and anchored to an event, giving point of control, value area and the
  high and low volume nodes. It is not a fourth layer; it feeds the others:
  - **Trend:** value area moving up or down across windows; price above, inside
    or below value.
  - **Pattern quality:** a breakout into a low volume node (little traded
    there, so room to move) against one into a high volume node overhead; a
    base or flag built on a high volume node.
  - **Sizing and exits:** a stop behind the nearest high volume node, a target
    at the next one, as config alternatives to the ATR and R-multiple rules.
  - **Regime:** the index's own profile as balance or trend, which
    `profile_shape.py` already classifies intraday.
  - **Validation:** one more ablation variant, with and without profile
    features, to show whether they add anything over price and volume alone.
- **Trade simulator**: next-bar entry, stop, target, time limit and regime-flip
  handling, producing the trade ledger in R multiples.
- **Regime classifier with four states**: extend the existing three-state one
  with direction and breadth.
- **Trend features**: weekly direction, ATR distance and the `aligned_long` flag.
- **Lookahead test harness**: the random-truncation test for all three input
  layers.
- **Validation runner**: the four ablation variants from one command, purged
  walk-forward, the matched index return per trade, the trial log and the
  comparison report.
- **Expectancy table**: per pattern x regime cell, recomputed inside each fold.
- **Config and tests**: one new config file, its catalogue entries in
  `webgui/config_schema.py`, and a CI row if it gets its own test folder.

### 2.1 Additional data considerations

- **Survivorship bias.** The biggest one. The current universe is hand-picked
  names with five years of continuous history, so every failed or delisted stock
  is missing. A long-only breakout study on survivors will overstate the edge.
  Schwab does not serve delisted names; a fix needs an outside source.
- **Sample size.** The spec wants 100 trades per cell. With about 170 names over
  five years, split by four regimes and then by walk-forward folds, some cells
  will likely fall short. `trend_down` has little beyond 2022 in a five-year
  window. Schwab serves longer daily history; the depth per symbol is
  *unverified*. Several patterns multiply the cells (patterns x regimes x
  sides), and rare patterns such as head and shoulders produce few signals, so
  a wider universe or a longer window becomes more necessary, not less.
- **Multiple testing.** Every added pattern is more trials on the same history.
  With enough patterns one cell will look good by chance. The trial log stops
  being bookkeeping and becomes the control: a cell's result has to be judged
  against how many cells were tried.
- **Short-side data.** Shorts need borrow cost and availability, which the app
  does not hold historically (`trade_svc/short_interest.py` is current data
  only, depth *unverified*). Without it, short results are optimistic.
- **Volume profile resolution.** A real volume-by-price profile needs intraday
  bars, and Schwab serves 1-minute history for about six weeks and 5-minute for
  about seven months. A five-year backtest can therefore only use a profile
  approximated from daily bars (each day's volume spread across its range),
  which is coarse: it cannot see where inside the day the volume traded. Three
  ways through, to be chosen at design: accept the daily approximation; buy
  intraday history; or start storing intraday bars for the universe now and
  test the accurate profile forward only. 30-minute history depth is
  *unverified* and may be a middle course.
- **Volume profile and price adjustment.** A split moves every price level, so
  a profile built across an unadjusted split is wrong at every node.
- **Volume basis.** A 5-minute bar's volume sums to about 0.6 to 0.7 of the
  daily bar's. A profile must be built and compared on one basis only.
- **Profile parameters are trials too.** Window length, bin size (fixed count
  or ATR-scaled), the value area fraction and the node thresholds each add
  choices that go in the trial log.
- **A larger stored universe exists.** The momentum cascade keeps daily bars for
  about 311 stocks plus the sector and industry ETFs
  (`services/sentiment_svc/momentum_db.py`); depth *unverified*. It is still a
  current-constituents list, so it eases the sample problem and not the
  survivorship one.
- **Overlapping signals.** Two patterns can fire on the same stock on the same
  day. The ledger needs a rule for that, or one move is counted twice.
- **Price adjustment.** Whether Schwab's daily bars are adjusted for splits and
  dividends is *unverified* and must be checked before any pole or gap is
  measured. An unadjusted split looks like a crash.
- **Breadth.** The spec's "percent of universe above its 50-day average" can be
  computed from the panel itself, but on a survivor universe it is biased
  upward. `breadth.db` holds NYSE advancers, decliners and new highs and lows,
  not this series.
- **VIX history.** The sentiment stack reads VIX live; a multi-year daily VIX
  series through the proxy is *unverified*.
- **Earnings gaps.** A breakout on an earnings gap is a different event.
  `trade_svc/earnings_history.py` exists; its depth against a five-year window
  needs a count.
- **Proxy budget.** A wider or longer fetch shares the 5 requests a second with
  every service, so it must run outside the scan windows.
- **Slippage.** There is no measured stock slippage in the app; the pessimistic
  breakout figure will be an assumption.

## 3. Parts of the app affected

For the research scope as written, the footprint is small and nothing live
changes:

- `trade-analyzer/research/` and `src/analysis/`: the natural home for the new
  modules.
- `shared/ml/`: purged splits and trade metrics, if they are made shared rather
  than private.
- `config/` and `webgui/config_schema.py`: the new file and its catalogue
  entries.
- CI and the test guards: a new suite row; the network and store guards apply
  to the new tests.
- The nightly backup: a cached panel and ledger are gitignored files, and the
  backup list is derived from `.gitignore`.
- The regime vocabulary: the app already has the five-state intraday regime,
  the daily SPY trend states in `sentiment-dashboard/scoring/trend_regime.py`
  (`bull_trend`, `pullback_in_bull`, `range`, `bear_rally`, `bear_trend`, with
  two-day hysteresis), the three-state daily one in the swing research and the
  draft four-phase market cycle. Another set
  of regime words risks two surfaces disagreeing, which is already an open
  problem between Sector & Industry and Sector Rotation.

Only if results justify surfacing it later: the Rank Board and Trade page, the
model paper book, Model Health, the market reports and the manuals.

## 4. Additional edge

The app's own evidence so far:

- The swing model's edge disappears once beta is removed.
- The five-state classifier validated thin.
- The scalp study found no usable direction edge.
- Range and volatility are predictable here; direction is not.

Every chart pattern is a direction bet, so the prior expectation is a small or
zero edge after costs and the market benchmark. Several patterns raise the odds
that one conditional cell holds up, and equally the odds of a false positive.
Short-side patterns add something the long-only version lacks: their results do
not ride a rising market, so an edge there is less likely to be beta.

Where the value is more likely to be:

- **The validation method itself.** Ablation, the matched index return per trade
  and the trial log can be turned on things the app already ships: the trade
  ideas, the Rank Board and the scanner's Directional tab. That is reusable
  whatever the bull flag result is.
- **Regime as a premium-selling filter.** A daily four-state label could be
  tested against the credit-spread and condor outcomes already stored in
  `signals.db`, where the app has measured that management and entry volatility
  matter most.
- **Volume profile as levels, not direction.** The app has measured that volume
  says how far, not which way. A profile fits that finding: its nodes are
  levels. For options that means strike placement (a short strike beyond a high
  volume node or outside the value area) and a second opinion on the gamma
  walls Dealer Positioning already draws. Whether a short strike behind a node
  is breached less often is testable on the outcomes in `signals.db`. For the
  reports it means stated levels (point of control, value area) for the index.
- **Options expression.** If a pattern x regime cell survives, the approved
  signal has a defined stop and time limit, which maps onto a debit spread. That
  is a later step and outside the spec's scope.
- **Stock investing.** The stock-level simulator would answer "what would
  following the Rank Board have made historically", which the forward-only model
  book cannot answer yet.
- **Market reporting.** A daily regime label with measured base rates per
  regime, and percent-above-50-day as a new breadth series, would give the
  reports stated odds instead of adjectives. This overlaps the market cycle work
  ([design](2026-11-27-market-cycle-design.md)) and should share its engine.

## Open decisions before a design

The spec lists five: target repo and language, data source and bar size,
universe and date range, first pattern, cost model. The survivorship question
should be settled alongside the universe, because it determines whether any
result can be trusted.

Added by the scope note:

- **Which patterns, and in what order.** Candidates by family: continuation
  (bull and bear flag, pennant, ascending and descending triangle), reversal
  (double top and bottom, head and shoulders and its inverse), base breakout
  (flat base, cup and handle). A pattern that cannot be written as numeric rules
  cannot be tested and stays out.
- **Long only, or long and short.** Bearish patterns need the short side; that
  brings the borrow-cost gap above.
- **The cap on patterns for the first study**, since each one spends sample and
  adds trials.
- **Volume profile resolution**: the daily approximation over the full window,
  bought intraday history, or accurate profiles forward only.
