"""The session countdown: how long until the close, or until the next open.

It sits in the app header beside the MARKET OPEN / CLOSED pill since
2026-11-30 (by request; it was the first tile of the Desk's top strip). The
public origin has no such header, so the Desk draws it in its own header there.

A wall clock says what a trader already knows. What is worth showing is how
much session is left.
"""
from datetime import datetime
from zoneinfo import ZoneInfo

from pages.fmt import num as _finite  # the ONE copy (pages/fmt.py)
from pages.ui_guard import guard
from shared import market_calendar as _cal

_CT = ZoneInfo("America/Chicago")

# What the clock counts to, and what it calls itself. Two states only: the
# session is open, or it is not — there is no third reading a trader acts on.
COUNTDOWN_LABELS = {"to_close": "TO CLOSE", "to_open": "TO OPEN"}

# In a header row: the caption small and dim, the figure in tabular digits so
# it does not jitter on the one-second tick. ``leading-none`` because an
# arbitrary ``text-[Npx]`` leaves line-height to the app-wide rule.
BOX = ("items-center gap-2 no-wrap h-[28px] px-3 rounded-full "
       "border border-[#2a3358] bg-[#0f1428]")
CAPTION = "text-[10px] leading-none tracking-[.2em] text-[#8891ab]"
VALUE = ("text-[14px] leading-none font-semibold tabular-nums "
         "text-[#eef1f6]")
DASH = "—"


def hms(seconds):
    """'3:07:12' — hours UNBOUNDED, because a Friday-evening countdown to
    Monday's open is 65 hours and wrapping it at 24 would be a lie. Never
    negative: the two callers cannot produce one, and a leading '-' on a
    countdown would read as a clock fault rather than as an edge case."""
    total = max(0, int(_finite(seconds) or 0.0))
    return f"{total // 3600}:{total % 3600 // 60:02d}:{total % 60:02d}"


def countdown_facts(now):
    """``{"label", "text", "state"}`` — time to the close, or to the next open.

    **Every session bound comes from ``shared.market_calendar``** — this
    function contains no time literal and no holiday list, which is the whole
    point of that module. ``mins_to_close`` is what decides which branch runs
    (it returns None outside the regular session, so the two states cannot
    disagree with ``is_regular_hours``), and ``next_regular_open`` rolls weekends
    and holidays forward through the shared NYSE calendar.

    ``now`` may be naive; it is then read as CT, the app's trading clock and the
    same rule ``market_calendar`` applies to its own inputs.
    """
    mins = _cal.mins_to_close(now)
    if mins is not None:
        return {"label": COUNTDOWN_LABELS["to_close"],
                "text": hms(mins * 60.0), "state": "to_close"}
    ct = now.astimezone(_CT) if now.tzinfo else now.replace(tzinfo=_CT)
    return {"label": COUNTDOWN_LABELS["to_open"],
            "text": hms((_cal.next_regular_open(ct) - ct).total_seconds()),
            "state": "to_open"}


def mount():
    """Draw the countdown where the caller stands and keep it ticking.

    Both the caption and the figure move: outside regular hours this counts to
    the next OPEN and inside them to the CLOSE, and a figure without its
    caption would be ambiguous by exactly the amount that matters. Returns
    ``(caption, value)`` labels. A chrome element must never break a page, so
    a failed first read leaves the dash.
    """
    from nicegui import ui

    with ui.row().classes(BOX):
        caption = ui.label(COUNTDOWN_LABELS["to_open"]).classes(CAPTION)
        value = ui.label(DASH).classes(VALUE)

    @guard
    def _tick():
        facts = countdown_facts(datetime.now(_CT))
        caption.text = facts["label"]
        value.text = facts["text"]

    try:
        _tick()
    except Exception:  # noqa: BLE001 — chrome must never break a page render.
        pass
    ui.timer(1.0, _tick)
    return caption, value
