"""Narrated page tours: what each tour points at, and what the narrator says.

Pure data, like ``pages.guide``: no bus, no settings, no network. A tour is a
list of ``Step``s; each step names a ``data-tour`` mark (``ui_kit.tour_mark``)
and the sentence or two spoken while the spotlight sits on it.

The spoken words are pre-recorded by ``tools/build_tour_audio.py`` into
``webgui/static/tour/`` (one mp3 per distinct line, plus ``manifest.json``),
because the public origin must never call out at runtime (see
``live_screens.PUBLIC_PINS``). ``tests/test_tours.py`` fails when a line here
has changed without the audio being rebuilt.

Writing rules, the same as the guide's: plain English, no jargon left
unexplained, describe what a part IS and how to READ it, never a value (the
data changes) and never advice to trade. A tour only points; it never clicks.
"""
from __future__ import annotations

import hashlib
import urllib.parse
from dataclasses import dataclass

# The voice and pace every clip is recorded in. Aria is the Desk's default
# spoken-alert voice (``voice.DEFAULT_VOICE``), so the tours sound like the rest
# of the app; the rate is the natural one, slower than the alerts' +8%, because
# this is teaching, not alerting.
VOICE = "en-US-AriaNeural"
RATE = "+0%"

# Where the recorded clips and the manifest live, as served URLs. ``/static`` is
# mounted on both origins (main.py and live_main.py).
STATIC_URL = "/static/tour"


@dataclass(frozen=True)
class Step:
    key: str     # the data-tour mark the spotlight moves to
    text: str    # what the narrator says, and what the caption shows


# Every tour opens with the parts every page shares. "menu" is marked twice in
# frame.py (the rail, and the phone's menu button); the engine uses whichever is
# visible.
OPENING = (
    Step("menu",
         "This is the menu. Every page on the site is listed here, grouped under "
         "headings such as Markets and Strategy. Point at it to see the page names, "
         "or on a phone, tap the menu button at the top left."),
    Step("trail",
         "Up here, the page trail shows where you are in the menu, so you always "
         "know which page you're looking at."),
    Step("market",
         "On the right, the market status tells you whether the stock market is "
         "open or closed, and how long until it next opens or closes. All times on "
         "this site are Central time."),
)

# The last step of every tour: where to go from here.
CLOSING_KEY = "tour-button"


def _closing(page_words: str) -> Step:
    return Step(CLOSING_KEY,
                f"That's {page_words}. You can replay this tour at any time with "
                "this button, and every other page has a tour of its own.")


# Page-specific steps, keyed by the PRIVATE route (frame.build's ``active``),
# which is the same key ``live_screens`` and ``pages.guide`` use.
_PAGES: dict[str, tuple[Step, ...]] = {
    "/desk": (
        Step("desk-header",
             "This is the Desk, the home page, and the best place to start each "
             "day. The Updated time shows how fresh the numbers are. Market read "
             "opens a short summary of what the market is doing right now, and "
             "Trade idea shows the system's latest idea when it has one. Once the "
             "day's written report is out, a Market report button appears here "
             "too."),
        Step("desk-gauges",
             "These dials are a quick read on the whole market. Sentiment shows "
             "whether the overall mood is bullish or bearish. Trend shows which way "
             "prices have been heading, and Momentum shows whether that move is "
             "speeding up or slowing down. The Regime boxes on the right name the "
             "kind of market we're in, such as calm, choppy or trending. Click any "
             "of them to open the full sentiment page."),
        Step("desk-bullbear",
             "The Bull and Bear map splits the market into its sectors, such as "
             "technology, energy and banks. Each chip shows whether that sector "
             "leans bullish or bearish, so you can see which parts of the market "
             "are driving the mood above. Click it to open the full map."),
        Step("desk-dealer",
             "Dealer positioning shows how the big options dealers are placed in "
             "the main stock indexes. Above a level called the flip, dealers tend "
             "to calm price moves down. Below it, they tend to make moves bigger. "
             "The ceiling and floor are prices where dealers are likely to push "
             "back. Click a row for the full chart."),
        Step("desk-board",
             "The Opportunity board lists the stocks the system finds most "
             "interesting right now, each marked buy, neutral or sell. Think of it "
             "as where to start looking, not as a list of trades to make."),
        Step("desk-flow",
             "Flow alerts show the newest unusually large options trades: which "
             "stock, calls or puts, and how big. Big, unusual trades can be an "
             "early clue to what traders expect next."),
        Step("desk-news",
             "Headlines shows the latest market news. Click a story to read the "
             "original article."),
        _closing("the Desk"),
    ),
}

# Pages whose tour needs the page filled in from the address first: the tour
# button and the guide's link add this query so every section is showing.
SAMPLE_QUERY: dict[str, str] = {}


def tour_mark(element, key: str):
    """Mark ``element`` as the part of the page a tour step named ``key``
    points at (an invisible ``data-tour`` attribute; nothing else changes).
    Returns the element, so it wraps a builder call in place."""
    element.props(f'data-tour="{key}"')
    return element


def tour_for(route: str) -> tuple[Step, ...]:
    """The whole tour for ``route`` (opening + page steps), or ``()``."""
    page = _PAGES.get(route)
    return OPENING + page if page else ()


def tour_href(route: str, href: str) -> str:
    """``href`` (this origin's address for ``route``) with the query that opens
    the page with its tour offered, plus any sample input the tour needs."""
    query = {**dict(urllib.parse.parse_qsl(SAMPLE_QUERY.get(route, ""))), "tour": "1"}
    return f"{href}?{urllib.parse.urlencode(query)}"


def routes() -> tuple[str, ...]:
    """Every route that has a tour."""
    return tuple(_PAGES)


def clip_id(text: str, voice: str = VOICE, rate: str = RATE) -> str:
    """The file stem a line is recorded under. Voice and rate are part of the
    key, so changing either re-records everything rather than mixing voices."""
    return hashlib.sha1(f"{voice}|{rate}|{text}".encode("utf-8")).hexdigest()[:16]


def manifest() -> dict:
    """What ``tour.js`` reads: per route, the steps with their clip files."""
    return {
        "voice": VOICE,
        "rate": RATE,
        "tours": {
            route: [{"key": s.key, "text": s.text, "clip": f"{clip_id(s.text)}.mp3"}
                    for s in tour_for(route)]
            for route in routes()
        },
        "query": dict(SAMPLE_QUERY),
    }
