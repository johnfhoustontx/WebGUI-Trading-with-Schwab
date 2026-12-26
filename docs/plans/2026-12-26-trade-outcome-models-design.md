# Trade outcome models: one replay, the exit chance on it, and the entry chance

Date: 2026-12-26. Status: built, shadow only. ML roadmap Phase 3 (3a and 3b together).
The operator picked "Group A" from the ranked candidates: trade idea selection, entry
chance and exit chance, because all three need the same labels.

## The problem

A closed trade's result depends on the exit rules running when it was open, and those
changed several times between June and December 2026. A model trained on raw results
learns the rule changes. The profit trail (2026-11-15) also closed 61 credit captures
with a reason the exit chance did not know, so it silently left them out: the trades
that got ahead and gave some back.

## The shared replay (`trade_replay.py`)

One fixed rule over each trade's stored marks: a win is +25% of the credit before a
loss of 100% of it; with neither, the real close decides.

- **Why 25%.** A replay sees nothing past the real close, so both lines must sit inside
  the app's own exits. The trail arms at 25%, so at 25% no trail close is ambiguous. At
  50% most Income trail closes are cut off before the line.
- **No label** for a hand close, a time stop on the first marks, a trail close before
  either line, or a **first mark more than 60 minutes after entry**. That last rule came
  from the first run: 140 of 328 Swing trades from June to August were first marked over
  a day after capture, and 136 of them "won", because only the end of their life was
  recorded.

Trade ideas have no stored marks, only their best (`mfe_pnl`). An idea wins when that
best, or its settlement, reached half its own target, which is where the trail arms.
Ideas entered before best marks were recorded (mid-November) are left out, and a shadow
copy of a posted idea counts once.

## The models

- **Exit chance**: the same inputs and baseline as before, on the shared labels.
- **Entry chance** (`entry_chance.py`): facts known at entry only; one logistic fit per
  population (SWING, 0DTE, INCOME, trade ideas), walk-forward by entry day on trades that
  had CLOSED before it. Market readings for ideas come from the PRIOR session. Two
  baselines: the usual win rate, and the app's own score alone.

Verdicts need 40 scored days, each day counting once. Nothing reads any of it.

## First run (prod backup of 2026-12-25)

Brier difference, model minus baseline; below zero is better; 95% by day.

| Population | Days | vs usual rate | vs score alone |
|---|---|---|---|
| Swing | 25 | -0.117 (-0.189 to -0.051) | -0.120 (-0.179 to -0.064) |
| 0-DTE | 3 | too few | too few |
| Income | 26 | +0.058 (+0.002 to +0.106) | +0.027 (-0.026 to +0.072) |
| Trade ideas | 12 | +0.047 (+0.011 to +0.089) | +0.046 (+0.012 to +0.084) |

Exit chance against distance: Swing -0.135 (-0.238 to -0.029) over 21 days; Income
+0.009 (-0.018 to +0.037) over 26.

How to read it:

- **Swing is promising, not proven.** Volatility rank at entry carries it: without that
  input the interval crosses zero. The avoided losers are mostly index call spreads from
  about two weeks in November, close to one episode. Its baselines also score worse than
  a coin flip (0.25), because the win rate fell between August and November, so part of
  the gap is a weak opponent. The same holds for the exit chance's Swing figure.
- **Income and the trade ideas do worse than the usual rate.** With this little history
  the inputs add noise. The entry score alone does not beat the usual rate anywhere.
- Do not tune inputs, lines or penalties to these figures: they are the data any tuned
  version would be judged on.

## Not built

No chip on a signal, no reordering of trade ideas, no change to an exit. A live use of
any population waits for *Beats* against BOTH baselines over 40 days, and is the
operator's decision. The trade idea model says how likely a booked idea was to win; it
does not yet score the candidates that were passed over.
