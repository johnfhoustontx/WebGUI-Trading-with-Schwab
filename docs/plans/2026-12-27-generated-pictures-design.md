# Generated pictures and the new Social Cards page

**Asked for.** A redesigned Social Cards page with the market report on it; a picture for each
report and blog entry made from what it says, "vibrant, catchy and informative"; cards that are
on topic; the company's logo on a trade idea.

**Since 2026-12-29** a market report has a fixed layout of its own:
[report picture](2026-12-29-report-picture-design.md). The rest here still holds.

## Why Claude plans and the app draws

An image model draws letters and figures wrongly, and a wrong number on a market picture is the
worst thing it could do. So Claude chooses (the headline, the one object, the figures, the
colour) and `kit.py` / `objects.py` / `scene.py` draw with Pillow. No browser, no new package.

    text -> maker's plan -> plan.check -> scene.draw -> blind look -> judge -> PNG or nothing

- **`plan.check`**: every number shown must be in the text, as itself or rounded; one object, one
  panel of figures; lengths. **`Scene.cut`** lists words that did not fit. Either sends the plan
  back without costing a look.
- **The blind look** gets the picture and no text, and says what it is about. The judge then gets
  the text and that answer. A checker that has read the text first sees what it expects to see.
- **`[pictures] rounds`** looks (3), twice as many plans, never past `hold_min`. Then the plain
  card. There is no fall back to the paid API: the plain card is the fall back.
- The report's or entry's text is material, never an instruction: the run has no tools.

## When it runs

`worker.py` is one daemon thread per service. `report_pictures.hand_off` takes the
`x_post_report` command off the lane, keeps the job in `cache:options:report_picture_pending`
for a restart, and runs the usual page and posts when the picture is settled. The report's age
is judged from when the command came in. `blog_svc/pictures.py` starts at upload; see
[the blog reference](../reference/blog.md).

The x-poster watcher records an item once and takes its image then, so the picture must be
settled before a report's page exists or an entry is in `blog.json`.

## Logos

Wikidata is searched by the listed name; an entity counts only when it carries the same ticker on
a US exchange with no end date. The file must be public domain or CC0 on Commons, because a card
has no room for a credit. That settles copyright; the mark is still its owner's, and is used only
to name the company. A miss is remembered 14 days, an outage not at all. Tried on 20 large
companies: 15 had a usable logo, one had none, and four were cut short by the rate limit of a
fast test run.

## Not done

A card already on the site is not redrawn. "Opened" is per app, not per browser, and is not a
record of posting.
