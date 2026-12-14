"""The overnight line, on the Desk and the Sentiment page: ``market:overnight``.

Shown from 20:00 to the open, beside the closing trend and regime, which do not
change. The SERVICE decides every word (``services/market_svc/overnight.py``); this
module turns them into a line and its hovers. Not built at all on the website.

The range is the one part measured to say anything about the day, and what it says
is how far, not which way. So the path takes no gain or loss colour, and its hover
says that direction has not carried.

Design: docs/plans/2026-12-13-overnight-read-design.md.
"""
import datetime as dt
import time
from zoneinfo import ZoneInfo

from nicegui import ui

import bus_client
import shell as _shell
from pages import fmt
from pages import ui_kit as kit
from pages.options import theme
from pages.ui_guard import guard
from shared.numeric import finite

VIEW = "market:overnight"
POLL_SEC = 5.0          # the reading itself moves every five minutes
CT = ZoneInfo("America/Chicago")

# From ``tools/overnight_study.py`` on 2026-12-14, read at 03:00 Central. In-sample,
# and nearly all of it from before stocks traded overnight: rerun and replace.
MEASURED = {
    "sessions": 140, "from": "26 May", "to": "11 December 2026",
    "words": {"Quiet": {"day_range": 0.72, "wider": 0.29},
              "Usual": {"day_range": 0.87, "wider": 0.45},
              "Wide": {"day_range": 1.03, "wider": 0.73}},
    # Nights that had moved 0.25% or more, and how many days went the same way.
    "same_way": (37, 67),
}

_P = theme.THEME["palette"]
_ROOT = (f"bg-[{_P['card_bg']}] border border-[{_P['card_border']}] "
         f"w-full items-center gap-x-[28px] gap-y-[6px] px-[14px] py-[9px] flex-wrap")
_EYEBROW = f"text-[10px] leading-none tracking-[.22em] {theme.LABEL}"
_VALUE = "text-[14px] leading-none font-semibold tabular-nums"
_STAMP = f"text-[11px] leading-none ml-auto {theme.MUTED}"


def _now() -> float:
    return time.time()


# ── pure helpers ─────────────────────────────────────────────────────────────
def shown(view, now) -> bool:
    """Whether there is a night to show. The open is checked HERE as well as in the
    service: a service that stopped at 07:00 must not leave its line up all day."""
    if not isinstance(view, dict) or view.get("active") is not True:
        return False
    until = finite(view.get("until"))
    return until is not None and now < until


def stale(view, now) -> bool:
    """Whether the reading is older than the service says a reading may be."""
    at, limit = finite(view.get("as_of")), finite(view.get("stale_after_sec"))
    return at is None or limit is None or now - at > limit


def stamp(view, now) -> str:
    since, at = finite(view.get("since")), finite(view.get("as_of"))
    if since is None or at is None:
        return ""
    day = f"{dt.datetime.fromtimestamp(since, CT):%A}"
    text = f"Since {day}'s close, as of {dt.datetime.fromtimestamp(at, CT):%H:%M} CT"
    return f"{text}. Not current" if stale(view, now) else text


def moves(view) -> list:
    """``[(symbol, "+0.20%", colour class)]`` for each move that has a number."""
    out = []
    for m in view.get("moves") or ():
        pct = finite(m.get("pct")) if isinstance(m, dict) else None
        if pct is not None:
            out.append((str(m.get("symbol") or ""), fmt.signed_pct(pct),
                        theme.TXT_POS if pct >= 0 else theme.TXT_NEG))
    return out


def move_tip(view) -> str:
    text = ("The change since the close. /ES is the S&P 500 future, which trades all "
            "night. It shows about where stocks would open, not what they do after.")
    if view.get("rolled"):
        text += ("\n\nNo /ES figure tonight: its prices moved on to the next contract, "
                 "and that step is not a market move.")
    return text


def range_text(view) -> str:
    """"Wide, 0.99%", or the percentage alone with too few nights to rank it."""
    width, word = fmt.pct(view.get("range_pct")), view.get("range_word")
    return f"{word}, {width}" if word else width


def range_tip(view) -> str:
    n = int(finite(view.get("nights")) or 0)
    head = ("How far /ES has travelled since 17:00, high to low. "
            + (f"Ranked against the {n} nights before it, each read to this same hour."
               if view.get("range_word") else
               f"Too few earlier nights to rank it ({n})."))
    rows = "\n".join(f"{w}: {m['day_range']:.2f}% middle day, wider than usual {m['wider']:.0%}"
                     for w, m in MEASURED["words"].items())
    return (f"{head}\n\nThe day's own range after each kind of night, read at 03:00:\n{rows}"
            f"\n\nFrom {MEASURED['sessions']} sessions, {MEASURED['from']} to {MEASURED['to']}. "
            f"It says how far the day may travel, not which way.")


def path_tip(view) -> str:
    same, of = MEASURED["same_way"]
    return ("Since 17:00. Rising or Falling when /ES has kept at least half of the night's range in "
            "one direction, else Sideways.\n\nOvernight direction has not carried into the "
            f"day: after a move of 0.25% or more the session went the same way {same} of "
            f"{of} times, which is what chance gives.")


# ── the line ─────────────────────────────────────────────────────────────────
def _cell(label, tip):
    """One reading: its label, then a row for its values; the hover on both."""
    box = ui.row().classes("items-baseline gap-[10px] cursor-help")
    with box:
        kit.tip(tip).classes("whitespace-pre-line")
        ui.label(label).classes(_EYEBROW)
    return box


def _paint(root, view, now):
    root.clear()
    root.set_visibility(shown(view, now))
    if not shown(view, now):
        return
    dim = " opacity-50" if stale(view, now) else ""
    with root:
        ui.label("OVERNIGHT").classes(f"text-[12px] leading-none font-bold tracking-[.16em] "
                                      f"{theme.LABEL}")
        with _cell("MOVE", move_tip(view)):
            for symbol, text, colour in moves(view):
                # A row of its own, so a narrow screen never parts a name from its number.
                with ui.row().classes("items-baseline gap-[6px] flex-nowrap"):
                    ui.label(symbol).classes(f"text-[12px] leading-none {theme.MUTED}{dim}")
                    ui.label(text).classes(f"{_VALUE} {colour}{dim}")
        with _cell("NIGHT'S RANGE", range_tip(view)):
            ui.label(range_text(view)).classes(f"{_VALUE}{dim}")
        with _cell("PATH", path_tip(view)):
            ui.label(str(view.get("path") or fmt.NO_READING)).classes(f"{_VALUE}{dim}")
        ui.label(stamp(view, now)).classes(_STAMP)


def mount():
    """Build the line and keep it current; None on the website, which shows none.

    It is mounted by day too, hidden, so a page left open into the evening shows it
    when the first reading lands. It repaints when the view moves, and when the
    clock alone changes what it says: the open, or a reading gone old."""
    if _shell.is_public():
        return None
    root = ui.row().classes(_ROOT)
    state = {}

    def _look(view, now):
        return shown(view, now), shown(view, now) and stale(view, now)

    @guard
    def _tick():
        ver, now = bus_client.read_version(VIEW), _now()
        if ver == state.get("ver") and "view" in state:
            if _look(state["view"], now) == state["look"]:
                return
        else:
            state["view"], state["ver"] = bus_client.read(VIEW), ver
        state["look"] = _look(state["view"], now)
        _paint(root, state["view"], now)

    _tick()
    ui.timer(POLL_SEC, _tick)
    return root
