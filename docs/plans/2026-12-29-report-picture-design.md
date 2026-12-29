# The market report's picture

**Asked for (2026-12-29).** Every market report's image to follow one brief (a futuristic 3D
glass infographic of the report) and to match a sample picture the operator sent.

## Decisions

- **One layout for every report.** Pre-market, open, first hour, midday, close, Sunday Globex
  and the weekly review read as one series.
- **Code reads the figures.** The sample itself showed why: an image model had drawn AVGO at
  -0.61% (the report said -0.81%), NVDA's fall in green, and the sentiment dial back to front.
  Here every figure is the text of the element the report marks it with (`report_facts.py`).
  Claude writes the headline, the line under it, the call and the risks, and chooses the
  object and the movers from lists. `report_plan.check` turns down a number that is not in the
  report, an arrow the wrong way, and words that are too long.
- **The roads are data.** They leave from one height and each end is its index's move, to one
  scale. The sample's S&P road climbed on a day it fell; ours does not. When the two ends would
  touch they are set `APART`, in their real order, so a small gap is drawn larger than it is.
- **The VIX line is real closes** from the proxy, with their dates. With none, there is no line.
- **It never falls back to the plain card** while the page can be read: `report_plan.plain`
  makes the plan from the report's own sentences. A long sentence loses only a tail clause.
- **No image model and no browser**, as before: Pillow and numpy.

## Left out of the brief

The second call and the regime's confidence, which the sample had dropped too. Prices of the
small chips' stocks: at that size only the change can be read.

## To know

The headline banner is wider than the middle 3:4 strip, as in the sample, so Instagram's
profile grid crops its ends. The post itself shows the whole picture.
