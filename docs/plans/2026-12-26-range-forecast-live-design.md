# Range forecast, live (ML roadmap Phase 2, approach B)

Date: 2026-12-26. Status: built, shadow.

## Intent

The range forecast has been scored nightly on history since 2026-11-14
([approach A](2026-11-14-range-forecast-design.md)) and beat both of its baselines
at 30 and 60 minutes. That score is a replay. This makes the same forecast during
the session, shows it to the operator, and records what was said, so it can be
judged on sessions it had not seen.

## Goals, non-goals

- **Goal.** Every 15 minutes of a full session, for SPY, QQQ and `$SPX`: the range
  still to come over the next 30 minutes, 60 minutes and the rest of the session, as
  a 10th, 50th and 90th percentile, in points, beside what the volatility index
  implies. On the app's Expected Move page and in the first-hour and midday market
  reports. Each forecast kept, and scored on Model Health once its day is complete.
- **Not now.** The daily condor's "would have skipped" tag, the Desk's day-type chip,
  the volatility gate, the Opening Scalp's target distance, gamma or news inputs,
  LightGBM, the public site. Each waits for the live score.
- **Anti-goal.** A forecast that differs from the one the nightly score judges. Both
  go through one row builder, one set of inputs and one fit.

## How it works

- **Trigger.** The scheduler's Opening Scalp intraday branch (08:51 to 13:51 CT)
  already tops up today's 5-minute bars for every bar symbol. `range_live.run` runs
  right after it in the same branch. No request of its own, and it stays out of the
  rate-limit windows the scalp slots were placed to avoid.
- **Point in time.** Only bars that have closed, in an unbroken run from the open,
  for the symbol, its volatility index and its volume symbol. The forecast time is
  the end of the last bar all three have (the 09:06 slot forecasts from 09:05). A
  forming bar is never read. Fewer than six closed bars, or a newest bar older than
  `[range.live] max_lag_min`, is no forecast.
- **Fit.** `range_forecast.rows` over every earlier complete session, on the
  15-minute grid the forecast time sits on (08:50, 09:05, ...), then
  `range_forecast.fit_predict`: the same ridge and residual percentiles as the
  walk-forward. Refitted each slot (closed forms; well under a second).
- **Half days.** No forecast: the fits hold no early-close session.
- **Output.** `cache:options:range_live` (see the Technical Reference for the shape)
  and, write-once, `scalp.db` `range_live`. A new table; no existing table changes.
- **Scoring.** `range_live.evaluate` reads the stored percentiles and the completed
  session's bars and returns `range_forecast.summarise`'s fields per (symbol,
  horizon). `model_health.range_entries` adds them, with verdicts, as each entry's
  `live`. The pass mark is the roadmap's: beats the implied move over 40 live days.

## On screen

- **Expected Move** (private page only): a heading and one line per horizon between
  the summary and the chart, for the symbol the chart is drawn for, only while the
  view is today's. The public page (`em_live`) is a separate module and reads
  nothing of it.
- **Model Health**: three columns at the end of the Range forecast table: *Said
  live, vs implied move*, *Said live, inside 10th to 90th*, *Live days*.
- **Market reports**: the view carries `statements`, finished sentences (the caveat,
  then one per symbol for the rest of the session). The collector takes the view and
  the six-page renderer prints the sentences on page 3 under the volume sentences,
  as it does the market service's; with no forecast for today, or one over 30
  minutes old, no panel is printed. The guide says how to read it. The change is
  `deploy/report_tooling/report_tooling_range.patch`.

## The public origin

`cache:*` is readable by the public process, so the view is, in that sense,
published the moment it is written. No public page draws it. Putting it on the
website is the operator's decision, after the live score.

## Decisions taken without asking

- **Private only, Expected Move only.** The smallest slice that puts the forecast in
  front of the operator and starts the live record.
- **One sentence per symbol in the reports** (rest of session), to keep page 3 inside
  its page.
- **Reports show it only where one exists**: the first hour and midday. The close
  report says nothing of it; a line on how the day's forecasts did would need the
  session's bars, which are complete only at the 16:20 top-up.
