# The Review button as a chance thermometer: design and plan

2026-12-30. Status: approved by the operator 2026-12-30 (Assign is blue; the
Review dialog shows all three chances above what it showed before). Corrected the
same day: the thermometer is the REVIEW button, and Rescue keeps its original
role (a red button on an At risk trade).

## Intent

On the Portfolio page's Holdings tab, each option trade's Review button is a
0 to 100 thermometer showing the LARGEST of three chances, so a glance says
where the trade is heading:

1. **Assign** (blue): a short option finishes in the money at expiration. None
   for a trade with no short option, and for an index option (cash-settled).
2. **Stop** (red): the stop is reached before the target, by expiration.
3. **Target** (green): the target is reached before the stop, by expiration.

Hover gives all three; a click opens the review, which shows all
three as bars. A trade with no usable price reads plain "Review", never 0%.

Non-goals: advice, a push, a trade decision, or a claim of a measured edge.

## Approaches

1. Delta shortcuts: cheap, but cannot say which of stop or target comes first.
2. The fitted exit-chance model: credit spreads and condors only, and it judges
   the replay's levels, not this trade's own.
3. **Chosen: solve the trade's own two-barrier problem** from the volatility
   its option prices imply. Covers every structure; no Schwab call.

## How it is worked out (`services/portfolio_svc/chances.py`)

- Each leg's volatility is implied from its mark, the stock price and the time
  left. A leg that implies none takes the nearest solved leg's. The stock moves
  at the volatility of the leg nearest the money, drifting at the risk-free rate.
- The trade is revalued over a grid of stock prices and times. The model value
  is shifted to equal the mark now, the shift fading to nothing at expiration.
- One backward finite-difference pass gives both first-to-be-reached chances.
  The levels are Progress's own (`stop_alerts` stop, `tos_order.toml` target); a
  trailing stop is taken where it stands now. A credit trade that expires
  worthless has reached its target; a debit trade that does has hit its stop.
- A trade through its stop reads Stop 100, one at its target Target 100.
- The stock price is the quote stream's; an index has none there, so its price
  comes from `cache:market:held_quotes` (already in Redis).
- Worked out at most every `[chances] refresh_sec`, or at once when the stop or
  target moves. It is an ESTIMATE: constant volatility, no gaps, no early exercise.

## Plan

1. `chances.py` + tests against the closed-form one-touch and N(d2).
2. `[chances]` in `config/portfolio.toml`, loader, catalogue.
3. `progress.attach` puts `chances` + `chance_top` on the row.
4. The page: the thermometer in `_RESCUE_SLOT`, the three bars in Review.
5. Browser check, manuals, routes, changelog.
