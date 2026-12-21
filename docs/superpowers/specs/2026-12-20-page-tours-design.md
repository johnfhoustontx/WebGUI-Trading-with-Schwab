# Narrated page tours — design

Date: 2026-12-20. Status: draft for approval.

## Intent

The How to Use This App page (`/guide`, public `/how-to-use`, 7b7baba) explains
every page in words. John wants each page to also have an **animated, narrated
walkthrough** that points at the parts of the page one at a time and explains, in
plain English, what each part is and how to read it. The audience is visitors to
the public read-only site, live.neuralstrike.co; the same tours also run in the
private app.

## Decided with John

- **A guided tour on the real page**, not video files. The page dims and a
  spotlight moves from part to part while a narrator speaks. It always shows
  live data and survives layout changes.
- **Pre-recorded narration in one natural voice**, the same for every visitor,
  rather than each device's own speech.
- The How to Use menu item stays where it is (bottom of the rail, under HELP).

## Goals

- One tour for every page published on the live site (the 26 pages described
  on the guide, i.e. every `live_screens.SCREENS` entry except `/how-to-use`
  itself).
- A **Play tour** button on every page with a tour, and a **Watch the tour**
  link on each page card of the How to Use page that opens the page and starts
  its tour.
- Each tour: a short common opening (menu, page trail, market-status pill), then
  one step per section/chart/table of that page. Roughly 6–10 steps, 1–2 minutes.
- A caption box beside the spotlight shows the words being spoken, with Back,
  Pause/Play, Next, Close, a step count ("3 of 8") and a mute toggle.
- Works at phone width.

## Non-goals

- Downloadable or shareable video files.
- Tours for private-only pages (ACCOUNT: portfolio, orders etc.) — later, if wanted.
- Interactive "do this now" tutorials.

## Anti-goals (a failure even if it works)

- A tour that **clicks, types, sorts or changes anything**. It only points.
- A tour that **starts uninvited** — it runs only from the button or the guide link.
- Any **outbound call at runtime on the public origin.** `live_screens.PUBLIC_PINS`
  exists precisely because the Desk's edge-tts voice calls Microsoft; tour audio
  must be static files built ahead of time.
- Narration that is jargon-heavy or advises trades.

## Approaches considered

1. **Real MP4 videos per page** (recorded browser + highlights + voice-over).
   Shareable, but shows a frozen day's data and goes stale whenever a page
   changes. Not chosen.
2. **On-page guided tour with pre-recorded audio** — chosen by John.
3. On-page tour spoken by the browser's own speech engine. No files, but the
   voice varies by device and is robotic on some phones. Not chosen.

Within 2, a tour library (driver.js, intro.js, Shepherd) was considered and
rejected (my call): it means vendoring a third-party bundle into `static/`, and
the engine needed is small (spotlight box, caption card, audio queue). A ~300-line
in-house script with no dependencies fits the repo's style better.

## Design

### Marking the parts of a page
- A kit helper `kit.tour_mark(element, key)` adds `data-tour="<key>"` to an
  element. Pages call it on the sections a tour points at (cards, charts,
  tables, control bars). Shared chrome (rail, breadcrumb, market pill, menu
  button on phones) is marked once in `frame.py`.
- Marks are invisible and change nothing else.

### Tour content — `webgui/tours.py` (pure data)
- `Step(key, text)` and `TOURS: dict[private_route, list[Step]]`.
- `OPENING`: the shared first steps, reused by every tour.
- Narration written in the same plain voice as `pages/guide.py`; 1–3 sentences
  per step; describes what a part is and how to read it, never specific
  values (data changes).

### Audio — built offline, served as static files
- `tools/build_tour_audio.py` reads `tours.py` and synthesizes one mp3 per step
  with **edge-tts** — already a project dependency and the engine behind the
  Desk's spoken alerts — in **en-US-AriaNeural**, the Desk's default voice
  (my call: same voice as the rest of the app, no new dependency, no model
  download). It runs on the PC, never on the server.
- Output: `webgui/static/tour/audio/<clip-id>.mp3`, where the clip id is a hash
  of voice + rate + text (like `voice.clip_name`), so an unchanged line is never
  re-recorded, and shared opening clips exist once. Plus
  `webgui/static/tour/manifest.json` mapping route → steps (key, text, clip).
- Clips are committed (estimate ~200 clips, ~10–15 MB) and ride the normal
  promote; `/static` is already mounted on both origins.

### The tour engine — `webgui/static/tour/tour.js` + `tour.css`
- Loaded on every page of both origins by the shared layout (`frame.py`).
- `Tour.start(route)` fetches the manifest entry and walks the steps:
  scroll the target into view, move a spotlight (a rounded box with a huge
  dimming `box-shadow`) over it with a CSS transition, place the caption card
  beside it (below on phones), play the clip, and advance ~0.6 s after it ends.
- A step whose target is missing or hidden (e.g. an empty table not rendered)
  is skipped. On phones the opening's "menu" step points at the menu button.
- Pause pauses audio and auto-advance; Back/Next jump; Esc or ✕ closes;
  arrow keys work; resize/scroll re-places the spotlight. Mute = captions only,
  with a reading-time auto-advance.
- Browsers block sound until the visitor clicks. When a tour starts from the
  guide's link (`?tour=1`) the first card shows a **Start** button instead of
  playing straight away.

### Entry points
- **Play tour** icon button in the shared top bar, shown only when the current
  route has a tour (so pages need no per-page wiring).
- On the guide, each page card gets **Watch the tour** → `<page address>?tour=1`.

### Tests
- Every published screen (except the guide) has a tour; every tour starts with
  the opening.
- Every step key is marked: each key appears in a `tour_mark(..., "<key>")`
  call in that page's module(s) or in `frame.py`.
- The manifest matches `tours.py` exactly and every clip file exists — so
  editing a line without re-running the audio script fails the suite.
- `tour.js` contains no `click()`, `dispatchEvent`, form or fetch to anything
  but the manifest/clips (source check), and no tour auto-starts without
  `?tour=1` or the button.
- `tours.py` imports nothing from the bus, settings or network modules.
- Kit ratchet / seam tests stay green.

### Docs
- User Guide and Reference Guide: a short "Page tours" paragraph; CHANGELOG
  entry; `docs/webgui-routes.md` note on `?tour=1`.

### Deploy
- Branch `claude/page-tours` in the WebGUI worktree, merged to main, pushed,
  `tools/promote.sh` on vps2; check a tour plays on live.neuralstrike.co.

## Order of work

1. Engine + kit mark + frame chrome + one full sample tour (Desk) with audio —
   **shown to John for the look, pacing and voice before the rest.**
2. Narration and marks for the remaining 25 pages.
3. Audio build, tests, docs, deploy.

## Calls made after review (Claude's, for John to check)

- **Pages that fill in only after input or data** (Ticker, Rescue, Calculator,
  Simulator, empty ledgers): where a page takes its input from the address
  (e.g. `?symbol=`), the tour button and the guide link add a sample (`SPY`) so
  the full page shows. Where it can't, the tour points at the input box and
  says in words what appears after you use it. A test requires every tour to
  have at least 3 page-specific steps whose marks exist in code.
- **Tabs**: a tour never switches tabs. It points at the tab strip and names
  what each tab holds; pages that are separate menu entries get their own tours.
- **Private app**: plays the same public tour; the private-only buttons are not
  narrated (consistent with the guide).
- **Review stop**: after the Desk sample is built it is shown to John from a
  local preview, not deployed; the other 25 tours wait for his OK on the look,
  pacing and voice.

## Left to the builder

Exact step lists per page (from reading each page's code), wording, spotlight
padding/animation timing, caption-card styling within the app's theme tokens.
