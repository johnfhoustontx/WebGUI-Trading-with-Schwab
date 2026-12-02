# Rescue: more ways out, all with a capped loss (2026-12-01)

## Intent

The operator asked the rescue to weigh four more ways out of a losing trade:
roll out in time; roll the tested side / adjust strikes (often further out of
the money); turn it into a jade lizard or a ratio; leg out. Measured first,
then asked: **defined-risk only**. Nothing may leave a short option with no
cap. The operator prefers tight risk controls.

## What the measurement said

Model prices (spot 424.80, IV 45%, 10 days, two contracts), every choice run
through `rescue_outcome`:

- Every choice's **expected result** is within about $10 of the others. No
  choice repairs the loss; each trades worst case against chance of profit.
- A jade lizard built from a put credit spread (sell the long put) and selling
  the long leg to leg out both had worst cases near **-$83,000**, and a ratio
  has no floor. These are the undefined-risk versions, and they are left out.
- Buying back the short leg is defined risk, but larger: -$1,400 -> -$2,433.
- The iron condor's existing `roll_out` was **wrong**: its cash was the close
  of the whole condor while its legs moved the put side alone.

## Approaches

1. **Defined-risk only (chosen).** Every new card keeps a capped loss; those
   that raise the cap say so with a tag.
2. Also the naked versions, flagged. Rejected by the operator.
3. Advice text only, no legs. Rejected: the Portfolio dialog's value is the
   priced legs and the ThinkorSwim text.

## The design

- Builders may answer a **list** (`rescue_candidates` flattens it), so one
  builder offers several dates or widths.
- `roll_out` at each of `[rescue] roll_out_days` + `roll_out_more_days`, each
  on the nearest listed expiry, de-duplicated by date. The iron condor rolls
  all four legs and is advisory (`paper_adjust.apply_roll` reads one pair).
- Strike rolls by `strike_roll_widths` widths, snapped to listed strikes
  (`_sold_spread_strikes`). An iron condor's tested side (the short nearer the
  price) moves away; its untested side moves toward the price and is dropped
  when it would reach the price or come no closer.
- Broken-wing butterfly: the opposite (credit) or same-right (debit) spread
  sold at the short strike, far wing `broken_wing_widths` out.
- Leg out: buy back the short (credit or debit spread), or close one side of
  an iron condor. Never sell a long.
- Jade lizard only for a short put held alone (the mirror for a short call),
  never against shares; it adds a defined-risk spread and warns when the two
  credits do not cover its width.
- Tier 1: `raises_risk` tags a card whose worst case is below the hold's, or
  unlimited where the hold's is not.
- The ThinkorSwim text splits closing from opening legs by what each contract
  still holds, so a one-width roll is a close and an open.

## Left to the builder

The scores of the new cards (40-48) place them under the conversions and the
plain rolls; the menu is advisory, and the tag, not the score, carries the
risk message. A menu split into "reduces risk / takes more risk" sections was
considered and not built: the tag says the same without reordering the
ranking.
