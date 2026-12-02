# Review button on every Portfolio trade: design

2026-12-02. Status: approach chosen by the operator 2026-12-02 ("Option 1, go
ahead"); built.

## Intent

On the Portfolio page (`/portfolio`, Holdings tab), **every** open option trade
gets a **Review** button, not only the At risk ones Rescue serves. A click runs
one Claude review of that trade and comes back with the moves that keep more of
a gain or cut a loss, which of them Claude would make and why, and each move as
ThinkorSwim text to copy.

The operator's words: "an option, for each active trade, to spawn an agent that
will give me additional opportunities to maximize gains and minimize losses."

## The chosen approach (option 1 of three)

**Code computes, Claude advises.** The code builds and prices the menu of moves;
Claude reads the trade, its dealer positioning, volatility, earnings, the
symbol's headlines and the market regime, and picks from that menu. Every
figure the operator sees is the app's own.

1. *Chosen.* Code-built menu + Claude's judgement over code-written facts.
2. *Dropped:* the Rescue menu on every trade with no Claude. Checkable and free,
   but no judgement and no news, which is what was asked for.
3. *Dropped:* Claude on its own with web search, writing its own adjustments
   and prices. The widest ideas, but the exact set-up in which the Desk summary
   bent facts on four successive prompt fixes (2026-09-10), and here the facts
   are a real position's prices.

## Goals, non-goals, anti-goals

- Goal: one click from any Schwab option trade to a reviewed menu.
- Goal: gain-side moves the Rescue menu lacks, offered when the trade is in
  profit: roll a credit spread or a short option **in** toward the price for
  more credit, and roll a winning long option **up/down** to take cash out.
  A winning trade's Close and partial close are worded as taking the gain, not
  as a stop.
- Goal: every number in Claude's text is one the app gave it, checked in code.
- Non-goal: anything sent to Schwab. Copy buttons only, as on Rescue.
- Non-goal, this slice: gain-side builders for iron condors and butterflies
  (they get the existing menu and Claude's read of it).
- Anti-goal: Claude naming a price, strike or dollar figure the app did not
  compute. A reply that does is withheld, and the engine's own ranking is shown.
- Anti-goal: an account number or hash in a cache view or Tier 1.

## Constraints

- Tier 1 imports no engine: the service puts the spec on the row.
- `compute.py`'s line count can only fall. New service code lives in sibling
  modules that import nothing from `compute`; the handler passes compute's
  results in.
- `cache:*` is publicly readable. The review names the trade the row already
  shows plus Claude's text; no account.
- Claude: the current Sonnet (`claude-sonnet-5`), on the subscription through
  `claude_cli.make_briefing_client` when the CLI is installed (falling back per
  call to the API key), else the API. Each review is one call, only on a click.
- Configurable by default: `config/portfolio.toml [review]`.

## Design

**Portfolio service** (`progress.attach`, beside `rescue_spec`): every option
row the engine can read gets `review_spec` = the rescue spec plus `title`,
`verdict` and `verdict_detail`, when `[review] enabled`. Same spec builder
(`rescue_spec.spec_for`), so a trade Rescue cannot read gets no Review either.

**Options service**

- New command `trade_review` (`{spec, request_id}`), on the slow lane and
  replay-guarded (a Claude call plus Schwab calls).
- The handler gathers, then hands everything to the pure module:
  - the rescue advisory, `compute.compute_rescue_adhoc(spec)`: the mark, open
    P&L, days left, the ranked menu with each move's outcome;
  - the leg pricer `compute._make_leg_pricer(symbol)` for the gain moves;
  - the dossier, `dossier.build_dossier(symbol)`: spot, flip, walls, net
    gamma, IV, IV rank, realized volatility, earnings (4 to 5 Schwab calls);
  - the symbol's headlines from `cache:news:feed`, the last `news_days`, at
    most `news_max`;
  - the market regime (`cache:sentiment:composite`).
- `gain_moves.py` (pure; builds on `rescue._leg` / `_single_candidate` /
  `commission_for`): only when the open P&L is above zero.
  - PCS / CCS: **roll in** one and two widths toward the price, same expiry,
    same width, while the new short stays out of the money. Close + open legs,
    four commissions, new max loss = width less the total credit.
  - NAKED_PUT / NAKED_CALL: roll the short **in** one step (the engine's 5%
    step) while it stays out of the money.
  - LONG_CALL / LONG_PUT: roll **up / down** one step, same expiry, taking cash
    out; new max loss = the new option's cost.
  - Close and partial close are relabelled for a winner.
  Each move carries the rescue card shape, so the page draws it with the
  rescue card and the ThinkorSwim text with `tos_rescue`.
- `trade_review.py` (pure, the client injected):
  - `facts(...)`: numbered, code-written sentences: the trade, its prices and
    P&L, Progress, positioning, volatility, earnings, regime, headlines, and
    each move as `M1 … Mn` with its cash, new max loss and outcome.
  - One forced-output call: `{read, picks: [{move, why}], watch}`.
  - `check(reply, facts, moves)`: every pick names a listed move (unknown and
    repeated ones dropped, at most `max_picks`); **every number in `read`,
    `why` and `watch` must appear in the facts**, else the reply is withheld
    with the figure named in the journal.
  - The answer: `{request_id, symbol, title, ok, read, watch, picks:
    [{move, why}], moves: [...], facts: [...], note, model, at}`, cached at
    `cache:options:trade_review`. `ok` false with `note` when Claude was
    unavailable or withheld; the moves are then shown in the engine's order.

**Page** (`webgui/pages/portfolio.py`)

- The last column holds **Review** on every row with a `review_spec` and
  **Rescue** beside it when the row also has a `rescue_spec`.
- One dialog: the title, one line ("Claude picks from the moves the app priced.
  Every figure is the app's. Nothing is sent to Schwab from here."), a spinner
  while Claude works ("up to two minutes"), then:

```
 Claude's read     two to four sentences
 Watch             one sentence
 Claude's picks    why · [card with Copy close / Copy open]   (1 to 3)
 ▸ Every other move (n)          collapsed, the same cards
 ▸ What Claude was given (n)     collapsed, the facts
```

- The poll matches on `request_id`, so an older review is never painted under a
  new title.

## Config (`config/portfolio.toml [review]`)

`enabled`, `model`, `engine` (`claude_code` or `api`), `max_picks` (3),
`news_days` (3), `news_max` (5), `roll_steps` (2, how many widths a roll-in
looks).

## Left to the builder / calls made

- The number check normalises `$`, `%`, commas and trailing zeros; a number
  written in words is not checked (a builder's call: words are how Claude is
  told to say any count the facts do not hold).
- Owed before promote: try the prompt once against the live API on prod, as
  with the Desk summary, because a model that rewrites figures would have every
  reply withheld.
