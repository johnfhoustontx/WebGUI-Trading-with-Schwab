# Rescue button on an at-risk Portfolio trade: design

2026-12-01. Status: approved by the operator 2026-12-01; built.

## Intent

On the Portfolio page (`/portfolio`, Holdings tab), an option trade whose
Progress reads **At risk** gets a **Rescue** button at the far right of its row.
Clicking it opens a dialog, on the Portfolio page, with the ranked rescue menu
for that trade (close, roll, narrow and so on), so the operator can decide what
to do without leaving the page or retyping the trade.

## Goals, non-goals, anti-goals

- Goal: one click from an at-risk Schwab trade to its rescue menu.
- Goal: the menu is the same one Rescue → Ad-hoc Trade gives for the same trade.
- Goal: every rescue option that is an order can be acted on. In this slice
  each such card carries the order as ThinkorSwim paste text behind a Copy
  button (the operator's choice, 2026-12-01: "text now, send next").
- Non-goal, this slice: the app sending anything to Schwab. There is no Apply
  button. Send Live Order on each card is the NEXT slice: the ticket builds
  only opening orders today, so it needs closing and roll orders and its own
  preview-mode run on prod first.
- Non-goal: iron condors as one trade. The page shows a condor as its two
  spreads, so each side is rescued on its own row.
- Anti-goal: an account number or hash in a cache view or in Tier 1.
- Anti-goal: the dialog's answer appearing in the Rescue page's Ad-hoc tab, or
  the other way round.

## Constraints

- Tier 1 imports no engine. The page cannot work out a trade's structure, so
  the service publishes it.
- `cache:*` is publicly readable. The row already carries the underlying,
  strikes, expiration, contracts and trade price; the new field adds only the
  structure code and the signed entry price.
- Page kit only (`kit.button`, the kit's dialog), Tailwind classes only, column
  widths in each table still add to 100.
- Configurable by default: which verdicts get a button is a config value.

## Approaches

1. **Jump to Rescue → Ad-hoc Trade with the trade filled in.** Least code and
   the legs stay editable, but the operator leaves the Portfolio page.
2. **A dialog on the Portfolio page (chosen by the operator, 2026-12-01).** The
   operator stays in place. Costs a second place that hosts the candidate
   cards; kept small by reusing `rescue.render_candidate_card`,
   `candidate_card_rows` and `summary_line` rather than copying them.
3. An inline expanding row under the trade. Dropped: the tables are
   `table-fixed` and rewritten on every stream tick, so an expanded row would
   be rebuilt under the reader.

## Design

**Service, portfolio side** (`services/portfolio_svc/`, new pure module
`rescue_spec.py`; `progress.attach` calls it):

- For each option row whose verdict is in `[rescue] verdicts`
  (`config/portfolio.toml`, shipped `["At risk"]`), build the ad-hoc rescue
  spec from the row's option group and put it on the row as `rescue_spec`:
  `{symbol, strategy, short_strike, long_strike, expiration, quantity,
  entry_credit}`.
- Structure mapping, from `grouping`'s group: put credit spread → `PCS`, call
  credit spread → `CCS`, call debit spread → `VERT_CALL_DEBIT`, put debit
  spread → `VERT_PUT_DEBIT`, long/short call/put → `LONG_CALL`, `LONG_PUT`,
  `NAKED_CALL`, `NAKED_PUT`. `entry_credit` is per share and signed: positive
  for a credit, negative for a debit, as the rescue engine expects.
- A row that cannot be mapped (no expiration, no strike, no opening price) gets
  no `rescue_spec`, and so no button. `[rescue] enabled = false` removes the
  button everywhere.

**Service, options side** (`services/options_svc/handlers.py`):

- `rescue_adhoc` accepts an optional `slot`. With `slot = "portfolio"` the
  advisory is cached at `cache:options:rescue:portfolio` instead of
  `…:adhoc`. Only those two slots are accepted; anything else is treated as
  `adhoc`. The compute (`compute_rescue_adhoc`) is unchanged and stays
  advisory-only.

**Page** (`webgui/pages/portfolio.py`):

- The Options table gains a last column, no header text, after Progress. Its
  cell holds a small Rescue button only when the row has a `rescue_spec`. The
  Shares table's empty pad column grows to match so the two tables stay
  aligned.
- One dialog, built once at page level. On click: title it with the trade
  ("Rescue: NVDA Put Credit Spread 170.00 / 165.00 · 2026-12-18"), show a
  spinner, enqueue `rescue_adhoc` with the row's spec and `slot: "portfolio"`,
  and remember the view's version at that moment.
- A poll on `options:rescue:portfolio` paints the dialog only when the version
  has moved past the remembered one and the advisory's symbol matches, so an
  older trade's menu is never shown under a new title.
- The dialog shows the summary line, then the candidate cards. One sentence
  under the title: "A real position. Nothing is sent to Schwab from here: copy
  an order and place it in ThinkorSwim." An error or an empty menu shows the
  engine's own sentence. One button: Close.

**ThinkorSwim text on a card** (new pure Tier-1 module
`webgui/pages/options/tos_rescue.py`, beside `tos_order.py` and built on its
`structure()` namer, so a rescue order names a spread exactly as the verified
opening orders do):

- Input: the row's `rescue_spec` (the held position) and the candidate. The
  candidate's legs are split in two: legs that take off contracts the position
  holds are the CLOSING order; every other leg is the OPENING order. A plain
  close has no legs of its own, so its closing order is the held position
  reversed, at the card's estimated price.
- Each order is one line at a limit, DAY, with no attached exits:

      BUY +2 VERTICAL NVDA 100 18 DEC 26 170/165 PUT @2.35 LMT [TO CLOSE/TO CLOSE]
      SELL -2 VERTICAL NVDA 100 (Weeklys) 24 DEC 26 165/160 PUT @1.10 LMT [TO OPEN/TO OPEN]

  The quantity is the trade's own contracts (a partial close, its part), not
  `tos_order.toml`'s `quantity`. The limit is the net of the legs' estimated
  fills.
- A close, a partial close and a single-leg action are one order and one Copy
  button. A roll, a narrow or a convert is a closing order and an opening
  order, each with its own Copy button, labelled "Copy close" and "Copy open".
  ⚠ Two orders, not one net order: both lines are in the shape the operator
  has already pasted (the bracket's closing line without its trigger, and the
  opening line). A single net roll order (CUSTOM with mixed TO CLOSE / TO OPEN
  effects) has never been pasted; a sample is handed to the operator to
  paste-check, and the card moves to it only once it loads.
- A card with no order (an idea such as a futures hedge), or with a leg that
  has no usable price, has no Copy button and keeps "Manual — you place this
  one yourself".
- The closing line itself is also new as a standalone order: the operator
  paste-checks one close and one roll pair before this is relied on.

```
 Progress      |
 On track      |
 At risk  ⚠    | [Rescue]
 Behind        |
```

## Left to the builder

- The exact widths of the two last columns.
- Which kit dialog fits a read-only pop-up with a single Close (add one to the
  kit if only `kit.confirm` exists).
- Whether Schwab's index underlyings (`$SPX`) reach the rescue engine in the
  form it reads; if not, no `rescue_spec` for them in this slice.

## Also in this change

Tests first (the spec mapping, the slot, the page's column and gating);
`config_schema.py` entries for `[rescue]`; the User Guide, Reference Guide,
`page_help.py`, `docs/webgui-routes.md` and the CHANGELOG.
